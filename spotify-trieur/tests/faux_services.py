# -*- coding: utf-8 -*-
"""Faux Spotify, faux Deezer et faux MusicBrainz pour les tests.

Un seul petit serveur local imite les trois services :
  /comptes/...  connexion Spotify (authorize + token, avec vérification PKCE)
  /v1/...       API Spotify (format 2026, ou ancien format avec legacy=True)
  /dz/...       Deezer
  /mb/...       MusicBrainz
Les artistes et leurs genres viennent de tests/donnees/artistes.json, capturé
sur les vrais services par tests/capturer_donnees.py.
"""

import base64
import gzip
import hashlib
import html
import json
import os
import random
import re
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "donnees", "artistes.json")
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
ME = "moi1234567"

FRENCH_RAP = ["Ninho", "Jul", "PNL", "Damso", "Nekfeu", "SCH", "Gazo", "Booba"]
# Artistes pour lesquels la recherche par nom du faux MusicBrainz ne suffit pas : « Dave » a un
# homonyme mieux classé, « Zola » n'est pas trouvé sous ce nom. Leur page Spotify n'y est pas
# reliée non plus : l'appli doit retrouver le bon artiste grâce au code ISRC d'un de ses titres.
# Sur le faux Deezer, ils ont un homonyme peu suivi.
HOMONYMS = ("Dave", "Zola")
# Sur le faux MusicBrainz, comme sur le vrai, tous les artistes ne se retrouvent pas de la même façon :
# deux sur trois par leur page Spotify, un sur trois par les codes ISRC de leurs titres seulement
# (rang 1, 4, 7...), et parmi ceux-là un sur trois par son nom seulement (rang 4, 13, 22...).
SPOTIFY_PAGE = "https://open.spotify.com/artist/"
# Un nom très courant : la recherche par nom ramène tant de résultats que la réponse est coupée.
COMMON_NAME = "Future"
# Artiste dont le nom est écrit autrement sur le faux Deezer.
OTHER_SPELLING = {"Queen": "Queen (UK)"}
ELECTRO = ["Daft Punk", "David Guetta", "Martin Garrix", "Justice"]


def make_id(prefix, number):
    rng = random.Random("%s-%d" % (prefix, number))
    return "".join(rng.choice(ALPHABET) for _ in range(22))


