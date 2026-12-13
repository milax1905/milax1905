#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trieur Spotify — range tes titres dans des playlists par genre musical.

Lance un petit serveur sur ton ordinateur (127.0.0.1) et ouvre l'interface
dans ton navigateur. Aucune dépendance : seulement Python 3.8 ou plus récent.
"""

import sys

if sys.version_info < (3, 8):
    sys.exit("Python 3.8 ou plus récent est nécessaire (version actuelle : %s)."
             % sys.version.split()[0])

import base64
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import ssl
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import zlib
except ImportError:      # Python sans zlib : on se passe simplement des réponses compressées
    zlib = None

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)

import genres  # noqa: E402
import tri  # noqa: E402

VERSION = "1.2"

# --- Adresses des services (modifiables par variables d'environnement pour les tests)
SPOTIFY_API = os.environ.get("TRIEUR_SPOTIFY_API", "https://api.spotify.com/v1").rstrip("/")
SPOTIFY_ACCOUNTS = os.environ.get("TRIEUR_SPOTIFY_COMPTES", "https://accounts.spotify.com").rstrip("/")
DEEZER_API = os.environ.get("TRIEUR_DEEZER_API", "https://api.deezer.com").rstrip("/")
MUSICBRAINZ_API = os.environ.get("TRIEUR_MUSICBRAINZ_API", "https://musicbrainz.org/ws/2").rstrip("/")
MUSICBRAINZ_INTERVAL = float(os.environ.get("TRIEUR_MB_INTERVALLE", "1.1"))
MUSICBRAINZ_PAUSE = float(os.environ.get("TRIEUR_MB_PAUSE", "2"))     # attente avant de reposer une question
DEEZER_INTERVAL = float(os.environ.get("TRIEUR_DEEZER_INTERVALLE", "0.13"))
SPOTIFY_INTERVAL = float(os.environ.get("TRIEUR_SPOTIFY_INTERVALLE", "0.2"))

PREFERRED_PORT = 8888
REGISTERED_REDIRECT = "http://127.0.0.1:%d/callback" % PREFERRED_PORT
SCOPES = ("playlist-read-private playlist-read-collaborative "
          "playlist-modify-private playlist-modify-public user-library-read")
USER_AGENT = "TrieurSpotify/%s (application personnelle de tri de playlists)" % VERSION
PLAYLIST_DESCRIPTION = "Playlist rangée par genre avec le Trieur Spotify."
PLAYLIST_MARK = "trieur spotify"     # ce qui, dans la description, fait reconnaître une playlist de l'appli
LIKED = "liked"
DAY = 86400


# ---------------------------------------------------------------------------
# Dossier de données, journal
# ---------------------------------------------------------------------------

def _pick_data_dir():
    wanted = os.environ.get("TRIEUR_DONNEES") or os.path.join(os.path.dirname(APP_DIR), "donnees")
    for candidate in (wanted, os.path.join(os.path.expanduser("~"), ".trieur_spotify")):
        try:
            os.makedirs(candidate, exist_ok=True)
            probe = os.path.join(candidate, ".essai")
            with open(probe, "w") as handle:
                handle.write("ok")
            os.remove(probe)
            return candidate
        except OSError:
            continue
    raise SystemExit("Impossible de créer le dossier de données.")


DATA_DIR = _pick_data_dir()
LOG_PATH = os.path.join(DATA_DIR, "journal.txt")
_log_lock = threading.Lock()


def log(message):
    line = "%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message)
    with _log_lock:
        try:
            if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 2000000:
                os.replace(LOG_PATH, LOG_PATH + ".ancien")
            with open(LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(path, data, private=False):
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    if private:
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass
    # Sous Windows, un antivirus ou OneDrive peut tenir le fichier ouvert un court instant.
    for attempt in range(6):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.2)


# ---------------------------------------------------------------------------
# Requêtes HTTP
# ---------------------------------------------------------------------------

def _ssl_context():
    context = ssl.create_default_context()
    # Les certificats du système peuvent manquer : sur Mac, Python installé depuis python.org n'en a
    # aucun tant qu'on n'a pas lancé « Install Certificates.command » ; sous Windows, la liste est
    # parfois incomplète. On y ajoute donc la liste livrée avec certifi ou avec pip quand elle existe.
    try:
        try:
            import certifi  # type: ignore
        except ImportError:
            from pip._vendor import certifi  # type: ignore
        context.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return context


SSL_CONTEXT = _ssl_context()
NETWORK_ERRORS = (OSError, http.client.HTTPException)


def _inflate(headers, raw):
    """Décompresse une réponse reçue en gzip (on ne le demande qu'à MusicBrainz)."""
    encoding = (headers.get("Content-Encoding") or "").lower() if headers is not None else ""
    if raw and zlib is not None and encoding in ("gzip", "x-gzip"):
        return zlib.decompress(raw, 16 + zlib.MAX_WBITS)
    return raw


def http_call(method, url, headers=None, body=None, timeout=30):
    """Renvoie (statut, en-têtes, octets). Lève NETWORK_ERRORS si le réseau lâche."""
    headers = dict(headers or {})
    headers.setdefault("User-Agent", USER_AGENT)
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=SSL_CONTEXT) as response:
            status, answer, raw = response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        try:
            raw = _inflate(error.headers, error.read())
        except Exception:
            raw = b""
        return error.code, error.headers, raw
    try:
        return status, answer, _inflate(answer, raw)
    except Exception:       # réponse coupée en route
        raise OSError("réponse compressée illisible")


def network_reason(error):
    reason = getattr(error, "reason", None) or error
    if isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason):
        if sys.platform == "darwin":
            return ("certificats de sécurité manquants. Sur Mac, ouvre le dossier Applications > "
                    "Python 3.x et lance « Install Certificates.command », puis relance l'appli")
        return ("certificat de sécurité refusé (un antivirus ou un proxy qui inspecte les connexions "
                "sécurisées peut en être la cause)")
    return str(reason) or error.__class__.__name__


def parse_json(raw):
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None


class RateLimiter(object):
    """Espace les requêtes d'au moins `interval` secondes (partagé entre fils)."""

    def __init__(self, interval):
        self.interval = interval
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next)
            self._next = slot + self.interval
        delay = slot - now
        if delay > 0:
            time.sleep(delay)


# ---------------------------------------------------------------------------
# Spotify
# ---------------------------------------------------------------------------

class SpotifyError(Exception):
    """Erreur avec un message en français, affichable tel quel."""

    def __init__(self, message, status=None, kind=None):
        Exception.__init__(self, message)
        self.status = status
        self.kind = kind


