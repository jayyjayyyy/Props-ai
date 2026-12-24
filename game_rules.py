"""Small rules about teams, players and scores that need no state, settings or network.

Moved out of core.py, which imports every name back, so core.tkey etc. still work.
"""
import math
from datetime import datetime, timezone

from names import player_key as _player_key, team_name_key as _team_name_key


def ts(s):
    """Parse an ISO stamp to an aware datetime (naive read as UTC, how
    the app writes them). A naive/aware pair used to crash line-move
    and CLV comparisons outright."""
    if isinstance(s, datetime):
        dt = s
    else:
        dt = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def tkey(name):
    """Team match key: The Odds API and ESPN spell some teams differently
    ('Los Angeles Clippers' vs 'LA Clippers'), so match on the nickname."""
    w = name.lower().replace(".", "").split()
    if not w:
        return ""
    return " ".join(w[-2:]) if w[-1] == "sox" else w[-1]


def team_full(name):
    """Full-name match key, so 'Georgia Bulldogs' and 'Mississippi State Bulldogs' stay apart.
    names.team_name_key also folds accents and 'St'/'State' so Odds API and ESPN spellings of
    the same team ('Montréal', 'Morehead St') match and their bets get graded."""
    return _team_name_key(name)


def same_team(espn_name, odds_name):
    """True when an ESPN team name and an odds-feed team name are the same team: full name first,
    then the nickname (which handles 'LA Clippers' vs 'Los Angeles Clippers')."""
    return team_full(espn_name) == team_full(odds_name) or tkey(espn_name) == tkey(odds_name)


def nickname_clash(home, away):
    """True when a game's two teams share a nickname (Kentucky Wildcats @
    Arizona Wildcats, LSU Tigers @ Auburn Tigers): tkey can't tell them apart."""
    h, a = tkey(home or ""), tkey(away or "")
    return bool(h) and h == a and team_full(home or "") != team_full(away or "")


def is_home_side(who, home, away):
    """Whether a side/selection name is the home team. Nickname match (feeds spell
    full names differently), except in a same-nickname game, where only the full
    name can tell the teams apart (Dec 23 2026 review: both teams were priced as
    the home team there)."""
    if nickname_clash(home, away):
        return team_full(who or "") == team_full(home or "")
    return tkey(who or "") == tkey(home or "")


def same_side_team(x, y, home=None, away=None):
    """Two side/selection names name the same team of one game."""
    if team_full(x or "") == team_full(y or ""):
        return True
    if tkey(x or "") != tkey(y or ""):
        return False
    return not nickname_clash(home, away) if (home or away) else True


def pkey(name):
    """Player match key (names.player_key): accent-folded, hyphen-split,
    initials merged, suffix stripped, nicknames unified. Book/ESPN/Kalshi
    spellings of one player must land on one key or joins miss silently."""
    return _player_key(name)


def period_points(lines, period, sport):
    """Points in the first half / quarter / period from per-period scores, or None."""
    if not lines:
        return None
    n = {"1Q": 1, "1P": 1}.get(period)
    if period == "1H":
        n = 1 if sport in ("NCAAB",) else 2   # college basketball plays halves
    if n is None or len(lines) < n:
        return None
    return sum(lines[:n])


def team_score(c_for, c_against, lines_for, lines_against, period, sport):
    if not period:
        return c_for, c_against
    a, b = period_points(lines_for, period, sport), period_points(lines_against, period, sport)
    return (a, b) if a is not None and b is not None else (None, None)


def lineup_player_unavailable(lineup, player_key):
    """True only when the confirmed lineup explicitly marks a player inactive/DNP."""
    lineup = lineup if isinstance(lineup, dict) else {}
    entry = lineup.get(player_key)
    if not isinstance(entry, dict):
        return False
    return entry.get("active") is False or entry.get("did_not_play") is True


def efficiency_expected_total(team_game_lists):
    """Expected game total from opponent-adjusted efficiency alone.

    Each team's offence and defence are rated against the sample league
    mean (shrunk toward it), then crossed: expected score = offence x
    opponent defence / league. Raw recent totals confound pace with
    efficiency and schedule strength -- a high total can mean fast
    teams, efficient ones, or weak past opponents. Crossing offence
    with tonight's defence removes the schedule part; without
    possession data the teams' own pace still sits inside their
    ratings, so pace_ratio is a residual, not a pure tempo read.
    Games are newest-first (team_games order) and recency-weighted
    (half-life 5 games) so recent form counts more than a month-old
    blowout; shrinkage uses the effective (weighted) sample size.
    None when either side is too thin or any score is missing/non-finite
    (a NaN here used to propagate into pace_ratio)."""
    lists = []
    for lst in team_game_lists or []:
        if not lst or len(lst) < 3:
            continue
        rows = []
        for g in lst:
            try:
                f, a = float(g["for"]), float(g["against"])
            except (KeyError, TypeError, ValueError):
                return None
            if not (math.isfinite(f) and math.isfinite(a)) or f < 0 or a < 0:
                return None
            rows.append((f, a))
        lists.append(rows)
    if len(lists) < 2:
        return None
    weights = [[0.5 ** (i / 5.0) for i in range(len(rows))]
               for rows in lists[:2]]
    league = sum(w * f for rows, ws in zip(lists[:2], weights)
                 for (f, _a), w in zip(rows, ws)) / \
        max(sum(sum(ws) for ws in weights), 1e-9)
    if league <= 0:
        return None
    ratings = []
    for rows, ws in zip(lists[:2], weights):
        n_eff = sum(ws)
        off = (sum(w * f for (f, _a), w in zip(rows, ws))
               + 5 * league) / (n_eff + 5)
        dfn = (sum(w * a for (_f, a), w in zip(rows, ws))
               + 5 * league) / (n_eff + 5)
        ratings.append((off, dfn))
    (off_a, def_a), (off_b, def_b) = ratings
    return off_a * def_b / league + off_b * def_a / league


def scope_params(tag):
    """{"bookmakers": ...} or {"regions": ...} for a regions_for() tag."""
    tag = tag or "us"
    if tag.startswith("books:"):
        return {"bookmakers": tag[6:]}
    return {"regions": tag}


def _player_on_team(pl, team_row, team_name):
    """Whether a player leg belongs to the team a team leg names. A player
    row's `team` is the ESPN abbreviation ("BOS"), so comparing its nickname
    key with the team's name ("celtics") never matched: a Team Total and its
    own scorer were priced as near-independent and a side with its own
    player as negatively linked (Dec 23 2026 review)."""
    pt = str(pl.get("team") or "").strip()
    if not pt:
        return False
    tt = str(team_row.get("team") or "").strip()   # the board stamps the leg team's abbreviation
    if tt:
        return tt.upper() == pt.upper()
    return tkey(team_name or "") == tkey(pt) or team_full(team_name or "") == team_full(pt)
