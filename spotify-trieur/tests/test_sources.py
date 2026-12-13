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
    "TRIEUR_MB_INTERVALLE": "0", "TRIEUR_MB_PAUSE": "0", "TRIEUR_DEEZER_INTERVALLE": "0",
    "TRIEUR_DONNEES": DATA_DIR,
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


class MusicBrainzCase(unittest.TestCase):
    """Remet le faux MusicBrainz dans son état de départ après chaque test."""

    KNOBS = ("mb_down", "mb_copies")
    TABLES = ("mb_links", "mb_ended_links", "mb_no_isrc", "mb_credit", "mb_flood", "mb_twins", "mb_refused",
              "mb_cards")

    def setUp(self):
        self.musicbrainz = app.MusicBrainz()
        saved = {name: getattr(WORLD, name) for name in self.KNOBS}
        saved.update({name: type(getattr(WORLD, name))(getattr(WORLD, name)) for name in self.TABLES})
        self.addCleanup(lambda: [setattr(WORLD, name, value) for name, value in saved.items()])
        WORLD.mb_failed_once = True     # la toute première question reçoit sinon un 503 (voir plus bas)
        del WORLD.mb_calls[:]

    def isrcs(self, name):
        return [isrc for _, isrc in WORLD.artists[name]["titres"] if isrc]

    def page(self, name):
        return WORLD.artist_ids[name]

    def calls(self, path=None):
        """Questions posées au faux MusicBrainz (toutes, ou celles d'une rubrique)."""
        return [dict(pairs, _path=asked) for asked, pairs in WORLD.mb_calls if path in (None, asked)]

    def name_searches(self):
        return [call["query"] for call in self.calls("/artist") if call["query"].startswith("artist:")]

    def wanted(self, names, spotify=True, isrc=True):
        return [{"key": name, "name": name, "spotify": self.page(name) if spotify else None,
                 "isrcs": self.isrcs(name) if isrc else []} for name in names]

    def find_all(self, wanted, **options):
        answers = {}
        order = []

        def on_found(key, cards):
            self.assertNotIn(key, answers, "réponse donnée deux fois")
            answers[key] = cards
            order.append(key)

        finished = self.musicbrainz.find_artists(wanted, on_found, **options)
        return answers, order, finished