class Spotify(object):
    def __init__(self, session_path):
        self._path = session_path
        self._lock = threading.RLock()
        self._pending = {}
        self._items_word = "items"
        self._limiter = RateLimiter(SPOTIFY_INTERVAL)     # on ménage Spotify : 5 requêtes par seconde au plus
        data = read_json(session_path, {})
        self.client_id = data.get("client_id") or ""
        self._refresh = data.get("refresh_token") or ""
        self._access = data.get("access_token") or ""
        self._expires = float(data.get("expires_at") or 0)
        self.user = None

    # --- configuration / session
    def _save(self):
        try:
            write_json(self._path, {
                "client_id": self.client_id, "refresh_token": self._refresh,
                "access_token": self._access, "expires_at": self._expires,
            }, private=True)
        except OSError as error:      # la session reste valable en mémoire pour cette utilisation
            log("session non enregistrée : %s" % error)

    def set_client_id(self, client_id):
        with self._lock:
            if client_id != self.client_id:
                self._refresh = self._access = ""
                self._expires = 0
                self.user = None
            self.client_id = client_id
            self._save()

    @property
    def connected(self):
        return bool(self.client_id and (self._refresh or self._access))

    def logout(self):
        with self._lock:
            self._refresh = self._access = ""
            self._expires = 0
            self.user = None
            self._save()

    # --- connexion (Authorization Code + PKCE)
    def authorize_url(self, redirect_uri):
        verifier = secrets.token_urlsafe(72)[:96]
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        state = secrets.token_urlsafe(18)
        with self._lock:
            now = time.time()
            self._pending = {k: v for k, v in self._pending.items() if now - v[2] < 900}
            self._pending[state] = (verifier, redirect_uri, now)
        query = urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": redirect_uri,
            "state": state, "scope": SCOPES, "code_challenge_method": "S256",
            "code_challenge": challenge,
        })
        return "%s/authorize?%s" % (SPOTIFY_ACCOUNTS, query)

    def _token_request(self, fields):
        body = urllib.parse.urlencode(fields).encode("ascii")
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
        try:
            status, _, raw = http_call("POST", SPOTIFY_ACCOUNTS + "/api/token", headers, body)
        except NETWORK_ERRORS as error:
            raise SpotifyError("Impossible de joindre Spotify : %s." % network_reason(error),
                               kind="network")
        return status, parse_json(raw) or {}

    def _store_tokens(self, payload):
        self._access = payload.get("access_token") or ""
        self._expires = time.time() + float(payload.get("expires_in") or 3600)
        if payload.get("refresh_token"):
            self._refresh = payload["refresh_token"]
        self._save()

    def finish_login(self, code, state):
        with self._lock:
            pending = self._pending.pop(state, None)
        if not pending:
            raise SpotifyError("La connexion n'a pas pu être vérifiée. Relance-la depuis l'application.",
                               kind="auth")
        verifier, redirect_uri, _ = pending
        status, payload = self._token_request({
            "client_id": self.client_id, "grant_type": "authorization_code", "code": code,
            "redirect_uri": redirect_uri, "code_verifier": verifier,
        })
        if status != 200 or not payload.get("access_token"):
            detail = payload.get("error_description") or payload.get("error") or "erreur %s" % status
            log("connexion refusée : %s %s" % (status, detail))
            raise SpotifyError("Spotify a refusé la connexion (%s)." % detail, kind="auth")
        with self._lock:
            self._store_tokens(payload)
            self.user = None
        log("connexion réussie")

    def token(self, force=False):
        with self._lock:
            if not self.connected:
                raise SpotifyError("Tu n'es pas connecté à Spotify.", kind="auth")
            if not force and self._access and time.time() < self._expires - 60:
                return self._access
            if not self._refresh:
                self._access = ""
                raise SpotifyError("Ta session Spotify a expiré : reconnecte-toi.", kind="auth")
            status, payload = self._token_request({
                "client_id": self.client_id, "grant_type": "refresh_token",
                "refresh_token": self._refresh,
            })
            if status == 200 and payload.get("access_token"):
                self._store_tokens(payload)
                return self._access
            error = payload.get("error") or ""
            log("renouvellement du jeton refusé : %s %s" % (status, error))
            if error == "invalid_grant":
                self.logout()
                raise SpotifyError("Ta session Spotify a expiré : reconnecte-toi.", kind="auth")
            if error == "invalid_client":
                raise SpotifyError("Spotify ne reconnaît pas le Client ID. Vérifie-le dans les réglages.",
                                   kind="config")
            raise SpotifyError("Spotify n'a pas pu renouveler la session (erreur %s). Réessaie." % status,
                               kind="network")

    # --- appels à l'API
    @staticmethod
    def _explain(status, payload, raw):
        message = ""
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                message = error.get("message") or ""
            elif isinstance(error, str):
                message = payload.get("error_description") or error
        if not message:
            message = (raw or b"").decode("utf-8", "replace").strip()[:200]
        low = message.lower()
        if status == 403 and "premium" in low:
            return ("Spotify exige un abonnement Premium sur le compte qui a créé l'application "
                    "(règle Spotify depuis 2026). Sans Premium, Spotify bloque tout accès.")
        if status == 403 and ("not registered" in low or "user may not be registered" in low):
            return ("Ce compte Spotify n'est pas autorisé à utiliser ton application. Connecte-toi avec "
                    "le compte qui a créé l'application, ou ajoute ce compte dans « User Management » "
                    "sur le tableau de bord développeur Spotify.")
        if status == 403 and "scope" in low:
            return "Autorisation insuffisante : déconnecte-toi puis reconnecte-toi à Spotify."
        if status == 401:
            return "Ta session Spotify a expiré : reconnecte-toi."
        return "Spotify a répondu une erreur %s%s" % (status, " : " + message if message else "")

    def api(self, method, path, params=None, body=None):
        url = path if path.startswith(("http://", "https://")) else SPOTIFY_API + path
        if not url.startswith(SPOTIFY_API):
            raise SpotifyError("Adresse inattendue renvoyée par Spotify.")
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        safe_to_repeat = method == "GET"
        refreshed = False
        rate_tries = 0
        net_tries = 0
        short = "%s %s" % (method, url[len(SPOTIFY_API):].split("?")[0])
        while True:
            headers = {"Authorization": "Bearer " + self.token(), "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            self._limiter.wait()
            try:
                status, response_headers, raw = http_call(method, url, headers, data)
            except NETWORK_ERRORS as error:
                net_tries += 1
                log("%s -> panne réseau (%s)" % (short, network_reason(error)))
                if not safe_to_repeat or net_tries > 4:
                    raise SpotifyError("Impossible de joindre Spotify : %s." % network_reason(error),
                                       kind="network")
                time.sleep(min(2 ** net_tries, 15))
                continue
            payload = parse_json(raw)
            if 200 <= status < 300:
                return payload
            log("%s -> %s %s" % (short, status, (raw or b"")[:200].decode("utf-8", "replace")))
            if status == 401 and not refreshed:
                refreshed = True
                self.token(force=True)
                continue
            if status == 429:
                reason = ""
                if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                    reason = payload["error"].get("reason") or ""
                try:
                    retry_after = int(float(response_headers.get("Retry-After") or 1))
                except (TypeError, ValueError):
                    retry_after = 1
                if reason == "QUOTA_EXCEEDED" or retry_after > 120:
                    minutes = max(1, int(round(retry_after / 60.0)))
                    raise SpotifyError("Spotify limite temporairement ton application (quota atteint). "
                                       "Réessaie dans environ %d minute%s." % (minutes, "s" if minutes > 1 else ""),
                                       status=429, kind="quota")
                rate_tries += 1
                if rate_tries > 6:
                    raise SpotifyError("Spotify reçoit trop de requêtes pour l'instant. Réessaie dans "
                                       "quelques minutes.", status=429, kind="quota")
                time.sleep(retry_after + 0.5)
                continue
            if status >= 500:
                net_tries += 1
                if not safe_to_repeat or net_tries > 4:
                    raise SpotifyError("Spotify a un problème de son côté (erreur %s). Réessaie dans un "
                                       "instant." % status, status=status, kind="server")
                time.sleep(min(2 ** net_tries, 15))
                continue
            kind = "auth" if status == 401 else None
            raise SpotifyError(self._explain(status, payload, raw), status=status, kind=kind)

    def _paged(self, path, limits, on_page=None):
        limit_index = 0
        offset = 0
        collected = []
        while True:
            try:
                page = self.api("GET", path, {"limit": limits[limit_index], "offset": offset}) or {}
            except SpotifyError as error:
                if error.status == 400 and offset == 0 and limit_index + 1 < len(limits):
                    limit_index += 1
                    continue
                raise
            items = page.get("items") or []
            collected.extend(items)
            offset += len(items)
            total = page.get("total")
            if on_page:
                on_page(len(items), total)
            if not items:
                break
            if isinstance(total, int):
                if offset >= total:
                    break
            elif not page.get("next"):
                break
        return collected

    # --- lecture
    def me(self):
        if self.user is None:
            data = self.api("GET", "/me") or {}
            images = data.get("images") or []
            self.user = {
                "id": data.get("id") or "",
                "name": data.get("display_name") or data.get("id") or "",
                "image": images[-1].get("url") if images and isinstance(images[-1], dict) else None,
            }
        return self.user

    def playlists(self):
        result = []
        for item in self._paged("/me/playlists", [50, 20, 10]):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            counts = item.get("items") if isinstance(item.get("items"), dict) else item.get("tracks")
            counts = counts if isinstance(counts, dict) else {}
            owner = item.get("owner") or {}
            images = [i for i in (item.get("images") or []) if isinstance(i, dict) and i.get("url")]
            result.append({
                "id": item["id"],
                "name": item.get("name") or "(sans nom)",
                "owner_id": owner.get("id") or "",
                "owner_name": owner.get("display_name") or owner.get("id") or "",
                "collaborative": bool(item.get("collaborative")),
                # Spotify renvoie la description avec ses caractères spéciaux encodés (&amp;, &#x27;...)
                "description": html.unescape(str(item.get("description") or "")).strip(),
                "total": counts.get("total") if isinstance(counts.get("total"), int) else None,
                "image": images[-1]["url"] if images else None,
                "url": (item.get("external_urls") or {}).get("spotify")
                       or "https://open.spotify.com/playlist/" + item["id"],
            })
        return result

    @staticmethod
    def _track_from(entry):
        """Extrait un titre d'un élément de playlist. Renvoie (titre, raison d'ignorer)."""
        if not isinstance(entry, dict):
            return None, "vides"
        obj = entry.get("item")
        if not isinstance(obj, dict):
            obj = entry.get("track")     # ancien format (« track » peut aussi être un booléen)
        if not isinstance(obj, dict):
            return None, "vides"
        if obj.get("type") not in (None, "track"):
            return None, "podcasts"
        if entry.get("is_local") or obj.get("is_local") or not obj.get("id"):
            return None, "fichiers_locaux"
        artists = [{"id": a.get("id"), "name": a.get("name") or "?"}
                   for a in (obj.get("artists") or []) if isinstance(a, dict)]
        isrc = ((obj.get("external_ids") or {}).get("isrc") or "").upper().replace("-", "").strip()
        return {
            "id": obj["id"],
            "uri": obj.get("uri") or "spotify:track:" + obj["id"],
            "name": obj.get("name") or "",
            "artists": artists,
            "album": (obj.get("album") or {}).get("name") or "",
            "isrc": isrc or None,
        }, None

    def _collect(self, raw):
        tracks, skipped = [], Counter()
        for entry in raw:
            track, why = self._track_from(entry)
            if track:
                tracks.append(track)
            else:
                skipped[why] += 1
        return tracks, skipped

    def playlist_tracks(self, playlist_id, on_page=None):
        quoted = urllib.parse.quote(playlist_id, safe="")
        try:
            raw = self._paged("/playlists/%s/%s" % (quoted, self._items_word), [100, 50, 20], on_page)
        except SpotifyError as error:
            if error.status not in (404, 405) or self._items_word != "items":
                raise
            try:
                raw = self._paged("/playlists/%s/tracks" % quoted, [100, 50, 20], on_page)
            except SpotifyError:
                raise error
            self._items_word = "tracks"
        return self._collect(raw)

    def liked_tracks(self, on_page=None):
        return self._collect(self._paged("/me/tracks", [50, 20], on_page))

    def liked_total(self):
        page = self.api("GET", "/me/tracks", {"limit": 1}) or {}
        return page.get("total") if isinstance(page.get("total"), int) else None

    # --- écriture
    def create_playlist(self, name, public=False):
        body = {"name": name, "description": PLAYLIST_DESCRIPTION, "public": bool(public)}
        try:
            return self.api("POST", "/me/playlists", body=body) or {}
        except SpotifyError as error:
            if error.status in (404, 405) and self.user and self.user.get("id"):
                path = "/users/%s/playlists" % urllib.parse.quote(self.user["id"], safe="")
                return self.api("POST", path, body=body) or {}
            raise

    def add_tracks(self, playlist_id, uris):
        quoted = urllib.parse.quote(playlist_id, safe="")
        try:
            self.api("POST", "/playlists/%s/%s" % (quoted, self._items_word), body={"uris": list(uris)})
        except SpotifyError as error:
            if error.status not in (404, 405) or self._items_word != "items":
                raise
            self.api("POST", "/playlists/%s/tracks" % quoted, body={"uris": list(uris)})
            self._items_word = "tracks"


# ---------------------------------------------------------------------------
# Sources de genres : Deezer et MusicBrainz
# ---------------------------------------------------------------------------

_TITLE_EXTRA = re.compile(r"\s*[\(\[](feat|ft|avec|with)\.?[^\)\]]*[\)\]]|\s+-\s+.*$", re.I)


class Deezer(object):
    """Genres d'un artiste d'après ses albums. Pas de clé ni de compte nécessaires."""

    def __init__(self):
        self.limiter = RateLimiter(DEEZER_INTERVAL)
        self._genre_names = {}
        self._genre_lock = threading.Lock()

    def _get(self, path, params=None):
        """Renvoie le JSON ({} si Deezer n'a rien), ou None si le service est injoignable."""
        url = DEEZER_API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        for attempt in range(5):
            self.limiter.wait()
            try:
                status, _, raw = http_call("GET", url, {"User-Agent": USER_AGENT, "Accept-Language": "fr"}, timeout=20)
            except NETWORK_ERRORS:
                time.sleep(1 + attempt)
                continue
            data = parse_json(raw)
            if status >= 500 or data is None:
                time.sleep(1 + attempt)
                continue
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                if data["error"].get("code") == 4:      # quota : trop de requêtes
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return {}
            return data if isinstance(data, dict) else {}
        return None

    def _genre_name(self, genre_id):
        """Nom d'un genre Deezer (liste chargée une fois, complétée à la demande)."""
        with self._genre_lock:
            if not self._genre_names:
                listing = self._get("/genre") or {}
                for item in listing.get("data") or []:
                    if isinstance(item, dict) and item.get("id") and item.get("name"):
                        self._genre_names[item["id"]] = item["name"]
            if genre_id not in self._genre_names:
                data = self._get("/genre/%d" % genre_id)
                if data is None:
                    return None
                self._genre_names[genre_id] = data.get("name") or ""
            return self._genre_names[genre_id]

    def _artist_id(self, artist_name, tracks):
        """Cherche l'artiste sur Deezer. Renvoie (identifiant ou None, service joint ?)."""
        wanted = genres.name_key(artist_name)
        reached = False
        # 1. Par le code ISRC d'un de ses titres : aucune confusion possible entre homonymes.
        for track in [t for t in tracks if t.get("isrc")][:2]:
            data = self._get("/track/isrc:%s" % urllib.parse.quote(track["isrc"], safe=""))
            if data is None:
                continue
            reached = True
            people = [p for p in [data.get("artist")] + list(data.get("contributors") or [])
                      if isinstance(p, dict) and p.get("id")]
            for person in people:
                if genres.name_key(person.get("name")) == wanted:
                    return person["id"], True
            # Un seul artiste principal, au nom presque identique : c'est lui, écrit autrement.
            mains = {p["id"]: genres.name_key(p.get("name")) for p in people if p.get("role") in (None, "Main")}
            if len(mains) == 1:
                main_id, main_key = next(iter(mains.items()))
                if main_key and wanted and (main_key in wanted or wanted in main_key):
                    return main_id, True
        # 2. Par son nom : parmi les homonymes exacts, le plus suivi.
        data = self._get("/search/artist", {"q": artist_name, "limit": 10})
        if data is not None:
            reached = True
            exact = [a for a in data.get("data") or [] if isinstance(a, dict) and a.get("id")
                     and genres.name_key(a.get("name")) == wanted]
            if exact:
                return max(exact, key=lambda a: a.get("nb_fan") or 0)["id"], True
        # 3. Par un de ses titres (nom écrit différemment sur Deezer).
        for track in tracks[:1]:
            title = _TITLE_EXTRA.sub("", track.get("name") or "").strip()
            data = self._get("/search", {"q": "%s %s" % (artist_name, title), "limit": 5})
            if data is None:
                continue
            reached = True
            for found in data.get("data") or []:
                artist = found.get("artist") if isinstance(found, dict) else None
                found_key = genres.name_key((artist or {}).get("name"))
                if found_key and artist.get("id") and (found_key in wanted or wanted in found_key):
                    return artist["id"], True
        return None, reached

    def artist_genres(self, artist_name, tracks):
        """Genres des albums de l'artiste, du plus fréquent au moins fréquent.

        Renvoie [[nom du genre, nombre d'albums], ...] ([] si rien trouvé), ou None si
        Deezer est injoignable. Le genre majoritaire sur toute la discographie est bien
        plus fiable que celui d'un seul album (bande originale, featuring...).
        """
        artist_id, reached = self._artist_id(artist_name, tracks)
        if not artist_id:
            return [] if reached else None
        data = self._get("/artist/%s/albums" % artist_id, {"limit": 100})
        if data is None:
            return None
        counts = Counter()
        for album in data.get("data") or []:
            genre_id = album.get("genre_id") if isinstance(album, dict) else None
            if isinstance(genre_id, int) and genre_id > 0:
                counts[genre_id] += 1
        result = []
        for genre_id, count in counts.most_common(5):
            name = self._genre_name(genre_id)
            if name:
                result.append([name, count])
        return result


# --- MusicBrainz : une requête par seconde au maximum, mais chacune porte sur un paquet d'artistes
MB_WINDOW = 40        # artistes traités ensemble, les plus présents d'abord
MB_URL_BATCH = 40     # pages d'artistes Spotify par requête
MB_ISRC_BATCH = 40    # codes ISRC par requête
MB_ID_BATCH = 50      # identifiants d'artistes par requête
MB_NAME_BATCH = 8     # noms d'artistes par requête
MB_ISRC_FIRST = 2     # codes ISRC essayés d'abord pour chaque artiste...
MB_ISRC_MORE = 4      # ...et ceux essayés ensuite si les premiers n'ont rien donné
MB_PAGE = 100         # résultats par réponse (le maximum accepté)
MB_HOMONYMS = 25      # fiches gardées au plus pour un même nom
MB_GIVE_UP = 2        # requêtes restées sans réponse à la suite avant d'abandonner
MB_REFUSALS = 4       # requêtes refusées à la suite avant d'abandonner
SPOTIFY_ARTIST_URL = "https://open.spotify.com/artist/"
_SPOTIFY_ID = re.compile(r"^[0-9A-Za-z]{22}$")
_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$")
_MBID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")


def _exact_key(name):
    """Clé pour reconnaître exactement un nom d'artiste.

    Les noms sans aucune lettre latine (japonais, cyrillique, arabe...) n'ont pas de clé
    « latine » : on compare alors le nom lui-même, sinon ils se ressembleraient tous.
    """
    key = genres.name_key(name)
    if key:
        return key
    text = genres.normalize(name) or str(name or "").casefold()
    return "=" + "".join(text.split())


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class MusicBrainz(object):
    """Étiquettes de genre et pays des artistes.

    MusicBrainz n'accepte qu'une requête par seconde : on regroupe donc les artistes.
    Paquet après paquet, les artistes les plus présents d'abord :
      1. on les retrouve par leur page Spotify (un lien direct, sans confusion entre homonymes) ;
      2. sinon par le code ISRC de leurs titres ;
      3. on demande les fiches (étiquettes, pays) de tous ceux qu'on a retrouvés.
    À la fin, 4. on cherche les autres par leur nom, plusieurs noms à la fois.
    """

    def __init__(self):
        self.limiter = RateLimiter(MUSICBRAINZ_INTERVAL)
        self.requests = 0       # questions posées (pour estimer le temps restant)
        self.seconds = 0.0      # temps passé à les poser, attentes comprises
        self.down = 0           # questions restées sans réponse, à la suite
        self.refusals = 0       # questions refusées, à la suite
        self.refused = False    # la dernière question a-t-elle été refusée ?

    # --- une question
    def _halted(self, stop):
        return ((stop is not None and stop.is_set())
                or self.down >= MB_GIVE_UP or self.refusals >= MB_REFUSALS)

    @staticmethod
    def _pause(seconds, stop):
        if stop is None:
            time.sleep(seconds)
        else:
            stop.wait(seconds)      # on n'attend pas pour rien si l'arrêt est demandé

    def _get(self, path, params, stop=None):
        """Renvoie le JSON ({} si introuvable), ou None si la question n'a pas eu de réponse."""
        self.refused = False
        if self._halted(stop):
            return None
        url = "%s%s?%s" % (MUSICBRAINZ_API, path, urllib.parse.urlencode(params))
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if zlib is not None:
            headers["Accept-Encoding"] = "gzip"      # les réponses groupées sont volumineuses
        started = time.monotonic()
        try:
            for attempt in range(5):
                if stop is not None and stop.is_set():
                    return None
                self.limiter.wait()
                try:
                    status, _, raw = http_call("GET", url, headers, timeout=40)
                except NETWORK_ERRORS:
                    self._pause(MUSICBRAINZ_PAUSE * (1 + attempt), stop)
                    continue
                if status in (429, 503) or status >= 500:      # MusicBrainz demande de ralentir
                    self._pause(MUSICBRAINZ_PAUSE * (1 + attempt), stop)
                    continue
                data = parse_json(raw)
                if status == 200 and not isinstance(data, dict):   # réponse coupée en route
                    self._pause(MUSICBRAINZ_PAUSE * (1 + attempt), stop)
                    continue
                if status in (200, 404):
                    self.down = self.refusals = 0
                    return data if status == 200 else {}
                self.refused = True                            # inutile d'insister
                self.refusals += 1
                log("MusicBrainz a refusé une question (HTTP %s) sur %s" % (status, path))
                return None
            self.down += 1
            return None
        finally:
            self.requests += 1
            self.seconds += time.monotonic() - started

    @staticmethod
    def _card(artist):
        tags = sorted((t for t in (artist.get("tags") or []) if isinstance(t, dict) and t.get("name")),
                      key=lambda t: -(t.get("count") or 0))[:15]
        return {
            "id": artist.get("id") or "", "n": artist.get("name") or "",
            "s": artist.get("score") or 100, "p": artist.get("country") or "",
            "z": (artist.get("area") or {}).get("name") or "",
            "d": artist.get("disambiguation") or "",
            "t": [[t["name"], t.get("count") or 0] for t in tags], "m": 1,
        }

    # --- 1. par la page Spotify
    def _links(self, spotify_ids, stop):
        """Artistes MusicBrainz reliés à ces pages d'artistes Spotify : {id Spotify: [id MusicBrainz]}.

        Renvoie None si le service n'a pas répondu.
        """
        params = [("resource", SPOTIFY_ARTIST_URL + spotify_id) for spotify_id in spotify_ids]
        data = self._get("/url", params + [("inc", "artist-rels"), ("fmt", "json")], stop)
        if data is None:
            return None
        # plusieurs adresses demandées : une liste ; une seule : sa fiche, directement
        entries = data.get("urls") if isinstance(data.get("urls"), list) else [data]
        links = {}
        for entry in entries:
            resource = entry.get("resource") if isinstance(entry, dict) else None
            if not isinstance(resource, str) or not resource.startswith(SPOTIFY_ARTIST_URL):
                continue
            found = links.setdefault(resource[len(SPOTIFY_ARTIST_URL):], [])
            for relation in entry.get("relations") or []:
                artist = relation.get("artist") if isinstance(relation, dict) else None
                if not isinstance(artist, dict) or relation.get("ended"):
                    continue
                if _MBID.match(str(artist.get("id") or "")) and artist["id"] not in found:
                    found.append(artist["id"])
        return links

    # --- 2. par les codes ISRC
    def _recordings(self, codes, stop):
        """Enregistrements qui portent un de ces codes ISRC, ou None si le service n'a pas répondu."""
        query = " OR ".join("isrc:" + code for code in codes)
        found = []
        for _ in range(4):      # un même code est parfois porté par plusieurs enregistrements
            params = {"query": query, "fmt": "json", "limit": MB_PAGE}
            if found:
                params["offset"] = len(found)
            data = self._get("/recording", params, stop)
            if data is None:
                return None
            page = [r for r in data.get("recordings") or [] if isinstance(r, dict)]
            found.extend(page)
            if not page or len(found) >= _int(data.get("count")):
                break
        return found

    @staticmethod
    def _credited(recording, wanted):
        """Artiste crédité sur cet enregistrement : (identifiant, porte-t-il le nom cherché ?)."""
        credits = [c for c in recording.get("artist-credit") or [] if isinstance(c, dict)]
        people = [(c, c["artist"] if isinstance(c.get("artist"), dict) else {}) for c in credits]
        for credit, artist in people:
            names = [credit.get("name"), artist.get("name")]
            names += [a.get("name") for a in artist.get("aliases") or [] if isinstance(a, dict)]
            if any(_exact_key(n) == wanted for n in names if n):
                return artist.get("id"), True
        if len(people) == 1:        # un seul artiste, sous un autre nom : gardé en dernier recours
            return people[0][1].get("id"), False
        return None, False

    def _identify(self, window, stop):
        """Retrouve les artistes de ce paquet : remplit « ids » (et « loose », le dernier recours)."""
        # 1. Par leur page Spotify.
        pages = []
        for item in window:
            if item["spotify"] and item["spotify"] not in pages:
                pages.append(item["spotify"])
        for start in range(0, len(pages), MB_URL_BATCH):
            chunk = pages[start:start + MB_URL_BATCH]
            links = self._links(chunk, stop)
            for item in window:
                if item["spotify"] not in chunk:
                    continue
                if links is None:
                    item["sure"] = False
                    continue
                found = links.get(item["spotify"]) or []
                if len(found) == 1:
                    item["ids"] = found
                else:               # page partagée par des homonymes : les codes ISRC départageront
                    item["shared"] = found[:4]
        # 2. Par le code ISRC de leurs titres : d'abord les premiers codes, puis quelques autres.
        for first, last in ((0, MB_ISRC_FIRST), (MB_ISRC_FIRST, MB_ISRC_FIRST + MB_ISRC_MORE)):
            asking = {}
            for item in window:
                if not item["ids"]:
                    for code in item["isrcs"][first:last]:
                        asking.setdefault(code, []).append(item)
            codes = list(asking)
            for start in range(0, len(codes), MB_ISRC_BATCH):
                chunk = codes[start:start + MB_ISRC_BATCH]
                recordings = self._recordings(chunk, stop)
                if recordings is None:
                    for code in chunk:
                        for item in asking[code]:
                            item["sure"] = False
                    continue
                for recording in recordings:
                    carried = {str(code).upper().replace("-", "") for code in recording.get("isrcs") or []}
                    for code in chunk:
                        if code not in carried:
                            continue
                        for item in asking[code]:
                            artist_id, same_name = self._credited(recording, item["wanted"])
                            if _MBID.match(str(artist_id or "")):
                                item["votes" if same_name else "others"][artist_id] += 1
            for item in window:
                if item["ids"] or not item["votes"]:
                    continue
                best = max(item["votes"].values())
                winners = [artist_id for artist_id, count in item["votes"].items() if count == best]
                # à égalité (doublons chez MusicBrainz), on garde les fiches : le classement choisira
                item["ids"] = ([i for i in winners if i in item["shared"]] or winners)[:3]
        for item in window:
            if item["ids"]:
                continue
            if item["shared"]:
                item["ids"] = item["shared"]
            elif item["others"]:
                item["loose"] = item["others"].most_common(1)[0][0]

    # --- 3. les fiches
    def _cards(self, artist_ids, stop):
        """Fiches de ces artistes : ({identifiant: fiche}, toutes les réponses sont-elles arrivées ?)."""
        cards, complete = {}, True
        for start in range(0, len(artist_ids), MB_ID_BATCH):
            chunk = artist_ids[start:start + MB_ID_BATCH]
            data = self._get("/artist", {"query": " OR ".join("arid:" + i for i in chunk),
                                         "fmt": "json", "limit": MB_PAGE}, stop)
            if data is None:
                complete = False
                continue
            for artist in data.get("artists") or []:
                if isinstance(artist, dict) and artist.get("id") in chunk:
                    card = self._card(artist)
                    card["s"] = 100             # retrouvé par son identifiant : c'est bien lui
                    cards[artist["id"]] = card
            # La recherche a quelques heures de retard sur la base : un artiste tout juste
            # ajouté se demande à part.
            missing = [i for i in chunk if i not in cards]
            for artist_id in missing[:3]:
                full = self._get("/artist/" + artist_id, {"inc": "tags", "fmt": "json"}, stop)
                if full is None:
                    complete = False
                elif full.get("id"):
                    cards[artist_id] = self._card(full)
            if len(missing) > 3:
                complete = False
        return cards, complete

    # --- 4. par le nom
    def _name_query(self, names, stop):
        """Une question pour plusieurs noms : ({nom: [fiches à ce nom exact]}, a-t-on tout vu ?).

        Renvoie (None, False) si le service n'a pas répondu.
        """
        parts = []
        for name in names:
            phrase = name.replace("\\", "\\\\").replace('"', '\\"')
            parts.append('artist:"%s" OR alias:"%s"' % (phrase, phrase))
        # 100 résultats même pour un seul nom : pour un nom courant, les artistes qui le portent
        # exactement ne sont pas toujours dans les 25 premiers.
        data = self._get("/artist", {"query": " OR ".join(parts), "fmt": "json", "limit": MB_PAGE}, stop)
        if data is None:
            return None, False
        artists = [a for a in data.get("artists") or [] if isinstance(a, dict)]
        found = {name: [] for name in names}
        by_key = {_exact_key(name): name for name in names}
        for artist in artists:
            labels = [artist.get("name")] + [a.get("name") for a in (artist.get("aliases") or [])
                                              if isinstance(a, dict)]
            for key in {_exact_key(label) for label in labels if label}:
                if key in by_key and len(found[by_key[key]]) < MB_HOMONYMS:
                    found[by_key[key]].append(self._card(artist))
        return found, len(names) == 1 or _int(data.get("count")) <= len(artists)

    def _names(self, names, stop):
        """Fiches qui portent exactement chacun de ces noms : {nom: [fiches]}.

        On pose la question pour tous les noms à la fois. Si la réponse est coupée (un nom très
        courant ramène des centaines de résultats), les noms restés sans fiche sont redemandés :
        ensemble, puis un par un. Un nom absent du résultat n'a pas pu être vérifié.
        """
        answers = {}
        found, complete = self._name_query(names, stop)
        if found is None:
            if len(names) < 2 or not self.refused:
                return answers
            rest = list(names)          # question refusée, peut-être à cause d'un seul nom
        else:
            rest = []
            for name in names:
                if found[name] or complete:
                    answers[name] = found[name]
                else:
                    rest.append(name)
            if 1 < len(rest) < len(names):      # sans les noms courants, la réponse tient souvent en entier
                found, complete = self._name_query(rest, stop)
                if found is not None:
                    for name in rest:
                        if found[name] or complete:
                            answers[name] = found[name]
                    rest = [name for name in rest if name not in answers]
        for name in rest:
            found, _ = self._name_query([name], stop)
            if found is not None:
                answers[name] = found[name]
        return answers

    @staticmethod
    def _name_batches(names):
        """Paquets d'au plus MB_NAME_BATCH noms, sans fabriquer d'adresse trop longue."""
        batch, size = [], 0
        for name in names:
            cost = 2 * len(urllib.parse.quote_plus(name)) + 40
            if batch and (len(batch) >= MB_NAME_BATCH or size + cost > 3000):
                yield batch
                batch, size = [], 0
            batch.append(name)
            size += cost
        if batch:
            yield batch

    # --- l'ensemble
    def find_artists(self, artists, on_found, stop=None, on_progress=None):
        """Cherche plusieurs artistes, les premiers de la liste d'abord.

        artists     : [{"key", "name", "spotify" (identifiant Spotify ou None), "isrcs"}, ...]
        on_found    : appelé avec (clé, fiches) dès que la réponse pour un artiste est connue ;
                      fiches vaut [] si MusicBrainz ne le connaît pas.
        on_progress : appelé avec une estimation du temps restant, en secondes.

        Un artiste pour lequel le service n'a pas répondu n'est pas signalé : on le redemandera
        une prochaine fois. Renvoie True si tout a pu être demandé, False si on s'est arrêté
        avant (arrêt demandé, ou service injoignable).
        """
        self.down = self.refusals = 0
        todo = []
        for artist in artists:
            name = str(artist.get("name") or "").strip()
            spotify = str(artist.get("spotify") or "")
            codes = []
            for code in artist.get("isrcs") or ():
                code = str(code or "").upper().replace("-", "").strip()
                if _ISRC.match(code) and code not in codes:
                    codes.append(code)
            todo.append({"key": artist["key"], "name": name, "wanted": _exact_key(name),
                         "spotify": spotify if _SPOTIFY_ID.match(spotify) else None,
                         "isrcs": codes, "ids": [], "shared": [], "loose": None, "sure": True,
                         "votes": Counter(), "others": Counter()})

        tail = []           # artistes à chercher par leur nom, à la fin
        seen = {"artists": 0, "requests": 0, "named": 0, "name_requests": 0}
        asked_before, seconds_before = self.requests, self.seconds

        def report():
            if on_progress is None:
                return
            asked = self.requests - asked_before
            pace = max(MUSICBRAINZ_INTERVAL, (self.seconds - seconds_before) / asked if asked else 1.5)
            waiting = len(todo) - seen["artists"]
            # d'après ce qu'on a observé jusqu'ici, sinon d'après des valeurs habituelles
            per_artist = seen["requests"] / float(seen["artists"]) if seen["artists"] else 0.1
            share = len(tail) / float(seen["artists"]) if seen["artists"] else 0.4
            per_name = seen["name_requests"] / float(seen["named"]) if seen["named"] else 0.3
            names_left = len(tail) - seen["named"] + waiting * share
            on_progress((waiting * per_artist + names_left * per_name) * pace)

        report()
        for start in range(0, len(todo), MB_WINDOW):
            if self._halted(stop):
                return False
            window = todo[start:start + MB_WINDOW]
            mark = self.requests
            self._identify(window, stop)
            wanted_ids = []
            for item in window:
                for artist_id in item["ids"]:
                    if artist_id not in wanted_ids:
                        wanted_ids.append(artist_id)
            cards, complete = self._cards(wanted_ids, stop)
            for item in window:
                found = [cards[i] for i in item["ids"] if i in cards]
                if found:
                    on_found(item["key"], found)
                else:
                    if item["ids"] and not complete:
                        item["sure"] = False
                    tail.append(item)
            seen["artists"] += len(window)
            seen["requests"] += self.requests - mark
            report()

        groups = {}         # des homonymes de la bibliothèque se cherchent une seule fois
        for item in tail:
            groups.setdefault(item["wanted"], []).append(item)
        labels = {group[0]["name"]: group for group in groups.values()}
        for batch in self._name_batches([name for name in labels if name]):
            if self._halted(stop):
                return False
            mark = self.requests
            answers = self._names(batch, stop)
            # Dernier recours quand personne ne porte ce nom : l'artiste crédité, seul et sous
            # un autre nom, sur un de ses titres.
            loose = []
            for name in batch:
                for item in labels[name]:
                    if answers.get(name) == [] and item["loose"] and item["loose"] not in loose:
                        loose.append(item["loose"])
            loose_cards, loose_complete = self._cards(loose, stop)
            for name in batch:
                for item in labels[name]:
                    seen["named"] += 1
                    if name not in answers:
                        continue
                    found = answers[name]
                    if not found and item["loose"]:
                        if item["loose"] in loose_cards:
                            found = [loose_cards[item["loose"]]]
                        elif not loose_complete:
                            continue
                    if found or item["sure"]:
                        on_found(item["key"], found)
            seen["name_requests"] += self.requests - mark
            report()
        for item in labels.get("", ()):         # artiste sans nom : rien à chercher
            if item["sure"]:
                on_found(item["key"], [])
        return not self._halted(stop)

    def find_artist(self, name, isrcs=(), stop=None, spotify_id=None):
        """Cherche un seul artiste. Renvoie ses fiches ([] si inconnu), ou None si injoignable."""
        answers = {}
        self.find_artists([{"key": 0, "name": name, "spotify": spotify_id, "isrcs": list(isrcs)}],
                          lambda key, cards: answers.update({key: cards}), stop)
        return answers.get(0)


class GenreCache(object):
    """Mémorise sur le disque ce qu'on a trouvé pour chaque artiste."""

    FOUND_DAYS = 180
    EMPTY_DAYS = 30
    # Depuis la version 1.1, MusicBrainz est interrogé aussi par la page Spotify de l'artiste.
    # Les réponses plus anciennes qui n'avaient rien trouvé, ou hésitaient entre des homonymes,
    # sont redemandées une fois avec cette méthode.
    METHODS = {"mb": 2}

    def __init__(self, path):
        self._path = path
        self._lock = threading.Lock()
        data = read_json(path, {})
        self._artists = data.get("artistes") if data.get("version") == 1 else {}
        if not isinstance(self._artists, dict):
            self._artists = {}
        self._dirty = 0
        self._writing = threading.Lock()     # un seul enregistrement à la fois (même fichier temporaire)

    def _fresh(self, entry, field):
        value = entry.get(field)
        if value is None:
            return False
        if (field in self.METHODS and entry.get(field + "_v") != self.METHODS[field]
                and not (isinstance(value, list) and len(value) == 1)):
            return False
        age = time.time() - float(entry.get(field + "_t") or 0)
        return age < (self.FOUND_DAYS if value else self.EMPTY_DAYS) * DAY

    def has(self, key, field):
        with self._lock:
            return self._fresh(self._artists.get(key) or {}, field)

    def get(self, key):
        with self._lock:
            entry = self._artists.get(key) or {}
            return entry.get("mb"), entry.get("dz")

    def put(self, key, name, field, value):
        with self._lock:
            entry = self._artists.setdefault(key, {})
            entry["n"] = name
            entry[field] = value
            entry[field + "_t"] = int(time.time())
            if field in self.METHODS:
                entry[field + "_v"] = self.METHODS[field]
            self._dirty += 1

    def save(self, force=False):
        with self._lock:
            if not self._dirty or (not force and self._dirty < 25):
                return
        # La copie est prise une fois son tour venu : ainsi, quand deux enregistrements se
        # croisent, ce n'est jamais le plus ancien qui est écrit en dernier.
        with self._writing:
            with self._lock:
                if not self._dirty:
                    return
                snapshot = json.loads(json.dumps(self._artists))
                self._dirty = 0
            try:
                write_json(self._path, {"version": 1, "artistes": snapshot})
            except OSError as error:
                log("cache non enregistré : %s" % error)
                with self._lock:
                    self._dirty += 1


class SortMemory(object):
    """Ce que l'appli a déjà rangé, gardé sur le disque (donnees/rangement.json).

    Sert aux passages suivants : un titre déjà rangé dans une playlist de genre n'est plus
    proposé, même si on l'en a retiré à la main depuis ; seuls les nouveaux titres le sont.
    On y garde aussi la dernière sélection (playlists cochées, réglages) pour la retrouver
    au lancement suivant, quel que soit le navigateur.
    """

    def __init__(self, path):
        self._path = path
        self._lock = threading.Lock()
        self._writing = threading.Lock()
        self._dirty = False
        self._playlists = {}        # id de playlist -> {"n": nom, "c": créée par l'appli, "t": date}
        self._tracks = {}           # id de playlist -> identifiants des titres qui y ont été rangés
        self._last = None           # dernier rangement : {"t": date, "ajoutes": n, "playlists": n}
        data = read_json(path, {})
        if not isinstance(data, dict) or data.get("version") != 1:
            data = {}
        self._selection = self._clean_selection(data.get("selection"))
        playlists = data.get("playlists")
        for playlist_id, info in (playlists.items() if isinstance(playlists, dict) else ()):
            if isinstance(playlist_id, str) and isinstance(info, dict):
                self._playlists[playlist_id] = {"n": str(info.get("n") or ""), "c": bool(info.get("c")),
                                                "t": _int(info.get("t"))}
        tracks = data.get("titres")
        for playlist_id, ids in (tracks.items() if isinstance(tracks, dict) else ()):
            if playlist_id in self._playlists and isinstance(ids, list):
                self._tracks[playlist_id] = {i for i in ids if isinstance(i, str)}
        last = data.get("dernier")
        if isinstance(last, dict) and _int(last.get("t")) > 0:
            self._last = {"t": _int(last.get("t")), "ajoutes": max(0, _int(last.get("ajoutes"))),
                          "playlists": max(0, _int(last.get("playlists")))}

    @staticmethod
    def _clean_options(value):
        value = value if isinstance(value, dict) else {}
        size = _int(value.get("taille_min")) or 8
        return {"niveau": "simple" if value.get("niveau") == "simple" else "detail",
                "taille_min": max(1, min(500, size)),
                "par_artiste": bool(value.get("par_artiste", True)),
                "ignorer_tries": bool(value.get("ignorer_tries", True))}

    @classmethod
    def _clean_selection(cls, value):
        if not isinstance(value, dict):
            return None
        sources = _clean_ids(value.get("sources"))
        targets = [t for t in _clean_ids(value.get("cibles"), allow_liked=False) if t not in sources]
        return {"sources": sources, "cibles": targets,
                "exclues": [t for t in _clean_ids(value.get("exclues"), allow_liked=False) if t not in targets],
                "detail": bool(value.get("detail", True)),
                "opts": cls._clean_options(value.get("opts"))}

    # --- la dernière sélection
    def set_selection(self, sources, targets, excluded, detail):
        with self._lock:
            options = (self._selection or {}).get("opts")
            self._selection = self._clean_selection({"sources": list(sources), "cibles": list(targets),
                                                     "exclues": list(excluded), "detail": detail,
                                                     "opts": options})
            self._dirty = True

    def set_options(self, options):
        with self._lock:
            if self._selection is None:
                return
            cleaned = self._clean_options(options)
            if cleaned != self._selection["opts"]:
                self._selection["opts"] = cleaned
                self._dirty = True

    # --- ce qui a été rangé
    def has_playlists(self):
        with self._lock:
            return bool(self._playlists)

    def knows(self, playlist_id):
        with self._lock:
            return playlist_id in self._playlists

    def note_playlist(self, playlist_id, name, created=False):
        with self._lock:
            entry = self._playlists.get(playlist_id)
            if entry is None:
                entry = self._playlists[playlist_id] = {"n": "", "c": False, "t": int(time.time())}
            entry["n"] = str(name or "")
            entry["c"] = entry["c"] or bool(created)
            self._tracks.setdefault(playlist_id, set())
            self._dirty = True

    def note_tracks(self, playlist_id, track_ids):
        with self._lock:
            if playlist_id not in self._playlists:
                return
            known = self._tracks.setdefault(playlist_id, set())
            before = len(known)
            known.update(i for i in track_ids if isinstance(i, str) and i)
            if len(known) != before:
                self._dirty = True

    def tracks_in(self, playlist_ids):
        """Titres déjà rangés par l'appli dans l'une de ces playlists."""
        with self._lock:
            found = set()
            for playlist_id in playlist_ids:
                found |= self._tracks.get(playlist_id, set())
            return found

    def keep_only(self, playlist_ids):
        """Oublie les playlists qui n'existent plus sur le compte, et ce qui y avait été rangé."""
        kept = set(playlist_ids)
        with self._lock:
            for playlist_id in [p for p in self._playlists if p not in kept]:
                del self._playlists[playlist_id]
                self._tracks.pop(playlist_id, None)
                self._dirty = True

    def note_run(self, added, playlists):
        with self._lock:
            self._last = {"t": int(time.time()), "ajoutes": int(added), "playlists": int(playlists)}
            self._dirty = True

    def summary(self):
        with self._lock:
            titles = set()
            for ids in self._tracks.values():
                titles |= ids
            return {"selection": json.loads(json.dumps(self._selection)),
                    "dernier": dict(self._last) if self._last else None,
                    "playlists": len(self._playlists), "titres": len(titles)}

    def save(self):
        # Comme pour le cache : la copie est prise une fois son tour venu, pour que le dernier
        # enregistrement écrit soit toujours le plus récent.
        with self._writing:
            with self._lock:
                if not self._dirty:
                    return
                snapshot = {"version": 1, "selection": json.loads(json.dumps(self._selection)),
                            "playlists": {p: dict(info) for p, info in self._playlists.items()},
                            "titres": {p: sorted(ids) for p, ids in self._tracks.items()},
                            "dernier": dict(self._last) if self._last else None}
                self._dirty = False
            try:
                write_json(self._path, snapshot)
            except OSError as error:
                log("mémoire du rangement non enregistrée : %s" % error)
                with self._lock:
                    self._dirty = True


# ---------------------------------------------------------------------------
# Tâches de fond
# ---------------------------------------------------------------------------

class Job(object):
    def __init__(self, kind):
        self.kind = kind
        self.phase = ""
        self.message = ""
        self.counters = {}
        self.done = False
        self.error = None
        self.result = None
        self.stop = threading.Event()
        self._lock = threading.Lock()

    def update(self, **fields):
        with self._lock:
            for key, value in fields.items():
                if key in ("phase", "message"):
                    setattr(self, key, value)
                else:
                    self.counters[key] = value

    def add(self, key, amount=1):
        with self._lock:
            self.counters[key] = self.counters.get(key, 0) + amount

    def snapshot(self):
        with self._lock:
            return {"type": self.kind, "phase": self.phase, "message": self.message,
                    "compteurs": dict(self.counters), "termine": self.done, "erreur": self.error,
                    "arret_demande": self.stop.is_set()}


class App(object):
    def __init__(self):
        self.spotify = Spotify(os.path.join(DATA_DIR, "session.json"))
        self.cache = GenreCache(os.path.join(DATA_DIR, "cache_genres.json"))
        self.memory = SortMemory(os.path.join(DATA_DIR, "rangement.json"))
        self.deezer = Deezer()
        self.musicbrainz = MusicBrainz()
        self.token = secrets.token_urlsafe(24)
        self.port = PREFERRED_PORT
        self.lock = threading.Lock()
        self.job = None
        self.playlists = None
        self.analysis = None
        self.server = None

    # --- playlists
    def load_playlists(self, refresh=False):
        if self.playlists is None or refresh:
            me = self.spotify.me()
            items = self.spotify.playlists()
            for item in items:
                item["mine"] = item["owner_id"] == me["id"]
                item["readable"] = item["mine"] or item["collaborative"]
            self.playlists = items
        self._mark_genre_playlists(self.playlists)
        return self.playlists

    def _mark_genre_playlists(self, playlists):
        """Repère les playlists de genre déjà connues : l'interface les coche d'office.

        « rangee » : l'appli y a déjà rangé des titres (c'est noté dans sa mémoire).
        « creee »  : l'appli l'a créée, peut-être avec une version précédente ou sur un autre
                     ordinateur : sa description le dit.
        « nom »    : elle porte un nom de genre que l'appli donne. Ne sert que tant que l'appli
                     n'a rien noté elle-même (premier passage, ou tri fait avec une ancienne version).
        """
        first_time = not self.memory.has_playlists()
        for item in playlists:
            reason = None
            if item.get("readable"):
                if self.memory.knows(item["id"]):
                    reason = "rangee"
                elif item.get("mine") and PLAYLIST_MARK in (item.get("description") or "").casefold():
                    reason = "creee"
                elif item.get("mine") and first_time and genres.playlist_scope(item.get("name")):
                    reason = "nom"
            item["genre"] = reason

    # --- lancement d'une tâche
    def start_job(self, kind, target, *args):
        with self.lock:
            if self.job and not self.job.done:
                raise SpotifyError("Une opération est déjà en cours. Attends qu'elle se termine.")
            job = Job(kind)
            self.job = job

        def runner():
            try:
                target(job, *args)
            except SpotifyError as error:
                log("%s : %s" % (kind, error))
                job.error = str(error)
            except Exception as error:   # on ne laisse jamais une tâche mourir en silence
                log("%s : erreur inattendue\n%s" % (kind, traceback.format_exc()))
                job.error = "Erreur inattendue : %s. Le détail est dans donnees/journal.txt." % error
            finally:
                self.cache.save(force=True)
                self.memory.save()
                job.done = True

        threading.Thread(target=runner, name="tache-" + kind, daemon=True).start()
        return job

    # --- analyse
    def _read_source(self, job, playlist_id, names):
        label = names.get(playlist_id, playlist_id)
        job.update(message="Lecture de « %s »" % label)

        def on_page(count, total):
            job.add("titres_lus", count)

        if playlist_id == LIKED:
            return self.spotify.liked_tracks(on_page)
        return self.spotify.playlist_tracks(playlist_id, on_page)

    def run_analysis(self, job, source_ids, target_ids, detail):
        playlists = self.load_playlists()
        by_id = {p["id"]: p for p in playlists}
        names = {p["id"]: p["name"] for p in playlists}
        names[LIKED] = "Titres likés"
        for playlist_id in list(source_ids) + list(target_ids):
            if playlist_id != LIKED and playlist_id not in by_id:
                raise SpotifyError("Une des playlists choisies n'existe plus. Recharge la liste.")

        expected = 0
        for playlist_id in list(source_ids) + list(target_ids):
            if playlist_id == LIKED:
                expected += self.spotify.liked_total() or 0
            else:
                expected += by_id[playlist_id].get("total") or 0
        job.update(phase="lecture", titres_lus=0, titres_total=expected)

        pool, seen, skipped = [], set(), Counter()
        for playlist_id in source_ids:
            tracks, ignored = self._read_source(job, playlist_id, names)
            skipped.update(ignored)
            for track in tracks:
                if track["id"] in seen:
                    skipped["doublons"] += 1
                else:
                    seen.add(track["id"])
                    pool.append(track)
        targets = []
        for playlist_id in target_ids:
            tracks, _ = self._read_source(job, playlist_id, names)
            targets.append({"id": playlist_id, "name": names[playlist_id], "tracks": tracks,
                            "url": by_id[playlist_id]["url"]})
        if not pool:
            raise SpotifyError("Aucun titre lisible dans ce que tu as choisi.")

        index = tri.build_artist_index([pool] + [t["tracks"] for t in targets])
        primary = sorted((k for k, e in index.items() if e["count"] > 0),
                         key=lambda k: -index[k]["count"])
        self.analysis = {"pool": pool, "targets": targets, "skipped": dict(skipped), "index": index,
                         "detail": bool(detail), "uris": {t["uri"] for t in pool}}

        dz_queue = [k for k in primary if not self.cache.has(k, "dz")]
        mb_queue = [k for k in primary if not self.cache.has(k, "mb")] if detail else []
        job.update(phase="genres", message="Recherche du genre de chaque artiste",
                   artistes=len(primary), dz_total=len(dz_queue), dz_fait=0,
                   mb_total=len(mb_queue), mb_fait=0, mb_reste_s=0)
        log("analyse : %d titres, %d artistes, %d à chercher sur Deezer, %d sur MusicBrainz"
            % (len(pool), len(primary), len(dz_queue), len(mb_queue)))

        queue_lock = threading.Lock()

        def worker(queue, field, counter, lookup):
            while not job.stop.is_set():
                with queue_lock:
                    if not queue:
                        return
                    key = queue.pop(0)
                entry = index[key]
                try:
                    value = lookup(entry)
                except Exception:
                    log("recherche %s : erreur\n%s" % (field, traceback.format_exc()))
                    value = None
                if value is not None:
                    self.cache.put(key, entry["name"], field, value)
                job.add(counter)
                self.cache.save()

        def musicbrainz_worker():
            # Les artistes les plus présents d'abord, par paquets (voir la classe MusicBrainz).
            wanted = [{"key": key, "name": index[key]["name"],
                       "spotify": None if key.startswith("n:") else key,
                       "isrcs": [t["isrc"] for t in index[key]["tracks"] if t.get("isrc")]}
                      for key in mb_queue]

            def on_found(key, cards):
                self.cache.put(key, index[key]["name"], "mb", cards)
                job.add("mb_fait")
                self.cache.save()

            try:
                self.musicbrainz.find_artists(wanted, on_found, job.stop,
                                              lambda seconds: job.update(mb_reste_s=int(seconds)))
            except Exception:
                log("recherche mb : erreur\n%s" % traceback.format_exc())
            job.update(mb_reste_s=0)
            missing = sum(1 for key in mb_queue if not self.cache.has(key, "mb"))
            if missing and not job.stop.is_set():
                log("MusicBrainz n'a pas répondu pour %d artistes sur %d" % (missing, len(mb_queue)))

        threads = [threading.Thread(
            target=worker, daemon=True,
            args=(dz_queue, "dz", "dz_fait", lambda e: self.deezer.artist_genres(e["name"], e["tracks"])))
            for _ in range(3)]
        if mb_queue:
            threads.append(threading.Thread(target=musicbrainz_worker, daemon=True))
        for thread in threads:
            thread.start()
        for thread in threads:
            while thread.is_alive():
                thread.join(0.5)
        job.update(phase="termine", message="Analyse terminée")

    def build_plan(self, options):
        analysis = self.analysis
        if not analysis:
            raise SpotifyError("Lance d'abord une analyse.")
        classes = tri.classify_all(analysis["index"], self.cache.get)
        owned = [p for p in (self.playlists or []) if p.get("mine")]
        # Ce que l'appli a déjà rangé dans ces playlists lors d'un passage précédent : laissé tel quel.
        remembered = self.memory.tracks_in([target["id"] for target in analysis["targets"]])
        plan = tri.build_plan(analysis["pool"], analysis["targets"], classes, owned, options,
                              analysis["skipped"], remembered)
        # Artistes dont le genre précis n'a pas été cherché jusqu'au bout (recherche arrêtée
        # avant la fin, ou MusicBrainz injoignable) : l'aperçu le signale.
        primary = [key for key, entry in analysis["index"].items() if entry["count"] > 0]
        plan["summary"]["artists"] = len(primary)
        plan["summary"]["artists_without_detail"] = (
            sum(1 for key in primary if not self.cache.has(key, "mb")) if analysis["detail"] else 0)
        # L'appli a-t-elle déjà rangé quelque chose ? L'aperçu parle alors de « nouveaux titres ».
        plan["summary"]["previous_run"] = self.memory.summary()["dernier"] is not None
        return plan

    # --- création des playlists
    def _add_all(self, job, playlist_id, uris, on_added=None):
        pending = list(uris)
        added = 0
        doubts = 0
        while pending:
            chunk = pending[:100]
            try:
                self.spotify.add_tracks(playlist_id, chunk)
            except SpotifyError as error:
                if error.kind not in ("network", "server") or doubts >= 3:
                    raise
                # Impossible de savoir si l'ajout est passé : on relit la playlist.
                doubts += 1
                time.sleep(3)
                present = {t["uri"] for t in self.spotify.playlist_tracks(playlist_id)[0]}
                passed = [u for u in pending if u in present]
                pending = [u for u in pending if u not in present]
                added += len(passed)
                job.add("ajoutes", len(passed))
                if on_added and passed:
                    on_added(passed)
                continue
            pending = pending[100:]
            added += len(chunk)
            job.add("ajoutes", len(chunk))
            if on_added:
                on_added(chunk)
        return added

    def run_apply(self, job, destinations, public):
        # Contenu des playlists existantes : toujours relu juste avant d'ajouter, jamais repris
        # de l'analyse (elle peut dater, ou la création a pu déjà être lancée une fois).
        known = {}
        listing = self.load_playlists(refresh=True)
        mine = {p["id"]: p for p in listing if p.get("mine") or p.get("collaborative")}
        # Mémoire du rangement : les playlists supprimées depuis sont oubliées, et chaque titre
        # rangé ici est noté, pour ne plus être proposé aux passages suivants.
        self.memory.keep_only(p["id"] for p in listing)
        analysis = self.analysis or {}
        track_ids = {t["uri"]: t["id"] for t in analysis.get("pool") or ()}

        def note(playlist_id, uris):
            self.memory.note_tracks(playlist_id, [track_ids[u] for u in uris if u in track_ids])

        by_name = {}
        for playlist in mine.values():
            if playlist.get("mine"):
                by_name.setdefault(playlist["name"].strip().casefold(), playlist)

        job.update(phase="creation", ajoutes=0, a_ajouter=sum(len(d["uris"]) for d in destinations),
                   playlists_faites=0, playlists_total=len(destinations))
        results = []
        job.result = results
        for destination in destinations:
            if job.stop.is_set():
                break
            name = destination["name"]
            uris = list(dict.fromkeys(destination["uris"]))
            playlist_id = destination.get("playlist_id")
            if playlist_id and playlist_id not in mine:
                playlist_id = None
            if not playlist_id and name.strip().casefold() in by_name:
                playlist_id = by_name[name.strip().casefold()]["id"]
            job.update(message="« %s »" % name)
            created = False
            if playlist_id:
                present = known.get(playlist_id)
                if present is None:
                    present = {t["uri"] for t in self.spotify.playlist_tracks(playlist_id)[0]}
                to_add = [u for u in uris if u not in present]
                url = mine[playlist_id]["url"]
            else:
                playlist = self.spotify.create_playlist(name, public)
                playlist_id = playlist.get("id")
                if not playlist_id:
                    raise SpotifyError("Spotify n'a pas créé la playlist « %s »." % name)
                created = True
                to_add = uris
                url = ((playlist.get("external_urls") or {}).get("spotify")
                       or "https://open.spotify.com/playlist/" + playlist_id)
                by_name.setdefault(name.strip().casefold(), {"id": playlist_id, "url": url, "name": name})
                mine[playlist_id] = {"id": playlist_id, "url": url, "name": name, "mine": True}
            entry = {"nom": name, "url": url, "creee": created, "ajoutes": 0,
                     "deja_presents": len(uris) - len(to_add)}
            results.append(entry)
            job.add("a_ajouter", -(len(uris) - len(to_add)))
            self.memory.note_playlist(playlist_id, mine[playlist_id].get("name") or name, created)
            wanted = set(to_add)
            note(playlist_id, [u for u in uris if u not in wanted])        # ceux qui y étaient déjà
            try:
                entry["ajoutes"] = self._add_all(job, playlist_id, to_add,
                                                 lambda chunk, target=playlist_id: note(target, chunk))
            finally:
                self.memory.save()
            known.setdefault(playlist_id, set()).update(to_add)
            job.add("playlists_faites")
            log("playlist « %s » : %d ajoutés, %d déjà présents%s"
                % (name, entry["ajoutes"], entry["deja_presents"], " (créée)" if created else ""))
        self.playlists = None
        if self.analysis is not None and not job.stop.is_set():
            self.analysis["applied"] = True     # l'aperçu ne correspond plus au compte
            # Les titres de la sélection déjà présents dans les playlists cochées sont rangés, eux aussi.
            pool_ids = set(track_ids.values())
            for target in analysis.get("targets") or ():
                if target["id"] in mine:
                    self.memory.note_playlist(target["id"], target["name"])
                    self.memory.note_tracks(target["id"], [t["id"] for t in target["tracks"] if t["id"] in pool_ids])
            self.memory.note_run(sum(r["ajoutes"] for r in results), len(results))
            self.memory.save()
            state = self.memory.summary()
            log("rangement noté : %d titres dans %d playlists" % (state["titres"], state["playlists"]))
        job.update(phase="termine", message="Terminé")


# ---------------------------------------------------------------------------
# Serveur local
# ---------------------------------------------------------------------------

APP = None
CLIENT_ID_FORMAT = re.compile(r"^[0-9a-fA-F]{32}$")


def _clean_ids(value, allow_liked=True):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str) and (re.match(r"^[A-Za-z0-9]{10,40}$", item) or (allow_liked and item == LIKED)):
            if item not in result:
                result.append(item)
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = "TrieurSpotify/" + VERSION

    def log_message(self, *args):   # pas de bruit dans la fenêtre noire
        pass

    # --- réponses
    def _send(self, status, body, content_type, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _error(self, message, status=400):
        self._json({"erreur": message}, status)

    def _redirect(self, location):
        self._send(302, b"", "text/plain", {"Location": location})

    def _page(self, title, message):
        html = ("<!doctype html><html lang='fr'><meta charset='utf-8'><title>%s</title>"
                "<body style='font-family:system-ui,sans-serif;background:#14121a;color:#f2eef8;"
                "max-width:34rem;margin:15vh auto;padding:0 1.5rem;line-height:1.5'>"
                "<h1 style='font-size:1.4rem'>%s</h1><p>%s</p><p><a style='color:#ffb454' href='/'>"
                "Revenir à l'application</a></p></body></html>") % (title, title, message)
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    # --- garde-fous
    def _host_ok(self):
        host = (self.headers.get("Host") or "").strip().lower()
        return host == "127.0.0.1:%d" % APP.port

    def _api_allowed(self):
        if not secrets.compare_digest(self.headers.get("X-Trieur-Jeton") or "", APP.token):
            self._error("Session de page expirée : recharge la page.", 403)
            return False
        return True

    # --- GET
    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        if not self._host_ok():
            host = (self.headers.get("Host") or "").split(":")[0].lower()
            if host == "localhost" and path == "/":
                return self._redirect("http://127.0.0.1:%d/" % APP.port)
            return self._send(403, b"Adresse non autorisee.", "text/plain; charset=utf-8")
        try:
            if path == "/":
                return self._index()
            if path == "/login":
                return self._login()
            if path == "/callback":
                return self._callback(query)
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if path.startswith("/api/"):
                if not self._api_allowed():
                    return None
                return self._api_get(path, query)
            return self._send(404, b"Introuvable.", "text/plain; charset=utf-8")
        except SpotifyError as error:
            return self._error(str(error), 401 if error.kind == "auth" else 400)
        except Exception as error:
            log("GET %s : erreur inattendue\n%s" % (path, traceback.format_exc()))
            return self._error("Erreur inattendue : %s" % error, 500)

    do_HEAD = do_GET

    def _index(self):
        try:
            with open(os.path.join(APP_DIR, "interface.html"), "r", encoding="utf-8") as handle:
                html = handle.read()
        except OSError:
            return self._send(500, "Fichier interface.html introuvable.".encode("utf-8"),
                              "text/plain; charset=utf-8")
        html = html.replace("__JETON__", APP.token)
        policy = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                  "img-src 'self' https: data:; connect-src 'self'; base-uri 'none'; "
                  "form-action 'none'; frame-ancestors 'none'")
        return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8",
                          {"Content-Security-Policy": policy})

    def _login(self):
        if not APP.spotify.client_id:
            return self._redirect("/")
        redirect_uri = "http://127.0.0.1:%d/callback" % APP.port
        return self._redirect(APP.spotify.authorize_url(redirect_uri))

    def _callback(self, query):
        error = (query.get("error") or [""])[0]
        code = (query.get("code") or [""])[0]
        state = (query.get("state") or [""])[0]
        if error or not code:
            if error == "access_denied":
                return self._page("Connexion annulée", "Tu as refusé l'accès. Tu peux réessayer quand tu veux.")
            return self._page("Connexion impossible", "Spotify a renvoyé une erreur. Relance la connexion "
                              "depuis l'application.")
        try:
            APP.spotify.finish_login(code, state)
        except SpotifyError as failure:
            return self._page("Connexion impossible", str(failure))
        APP.playlists = None
        return self._redirect("/")

    def _state(self):
        spotify = APP.spotify
        user = None
        problem = None
        if spotify.connected:
            try:
                user = spotify.me()
            except SpotifyError as error:
                problem = str(error)
        job = APP.job.snapshot() if APP.job else None
        masked = ""
        if spotify.client_id:
            masked = spotify.client_id[:4] + "…" + spotify.client_id[-4:]
        return {
            "version": VERSION,
            "configure": bool(spotify.client_id),
            "client_id": masked,
            "connecte": bool(user),
            "utilisateur": user,
            "probleme": problem,
            "uri_redirection": REGISTERED_REDIRECT,
            "memoire": APP.memory.summary(),
            "tache": job,
            "analyse_prete": bool(APP.analysis) and not APP.analysis.get("applied")
                             and not (APP.job and not APP.job.done),
        }

    def _api_get(self, path, query):
        if path == "/api/etat":
            return self._json(self._state())
        if path == "/api/playlists":
            refresh = (query.get("rafraichir") or ["0"])[0] == "1"
            playlists = APP.load_playlists(refresh)
            liked = None
            try:
                liked = APP.spotify.liked_total()
            except SpotifyError as error:
                log("titres likés illisibles : %s" % error)
            return self._json({"playlists": playlists, "likes": liked})
        if path == "/api/progression":
            job = APP.job
            data = job.snapshot() if job else None
            if job and job.kind == "application":
                data["resultat"] = job.result
            return self._json({"tache": data})
        return self._error("Adresse inconnue.", 404)

    # --- POST
    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if not self._host_ok():
            return self._send(403, b"Adresse non autorisee.", "text/plain; charset=utf-8")
        if not path.startswith("/api/") or not self._api_allowed():
            if not path.startswith("/api/"):
                self._send(404, b"Introuvable.", "text/plain; charset=utf-8")
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 8000000:
            return self._error("Requête trop volumineuse.", 413)
        raw = self.rfile.read(length) if length else b""
        body = parse_json(raw) if raw else {}
        if not isinstance(body, dict):
            return self._error("Requête illisible.")
        try:
            return self._api_post(path, body)
        except SpotifyError as error:
            return self._error(str(error), 401 if error.kind == "auth" else 400)
        except Exception as error:
            log("POST %s : erreur inattendue\n%s" % (path, traceback.format_exc()))
            return self._error("Erreur inattendue : %s" % error, 500)

    def _api_post(self, path, body):
        if path == "/api/config":
            client_id = str(body.get("client_id") or "").strip()
            if not CLIENT_ID_FORMAT.match(client_id):
                return self._error("Ce Client ID n'a pas la bonne forme : il fait 32 caractères "
                                   "(chiffres et lettres de a à f). Copie-le depuis le tableau de bord Spotify.")
            APP.spotify.set_client_id(client_id.lower())
            APP.playlists = None
            return self._json({"ok": True})
        if path == "/api/deconnexion":
            APP.spotify.logout()
            APP.playlists = None
            APP.analysis = None
            return self._json({"ok": True})
        if path == "/api/analyser":
            sources = _clean_ids(body.get("sources"))
            targets = [t for t in _clean_ids(body.get("cibles"), allow_liked=False) if t not in sources]
            if not sources:
                return self._error("Choisis au moins une playlist à trier.")
            detail = bool(body.get("detail", True))
            APP.start_job("analyse", APP.run_analysis, sources, targets, detail)
            # La sélection est gardée pour la prochaine fois (« exclues » : les playlists de genre
            # reconnues par l'appli mais décochées exprès).
            APP.memory.set_selection(sources, targets, _clean_ids(body.get("exclues"), allow_liked=False), detail)
            APP.memory.save()
            return self._json({"ok": True})
        if path == "/api/arreter":
            if APP.job and not APP.job.done:
                APP.job.stop.set()
            return self._json({"ok": True})
        if path == "/api/plan":
            if APP.job and not APP.job.done:
                return self._error("L'analyse est encore en cours.")
            plan = APP.build_plan({
                "level": body.get("niveau"), "min_size": body.get("taille_min", 8),
                "by_artist": body.get("par_artiste", True),
                "skip_sorted": body.get("ignorer_tries", True),
                "retake_removed": bool(body.get("reprendre_retires")),
            })
            APP.memory.set_options(body)
            APP.memory.save()
            return self._json(plan)
        if path == "/api/appliquer":
            if not APP.analysis:
                return self._error("Lance d'abord une analyse.")
            allowed = APP.analysis["uris"]
            destinations = []
            for item in body.get("destinations") or []:
                if not isinstance(item, dict):
                    continue
                name = re.sub(r"\s+", " ", str(item.get("nom") or "")).strip()[:100]
                uris = [u for u in (item.get("uris") or []) if isinstance(u, str) and u in allowed]
                playlist_id = item.get("playlist_id")
                if not isinstance(playlist_id, str) or not re.match(r"^[A-Za-z0-9]{10,40}$", playlist_id):
                    playlist_id = None
                if name and uris:
                    destinations.append({"name": name, "uris": uris, "playlist_id": playlist_id})
            if not destinations:
                return self._error("Il n'y a rien à créer.")
            APP.start_job("application", APP.run_apply, destinations, bool(body.get("public")))
            return self._json({"ok": True})
        if path == "/api/quitter":
            self._json({"ok": True})
            threading.Thread(target=APP.server.shutdown, daemon=True).start()
            return None
        return self._error("Adresse inconnue.", 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"


def _bind():
    wanted = os.environ.get("TRIEUR_PORT")
    ports = [int(wanted)] if wanted else list(range(PREFERRED_PORT, PREFERRED_PORT + 12)) + [0]
    last = None
    for port in ports:
        try:
            return Server(("127.0.0.1", port), Handler)
        except OSError as error:
            last = error
    raise SystemExit("Impossible de démarrer le serveur local : %s" % last)


def main():
    global APP
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")    # un caractère inconnu de la console ne doit rien casser
        except Exception:
            pass
    APP = App()
    server = _bind()
    APP.server = server
    APP.port = server.server_address[1]
    url = "http://127.0.0.1:%d/" % APP.port
    log("démarrage version %s sur %s (Python %s)" % (VERSION, url, sys.version.split()[0]))
    print("")
    print("  Trieur Spotify est lancé.")
    print("  Ouvre cette adresse dans ton navigateur si elle ne s'ouvre pas toute seule :")
    print("     " + url)
    print("")
    print("  Laisse cette fenêtre ouverte pendant que tu utilises l'application.")
    print("  Pour arrêter : bouton « Quitter » dans l'application, ou ferme cette fenêtre.")
    print("")
    if not os.environ.get("TRIEUR_SANS_NAVIGATEUR"):
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        APP.cache.save(force=True)
        server.server_close()
        print("  Trieur Spotify est arrêté. Tu peux fermer cette fenêtre.")


if __name__ == "__main__":
    main()
