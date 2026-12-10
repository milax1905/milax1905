# -*- coding: utf-8 -*-
"""Tests des recherches de genres (Deezer, MusicBrainz) contre les faux services."""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))

import faux_services  # noqa: E402

WORLD = faux_services.World()
SERVER, BASE = faux_services.start(WORLD)
DATA_DIR = tempfile.mkdtemp(prefix="trieur-sources-")
os.environ.update({
    "TRIEUR_DEEZER_API": BASE + "/dz", "TRIEUR_MUSICBRAINZ_API": BASE + "/mb",
    "TRIEUR_MB_INTERVALLE": "0", "TRIEUR_DEEZER_INTERVALLE": "0", "TRIEUR_DONNEES": DATA_DIR,
})
for _name in ("NO_PROXY", "no_proxy"):
    os.environ[_name] = ",".join(filter(None, [os.environ.get(_name), "127.0.0.1", "localhost"]))

import genres  # noqa: E402
import trieur_spotify as app  # noqa: E402


def tearDownModule():
    SERVER.shutdown()
    SERVER.server_close()
    shutil.rmtree(DATA_DIR, ignore_errors=True)


def tracks_of(name, with_isrc=True):
    return [{"name": title, "isrc": isrc if with_isrc else None}
            for title, isrc in WORLD.artists[name]["titres"]]


class DeezerLookup(unittest.TestCase):
    def setUp(self):
        self.deezer = app.Deezer()

    def test_majority_genre_of_every_artist(self):
        for name, artist in WORLD.artists.items():
            expected = artist.get("dz")
            if not expected:
                continue
            found = self.deezer.artist_genres(name, tracks_of(name))
            self.assertTrue(found, name)
            self.assertEqual(found[0][0], expected[0][0], name)
            if sum(count for _, count in expected) <= 98:      # le faux Deezer s'arrête à 100 albums
                self.assertEqual(found, expected[:5], name)

    def test_without_isrc_the_most_followed_homonym_is_used(self):
        for name in faux_services.HOMONYMS:
            found = self.deezer.artist_genres(name, tracks_of(name, with_isrc=False))
            self.assertEqual(found[0][0], "Rap/Hip Hop", name)

    def test_artist_spelled_differently_is_still_found(self):
        self.assertEqual(self.deezer.artist_genres("Queen", tracks_of("Queen"))[0][0], "Rock")
        self.assertEqual(self.deezer.artist_genres("Queen", tracks_of("Queen", with_isrc=False))[0][0], "Rock")

    def test_unknown_artist_gives_an_empty_list(self):
        self.assertEqual(self.deezer.artist_genres("Artiste Inconnu Au Bataillon", [{"name": "Titre", "isrc": None}]), [])
        self.assertEqual(self.deezer.artist_genres("Artiste Inconnu", [{"name": "Titre", "isrc": "FRZZZ0000001"}]), [])

    def test_unreachable_service_gives_none(self):
        saved = (app.DEEZER_API, app.time.sleep)
        app.DEEZER_API = "http://127.0.0.1:9/dz"       # port fermé
        app.time.sleep = lambda seconds: None
        try:
            self.assertIsNone(app.Deezer().artist_genres("Ninho", tracks_of("Ninho")))
        finally:
            app.DEEZER_API, app.time.sleep = saved


class MusicBrainzLookup(unittest.TestCase):
    def setUp(self):
        self.musicbrainz = app.MusicBrainz()

    def isrcs(self, name):
        return [isrc for _, isrc in WORLD.artists[name]["titres"] if isrc]

    def test_plain_artist(self):
        cards = self.musicbrainz.find_artist("Ninho", self.isrcs("Ninho"))
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["n"], "Ninho")
        self.assertEqual(genres.classify_artist("Ninho", cards, None)["sub"], "rap_fr")

    def test_homonym_is_resolved_with_the_isrc(self):
        cards = self.musicbrainz.find_artist("Dave", self.isrcs("Dave"))
        self.assertEqual([c["p"] for c in cards], ["GB"])

    def test_artist_missing_from_the_name_search_is_found_with_the_isrc(self):
        self.assertEqual(self.musicbrainz.find_artist("Zola", []), [])
        cards = self.musicbrainz.find_artist("Zola", self.isrcs("Zola"))
        self.assertEqual(len(cards), 1)
        self.assertEqual(genres.classify_artist("Zola", cards, None)["sub"], "rap_fr")

    def test_homonyms_without_isrc_are_all_returned(self):
        cards = self.musicbrainz.find_artist("Dave", [])
        self.assertGreater(len(cards), 1)
        # l'indice Deezer départage alors les homonymes
        self.assertEqual(genres.classify_artist("Dave", cards, [["Rap/Hip Hop", 28]])["sub"], "rap_uk")

    def test_other_name_of_the_same_artist(self):
        # « Queen » est écrit « Queen (UK) » sur le faux Deezer : un seul artiste principal, nom voisin
        found = app.Deezer()._artist_id("Queen", [{"name": "x", "isrc": self.isrcs("Queen")[0]}])
        self.assertEqual(found, (1000 + list(WORLD.artists).index("Queen"), True))

    def test_tribute_bands_are_ignored(self):
        cards = self.musicbrainz.find_artist("Ninho", [])
        self.assertTrue(all("Tribute" not in card["n"] for card in cards))

    def test_unknown_artist_gives_an_empty_list(self):
        self.assertEqual(self.musicbrainz.find_artist("Artiste Inconnu Au Bataillon", []), [])

    def test_unreachable_service_gives_none(self):
        saved = (app.MUSICBRAINZ_API, app.time.sleep)
        app.MUSICBRAINZ_API = "http://127.0.0.1:9/mb"
        app.time.sleep = lambda seconds: None
        try:
            self.assertIsNone(app.MusicBrainz().find_artist("Ninho", []))
        finally:
            app.MUSICBRAINZ_API, app.time.sleep = saved


class Cache(unittest.TestCase):
    def test_cache_remembers_and_forgets_failures(self):
        path = os.path.join(DATA_DIR, "cache-essai.json")
        cache = app.GenreCache(path)
        self.assertFalse(cache.has("a", "dz"))
        cache.put("a", "Artiste", "dz", [["Pop", 3]])
        cache.put("b", "Autre", "dz", [])
        cache.save(force=True)
        again = app.GenreCache(path)
        self.assertTrue(again.has("a", "dz"))
        self.assertTrue(again.has("b", "dz"))          # « rien trouvé » est aussi mémorisé (30 jours)
        self.assertFalse(again.has("a", "mb"))         # jamais cherché
        self.assertEqual(again.get("a"), (None, [["Pop", 3]]))
        # une réponse vide trop ancienne est redemandée
        again._artists["b"]["dz_t"] -= 40 * app.DAY
        self.assertFalse(again.has("b", "dz"))


if __name__ == "__main__":
    unittest.main()
