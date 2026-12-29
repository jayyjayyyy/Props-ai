"""Looks for better settings for the stats model, and only believes one after it wins on new games.

    python scripts/settings_tuner.py STATE_DIR ESPN_DIR [--out tuned.json] [--sports NBA,NHL,NFL]

learn.py already refits how the app's numbers are mixed, every night. It never touches the settings inside
the stats model: how fast old games fade, how many games the projection reads, how wide results spread, how
hard a hot or cold run is pulled back. Those were fitted by hand in Dec 2026 and then stood still. Every
week, per sport:

1. FIND. At most every AGAIN_DAYS, try the fixed list in options(), one replay each through model.evaluate, on the finished seasons
   (warehouse) and this season so far (ESPN box scores, at DraftKings' real lines). Each game is priced from
   earlier games only. A setting qualifies when it is better in every season, clears Z_FIND game-level error
   margins over all of them (the list is about 14 long, so 2 would find something by luck most weeks), is
   worth at least MIN_GAIN, and makes no single market clearly worse.
2. TRIAL. The best one is frozen. It is scored on games that start after that day, which nobody has seen,
   into next season if it has to, at DraftKings' real lines. One look, at NEED games; until then only the count is reported.
3. ASK. It passes at Z_TRIAL error margins, if it also does not hurt the number once mixed with the books'
   price the way the app ships it. Then --out gets the new settings and the workflow opens a pull request.
   Nothing changes in the app unless that is merged. A setting that fails is not tried again that season.

Games are the unit throughout (learn.game_se): twenty props from one game are one piece of evidence.
Uses no odds credits and no database. Injuries, team totals and defense are not rebuilt, so this scores
the stats model on its own. Better here means closer to what happened, not a profit against the books.
"""
import argparse
import gzip
import json
import os
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from statistics import median

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
os.environ.setdefault("PROPS_JOB", "1")
import learn  # noqa: E402
import model  # noqa: E402
import names  # noqa: E402
from closing_line_test import implied  # noqa: E402

Z_FIND, Z_TRIAL, Z_HURT = 3.0, 2.0, -2.0
MIN_GAIN = 0.0002          # squared error per line
NEED = {"NBA": 150, "NHL": 150, "NFL": 64}
AGAIN_DAYS = 28            # wait after a search: the same games asked twice give the same answer
MIN_NOW = 40               # settled games this season before searching
# Opening weeks are left out of the search. Players have almost no games then, so remembering last season
# longer wins big for a few weeks and does nothing after (NBA, Oct 2026: +6.8 per 1,000 lines, Dec: +0.2).
SETTLE_DAYS = {"NBA": 30, "NHL": 30, "NFL": 14}
GAMES = 260                # games replayed per finished season, spread evenly over it
MIN_PRIOR = {"NBA": 10, "NHL": 10, "NFL": 5}
SHARE = 0.2                # what the stats model counts for next to the books' price in the app
MARKETS = {
    "NBA": {"Points": "Total Points", "Rebounds": "Total Rebounds", "Assists": "Total Assists",
            "3PM": "Total 3-Point Field Goals", "Pts+Reb+Ast": "Total Points, Rebounds, and Assists"},
    "NHL": {"Shots on Goal": "Total Shots on Goal", "Points": "Total Points", "Assists": "Total Assists"},
    "NFL": {"Pass Yds": "Total Passing Yards (incl. overtime)", "Rush Yds": "Total Rushing Yards (incl. overtime)",
            "Rec Yds": "Total Receiving Yards (incl. overtime)", "Receptions": "Total Receptions (incl. overtime)"}}
# his usual game has to reach this before a book would post him (finished seasons have no saved lines)
FLOOR = {"Points": 6, "Rebounds": 3, "Assists": 2, "Pts+Reb+Ast": 12, "3PM": 1, "Shots on Goal": 1,
         "Pass Yds": 120, "Rush Yds": 15, "Rec Yds": 12, "Receptions": 2}
