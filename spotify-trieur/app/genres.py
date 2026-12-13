# -*- coding: utf-8 -*-
"""Classement des artistes par genre musical.

Logique pure (aucun accès réseau) : on reçoit les étiquettes trouvées sur
MusicBrainz et Deezer pour un artiste, et on en déduit une famille
(« Rap », « Électro »...) et, quand c'est possible, un sous-genre
(« Rap FR », « House »...).
"""

import re
import unicodedata
from collections import defaultdict

# ---------------------------------------------------------------------------
# Familles et sous-genres
# ---------------------------------------------------------------------------

# identifiant -> nom affiché (l'ordre sert aussi à l'affichage)
FAMILIES = {
    "rap": "Rap",
    "pop": "Pop",
    "chanson": "Chanson française",
    "rock": "Rock",
    "metal": "Metal",
    "electro": "Électro",
    "rnb": "R&B / Soul",
    "reggae": "Reggae / Dancehall",
    "latino": "Latino",
    "afro": "Afro",
    "monde": "Musiques du monde",
    "jazz": "Jazz / Blues",
    "classique": "Classique",
    "bo": "Musiques de films & jeux vidéo",
    "country": "Country / Folk",
    "jeunesse": "Jeunesse",
    "religieux": "Gospel / Religieux",
}
FAMILY_ORDER = list(FAMILIES)

# identifiant -> (famille, nom affiché)
SUBGENRES = {
    "rap_fr": ("rap", "Rap FR"),
    "rap_us": ("rap", "Rap US"),
    "rap_uk": ("rap", "Rap UK"),
    "pop_fr": ("pop", "Pop FR"),
    "pop_asie": ("pop", "K-pop / J-pop"),
    "rock_fr": ("rock", "Rock FR"),
    "rock_classique": ("rock", "Rock classique"),
    "rock_alt": ("rock", "Rock alternatif / Indé"),
    "punk": ("rock", "Punk / Emo"),
    "hard_rock": ("rock", "Hard rock"),
    "pop_rock": ("rock", "Pop rock"),
    "house": ("electro", "House"),
    "techno": ("electro", "Techno"),
    "trance": ("electro", "Trance"),
    "dnb": ("electro", "Drum & Bass"),
    "bass": ("electro", "Dubstep / Bass"),
    "hard": ("electro", "Hardstyle / Hardcore"),
    "phonk": ("electro", "Phonk"),
    "synthwave": ("electro", "Synthwave"),
    "chill": ("electro", "Chill / Lo-fi"),
    "edm": ("electro", "EDM / Dance"),
    "rnb": ("rnb", "R&B"),
    "soul": ("rnb", "Soul / Funk"),
    "disco": ("rnb", "Disco"),
    "reggae": ("reggae", "Reggae"),
    "dancehall": ("reggae", "Dancehall"),
    "reggaeton": ("latino", "Reggaeton"),
    "zouk": ("monde", "Zouk / Kompa"),
    "oriental": ("monde", "Raï / Oriental"),
    "bresil": ("monde", "Brésil"),
    "inde": ("monde", "Inde / Bollywood"),
    "jazz": ("jazz", "Jazz"),
    "blues": ("jazz", "Blues"),
    "country": ("country", "Country"),
    "folk": ("country", "Folk / Acoustique"),
}

# Nom du groupe « reste de la famille » quand des sous-genres existent à côté.
LEFTOVER_NAMES = {"pop": "Pop internationale"}

UNCLASSIFIED_KEY = "non_classe"
UNCLASSIFIED_NAME = "À trier (non classé)"
MISC_KEY = "divers"
MISC_NAME = "Divers"


def family_name(fam):
    return FAMILIES.get(fam, fam)


def subgenre_name(sub):
    return SUBGENRES[sub][1]


def leftover_name(fam):
    return LEFTOVER_NAMES.get(fam, "%s (autres)" % FAMILIES[fam])


# ---------------------------------------------------------------------------
# Normalisation de texte
# ---------------------------------------------------------------------------

_DASHES = "‐‑‒–—―−"
_SEPARATORS = re.compile(r"[\-_/.,;:!?()\[\]{}\"'’`´]+")
_SPACES = re.compile(r"\s+")


