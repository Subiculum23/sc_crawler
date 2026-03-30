"""
genre_utils.py
──────────────
Shared genre normalisation, fuzzy clustering, and filtering logic.
Used by both sc_genre_playlists.py and analyze_tags.py.

Edit ALIASES and BLOCKLIST freely to tune what becomes a playlist.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

try:
    from rapidfuzz.distance import Levenshtein as _Lev
    FUZZY_AVAILABLE = True
except ImportError:
    FUZZY_AVAILABLE = False


# ══════════════════════════════════════════════════════════════
#  NORMALISATION HELPER  (used by alias lookup)
# ══════════════════════════════════════════════════════════════

def _norm(tag: str) -> str:
    """Lowercase, collapse whitespace and light punctuation for comparison."""
    t = tag.lower().strip()
    t = re.sub(r'[\s\-_/]+', ' ', t)
    t = re.sub(r'[^\w\s&]', '', t)
    return t.strip()


# ══════════════════════════════════════════════════════════════
#  ALIASES  —  forced canonical names
#  Key   = normalised form of what artists type (_norm applied)
#  Value = canonical playlist name
#
#  Rule: every entry whose _norm() equals a key gets mapped to
#  the value. Case, hyphens, slashes are ignored in lookup.
# ══════════════════════════════════════════════════════════════
ALIASES: dict[str, str] = {
    # ── Drum & Bass ───────────────────────────────────────────
    "dnb":                  "Drum & Bass",
    "d&b":                  "Drum & Bass",
    "drum and bass":        "Drum & Bass",
    "drumandbass":          "Drum & Bass",
    "drum&bass":            "Drum & Bass",
    "drumnbass":            "Drum & Bass",
    "drum n bass":          "Drum & Bass",
    "drumbass":             "Drum & Bass",
    "drum & bass":          "Drum & Bass",
    "DnB":              "Drum & Bass",
    "dnb":              "Drum & Bass",   # already there
    "DnB":              "Drum & Bass",   # add explicit capitalised version

    # ── Hard DnB ─────────────────────────────────────────────
    "hard dnb":             "Hard DnB",
    "hard d&b":             "Hard DnB",
    "harddnb":              "Hard DnB",
    "hardnb":               "Hard DnB",
    "hard drum n bass":     "Hard DnB",
    "hard drum and bass":   "Hard DnB",
    "darkdnb":              "Hard DnB",

    # ── Tekno ────────────────────────────────────────────────
    "tekno":                "Tekno",
    "tekkno":               "Tekno",
    "tekk":                 "Tekno",
    "tek":                  "Tekno",
    "melodic tekno":    "Tekno",
    "melodictekno":     "Tekno",
    "mental tekno":     "Mental",
    "mental tekno":     "Mental",

    # ── Techno (keep separate from Tekno) ────────────────────
    "techno":               "Techno",

    # ── Hardtek ──────────────────────────────────────────────
    "hardtek":              "Hardtek",
    "hard tek":             "Hardtek",
    "hard-tek":             "Hardtek",
    "hardtekk":             "Hardtek",
    "hardteck":             "Hardtek",
    "hardctek":             "Hardtek",
    "hardtekno":            "Hardtek",
    "hard tekno":           "Hardtek",
    "hardtech":             "Hardtek",
    "hardstep":             "Hard DnB",
    "darkstep":             "Hard DnB",
    "melodic tekno":    "Tekno",
    "melodictekno":     "Tekno",
    "mental tekno":     "Mental",
    "neuropumpcore":    "Hardtek",
    "neuropumpcore":    "Hardtek",   # already caught by norm
    "pumping tribe":    "Tribe",
    "pumpingtribe":     "Tribe",
    # ── Hardcore Techno ───────────────────────────────────────
    "hardcore techno":      "Hardcore Techno",   # wrong — should be "Hardcore Techno"
    "hard techno":          "Hardcore Techno",
    "hardtechno":           "Hardcore Techno",
    "hardcore tekno":       "Hardtek",
    "hardcore-tekno":       "Hardtek",

    # ── Hardcore ─────────────────────────────────────────────
    "hardcore":             "Hardcore",

    # ── Frenchcore ───────────────────────────────────────────
    "frenchcore":           "Frenchcore",

    # ── Jungle ───────────────────────────────────────────────
    "jungle":               "Jungle",

    # ── Tribe ────────────────────────────────────────────────
    "tribe":                "Tribe",

    # ── Rave ─────────────────────────────────────────────────
    "rave":                 "Tekno",

    # ── Acid ─────────────────────────────────────────────────
    "acid":                 "Tekno",

    # ── Gabber ───────────────────────────────────────────────
    "gabber":               "Hardcore",
    "gabba":                "Hardcore",

    # ── Breaks ───────────────────────────────────────────────
    "breaks":               "Breaks",

    # ── Acid Tekno ───────────────────────────────────────────
    "acid tekno":           "Acidtekno",
    "acid-tek":             "Acidtekno",
    "acidtekno":            "Acidtekno",
    "acidtek":              "Acidtekno",
    "acid techno":          "Acidtekno",
    "acid tek":             "Acidtekno",

    # ── Tribe sub-genres ─────────────────────────────────────
    "raggatek":             "Hardtek",
    "ragga tek":            "Hardtek",
    "ragga-tek":            "Hardtek",
    "jungletek":            "Jungletek",
    "jungle tek":           "Jungletek",
    "jungle / tek":         "Jungletek",
    "jungletekno":          "Jungletek",
    "tekno tribe":          "Tribe",
    "teknotribe":           "Tribe",
    "tribetekno":           "Tribe",
    "hardtek tribe":        "Hardtek",
    "hardtekno tribe":      "Hardtek",
    "hardtekno tribe":      "Hardtek",
    "tribecore":            "Tribecore",
    "tribe-core":           "Tribecore",
    "tribe core":           "Tribecore",

    # ── Neurofunk / Neurobreaks ───────────────────────────────
    "neurofunk":            "Neurofunk",
    "neuropunk":            "Neurofunk",
    "neurobreaks":          "Neurobreaks",
    "neuro breaks":         "Neurobreaks",

    # ── Psy sub-genres ───────────────────────────────────────
    "psytech":              "Psytech",
    "psy-techno":           "Psytech",
    "psytechno":            "Psytech",
    "psy-tek":              "Tekno",
    "psytek":               "Tekno",
    "psycore":              "Psycore",
    "gypsycore":            "Hardtek",
    "psytrance":            "Psytrance",
    "darkpsy":              "Dark Psy",
    "dark-psy":             "Dark Psy",
    "hardpsy":              "Dark Psy",

    # ── Dance consolidation ───────────────────────────────────
    "dance":                "Dance",
    "dance & edm":          "Dance",
    "dance - electro":      "Dance",
    "dance electro":        "Dance",   # after _norm() strips the hyphen
    "dance and edm":        "Dance",

    # ── DnB fragments (artists write partial tags) ────────────
    "drum and":             "Drum & Bass",
    "drum n":               "Drum & Bass",
    "drums":                "Drum & Bass",

    # ── Trance ───────────────────────────────────────────────
    "trance":               "Trance",

    # ── Raggacore / Ravecore ─────────────────────────────────
    "raggacore":            "Hardtek",
    "ravecore":             "Hardtek",
    "pumpcore":             "Hardtek",
    "speedcore":            "Speedcore",
    "mentalcore":           "Mentalcore",
    "acidcore":             "Acidtekno",
    "crossbreed":           "Crossbreed",
    "breakcore":            "Breakcore",
    "break core":           "Breakcore",
    "breakbeat":            "Breakbeat",
    "electrocore":          "Electrocore",
    "junglecore":           "Breakcore",
    "partycore":            "Hardtek",
    "uk hardcore":          "Hardcore",

    # ── Misc ─────────────────────────────────────────────────
    "hard dance":           "Hardtek",
    "hard rave":            "Hardtek",
    "freetekno":            "Tekno",
    "free tekno":           "Tekno",
    "earlyhardcore":        "Hardcore",
    "early hardcore":       "Hardcore",
    "industrialhardcore":   "Hardcore",
    "industrial hardcore":  "Hardcore",
    "lo-fi":                "Lo-fi",
    "lofi":                 "Lo-fi",
    "hiphop":               "Hip Hop",
    "hip-hop":              "Hip Hop",
    "r&b":                  "R&B",
    "rnb":                  "R&B",
    "idm":                  "IDM",
    "edm":                  "EDM",
    "oldskool":             "Oldschool",
    "oldschool":            "Oldschool",
    "bassmusic":            "Bass Music",
    "bass music":           "Bass Music",
    "jumpup":               "Jump Up",
    "jump up":              "Jump Up",
    "jump-up":              "Jump Up",
    "freeparty":            "Tekno",
    "free party":           "Tekno",
    "progressive techno":   "Progressive Techno",
    "progressive tekno":    "Tekno",
    "mash up":              "Mashup",
    "mash-up":              "Mashup",
    "mashup":               "Mashup",
    "uptempo":              "Uptempo",
    "halftime":             "Halftime",
    "half time":            "Halftime",
    "hardstyle":            "Hardstyle",
    "bass house":           "Bass House",
    "basshouse":            "Bass House",
    "minimal techno":       "Techno",
    "schranz":              "Schranz",
    "raggajungle":          "Jungle",
    "ragga jungle":         "Jungle",
    "braindance":           "Breakcore",
    "hybrid techno":        "Techno",
    "techno dnb":           "Drum & Bass",
    "techno-dnb":           "Drum & Bass",
    "technodnb":            "Drum & Bass",
    "4x4 dnb":              "Drum & Bass",
    "4x4 d&b":              "Drum & Bass",
    "grime":                "Grime",
    "mental":               "Mental",   # scene/genre tag — NOT Metal
    "metal":                "Metal",    # explicitly pinned to prevent any future merge
    "freeparty":            "Tekno",
    "experimental psycore":  "Psycore",
    "happy hardtek":         "Hardtek",
    "happyhardtek":          "Hardtek",
    "balkantek":             "Hardtek",
    "balkan tek":            "Hardtek",
}


# ══════════════════════════════════════════════════════════════
#  BLOCKLIST  —  tags that should NEVER become playlists
# ══════════════════════════════════════════════════════════════
BLOCKLIST: set[str] = {
    # ── BPM / tempo ──────────────────────────────────────────
    "160 bpm", "155bpm", "175bpm", "200bpm", "142 bpm", "135bpm",
    "160bpm", "175 bpm", "200 bpm", "190bpm", "165bpm", "170bpm",
    "180bpm", "166bpm", "126bpm", "125bpm",

    # ── Numbers / years / codes ───────────────────────────────
    "2017", "2023", "2024", "303", "420",

    # ── Catalogue codes ───────────────────────────────────────
    "cvt017", "cvt019", "cvt008", "cvt011", "cvt015", "cvt018", "cvt020",
    "cvtsr004", "cvtsr001",

    # ── Artist / DJ / label names ─────────────────────────────
    "dykman", "dazman", "finalfix", "drumatch", "djipe", "audiogenic",
    "abusivewreckords", "bad taste recordings", "shz records", "shzrecords",
    "slkrecords", "rolandkule", "rolandkulé", "roland kulé",
    "noisia", "suckpuck", "suck puck", "ketamane",
    "peaceoff", "peace off", "autonon", "covet",
    "amen4tekno", "jungle syndicate",
    "mo:dem festival", "modemfestival", "modem festival",
    "futuresickness", "future sickness",
    "algorytmiksound", "algorytmik sound", "breakforce one",
    "2whales", "audiotist", "epoxyde-d", "epoxyded",
    "zenonesque", "stazma", "stakka", "koski", "kosen",
    "psychik genocide", "nevrotek", "tromatyk", "2methylbulbe1ol",
    "hakken", "hakke", "sytrix", "sytri-x",
    "pasquatek 2017", "pasquatek2k17",
    "piwik", "piwyk", "fexomat",
    "nieżytboy", "niezytboy",
    "technoidentity", "mytechnoidentity",
    "rolandkule", "cyberneuro", "krest",
    "eatbrain",                   # label
    "stonerice",                  # artist
    "the clamps",                 # artist
    "jigsore soundsystem",        # artist
    "dekel",                      # artist
    "heftymess",                  # artist/label
    "hdm",                        # unclear, too short
    "prspct",                     # label
    "bangface",                   # event/label
    "hardfloor",                  # artist
    "dykman",
    "amen-tal", "amen tal", "amental",  # not a genre
    "abusivewreckords",
    "hardmusic", "hard music", "hardmusic",  # block HARDMUSIC
    "5dan", "maximum",            # not genres

    # ── DAWs / software ───────────────────────────────────────
    "ableton", "renoise",

    # ── Meta / promo ──────────────────────────────────────────
    "freedownload", "free download", "getmoreplays", "scfirst",
    "podcast", "recording", "recordings", "djmix", "dj set", "remix",
    "bootleg", "contest", "survival", "mix",

    # ── Too generic / fragments ───────────────────────────────
    "music", "song", "set", "live", "beat", "new",
    "and", "the", "de", "it", "is", "or", "id", "ai", "b2b",
    "x", "hc", "va", "dj",

    # ── Artist / label names from latest output ───────────────
    "jungletekmafia",
    "noisecrew",
    "brutal edm",
    "technologie", "technology",
    "prog-tech", "progtech",
    "deep psytech",
    "tech-trance", "tech trance",
    "electronic music",
    "acid jungle",
    "slambient",
    "ragga core - breakcore", "raggacore - breakcore",
    "drum and",                   # fragment
    "drumand",                    # fragment
    "trackerz", "tracker",
    "dnb tek", "dnbtek", "dnb/tek",
    # ── Slash-combined tags (too specific) ────────────────────
    "frenchcore / hardcore", "frenchcore/hardcore",
    "drum & bass/hardcore", "drum & bass hardcore",
    "hardtek/dnb", "hardtek / dnb",
    "hardtek to hardcore",
    "hardtek - frenchcore", "hardtek / frenchcore",
    "hardtek frenchcore",
    "ragga core - breakcore", "raggacore - breakcore",
    "tekno tribe old school",
    "hardtek/tribecore", "hardtek tribecore",
    "hardtek / dnb",


    # ── Country / place names ─────────────────────────────────
    "france", "french",

    # ── Seasonal / joke ───────────────────────────────────────
    "xmas", "xsmash",

    # ── Ambiguous short tags ──────────────────────────────────
    "donk",        # could be a genre, but too niche/ambiguous here
    "funky",       # adjective, not a genre
    "balkan",      # fragment of Balkantek
    "hybrid",      # fragment of Hybrid Techno
    "amen",        # break sample reference
    "croaktek",    # likely artist/label
    "breaktek",    # variant — already covered by Breakbeat alias
    "classical",   # not relevant for this library
    "edm",         # too broad — remove from blocklist if you want it
    "trash",       # not a genre
    "smell", "melly",
    "rumble", "krumble",
    "cheese",
    "emotion", "emotional",
    "violent", "violin",
    "garage",      # ambiguous
    "noise",       # ambiguous
    "gypsy",       # often used incorrectly
    "amens",       # break sample
    "sickcore",
    "mashcore", "clashcore",
    "brutal music", "brutale music",
    "meowcore", "mexicore",
    "frapcore", "fraudcore",
    "techgnosis",                 # label/sound system, not a genre
    "progressive",                # too vague standalone
    "minimal",                    # too vague standalone (Minimal Techno is kept)


     # ── Artist / label names from followed artists ────────────────────────
    "dnbculture", 
    "dnb culture",
    "dnbheads", 
    "dnb heads",
    "floxytek",
    "akouphen",
    "alternhate",
    "anyer quantum",
    "batzcltv",
    "1nc1n",
    "creeds",
    "dtc",
    "dr peacock", "dr. peacock",
    "frenchkickz",
    "exp psycore",
    "experimentalcore",
    "euphoric frenchcore",
    "darkpsycore",
    "dark psychedelic",
    "electronic tribe tribal",
    "electronic tribecore hardtek tekno",

    # ── Genres from different scenes (not relevant to this library) ───────
    "abstract",
    "african",
    "afro house",
    "alternative",
    "alternative rock",
    "ambient",
    "arabic",
    "arabic hip-hop", "arabic hip hop",
    "arena",
    "avant-trap", "avant trap",
    "baile funk",
    "banger",
    "bassline",
    "beats",
    "blues",
    "brazil",
    "bush techno",
    "club",
    "dancehall",
    "dark ambient",
    "dark disco",
    "dark minimal", "dark minimal",
    "deep house",
    "deep tech",
    "deep techno",
    "digital",
    "disco",
    "downtempo",
    "drone",
    "drumstep",
    "drumandbassmusic",
    "dub",
    "dub techno",
    "early terror",
    "ebm",
    "eclectic", "eclectic electronic",
    "electro house",
    "electro techno", "electro/techno",
    "electronic rock",
    "field recording",
    "folk",
    "forestpsy", "forest psy",
    "free",
    "funk",
    "future bass",
    "hip hop", "hiphop", "hip-hop",
    "house",
    "jazz",
    "liquid dnb", "liquid drum and bass",
    "melodic",
    "minimal techno",   # keep this blocked — too generic vs our Techno
    "pop",
    "r&b", "rnb",
    "reggae",
    "rock",
    "soul",
    "swing",
    "trap",
    "trip hop", "trip-hop",
    "uk garage",
    "world",
    "workout",
    "heavy",
    "release",
    "play me", "play me records", "play me freebie",
    "cosmic records",
    "traxtorm", "traxtorm records",
    "hardcore italia",
    "advanced dealer",
    "alien t",
    "amnesys",
    "anime",
    "art of fighters",
    "booty",
    "break",
    "dirty",
    "dj mad dog", "mad dog",
    "glitch hop",
    "heavy sub",
    "hop",
    "kstis",
    "liveset",
    "loop",
    "melodic",
    "ohmkiller",
    "osmik",
    "ragga",
    "sonic solution entertainment",
    "traxtorm", "traxtorm records",
    "undergroundtekno",
    "verdure",
    "paranoiak",
    "narkostick", "narkostick",
    "neurorbital",
    "molly grit",
    "momentumriddim",
    "mr tools", "mr.tools",
    "pnk",
    "riddim",
    "twerk",
    "uk house",
    "ukdnb", "uk dnb",
    "ukdrumandbass",
}
# Standalone single-word tags that are too generic on their own
# (only blocked when the entire normalised tag equals one of these)
_STANDALONE_BLOCK: set[str] = {
    "hard", "deep", "dark", "core", "neuro", "bass", "drum",
    "psy", "beat", "prog", "tech", "space", "raw", "pure",
    "punk", "sub", "sun", "art", "head", "sign", "forest",
    "death",
}


# ══════════════════════════════════════════════════════════════
#  ALIAS LOOKUP & BLOCKING
# ══════════════════════════════════════════════════════════════

def apply_alias(tag: str) -> str:
    """Return canonical name if tag has an alias, else return tag unchanged."""
    return ALIASES.get(_norm(tag), tag)


# Pre-normalise the blocklist so punctuation/case don't cause misses.
# e.g. "frenchcore / hardcore" in BLOCKLIST → "frenchcore hardcore" in _BLOCKLIST_NORM
_BLOCKLIST_NORM: frozenset[str] = frozenset(_norm(b) for b in BLOCKLIST)


def is_blocked(tag: str) -> bool:
    """Return True if this tag should be suppressed entirely."""
    n = _norm(tag)

    if n in _BLOCKLIST_NORM:
        return True
    if not n or re.fullmatch(r'[\d\s.,]+', n):
        return True
    if len(n) <= 1:
        return True
    if re.fullmatch(r'\d+\s*bpm', n):
        return True
    # Catalogue-number patterns: letters + digits like "CVT017"
    if re.fullmatch(r'[a-z]{2,6}\d{2,5}', n):
        return True
    if n in _STANDALONE_BLOCK:
        return True

    return False


# ══════════════════════════════════════════════════════════════
#  FUZZY CLUSTERING  —  length-aware threshold
# ══════════════════════════════════════════════════════════════

def _allowed_distance(a: str, b: str, base_threshold: int) -> int:
    """
    Scale edit-distance budget by string length.
    Short strings must match via aliases — fuzzy is disabled for them.
    """
    min_len = min(len(a), len(b))
    if min_len <= 6:
        return 0       # no fuzzy for short tags (catches techno/tekno, etc.)
    if min_len <= 9:
        return min(1, base_threshold)
    if min_len <= 13:
        return min(2, base_threshold)
    return base_threshold


def build_cluster_map(
    counter: Counter,
    threshold: int = 2,
) -> dict[str, str]:
    """
    Returns variant → canonical for tags within edit-distance of each other.
    Canonical = highest-count member of each cluster.
    """
    if not FUZZY_AVAILABLE or threshold == 0:
        return {t: t for t in counter}

    tags  = list(counter.keys())
    norms = {t: _norm(t) for t in tags}
    parent = {t: t for t in tags}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if counter[ra] >= counter[rb]:
            parent[rb] = ra
        else:
            parent[ra] = rb

    for i, a in enumerate(tags):
        na = norms[a]
        for b in tags[i + 1:]:
            nb = norms[b]
            budget = _allowed_distance(na, nb, threshold)
            if budget == 0:
                continue
            if _Lev.distance(na, nb) <= budget:
                union(a, b)

    clusters: dict[str, list[str]] = defaultdict(list)
    for t in tags:
        clusters[find(t)].append(t)

    mapping: dict[str, str] = {}
    for members in clusters.values():
        canonical = max(members, key=lambda x: counter[x])
        for m in members:
            mapping[m] = canonical
    return mapping


# ══════════════════════════════════════════════════════════════
#  GENRE EXTRACTION
# ══════════════════════════════════════════════════════════════

def extract_raw_genres(track: dict, max_genres: int = 3) -> list[str]:
    """
    Extract up to max_genres raw genre strings from a track dict.
    Reads track['genre'] first, then parses track['tag_list'].
    """
    tags: list[str] = []
    primary = (track.get("genre") or "").strip()
    if primary:
        tags.append(primary)
    raw = (track.get("tag_list") or "").strip()
    in_q, buf = False, []
    for ch in raw:
        if ch == '"':
            if in_q and buf:
                tags.append("".join(buf).strip())
                buf = []
            in_q = not in_q
        elif ch == " " and not in_q:
            if buf:
                tags.append("".join(buf).strip())
                buf = []
        else:
            buf.append(ch)
    if buf:
        tags.append("".join(buf).strip())
    seen: set[str] = set()
    unique: list[str] = []
    for t in tags:
        t = t.strip()
        if not t:
            continue
        key = t.lower()
        if key not in seen:
            seen.add(key)
            unique.append(t)
    return unique[:max_genres]


# ══════════════════════════════════════════════════════════════
#  FULL PIPELINE
# ══════════════════════════════════════════════════════════════

def build_genre_map(
    tracks: list[dict],
    max_genres: int,
    min_tracks: int,
    fuzzy_threshold: int,
) -> tuple[dict[str, list[int]], dict[str, str], dict[str, list[str]]]:
    """
    Returns:
      genre_tracks    — canonical_genre → [track_id, ...]  (only >= min_tracks)
      cluster_map     — alias-applied tag → canonical
      cluster_members — canonical → [all variant tags]
    """
    # Step 1: raw counts after alias + blocklist
    raw_counter: Counter = Counter()
    for track in tracks:
        for g in extract_raw_genres(track, max_genres):
            if is_blocked(g):
                continue
            canonical = apply_alias(g)
            if is_blocked(canonical):
                continue
            raw_counter[canonical] += 1

    # Step 2: fuzzy cluster
    cluster_map = build_cluster_map(raw_counter, fuzzy_threshold)

    final_counter: Counter = Counter()
    cluster_members: dict[str, list[str]] = defaultdict(list)
    for tag, canonical in cluster_map.items():
        final_counter[canonical] += raw_counter[tag]
        cluster_members[canonical].append(tag)

    kept = {g for g, c in final_counter.items() if c >= min_tracks}

    # Step 3: build track-id lists
    genre_tracks: dict[str, list[int]] = {}
    seen_per_genre: dict[str, set[int]] = {}

    for track in tracks:
        tid = track["id"]
        for g in extract_raw_genres(track, max_genres):
            if is_blocked(g):
                continue
            aliased = apply_alias(g)
            if is_blocked(aliased):
                continue
            canonical = cluster_map.get(aliased, aliased)
            if canonical not in kept:
                continue
            if canonical not in genre_tracks:
                genre_tracks[canonical] = []
                seen_per_genre[canonical] = set()
            if tid not in seen_per_genre[canonical]:
                genre_tracks[canonical].append(tid)
                seen_per_genre[canonical].add(tid)

    return genre_tracks, cluster_map, dict(cluster_members)
