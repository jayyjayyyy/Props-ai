"""Real with/without splits and 'plays well together' pairs from this season's box scores.

With / without: how each teammate did in the games a player played vs the games he missed (only games
where both were already on the team). Together: game by game, whose stat lines rise and fall with whose."""
import math
import re

from .common import num, z, parse_csv

STATS = {"NBA": [("pts", "Pts"), ("reb", "Reb"), ("ast", "Ast"), ("fg3m", "3PM"), ("min", "Min")],
         "NHL": [("sog", "SOG"), ("pts", "Pts"), ("g", "Goals"), ("a", "Ast"), ("toi", "TOI")],
         "NFL": [("pyds", "Pass yds"), ("ryds", "Rush yds"), ("rec", "Rec"), ("recyds", "Rec yds"), ("tgt", "Targets"),
                 ("td", "TDs")]}
# the stat that matters most for a player, by what he does
MIN_N = {"NBA": 3, "NHL": 3, "NFL": 2}


def _toi(s):
    m = re.match(r"^(\d+):(\d+)$", str(s or ""))
    return int(m.group(1)) + int(m.group(2)) / 60 if m else 0


def _new():
    return {"games": {}, "box": {}, "names": {}, "pos": {}}


def _add(L, team, gid, date, pid, name, pos, row):
    L["games"].setdefault(team, {})[gid] = date
    L["box"].setdefault(team, {}).setdefault(gid, {})[pid] = row
    L["names"][pid] = name
    L["pos"][pid] = pos


def logs_nba(csv_text):
    L = _new()
    for r in parse_csv(csv_text):
        if r.get("season_type") != "2":
            continue
        t, gid, d = r["team_abbreviation"], r["game_id"], r["game_date"]
        L["games"].setdefault(t, {})[gid] = d
        m = num(r["minutes"])
        if r.get("did_not_play") == "true" or not m > 0:
            continue
        _add(L, t, gid, d, r["athlete_id"], r["athlete_display_name"], (r.get("athlete_position_abbreviation") or "F")[0],
             {"pts": z(num(r["points"])), "reb": z(num(r["rebounds"])), "ast": z(num(r["assists"])),
              "fg3m": z(num(r["three_point_field_goals_made"])), "min": m})
    return L


def logs_nhl(csv_text):
    L = _new()
    for r in parse_csv(csv_text):
        if str(r.get("game_id", ""))[4:6] != "02":
            continue
        toi = _toi(r.get("toi"))
        t, gid, d = r["team_abbrev"], r["game_id"], r["game_date"]
        L["games"].setdefault(t, {})[gid] = d
        if toi <= 0:
            continue
        g, a = z(num(r["goals"])), z(num(r["assists"]))
        _add(L, t, gid, d, r["player_id"], r["player_name"], "D" if r.get("position") == "D" else "F",
             {"sog": z(num(r["shots_on_goal"])), "pts": g + a, "g": g, "a": a, "toi": toi})
    return L


def logs_nfl(player_csv, team_csv):
    L = _new()
    for r in parse_csv(team_csv):
        if r.get("season_type") == "REG":
            L["games"].setdefault(r["team"], {})[r.get("game_id") or f"w{r['week']}"] = int(num(r["week"]))
    for r in parse_csv(player_csv):
        if r.get("season_type") != "REG" or r.get("position") not in ("QB", "RB", "FB", "WR", "TE"):
            continue
        row = {"pyds": z(num(r["passing_yards"])), "ryds": z(num(r["rushing_yards"])), "rec": z(num(r["receptions"])),
               "recyds": z(num(r["receiving_yards"])), "tgt": z(num(r["targets"])),
               "td": z(num(r["rushing_tds"])) + z(num(r["receiving_tds"])), "att": z(num(r["attempts"])),
               "car": z(num(r["carries"]))}
        if not (row["att"] or row["car"] or row["tgt"]):
            continue
        _add(L, r["team"], r.get("game_id") or f"w{r['week']}", int(num(r["week"])), r["player_id"],
             r["player_display_name"], r["position"], row)
    return L