NFL_STATS = {"passingYards": "passing_yards", "rushingYards": "rushing_yards", "receivingYards": "receiving_yards",
             "receptions": "receptions", "receivingTargets": "targets", "passingAttempts": "attempts",
             "rushingAttempts": "carries", "completions": "completions"}


# ---------- games in the shape model.evaluate reads ----------
def _f(v):
    v = model.to_num(v)
    return 0.0 if v is None else v


def _game(sport, gid, date, stats, home=None, opp=""):
    """One past game, or None when he didn't really play."""
    if sport == "NBA":
        use = {"minutes": _f(stats.get("minutes"))}
    elif sport == "NHL":
        use = {"timeOnIcePerGame": _f(stats.get("timeOnIce", stats.get("timeOnIceMinutes")))}
    else:
        use = {k: _f(stats.get(k)) for k in NFL_STATS}
    if not any(use.values()):
        return None
    return {"id": gid, "date": date, "home": home, "opp_id": str(opp or ""), "opp": str(opp or ""),
            "stats": stats, "nums": use}


def past_games(sport, rows):
    """{player id: (key, [game, ...])} from one finished season of warehouse rows."""
    out = {}
    for r in rows:
        if not r.get("played") or r.get("did_not_play") or not r.get("player_id"):
            continue
        st = r.get("stats") or {}
        if sport == "NFL":
            st = {k: st.get(v) for k, v in NFL_STATS.items()}
        elif sport == "NHL":
            st = {k: st.get(k) for k in ("goals", "assists", "points", "shotsOnGoal", "timeOnIceMinutes")}
        g = _game(sport, str(r["espn_event_id"]), r["game_date"], st,
                  None if not r.get("home_away") else r["home_away"] == "home", r.get("opponent_id"))
        if g:
            out.setdefault(str(r["player_id"]), (key_of(sport, r.get("player_name")), []))[1].append(g)
    return out


def key_of(sport, name):
    """Name used to join the two sources. The NHL warehouse only has "C. Murphy"."""
    if sport == "NHL":
        first, _, last = str(name or "").strip().partition(" ")
        return f"{first[:1].lower()} {names.player_key('x ' + last)}" if last else ""
    return names.player_key(name or "")


def espn_games(sport, docs):
    """{player id: (key, [game, ...])} from this season's saved ESPN games."""
    out = {}
    for d in docs:
        for pid, (name, box) in d["box"].items():
            if box.get("didNotPlay"):
                continue
            if sport == "NFL":
                flat = {k.split(".", 1)[1]: v for k, v in box.items()
                        if k.split(".", 1)[0] in ("passing", "rushing", "receiving") and "." in k}
                done, _, tried = str(flat.get("completions/passingAttempts") or "0/0").partition("/")
                flat.update(completions=done, passingAttempts=tried)
                st = {k: flat.get(k) or 0 for k in NFL_STATS}
            elif sport == "NHL":
                if "shotsTotal" not in box:
                    continue            # a goalie
                st = {k: box.get(k) for k in ("goals", "assists", "shotsTotal", "timeOnIce")}
                st["points"] = _f(st["goals"]) + _f(st["assists"])
            else:
                st = box
            g = _game(sport, d["id"], d["start"].replace("Z", ":00+00:00"), st)
            if g:
                out.setdefault(pid, (key_of(sport, name), []))[1].append(g)
    return out


def join(this, last):
    """Each player's earlier season put in front of this one, matched by id, else by a name only one
    player has on each side. Anyone unclear keeps just this season's games."""
    by_key = defaultdict(list)
    for pid, (k, _) in last.items():
        by_key[k].append(pid)
    mine = defaultdict(int)
    for k, _ in this.values():
        mine[k] += 1
    out = {}
    for pid, (k, games) in this.items():
        old = last[pid][1] if pid in last and last[pid][0] == k else \
            last[by_key[k][0]][1] if k and len(by_key[k]) == 1 and mine[k] == 1 else []
        out[pid] = sorted(old + games, key=lambda g: g["date"])
    return out


