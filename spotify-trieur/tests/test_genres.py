# -*- coding: utf-8 -*-
"""Tests du classement par genre, sur des données réelles capturées."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))

import genres  # noqa: E402

with open(os.path.join(HERE, "donnees", "artistes.json"), encoding="utf-8") as handle:
    ARTISTS = {a["nom"]: a for a in json.load(handle)["artistes"]}


def classify(name, musicbrainz=True):
    artist = ARTISTS[name]
    return genres.classify_artist(name, artist["mb"] if musicbrainz else None, artist["dz"],
                                  [t[0] for t in artist["titres"]], [t[1] for t in artist["titres"] if t[1]])


class TagRules(unittest.TestCase):
    CASES = {
        "Rap/Hip Hop": ("rap", None), "hip-hop": ("rap", None), "french hip hop": ("rap", "rap_fr"),
        "rap français": ("rap", "rap_fr"), "pop rap": ("rap", None), "uk drill": ("rap", "rap_uk"),
        "southern hip hop": ("rap", "rap_us"), "jazz rap": ("rap", None),
        "alternative r&b": ("rnb", "rnb"), "R&B": ("rnb", "rnb"), "Soul & Funk": ("rnb", "soul"),
        "rhythm and blues": ("rnb", "rnb"), "trap soul": ("rnb", "rnb"),
        "nu metal": ("metal", None), "rap metal": ("metal", None), "thrash metal": ("metal", None),
        "rap rock": ("rock", "rock_alt"), "hard rock": ("rock", "hard_rock"),
        "blues rock": ("rock", "rock_classique"), "pop punk": ("rock", "punk"),
        "post-punk": ("rock", "rock_alt"), "Alternative": ("rock", "rock_alt"),
        "trap latino": ("latino", "reggaeton"), "Reggaeton": ("latino", "reggaeton"),
        "Techno/House": ("electro", None), "french house": ("electro", "house"),
        "hardcore techno": ("electro", "hard"), "trip hop": ("electro", "chill"),
        "lo-fi hip hop": ("electro", "chill"), "dubstep": ("electro", "bass"),
        "drum and bass": ("electro", "dnb"), "liquid funk": ("electro", "dnb"),
        "brazilian phonk": ("electro", "phonk"), "electro swing": ("electro", "edm"),
        "dub": ("reggae", "reggae"), "dancehall": ("reggae", "dancehall"),
        "dance-pop": ("pop", None), "electropop": ("pop", None), "indie pop": ("pop", None),
        "k-pop": ("pop", "pop_asie"), "french pop": ("pop", "pop_fr"),
        "Variété Internationale": ("pop", None), "variété française": ("chanson", None),
        "afrobeats": ("afro", None), "Musique africaine": ("afro", None),
        "funk carioca": ("monde", "bresil"), "raï": ("monde", "oriental"), "zouk": ("monde", "zouk"),
        "Films/Jeux vidéo": ("bo", None), "film score": ("bo", None),
        "country pop": ("country", "country"), "indie folk": ("country", "folk"),
        "latin jazz": ("jazz", "jazz"), "classical": ("classique", None),
        "Jeunesse": ("jeunesse", None), "gospel": ("religieux", None),
    }
    NO_MATCH = ["frapcore", "2010s", "female vocals", "american", "seen live", "", "hardcore"]

    def test_known_tags(self):
        for tag, (family, sub) in self.CASES.items():
            hit = genres.match_tag(tag)
            self.assertIsNotNone(hit, tag)
            self.assertEqual((hit[0], hit[1]), (family, sub), tag)

    def test_unknown_tags_are_ignored(self):
        for tag in self.NO_MATCH:
            self.assertIsNone(genres.match_tag(tag), tag)

    def test_words_are_matched_whole(self):
        # « frapcore » contient « rap », « dubstep » contient « dub » : ça ne doit pas compter
        self.assertIsNone(genres.match_tag("frapcore"))
        self.assertEqual(genres.match_tag("dubstep")[0], "electro")
        self.assertEqual(genres.match_tag("synthpop")[0], "pop")

    def test_every_subgenre_belongs_to_a_family(self):
        for sub, (family, name) in genres.SUBGENRES.items():
            self.assertIn(family, genres.FAMILIES, sub)
            self.assertTrue(name)


class RealArtists(unittest.TestCase):
    EXPECTED = {
        "Ninho": ("rap", "rap_fr"), "Jul": ("rap", "rap_fr"), "PNL": ("rap", "rap_fr"),
        "Damso": ("rap", "rap_fr"), "SCH": ("rap", "rap_fr"), "Orelsan": ("rap", "rap_fr"),
        "Hamza": ("rap", "rap_fr"), "Zola": ("rap", "rap_fr"), "Soolking": ("rap", "rap_fr"),
        "Tiakola": ("rap", "rap_fr"), "Koba LaD": ("rap", "rap_fr"),
        "Drake": ("rap", "rap_us"), "Kendrick Lamar": ("rap", "rap_us"),
        "Kanye West": ("rap", "rap_us"), "Eminem": ("rap", "rap_us"), "Travis Scott": ("rap", "rap_us"),
        "Central Cee": ("rap", "rap_uk"), "Dave": ("rap", "rap_uk"), "Stormzy": ("rap", "rap_uk"),
        "Angèle": ("pop", "pop_fr"), "Stromae": ("pop", "pop_fr"), "Mylène Farmer": ("pop", "pop_fr"),
        "Dua Lipa": ("pop", None), "Taylor Swift": ("pop", None), "Billie Eilish": ("pop", None),
        "BTS": ("pop", "pop_asie"), "BLACKPINK": ("pop", "pop_asie"),
        "Jacques Brel": ("chanson", None), "Charles Aznavour": ("chanson", None),
        "Metallica": ("metal", None), "Nirvana": ("rock", "rock_alt"),
        "Arctic Monkeys": ("rock", "rock_alt"), "Indochine": ("rock", "rock_fr"),
        "Téléphone": ("rock", "rock_fr"), "Green Day": ("rock", "punk"), "AC/DC": ("rock", "hard_rock"),
        "Daft Punk": ("electro", "house"), "Charlotte de Witte": ("electro", "techno"),
        "Skrillex": ("electro", "bass"), "Kordhell": ("electro", "phonk"),
        "Angerfist": ("electro", "hard"),
        "The Weeknd": ("rnb", "rnb"), "Frank Ocean": ("rnb", "rnb"), "SZA": ("rnb", "rnb"),
        "Stevie Wonder": ("rnb", "soul"),
        "Bob Marley & The Wailers": ("reggae", "reggae"), "Sean Paul": ("reggae", "dancehall"),
        "Bad Bunny": ("latino", "reggaeton"), "J Balvin": ("latino", "reggaeton"),
        "Burna Boy": ("afro", None), "Wizkid": ("afro", None), "Rema": ("afro", None),
        "Hans Zimmer": ("bo", None), "Ludovico Einaudi": ("classique", None),
        "Miles Davis": ("jazz", "jazz"), "Johnny Cash": ("country", "country"),
        "Kassav'": ("monde", "zouk"),
    }

    def test_well_known_artists(self):
        wrong = []
        for name, expected in self.EXPECTED.items():
            result = classify(name)
            if (result["family"], result["sub"]) != expected:
                wrong.append("%s : attendu %s, obtenu %s" % (name, expected, (result["family"], result["sub"])))
        self.assertEqual(wrong, [])

    def test_every_captured_artist_gets_a_family(self):
        missing = [name for name in ARTISTS if not classify(name)["family"]]
        self.assertEqual(missing, [])

    def test_french_rappers_are_never_sent_to_rap_us(self):
        for name in ("Ninho", "Jul", "PNL", "Damso", "Nekfeu", "SCH", "Gazo", "Werenoi", "Booba", "Niska"):
            self.assertEqual(classify(name)["sub"], "rap_fr", name)


class Fallbacks(unittest.TestCase):
    def test_deezer_alone_gives_a_family(self):
        result = genres.classify_artist("Inconnu", None, ["Rap/Hip Hop"])
        self.assertEqual((result["family"], result["sub"]), ("rap", None))
        self.assertEqual(result["source"], "Deezer")

    def test_deezer_majority_genre_wins(self):
        # genres comptés sur tous les albums : une bande originale isolée ne change rien
        travis = [["Rap/Hip Hop", 52], ["Dance", 6], ["Films/Jeux vidéo", 2]]
        self.assertEqual(genres.classify_artist("X", None, travis)["family"], "rap")
        sza = [["R&B", 14], ["Rap/Hip Hop", 10], ["Alternative", 5]]
        self.assertEqual(genres.classify_artist("X", None, sza)["family"], "rnb")
        daft = [["Dance", 27], ["Electro", 8], ["Films/Jeux vidéo", 2]]
        self.assertEqual(genres.classify_artist("X", None, daft)["family"], "electro")
        asian = [["Musique asiatique", 20], ["Pop", 1]]
        self.assertEqual(genres.classify_artist("X", None, asian)["sub"], "pop_asie")

    def test_deezer_alone_is_sensible_for_real_artists(self):
        expected = {"Travis Scott": "rap", "Burna Boy": "afro", "Stevie Wonder": "rnb", "Indochine": "rock",
                    "SZA": "rnb", "Queen": "rock", "Hans Zimmer": "bo", "Daft Punk": "electro",
                    "Bob Marley & The Wailers": "reggae", "Bad Bunny": "latino", "Miles Davis": "jazz",
                    "Ninho": "rap", "Dua Lipa": "pop", "Metallica": "rock", "Ludovico Einaudi": "classique"}
        for name, family in expected.items():
            artist = ARTISTS[name]
            result = genres.classify_artist(name, None, artist["dz"], [t[0] for t in artist["titres"]])
            self.assertEqual(result["family"], family, name)

    def test_nothing_known_means_unclassified(self):
        self.assertIsNone(genres.classify_artist("Inconnu", [], [])["family"])
        self.assertIsNone(genres.classify_artist("Inconnu", None, None)["family"])
        self.assertIsNone(genres.classify_artist("Inconnu", [], ["Genre bizarre"])["family"])

    def test_french_titles_hint_when_country_is_unknown(self):
        titles = ["J'ai pas le temps", "Dans la ville", "Nuit blanche", "Mes rêves"]
        result = genres.classify_artist("Petit Rappeur", None, ["Rap/Hip Hop"], titles)
        self.assertEqual(result["sub"], "rap_fr")
        self.assertTrue(result["french_from_titles"])
        english = genres.classify_artist("Lil Someone", None, ["Rap/Hip Hop"], ["All of the lights", "Up in the sky"])
        self.assertIsNone(english["sub"])

    def test_french_label_hint_from_isrc_codes(self):
        rap = [["Rap/Hip Hop", 40]]
        french = genres.classify_artist("Petit Rappeur", None, rap, ["Money", "Gang"], ["FR9W12345678", "FRX762000001"])
        self.assertEqual(french["sub"], "rap_fr")
        self.assertTrue(french["french_from_isrc"])
        american = genres.classify_artist("Lil Someone", None, rap, ["Money", "Gang"], ["USUM72000001", "QMJMT2000002"])
        self.assertIsNone(american["sub"])
        # un seul titre sur deux chez un label français (un featuring) : pas assez
        mixed = genres.classify_artist("Someone", None, rap, ["Money", "Gang"], ["FR9W12345678", "USUM72000001"])
        self.assertIsNone(mixed["sub"])
        # un pays étranger connu n'est contredit que par au moins trois titres presque tous français
        card = {"n": "Homonyme", "s": 100, "p": "US", "z": "", "d": "", "t": [["hip hop", 2]], "m": 1}
        two = genres.classify_artist("Homonyme", [card], rap, [], ["FR9W12345678", "FR9W12345679"])
        self.assertEqual(two["sub"], "rap_us")
        four = genres.classify_artist("Homonyme", [card], rap, [], ["FR9W1234567%d" % i for i in range(4)])
        self.assertEqual(four["sub"], "rap_fr")

    def test_french_rappers_without_musicbrainz(self):
        # Deezer ne donne pas le pays : le label français (code ISRC) ou les titres font la différence
        for name in ("Ninho", "PNL", "SCH", "Josman", "Dinos", "Freeze Corleone", "Zola", "Maes"):
            self.assertEqual(classify(name, musicbrainz=False)["sub"], "rap_fr", name)
        for name in ("Drake", "Kendrick Lamar", "Eminem", "Central Cee", "Dave", "Stormzy", "Future"):
            self.assertEqual((classify(name, musicbrainz=False)["family"],
                              classify(name, musicbrainz=False)["sub"]), ("rap", None), name)

    def test_looks_french_is_careful(self):
        self.assertTrue(genres.looks_french(["Je suis là", "Mon cœur", "Pas le temps"]))
        self.assertFalse(genres.looks_french(["God's Plan", "One Dance", "Hotline Bling"]))
        self.assertFalse(genres.looks_french(["La Noche de Anoche", "Tití Me Preguntó", "Me Porto Bonito"]))
        self.assertFalse(genres.looks_french(["DIE"]))
        self.assertFalse(genres.looks_french([]))

    def test_disambiguation_text_is_used_when_there_are_no_tags(self):
        card = {"n": "Jeune", "s": 100, "p": "FR", "z": "France", "d": "French rapper", "t": [], "m": 1}
        result = genres.classify_artist("Jeune", [card], None)
        self.assertEqual((result["family"], result["sub"]), ("rap", "rap_fr"))

    def test_homonyms_prefer_the_one_matching_deezer(self):
        singer = {"n": "Dave", "s": 100, "p": "NL", "z": "", "d": "Dutch chanson singer",
                  "t": [["chanson française", 2]], "m": 1}
        rapper = {"n": "Dave", "s": 90, "p": "GB", "z": "", "d": "UK rapper", "t": [["hip hop", 3]], "m": 1}
        chosen = genres.choose_candidate("Dave", [singer, rapper], "rap")
        self.assertEqual(chosen["p"], "GB")
        self.assertEqual(genres.classify_artist("Dave", [singer, rapper], ["Rap/Hip Hop"])["sub"], "rap_uk")

    def test_other_names_are_not_used(self):
        tribute = {"n": "Kanye West Tribute Band", "s": 100, "p": "", "z": "", "d": "", "t": [["rock", 5]]}
        self.assertIsNone(genres.choose_candidate("Kanye West", [tribute]))


class PlaylistNames(unittest.TestCase):
    def test_playlist_names(self):
        cases = {
            "Rap FR": ("rap", "rap_fr"), "rap français": ("rap", "rap_fr"), "Rap US": ("rap", "rap_us"),
            "Rap": ("rap", None), "Électro": ("electro", None), "TECHNO": ("electro", "techno"),
            "Rock": ("rock", None), "Variété française": ("chanson", None), "R&B": ("rnb", "rnb"),
            "Phonk": ("electro", "phonk"), "Zouk/Kompa": ("monde", "zouk"),
            "Soirée 🔥": (None, None), "Sport": (None, None), "Chill": (None, None),
            "Voiture": (None, None),
            "Rock classique 70s": ("rock", "rock_classique"), "Musique classique": ("classique", None),
            "Brésil ☀": ("monde", "bresil"), "Mes musiques du monde": ("monde", None),
        }
        for name, expected in cases.items():
            self.assertEqual(genres.classify_text(name), expected, name)

    def test_names_given_by_the_app_are_recognised_exactly(self):
        # chaque nom que l'appli peut donner à une playlist se relit sans ambiguïté
        names = {}
        for family in genres.FAMILIES:
            names[genres.family_name(family)] = ("fam", family)
            names[genres.leftover_name(family)] = ("fam", family)
        for sub in genres.SUBGENRES:
            names[genres.subgenre_name(sub)] = ("sub", sub)
        names[genres.MISC_NAME] = ("misc", "")
        names[genres.UNCLASSIFIED_NAME] = ("none", "")
        self.assertEqual(len({genres.normalize(name) for name in names}), len(names))
        for name, expected in names.items():
            self.assertEqual(genres.playlist_scope(name), expected, name)
            self.assertEqual(genres.playlist_scope("  " + name.upper() + " "), expected, name)
        self.assertEqual(genres.playlist_scope("Rock classique"), ("sub", "rock_classique"))
        self.assertEqual(genres.playlist_scope("Jazz / Blues"), ("fam", "jazz"))
        self.assertEqual(genres.playlist_scope("jazz/blues"), ("fam", "jazz"))
        for name in ("Soirée 🔥", "Mes sons", "Rap FR 🔥", "Rock classique 70s", "", None):
            self.assertIsNone(genres.playlist_scope(name), name)


if __name__ == "__main__":
    unittest.main()
