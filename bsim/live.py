"""Live / halftime re-simulation of the remaining portion of an in-progress game.

The pre-game full-roster sims play a whole game. This module starts from the
live score, clock, box score, foul trouble, and in-game outs, then draws the
rest of the game. Counting stats only go up: a player already over the line
has P(over) = 1, and a game with no time left returns the realized result.

Inputs are never mutated. Fair American / decimal / Kalshi-cents prices reuse
the same helpers as the SGP pricer.
"""
from copy import deepcopy

import numpy as np

from .common import FIRST_RUNS, game_seed, norm, over_prob
from .trials import fair_odds, kalshi_edge

SPORTS = ("NBA", "NHL", "NFL", "MLB")

# Regulation length used to turn a clock into a remaining fraction.
_REG = {
    "NBA": {"periods": 4, "period_sec": 12 * 60, "ot_sec": 5 * 60, "hfa": 2.4, "sd": 12.0, "blow": 15, "late": 0.25},
    "NHL": {"periods": 3, "period_sec": 20 * 60, "ot_sec": 5 * 60, "hfa": 0.15, "sd": 2.15, "blow": 3, "late": 0.33},
    "NFL": {"periods": 4, "period_sec": 15 * 60, "ot_sec": 10 * 60, "hfa": 1.6, "sd": 13.5, "blow": 14, "late": 0.25},
    "MLB": {"periods": 9, "period_sec": 1, "ot_sec": 1, "hfa": 0.15, "sd": 3.1, "blow": 5, "late": 0.22},
}

# Full-game expected player production keys -> live box aliases.
_STAT_ALIASES = {
    "NBA": {
        "pts": ("pts", "points"), "reb": ("reb", "rebounds"), "ast": ("ast", "assists"),
        "fg3m": ("fg3m", "threes", "3pm", "tpm"), "stl": ("stl", "steals"),
        "blk": ("blk", "blocks"), "tov": ("tov", "turnovers"), "min": ("min", "minutes"),
        "pf": ("pf", "fouls", "personal_fouls"),
    },
    "NHL": {
        "hsog": ("hsog", "sog", "shots", "shots_on_goal"),
        "hg": ("hg", "goals", "g"), "ha": ("ha", "assists", "a"),
        "hpts": ("hpts", "points", "pts"), "hblk": ("hblk", "blocks", "blk"),
        "hhit": ("hhit", "hits", "hit"), "toi": ("toi", "min", "minutes"),
        "hsv": ("hsv", "saves"),
    },
    "NFL": {
        "pyds": ("pyds", "pass_yds", "pass_yards", "passing_yards"),
        "ryds": ("ryds", "rush_yds", "rush_yards", "rushing_yards"),
        "recyds": ("recyds", "rec_yds", "receiving_yards"),
        "rec": ("rec", "receptions"), "ptd": ("ptd", "pass_tds"),
        "td": ("td", "anytime_td"), "car": ("car", "carries"), "cmp": ("cmp", "completions"),
    },
    "MLB": {
        "H": ("H", "h", "hits"), "TB": ("TB", "tb", "total_bases"),
        "HR": ("HR", "hr", "home_runs"), "R": ("R", "r", "runs"),
        "RBI": ("RBI", "rbi"), "BB": ("BB", "bb", "walks"),
        "K": ("K", "k", "strikeouts", "so"), "PA": ("PA", "pa"),
    },
}

_LEAGUE = {
    "NBA": {"home": 114.0, "away": 111.5, "sd": 12.0},
    "NHL": {"home": 3.15, "away": 2.95, "sd": 2.15},
    "NFL": {"home": 23.0, "away": 21.4, "sd": 13.5},
    "MLB": {"home": 4.55, "away": 4.35, "sd": 3.1},
}