def normalize(text):
    """minuscules, sans accents, ponctuation remplacée par des espaces."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("œ", "oe").replace("æ", "ae")
    for d in _DASHES:
        text = text.replace(d, " ")
    text = _SEPARATORS.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def name_key(text):
    """Clé de comparaison stricte pour les noms d'artistes."""
    return re.sub(r"[^a-z0-9]+", "", normalize(text).replace("&", "and"))


# ---------------------------------------------------------------------------
# Règles : étiquette -> (famille, sous-genre)
# ---------------------------------------------------------------------------
# (famille, sous-genre ou None, poids, niveau, [expressions])
# niveau 0 = expression précise ; niveau 1 = mot générique, utilisé seulement
# si aucune expression précise ne correspond à l'étiquette.
# Pour une étiquette donnée, c'est l'expression la plus longue qui gagne.

_RULES = [
    # --- Rap
    ("rap", "rap_fr", 1.0, 0, [
        "french hip hop", "french rap", "rap francais", "rap fr", "hip hop francais",
        "rap francophone", "french trap", "french drill", "drill francais", "rap marseillais",
        "belgian hip hop", "rap belge", "pop urbaine", "rap conscient", "afro trap", "afrotrap",
        "french rapper", "rappeur francais", "belgian rapper",
    ]),
    ("rap", "rap_uk", 1.0, 0, [
        "uk hip hop", "uk rap", "uk drill", "british hip hop", "british rap", "grime", "road rap",
        "british rapper", "english rapper", "uk rapper",
    ]),
    ("rap", "rap_us", 1.0, 0, [
        "southern hip hop", "east coast hip hop", "west coast hip hop", "atlanta hip hop",
        "chicago drill", "memphis rap", "dirty south", "crunk", "g funk", "hyphy", "chicano rap",
        "detroit hip hop", "houston hip hop", "new york drill", "brooklyn drill", "east coast",
        "west coast", "midwest hip hop", "us rapper", "american rapper", "canadian rapper",
    ]),
    ("rap", None, 1.0, 0, [
        "hip hop", "rap", "trap", "drill", "boom bap", "horrorcore", "plugg", "pluggnb",
        "jazz rap", "country rap", "alternative hip hop", "rapper", "rappeur", "rappeuse",
        "emcee", "hip hop duo", "hip hop group", "electro hip hop",
    ]),
    # --- Pop
    ("pop", "pop_asie", 1.0, 0, [
        "k pop", "kpop", "korean pop", "j pop", "jpop", "japanese pop", "c pop", "mandopop",
        "cantopop", "city pop", "musique asiatique", "asian music",
    ]),
    ("pop", "pop_fr", 1.0, 0, [
        "french pop", "pop francaise", "french indie pop", "french synthpop", "french electropop",
    ]),
    ("pop", None, 1.0, 0, [
        "dance pop", "electropop", "electro pop", "synth pop", "synthpop", "indie pop", "art pop",
        "dream pop", "psychedelic pop", "alternative pop", "alt pop", "bedroom pop", "hyperpop",
        "teen pop", "bubblegum pop", "chamber pop", "baroque pop", "sophisti pop", "europop",
        "adult contemporary", "boy band", "boy group", "girl group", "international pop",
        "variete internationale",
        "pop internationale", "indietronica",
    ]),
    ("pop", None, 1.0, 1, ["pop"]),
    # --- Chanson française
    ("chanson", None, 1.0, 0, [
        "chanson francaise", "nouvelle chanson francaise", "chanson", "variete francaise",
        "variete", "french chanson", "musette", "ye ye", "yeye", "chanson quebecoise",
    ]),
    # --- Metal (tout ce qui contient le mot « metal »)
    ("metal", None, 1.0, 0, [
        "metal", "metalcore", "deathcore", "djent", "grindcore", "sludge", "mathcore",
        "nu metal", "rap metal", "trap metal", "funk metal", "heavy metal", "thrash metal",
        "death metal", "black metal", "alternative metal", "glam metal", "folk metal",
    ]),
    # --- Rock
    ("rock", "rock_fr", 1.0, 0, ["french rock", "rock francais", "rock francophone"]),
    ("rock", "pop_rock", 1.0, 0, ["pop rock", "soft rock", "power pop"]),
    ("rock", "punk", 1.0, 0, [
        "punk", "pop punk", "punk rock", "hardcore punk", "post hardcore", "skate punk", "emo",
        "screamo", "ska punk", "melodic hardcore",
    ]),
    ("rock", "hard_rock", 1.0, 0, ["hard rock", "aor"]),
    ("rock", "rock_classique", 1.0, 0, [
        "classic rock", "rock and roll", "rock & roll", "rock n roll", "rockabilly", "blues rock",
        "progressive rock", "prog rock", "psychedelic rock", "glam rock", "southern rock",
        "arena rock", "krautrock", "art rock", "roots rock", "heartland rock", "surf rock",
        "british invasion", "symphonic rock", "space rock", "acid rock", "yacht rock",
        "album rock", "merseybeat", "funk rock", "rock classique",
    ]),
    ("rock", "rock_alt", 1.0, 0, [
        "alternative rock", "alt rock", "indie rock", "post punk", "new wave", "shoegaze",
        "grunge", "britpop", "garage rock", "noise rock", "math rock", "post rock",
        "neo psychedelia", "college rock", "madchester", "stoner rock", "gothic rock",
        "post grunge", "rock alternatif", "rap rock", "indie pop rock", "rock inde",
    ]),
    ("rock", "rock_alt", 0.8, 1, ["alternative", "alternatif", "indie"]),
    ("rock", None, 1.0, 1, ["rock"]),
    # --- Électro
    ("electro", None, 1.0, 0, ["techno house"]),  # sous-genre Deezer « Techno/House »
    ("electro", "chill", 1.0, 0, [
        "lo fi", "lofi", "lo fi hip hop", "lofi hip hop", "lo fi beats", "chillhop", "trip hop",
        "chillout", "chill out", "downtempo", "ambient", "new age", "idm", "chillwave", "lounge",
        "dark ambient", "psybient", "meditation",
    ]),
    ("electro", "house", 1.0, 0, ["house", "french touch", "hip house"]),
    ("electro", "hard", 1.0, 0, [
        "hardstyle", "rawstyle", "hardcore techno", "happy hardcore", "gabber", "frenchcore",
        "uk hardcore", "speedcore", "hard dance", "jumpstyle", "uptempo hardcore", "makina",
        "hardtek", "tekno", "hardbass",
    ]),
    ("electro", "techno", 1.0, 0, ["techno", "schranz"]),
    ("electro", "trance", 1.0, 0, ["trance", "psytrance", "goa"]),
    ("electro", "dnb", 1.0, 0, [
        "drum and bass", "drum & bass", "drum n bass", "dnb", "d&b", "jungle", "liquid funk",
        "neurofunk", "breakcore", "jump up",
    ]),
    ("electro", "bass", 1.0, 0, [
        "dubstep", "brostep", "riddim", "future bass", "bass music", "uk garage", "speed garage",
        "2 step", "bassline", "breakbeat", "future garage", "edm trap", "trap edm", "glitch hop",
        "moombahton",
    ]),
    ("electro", "phonk", 1.0, 0, ["phonk", "drift phonk", "brazilian phonk", "phonk brasileiro"]),
    ("electro", "synthwave", 1.0, 0, [
        "synthwave", "retrowave", "outrun", "vaporwave", "darksynth", "chillsynth", "future funk",
    ]),
    ("electro", "edm", 1.0, 0, [
        "edm", "eurodance", "big room", "dancefloor", "complextro", "hands up", "italo dance",
        "tecktonik", "electroclash", "electro swing", "eurobeat", "nightcore", "future rave",
        "electronic dance music", "alternative dance", "indie dance",
    ]),
    ("electro", "edm", 0.5, 1, ["dance"]),
    ("electro", None, 1.0, 1, ["electronic", "electronica", "electro", "electronique"]),
    # --- R&B / Soul / Funk
    ("rnb", "rnb", 1.0, 0, [
        "r&b", "rnb", "r and b", "r n b", "rhythm and blues", "contemporary r&b",
        "alternative r&b", "trap soul", "new jack swing", "quiet storm",
    ]),
    ("rnb", "soul", 1.0, 0, [
        "soul", "neo soul", "motown", "northern soul", "funk", "p funk", "doo wop",
        "blue eyed soul",
    ]),
    ("rnb", "disco", 1.0, 0, ["disco", "nu disco", "italo disco", "boogie", "post disco"]),
    # --- Reggae
    ("reggae", "dancehall", 1.0, 0, ["dancehall", "ragga", "raggamuffin", "soca", "shatta", "bouyon"]),
    ("reggae", "reggae", 1.0, 0, ["reggae", "roots reggae", "dub", "rocksteady", "ska", "lovers rock"]),
    # --- Latino
    ("latino", "reggaeton", 1.0, 0, [
        "reggaeton", "trap latino", "latin trap", "urbano latino", "latin urban", "dembow",
        "perreo", "neoperreo", "latin hip hop",
    ]),
    ("latino", None, 1.0, 0, [
        "latin", "latino", "salsa", "bachata", "cumbia", "merengue", "bolero", "tango",
        "mariachi", "ranchera", "regional mexican", "corrido", "corridos tumbados", "norteno",
        "vallenato", "musique traditionnelle mexicaine", "flamenco",
    ]),
    # --- Afro
    ("afro", None, 1.0, 0, [
        "afrobeats", "afrobeat", "afropop", "afro pop", "afroswing", "afro fusion", "afrofusion",
        "amapiano", "azonto", "highlife", "coupe decale", "ndombolo", "soukous",
        "rumba congolaise", "congolese rumba", "naija", "bongo flava", "gqom", "kuduro",
        "mbalax", "afro", "musique africaine", "african", "hiplife", "afro soul", "makossa",
        "kwaito",
    ]),
    # --- Musiques du monde
    ("monde", "zouk", 1.0, 0, ["zouk", "kompa", "compas", "konpa", "kizomba", "biguine", "sega", "maloya"]),
    ("monde", "oriental", 1.0, 0, [
        "rai", "chaabi", "arabic", "arabe", "musique arabe", "arabic pop", "oriental",
        "mahraganat", "khaleeji", "gnawa", "turkish", "turkish pop", "arabesk",
    ]),
    ("monde", "bresil", 1.0, 0, [
        "musique bresilienne", "brazilian", "samba", "bossa nova", "mpb", "sertanejo", "forro",
        "pagode", "funk carioca", "baile funk", "brazilian funk", "funk brasileiro",
        "funk mandelao", "axe", "bresil", "bresilien", "bresilienne", "brasil",
    ]),
    ("monde", "inde", 1.0, 0, [
        "musique indienne", "bollywood", "indian", "filmi", "bhangra", "desi", "punjabi",
    ]),
    ("monde", None, 1.0, 0, [
        "world music", "worldbeat", "musique traditionnelle", "celtic", "fado", "greek",
        "balkan", "klezmer", "polka", "musique du monde", "musiques du monde",
    ]),
    ("monde", None, 0.8, 1, ["world", "traditional", "folklore"]),
    # --- Jazz / Blues
    ("jazz", "jazz", 1.0, 0, [
        "jazz", "bebop", "swing", "big band", "smooth jazz", "jazz fusion", "jazz funk",
        "soul jazz", "latin jazz", "hard bop", "gypsy jazz", "jazz manouche", "dixieland",
        "ragtime",
    ]),
    ("jazz", "blues", 1.0, 0, ["blues"]),
    # --- Classique
    ("classique", None, 1.0, 0, [
        "classical", "classique", "baroque", "opera", "symphony", "orchestral", "chamber music",
        "choral", "contemporary classical", "neoclassical", "modern classical",
        "classical music", "musique classique", "string quartet", "early music",
        "classical crossover",
    ]),
    ("classique", None, 0.5, 1, ["piano", "composer", "conductor", "pianist", "violinist", "orchestra"]),
    # --- Musiques de films, jeux vidéo
    ("bo", None, 1.0, 0, [
        "films jeux video", "jeux video", "musiques de films", "musique de film",
        "bande originale", "bandes originales", "soundtrack", "soundtracks", "film score",
        "film soundtrack", "score", "ost", "video game music", "video game", "vgm", "anime",
        "musicals", "musical theatre", "show tunes", "broadway", "disney", "comedies musicales",
        "film composer", "tv soundtrack",
    ]),
    # --- Country / Folk
    ("country", "country", 1.0, 0, [
        "country", "americana", "bluegrass", "honky tonk", "alternative country", "alt country",
    ]),
    ("country", "folk", 1.0, 0, [
        "folk", "indie folk", "contemporary folk", "chamber folk", "folk pop", "freak folk",
        "neofolk", "anti folk", "stomp and holler",
    ]),
    ("country", "folk", 0.5, 1, ["singer songwriter", "singer & songwriter", "acoustic"]),
    # --- Divers
    ("jeunesse", None, 1.0, 0, [
        "jeunesse", "children", "childrens music", "children s music", "kids", "nursery rhymes",
        "comptines", "enfants", "lullaby",
    ]),
    ("religieux", None, 1.0, 0, [
        "musique religieuse", "gospel", "worship", "ccm", "contemporary christian", "nasheed",
    ]),
    ("religieux", None, 0.8, 1, ["christian", "religious", "praise"]),
]