def fake_mbid(text):
    """Un identifiant MusicBrainz inventé, toujours le même pour un texte donné."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "faux-musicbrainz/" + text))


class World(object):
    """L'état du faux compte Spotify."""

    def __init__(self, legacy=False, flaky=False, no_premium=False, per_artist=None):
        with open(FIXTURE, "r", encoding="utf-8") as handle:
            data = json.load(handle)["artistes"]
        self.legacy = legacy
        self.flaky = flaky
        self.no_premium = no_premium
        self.lock = threading.Lock()
        self.calls = []
        self.codes = {}
        self.tokens = set()
        self.refresh_tokens = set()
        self.token_count = 0
        self.rate_limited = False
        self.expired_once = False
        self.mb_failed_once = False
        self.mb_down = False             # True : le faux MusicBrainz répond toujours 503
        self.mb_calls = []               # (chemin, paramètres) de chaque question posée
        self.mb_cards = {}               # identifiant MusicBrainz -> fiche
        self.mb_links = {}               # adresse d'une page Spotify -> [identifiants MusicBrainz]
        self.mb_ended_links = {}         # idem, pour des liens qui ne sont plus valables
        self.mb_no_isrc = set()          # artistes dont les codes ISRC sont inconnus
        self.mb_credit = {}              # nom -> artiste crédité à sa place sur ses enregistrements
        self.mb_copies = 1               # enregistrements portant le même code ISRC
        self.mb_flood = {COMMON_NAME: 150}   # nom -> nombre de résultats sans rapport
        self.mb_twins = {}               # nom -> nombre d'homonymes exacts en plus
        self.mb_refused = set()          # noms dont la recherche est refusée (HTTP 400)
        self.no_description = False      # True : la liste des playlists ne donne pas leur description

        self.artists = {}        # nom -> fiche de la capture
        self.artist_ids = {}     # nom -> id Spotify
        self.tracks = {}         # id -> objet titre Spotify
        self.by_artist = {}      # nom -> [id de titres]
        self.isrc_artists = {}   # isrc -> numéros d'artistes Deezer (plusieurs pour un duo)
        self.dz_names = {}       # numéro d'artiste Deezer -> nom
        self.dz_albums = {}      # numéro d'artiste Deezer -> [identifiant de genre de chaque album]
        self.dz_genres = {"Country": 100}    # nom de genre -> identifiant
        number = 0
        for index, artist in enumerate(data):
            name = artist["nom"]
            self.artists[name] = artist
            self.artist_ids[name] = make_id("artiste", index)
            self.dz_names[1000 + index] = name
            albums = [-1, -1]
            for genre, count in artist.get("dz") or []:
                genre_id = self.dz_genres.setdefault(genre, 100 + len(self.dz_genres))
                albums.extend([genre_id] * count)
            self.dz_albums[1000 + index] = albums
            self.dz_albums[900000 + index] = [100, 100, 100]     # un homonyme peu connu, autre genre
            cards = artist.get("mb") or []
            for card in cards:
                self.mb_cards[card["id"]] = card
            if index % 9 == 4 and name not in HOMONYMS:
                self.mb_no_isrc.add(name)
            if cards and index % 3 != 1 and name not in HOMONYMS:
                self.mb_links[SPOTIFY_PAGE + self.artist_ids[name]] = [cards[0]["id"]]
            ids = []
            titles = artist["titres"][:per_artist] if per_artist else artist["titres"]
            for title, isrc in titles:
                number += 1
                track_id = make_id("titre", number)
                credits = [{"id": self.artist_ids[name], "name": name, "type": "artist"}]
                self.tracks[track_id] = {
                    "id": track_id, "uri": "spotify:track:" + track_id, "name": title,
                    "type": "track", "is_local": False, "artists": credits,
                    "album": {"name": "Album de " + name},
                    "external_ids": {"isrc": isrc} if isrc else {},
                }
                if isrc:
                    self.isrc_artists.setdefault(isrc.upper(), []).append(1000 + index)
                ids.append(track_id)
            self.by_artist[name] = ids
        for name in HOMONYMS:
            card = self.homonym(name)
            self.mb_cards[card["id"]] = card
        # un ancien lien, plus valable, vers un homonyme : l'appli ne doit pas en tenir compte
        self.mb_ended_links[SPOTIFY_PAGE + self.artist_ids["Ninho"]] = [self.homonym("Dave")["id"]]
        # quelques featurings : un artiste invité sur un titre sur neuf
        names = list(self.artists)
        rng = random.Random(7)
        for position, track_id in enumerate(self.tracks):
            if position % 9 == 4:
                guest = rng.choice(names)
                track = self.tracks[track_id]
                if guest != track["artists"][0]["name"]:
                    track["artists"].append({"id": self.artist_ids[guest], "name": guest, "type": "artist"})

        everything = list(self.tracks)
        random.Random(1).shuffle(everything)
        rap_fr = [t for n in FRENCH_RAP for t in self.by_artist.get(n, [])[:6]]
        electro = [t for n in ELECTRO for t in self.by_artist.get(n, [])[:5]]
        mixed = everything[:30]
        self.playlists = {}
        self.playlist_count = 0
        self.order = []
        self._add_playlist("Tout en vrac", ME, everything + everything[:5], special=True)
        self._add_playlist("Rap FR", ME, rap_fr)
        self._add_playlist("Électro", ME, electro)
        self._add_playlist("Soirée 🔥", ME, mixed)
        self._add_playlist("Top 50 d'un inconnu", "autre987654", everything[:50])
        self.liked = everything[40:160]

    @staticmethod
    def homonym(name):
        """Un autre artiste du même nom sur le faux MusicBrainz (autre pays, autre genre)."""
        return {"id": fake_mbid("homonyme-" + name), "n": name, "s": 100, "p": "ZA", "z": "South Africa",
                "d": "homonyme", "t": [["kwaito", 3]]}

    def _add_playlist(self, name, owner, track_ids, special=False):
        playlist_id = make_id("playlist", self.playlist_count)      # jamais deux fois le même, même après une suppression
        self.playlist_count += 1
        entries = [{"kind": "track", "id": t} for t in track_ids]
        if special:      # éléments que l'appli doit savoir ignorer
            entries.insert(3, {"kind": "local"})
            entries.insert(10, {"kind": "episode"})
            entries.insert(20, {"kind": "null"})
        self.playlists[playlist_id] = {"id": playlist_id, "name": name, "owner": owner,
                                       "entries": entries, "public": False}
        self.order.append(playlist_id)
        return playlist_id

    def find(self, name):
        for playlist in self.playlists.values():
            if playlist["name"] == name:
                return playlist
        return None

    def uris(self, name):
        return ["spotify:track:" + e["id"] for e in self.find(name)["entries"] if e["kind"] == "track"]

    # --- ce que fait l'utilisateur dans Spotify entre deux passages de l'appli
    def new_tracks(self, playlist_name, artist_name, count):
        """Ajoute de nouveaux titres d'un artiste à une playlist. Renvoie leurs identifiants."""
        with self.lock:
            artist_id = self.artist_ids.get(artist_name) or make_id("artiste-nouveau-" + artist_name, 0)
            ids = []
            for _ in range(count):
                track_id = make_id("titre", len(self.tracks) + 1)
                self.tracks[track_id] = {
                    "id": track_id, "uri": "spotify:track:" + track_id,
                    "name": "Nouveauté %d" % (len(self.tracks) + 1),
                    "type": "track", "is_local": False,
                    "artists": [{"id": artist_id, "name": artist_name, "type": "artist"}],
                    "album": {"name": "Album de " + artist_name}, "external_ids": {},
                }
                self.by_artist.setdefault(artist_name, []).append(track_id)
                ids.append(track_id)
            self.find(playlist_name)["entries"].extend({"kind": "track", "id": t} for t in ids)
            return ids

    def remove_track(self, playlist_name, track_id):
        with self.lock:
            playlist = self.find(playlist_name)
            playlist["entries"] = [e for e in playlist["entries"] if e.get("id") != track_id]

    def delete_playlist(self, name):
        with self.lock:
            playlist = self.find(name)
            del self.playlists[playlist["id"]]
            self.order.remove(playlist["id"])

    def rename_playlist(self, name, new_name):
        with self.lock:
            self.find(name)["name"] = new_name

    # --- représentation JSON
    def playlist_json(self, playlist, base):
        counts = {"href": "%s/playlists/%s/items" % (base, playlist["id"]), "total": len(playlist["entries"])}
        data = {
            "id": playlist["id"], "name": playlist["name"], "collaborative": False,
            "public": playlist["public"], "type": "playlist",
            "owner": {"id": playlist["owner"], "display_name": playlist["owner"]},
            "images": [{"url": "https://exemple.invalid/%s.jpg" % playlist["id"], "height": 60, "width": 60}],
            "external_urls": {"spotify": "https://open.spotify.com/playlist/" + playlist["id"]},
            # comme le vrai Spotify : caractères spéciaux encodés, et parfois rien du tout
            "description": None if self.no_description else html.escape(playlist.get("description") or ""),
        }
        data["tracks" if self.legacy else "items"] = counts
        return data

    def entry_json(self, entry):
        if entry["kind"] == "track":
            obj, local = self.tracks[entry["id"]], False
        elif entry["kind"] == "local":
            obj = {"id": None, "uri": "spotify:local:x", "name": "Mon MP3", "type": "track",
                   "is_local": True, "artists": [{"id": None, "name": "Inconnu"}], "album": {"name": ""}}
            local = True
        elif entry["kind"] == "episode":
            obj, local = {"id": make_id("episode", 1), "uri": "spotify:episode:x", "name": "Un podcast",
                          "type": "episode"}, False
        else:
            obj, local = None, False
        if self.legacy:
            return {"added_at": "2024-01-01T00:00:00Z", "is_local": local, "track": obj}
        # format 2026 : l'objet est sous « item » ; « track » n'est plus qu'un booléen
        return {"added_at": "2024-01-01T00:00:00Z", "is_local": local, "item": obj,
                "track": bool(obj) and obj.get("type") == "track"}