def _num(v, default=0.0):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def parse_clock(clock):
    """Seconds left in the current period. Accepts 372, '6:12', '6:12.0'."""
    if clock is None or clock == "":
        return None
    if isinstance(clock, (int, float)) and not isinstance(clock, bool):
        return max(0.0, float(clock))
    s = str(clock).strip()
    if ":" in s:
        parts = s.split(":")
        try:
            if len(parts) == 2:
                return max(0.0, int(parts[0]) * 60 + float(parts[1]))
            if len(parts) == 3:
                return max(0.0, int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
        except ValueError:
            return None
    try:
        return max(0.0, float(s))
    except ValueError:
        return None


def remaining_seconds(sport, state):
    """Seconds left in regulation, plus overtime when the live state is already in OT.

    `seconds_remaining` wins when the caller already computed it. Otherwise
    period/quarter + clock. A 0:00 clock at the end of regulation with a tie
    still has overtime left; a 0:00 clock with a lead is a finished game.
    """
    sport = str(sport).upper()
    if state.get("seconds_remaining") is not None:
        return max(0.0, float(state["seconds_remaining"]))
    if sport == "MLB":
        return float(_mlb_remaining_outs(state))
    spec = _REG[sport]
    period = int(state.get("period") or state.get("quarter") or state.get("half") or 1)
    clock = parse_clock(state.get("clock") if state.get("clock") is not None else state.get("time_left"))
    if clock is None:
        # Halftime default: half the game remains.
        if state.get("halftime") or str(state.get("period_label") or "").upper() in ("HT", "HALF", "HALFTIME"):
            return spec["periods"] * spec["period_sec"] / 2.0
        clock = float(spec["period_sec"])
    if period <= spec["periods"]:
        left_full = (spec["periods"] - period) * spec["period_sec"] + clock
        if left_full > 0:
            return left_full
        hs, aws = _num(state.get("home_score")), _num(state.get("away_score"))
        return float(spec["ot_sec"]) if hs == aws else 0.0
    # Overtime
    return clock


def remaining_fraction(sport, state):
    """Share of a regulation game still to play, in (0, 1] while live, 0 when final."""
    sport = str(sport).upper()
    spec = _REG[sport]
    if sport == "MLB":
        left = remaining_seconds(sport, state)
        return max(0.0, min(1.0, left / 54.0))  # 9 innings * 6 outs, both sides share the clock loosely
    total = spec["periods"] * spec["period_sec"]
    left = remaining_seconds(sport, state)
    if left <= 0:
        return 0.0
    # Overtime remaining is a small extra slice, not a second full game.
    return max(0.0, min(1.15, left / total))


def _mlb_remaining_outs(state):
    """Outs left in a 9-inning game from inning / half / outs. Extra innings: 6 outs."""
    inning = int(state.get("inning") or state.get("period") or 1)
    half = str(state.get("half") or state.get("inning_half") or "top").lower()
    raw_outs = state.get("outs_in_inning")
    if raw_outs is None and isinstance(state.get("outs"), (int, float)):
        raw_outs = state.get("outs")
    outs = int(raw_outs or 0)
    outs = min(max(outs, 0), 2)
    if state.get("seconds_remaining") is not None:
        return max(0.0, float(state["seconds_remaining"]))
    # Finished?
    hs, aws = _num(state.get("home_score")), _num(state.get("away_score"))
    if inning > 9 and outs == 0 and half.startswith("t") and hs != aws:
        return 0.0
    if inning >= 9 and half.startswith("b") and outs >= 3 and hs != aws:
        return 0.0
    if inning > 9:
        # Extra innings: treat as one more frame unless already decided after a completed half.
        done_top = 3 - outs if half.startswith("t") else 0
        done_bot = 3 - outs if half.startswith("b") else 3
        return float(done_top + done_bot)
    # Regulation: remaining half-innings * 3 - outs already made in this half.
    halves_done = (inning - 1) * 2 + (0 if half.startswith("t") else 1)
    halves_left = 18 - halves_done
    return float(max(0, halves_left * 3 - outs))


def foul_minute_factor(fouls, period, clock_seconds=None, sport="NBA"):
    """Remaining-minute multiplier for NBA foul trouble.

    6 fouls: fouled out. 5: heavy sit. 3+ in the first half, or 4+ in Q3/Q4,
    cut remaining minutes the way coaches actually sit players.
    """
    if str(sport).upper() != "NBA":
        return 1.0
    pf = int(_num(fouls, 0))
    period = int(period or 1)
    if pf >= 6:
        return 0.0
    if pf >= 5:
        return 0.40 if period >= 3 else 0.55
    if period <= 2 and pf >= 3:
        return 0.78
    if period == 3 and pf >= 4:
        return 0.68
    if period >= 4 and pf >= 4:
        return 0.72
    if period >= 4 and pf >= 5:
        return 0.40
    if pf >= 4 and period <= 2:
        return 0.62
    return 1.0


def blowout_minute_factor(sport, score_diff, remaining_frac, expected_minutes):
    """Late large leads sit starters and give the bench the leftover minutes."""
    sport = str(sport).upper()
    spec = _REG[sport]
    diff = abs(float(score_diff))
    late = remaining_frac <= spec["late"] or (remaining_frac <= 0.50 and diff >= spec["blow"] + 5)
    if not late or diff < spec["blow"]:
        return 1.0
    # How far past the blowout line, scaled by how little time remains.
    heat = min(1.0, (diff - spec["blow"]) / max(spec["blow"], 1.0) + (spec["late"] - min(remaining_frac, spec["late"])))
    starter = float(expected_minutes or 0) >= (26 if sport == "NBA" else 16 if sport == "NHL" else 0)
    if sport == "NFL":
        starter = float(expected_minutes or 1) >= 0.55  # snap share
    if starter:
        return max(0.35, 1.0 - 0.50 * heat)
    return min(1.35, 1.0 + 0.25 * heat)


def _alias_get(row, sport, stat, default=0.0):
    if not isinstance(row, dict):
        return default
    keys = _STAT_ALIASES.get(sport, {}).get(stat, (stat,))
    for k in keys:
        if k in row and row[k] is not None and row[k] != "":
            return _num(row[k], default)
    if stat in row:
        return _num(row[stat], default)
    return default


def _index_live_players(state):
    """Live box keyed by id and by normalized name."""
    raw = state.get("players") or state.get("box") or {}
    rows = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, dict):
                rows.append({"_key": k, **v})
            else:
                rows.append({"_key": k, "pts": v})
    elif isinstance(raw, list):
        rows = [dict(x) for x in raw if isinstance(x, dict)]
    by_id, by_name = {}, {}
    for row in rows:
        pid = row.get("id") or row.get("player_id") or row.get("_key")
        if pid is not None:
            by_id[str(pid)] = row
        name = row.get("n") or row.get("name") or row.get("player")
        if name:
            by_name[norm(name)] = row
        elif row.get("_key") and not str(row.get("_key")).isdigit():
            by_name[norm(row["_key"])] = row
    fouls = state.get("fouls") or state.get("personal_fouls") or {}
    return by_id, by_name, fouls