# ---------- lines to price ----------
def _before(log, date):
    return [g for g in log if g["date"] < date]


def _line(market, log, i):
    """A stand-in for the book's line in a finished season: his usual game around then, from the ten games
    either side of this one, never this one. It must not come from the games the projection reads: a line set
    at his last-20 average hides the projection's own misses and always flatters today's settings."""
    near = log[max(0, i - 10):i] + log[i + 1:i + 11]
    vals = [v for g in near if (v := model.value(market, g["stats"])) is not None]
    m = median(vals) if len(vals) >= 5 else -1
    return float(int(m)) + 0.5 if m >= 0 else None, m


def settled(sport, dates):
    """The day a season's opening weeks are over."""
    return (datetime.fromisoformat(min(dates)[:10]) + timedelta(days=SETTLE_DAYS[sport])).date().isoformat()


def season_rows(sport, label, this, last, limit=GAMES, seed=7):
    """Lines for one finished season, on evenly spread games."""
    logs = join(this, last)
    when = {g["id"]: g["date"] for _, gs in this.values() for g in gs}
    start = settled(sport, when.values())
    ids = sorted((i for i in when if when[i] >= start), key=lambda i: (when[i], i))
    if len(ids) > limit:
        cut = random.Random(seed)
        step = len(ids) / limit
        ids = [ids[int((i + cut.random()) * step)] for i in range(limit)]
    keep, out = set(ids), []
    for pid, log in logs.items():
        for i, g in enumerate(log):
            if g["id"] not in keep:
                continue
            past = _before(log, g["date"])
            if len(past) < MIN_PRIOR[sport]:
                continue
            for mk in MARKETS[sport]:
                line, usual = _line(mk, log, i)
                act = model.value(mk, g["stats"])
                if line is None or act is None or (usual < FLOOR[mk] and not (sport == "NHL" and mk != "Shots on Goal")):
                    continue
                if sport == "NHL" and g["nums"]["timeOnIcePerGame"] and \
                        median(x["nums"]["timeOnIcePerGame"] for x in past[-20:]) < 14:
                    continue
                out.append({"s": label, "g": g["id"], "d": g["date"], "m": mk, "l": line, "y": int(act > line),
                            "b": None, "home": g["home"], "opp": g["opp_id"], "log": past[::-1]})
    return out


def real_rows(sport, label, docs, logs):
    """Lines DraftKings really closed at this season, with the no-vig price where it was saved."""
    kinds, out = {v: k for k, v in MARKETS[sport].items()}, []
    for d in docs:
        date, sides = d["start"].replace("Z", ":00+00:00"), {}
        for who, kind, line, _open, price, *_ in d["props"]:
            if kind in kinds and line is not None and float(line) % 1:
                sides.setdefault((who, kinds[kind], float(line)), []).append(price)
        for (who, mk, line), prices in sides.items():
            log = logs.get(who) or []
            now = next((g for g in log if g["id"] == d["id"]), None)
            act = model.value(mk, now["stats"]) if now else None
            past = _before(log, date)
            if len(prices) != 2 or act is None or len(past) < MIN_PRIOR[sport]:
                continue
            over, under = implied(prices[0]), implied(prices[1])
            out.append({"s": label, "g": d["id"], "d": date, "m": mk, "l": line, "y": int(act > line),
                        "b": over / (over + under) if over and under else None, "home": None, "opp": "",
                        "log": past[::-1]})
    return out


# ---------- scoring ----------
def chance(sport, own, rows):
    """The Over chance for each row with these settings, straight from the app's own function."""
    was, model.TUNED = model.TUNED, {sport: own}
    try:
        got = [model.evaluate(sport, "", "", "", r["m"], r["l"], "Over", games=r["log"], home=r["home"],
                              opp_id=r["opp"] or None, game_time=r["d"]) for r in rows]
    finally:
        model.TUNED = was
    return [x["prob"] / 100 if x else None for x in got]


def _offline(*_a, **_k):
    raise RuntimeError("the tuner reads nothing live")