_ALNUM = "a-z0-9"


def _compile_rules():
    compiled = []
    for order, (fam, sub, weight, tier, phrases) in enumerate(_RULES):
        if fam not in FAMILIES:
            raise ValueError("famille inconnue : %s" % fam)
        if sub is not None and SUBGENRES.get(sub, (None,))[0] != fam:
            raise ValueError("sous-genre incohérent : %s / %s" % (fam, sub))
        for phrase in phrases:
            norm = normalize(phrase)
            regex = re.compile(r"(?<![%s])%s(?![%s])" % (_ALNUM, re.escape(norm), _ALNUM))
            compiled.append((norm, regex, tier, order, fam, sub, weight))
    return compiled


_COMPILED = _compile_rules()
_TAG_CACHE = {}


def match_tag(tag):
    """Renvoie (famille, sous-genre, poids) pour une étiquette, ou None."""
    norm = normalize(tag)
    if norm in _TAG_CACHE:
        return _TAG_CACHE[norm]
    best = None
    best_rank = None
    for phrase, regex, tier, order, fam, sub, weight in _COMPILED:
        if phrase not in norm or not regex.search(norm):
            continue
        rank = (tier, -len(phrase), order)
        if best_rank is None or rank < best_rank:
            best_rank = rank
            best = (fam, sub, weight)
    if len(_TAG_CACHE) < 50000:
        _TAG_CACHE[norm] = best
    return best