def _live_row(player, by_id, by_name):
    pid = player.get("id")
    if pid is not None and str(pid) in by_id:
        return by_id[str(pid)]
    name = player.get("n") or player.get("name")
    if name and norm(name) in by_name:
        return by_name[norm(name)]
    return {}


def _outs_set(state, out=None):
    gone = set()
    for src in (out, state.get("outs"), state.get("injuries"), state.get("out")):
        if not src:
            continue
        if isinstance(src, dict):
            for k, v in src.items():
                if v in (True, "OUT", "out", "O", 1, "1"):
                    gone.add(str(k))
                    gone.add(norm(k))
        elif isinstance(src, (list, tuple, set)):
            for k in src:
                gone.add(str(k))
                gone.add(norm(k))
    return gone


def _is_out(player, gone):
    if player.get("out"):
        return True
    pid = player.get("id")
    if pid is not None and str(pid) in gone:
        return True
    name = player.get("n") or player.get("name")
    return bool(name) and norm(name) in gone


def _roster(D, team):
    if not D:
        return []
    players = D.get("players") or {}
    if team in players:
        return list(players[team])
    # MLB uses bat / pit maps rather than players-by-team.
    bats = D.get("bat") or {}
    out = []
    for pid, b in bats.items():
        if isinstance(b, dict) and b.get("t") == team:
            rate = b.get("r")
            if not isinstance(rate, dict):
                rate = {}
            out.append({"id": b.get("id") or pid, "n": b.get("n") or str(pid), "pos": "B",
                        "rate": rate, "min": 4.0})
    return out


