# -*- coding: utf-8 -*-
"""Construction du plan de tri (logique pure, aucun accès réseau).

À partir des titres à trier, des playlists déjà commencées par l'utilisateur
et du classement de chaque artiste, on décide dans quelle playlist va chaque
titre. Rien n'est modifié sur Spotify ici : on fabrique seulement une
proposition que l'utilisateur peut corriger avant de valider.
"""

from collections import Counter, defaultdict

import genres


def artist_key(artist):
    """Identifiant stable d'un artiste (id Spotify, sinon son nom)."""
    return artist.get("id") or ("n:" + genres.name_key(artist.get("name")))


def build_artist_index(track_lists):
    """Regroupe les titres par artiste principal.

    Renvoie {clé: {"name", "titles", "tracks", "count"}}. Les artistes invités
    (featuring) sont aussi indexés, mais sans titres rattachés : ils ne servent
    que de solution de secours quand l'artiste principal est inconnu.
    """
    index = {}
    for tracks in track_lists:
        for track in tracks:
            for position, artist in enumerate(track.get("artists") or ()):
                key = artist_key(artist)
                entry = index.get(key)
                if entry is None:
                    entry = index[key] = {"name": artist.get("name") or "?", "titles": [],
                                          "tracks": [], "count": 0, "seen": set()}
                if position == 0 and track["id"] not in entry["seen"]:
                    entry["seen"].add(track["id"])
                    entry["count"] += 1
                    entry["titles"].append(track.get("name") or "")
                    entry["tracks"].append({"name": track.get("name") or "",
                                            "isrc": track.get("isrc")})
    for entry in index.values():
        del entry["seen"]
    return index


def classify_all(artist_index, cache_get):
    """Classe tous les artistes. cache_get(clé) -> (fiches MusicBrainz, genres Deezer)."""
    classes = {}
    for key, entry in artist_index.items():
        mb, dz = cache_get(key)
        isrcs = [t["isrc"] for t in entry["tracks"] if t.get("isrc")]
        classes[key] = genres.classify_artist(entry["name"], mb, dz, entry["titles"], isrcs)
    return classes


def track_class(track, classes):
    """Classement d'un titre = celui de son artiste principal, sinon d'un invité."""
    artists = track.get("artists") or ()
    for position, artist in enumerate(artists):
        cls = classes.get(artist_key(artist))
        if cls and cls.get("family"):
            return cls, artist.get("name") or "?", position == 0
    return None, (artists[0].get("name") if artists else "?") or "?", True


def class_label(cls):
    if not cls or not cls.get("family"):
        return ""
    if cls.get("sub"):
        return genres.subgenre_name(cls["sub"])
    return genres.family_name(cls["family"])


def _scopes(name, classified, fam_counts, sub_counts):
    """De quoi parle une playlist existante ? Liste de ("sub", id) / ("fam", id), parfois vide.

    Le nom choisi par l'utilisateur compte d'abord. Le contenu sert quand le nom
    ne dit rien, et s'ajoute au nom quand il raconte autre chose : une playlist
    « Rock » surtout remplie de metal accepte les deux. Une playlist qui porte un nom
    donné par l'appli (« Rock classique », « Jazz / Blues ») est relue telle quelle ;
    « Divers » et « À trier » ne sont pas des genres : elles n'attirent rien.
    """
    exact = genres.playlist_scope(name)
    if exact and exact[0] in ("misc", "none"):
        return []
    content = None
    if classified >= 6:
        top_sub, sub_n = (sub_counts.most_common(1) or [(None, 0)])[0]
        top_fam, fam_n = (fam_counts.most_common(1) or [(None, 0)])[0]
        if top_sub and sub_n / float(classified) >= 0.65:
            content = ("sub", top_sub)
        elif top_fam and fam_n / float(classified) >= 0.7:
            content = ("fam", top_fam)
    if exact:
        named = exact
        name_fam = exact[1] if exact[0] == "fam" else genres.SUBGENRES[exact[1]][0]
    else:
        name_fam, name_sub = genres.classify_text(name)
        if not name_fam:
            return [content] if content else []
        named = ("sub", name_sub) if name_sub else ("fam", name_fam)
    if content is None:
        return [named]
    content_fam = content[1] if content[0] == "fam" else genres.SUBGENRES[content[1]][0]
    if content_fam == name_fam:
        return [named]      # nom et contenu d'accord : le nom dit le niveau de détail
    return [named, content]


def _scope_label(scopes):
    return " + ".join(genres.subgenre_name(ident) if kind == "sub" else genres.family_name(ident)
                      for kind, ident in scopes)