# ---------------------------------------------------------------------------
# Pays / langue
# ---------------------------------------------------------------------------

_AREA_TO_COUNTRY = {
    "france": "FR", "belgium": "BE", "belgique": "BE", "switzerland": "CH", "canada": "CA",
    "united states": "US", "united kingdom": "GB", "england": "GB", "scotland": "GB",
    "wales": "GB", "ireland": "IE", "south korea": "KR", "japan": "JP", "china": "CN",
    "monaco": "MC", "luxembourg": "LU", "quebec": "CA",
}

_TEXT_HINTS = [
    (re.compile(r"(?<![a-z])(french|francais|francaise|france|francophone)(?![a-z])"), "FR"),
    (re.compile(r"(?<![a-z])(belgian|belge|belgium)(?![a-z])"), "BE"),
    (re.compile(r"(?<![a-z])(american|usa|us rapper|united states)(?![a-z])"), "US"),
    (re.compile(r"(?<![a-z])(canadian)(?![a-z])"), "CA"),
    (re.compile(r"(?<![a-z])(british|english|uk|scottish|welsh)(?![a-z])"), "GB"),
    (re.compile(r"(?<![a-z])(south korean|korean)(?![a-z])"), "KR"),
    (re.compile(r"(?<![a-z])(japanese)(?![a-z])"), "JP"),
]
_FRENCH_HINT = re.compile(r"(?<![a-z])(french|francais|francaise|francophone|quebecois)(?![a-z])")