def main_stats(sport, L, pid, team):
    """The stats worth showing for a player (a QB's passing, a WR's catches...)."""
    if sport != "NFL":
        return [k for k, _ in STATS[sport]]
    pos = L["pos"].get(pid)
    return {"QB": ["pyds", "ryds"], "RB": ["ryds", "rec", "recyds"], "FB": ["ryds", "rec"]}.get(pos, ["rec", "recyds", "tgt"])


def _first(L, team, pid):
    ds = [L["games"][team][g] for g, b in L["box"].get(team, {}).items() if pid in b]
    return min(ds) if ds else None


def _avg(v):
    return sum(v) / len(v) if v else None


def key_players(sport, L, team, n=10):
    """Teammates ordered by how much they play."""
    use = {}
    for gid, b in L["box"].get(team, {}).items():
        for pid, row in b.items():
            v = row.get("min") or row.get("toi") or (row.get("att", 0) + row.get("car", 0) + row.get("tgt", 0))
            use[pid] = use.get(pid, 0) + v
    return sorted(use, key=lambda p: -use[p])[:n]


def with_without(sport, L, team, pid):
    """[{pid, name, stat, label, with, without, n_with, n_without, diff}] for teammates, biggest change first."""
    games = L["games"].get(team, {})
    box = L["box"].get(team, {})
    f_y = _first(L, team, pid)
    if f_y is None:
        return []
    out = []
    for x in key_players(sport, L, team, 14):
        if x == pid:
            continue
        f_x = _first(L, team, x)
        start = max(f_x, f_y)
        gs = [g for g, d in games.items() if d >= start and g in box and x in box[g]]
        w = [g for g in gs if pid in box[g]]
        wo = [g for g in gs if pid not in box[g]]
        if len(wo) < MIN_N[sport] or len(w) < MIN_N[sport]:
            continue
        lab = dict(STATS[sport])
        for k in main_stats(sport, L, x, team):
            a, b = _avg([box[g][x][k] for g in w]), _avg([box[g][x][k] for g in wo])
            out.append({"pid": x, "name": L["names"][x], "stat": k, "label": lab[k], "with": a, "without": b,
                        "n_with": len(w), "n_without": len(wo), "diff": b - a})
    scale = {"pts": 3, "reb": 1.5, "ast": 1.2, "fg3m": 0.6, "min": 3, "sog": 0.5, "g": 0.15, "a": 0.2, "toi": 1.5,
             "pyds": 25, "ryds": 15, "rec": 1, "recyds": 12, "tgt": 1.5, "td": 0.25}
    out.sort(key=lambda r: -abs(r["diff"]) / scale.get(r["stat"], 1))
    return out


def _corr(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def together(sport, L, team, pid, stat=None):
    """For the games both played: when this player's stat is above his average, how teammates did.
    Returns (his stat key, [{name, stat, label, r, hi, lo, n}]) sorted by strength."""
    box = L["box"].get(team, {})
    stat = stat or main_stats(sport, L, pid, team)[0]
    mine = {g: b[pid][stat] for g, b in box.items() if pid in b}
    if len(mine) < 5:
        return stat, []
    avg = sum(mine.values()) / len(mine)
    lab = dict(STATS[sport])
    out = []
    for x in key_players(sport, L, team, 14):
        if x == pid:
            continue
        gs = [g for g in mine if x in box[g]]
        if len(gs) < (5 if sport == "NFL" else 8):
            continue
        for k in main_stats(sport, L, x, team):
            if k in ("min", "toi"):
                continue
            a, b = [mine[g] for g in gs], [box[g][x][k] for g in gs]
            r = _corr(a, b)
            if r is None:
                continue
            hi = [box[g][x][k] for g in gs if mine[g] > avg]
            lo = [box[g][x][k] for g in gs if mine[g] <= avg]
            if not hi or not lo:
                continue
            out.append({"name": L["names"][x], "stat": k, "label": lab[k], "r": r, "hi": _avg(hi), "lo": _avg(lo),
                        "n": len(gs)})
    out.sort(key=lambda r: -abs(r["r"]))
    return stat, out


def strength(r):
    a = abs(r)
    return "strong" if a >= 0.5 else "moderate" if a >= 0.3 else "slight"
