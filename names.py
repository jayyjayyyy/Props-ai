"""One canonical player-name key for every join in the app.

Book names, ESPN names, seed CSVs and Kalshi titles spell the same player
differently: accents (Doncic/Doncic with caron), hyphens (Gilgeous-Alexander
vs Gilgeous Alexander), initials (P.J. vs P J), suffixes (Jr./III) and a few
nicknames (Nic/Nicolas Claxton). The old key deleted accented letters
outright, so "Luka Doncic" (book) and the accented ESPN spelling produced
different keys and the join silently missed: no stats model, the injury
gate passing as "not on the report", grading voided after 3 days.

player_key folds accents to ASCII, turns hyphens into spaces, merges
single-letter initial tokens, strips a trailing suffix, and maps a small
curated set of nickname first names. legacy_player_key is the old key,
kept only so stored Supabase rows written before this change can still be
found during the transition.
"""
import functools
import re
import unicodedata

# Letters NFD does not decompose.
_FOLD = {"ø": "o", "đ": "d", "ð": "d", "ł": "l", "æ": "ae", "œ": "oe",
         "ß": "ss", "þ": "th", "ı": "i"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
# Curated nickname -> full first name. Both spellings map to the same key;
# keep this small and unambiguous (no Mike/Michael-style collisions).
_FIRST_ALIAS = {
    "nic": "nicolas", "cam": "cameron",
    "mitch": "mitchell", "gui": "guilherme", "bones": "nahshon",
    "sasha": "aleksandar", "bub": "carlton", "tank": "nathaniel",
    "hollywood": "marquise",
}


def _fold(s):
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return "".join(_FOLD.get(c, c) for c in s)


def player_key(name):
    """Canonical match key: accent-folded, hyphen-split, initials merged,
    trailing suffix stripped, nickname first names unified. Remembered per name: a game page
    asks for the same few dozen names thousands of times."""
    if isinstance(name, str):
        return _player_key_str(name)
    return _player_key_uncached(name)


@functools.lru_cache(maxsize=20000)
def _player_key_str(name):
    return _player_key_uncached(name)


def _player_key_uncached(name):
    folded = _fold(name)
    for q in ("\u2018", "\u2019", "\u02bb", "`"):   # curly quotes / okina: Ja’Marr = Ja'Marr
        folded = folded.replace(q, "'")
    # D'/De' prefix written with an apostrophe vs a lone initial ("D. Mitchell")
    _pref = re.match(r"\s*(de?)(['.]?)\s*([a-z])?", folded)
    s = folded.replace("-", " ").replace("'", "").replace(".", "")
    words = re.sub(r"[^a-z ]", " ", s).split()
    while words and words[-1] in _SUFFIXES:
        words.pop()
    # Merge runs of single-letter tokens ("p j" -> "pj") and a leading
    # initial into the next word ("d angelo" -> "dangelo", matching
    # "D'Angelo" -> "dangelo").
    merged, i = [], 0
    while i < len(words):
        if len(words[i]) == 1:
            j = i
            while j < len(words) and len(words[j]) == 1:
                j += 1
            run = "".join(words[i:j])
            # "p j washington" -> "pj washington"; a lone initial stays
            # its own token ("j smith") so surname matching still works.
            merged.append(run)
            i = j
        else:
            merged.append(words[i])
            i += 1
    # Only the D'/De' prefixes join the next word: "D Angelo" must key
    # like "D'Angelo" -> "dangelo" and "De Aaron" like "De'Aaron".
    # A lone initial stays its own token ("j williams", "a star"):
    # joining it ("jwilliams") broke surname+initial fuzzy matching
    # (Kalshi "J. Williams") and every stored player_key written as
    # "a star" style, so those joins silently missed.
    # "D. Mitchell" is an initial, not a prefix: joining made it "dmitchell",
    # so Kalshi's initial-style names never matched a Donovan, Devin or DeMar
    # (Dec 23 2026 review). Join on an apostrophe, or a vowel with no period.
    if len(merged) > 1 and merged[0] in ("d", "de"):
        mark = _pref.group(2) if _pref else ""
        if mark == "'" or (mark != "." and merged[1][:1] in "aeiou"):
            merged = [merged[0] + merged[1]] + merged[2:]
    if merged and merged[0] in _FIRST_ALIAS:
        merged[0] = _FIRST_ALIAS[merged[0]]
    # Surname-specific nickname: "Mo" alone is ambiguous (Mo Wagner is
    # Moritz), but Mo Bamba is Mohamed Bamba.
    if merged[:2] == ["mo", "bamba"]:
        merged[0] = "mohamed"
    return " ".join(merged)


def legacy_player_key(name):
    """The pre-2026-12 key (accented letters deleted). Only for finding
    stored rows written under it; never for new joins."""
    w = re.sub(r"[^a-z ]", "", str(name or "").lower()).split()
    return " ".join(x for x in w if x not in _SUFFIXES)


# Odds-feed school spellings ESPN writes another way, after team_name_key's
# folding. Each entry was checked against every ESPN NCAAB name stored on
# Dec 17 2026: the right side is ESPN's spelling, and no other ESPN team
# shares it.
_TEAM_ALIAS = {
    "central connecticut state blue devils": "central connecticut blue devils",
    "tenn martin skyhawks": "ut martin skyhawks",
    "albany great danes": "ualbany great danes",
    "florida intl golden panthers": "florida international panthers",
    "loyola md greyhounds": "loyola maryland greyhounds",
}


def team_name_key(name):
    """Full team-name match key shared by grading, injuries and scores.

    The Odds API and ESPN spell the same team differently: accents
    ("Montréal" vs "Montreal"), "St" vs "State" ("Morehead St Eagles" vs
    "Morehead State Eagles"), dashes and brackets ("UT-Arlington",
    "Loyola (MD)") and a few school names. Until Dec 17 2026 those games
    never matched ESPN, so their bets were never graded or learned from.
    The key still keeps different schools apart ("Georgia Bulldogs" vs
    "Mississippi State Bulldogs"): it only folds spelling, never drops a
    word, apart from the checked aliases above."""
    s = _fold(name).replace("&", " and ")
    s = re.sub(r"[.'\u2018\u2019\u02bb()]", "", s).replace("-", " ")
    words = s.split()
    if not words:
        return ""
    # A leading "St" is Saint (St. Louis, St. John's); anywhere else it
    # is State (Morehead St, Plattsburgh St).
    words = ["saint" if (w == "st" and i == 0) else "state" if w == "st" else w
             for i, w in enumerate(words)]
    n = " ".join(words)
    if n.startswith("los angeles "):
        n = "la " + n[12:]
    return _TEAM_ALIAS.get(n, n)


def _utah_name(low):
    """Utah Hockey Club and Utah Mammoth are one franchise."""
    if low in {"utah", "utah hockey club", "utah mammoth", "hockey club", "mammoth", "club"}:
        return True
    return "utah" in low and ("mammoth" in low or "hockey" in low or low.endswith("club"))


def team_match_keys(name):
    """Every key a board or ESPN context might use for this team.

    Full name (`team_name_key`), the last word (`core.tkey`, except Red Sox),
    and the multi-word nickname ("maple leafs", "blue jackets", "red wings",
    "golden knights", "utah hockey club"). Utah's two names share a key set.
    """
    raw = str(name or "").strip()
    low = " ".join(raw.lower().replace(".", "").split())
    if not low:
        return []
    words = low.split()
    keys = []

    def add(key):
        key = " ".join(str(key or "").split())
        if key and key not in keys:
            keys.append(key)

    add(team_name_key(raw))
    add(low)
    add(words[-1])
    if len(words) >= 2:
        add(" ".join(words[-2:]))
    if len(words) >= 3:
        add(" ".join(words[-3:]))
    if words[-1] == "sox" and len(words) >= 2:
        add(" ".join(words[-2:]))
    if _utah_name(low):
        for extra in ("utah hockey club", "utah mammoth", "hockey club", "mammoth", "club"):
            add(extra)
    return keys