_US_SET = {"US", "CA"}
_UK_SET = {"GB", "IE"}
_ASIA_SET = {"KR", "JP", "CN", "TW", "HK"}

# Mots qu'on ne trouve (presque) que dans des titres en français.
_FR_WORDS = {
    "les", "une", "je", "dans", "avec", "pas", "mes", "mon", "suis", "ouais", "aux", "nous",
    "vous", "sans", "comme", "tout", "toute", "jamais", "toujours", "vie", "nuit", "coeur",
    "frere", "quoi", "moi", "toi", "trop", "petit", "petite", "rien", "encore", "elle", "ils",
    "ses", "tes", "cette", "tres", "faire", "dire", "demain", "hier", "jour", "soir", "ciel",
    "reve", "reves", "temps", "bande", "fleur", "fleurs", "monde", "noir", "noire", "seul",
    "seule", "enfant", "enfants", "mec", "mecs", "gars", "bebe", "cherie", "maman", "ville",
}
_OTHER_WORDS = {
    "the", "you", "my", "and", "of", "with", "your", "is", "we", "what", "love", "for", "it",
    "me", "to", "in", "on", "all", "be", "this", "that", "from", "like", "up", "down", "out",
    "night", "life", "don", "can", "baby", "girl", "boy", "one", "no",
    "el", "los", "las", "mi", "con", "por", "una", "yo", "mas", "del", "lo", "al", "es",
    "esta", "para", "sin", "muy", "pero", "soy", "noche", "dia", "vida", "nada", "todo",
    "amor", "corazon", "voce", "nao", "meu", "minha", "um", "uma",
    "il", "che", "non", "per", "sono", "der", "die", "das", "und", "ich", "nicht",
}
_FR_ELISION = re.compile(r"(?<![a-z])(j|c|qu|n|m|t|s)'[a-zéèêàâîôûç]", re.I)
_FR_CHARS = re.compile(r"[éèêëàâùûîïôçœ]", re.I)
_FEAT = re.compile(r"\((feat|ft|avec|with)\.?[^)]*\)|\[(feat|ft)\.?[^\]]*\]| - .*$", re.I)


