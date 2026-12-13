# -*- coding: utf-8 -*-
"""Test de bout en bout : la vraie appli, branchée sur de faux services.

Lance l'application dans un processus séparé, se connecte (PKCE), analyse la
bibliothèque, vérifie le plan puis crée les playlists, et contrôle le résultat
dans le faux compte Spotify.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import faux_services  # noqa: E402

APP = os.path.join(os.path.dirname(HERE), "app", "trieur_spotify.py")
CLIENT_ID = "0123456789abcdef0123456789abcdef"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Client(object):
    """Mini-navigateur pour parler à l'appli."""

    def __init__(self, base):
        self.base = base
        self.token = None

    def raw(self, method, path, body=None, headers=None, absolute=False):
        url = path if absolute else self.base + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        try:
            with OPENER.open(request, timeout=30) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read()

    def open_page(self):
        status, _, raw = self.raw("GET", "/")
        assert status == 200, status
        self.token = re.search(r'const JETON = "([^"]+)"', raw.decode("utf-8")).group(1)

    def api(self, path, body=None):
        headers = {"X-Trieur-Jeton": self.token}
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, _, raw = self.raw("POST" if body is not None else "GET", path, body, headers)
        return status, json.loads(raw.decode("utf-8"))

    def login(self):
        status, headers, _ = self.raw("GET", "/login")
        assert status == 302, status
        status, headers, _ = self.raw("GET", headers["Location"], absolute=True)   # faux Spotify
        assert status == 302, status
        status, headers, _ = self.raw("GET", headers["Location"], absolute=True)   # /callback
        assert status == 302 and headers["Location"] == "/", (status, headers)

    def wait_job(self, timeout=60):
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, data = self.api("/api/progression")
            job = data["tache"]
            if job and job["termine"]:
                return job
            time.sleep(0.1)
        raise AssertionError("la tâche ne se termine pas")