class MusicBrainzLookup(MusicBrainzCase):
    def test_plain_artist(self):
        cards = self.musicbrainz.find_artist("Ninho", self.isrcs("Ninho"))
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["n"], "Ninho")
        self.assertEqual(genres.classify_artist("Ninho", cards, None)["sub"], "rap_fr")

    def test_artist_is_found_through_its_spotify_page(self):
        cards = self.musicbrainz.find_artist("Ninho", [], spotify_id=self.page("Ninho"))
        # l'ancien lien vers un homonyme, qui n'est plus valable, est ignoré
        self.assertEqual([(c["n"], c["p"]) for c in cards], [("Ninho", "FR")])
        self.assertEqual(cards[0]["t"], WORLD.artists["Ninho"]["mb"][0]["t"])
        # une question pour la page, une pour la fiche : ni ISRC ni recherche par nom
        self.assertEqual([call["_path"] for call in self.calls()], ["/url", "/artist"])
        self.assertEqual(self.name_searches(), [])

    def test_spotify_page_wins_over_a_homonym_with_the_same_name(self):
        WORLD.mb_links[faux_services.SPOTIFY_PAGE + self.page("Dave")] = [WORLD.artists["Dave"]["mb"][0]["id"]]
        cards = self.musicbrainz.find_artist("Dave", [], spotify_id=self.page("Dave"))
        self.assertEqual([c["p"] for c in cards], ["GB"])

    def test_page_shared_by_homonyms_is_settled_by_the_isrc(self):
        both = [WORLD.homonym("Dave")["id"], WORLD.artists["Dave"]["mb"][0]["id"]]
        WORLD.mb_links[faux_services.SPOTIFY_PAGE + self.page("Dave")] = both
        cards = self.musicbrainz.find_artist("Dave", self.isrcs("Dave"), spotify_id=self.page("Dave"))
        self.assertEqual([c["p"] for c in cards], ["GB"])
        # sans code ISRC, on garde les artistes de la page : le genre Deezer les départagera
        cards = self.musicbrainz.find_artist("Dave", [], spotify_id=self.page("Dave"))
        self.assertEqual(sorted(c["p"] for c in cards), ["GB", "ZA"])
        self.assertEqual(self.name_searches(), [])
        self.assertEqual(genres.classify_artist("Dave", cards, [["Rap/Hip Hop", 28]])["sub"], "rap_uk")

    def test_homonym_is_resolved_with_the_isrc(self):
        cards = self.musicbrainz.find_artist("Dave", self.isrcs("Dave"))
        self.assertEqual([c["p"] for c in cards], ["GB"])
        self.assertEqual(self.name_searches(), [])

    def test_isrc_is_cleaned_before_the_search(self):
        code = self.isrcs("Dave")[0]
        written = "%s-%s-%s-%s" % (code[:2].lower(), code[2:5].lower(), code[5:7], code[7:])
        cards = self.musicbrainz.find_artist("Dave", [written, "pas un code", None, ""])
        self.assertEqual([c["p"] for c in cards], ["GB"])
        self.assertEqual([call["query"] for call in self.calls("/recording")], ["isrc:" + code])

    def test_artist_missing_from_the_name_search_is_found_with_the_isrc(self):
        self.assertEqual(self.musicbrainz.find_artist("Zola", []), [])
        cards = self.musicbrainz.find_artist("Zola", self.isrcs("Zola"))
        self.assertEqual(len(cards), 1)
        self.assertEqual(genres.classify_artist("Zola", cards, None)["sub"], "rap_fr")

    def test_later_isrcs_are_tried_when_the_first_ones_are_unknown(self):
        codes = ["FRZZZ0000001", "FRZZZ0000002"] + self.isrcs("Zola")
        cards = self.musicbrainz.find_artist("Zola", codes)
        self.assertEqual(len(cards), 1)
        asked = [call["query"] for call in self.calls("/recording")]
        self.assertEqual(asked, ["isrc:FRZZZ0000001 OR isrc:FRZZZ0000002",
                                 " OR ".join("isrc:" + code for code in self.isrcs("Zola"))])

    def test_many_recordings_for_the_same_code_are_read_page_after_page(self):
        # Un des deux titres de « Dave » est un duo : dans la capture, « Central Cee » porte le même
        # code. Trois enregistrements en tout, copiés 75 fois : 225 résultats, donc trois pages.
        WORLD.mb_copies = 75
        cards = self.musicbrainz.find_artist("Dave", self.isrcs("Dave"))
        self.assertEqual([c["p"] for c in cards], ["GB"])
        self.assertEqual([call.get("offset") for call in self.calls("/recording")], [None, "100", "200"])

    def test_cut_answer_is_asked_again(self):
        real, state = app.http_call, {"cut": True}

        def flaky(method, url, headers=None, body=None, timeout=30):
            status, answer, raw = real(method, url, headers, body, timeout)
            if state["cut"]:
                state["cut"] = False
                return status, answer, raw[:len(raw) // 2]      # la réponse arrive incomplète
            return status, answer, raw

        app.http_call = flaky
        try:
            cards = self.musicbrainz.find_artist("Ninho", [], spotify_id=self.page("Ninho"))
        finally:
            app.http_call = real
        self.assertEqual([c["n"] for c in cards], ["Ninho"])
        self.assertEqual([call["_path"] for call in self.calls()], ["/url", "/url", "/artist"])

    def test_busy_service_is_asked_again(self):
        WORLD.mb_failed_once = False            # la prochaine question recevra « 503, réessayez »
        cards = self.musicbrainz.find_artist("Ninho", [], spotify_id=self.page("Ninho"))
        self.assertEqual([c["n"] for c in cards], ["Ninho"])
        self.assertEqual([call["_path"] for call in self.calls()], ["/url", "/url", "/artist"])

    def test_artist_credited_under_another_name_is_the_last_resort(self):
        other = dict(WORLD.artists["Zola"]["mb"][0], id=faux_services.fake_mbid("autre nom"), n="Zola le rappeur")
        WORLD.mb_cards[other["id"]] = other
        WORLD.mb_credit["Zola"] = other         # personne ne s'appelle « Zola » : on prend l'artiste crédité
        cards = self.musicbrainz.find_artist("Zola", self.isrcs("Zola"))
        self.assertEqual([c["n"] for c in cards], ["Zola le rappeur"])
        self.assertEqual(genres.classify_artist("Zola", cards, None)["sub"], "rap_fr")
        # ... mais pas quand un artiste porte bien le nom cherché
        WORLD.mb_credit["Ninho"] = other
        cards = self.musicbrainz.find_artist("Ninho", self.isrcs("Ninho"))
        self.assertEqual([c["n"] for c in cards], ["Ninho"])

    def test_homonyms_without_isrc_are_all_returned(self):
        cards = self.musicbrainz.find_artist("Dave", [])
        self.assertGreater(len(cards), 1)
        # l'indice Deezer départage alors les homonymes
        self.assertEqual(genres.classify_artist("Dave", cards, [["Rap/Hip Hop", 28]])["sub"], "rap_uk")

    def test_very_common_name_keeps_a_reasonable_number_of_homonyms(self):
        WORLD.mb_twins = {"Jupiter": 40}
        cards = self.musicbrainz.find_artist("Jupiter", [])
        self.assertEqual(len(cards), app.MB_HOMONYMS)
        self.assertEqual([c["s"] for c in cards[:3]], [90, 89, 88])     # les mieux classés d'abord
        self.assertEqual([call["limit"] for call in self.calls("/artist")], ["100"])

    def test_other_name_of_the_same_artist(self):
        # « Queen » est écrit « Queen (UK) » sur le faux Deezer : un seul artiste principal, nom voisin
        found = app.Deezer()._artist_id("Queen", [{"name": "x", "isrc": self.isrcs("Queen")[0]}])
        self.assertEqual(found, (1000 + list(WORLD.artists).index("Queen"), True))

    def test_tribute_bands_are_ignored(self):
        cards = self.musicbrainz.find_artist("Ninho", [])
        self.assertTrue(all("Tribute" not in card["n"] for card in cards))

    def test_unknown_artist_gives_an_empty_list(self):
        self.assertEqual(self.musicbrainz.find_artist("Artiste Inconnu Au Bataillon", []), [])
        self.assertEqual(self.musicbrainz.find_artist("Artiste Inconnu", ["FRZZZ0000001"],
                                                      spotify_id="0" * 22), [])

    def test_name_with_quotes_and_backslashes(self):
        self.assertEqual(self.musicbrainz.find_artist('Le "Vrai" \\ Inconnu', []), [])
        phrase = '"Le \\"Vrai\\" \\\\ Inconnu"'
        self.assertEqual(self.name_searches(), ["artist:%s OR alias:%s" % (phrase, phrase)])

    def test_artist_without_a_name_is_not_searched(self):
        self.assertEqual(self.musicbrainz.find_artist("  ", []), [])
        self.assertEqual(self.calls(), [])

    def test_names_in_another_alphabet_are_not_mixed_up(self):
        self.assertEqual(app._exact_key("Beyoncé"), app._exact_key("BEYONCE"))
        self.assertEqual(app._exact_key("米津玄師"), app._exact_key(" 米津玄師 "))
        self.assertNotEqual(app._exact_key("米津玄師"), app._exact_key("宇多田ヒカル"))
        self.assertNotEqual(app._exact_key("Кино"), app._exact_key("Алиса"))
        self.assertNotEqual(app._exact_key("!!!"), app._exact_key("???"))
        other = {"name": "宇多田ヒカル", "artist": {"id": "x", "name": "宇多田ヒカル"}}
        wanted = {"name": "米津玄師", "artist": {"id": "y", "name": "Kenshi Yonezu", "aliases": [{"name": "米津玄師"}]}}
        recording = {"artist-credit": [other, wanted]}
        self.assertEqual(app.MusicBrainz._credited(recording, app._exact_key("米津玄師")), ("y", True))
        self.assertEqual(app.MusicBrainz._credited(recording, app._exact_key("Ado")), (None, False))

    def test_compressed_answers_are_read(self):
        card = WORLD.artists["Ninho"]["mb"][0]
        status, headers, raw = app.http_call("GET", "%s/mb/artist/%s?fmt=json" % (BASE, card["id"]),
                                             {"Accept-Encoding": "gzip"})
        self.assertEqual((status, headers.get("Content-Encoding")), (200, "gzip"))
        self.assertEqual(app.parse_json(raw)["name"], "Ninho")
        self.assertTrue(all(call for call in self.calls()))

    def test_unreachable_service_gives_none(self):
        saved = (app.MUSICBRAINZ_API, app.time.sleep)
        app.MUSICBRAINZ_API = "http://127.0.0.1:9/mb"
        app.time.sleep = lambda seconds: None
        try:
            self.assertIsNone(app.MusicBrainz().find_artist("Ninho", []))
            self.assertIsNone(app.MusicBrainz().find_artist("Ninho", self.isrcs("Ninho"),
                                                            spotify_id=self.page("Ninho")))
        finally:
            app.MUSICBRAINZ_API, app.time.sleep = saved


class MusicBrainzBatches(MusicBrainzCase):
    """La recherche de tous les artistes d'une bibliothèque, par paquets."""

    def test_whole_library_in_a_few_questions(self):
        names = list(WORLD.artists)
        reports = []
        answers, order, finished = self.find_all(self.wanted(names), on_progress=reports.append)
        self.assertTrue(finished)
        self.assertEqual(sorted(answers), sorted(names))
        for name in names:
            expected = WORLD.artists[name]["mb"][0]
            self.assertEqual([c["id"] for c in answers[name]], [expected["id"]], name)
            self.assertEqual(answers[name][0]["t"], expected["t"][:15], name)
        # les artistes retrouvés par leur page ou par ISRC sont rendus paquet par paquet, dans l'ordre
        # demandé ; ceux qu'il faut chercher par leur nom viennent à la fin
        by_name = [name for name in names if name in WORLD.mb_no_isrc]
        self.assertEqual(len(by_name), 10)
        self.assertEqual(order, [name for name in names if name not in by_name] + by_name)
        # 92 artistes : 3 paquets (page Spotify, ISRC, fiches), puis les noms par 8
        counts = {path: len(self.calls(path)) for path in ("/url", "/recording", "/artist")}
        self.assertEqual(counts["/url"], 3)
        self.assertEqual(counts["/recording"], 3)
        self.assertEqual(len(self.name_searches()), 3)          # deux paquets, dont un à redemander
        self.assertLess(len(self.calls()), 20)
        self.assertTrue(all(len(call["query"].split(" OR ")) <= 50 for call in self.calls("/artist")
                            if call["query"].startswith("arid:")))
        # le temps restant est annoncé au début, puis après chaque paquet, et finit à zéro
        self.assertGreater(len(reports), 4)
        self.assertGreater(reports[0], 0)
        self.assertEqual(reports[-1], 0)

    def test_very_common_name_does_not_hide_the_others(self):
        # « Future » ramène 150 résultats sans rapport : la réponse est coupée avant les noms suivants
        names = ["Ninho", faux_services.COMMON_NAME, "Damso", "Artiste Inconnu", "Nekfeu", "Autre Inconnu"]
        wanted = [{"key": name, "name": name, "spotify": None, "isrcs": []} for name in names]
        answers, order, finished = self.find_all(wanted)
        self.assertTrue(finished)
        self.assertEqual({name: len(cards) for name, cards in answers.items()},
                         {"Ninho": 1, faux_services.COMMON_NAME: 1, "Damso": 1, "Artiste Inconnu": 0,
                          "Nekfeu": 1, "Autre Inconnu": 0})
        searches = self.name_searches()
        self.assertEqual(len(searches), 2)
        self.assertNotIn(faux_services.COMMON_NAME, searches[1])
        self.assertNotIn("Ninho", searches[1])
        self.assertIn("Autre Inconnu", searches[1])

    def test_cut_answer_without_any_match_is_asked_name_by_name(self):
        WORLD.mb_flood = {"Inconnu Courant": 150}
        names = ["Inconnu Courant", "Ninho", "Damso"]
        answers, order, finished = self.find_all([{"key": n, "name": n, "spotify": None, "isrcs": []} for n in names])
        self.assertEqual({name: len(cards) for name, cards in answers.items()},
                         {"Inconnu Courant": 0, "Ninho": 1, "Damso": 1})
        self.assertEqual(len(self.name_searches()), 4)

    def test_same_name_twice_in_the_library_is_searched_once(self):
        wanted = [{"key": "a", "name": "Ninho", "spotify": None, "isrcs": []},
                  {"key": "b", "name": "NINHO", "spotify": None, "isrcs": []}]
        answers, order, finished = self.find_all(wanted)
        self.assertEqual([c["n"] for c in answers["a"]], ["Ninho"])
        self.assertEqual(answers["a"], answers["b"])
        self.assertEqual(len(self.name_searches()), 1)

    def test_refused_search_does_not_lose_the_other_names(self):
        WORLD.mb_refused = {"Nom Refusé"}
        names = ["Ninho", "Nom Refusé", "Damso"]
        answers, order, finished = self.find_all([{"key": n, "name": n, "spotify": None, "isrcs": []} for n in names])
        self.assertTrue(finished)
        self.assertEqual({name: len(cards) for name, cards in answers.items()}, {"Ninho": 1, "Damso": 1})

    def test_service_down_gives_up_quickly_and_answers_nothing(self):
        WORLD.mb_down = True
        answers, order, finished = self.find_all(self.wanted(list(WORLD.artists)))
        self.assertFalse(finished)
        self.assertEqual(answers, {})
        self.assertEqual(len(self.calls()), 5 * app.MB_GIVE_UP)     # deux questions, cinq essais chacune
        # une fois le service revenu, la même recherche reprend normalement
        WORLD.mb_down = False
        answers, order, finished = self.find_all(self.wanted(["Ninho", "Dave"]))
        self.assertTrue(finished)
        self.assertEqual(sorted(answers), ["Dave", "Ninho"])

    def test_stop_request_ends_the_search(self):
        stop = app.threading.Event()
        names = list(WORLD.artists)

        def on_found(key, cards):
            stop.set()

        finished = self.musicbrainz.find_artists(self.wanted(names), on_found, stop)
        self.assertFalse(finished)
        self.assertLessEqual(len(self.calls()), 5)      # le premier paquet seulement

    def test_names_are_grouped_without_building_a_huge_address(self):
        names = ["Nom %d" % i for i in range(20)]
        self.assertEqual([len(b) for b in app.MusicBrainz._name_batches(names)], [8, 8, 4])
        long_names = ["長" * 60 + str(i) for i in range(8)]
        batches = list(app.MusicBrainz._name_batches(long_names))
        self.assertEqual(sum(len(b) for b in batches), 8)
        self.assertGreater(len(batches), 2)


class HeldLock(object):
    """Remplace le verrou d'écriture d'une mémoire : le premier qui le demande attend le feu vert.

    Sert à rejouer à coup sûr le croisement de deux enregistrements : le premier est retenu
    juste avant d'écrire, pendant qu'un second, plus récent, passe en entier.
    """

    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.waiting = threading.Event()        # le premier enregistrement est arrivé au verrou
        self.go = threading.Event()             # feu vert pour lui
        self.first = True

    def __enter__(self):
        held, self.first = self.first, False
        if held:
            self.waiting.set()
            self.go.wait(10)
        self.lock.acquire()

    def __exit__(self, *exc):
        self.lock.release()


def crossed_saves(test, memory, change):
    """Deux enregistrements qui se croisent : le premier retenu, le second (après `change`) complet."""
    import threading
    memory._writing = gate = HeldLock()
    first = threading.Thread(target=memory.save)
    first.start()
    test.assertTrue(gate.waiting.wait(10))
    change()
    memory.save()                               # le plus récent passe en premier
    gate.go.set()
    first.join(10)
    test.assertFalse(first.is_alive())


class Cache(unittest.TestCase):
    def test_crossed_saves_never_leave_an_older_file(self):
        path = os.path.join(DATA_DIR, "cache-croise.json")
        cache = app.GenreCache(path)
        cache.put("a", "Artiste", "dz", [["Pop", 3]])
        memory_save = cache.save
        cache.save = lambda: memory_save(force=True)
        crossed_saves(self, cache, lambda: cache.put("b", "Autre", "dz", [["Rock", 2]]))
        again = app.GenreCache(path)
        self.assertTrue(again.has("a", "dz"))
        self.assertTrue(again.has("b", "dz"))          # le dernier état est bien celui du fichier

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

    def test_old_musicbrainz_answers_worth_asking_again(self):
        path = os.path.join(DATA_DIR, "cache-ancien.json")
        card = {"id": "x", "n": "Artiste", "s": 100, "p": "FR", "z": "", "d": "", "t": [], "m": 1}
        now = int(app.time.time())
        # tel que l'écrivait la version 1.0 : pas de marque de méthode
        app.write_json(path, {"version": 1, "artistes": {
            "seul": {"n": "A", "mb": [card], "mb_t": now, "dz": [], "dz_t": now},
            "rien": {"n": "B", "mb": [], "mb_t": now},
            "homonymes": {"n": "C", "mb": [card, dict(card, id="y")], "mb_t": now}}})
        cache = app.GenreCache(path)
        self.assertTrue(cache.has("seul", "mb"))            # une fiche sûre : on la garde
        self.assertTrue(cache.has("seul", "dz"))
        self.assertFalse(cache.has("rien", "mb"))           # à redemander par la page Spotify
        self.assertFalse(cache.has("homonymes", "mb"))
        self.assertEqual(cache.get("homonymes")[0][0]["id"], "x")   # mais toujours utilisable en attendant
        # les réponses de la nouvelle méthode sont gardées, même vides ou à plusieurs fiches
        cache.put("rien", "B", "mb", [])
        cache.put("homonymes", "C", "mb", [card, dict(card, id="y")])
        cache.save(force=True)
        again = app.GenreCache(path)
        self.assertTrue(again.has("rien", "mb"))
        self.assertTrue(again.has("homonymes", "mb"))


class Memory(unittest.TestCase):
    """La mémoire de ce qui a déjà été rangé (donnees/rangement.json)."""
    A, B, C = "A" * 22, "B" * 22, "C" * 22

    def test_remembers_what_was_sorted_and_where(self):
        path = os.path.join(DATA_DIR, "rangement-essai.json")
        memory = app.SortMemory(path)
        self.assertFalse(memory.has_playlists())
        self.assertEqual(memory.summary(), {"selection": None, "dernier": None, "playlists": 0, "titres": 0})
        memory.note_tracks(self.A, ["t1"])                  # playlist jamais notée : ignoré
        memory.note_playlist(self.A, "Rap FR", created=True)
        memory.note_playlist(self.B, "Ma playlist rock")
        memory.note_tracks(self.A, ["t1", "t2", "", None, 7])
        memory.note_tracks(self.B, ["t2", "t3"])
        memory.note_playlist(self.A, "Rap français")        # renommée : toujours créée par l'appli
        memory.note_run(3, 2)
        memory.set_selection([self.C, "liked"], [self.A, self.C], [self.B, self.A], True)
        memory.set_options({"niveau": "simple", "taille_min": "12", "par_artiste": 0})
        memory.save()

        again = app.SortMemory(path)
        self.assertTrue(again.knows(self.A) and again.knows(self.B) and not again.knows(self.C))
        self.assertEqual(again.tracks_in([self.A]), {"t1", "t2"})
        self.assertEqual(again.tracks_in([self.A, self.B, self.C]), {"t1", "t2", "t3"})
        self.assertEqual(again.tracks_in([]), set())
        state = again.summary()
        self.assertEqual((state["playlists"], state["titres"]), (2, 3))
        self.assertEqual((state["dernier"]["ajoutes"], state["dernier"]["playlists"]), (3, 2))
        # une playlist ne peut pas être à la fois à trier, à compléter et mise de côté
        self.assertEqual(state["selection"], {
            "sources": [self.C, "liked"], "cibles": [self.A], "exclues": [self.B], "detail": True,
            "opts": {"niveau": "simple", "taille_min": 12, "par_artiste": False, "ignorer_tries": True}})
        self.assertEqual(again._playlists[self.A]["n"], "Rap français")
        self.assertTrue(again._playlists[self.A]["c"])
        self.assertFalse(again._playlists[self.B]["c"])

        # une playlist supprimée sur Spotify est oubliée, avec ce qui y avait été rangé
        again.keep_only([self.B, self.C])
        again.save()
        last = app.SortMemory(path)
        self.assertEqual(last.tracks_in([self.A, self.B]), {"t2", "t3"})
        self.assertEqual(last.summary()["playlists"], 1)

    def test_nothing_to_save_writes_nothing(self):
        path = os.path.join(DATA_DIR, "rangement-vide.json")
        memory = app.SortMemory(path)
        memory.save()
        self.assertFalse(os.path.exists(path))
        memory.set_options({"niveau": "simple"})            # pas encore de sélection : rien à retenir
        memory.save()
        self.assertFalse(os.path.exists(path))

    def test_damaged_file_starts_from_nothing_without_failing(self):
        path = os.path.join(DATA_DIR, "rangement-abime.json")
        for content in ("", "{", "[1, 2]", "null", '{"version": 2, "playlists": {"x": {}}}',
                        '{"version": 1, "playlists": [], "titres": 3, "selection": 4, "dernier": []}',
                        '{"version": 1, "playlists": {"%s": 5, "%s": {"n": 3}}, "titres": {"%s": "abc", "%s": [1, "t1"]},'
                        ' "dernier": {"t": "hier"}, "selection": {"sources": "liked", "opts": []}}'
                        % (self.A, self.B, self.B, self.A)):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
            memory = app.SortMemory(path)
            self.assertIsNone(memory.summary()["dernier"], content)
            self.assertEqual(memory.tracks_in([self.A, self.B]), set(), content)
            memory.note_playlist(self.A, "Rap FR")
            memory.note_tracks(self.A, ["t1"])
            memory.save()
            self.assertEqual(app.SortMemory(path).tracks_in([self.A]), {"t1"}, content)

    def test_saving_from_several_threads_keeps_a_readable_file(self):
        import threading
        path = os.path.join(DATA_DIR, "rangement-ensemble.json")
        memory = app.SortMemory(path)
        memory.note_playlist(self.A, "Rap FR")

        def work(number):
            for index in range(40):
                memory.note_tracks(self.A, ["t%d-%d" % (number, index)])
                memory.save()

        threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        memory.save()
        self.assertEqual(len(app.SortMemory(path).tracks_in([self.A])), 240)

    def test_crossed_saves_never_leave_an_older_file(self):
        path = os.path.join(DATA_DIR, "rangement-croise.json")
        memory = app.SortMemory(path)
        memory.note_playlist(self.A, "Rap FR")
        memory.note_tracks(self.A, ["t1"])
        crossed_saves(self, memory, lambda: memory.note_tracks(self.A, ["t2"]))
        self.assertEqual(app.SortMemory(path).tracks_in([self.A]), {"t1", "t2"})


if __name__ == "__main__":
    unittest.main()