def looks_french(titles):
    """Indice faible : les titres de l'artiste ressemblent-ils à du français ?"""
    fr_titles = 0
    other_titles = 0
    strongest = 0
    for title in titles or ():
        raw = _FEAT.sub("", title or "")
        words = normalize(raw).split()
        fr = sum(1 for w in words if w in _FR_WORDS)
        fr += len(_FR_ELISION.findall(raw))
        fr += 1 if _FR_CHARS.search(raw) else 0
        other = sum(1 for w in words if w in _OTHER_WORDS)
        if fr > other:
            fr_titles += 1
            strongest = max(strongest, fr - other)
        elif other > fr:
            other_titles += 1
    if fr_titles >= 2 and fr_titles >= 2 * other_titles:
        return True
    return fr_titles == 1 and other_titles == 0 and strongest >= 2 and len(titles) == 1


# ---------------------------------------------------------------------------
# Classement d'un artiste
# ---------------------------------------------------------------------------

DEEZER_WEIGHT = 2.5
DISAMBIGUATION_WEIGHT = 1.5
_FRENCH_ISRC = ("FR", "FX")     # codes ISRC attribués aux labels français


def french_isrc_share(isrcs):
    """Part des titres sortis chez un label français, d'après les deux premières lettres
    de leur code ISRC. Renvoie (part entre 0 et 1, nombre de codes examinés)."""
    codes = [code[:2].upper() for code in isrcs or () if isinstance(code, str) and len(code) >= 5]
    if not codes:
        return 0.0, 0
    return sum(1 for code in codes if code in _FRENCH_ISRC) / float(len(codes)), len(codes)