def expected_scores(sport, D, g):
    """Pre-game expected home/away score from bsim team ratings, or league averages."""
    sport = str(sport).upper()
    lg = _LEAGUE[sport]
    home, away = (g or {}).get("home"), (g or {}).get("away")
    if not D or not home or not away:
        return lg["home"], lg["away"]
    teams = D.get("teams") or {}
    L = D.get("lg") if isinstance(D.get("lg"), dict) else {}
    if sport == "NBA" and home in teams and away in teams:
        Th, Ta = teams[home], teams[away]
        poss = (Th.get("pace") or L.get("poss") or 99) * (Ta.get("pace") or L.get("poss") or 99) / (L.get("poss") or 99)
        ppp = L.get("ppp") or 1.14
        eh = poss * (ppp + (Th.get("off") or 0) + (Ta.get("def") or 0)) + 1.2
        ea = poss * (ppp + (Ta.get("off") or 0) + (Th.get("def") or 0)) - 1.2
        return float(eh), float(ea)
    if sport == "NHL" and home in teams and away in teams:
        Th, Ta = teams[home], teams[away]
        sog = L.get("sog") or 30
        sh = L.get("sh") or 0.10
        eh = sog * (Th.get("sf") or 1) * (Ta.get("sa") or 1) * ((Th.get("sh") or sh) / sh) * sh * 1.03
        ea = sog * (Ta.get("sf") or 1) * (Th.get("sa") or 1) * ((Ta.get("sh") or sh) / sh) * sh * 0.97
        return float(eh), float(ea)
    if sport == "NFL" and home in teams and away in teams:
        Th, Ta = teams[home], teams[away]
        pf = (L.get("pf") or 22.0)
        if Th.get("r_off") is not None:
            eh = pf + (Th.get("r_off") or 0) + (Ta.get("r_def") or 0) + 0.8
            ea = pf + (Ta.get("r_off") or 0) + (Th.get("r_def") or 0) - 0.8
        else:
            eh = (Th.get("pf") or pf) + 0.8
            ea = (Ta.get("pf") or pf) - 0.8
        return float(max(10, eh)), float(max(10, ea))
    if sport == "MLB":
        return lg["home"], lg["away"]
    return lg["home"], lg["away"]