def quiet():
    """Switch off everything in the model that would go online. This is what keeps the test honest: today's
    defense table or target shares, used to price a game from last season, would be reading the future."""
    import requests
    requests.sessions.Session.request = _offline
    model.get = model.get_obj = _offline
    model.defense_factor = model.league_allowed = model.nba_starters = lambda *a, **k: None
    model.nfl_usage = model.nhl_usage = model.nfl_snaps = lambda *a, **k: {}
    model.core.setting = lambda *a, **k: None
    model.nfl_depth_note = lambda *a, **k: ""
    model.league_prior_mu = lambda sport, name, market, mu, *a, **k: (mu, None)
    for mod in ("nfl_team_stats", "moneypuck"):
        sys.modules[mod] = type(sys)(mod)
        sys.modules[mod].context_notes = lambda *a, **k: []


_ROWS = {}


def _work(job):
    sport, own, part, of = job
    return chance(sport, own, _ROWS[sport][part::of])


def price_all(sport, settings, rows):
    """[[chance per row] per setting], using every core."""
    _ROWS[sport] = rows
    n = max(1, os.cpu_count() or 1)
    jobs = [(sport, own, i, n) for own in settings for i in range(n)]
    if n == 1 or len(rows) < 400:
        got = [_work(j) for j in jobs]
    else:
        import multiprocessing as mp
        with ProcessPoolExecutor(n, mp_context=mp.get_context("fork")) as ex:
            got = list(ex.map(_work, jobs))
    out = []
    for k in range(len(settings)):
        row = [None] * len(rows)
        for i in range(n):
            row[i::n] = got[k * n + i]
        out.append(row)
    return out


def gain(rows, now, new, mix=None):
    """{"gain", "z", "games", "lines"}: squared error saved per line, games as the unit. mix: score both
    after the app's blend with the no-vig price, on the lines that have one."""
    vals, gs = [], []
    for r, a, b in zip(rows, now, new):
        if a is None or b is None or (mix and r["b"] is None):
            continue
        if mix:
            a, b = mix * a + (1 - mix) * r["b"], mix * b + (1 - mix) * r["b"]
        vals.append((a - r["y"]) ** 2 - (b - r["y"]) ** 2)
        gs.append(r["g"])
    m, se, n = learn.game_se(vals, None, gs)
    return {"gain": round(m, 6), "z": round(m / se, 2) if 0 < se < float("inf") else 0.0, "games": n, "lines": len(vals)}


def current(sport):
    return {k: model.setting(sport, k) for k in model.TUNED_LIMITS}


def options(sport):
    """The fixed list, each a small step from today's settings. Add to it only before seeing results."""
    now, out = current(sport), []
    steps = [{"half_life": .5}, {"half_life": 1.6}, {"half_life": 3}, {"games": .6}, {"games": 1.75}, {"games": 3},
             {"games": 1.75, "half_life": 1.6}, {"games": 3, "half_life": 3}, {"width": .92}, {"width": 1.08},
             {"pull": 0}, {"pull": 2}, {"slice": .5}, {"slice": 2.5}]
    for s in steps:
        own = dict(now)
        for k, x in s.items():
            lo, hi = model.TUNED_LIMITS[k]
            own[k] = min(hi, max(lo, round(now[k] * x, 3)))
        own["games"] = int(own["games"])
        if own != now and own not in out:
            out.append(own)
    return out


def words(sport, own, base=None):
    base = base or current(sport)
    say = {"half_life": "a past game counts half after {} days", "games": "projection reads his last {} games",
           "width": "results spread x{}", "pull": "pull back to normal x{}", "slice": "short slices pulled x{}"}
    return "; ".join(say[k].format(f"{own[k]:g}") + f" (now {base[k]:g})" for k in own if own[k] != base[k])