class Scenario(unittest.TestCase):
    world_options = {}

    def setUp(self):
        self.world = faux_services.World(**self.world_options)
        self.fake, self.base = faux_services.start(self.world)
        self.data_dir = tempfile.mkdtemp(prefix="trieur-test-")
        self.start_app()

    def start_app(self):
        port = free_port()
        self.process = subprocess.Popen(
            [sys.executable, APP], env=faux_services.environment(self.base, self.data_dir, port),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.client = Client("http://127.0.0.1:%d" % port)
        deadline = time.time() + 15
        while True:
            try:
                self.client.open_page()
                break
            except (OSError, AssertionError):
                if time.time() > deadline or self.process.poll() is not None:
                    raise
                time.sleep(0.1)

    def stop_app(self):
        self.process.terminate()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.process.stdout.close()

    def restart_app(self):
        """Ferme l'appli et la relance sur le même dossier de données, comme un autre jour."""
        self.stop_app()
        self.start_app()

    def tearDown(self):
        self.stop_app()
        self.fake.shutdown()
        self.fake.server_close()
        shutil.rmtree(self.data_dir, ignore_errors=True)

    # --- étapes communes
    def connect(self):
        status, _ = self.client.api("/api/config", {"client_id": CLIENT_ID})
        self.assertEqual(status, 200)
        self.client.login()

    def playlist_id(self, name):
        return self.world.find(name)["id"]

    def genre_playlists(self):
        """Les playlists de genre que l'appli reconnaît d'elle-même : {nom: raison}."""
        status, data = self.client.api("/api/playlists?rafraichir=1")
        self.assertEqual(status, 200, data)
        return {p["name"]: p["genre"] for p in data["playlists"] if p["genre"]}

    def analyse(self, sources, targets=(), detail=True, known=False):
        """known=True : comme l'interface, coche d'office les playlists de genre reconnues."""
        status, data = self.client.api("/api/playlists" + ("?rafraichir=1" if known else ""))
        self.assertEqual(status, 200, data)
        if known:
            targets = list(targets) + [p["name"] for p in data["playlists"]
                                       if p["genre"] and p["name"] not in targets and p["name"] not in sources]
        status, data = self.client.api("/api/analyser", {
            "sources": [s if s == "liked" else self.playlist_id(s) for s in sources],
            "cibles": [self.playlist_id(t) for t in targets], "detail": detail})
        self.assertEqual(status, 200, data)
        job = self.client.wait_job()
        self.assertIsNone(job["erreur"], job)
        return job

    def plan(self, **options):
        body = {"niveau": "detail", "taille_min": 8, "par_artiste": True, "ignorer_tries": True}
        body.update(options)
        status, plan = self.client.api("/api/plan", body)
        self.assertEqual(status, 200, plan)
        return plan

    def apply(self, plan):
        payload = [{"nom": d["name"], "playlist_id": d["playlist_id"],
                    "uris": [plan["tracks"][i]["u"] for i in d["tracks"]]}
                   for d in plan["destinations"] if d["tracks"]]
        status, data = self.client.api("/api/appliquer", {"destinations": payload, "public": False})
        self.assertEqual(status, 200, data)
        job = self.client.wait_job()
        self.assertIsNone(job["erreur"], job)
        return payload, job


class FullFlow(Scenario):
    def test_sort_everything_into_existing_and_new_playlists(self):
        world = self.world
        self.connect()
        status, state = self.client.api("/api/etat")
        self.assertTrue(state["connecte"])
        self.assertEqual(state["utilisateur"]["name"], "Camille")
        # scopes demandés à la connexion
        for scope in ("playlist-read-private", "playlist-modify-private", "user-library-read"):
            self.assertIn(scope, world.scope)

        status, data = self.client.api("/api/playlists")
        by_name = {p["name"]: p for p in data["playlists"]}
        self.assertTrue(by_name["Tout en vrac"]["readable"])
        self.assertFalse(by_name["Top 50 d'un inconnu"]["readable"])
        self.assertEqual(data["likes"], len(world.liked))

        before = {name: list(world.uris(name)) for name in ("Tout en vrac", "Rap FR", "Électro")}
        job = self.analyse(["Tout en vrac"], ["Rap FR", "Électro"])
        # tous les artistes ont été cherchés sur MusicBrainz, par paquets : bien moins d'une question
        # par artiste (pages Spotify, codes ISRC, fiches, puis les noms qui restent)
        artists = len(world.artists)
        self.assertEqual((job["compteurs"]["mb_fait"], job["compteurs"]["mb_total"]), (artists, artists))
        self.assertEqual(job["compteurs"]["mb_reste_s"], 0)
        asked = [path for path, _ in world.mb_calls]
        self.assertLess(len(asked), 25)
        for path in ("/url", "/recording", "/artist"):
            self.assertIn(path, asked)
        plan = self.plan()
        summary = plan["summary"]
        self.assertEqual((summary["artists"], summary["artists_without_detail"]), (artists, 0))
        self.assertFalse(summary["previous_run"])
        unique = len(world.tracks)
        self.assertEqual(summary["source_total"], unique)
        self.assertEqual(summary["skipped"]["doublons"], 5)
        self.assertEqual(summary["skipped"]["fichiers_locaux"], 1)
        self.assertEqual(summary["skipped"]["podcasts"], 1)
        self.assertEqual(summary["skipped"]["vides"], 1)
        already = len(set(before["Rap FR"]) | set(before["Électro"]))
        self.assertEqual(summary["already_sorted"], already)
        self.assertEqual(summary["to_sort"], unique - already)

        destinations = {d["name"]: d for d in plan["destinations"]}
        self.assertTrue(destinations["Rap FR"]["target"])
        self.assertGreater(len(destinations["Rap FR"]["tracks"]), 300)
        self.assertGreater(len(destinations["Électro"]["tracks"]), 100)
        for name in ("Rap US", "Metal"):
            self.assertIn(name, destinations)
            self.assertFalse(destinations[name]["existing"])
        # chaque titre a une destination et une seule
        assigned = sorted(i for d in plan["destinations"] for i in d["tracks"])
        self.assertEqual(assigned, list(range(len(plan["tracks"]))))
        # les rappeurs français connus vont bien dans « Rap FR », pas ailleurs
        rap_fr = {plan["tracks"][i]["u"] for i in destinations["Rap FR"]["tracks"]}
        for name in ("Ninho", "Werenoi", "Orelsan"):
            for track_id in world.by_artist[name]:
                uri = "spotify:track:" + track_id
                self.assertTrue(uri in rap_fr or uri in before["Rap FR"], name)

        # « Dave » a un homonyme et « Zola » est introuvable par son nom : retrouvés grâce à l'ISRC
        rap_uk = {plan["tracks"][i]["u"] for i in destinations["Rap UK"]["tracks"]}
        self.assertTrue(all("spotify:track:" + t in rap_uk for t in world.by_artist["Dave"]))
        self.assertTrue(all("spotify:track:" + t in rap_fr for t in world.by_artist["Zola"]))

        payload, job = self.apply(plan)
        # rien n'a bougé dans la playlist d'origine
        self.assertEqual(world.uris("Tout en vrac"), before["Tout en vrac"])
        # chaque destination contient exactement ce qui était prévu, sans doublon
        for item in payload:
            playlist = world.find(item["nom"])
            self.assertIsNotNone(playlist, item["nom"])
            uris = world.uris(item["nom"])
            self.assertEqual(len(uris), len(set(uris)), "doublons dans " + item["nom"])
            self.assertEqual(set(uris), set(before.get(item["nom"], [])) | set(item["uris"]))
            if item["nom"] not in before:
                self.assertFalse(playlist["public"])
                self.assertIn("Trieur Spotify", playlist["description"])
        result = {r["nom"]: r for r in job["resultat"]}
        self.assertFalse(result["Rap FR"]["creee"])
        self.assertTrue(result["Rap US"]["creee"])
        self.assertEqual(sum(r["ajoutes"] for r in job["resultat"]), summary["to_sort"])

        # relancer exactement la même demande n'ajoute rien et ne recrée rien
        count = len(world.playlists)
        status, data = self.client.api("/api/appliquer", {"destinations": payload})
        self.assertEqual(status, 200, data)
        job = self.client.wait_job()
        self.assertIsNone(job["erreur"])
        self.assertEqual(sum(r["ajoutes"] for r in job["resultat"]), 0)
        self.assertEqual(len(world.playlists), count)

        # deuxième passage complet : tout est maintenant « déjà rangé »
        self.analyse(["Tout en vrac"], [d["name"] for d in plan["destinations"] if d["tracks"]])
        again = self.plan()
        self.assertEqual(again["summary"]["to_sort"], 0)

    def test_liked_tracks_and_simple_level_without_musicbrainz(self):
        self.connect()
        self.analyse(["liked"], detail=False)
        self.assertFalse(any(path.startswith("/mb/") for _, path in self.world.calls))
        plan = self.plan(niveau="simple", taille_min=5)
        self.assertEqual(plan["summary"]["source_total"], len(self.world.liked))
        names = [d["name"] for d in plan["destinations"]]
        self.assertIn("Rap", names)
        self.assertNotIn("Rap FR", names)

    def test_musicbrainz_unavailable_then_back(self):
        world = self.world
        world.mb_down = True
        self.connect()
        job = self.analyse(["Tout en vrac"])
        # l'appli n'insiste pas : deux questions restées sans réponse (cinq essais chacune), puis elle
        # continue avec les genres larges de Deezer et signale dans l'aperçu ce qui manque
        self.assertEqual(len(world.mb_calls), 10)
        self.assertEqual(job["compteurs"]["mb_fait"], 0)
        plan = self.plan()
        artists = len(world.artists)
        self.assertEqual((plan["summary"]["artists"], plan["summary"]["artists_without_detail"]), (artists, artists))
        names = [d["name"] for d in plan["destinations"]]
        self.assertIn("Rap FR", names)          # les titres en français et le genre Deezer suffisent
        self.assertNotIn("Rap UK", names)       # mais le pays de l'artiste vient de MusicBrainz
        # « genres larges seulement » : rien à signaler
        self.assertEqual(self.plan(niveau="simple")["summary"]["artists_without_detail"], artists)
        self.analyse(["Tout en vrac"], detail=False)
        self.assertEqual(self.plan(niveau="simple")["summary"]["artists_without_detail"], 0)

        # le service revient : relancer l'analyse complète ce qui manquait, sans rien redemander à Deezer
        world.mb_down = False
        deezer = sum(1 for _, path in world.calls if path.startswith("/dz/"))
        job = self.analyse(["Tout en vrac"])
        self.assertEqual((job["compteurs"]["mb_fait"], job["compteurs"]["mb_total"]), (artists, artists))
        self.assertEqual(deezer, sum(1 for _, path in world.calls if path.startswith("/dz/")))
        plan = self.plan()
        self.assertEqual(plan["summary"]["artists_without_detail"], 0)
        self.assertIn("Rap UK", [d["name"] for d in plan["destinations"]])

    def test_genre_cache_is_reused(self):
        self.connect()
        self.analyse(["Soirée 🔥"])
        first = sum(1 for _, path in self.world.calls if path.startswith(("/mb/", "/dz/")))
        self.assertGreater(first, 0)
        self.analyse(["Soirée 🔥"])
        second = sum(1 for _, path in self.world.calls if path.startswith(("/mb/", "/dz/")))
        self.assertEqual(first, second)
        self.assertTrue(os.path.exists(os.path.join(self.data_dir, "cache_genres.json")))


class LaterRuns(Scenario):
    """Relancer l'appli plus tard : ce qui est rangé reste en place, seuls les nouveaux titres sont rangés."""

    def first_run(self):
        self.connect()
        self.analyse(["Tout en vrac"], ["Rap FR", "Électro"])
        plan = self.plan()
        payload, job = self.apply(plan)
        return plan, payload

    def test_second_run_sorts_only_the_new_tracks(self):
        world = self.world
        plan, payload = self.first_run()
        filled = {item["nom"] for item in payload} | {"Rap FR", "Électro"}

        # l'appli a noté ce qu'elle a rangé, et le retrouve après avoir été fermée
        self.restart_app()
        status, state = self.client.api("/api/etat")
        memory = state["memoire"]
        self.assertTrue(state["connecte"])
        self.assertEqual(memory["dernier"]["ajoutes"], plan["summary"]["to_sort"])
        self.assertEqual(memory["dernier"]["playlists"], len(payload))
        self.assertEqual((memory["titres"], memory["playlists"]), (plan["summary"]["source_total"], len(filled)))
        self.assertEqual(memory["selection"]["sources"], [self.playlist_id("Tout en vrac")])
        self.assertEqual(set(memory["selection"]["cibles"]), {self.playlist_id("Rap FR"), self.playlist_id("Électro")})
        self.assertEqual(memory["selection"]["opts"],
                         {"niveau": "detail", "taille_min": 8, "par_artiste": True, "ignorer_tries": True})
        # elle reconnaît les playlists qu'elle a remplies, et seulement celles-là
        flags = self.genre_playlists()
        self.assertEqual(set(flags), filled)
        self.assertEqual(set(flags.values()), {"rangee"})

        # de nouveaux titres arrivent dans la playlist en vrac
        before = {name: world.uris(name) for name in filled}
        source_before = world.uris("Tout en vrac")
        ninho = world.new_tracks("Tout en vrac", "Ninho", 3)
        daft = world.new_tracks("Tout en vrac", "Daft Punk", 2)
        stranger = world.new_tracks("Tout en vrac", "Artiste Jamais Vu", 1)
        calls = len(world.mb_calls)
        job = self.analyse(["Tout en vrac"], known=True)
        # un seul artiste inconnu à chercher : tout le reste est en mémoire
        self.assertEqual((job["compteurs"]["dz_total"], job["compteurs"]["mb_total"]), (1, 1))
        self.assertLess(len(world.mb_calls) - calls, 6)
        again = self.plan()
        summary = again["summary"]
        self.assertTrue(summary["previous_run"])
        self.assertEqual((summary["to_sort"], summary["removed_since"]), (6, 0))
        self.assertEqual(summary["already_sorted"], plan["summary"]["source_total"])
        proposed = {d["name"]: d for d in again["destinations"] if d["tracks"]}
        self.assertEqual({name: len(d["tracks"]) for name, d in proposed.items()},
                         {"Rap FR": 3, "Électro": 2, "À trier (non classé)": 1})
        self.assertTrue(proposed["Rap FR"]["target"] and proposed["Électro"]["target"])
        self.assertFalse(proposed["À trier (non classé)"]["existing"])

        payload, job = self.apply(again)
        self.assertEqual(sum(r["ajoutes"] for r in job["resultat"]), 6)
        # ce qui était rangé n'a pas bougé : mêmes titres, même ordre ; les nouveaux sont à la suite
        for name, uris in before.items():
            self.assertEqual(world.uris(name)[:len(uris)], uris, name)
        self.assertEqual(world.uris("Rap FR")[len(before["Rap FR"]):], ["spotify:track:" + t for t in ninho])
        self.assertEqual(world.uris("Électro")[len(before["Électro"]):], ["spotify:track:" + t for t in daft])
        self.assertEqual(world.uris("À trier (non classé)"), ["spotify:track:" + t for t in stranger])
        self.assertEqual(world.uris("Tout en vrac")[:len(source_before)], source_before)
        for playlist in world.playlists.values():
            if playlist["name"] != "Tout en vrac":
                uris = world.uris(playlist["name"])
                self.assertEqual(len(uris), len(set(uris)), playlist["name"])

        # troisième passage : un autre titre sans genre rejoint la playlist « À trier » qui existe
        more = world.new_tracks("Tout en vrac", "Autre Inconnu", 1)
        self.analyse(["Tout en vrac"], known=True)
        third = self.plan()
        self.assertEqual(third["summary"]["to_sort"], 1)
        self.assertEqual([(d["name"], d["target"], len(d["tracks"])) for d in third["destinations"] if d["tracks"]],
                         [("À trier (non classé)", True, 1)])
        self.apply(third)
        self.assertEqual(world.uris("À trier (non classé)"), ["spotify:track:" + t for t in stranger + more])
        # et quand il n'y a rien de nouveau, il n'y a rien à faire
        self.analyse(["Tout en vrac"], known=True)
        self.assertEqual(self.plan()["summary"]["to_sort"], 0)

    def test_tracks_taken_out_by_hand_are_not_put_back(self):
        world = self.world
        own = world.uris("Rap FR")[0].split(":")[-1]       # rangé à la main avant le premier passage
        self.first_run()
        sorted_by_app = world.uris("Rap US")[0].split(":")[-1]
        moved = world.uris("Metal")[0].split(":")[-1]
        # l'utilisateur retire deux titres de ses playlists de genre et en déplace un troisième
        world.remove_track("Rap US", sorted_by_app)
        world.remove_track("Rap FR", own)
        world.remove_track("Metal", moved)
        world.find("Rap UK")["entries"].append({"kind": "track", "id": moved})
        self.analyse(["Tout en vrac"], known=True)
        plan = self.plan()
        self.assertEqual((plan["summary"]["to_sort"], plan["summary"]["removed_since"]), (0, 2))
        # sur demande, les titres retirés sont proposés de nouveau, dans leur playlist
        again = self.plan(reprendre_retires=True)
        self.assertEqual((again["summary"]["to_sort"], again["summary"]["removed_since"]), (2, 2))
        back = {again["tracks"][i]["u"].split(":")[-1]: d["name"] for d in again["destinations"] for i in d["tracks"]}
        self.assertEqual(back, {sorted_by_app: "Rap US", own: "Rap FR"})
        # sans cette demande, rien n'est remis, même en triant tout le reste
        new = world.new_tracks("Tout en vrac", "Drake", 1)
        self.analyse(["Tout en vrac"], known=True)
        plan = self.plan()
        self.assertEqual((plan["summary"]["to_sort"], plan["summary"]["removed_since"]), (1, 2))
        self.apply(plan)
        self.assertNotIn("spotify:track:" + sorted_by_app, world.uris("Rap US"))
        self.assertNotIn("spotify:track:" + own, world.uris("Rap FR"))
        self.assertIn("spotify:track:" + new[0], world.uris("Rap US"))
        self.assertEqual(world.uris("Metal").count("spotify:track:" + moved), 0)

    def test_deleted_playlist_is_sorted_again(self):
        world = self.world
        plan, payload = self.first_run()
        status, state = self.client.api("/api/etat")
        known = state["memoire"]["playlists"]
        jazz = world.uris("Jazz")
        world.delete_playlist("Jazz")
        self.assertNotIn("Jazz", self.genre_playlists())
        self.analyse(["Tout en vrac"], known=True)
        again = self.plan()
        self.assertEqual(again["summary"]["to_sort"], len(jazz))
        proposed = [d for d in again["destinations"] if d["tracks"]]
        self.assertEqual([(d["name"], d["existing"]) for d in proposed], [("Jazz", False)])
        self.apply(again)
        self.assertEqual(sorted(world.uris("Jazz")), sorted(jazz))
        status, state = self.client.api("/api/etat")
        self.assertEqual(state["memoire"]["playlists"], known)     # l'ancienne est oubliée, la nouvelle notée

    def test_playlists_made_by_an_older_version_are_recognised(self):
        # Un tri fait avec une version qui ne notait rien : les playlists existent sur le compte,
        # mais l'appli n'a aucune mémoire. Elle les reconnaît à leur description, sinon à leur nom.
        world = self.world
        drake = world.by_artist["Drake"]
        made = world._add_playlist("Rap US", faux_services.ME, drake[:20])
        renamed = world._add_playlist("Mes sons qui bougent", faux_services.ME, world.by_artist["Metallica"][:20])
        for playlist_id in (made, renamed):
            world.playlists[playlist_id]["description"] = "Playlist rangée par genre avec le Trieur Spotify."
        world._add_playlist("divers", faux_services.ME, world.by_artist["Hans Zimmer"][:3])
        self.connect()
        self.assertEqual(self.genre_playlists(), {
            "Rap US": "creee", "Mes sons qui bougent": "creee", "divers": "nom", "Rap FR": "nom", "Électro": "nom"})
        self.analyse(["Tout en vrac"], known=True)
        plan = self.plan()
        sorted_before = set(world.uris("Rap US") + world.uris("Mes sons qui bougent") + world.uris("divers")
                            + world.uris("Rap FR") + world.uris("Électro"))
        self.assertEqual(plan["summary"]["already_sorted"], len(sorted_before))
        proposed = {d["name"]: d for d in plan["destinations"] if d["tracks"]}
        self.assertEqual(len(proposed["Rap US"]["tracks"]), 240 - 20)
        self.assertTrue(proposed["Rap US"]["target"])
        # la playlist renommée est reconnue par son contenu : le reste du metal la rejoint
        self.assertEqual(len(proposed["Mes sons qui bougent"]["tracks"]), 60 - 20)
        self.assertNotIn("Metal", proposed)
        self.apply(plan)
        # désormais l'appli a sa propre mémoire : elle ne se fie plus aux noms
        flags = self.genre_playlists()
        self.assertEqual(set(flags.values()), {"rangee"})
        self.assertIn("Mes sons qui bougent", flags)
        world._add_playlist("Jeunesse", faux_services.ME, [])
        self.assertNotIn("Jeunesse", self.genre_playlists())

    def test_without_descriptions_the_names_are_enough(self):
        world = self.world
        world.no_description = True
        made = world._add_playlist("Rap US", faux_services.ME, world.by_artist["Drake"][:20])
        world.playlists[made]["description"] = "Playlist rangée par genre avec le Trieur Spotify."
        self.connect()
        self.assertEqual(self.genre_playlists(), {"Rap US": "nom", "Rap FR": "nom", "Électro": "nom"})

    def test_choices_are_remembered(self):
        self.connect()
        soiree = self.playlist_id("Soirée 🔥")
        status, data = self.client.api("/api/analyser", {
            "sources": ["liked"], "cibles": [self.playlist_id("Rap FR")], "exclues": [soiree, "liked", 12],
            "detail": False})
        self.assertEqual(status, 200, data)
        self.client.wait_job()
        self.plan(niveau="simple", taille_min=5, par_artiste=False)
        self.restart_app()
        status, state = self.client.api("/api/etat")
        self.assertEqual(state["memoire"]["selection"], {
            "sources": ["liked"], "cibles": [self.playlist_id("Rap FR")], "exclues": [soiree], "detail": False,
            "opts": {"niveau": "simple", "taille_min": 5, "par_artiste": False, "ignorer_tries": True}})
        self.assertIsNone(state["memoire"]["dernier"])      # rien n'a encore été rangé


class Safety(Scenario):
    def test_api_needs_page_token_and_local_host(self):
        status, _, _ = self.client.raw("POST", "/api/config", {"client_id": CLIENT_ID},
                                       {"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        status, _, _ = self.client.raw("GET", "/api/etat", headers={"X-Trieur-Jeton": "faux"})
        self.assertEqual(status, 403)
        status, _, _ = self.client.raw("GET", "/", headers={"Host": "mechant.example"})
        self.assertEqual(status, 403)
        status, _, _ = self.client.raw("POST", "/api/quitter", {}, {
            "Host": "mechant.example", "X-Trieur-Jeton": self.client.token})
        self.assertEqual(status, 403)

    def test_rejects_bad_client_id_and_unknown_tracks(self):
        status, data = self.client.api("/api/config", {"client_id": "pas-un-identifiant"})
        self.assertEqual(status, 400)
        self.assertIn("32 caractères", data["erreur"])
        self.connect()
        self.analyse(["Soirée 🔥"])
        status, data = self.client.api("/api/appliquer", {"destinations": [
            {"nom": "Piège", "playlist_id": None, "uris": ["spotify:track:inconnu0000000000000000"]}]})
        self.assertEqual(status, 400)
        self.assertIsNone(self.world.find("Piège"))

    def test_callback_with_wrong_state_is_refused(self):
        status, _ = self.client.api("/api/config", {"client_id": CLIENT_ID})
        status, _, raw = self.client.raw("GET", "/callback?code=abc&state=invente")
        self.assertEqual(status, 200)
        self.assertIn("Connexion impossible", raw.decode("utf-8"))
        status, state = self.client.api("/api/etat")
        self.assertFalse(state["connecte"])

    def test_session_file_is_private_and_has_no_secret_in_log(self):
        self.connect()
        self.client.api("/api/etat")
        session = os.path.join(self.data_dir, "session.json")
        self.assertTrue(os.path.exists(session))
        if os.name != "nt":
            self.assertEqual(os.stat(session).st_mode & 0o077, 0)
        with open(os.path.join(self.data_dir, "journal.txt"), encoding="utf-8") as handle:
            journal = handle.read()
        self.assertNotIn("acces1", journal)
        self.assertNotIn("renouvellement1", journal)


class OldApiFormat(Scenario):
    """Si Spotify répond encore avec l'ancien format (avant 2026), ça marche aussi."""
    world_options = {"legacy": True, "per_artist": 6}

    def test_full_flow_on_legacy_endpoints(self):
        self.connect()
        self.analyse(["Tout en vrac"], ["Rap FR"])
        plan = self.plan(taille_min=3)
        self.assertEqual(plan["summary"]["source_total"], len(self.world.tracks))
        payload, job = self.apply(plan)
        for item in payload:
            uris = self.world.uris(item["nom"])
            self.assertEqual(len(uris), len(set(uris)))
            self.assertTrue(set(item["uris"]).issubset(uris))


class FlakySpotify(Scenario):
    """Jeton qui expire en plein travail et limitation de débit (429)."""
    world_options = {"flaky": True, "per_artist": 6}

    def test_recovers_from_expired_token_and_rate_limit(self):
        self.connect()
        self.analyse(["Tout en vrac"], ["Rap FR"])
        plan = self.plan(taille_min=3)
        payload, job = self.apply(plan)
        self.assertTrue(self.world.expired_once)
        self.assertTrue(self.world.rate_limited)
        self.assertGreater(self.world.token_count, 1)
        self.assertEqual(sum(r["ajoutes"] for r in job["resultat"]), plan["summary"]["to_sort"])


class NoPremium(Scenario):
    world_options = {"no_premium": True, "per_artist": 2}

    def test_explains_premium_requirement(self):
        self.connect()
        status, state = self.client.api("/api/etat")
        self.assertFalse(state["connecte"])
        self.assertIn("Premium", state["probleme"])


if __name__ == "__main__":
    unittest.main()