class Handler(BaseHTTPRequestHandler):
    world = None

    def log_message(self, *args):
        pass

    def _send(self, status, data=None, headers=None):
        body = b"" if data is None else json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message, **extra):
        error = {"status": status, "message": message}
        error.update(extra)
        self._send(status, {"error": error}, {"Retry-After": "1"} if status == 429 else None)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _base(self):
        return "http://%s/v1" % self.headers.get("Host")

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method):
        world = self.world
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        with world.lock:
            world.calls.append((method, path))
        if path.startswith("/comptes/"):
            return self._accounts(method, path, query)
        if path.startswith("/v1/"):
            return self._spotify(method, path[3:], query)
        if path.startswith("/dz/"):
            return self._deezer(path[3:], query)
        if path.startswith("/mb/"):
            return self._musicbrainz(path[3:], urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
        return self._send(404, {"error": "inconnu"})

    # --- connexion Spotify
    def _accounts(self, method, path, query):
        world = self.world
        if path == "/comptes/authorize" and method == "GET":
            wanted = {"client_id", "response_type", "redirect_uri", "state", "scope",
                      "code_challenge_method", "code_challenge"}
            if not wanted.issubset(query) or query["code_challenge_method"] != "S256":
                return self._send(400, {"error": "invalid_request"})
            if not re.match(r"^http://127\.0\.0\.1:\d+/callback$", query["redirect_uri"]):
                return self._send(400, {"error": "INVALID_CLIENT: Invalid redirect URI"})
            code = "code%d" % (len(world.codes) + 1)
            world.codes[code] = query
            target = "%s?%s" % (query["redirect_uri"], urllib.parse.urlencode({"code": code, "state": query["state"]}))
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if path == "/comptes/api/token" and method == "POST":
            form = {k: v[0] for k, v in urllib.parse.parse_qs(self._body().decode("utf-8")).items()}
            if form.get("grant_type") == "authorization_code":
                asked = world.codes.pop(form.get("code"), None)
                if not asked or asked["redirect_uri"] != form.get("redirect_uri") \
                        or asked["client_id"] != form.get("client_id"):
                    return self._send(400, {"error": "invalid_grant"})
                digest = hashlib.sha256((form.get("code_verifier") or "").encode("ascii")).digest()
                challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
                if challenge != asked["code_challenge"]:
                    return self._send(400, {"error": "invalid_grant", "error_description": "code_verifier"})
                world.scope = asked["scope"]
            elif form.get("grant_type") == "refresh_token":
                if form.get("refresh_token") not in world.refresh_tokens:
                    return self._send(400, {"error": "invalid_grant"})
            else:
                return self._send(400, {"error": "unsupported_grant_type"})
            world.token_count += 1
            access = "acces%d" % world.token_count
            refresh = "renouvellement%d" % world.token_count
            world.tokens = {access}
            world.refresh_tokens.add(refresh)
            return self._send(200, {"access_token": access, "token_type": "Bearer", "expires_in": 3600,
                                    "refresh_token": refresh, "scope": world.scope})
        return self._send(404, {"error": "inconnu"})

    # --- API Spotify
    def _spotify(self, method, path, query):
        world = self.world
        token = (self.headers.get("Authorization") or "").replace("Bearer ", "")
        if token not in world.tokens:
            return self._error(401, "The access token expired")
        if world.no_premium:
            return self._error(403, "Active premium subscription required for the owner of the app.")
        if world.flaky:
            with world.lock:
                spotify_calls = sum(1 for _, p in world.calls if p.startswith("/v1/"))
                if spotify_calls == 4 and not world.expired_once:
                    world.expired_once = True
                    world.tokens = set()      # le jeton expire en plein travail
                    return self._error(401, "The access token expired")
                if spotify_calls >= 8 and not world.rate_limited:
                    world.rate_limited = True
                    return self._error(429, "Too many requests")

        def page(entries, maximum, render):
            try:
                limit = int(query.get("limit", 20))
                offset = int(query.get("offset", 0))
            except ValueError:
                return self._error(400, "Invalid limit")
            if limit < 1 or limit > maximum:
                return self._error(400, "Invalid limit")
            chunk = entries[offset:offset + limit]
            following = offset + limit
            link = None
            if following < len(entries):
                link = "%s%s?offset=%d&limit=%d" % (self._base(), path, following, limit)
            return self._send(200, {"items": [render(e) for e in chunk], "total": len(entries),
                                    "limit": limit, "offset": offset, "next": link})

        if path == "/me" and method == "GET":
            return self._send(200, {"id": ME, "display_name": "Camille", "images": [], "type": "user"})
        if path == "/me/playlists" and method == "GET":
            listing = [world.playlists[i] for i in world.order] + [None]
            return page(listing, 50, lambda p: world.playlist_json(p, self._base()) if p else None)
        if path == "/me/tracks" and method == "GET":
            return page(world.liked, 50, lambda t: {"added_at": "2024-01-01T00:00:00Z", "track": world.tracks[t]})
        if path == "/me/playlists" and method == "POST":
            if world.legacy:
                return self._error(404, "Service not found")
            return self._create()
        match = re.match(r"^/users/([^/]+)/playlists$", path)
        if match and method == "POST":
            if not world.legacy or match.group(1) != ME:
                return self._error(404, "Service not found")
            return self._create()
        match = re.match(r"^/playlists/([^/]+)/(items|tracks)$", path)
        if match:
            playlist = world.playlists.get(match.group(1))
            word_ok = (match.group(2) == "tracks") == world.legacy
            if not playlist or not word_ok:
                return self._error(404, "Resource not found")
            if playlist["owner"] != ME:
                return self._error(403, "Forbidden")
            if method == "GET":
                return page(playlist["entries"], 100, world.entry_json)
            body = json.loads(self._body().decode("utf-8") or "{}")
            uris = body.get("uris")
            if not isinstance(uris, list) or not uris or len(uris) > 100:
                return self._error(400, "A maximum of 100 items can be added in one request")
            for uri in uris:
                track_id = uri.split(":")[-1]
                if not uri.startswith("spotify:track:") or track_id not in world.tracks:
                    return self._error(400, "Invalid track uri: %s" % uri)
            with world.lock:
                playlist["entries"].extend({"kind": "track", "id": u.split(":")[-1]} for u in uris)
            return self._send(201, {"snapshot_id": "instantane"})
        return self._error(404, "Service not found")

    def _create(self):
        world = self.world
        body = json.loads(self._body().decode("utf-8") or "{}")
        if not body.get("name"):
            return self._error(400, "Missing required field: name")
        with world.lock:
            playlist_id = world._add_playlist(body["name"], ME, [])
            world.playlists[playlist_id]["public"] = bool(body.get("public", True))
            world.playlists[playlist_id]["description"] = body.get("description")
        return self._send(201, world.playlist_json(world.playlists[playlist_id], self._base()))

    # --- Deezer
    def _deezer(self, path, query):
        world = self.world
        nothing = {"error": {"type": "DataException", "message": "no data", "code": 800}}

        def shown(number):
            name = world.dz_names[number]
            return OTHER_SPELLING.get(name, name)

        if path.startswith("/track/isrc:"):
            numbers = world.isrc_artists.get(path.split(":", 1)[1].upper())
            if not numbers:
                return self._send(200, nothing)
            people = [{"id": n, "name": shown(n), "role": "Main"} for n in numbers]
            return self._send(200, {"id": 1, "artist": {"id": numbers[0], "name": shown(numbers[0])},
                                    "album": {"id": numbers[0]}, "contributors": people})
        if path == "/search/artist":
            wanted = (query.get("q") or "").lower()
            found = []
            for number, name in world.dz_names.items():
                if shown(number).lower() == wanted or name.lower() == wanted:
                    if name in HOMONYMS:
                        found.append({"id": 900000 + number - 1000, "name": name, "nb_fan": 12})
                    found.append({"id": number, "name": shown(number), "nb_fan": 50000})
            return self._send(200, {"data": found})
        if path == "/search":
            wanted = (query.get("q") or "").lower()
            for number, name in world.dz_names.items():
                if wanted.startswith(name.lower() + " "):
                    return self._send(200, {"data": [{"artist": {"id": number, "name": shown(number)},
                                                      "album": {"id": number}}]})
            return self._send(200, {"data": []})
        match = re.match(r"^/artist/(\d+)/albums$", path)
        if match:
            albums = world.dz_albums.get(int(match.group(1)))
            if albums is None:
                return self._send(200, nothing)
            data = [{"id": i, "genre_id": g, "record_type": "album"} for i, g in enumerate(albums[:100])]
            return self._send(200, {"data": data, "total": len(albums)})
        if path == "/genre":
            # la liste générale n'a pas tous les genres : les autres se demandent un par un
            data = [{"id": 0, "name": "Tous"}]
            data += [{"id": i, "name": n} for n, i in world.dz_genres.items() if i % 2 == 0]
            return self._send(200, {"data": data})
        match = re.match(r"^/genre/(\d+)$", path)
        if match:
            for name, genre_id in world.dz_genres.items():
                if genre_id == int(match.group(1)):
                    return self._send(200, {"id": genre_id, "name": name})
            return self._send(200, nothing)
        return self._send(200, nothing)

    # --- MusicBrainz
    @staticmethod
    def _mb_artist(card, alias=None, score=None):
        data = {"id": card["id"], "name": card["n"], "sort-name": card["n"],
                "score": card["s"] if score is None else score,
                "country": card["p"] or None, "area": {"name": card["z"]} if card["z"] else None,
                "disambiguation": card["d"],
                "tags": [{"name": t[0], "count": t[1]} for t in card["t"]]}
        if alias:
            data["aliases"] = [{"name": alias}]
        return data

    def _mb_reply(self, status, data):
        """Comme le vrai service : la réponse est compressée si l'appli l'accepte."""
        if "gzip" not in (self.headers.get("Accept-Encoding") or ""):
            return self._send(status, data)
        body = gzip.compress(json.dumps(data).encode("utf-8"))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _mb_named(self, name):
        """Résultats de la recherche d'un nom : les fiches à ce nom, puis des résultats sans rapport."""
        world = self.world
        cards = list((world.artists.get(name) or {}).get("mb") or [])
        if name == "Zola":
            cards = []          # introuvable sous ce nom
        elif name in HOMONYMS:
            cards = [world.homonym(name)] + cards
        for number in range(world.mb_twins.get(name, 0)):
            cards.append(dict(world.homonym(name), id=fake_mbid("jumeau-%s-%d" % (name, number)), s=90 - number))
        found = [self._mb_artist(card, alias=name) for card in cards]
        found.append({"id": fake_mbid("hommage-" + name), "name": name + " Tribute Band", "score": 60, "tags": []})
        for number in range(world.mb_flood.get(name, 0)):
            found.append({"id": fake_mbid("%s-%d" % (name, number)), "name": "%s Club %03d" % (name, number),
                          "score": 50, "tags": []})
        return found

    def _mb_page(self, key, items, query):
        offset = int(query.get("offset") or 0)
        limit = min(100, int(query.get("limit") or 25))
        return self._mb_reply(200, {"created": "2026-01-01T00:00:00.000Z", "count": len(items), "offset": offset,
                                    key: items[offset:offset + limit]})

    def _musicbrainz(self, path, pairs):
        world = self.world
        query = dict(pairs)
        with world.lock:
            world.mb_calls.append((path, pairs))
            first = not world.mb_failed_once
            world.mb_failed_once = True
        if first or world.mb_down:      # MusicBrainz répond souvent 503 : l'appli doit réessayer
            return self._mb_reply(503, {"error": "rate limited"})
        search = query.get("query") or ""
        if path == "/url":
            # une ou plusieurs adresses ; celles que le service ne connaît pas sont passées sous silence
            resources = [value for key, value in pairs if key == "resource"]
            found = []
            for resource in resources:
                relations = []
                for ended, links in ((False, world.mb_links), (True, world.mb_ended_links)):
                    for artist_id in links.get(resource) or []:
                        card = world.mb_cards[artist_id]
                        relations.append({"target-type": "artist", "type": "free streaming", "direction": "backward",
                                          "ended": ended,
                                          "artist": {"id": card["id"], "name": card["n"], "sort-name": card["n"],
                                                     "disambiguation": card["d"]}})
                if relations:
                    found.append({"id": fake_mbid(resource), "resource": resource, "relations": relations})
            if len(resources) == 1:
                return self._mb_reply(200, found[0]) if found else self._mb_reply(404, {"error": "Not Found"})
            return self._mb_reply(200, {"url-count": len(found), "url-offset": 0, "urls": found})
        if path == "/artist" and search.startswith("arid:"):
            wanted = re.findall(r"arid:([0-9a-f-]+)", search)
            found = [self._mb_artist(world.mb_cards[i], score=100) for i in wanted if i in world.mb_cards]
            return self._mb_page("artists", found, query)
        if path == "/artist":
            pattern = r'artist:"((?:[^"\\]|\\.)*)" OR alias:"(?:[^"\\]|\\.)*"'
            names = [name.replace('\\"', '"').replace("\\\\", "\\") for name in re.findall(pattern, search)]
            if not names or any(name in world.mb_refused for name in names):
                return self._mb_reply(400, {"error": "Invalid query"})
            found = [item for name in names for item in self._mb_named(name)]
            return self._mb_page("artists", found, query)
        if path == "/recording":
            codes = [code.upper() for code in re.findall(r"isrc:([A-Za-z0-9]+)", search)]
            found = []
            for name, artist in world.artists.items():
                if name in world.mb_no_isrc or not artist.get("mb"):
                    continue
                card = world.mb_credit.get(name) or artist["mb"][0]
                for title, isrc in artist["titres"]:
                    if isrc and isrc.upper() in codes:
                        for copy in range(world.mb_copies):
                            credit = {"name": card["n"], "artist": {"id": card["id"], "name": card["n"],
                                                                    "sort-name": card["n"]}}
                            found.append({"id": fake_mbid("%s-%d" % (isrc, copy)), "title": title, "score": 100,
                                          "isrcs": [isrc.upper()], "artist-credit": [credit]})
            return self._mb_page("recordings", found, query)
        match = re.match(r"^/artist/(.+)$", path)
        if match:
            card = world.mb_cards.get(match.group(1))
            return self._mb_reply(200, self._mb_artist(card)) if card else self._mb_reply(404, {"error": "Not Found"})
        return self._mb_reply(404, {"error": "inconnu"})


def start(world):
    """Démarre le faux serveur dans un fil. Renvoie (serveur, adresse de base)."""
    handler = type("HandlerLie", (Handler,), {"world": world})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d" % server.server_address[1]


def environment(base, data_dir, port=None):
    """Variables d'environnement pour brancher l'appli sur les faux services."""
    env = dict(os.environ)
    env.update({
        "TRIEUR_SPOTIFY_API": base + "/v1", "TRIEUR_SPOTIFY_COMPTES": base + "/comptes",
        "TRIEUR_DEEZER_API": base + "/dz", "TRIEUR_MUSICBRAINZ_API": base + "/mb",
        "TRIEUR_MB_INTERVALLE": "0", "TRIEUR_DEEZER_INTERVALLE": "0", "TRIEUR_SPOTIFY_INTERVALLE": "0",
        "TRIEUR_MB_PAUSE": "0",
        "TRIEUR_DONNEES": data_dir, "TRIEUR_SANS_NAVIGATEUR": "1", "PYTHONUNBUFFERED": "1",
    })
    if port:
        env["TRIEUR_PORT"] = str(port)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env.pop(key, None)
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
    return env