def find(sport, rows, tried=()):
    """(the setting to put on trial or None, a line of results for every option)."""
    todo = [o for o in options(sport) if o not in tried]
    prices = price_all(sport, [current(sport)] + todo, rows)
    now, table = prices[0], []
    for own, new in zip(todo, prices[1:]):
        def part(key, val):
            pick = [i for i, r in enumerate(rows) if r[key] == val]
            return gain([rows[i] for i in pick], [now[i] for i in pick], [new[i] for i in pick])
        seasons = {s: part("s", s) for s in sorted({r["s"] for r in rows})}
        markets = {m: part("m", m) for m in sorted({r["m"] for r in rows})}
        all_ = gain(rows, now, new)
        ok = (all_["gain"] >= MIN_GAIN and all_["z"] >= Z_FIND and all(v["gain"] > 0 for v in seasons.values())
              and all(v["z"] > Z_HURT for v in markets.values()))
        table.append({"settings": own, "words": words(sport, own), "all": all_, "seasons": seasons,
                      "markets": markets, "qualifies": ok})
    best = max((t for t in table if t["qualifies"]), key=lambda t: t["all"]["gain"], default=None)
    return best and best["settings"], table


def trial(sport, t, rows, need=None):
    """The frozen setting on games that started after it was frozen. No score is shown before the one look."""
    need = need or NEED[sport]
    rows = sorted((r for r in rows if r["d"] >= t["since"]), key=lambda r: (r["d"], r["g"]))
    order = list(dict.fromkeys(r["g"] for r in rows))
    if len(order) < need:
        return {**t, "games": len(order), "need": need, "status": "running"}
    first = set(order[:need])
    rows = [r for r in rows if r["g"] in first]
    now, new = price_all(sport, [t["base"], t["settings"]], rows)
    alone, mixed = gain(rows, now, new), gain(rows, now, new, SHARE)
    won = alone["gain"] > 0 and alone["z"] >= Z_TRIAL and (not mixed["lines"] or mixed["z"] > -1)
    return {**t, "games": need, "need": need, "status": "passed" if won else "failed", "alone": alone, "mixed": mixed}


# ---------- the weekly run ----------
def step(sport, state, past_rows, now_rows, today):
    """Moves one sport on by one step. state is kept between runs and changed in place."""
    me = state.setdefault(sport, {"trial": None, "log": []})
    t = me["trial"]
    if t and t["status"] == "passed" and t["settings"] == current(sport):
        me["log"].append({**t, "status": "merged", "closed": today})
        me["trial"] = t = None
    if t and t["base"] != current(sport):          # settings changed by hand: the comparison no longer holds
        me["log"].append({**t, "status": "dropped", "closed": today})
        me["trial"] = t = None
    if t and t["status"] == "running":
        me["trial"] = t = trial(sport, t, now_rows)
        if t["status"] == "failed":
            me["log"].append({**t, "closed": today})
            me["trial"] = t = None
    due = not me.get("searched") or \
        (datetime.fromisoformat(today) - datetime.fromisoformat(me["searched"])).days >= AGAIN_DAYS
    now_rows = [r for r in now_rows if season_of(r["d"]) == season_of(today)]   # a trial may span two; a search may not
    if now_rows:
        now_rows = [r for r in now_rows if r["d"] >= settled(sport, [x["d"] for x in now_rows])]
    if not t and due and past_rows and len({r["g"] for r in now_rows}) >= MIN_NOW:
        year = season_of(today)
        tried = [x["settings"] for x in me["log"] if x["status"] == "failed" and season_of(x["closed"]) == year]
        best, me["last_search"] = find(sport, past_rows + now_rows, tried)
        me["searched"] = today
        if best:
            since = (datetime.fromisoformat(today) + timedelta(days=1)).date().isoformat()
            me["trial"] = {"settings": best, "base": current(sport), "words": words(sport, best), "since": since,
                           "games": 0, "need": NEED[sport], "status": "running"}
    return me


def season_of(day):
    y, m = int(day[:4]), int(day[5:7])
    return y if m >= 8 else y - 1