def _player_full_means(sport, p):
    """Expected full-game counting stats from the roster row."""
    sport = str(sport).upper()
    rate = p.get("rate") or {}
    if sport == "NBA":
        m = float(p.get("min") or 0)
        return {st: float(rate.get(st) or 0) * m for st in ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov")} | {"min": m}
    if sport == "NHL":
        toi = float(p.get("toi") or p.get("min") or 0)
        sog = float(rate.get("sog") or 0) * toi
        g = float(rate.get("g") or 0) * toi
        a = float(rate.get("a") or 0) * toi
        return {"hsog": sog, "hg": g, "ha": a, "hpts": g + a,
                "hblk": float(rate.get("blk") or 0) * toi, "hhit": float(rate.get("hit") or 0) * toi,
                "toi": toi, "hsv": 0.0}
    if sport == "NFL":
        return {
            "pyds": float(p.get("pyds") or 0), "ryds": float(p.get("ryds") or 0),
            "recyds": float(p.get("recyds") or 0), "rec": float(p.get("rec") or 0),
            "ptd": float(p.get("ptd") or 0), "td": float(p.get("td") or 0),
            "car": float(p.get("car") or 0), "cmp": float(p.get("cmp") or 0),
            "snap": float(p.get("snap") or p.get("r_snap") or 0.5),
        }
    # MLB batter: per-PA rates * ~4 PA
    r = p.get("rate") if isinstance(p.get("rate"), dict) else {}
    pa = 4.1
    # Batter outcome vectors are not counting-stat rates; use modest per-game means
    # unless the live box / caller supplied counting rates.
    defaults = {"H": 0.95, "TB": 1.45, "HR": 0.12, "R": 0.50, "RBI": 0.48, "BB": 0.35, "K": 0.90}
    return {k: float(r.get(k) if r.get(k) is not None else defaults[k]) * (pa / 4.1) for k in defaults} | {"PA": pa}


def _draw_remaining(rng, mean, n, discrete=True):
    mean = max(0.0, float(mean))
    if mean <= 1e-9:
        return np.zeros(n, dtype=np.int16 if discrete else float)
    if discrete:
        return rng.poisson(mean, n).astype(np.int16)
    # Yardage: gamma around the mean, CV ~ 0.45 / sqrt(remaining share) handled by caller.
    cv = 0.55
    k = max(0.4, 1.0 / (cv * cv))
    return rng.gamma(k, mean / k, n)


def _fingerprint(D, g, state):
    return (id(D), id(g), id(state),
            None if D is None else len(D.get("players") or {}),
            None if g is None else (g.get("home"), g.get("away"), g.get("id")),
            None if state is None else (state.get("home_score"), state.get("away_score"),
                                        state.get("period"), state.get("clock")))


def resim(sport, D, g, state, n=None, seed=None, out=None):
    """Re-simulate the rest of a live game. Does not mutate D, g, state, or out.

    `state` carries home_score / away_score, period and clock, live player
    stats, optional fouls, and optional in-game outs. Returns aligned trial
    arrays of the *final* score and *final* player stats (current + remaining).
    """
    sport = str(sport).upper()
    if sport not in SPORTS:
        raise ValueError(f"no live simulator for {sport}")
    n = FIRST_RUNS if n is None else int(n)
    state = state or {}
    g_in, state_in = g, state
    before = _fingerprint(D, g_in, state_in)
    g = dict(g or {})
    home, away = g.get("home") or "H", g.get("away") or "A"
    hs0, as0 = _num(state.get("home_score")), _num(state.get("away_score"))
    frac = remaining_fraction(sport, state)
    period = int(state.get("period") or state.get("quarter") or state.get("inning") or 1)
    clock_s = parse_clock(state.get("clock") if state.get("clock") is not None else state.get("time_left"))
    if seed is None:
        seed = game_seed("LIVE", sport, g.get("id"), home, away, hs0, as0, period, clock_s, n)
    rng = np.random.default_rng(seed)

    eh, ea = expected_scores(sport, D, {**g, "home": home, "away": away})
    spec = _REG[sport]
    # Remaining team scoring from the pre-game rates, with a late-blowout slowdown.
    rem_h = eh * min(frac, 1.0)
    rem_a = ea * min(frac, 1.0)
    diff_now = hs0 - as0
    if frac > 0 and frac <= spec["late"] and abs(diff_now) >= spec["blow"]:
        rem_h *= 0.92
        rem_a *= 0.92
    sd = spec["sd"] * math_sqrt(max(frac, 1e-6))

    if frac <= 0:
        home_f = np.full(n, hs0)
        away_f = np.full(n, as0)
    else:
        # Shared pace shock so the two scores stay correlated the way a live total is.
        shared = rng.standard_normal(n) * (0.35 * sd)
        home_f = hs0 + np.maximum(0.0, rem_h + shared + rng.standard_normal(n) * (0.85 * sd))
        away_f = as0 + np.maximum(0.0, rem_a + shared + rng.standard_normal(n) * (0.85 * sd))
        if sport in ("NBA", "NFL", "NHL"):
            home_f = np.floor(home_f + 0.5)
            away_f = np.floor(away_f + 0.5)
            # No ties on the moneyline: a remaining sliver of OT decides them.
            tie = home_f == away_f
            if tie.any():
                home_wins_ot = rng.random(n) < (eh / max(eh + ea, 1e-6))
                home_f = home_f + np.where(tie & home_wins_ot, 1 if sport != "NFL" else 3, 0)
                away_f = away_f + np.where(tie & ~home_wins_ot, 1 if sport != "NFL" else 3, 0)
        else:
            home_f = np.maximum(hs0, np.floor(home_f + 0.5))
            away_f = np.maximum(as0, np.floor(away_f + 0.5))
            tie = home_f == away_f
            if tie.any():
                home_wins_ot = rng.random(n) < 0.53
                home_f = home_f + np.where(tie & home_wins_ot, 1, 0)
                away_f = away_f + np.where(tie & ~home_wins_ot, 1, 0)

    by_id, by_name, fouls = _index_live_players(state)
    gone = _outs_set(state, out)
    sides = []
    for team, is_home in ((home, True), (away, False)):
        roster = _roster(D, team)
        # Live box may name players the pre-game roster does not.
        seen = {str(p.get("id")) for p in roster}
        for pid, row in by_id.items():
            if pid not in seen:
                roster.append({"id": pid, "n": row.get("n") or row.get("name") or pid,
                               "pos": row.get("pos") or "", "min": _alias_get(row, sport, "min", 0),
                               "rate": {}, "toi": _alias_get(row, sport, "toi", 0)})
        act, stats = [], []
        for p in roster:
            live = _live_row(p, by_id, by_name)
            full = _player_full_means(sport, p)
            pf = _alias_get(live, sport, "pf", 0)
            if not pf and fouls:
                pf = _num(fouls.get(p.get("id"), fouls.get(str(p.get("id")), fouls.get(p.get("n"), 0))))
            out_now = _is_out(p, gone) or _is_out(live, gone) or bool(live.get("out") or live.get("ejected"))
            foul_f = foul_minute_factor(pf, period, clock_s, sport)
            exp_min = full.get("min") or full.get("toi") or full.get("snap") or p.get("min") or 0
            blow_f = blowout_minute_factor(sport, diff_now if is_home else -diff_now, frac, exp_min)
            played_min = _alias_get(live, sport, "min" if sport != "NHL" else "toi", 0)
            if out_now or foul_f <= 0:
                rem_share = 0.0
            elif frac <= 0:
                rem_share = 0.0
            else:
                rem_share = min(frac, 1.0) * foul_f * blow_f
                # If we know minutes already played, remaining cannot exceed the clock
                # and a starter who already sat a chunk does not get a full remaining share.
                cap = (spec["period_sec"] * spec["periods"] / 60.0) * min(frac, 1.0) if sport != "MLB" else 4.0 * min(frac, 1.0)
                if played_min and exp_min:
                    leftover = max(0.0, float(exp_min) - float(played_min))
                    rem_share = min(rem_share, leftover / max(float(exp_min), 1e-6) * foul_f * blow_f)
                _ = cap
            st = {}
            keys = [k for k in full if k not in ("snap",)]
            for k in keys:
                current = _alias_get(live, sport, k, 0.0)
                rem_mean = float(full.get(k) or 0) * rem_share
                discrete = sport != "NFL" or k in ("rec", "ptd", "td", "car", "cmp")
                if sport == "NFL" and k in ("pyds", "ryds", "recyds"):
                    rem = _draw_remaining(rng, rem_mean, n, discrete=False)
                    st[k] = (current + rem).astype(np.float32)
                elif sport == "NHL" and k == "toi":
                    rem = _draw_remaining(rng, rem_mean, n, discrete=False)
                    st[k] = (current + rem).astype(np.float32)
                elif sport == "NBA" and k == "min":
                    rem = np.maximum(0.0, rem_mean + rng.standard_normal(n) * (1.2 * math_sqrt(max(rem_share, 0.05))))
                    st[k] = (current + rem).astype(np.float32)
                else:
                    rem = _draw_remaining(rng, rem_mean, n, discrete=True)
                    st[k] = (current + rem).astype(np.int16)
            # NHL points = goals + assists after the draw, never below the live box.
            if sport == "NHL" and "hg" in st and "ha" in st:
                live_pts = _alias_get(live, sport, "hpts", 0)
                st["hpts"] = np.maximum(live_pts, st["hg"].astype(int) + st["ha"].astype(int)).astype(np.int16)
            act.append({"id": p.get("id"), "n": p.get("n") or p.get("name"), "pos": p.get("pos"),
                        "min": p.get("min"), "toi": p.get("toi")})
            stats.append(st)
        sides.append({"t": team, "act": act, "stats": stats, "played": [None] * len(act),
                      "score": (home_f if is_home else away_f).astype(np.int16)})

    # Goalie saves: remaining shots against * save%.
    if sport == "NHL" and D:
        for i, team in enumerate((home, away)):
            opp = away if i == 0 else home
            goalies = (D.get("goalies") or {}).get(team) or []
            if not goalies:
                continue
            g0 = goalies[0]
            live = by_id.get(str(g0.get("id"))) or by_name.get(norm(g0.get("n") or "")) or {}
            saves_now = _alias_get(live, sport, "hsv", 0)
            sog_opp = ((D.get("lg") or {}).get("sog") or 30) * min(frac, 1.0)
            svp = float(g0.get("svp") or 0.91)
            rem = rng.poisson(max(0.0, sog_opp * svp), n)
            sides[i]["goalie"] = {"id": g0.get("id"), "n": g0.get("n"), "pos": "G", "goalie": True}
            sides[i]["gStats"] = {"hsv": (saves_now + rem).astype(np.int16)}
            sides[i]["goalie_played"] = None

    margin = (home_f - away_f).astype(np.int16)
    total = (home_f + away_f).astype(np.int16)
    hw = float(np.mean(margin > 0))
    R = {
        "N": n, "sport": sport, "g": g, "sides": sides,
        "margin": margin, "total": total,
        "home_score": home_f.astype(np.int16), "away_score": away_f.astype(np.int16),
        "ph": hw, "pa": 1.0 - hw,
        "eh": eh, "ea": ea,
        "live": {
            "home_score": hs0, "away_score": as0,
            "remaining_frac": frac, "remaining_seconds": remaining_seconds(sport, state),
            "period": period, "seed": seed, "n": n,
            "final": frac <= 0,
        },
    }
    after = _fingerprint(D, g_in, state_in)
    if after != before:
        raise RuntimeError("live re-sim mutated the shared game context")
    return R


def math_sqrt(x):
    return float(np.sqrt(x))


def _side_line(side):
    s = str(side or "Over").strip().lower()
    if s in ("over", "yes", "y", "o"):
        return "over"
    if s in ("under", "no", "n", "u"):
        return "under"
    if s in ("home", "h"):
        return "home"
    if s in ("away", "a"):
        return "away"
    return s


def price_moneyline(R, side="home", kalshi_ask=None, book_price=None):
    """Live moneyline from the re-sim's final scores."""
    side = _side_line(side)
    p = float(R["ph"] if side == "home" else R["pa"])
    return _priced(p, kalshi_ask=kalshi_ask, book_price=book_price, market="Moneyline", side=side)


def price_spread(R, line, side="home", kalshi_ask=None, book_price=None):
    """Live spread. `line` is the home handicap (negative = home favored), matching bsim."""
    margin = np.asarray(R["margin"], dtype=float)
    side = _side_line(side)
    # Home covers when margin + line > 0 if line is the home spread as stored on NFL games
    # (negative when home is favored). Also accept the sportsbook home line directly.
    cover_home = margin + float(line) > 0
    push = margin + float(line) == 0
    decided = ~push
    if not decided.any():
        p = 0.5
    elif side == "home":
        p = float(np.mean(cover_home[decided]))
    else:
        p = float(np.mean(~cover_home[decided]))
    return _priced(p, kalshi_ask=kalshi_ask, book_price=book_price, market="Spread", side=side, line=line)


def price_total(R, line, side="Over", kalshi_ask=None, book_price=None):
    tot = np.asarray(R["total"], dtype=float)
    p_over = over_prob(tot, float(line))
    side_l = _side_line(side)
    p = p_over if side_l == "over" else 1.0 - p_over
    return _priced(p, kalshi_ask=kalshi_ask, book_price=book_price, market="Game Total", side=side_l, line=line)


def price_prop(R, player, stat, line, side="Over", kalshi_ask=None, book_price=None):
    """Live player prop: current stat + simulated remaining vs the live line.

    Already over the line -> 1.0. No time left -> the realized over/under.
    """
    from .trials import aligned_stat, sport_of
    sport = sport_of(R, R.get("sport"))
    arr = aligned_stat(R, player, stat, sport)
    if arr is None:
        raise KeyError(f"no live trials for {player} {stat}")
    line = float(line)
    side_l = _side_line(side)
    # Monotone counting stats: if every trial is already over, p=1.
    if np.all(arr > line):
        p_over = 1.0
    elif np.all(arr < line):
        p_over = 0.0
    elif np.all(arr == arr[0]) and R.get("live", {}).get("final"):
        p_over = 1.0 if arr[0] > line else 0.0 if arr[0] < line else 0.5
    else:
        p_over = over_prob(arr, line)
    p = p_over if side_l == "over" else 1.0 - p_over
    out = _priced(p, kalshi_ask=kalshi_ask, book_price=book_price, market=stat, side=side_l, line=line)
    out["player"] = player
    out["mean"] = float(np.mean(arr))
    out["current_locked_over"] = bool(np.all(arr > line))
    return out


def price_game(R, lines=None, kalshi_asks=None):
    """Price live ML / spread / total from a lines dict {tot, spread}."""
    lines = lines or {}
    asks = kalshi_asks or {}
    out = {
        "moneyline_home": price_moneyline(R, "home", kalshi_ask=asks.get("ml_home")),
        "moneyline_away": price_moneyline(R, "away", kalshi_ask=asks.get("ml_away")),
    }
    if lines.get("spread") is not None:
        out["spread_home"] = price_spread(R, lines["spread"], "home", kalshi_ask=asks.get("spread_home"))
        out["spread_away"] = price_spread(R, lines["spread"], "away", kalshi_ask=asks.get("spread_away"))
    if lines.get("tot") is not None:
        out["total_over"] = price_total(R, lines["tot"], "Over", kalshi_ask=asks.get("total_over"))
        out["total_under"] = price_total(R, lines["tot"], "Under", kalshi_ask=asks.get("total_under"))
    return out


def _priced(p, kalshi_ask=None, book_price=None, **meta):
    p = min(1.0, max(0.0, float(p)))
    odds = fair_odds(p if 0 < p < 1 else (0.99 if p >= 1 else 0.01))
    if p <= 0:
        odds = {"american": None, "decimal": None, "kalshi_cents": 0, "prob": 0.0}
    elif p >= 1:
        odds = {"american": None, "decimal": 1.0, "kalshi_cents": 100, "prob": 1.0}
    row = {**meta, "prob": p, "fair_american": odds["american"], "fair_decimal": odds["decimal"],
           "fair_kalshi_cents": odds["kalshi_cents"]}
    if kalshi_ask is not None:
        row["kalshi"] = kalshi_edge(p, kalshi_ask)
    if book_price is not None:
        from .trials import book_edge
        row["book"] = book_edge(p, book_price)
    return row


def clone_state(state):
    return deepcopy(state or {})