def _count(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _mb_weight(count, top):
    """Poids d'une étiquette : 10 pour la plus votée, beaucoup moins pour les autres.

    Le carré évite qu'une série de petites étiquettes voisines (« country »,
    « country pop », « contemporary country ») l'emporte sur l'étiquette principale.
    """
    if count < 1:
        return 0.3
    return (1.0 + 9.0 * count / float(max(top, 1))) ** 2 / 10.0


def _votes_from_candidate(cand):
    """Votes (famille / sous-genre) d'une fiche MusicBrainz + indices de pays."""
    fam_votes = defaultdict(float)
    sub_votes = defaultdict(float)
    matched = []
    french_hint = False
    country = (cand.get("p") or "").upper() or None
    if not country:
        country = _AREA_TO_COUNTRY.get(normalize(cand.get("z")))
    tag_list = [(tag, _count(count)) for tag, count in cand.get("t") or ()]
    top = max([count for _, count in tag_list] or [1])
    for tag, count in tag_list:
        weight = _mb_weight(count, top)
        norm = normalize(tag)
        if _FRENCH_HINT.search(norm):
            french_hint = True
        hit = match_tag(tag)
        if hit:
            fam, sub, rule_weight = hit
            fam_votes[fam] += weight * rule_weight
            if sub:
                sub_votes[sub] += weight * rule_weight
            matched.append((weight * rule_weight, tag))
    disamb = cand.get("d") or ""
    if disamb and len(disamb) <= 90:
        norm = normalize(disamb)
        if _FRENCH_HINT.search(norm):
            french_hint = True
        if not country:
            for regex, code in _TEXT_HINTS:
                if regex.search(norm):
                    country = code
                    break
        hit = match_tag(disamb)
        if hit:
            fam, sub, rule_weight = hit
            fam_votes[fam] += DISAMBIGUATION_WEIGHT * rule_weight
            if sub:
                sub_votes[sub] += DISAMBIGUATION_WEIGHT * rule_weight
    return fam_votes, sub_votes, matched, country, french_hint


def _best(votes):
    if not votes:
        return None, 0.0
    key = max(sorted(votes), key=lambda k: votes[k])
    return key, votes[key]


def choose_candidate(name, candidates, deezer_family=None):
    """Choisit la bonne fiche MusicBrainz parmi les homonymes."""
    if not candidates:
        return None
    wanted = name_key(name)
    exact = [c for c in candidates if c.get("m") or name_key(c.get("n")) == wanted]
    if not exact:
        return None
    if len(exact) == 1:
        return exact[0]

    def rank(item):
        index, cand = item
        fam_votes = _votes_from_candidate(cand)[0]
        fam, score = _best(fam_votes)
        agrees = 1 if (deezer_family and fam == deezer_family) else 0
        return (-agrees, -(cand.get("s") or 0), -sum(fam_votes.values()), index)

    return min(enumerate(exact), key=rank)[1]


def classify_artist(name, mb_candidates=None, deezer_genres=None, titles=None, isrcs=None):
    """Classe un artiste.

    mb_candidates : liste de fiches {"n": nom, "s": score, "p": pays, "z": zone,
                    "d": précision, "t": [[étiquette, votes], ...]}
    deezer_genres : genres Deezer de ses albums, [[nom, nombre d'albums], ...]
                    (une simple liste de noms est acceptée aussi)
    titles        : titres de l'artiste dans la bibliothèque (indice de langue)
    isrcs         : codes ISRC de ces titres (indice : label français ou non)

    Renvoie {"family", "sub", "country", "french", "french_from_titles", "french_from_isrc",
    "confidence", "tags", "source"}.
    """
    fam_votes = defaultdict(float)
    sub_votes = defaultdict(float)
    matched = []
    sources = []

    dz_votes = defaultdict(float)
    dz_items = []
    for item in deezer_genres or ():
        if isinstance(item, (list, tuple)):
            if item and isinstance(item[0], str):
                dz_items.append((item[0], max(1, _count(item[1])) if len(item) > 1 else 1))
        elif isinstance(item, str):
            dz_items.append((item, 1))
    dz_top = float(max([count for _, count in dz_items] or [1]))
    for genre, count in dz_items:
        share = count / dz_top
        hit = match_tag(genre)
        if hit and share >= 0.2:      # un genre présent sur très peu d'albums ne compte pas
            fam, sub, rule_weight = hit
            weight = DEEZER_WEIGHT * rule_weight * share
            dz_votes[fam] += weight
            fam_votes[fam] += weight
            if sub:
                sub_votes[sub] += weight
            matched.append((weight, genre))
    if dz_votes:
        sources.append("Deezer")
    deezer_family = _best(dz_votes)[0]

    country = None
    french_hint = False
    cand = choose_candidate(name, mb_candidates, deezer_family)
    if cand:
        c_fam, c_sub, c_matched, country, french_hint = _votes_from_candidate(cand)
        for key, value in c_fam.items():
            fam_votes[key] += value
        for key, value in c_sub.items():
            sub_votes[key] += value
        matched.extend(c_matched)
        if c_fam:
            sources.insert(0, "MusicBrainz")

    family, score = _best(fam_votes)
    total = sum(fam_votes.values())
    if not family or score < 1.0:
        return {"family": None, "sub": None, "country": country, "french": False,
                "french_from_titles": False, "french_from_isrc": False, "confidence": 0.0,
                "tags": [], "source": None}

    # Francophone : pays, ou étiquette explicite (« french », « rap français »...)
    french = french_hint or country in ("FR", "MC", "LU") or (country == "BE" and family == "rap")
    french_from_titles = False
    french_from_isrc = False
    if not french:
        # Indices de secours : titres sortis chez un label français, ou titres en français.
        # Sans pays connu, une majorité suffit ; pour contredire un pays étranger (homonyme
        # possible), il faut au moins trois titres presque tous français.
        share, examined = french_isrc_share(isrcs)
        if (not country and examined and share >= 0.6) or (examined >= 3 and share >= 0.8):
            french = french_from_isrc = True
        elif not country and looks_french(titles):
            french = french_from_titles = True

    family_subs = {s: v for s, v in sub_votes.items() if SUBGENRES[s][0] == family}
    if family in ("rap", "pop", "rock") and french:
        family_subs[family + "_fr"] = family_subs.get(family + "_fr", 0.0) + 1000.0
    elif family == "rap":
        if country in _US_SET:
            family_subs["rap_us"] = family_subs.get("rap_us", 0.0) + 6.0
        elif country in _UK_SET:
            family_subs["rap_uk"] = family_subs.get("rap_uk", 0.0) + 6.0
    elif family == "pop" and country in _ASIA_SET:
        family_subs["pop_asie"] = family_subs.get("pop_asie", 0.0) + 6.0
    sub = _best(family_subs)[0]

    seen = set()
    tags = []
    for weight, tag in sorted(matched, key=lambda m: -m[0]):
        key = normalize(tag)
        hit = match_tag(tag)
        if key in seen or not hit or hit[0] != family:
            continue
        seen.add(key)
        tags.append(tag)
        if len(tags) == 3:
            break

    return {
        "family": family,
        "sub": sub,
        "country": country,
        "french": french,
        "french_from_titles": french_from_titles,
        "french_from_isrc": french_from_isrc,
        "confidence": round(score / total, 2) if total else 0.0,
        "tags": tags,
        "source": " + ".join(sources) if sources else None,
    }


def _playlist_names():
    names = {}
    for fam in FAMILIES:
        names[normalize(family_name(fam))] = ("fam", fam)
        names[normalize(leftover_name(fam))] = ("fam", fam)
    for sub in SUBGENRES:
        names[normalize(subgenre_name(sub))] = ("sub", sub)
    names[normalize(MISC_NAME)] = ("misc", "")
    names[normalize(UNCLASSIFIED_NAME)] = ("none", "")
    return names


_PLAYLIST_NAMES = _playlist_names()


def playlist_scope(name):
    """Si `name` est un nom de playlist que l'appli donne elle-même, dit ce qu'elle contient.

    Renvoie ("fam", famille), ("sub", sous-genre), ("misc", "") pour « Divers »,
    ("none", "") pour les titres sans genre, ou None pour tout autre nom. Les noms à
    plusieurs genres (« Jazz / Blues », « R&B / Soul ») et « Rock classique » ne se devinent
    pas mot par mot : c'est le nom entier qui compte.
    """
    return _PLAYLIST_NAMES.get(normalize(name))


def classify_text(text):
    """Classe un simple texte (par exemple le nom d'une playlist)."""
    hit = match_tag(text)
    if not hit:
        return None, None
    fam, sub, _ = hit
    norm = normalize(text)
    if sub is None and fam in ("rap", "pop", "rock"):
        if re.search(r"(?<![a-z])(fr|francais|francaise|french|france|francophone)(?![a-z])", norm):
            sub = fam + "_fr"
        elif fam == "rap" and re.search(r"(?<![a-z])(us|usa|americain|american|cainri|ricain)(?![a-z])", norm):
            sub = "rap_us"
        elif fam == "rap" and re.search(r"(?<![a-z])(uk|anglais|british)(?![a-z])", norm):
            sub = "rap_uk"
    return fam, sub