def report(state, today):
    k = lambda v: f"{1000 * v['gain']:+.2f}"
    out = ["# Settings tuner", "", f"Last run {today}. Looks for better stats-model settings; the app only changes "
           "if you merge a pull request from here.", ""]
    for sport, me in state.items():
        t = me["trial"]
        out += [f"## {sport}", ""]
        if not t:
            out.append("Nothing on trial: no setting beat today's clearly enough.")
        elif t["status"] == "running":
            out.append(f"On trial since {t['since']}: **{t['words']}**. {t['games']} of {t['need']} new games. "
                       "Scored once, when they are all in.")
        else:
            out.append(f"**Passed, waiting for you to merge:** {t['words']}. On {t['games']} new games it cut the error by "
                       f"{k(t['alone'])} per 1,000 lines ({t['alone']['z']} error margins); mixed with the books' price, {k(t['mixed'])}.")
        if me.get("last_search"):
            names_ = list(me["last_search"][0]["seasons"])
            out += ["", f"Search on {me['searched']}. Error saved per 1,000 lines; above 0 is better.", "",
                    "| Setting | All | Error margins | " + " | ".join(names_) + " | Good enough |",
                    "|---|---|---|" + "---|" * len(names_) + "---|"]
            for x in sorted(me["last_search"], key=lambda x: -x["all"]["gain"]):
                out.append(f"| {x['words']} | {k(x['all'])} | {x['all']['z']:+.1f} | "
                           + " | ".join(k(x["seasons"][s]) for s in names_) + f" | {'yes' if x['qualifies'] else 'no'} |")
        for x in me["log"][-6:]:
            out += ["", f"- {x['closed']}: {x['words']}: {x['status']}"
                    + (f" ({k(x['alone'])} per 1,000, {x['alone']['z']} error margins)" if x.get("alone") else "")]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def load(sport, espn_dir, today, players=None):
    """(rows from finished seasons, rows since ESPN's lines were first saved), or None when the warehouse can't
    be read. No finished-season rows until last season is in the warehouse: trials go on, searches wait."""
    import warehouse_store as ws
    with gzip.open(os.path.join(espn_dir, f"props_{sport}.jsonl.gz"), "rt", encoding="utf-8") as fh:
        docs = [json.loads(x) for x in fh]
    if not docs:
        return None
    # Warehouse labels: end year for the NBA and NHL, start year for the NFL.
    label = lambda day: season_of(day) + (sport != "NFL")
    this, first = label(today), label(min(d["start"] for d in docs))
    have = [s for s in sorted(int(x) for x in ws.seasons("players", sport) or []) if s < this][-3:]
    if first - 1 not in have:
        return None
    logs = {s: past_games(sport, (players or ws.players)(sport, [s]) or []) for s in have}
    if not all(logs.values()):
        return None
    past = [] if have[-1] != this - 1 or len(have) < 2 else [
        r for i, s in enumerate(have) for r in season_rows(sport, str(s), logs[s], logs[have[i - 1]] if i else {})]
    return past, real_rows(sport, "now", docs, join(espn_games(sport, docs), logs[first - 1]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("state")
    ap.add_argument("espn")
    ap.add_argument("--out")
    ap.add_argument("--sports", default="NBA,NHL,NFL")
    a = ap.parse_args(argv)
    path = os.path.join(a.state, "state.json")
    state = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)          # a broken file stops the run rather than restarting every trial
    today = datetime.now(timezone.utc).date().isoformat()
    quiet()
    for sport in a.sports.split(","):
        got = load(sport, a.espn, today)
        if not got:
            print(f"{sport}: a data source is missing, left alone")
            continue
        print(f"{sport}: {len(got[0])} lines from finished seasons, {len(got[1])} from this one", flush=True)
        step(sport, state, *got, today)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1)
    text = report(state, today)
    with open(os.path.join(a.state, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    won = {s: me["trial"]["settings"] for s, me in state.items() if me["trial"] and me["trial"]["status"] == "passed"}
    if a.out and won:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump({**model.TUNED, **won}, fh, indent=1)
            fh.write("\n")
    print(text)


if __name__ == "__main__":
    main()
