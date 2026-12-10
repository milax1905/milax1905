# -*- coding: utf-8 -*-
"""Tests de la logique de rangement (sans réseau)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import tri  # noqa: E402

_count = [0]


def track(artist, title=None, guest=None):
    _count[0] += 1
    artists = [{"id": "id-" + artist, "name": artist}]
    if guest:
        artists.append({"id": "id-" + guest, "name": guest})
    number = _count[0]
    return {"id": "t%d" % number, "uri": "spotify:track:t%d" % number,
            "name": title or "Titre %d" % number, "artists": artists, "isrc": None}


def cls(family, sub=None):
    return {"family": family, "sub": sub, "tags": ["etiquette"], "source": "Test",
            "french_from_titles": False}


CLASSES = {
    "id-Ninho": cls("rap", "rap_fr"), "id-Jul": cls("rap", "rap_fr"), "id-SCH": cls("rap", "rap_fr"),
    "id-Drake": cls("rap", "rap_us"), "id-Future": cls("rap", "rap_us"),
    "id-Inconnu du rap": cls("rap"),
    "id-Daft Punk": cls("electro", "house"), "id-Justice": cls("electro", "house"),
    "id-Charlotte": cls("electro", "techno"),
    "id-Miles": cls("jazz", "jazz"),
    "id-Metallica": cls("metal"), "id-Slipknot": cls("metal"), "id-Nirvana": cls("rock", "rock_alt"),
    "id-Mystere": cls(None),
}


def destination(plan, name):
    for item in plan["destinations"]:
        if item["name"] == name:
            return item
    return None


def names_in(plan, name):
    item = destination(plan, name)
    return sorted(plan["tracks"][i]["a"] for i in item["tracks"]) if item else None


class NewPlaylists(unittest.TestCase):
    def setUp(self):
        self.pool = ([track("Ninho") for _ in range(6)] + [track("Drake") for _ in range(5)]
                     + [track("Daft Punk") for _ in range(4)] + [track("Miles") for _ in range(2)]
                     + [track("Mystere")])

    def test_detail_level_creates_subgenre_playlists(self):
        plan = tri.build_plan(self.pool, [], CLASSES, [], {"level": "detail", "min_size": 3})
        self.assertEqual(len(destination(plan, "Rap FR")["tracks"]), 6)
        self.assertEqual(len(destination(plan, "Rap US")["tracks"]), 5)
        self.assertEqual(len(destination(plan, "House")["tracks"]), 4)
        self.assertEqual(plan["summary"]["to_sort"], 18)
        self.assertEqual(plan["summary"]["unclassified"], 1)

    def test_simple_level_groups_by_family(self):
        plan = tri.build_plan(self.pool, [], CLASSES, [], {"level": "simple", "min_size": 3})
        self.assertEqual(len(destination(plan, "Rap")["tracks"]), 11)
        self.assertEqual(len(destination(plan, "Électro")["tracks"]), 4)
        self.assertIsNone(destination(plan, "Rap FR"))

    def test_small_genres_go_to_misc_and_unknown_apart(self):
        plan = tri.build_plan(self.pool, [], CLASSES, [], {"level": "detail", "min_size": 3})
        self.assertEqual(names_in(plan, "Divers"), ["Miles", "Miles"])
        self.assertEqual(names_in(plan, "À trier (non classé)"), ["Mystere"])
        self.assertIsNone(destination(plan, "Jazz"))

    def test_small_subgenre_falls_back_to_family_leftover(self):
        pool = [track("Ninho") for _ in range(6)] + [track("Drake") for _ in range(2)] \
            + [track("Inconnu du rap") for _ in range(3)]
        plan = tri.build_plan(pool, [], CLASSES, [], {"level": "detail", "min_size": 4})
        self.assertEqual(len(destination(plan, "Rap FR")["tracks"]), 6)
        self.assertEqual(len(destination(plan, "Rap (autres)")["tracks"]), 5)
        self.assertIsNone(destination(plan, "Rap US"))

    def test_every_track_has_exactly_one_destination(self):
        plan = tri.build_plan(self.pool, [], CLASSES, [], {"level": "detail", "min_size": 3})
        seen = [i for d in plan["destinations"] for i in d["tracks"]]
        self.assertEqual(sorted(seen), list(range(len(plan["tracks"]))))

    def test_guest_artist_is_used_when_main_artist_unknown(self):
        pool = [track("Mystere", guest="Ninho") for _ in range(3)]
        plan = tri.build_plan(pool, [], CLASSES, [], {"level": "detail", "min_size": 1})
        self.assertEqual(len(destination(plan, "Rap FR")["tracks"]), 3)

    def test_existing_playlist_with_same_name_is_reused(self):
        owned = [{"id": "PL1", "name": "rap fr", "url": "u", "total": 12}]
        plan = tri.build_plan(self.pool, [], CLASSES, owned, {"level": "detail", "min_size": 3})
        item = destination(plan, "Rap FR")
        self.assertTrue(item["existing"])
        self.assertEqual(item["playlist_id"], "PL1")
        self.assertFalse(destination(plan, "Rap US")["existing"])


class ExistingPlaylists(unittest.TestCase):
    def setUp(self):
        self.rap_fr = {"id": "RAPFR", "name": "Rap FR", "url": "",
                       "tracks": [track("Ninho") for _ in range(4)] + [track("Jul") for _ in range(3)]}
        self.electro = {"id": "ELEC", "name": "Électro", "url": "",
                        "tracks": [track("Daft Punk") for _ in range(6)]}

    def test_same_artist_goes_to_the_playlist_where_they_already_are(self):
        pool = [track("Ninho"), track("Jul")]
        plan = tri.build_plan(pool, [self.rap_fr, self.electro], CLASSES, [], {"min_size": 1})
        self.assertEqual(names_in(plan, "Rap FR"), ["Jul", "Ninho"])
        self.assertIn("déjà dans « Rap FR »", plan["tracks"][0]["r"])

    def test_same_genre_goes_to_matching_playlist(self):
        pool = [track("SCH"), track("Justice"), track("Charlotte"), track("Drake")]
        plan = tri.build_plan(pool, [self.rap_fr, self.electro], CLASSES, [], {"min_size": 1})
        self.assertEqual(names_in(plan, "Rap FR"), ["SCH"])
        # « Électro » est une playlist de famille : house et techno y vont toutes les deux
        self.assertEqual(names_in(plan, "Électro"), ["Charlotte", "Justice"])
        # le rap US ne va pas dans « Rap FR » : nouvelle playlist
        self.assertEqual(names_in(plan, "Rap US"), ["Drake"])

    def test_tracks_already_sorted_are_skipped(self):
        pool = [self.rap_fr["tracks"][0], track("SCH")]
        plan = tri.build_plan(pool, [self.rap_fr], CLASSES, [], {"min_size": 1})
        self.assertEqual(plan["summary"]["already_sorted"], 1)
        self.assertEqual(plan["summary"]["to_sort"], 1)
        kept = tri.build_plan(pool, [self.rap_fr], CLASSES, [], {"min_size": 1, "skip_sorted": False})
        self.assertEqual(kept["summary"]["to_sort"], 2)

    def test_artist_rule_can_be_disabled(self):
        mixed = {"id": "MIX", "name": "Soirée", "url": "",
                 "tracks": [track("Drake"), track("Daft Punk"), track("Daft Punk"), track("Miles"),
                            track("Miles"), track("Ninho")]}
        pool = [track("Drake") for _ in range(3)]
        with_rule = tri.build_plan(pool, [mixed], CLASSES, [], {"min_size": 1})
        self.assertEqual(len(destination(with_rule, "Soirée")["tracks"]), 3)
        without = tri.build_plan(pool, [mixed], CLASSES, [], {"min_size": 1, "by_artist": False})
        self.assertEqual(len(destination(without, "Soirée")["tracks"]), 0)
        self.assertEqual(len(destination(without, "Rap US")["tracks"]), 3)

    def test_mixed_playlist_does_not_attract_by_genre(self):
        mixed = {"id": "MIX", "name": "Soirée", "url": "",
                 "tracks": [track("Drake"), track("Drake"), track("Daft Punk"), track("Daft Punk"),
                            track("Miles"), track("Miles")]}
        plan = tri.build_plan([track("Future"), track("Justice")], [mixed], CLASSES, [], {"min_size": 1})
        self.assertEqual(len(destination(plan, "Soirée")["tracks"]), 0)

    def test_unnamed_playlist_is_recognised_from_its_content(self):
        content = {"id": "X", "name": "🔥🔥🔥", "url": "",
                   "tracks": [track("Ninho") for _ in range(4)] + [track("Jul") for _ in range(4)]}
        plan = tri.build_plan([track("SCH"), track("Drake")], [content], CLASSES, [], {"min_size": 1})
        self.assertEqual(names_in(plan, "🔥🔥🔥"), ["SCH"])
        self.assertEqual(destination(plan, "🔥🔥🔥")["scope"], "Rap FR")
        self.assertEqual(names_in(plan, "Rap US"), ["Drake"])

    def test_family_named_playlist_takes_all_its_subgenres(self):
        rap = {"id": "RAP", "name": "Rap", "url": "", "tracks": [track("Ninho") for _ in range(6)]}
        plan = tri.build_plan([track("Drake"), track("Inconnu du rap")], [rap], CLASSES, [], {"min_size": 1})
        self.assertEqual(names_in(plan, "Rap"), ["Drake", "Inconnu du rap"])

    def test_name_and_content_both_count_when_they_differ(self):
        # une playlist « Rock » surtout remplie de metal : elle accepte le rock ET le metal
        rock = {"id": "ROCK", "name": "Rock", "url": "",
                "tracks": [track("Metallica") for _ in range(7)] + [track("Nirvana")]}
        plan = tri.build_plan([track("Slipknot"), track("Nirvana"), track("Drake")], [rock], CLASSES, [],
                              {"min_size": 1, "by_artist": False})
        self.assertEqual(names_in(plan, "Rock"), ["Nirvana", "Slipknot"])
        self.assertEqual(destination(plan, "Rock")["scope"], "Rock + Metal")
        self.assertEqual(names_in(plan, "Rap US"), ["Drake"])

    def test_leftover_playlists_from_a_previous_run_are_reused(self):
        owned = [{"id": "DIV", "name": "Divers", "url": "u", "total": 12},
                 {"id": "TRI", "name": "À trier (non classé)", "url": "u", "total": 3}]
        pool = [track("Ninho") for _ in range(5)] + [track("Miles"), track("Mystere")]
        plan = tri.build_plan(pool, [], CLASSES, owned, {"min_size": 3})
        self.assertEqual(destination(plan, "Divers")["playlist_id"], "DIV")
        self.assertTrue(destination(plan, "Divers")["existing"])
        self.assertEqual(destination(plan, "À trier (non classé)")["playlist_id"], "TRI")
        self.assertFalse(destination(plan, "Rap FR")["existing"])


class ArtistIndex(unittest.TestCase):
    def test_index_counts_only_main_artist_and_dedupes(self):
        first = track("Ninho", "Jefe")
        index = tri.build_artist_index([[first, track("Drake", guest="Ninho")], [first]])
        self.assertEqual(index["id-Ninho"]["count"], 1)
        self.assertEqual(index["id-Ninho"]["titles"], ["Jefe"])
        self.assertEqual(index["id-Drake"]["count"], 1)

    def test_artist_without_id_uses_name(self):
        self.assertEqual(tri.artist_key({"id": None, "name": "Fred again.."}), "n:fredagain")


if __name__ == "__main__":
    unittest.main()
