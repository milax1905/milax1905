#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fabrique tests/donnees/artistes.json à partir des vrais services.

Interroge Deezer et MusicBrainz pour une liste d'artistes connus et enregistre
leurs réponses. Les tests rejouent ensuite ces données sans connexion.
Usage : python3 tests/capturer_donnees.py            (tout refaire, une dizaine de minutes)
        python3 tests/capturer_donnees.py --deezer   (ne rafraîchir que la partie Deezer)
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("TRIEUR_DONNEES", os.path.join(HERE, "donnees", "tmp"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))

import genres  # noqa: E402
import trieur_spotify as app  # noqa: E402

ARTISTS = [
    "Ninho", "Jul", "PNL", "Damso", "Nekfeu", "SCH", "Gazo", "Tiakola", "Werenoi", "Orelsan",
    "Lomepal", "Hamza", "Booba", "Niska", "Naps", "Vald", "Laylow", "Zola", "Koba LaD", "Maes",
    "Dinos", "Josman", "Alpha Wann", "Freeze Corleone", "Soolking", "Heuss L'enfoiré",
    "Drake", "Travis Scott", "Kendrick Lamar", "Kanye West", "Eminem", "Future", "21 Savage",
    "J. Cole", "Central Cee", "Dave", "Stormzy",
    "Angèle", "Stromae", "Aya Nakamura", "Dua Lipa", "The Weeknd", "Billie Eilish",
    "Taylor Swift", "Ed Sheeran", "Mylène Farmer", "Louane", "Vianney", "Clara Luciani", "BTS",
    "BLACKPINK",
    "Queen", "Imagine Dragons", "Tame Impala", "Arctic Monkeys", "Nirvana", "Indochine",
    "Téléphone", "Linkin Park", "Metallica", "AC/DC", "Green Day",
    "Daft Punk", "David Guetta", "Martin Garrix", "Fred again..", "Charlotte de Witte",
    "Skrillex", "Kordhell", "Justice", "DJ Snake", "Avicii", "Kavinsky", "Angerfist",
    "Frank Ocean", "SZA", "Stevie Wonder", "Bee Gees",
    "Bob Marley & The Wailers", "Sean Paul", "Bad Bunny", "J Balvin", "Burna Boy", "Rema",
    "Wizkid",
    "Hans Zimmer", "Ludovico Einaudi", "Miles Davis", "Johnny Cash", "Jacques Brel",
    "Charles Aznavour", "Kassav'",
]


def main():
    deezer = app.Deezer()
    musicbrainz = app.MusicBrainz()
    out = []
    for name in ARTISTS:
        entry = {"nom": name, "mb": None, "dz": None, "titres": []}
        found = deezer._get("/search/artist", {"q": name, "limit": 5}) or {}
        artist_id = None
        for item in found.get("data") or []:
            if genres.name_key(item.get("name")) == genres.name_key(name):
                artist_id = item["id"]
                break
        if artist_id:
            top = deezer._get("/artist/%s/top" % artist_id, {"limit": 30}) or {}
            for position, track in enumerate(top.get("data") or []):
                isrc = None
                if position < 2:
                    full = deezer._get("/track/%s" % track["id"]) or {}
                    isrc = full.get("isrc")
                entry["titres"].append([track.get("title") or "", isrc])
        tracks = [{"name": t[0], "isrc": t[1]} for t in entry["titres"]]
        entry["dz"] = deezer.artist_genres(name, tracks) if tracks else None
        entry["mb"] = musicbrainz.find_artist(name, [t["isrc"] for t in tracks if t["isrc"]])
        cls = genres.classify_artist(name, entry["mb"], entry["dz"], [t[0] for t in entry["titres"]])
        print("%-26s %2d titres  dz=%-28s mb=%-5s -> %s / %s  %s" % (
            name, len(entry["titres"]), entry["dz"], "oui" if entry["mb"] else "non",
            cls["family"], cls["sub"], cls["tags"]), flush=True)
        out.append(entry)
    path = os.path.join(HERE, "donnees", "artistes.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"artistes": out}, handle, ensure_ascii=False, indent=0)
    print("écrit :", path)


def refresh_deezer():
    """Relit le fichier existant et n'y remplace que les genres Deezer."""
    path = os.path.join(HERE, "donnees", "artistes.json")
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    deezer = app.Deezer()
    for entry in data["artistes"]:
        tracks = [{"name": t[0], "isrc": t[1]} for t in entry["titres"]]
        entry["dz"] = deezer.artist_genres(entry["nom"], tracks) if tracks else None
        both = genres.classify_artist(entry["nom"], entry["mb"], entry["dz"], [t[0] for t in entry["titres"]])
        alone = genres.classify_artist(entry["nom"], None, entry["dz"], [t[0] for t in entry["titres"]])
        print("%-26s dz=%-70s -> %s / %s   (Deezer seul : %s / %s)" % (
            entry["nom"], entry["dz"], both["family"], both["sub"], alone["family"], alone["sub"]), flush=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=0)
    print("écrit :", path)


if __name__ == "__main__":
    if "--deezer" in sys.argv[1:]:
        refresh_deezer()
    else:
        main()