def _reason(cls, artist_name, is_primary):
    parts = []
    if cls.get("tags"):
        parts.append(", ".join(cls["tags"]))
    if cls.get("source"):
        parts.append(cls["source"])
    if cls.get("french_from_isrc"):
        parts.append("label français")
    elif cls.get("french_from_titles"):
        parts.append("titres en français")
    text = " · ".join(parts)
    who = artist_name if is_primary else "%s (invité)" % artist_name
    return "%s : %s" % (who, text) if text else who


def build_plan(pool, targets, classes, owned_playlists, options=None, skipped=None, remembered=None):
    """Fabrique la proposition de tri.

    pool            : titres à trier (dictionnaires id/uri/name/artists/...)
    targets         : playlists déjà commencées [{"id", "name", "tracks", "url"}]
    classes         : {clé artiste: classement}
    owned_playlists : [{"id", "name", "url", "total"}] playlists de l'utilisateur
    options         : level ("simple"/"detail"), min_size, by_artist, skip_sorted, retake_removed
    remembered      : identifiants des titres que l'appli a déjà rangés dans une de ces playlists
                      lors d'un passage précédent. Même retirés à la main depuis, ils ne sont pas
                      reproposés (sauf avec l'option retake_removed).
    """
    options = options or {}
    level = "simple" if options.get("level") == "simple" else "detail"
    try:
        min_size = max(1, min(500, int(options.get("min_size", 8))))
    except (TypeError, ValueError):
        min_size = 8
    by_artist = bool(options.get("by_artist", True))
    skip_sorted = bool(options.get("skip_sorted", True))
    retake_removed = bool(options.get("retake_removed", False))
    remembered = set(remembered or ())

    # --- Ce que contiennent déjà les playlists commencées
    in_targets = set()
    presence = defaultdict(Counter)   # clé artiste -> {playlist: nombre de titres}
    scopes = {}
    target_by_id = {}
    for target in targets:
        target_by_id[target["id"]] = target
        fam_counts, sub_counts, classified = Counter(), Counter(), 0
        # « Divers » et « À trier » regroupent des restes : un artiste qui s'y trouve n'y attire
        # pas ses nouveaux titres, ils suivent leur genre.
        leftovers = (genres.playlist_scope(target["name"]) or ("",))[0] in ("misc", "none")
        for track in target["tracks"]:
            in_targets.add(track["id"])
            if track.get("artists") and not leftovers:
                presence[artist_key(track["artists"][0])][target["id"]] += 1
            cls, _, _ = track_class(track, classes)
            if cls:
                classified += 1
                fam_counts[cls["family"]] += 1
                if cls.get("sub"):
                    sub_counts[cls["sub"]] += 1
        scopes[target["id"]] = _scopes(target["name"], classified, fam_counts, sub_counts)

    # --- Décision titre par titre
    rows = []              # titres affichés dans l'aperçu
    assigned = {}          # index du titre -> clé de destination
    buckets = defaultdict(list)
    already_sorted = 0
    removed_since = 0
    unclassified = 0

    for track in pool:
        if skip_sorted and track["id"] in in_targets:
            already_sorted += 1
            continue
        if skip_sorted and track["id"] in remembered:
            removed_since += 1
            if not retake_removed:
                continue
        cls, artist_name, is_primary = track_class(track, classes)
        artists = track.get("artists") or ()
        primary = artist_key(artists[0]) if artists else None
        row = {
            "u": track["uri"],
            "n": track.get("name") or "",
            "a": ", ".join(a.get("name") or "?" for a in artists) or "?",
            "k": primary or "",
            "g": class_label(cls),
            "r": "",
            "i": False,
        }
        index = len(rows)
        rows.append(row)

        destination = None
        # 1. Même artiste que des titres déjà rangés
        if by_artist and primary and presence.get(primary):
            counts = presence[primary]
            best_id, best_n = counts.most_common(1)[0]
            if best_n / float(sum(counts.values())) >= 0.6:
                destination = "t:" + best_id
                row["r"] = "%s est déjà dans « %s » (%d titre%s)" % (
                    artists[0].get("name") or "?", target_by_id[best_id]["name"],
                    best_n, "s" if best_n > 1 else "")
        # 2. Même genre qu'une playlist commencée
        if destination is None and cls:
            candidates = []
            if cls.get("sub"):
                candidates = [t for t in targets if ("sub", cls["sub"]) in scopes[t["id"]]]
            if not candidates:
                candidates = [t for t in targets if ("fam", cls["family"]) in scopes[t["id"]]]
            if candidates:
                chosen = max(candidates, key=lambda t: len(t["tracks"]))
                destination = "t:" + chosen["id"]
                row["i"] = len(candidates) > 1
                row["r"] = _reason(cls, artist_name, is_primary)
        # 3. Nouvelle playlist par genre
        if destination is None:
            if cls:
                row["r"] = _reason(cls, artist_name, is_primary)
                if level == "detail" and cls.get("sub"):
                    bucket = ("sub", cls["sub"])
                else:
                    bucket = ("fam", cls["family"])
            else:
                unclassified += 1
                row["r"] = "Aucun genre trouvé pour %s" % artist_name
                bucket = ("none", "")
            buckets[bucket].append(index)
        else:
            assigned[index] = destination

    # --- Regroupement des trop petits genres
    for key in [k for k in buckets if k[0] == "sub"]:
        if len(buckets[key]) < min_size:
            buckets[("fam", genres.SUBGENRES[key[1]][0])].extend(buckets.pop(key))
    for key in [k for k in buckets if k[0] == "fam"]:
        if len(buckets[key]) < min_size:
            buckets[("misc", "")].extend(buckets.pop(key))

    families_with_subs = {genres.SUBGENRES[k[1]][0] for k in buckets if k[0] == "sub"}
    for target_scopes in scopes.values():
        for kind, ident in target_scopes:
            if kind == "sub":
                families_with_subs.add(genres.SUBGENRES[ident][0])

    def bucket_name(key):
        kind, ident = key
        if kind == "sub":
            return genres.subgenre_name(ident)
        if kind == "fam":
            if level == "detail" and ident in families_with_subs:
                return genres.leftover_name(ident)
            return genres.family_name(ident)
        if kind == "misc":
            return genres.MISC_NAME
        return genres.UNCLASSIFIED_NAME

    def bucket_order(key):
        kind, ident = key
        if kind == "none":
            return (3, 0, 0)
        if kind == "misc":
            return (2, 0, 0)
        fam = ident if kind == "fam" else genres.SUBGENRES[ident][0]
        return (1, genres.FAMILY_ORDER.index(fam), 0 if kind == "sub" else 1, -len(buckets[key]))

    # --- Un groupe qui porte le nom d'une playlist cochée la complète (« Divers », « À trier »,
    #     le reste d'une famille) au lieu d'en créer une deuxième du même nom
    target_by_name = {}
    for target in targets:
        target_by_name.setdefault((target.get("name") or "").strip().casefold(), target)
    for key in list(buckets):
        same = target_by_name.get(bucket_name(key).strip().casefold())
        if same:
            for index in buckets.pop(key):
                assigned[index] = "t:" + same["id"]

    # --- Destinations
    target_ids = {t["id"] for t in targets}
    owned_by_name = {}
    for playlist in owned_playlists or ():
        if playlist["id"] in target_ids:
            continue
        owned_by_name.setdefault((playlist.get("name") or "").strip().casefold(), playlist)

    per_target = defaultdict(list)
    for index, destination in assigned.items():
        per_target[destination].append(index)

    def top_artists(indexes):
        counts = Counter(rows[i]["a"].split(", ")[0] for i in indexes)
        return [name for name, _ in counts.most_common(4)]

    destinations = []
    for target in targets:
        key = "t:" + target["id"]
        indexes = sorted(per_target.get(key, []))
        destinations.append({
            "key": key, "name": target["name"], "playlist_id": target["id"],
            "existing": True, "target": True, "kind": "target",
            "current_count": len(target["tracks"]), "url": target.get("url") or "",
            "scope": _scope_label(scopes[target["id"]]),
            "tracks": indexes, "top_artists": top_artists(indexes),
        })
    for key in sorted(buckets, key=bucket_order):
        indexes = sorted(buckets[key])
        if not indexes:
            continue
        name = bucket_name(key)
        match = owned_by_name.get(name.strip().casefold())
        destinations.append({
            "key": "g:%s:%s" % key, "name": name,
            "playlist_id": match["id"] if match else None,
            "existing": bool(match), "target": False,
            "kind": {"sub": "genre", "fam": "genre", "misc": "misc", "none": "none"}[key[0]],
            "current_count": match.get("total") if match else None,
            "url": (match.get("url") or "") if match else "",
            "scope": "", "tracks": indexes, "top_artists": top_artists(indexes),
        })

    to_sort = len(rows)
    summary = {
        "source_total": len(pool),
        "already_sorted": already_sorted,
        "removed_since": removed_since,
        "retake_removed": retake_removed,
        "to_sort": to_sort,
        "unclassified": unclassified,
        "skipped": dict(skipped or {}),
        "into_existing": sum(len(d["tracks"]) for d in destinations if d["existing"]),
        "new_playlists": sum(1 for d in destinations if not d["existing"] and d["tracks"]),
        "level": level,
        "min_size": min_size,
    }
    return {"summary": summary, "destinations": destinations, "tracks": rows}
