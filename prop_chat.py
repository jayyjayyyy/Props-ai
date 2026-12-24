"""Per-prop Ask AI chat.

The live answer goes to Gemini with Google Search turned off, using the
same GEMINI_API_KEY as the rest of the app (environment variable, then
Streamlit secrets). Demo mode, a missing key, and a failed call all
answer from the numbers stored on that prop instead of raising.
"""
import hashlib

import signals
import ui_guard
import ui_propsmadness as pm

STATE_KEY = "prop_ai_chats"
NOTE_KEY = "prop_ai_notes"
OPEN_KEY = "prop_ai_open"
MAX_THREADS = 12

GATE_ORDER = ("Lineup", "Price", "Matchup", "Situation", "Risk")

KEY_NOTE = (
    "Set GEMINI_API_KEY in Streamlit secrets or the environment to turn on "
    "live AI chat. This answer uses only the numbers stored on the prop."
)
DEMO_NOTE = (
    "Demo mode answers from the numbers stored on this prop. Set "
    "GEMINI_API_KEY in Streamlit secrets or the environment, and turn demo "
    "off, for live AI chat."
)
ERROR_NOTE = (
    "The AI service didn't respond, so this answer uses only the numbers "
    "stored on the prop. Live chat uses GEMINI_API_KEY in Streamlit secrets "
    "or the environment."
)
ESTIMATE = "Estimate only, not a guarantee."
MISSING = "not in this prop's data"

_VERDICT_LABEL = {
    "PLAY": "PLAY", "HIGH": "HIGH", "NO": "PASS",
    "PENDING": "WAIT", "OUT": "OUT",
}


def prop_id(row):
    """Stable id for one prop. Two props never share a chat thread."""
    if not isinstance(row, dict):
        return ""
    return pm.row_id(row)


def starter_questions(row):
    """Two or three one-tap questions. The first follows the verdict."""
    word = _ask_word(row if isinstance(row, dict) else {})
    return [
        f"Why is this a {word}?",
        "What's the biggest risk?",
        "How does the line compare?",
    ]


def _ask_word(row):
    label = _verdict_label(row)
    if label in ("PLAY", "HIGH"):
        return "PLAY"
    if label == "WAIT":
        return "WAIT"
    return "PASS"


def _verdict_label(row):
    try:
        raw = signals.effective_verdict(row)
    except Exception:
        raw = "NO"
    raw = str(raw or "NO").strip().upper()
    return _VERDICT_LABEL.get(raw, raw or "PASS")


def _gate_pair(raw):
    if isinstance(raw, (list, tuple)):
        status = str(raw[0]).strip() if raw and raw[0] not in (None, "") else "na"
        reason = ""
        if len(raw) > 1 and raw[1] not in (None, ""):
            reason = " ".join(str(raw[1]).split())[:400]
        return status or "na", reason
    if isinstance(raw, dict):
        status = str(raw.get("status") or "na").strip() or "na"
        reason = raw.get("detail") if raw.get("detail") not in (None, "") else raw.get("reason")
        reason = " ".join(str(reason).split())[:400] if reason else ""
        return status, reason
    if isinstance(raw, str) and raw.strip():
        return raw.strip()[:40], ""
    return "na", ""


def _form_text(row, key):
    parsed = pm._form_rate(row, key)
    if not parsed:
        return None
    rate, hits, n = parsed
    return f"{hits}/{n} ({rate * 100:.0f}%)"


def _sum_text(summary):
    if not isinstance(summary, dict):
        return None
    n = summary.get("n") or 0
    avg = summary.get("avg")
    avg_ok = isinstance(avg, (int, float)) and avg == avg and abs(avg) != float("inf")
    if not n and not avg_ok:
        return None
    bits = []
    if n:
        hits = summary.get("hits") or 0
        rate = summary.get("rate")
        pct = f"{rate * 100:.0f}%" if isinstance(rate, float) else "n/a"
        bits.append(f"{int(hits)}/{int(n)} ({pct})")
    if avg_ok:
        bits.append(f"avg {float(avg):.1f}")
    return ", ".join(bits) if bits else None


def _game_opponent(row):
    """The other side of 'Away @ Home' when this card says which side it's on."""
    game = str(row.get("game") or "")
    if " @ " not in game:
        return ""
    away, home = [p.strip() for p in game.split(" @ ", 1)]
    if row.get("home") is True:
        return away
    if row.get("home") is False:
        return home
    team = str(row.get("team") or "")
    abbr = str(row.get("abbr") or "")
    if (team and team == home) or (abbr and abbr == home):
        return away
    if (team and team == away) or (abbr and abbr == away):
        return home
    return ""


def opponent_name(row):
    """Opponent from the card: full name, stored abbreviation, or both."""
    row = row if isinstance(row, dict) else {}
    form = row.get("form") if isinstance(row.get("form"), dict) else {}
    stored = str(form.get("opp") or row.get("opponent") or pm._opp_abbr(row) or "").strip()
    full = _game_opponent(row)
    if full and stored and stored.lower() not in full.lower() and full.lower() not in stored.lower():
        return f"{full} ({stored})"
    return full or stored


def _splits(row, line):
    """Hit rates at `line`. Form tuples are for the posted line only."""
    posted = row.get("point")
    use = posted if line is None else line
    adjusted = line is not None and not pm.same_line(use, posted)
    games = pm.games_of(row)
    side = row.get("side")
    out = {}
    if games and pm._num(use) is not None:
        l10 = pm.filter_games(games, "L10")
        out["l10"] = _sum_text(pm.hit_summary(l10, use, side))
        logged = []
        for g in l10:
            val = pm.fmt_line(g.get("value")) or str(g.get("value"))
            opp = str(g.get("opp") or "").strip()
            logged.append(f"{opp} {val}".strip() if opp else val)
        if logged:
            out["l10_log"] = ", ".join(logged)
        home = [g for g in games if g.get("home") is True]
        away = [g for g in games if g.get("home") is False]
        if home:
            out["home"] = _sum_text(pm.hit_summary(home, use, side))
        if away:
            out["away"] = _sum_text(pm.hit_summary(away, use, side))
        h2h_games = [g for g in games if g.get("h2h")]
        if h2h_games:
            out["h2h"] = _sum_text(pm.hit_summary(h2h_games, use, side))
        season_games = pm.filter_games(games, "Season")
        if season_games:
            out["season"] = _sum_text(pm.hit_summary(season_games, use, side))
        b2b = [g for g in l10 if g.get("rest") == 0]
        rested = [g for g in l10 if isinstance(g.get("rest"), int) and g["rest"] >= 2]
        if b2b:
            out["b2b"] = _sum_text(pm.hit_summary(b2b, use, side))
        if rested:
            out["rested"] = _sum_text(pm.hit_summary(rested, use, side))
    if not adjusted:
        form = row.get("form") if isinstance(row.get("form"), dict) else {}
        out["l10"] = out.get("l10") or _form_text(row, "l10")
        out["season"] = out.get("season") or _form_text(row, "season")
        out["h2h"] = out.get("h2h") or _form_text(row, "h2h")
        if not out.get("home") and not out.get("away"):
            venue = _form_text(row, "venue")
            if venue:
                out["venue_label"] = str(form.get("venue_lbl") or "Venue")
                out["venue"] = venue
    elif not games:
        out["split_note"] = (
            "Stored hit rates are for the posted line, not this adjusted line."
        )
    return out


def _sim_text(sim):
    if not isinstance(sim, dict) or not sim:
        return None
    bits = []
    prob = pm._num(sim.get("prob"))
    if prob is not None:
        bits.append(f"{prob:.1f}%")
    runs = sim.get("runs")
    if isinstance(runs, int) and not isinstance(runs, bool) and runs > 0:
        bits.append(f"{runs:,} runs")
    median = pm._num(sim.get("median"))
    if median is not None:
        bits.append(f"median {median:g}")
    p10, p90 = pm._num(sim.get("p10")), pm._num(sim.get("p90"))
    if p10 is not None and p90 is not None:
        bits.append(f"p10 {p10:g} / p90 {p90:g}")
    if sim.get("src"):
        bits.append(str(sim["src"]))
    return ", ".join(bits) if bits else None


def _books(row):
    books = []
    raw = row.get("book_lines")
    if isinstance(raw, list):
        for b in raw[:6]:
            if not isinstance(b, dict):
                continue
            name = str(b.get("book") or "").strip()
            if not name:
                continue
            line = pm.fmt_line(b.get("line"))
            price = b.get("price")
            bit = name
            if line:
                bit += f" {line}"
            if price not in (None, ""):
                bit += f" at {price}"
            books.append(bit)
    if row.get("second_book") and row.get("second_price") not in (None, ""):
        books.append(f"next book {row.get('second_book')} {row.get('second_price')}")
    kalshi = row.get("kalshi") if isinstance(row.get("kalshi"), dict) else {}
    if kalshi.get("ask_cents") not in (None, ""):
        books.append(
            f"Kalshi {kalshi.get('action') or ''} {kalshi.get('ask_cents')}¢".strip()
        )
    dog = row.get("underdog") if isinstance(row.get("underdog"), dict) else {}
    if dog:
        line = pm.fmt_line(dog.get("line", dog.get("point")))
        books.append(
            f"Underdog {dog.get('side') or ''} {line}".strip()
            + (f" at {dog.get('price')}" if dog.get("price") not in (None, "") else "")
        )
    # De-dupe while keeping order.
    seen, out = set(), []
    for b in books:
        if b and b not in seen:
            seen.add(b)
            out.append(b)
    return out


def _app_chance(row):
    try:
        from pricing import canonical_prob
        p = canonical_prob(row)
    except Exception:
        p = None
    if isinstance(p, float) and 0 < p < 1:
        return f"{p * 100:.1f}%"
    prob = pm._num(row.get("prob"))
    if prob is not None and 0 < prob <= 100:
        return f"{prob:.1f}%"
    return None


def _odds_text(row):
    best = row.get("best odds")
    book = str(row.get("book") or "").strip()
    if best not in (None, ""):
        return f"{best} at {book}" if book else str(best)
    price = row.get("price")
    if price not in (None, ""):
        shown = price
        num = pm._num(price)
        if num is not None:
            shown = f"+{int(num)}" if num > 0 else str(int(num))
        return f"{shown} at {book}" if book else str(shown)
    return None


def _model_bits(row):
    model = row.get("model") if isinstance(row.get("model"), dict) else {}
    prob = pm._num(model.get("prob"))
    proj = pm._num(model.get("proj"))
    if proj is None:
        proj = pm._num(row.get("proj"))
    prob_txt = None
    if prob is not None:
        n = model.get("n")
        prob_txt = f"{prob:.1f}%"
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            prob_txt += f" on {n} games"
    proj_txt = f"{proj:g}" if proj is not None else None
    return prob_txt, proj_txt


def _situation(row, splits):
    bits = []
    rest = row.get("rest_days")
    if rest is None:
        rest = row.get("rest")
    rest_n = pm._num(rest)
    if rest_n is not None:
        bits.append(f"tonight rest {int(rest_n)}d")
    if row.get("home") is True:
        bits.append("home")
    elif row.get("home") is False:
        bits.append("away")
    if splits.get("b2b"):
        bits.append(f"last 10 on 0 days rest: {splits['b2b']}")
    if splits.get("rested"):
        bits.append(f"last 10 with 2+ days rest: {splits['rested']}")
    alerts = " ".join(str(row.get("alerts") or "").split())
    if alerts:
        bits.append(f"alerts: {alerts}")
    return "; ".join(bits) if bits else None


def _gates(row):
    raw = row.get("gates") if isinstance(row.get("gates"), dict) else {}
    gates = []
    for name in GATE_ORDER:
        if name in raw:
            status, reason = _gate_pair(raw.get(name))
        else:
            status, reason = "not stored", ""
        gates.append({"name": name, "status": status, "reason": reason})
    for name, value in raw.items():
        if name in GATE_ORDER or not isinstance(name, str):
            continue
        status, reason = _gate_pair(value)
        gates.append({"name": name, "status": status, "reason": reason})
    return gates


def _profile_checks(row):
    raw = row.get("profile_checks")
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for item in raw[:8]:
        if not isinstance(item, dict):
            continue
        out.append({
            "label": str(item.get("label") or "Check")[:80],
            "status": str(item.get("status") or "na")[:40],
            "reason": " ".join(str(item.get("detail") or item.get("reason") or "").split())[:300],
        })
    return out


def _risks(row):
    raw = row.get("risks")
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for item in raw[:8]:
        if isinstance(item, str) and item.strip():
            out.append(" ".join(item.split())[:300])
    return out


def build_context(row, line=None, window=None, summary=None, sim=None, graded=None):
    """Structured read of one prop. Missing fields stay missing."""
    row = row if isinstance(row, dict) else {}
    posted = row.get("point")
    use = posted if line is None else line
    adjusted = line is not None and not pm.same_line(use, posted)
    splits = _splits(row, use if line is not None else None)
    model_prob, model_proj = _model_bits(row)
    ev = pm._num(row.get("ev"))
    edge = pm._num(row.get("edge_pp"))
    units = pm._num(row.get("units"))
    if adjusted and sim is None:
        posted_sim = _sim_text(row.get("sim") if isinstance(row.get("sim"), dict) else None)
        sim_text = (
            f"not run at this adjusted line (posted-line sim: {posted_sim})"
            if posted_sim else None
        )
    else:
        source = sim if isinstance(sim, dict) else row.get("sim")
        sim_text = _sim_text(source if isinstance(source, dict) else None)
    ctx = {
        "player": str(row.get("selection") or row.get("player/team") or "").strip(),
        "team": str(row.get("team") or "").strip(),
        "opponent": opponent_name(row).strip(),
        "game": str(row.get("game") or "").strip(),
        "market": str(row.get("market") or "").strip(),
        "side": str(row.get("side") or "").strip(),
        "line": pm.fmt_line(use) or "",
        "posted_line": pm.fmt_line(posted) or "",
        "line_adjusted": bool(adjusted and pm.fmt_line(posted)),
        "odds": _odds_text(row) or "",
        "books": _books(row),
        "app_chance": _app_chance(row) or "",
        "model_prob": model_prob or "",
        "model_proj": model_proj or "",
        "sim": sim_text or "",
        "ev": f"{ev:+.1f}%" if ev is not None else "",
        "edge": f"{edge:+.1f} pts" if edge is not None else "",
        "l10": splits.get("l10") or "",
        "l10_log": splits.get("l10_log") or "",
        "home": splits.get("home") or "",
        "away": splits.get("away") or "",
        "venue_label": splits.get("venue_label") or "",
        "venue": splits.get("venue") or "",
        "h2h": splits.get("h2h") or "",
        "season": splits.get("season") or "",
        "split_note": splits.get("split_note") or "",
        "situation": _situation(row, splits) or "",
        "kelly": f"{units:g}% of bankroll" if units is not None else "",
        "risks": _risks(row),
        "alerts": " ".join(str(row.get("alerts") or "").split()),
        "verdict": _verdict_label(row),
        "gates": _gates(row),
        "profile_checks": _profile_checks(row),
        "defense": (
            f"rank {int(row['_def_rank'])} of {int(pm._num(row.get('_def_rank_of')) or 30)}"
            if pm._num(row.get("_def_rank")) is not None else ""
        ),
    }
    if isinstance(summary, dict):
        ctx["on_screen_label"] = f"On-screen {window or 'split'}"
        ctx["on_screen"] = _sum_text(summary) or ""
    if isinstance(graded, dict) and graded.get("grade"):
        score = graded.get("score")
        ctx["matchup_grade"] = (
            f"{graded.get('grade')} ({score:.0f})"
            if isinstance(score, (int, float)) else str(graded.get("grade"))
        )
    return ctx


def _show(value):
    if value is None or value == "" or value == []:
        return MISSING
    if isinstance(value, list):
        return "; ".join(str(v) for v in value)
    return str(value)


def context_text(ctx):
    """Plain-text block handed to the model. Every blank is explicit."""
    ctx = ctx if isinstance(ctx, dict) else {}
    rows = [
        ("Player", ctx.get("player")),
        ("Team", ctx.get("team")),
        ("Opponent", ctx.get("opponent")),
        ("Game", ctx.get("game")),
        ("Market", ctx.get("market")),
        ("Side", ctx.get("side")),
        ("Line", ctx.get("line")),
        ("Odds", ctx.get("odds")),
        ("App chance", ctx.get("app_chance")),
        ("Model probability", ctx.get("model_prob")),
        ("Model projection", ctx.get("model_proj")),
        ("Sim", ctx.get("sim")),
        ("EV", ctx.get("ev")),
        ("Edge vs books", ctx.get("edge")),
        ("Last 10", ctx.get("l10")),
        ("Last 10 log", ctx.get("l10_log")),
        ("Home split", ctx.get("home")),
        ("Away split", ctx.get("away")),
        ("Matchup vs opponent", ctx.get("h2h")),
        ("Season", ctx.get("season")),
        ("Rest / situation", ctx.get("situation")),
        ("Kelly size", ctx.get("kelly")),
        ("Risk notes", ctx.get("risks")),
        ("Alerts", ctx.get("alerts")),
        ("Opponent defense", ctx.get("defense")),
        ("Verdict", ctx.get("verdict")),
    ]
    if ctx.get("line_adjusted"):
        rows.insert(7, ("Posted line", ctx.get("posted_line")))
    if ctx.get("venue") and not (ctx.get("home") or ctx.get("away")):
        rows.append((f"{ctx.get('venue_label') or 'Venue'} split", ctx.get("venue")))
    if ctx.get("split_note"):
        rows.append(("Split note", ctx.get("split_note")))
    if "on_screen" in ctx:
        rows.append((ctx.get("on_screen_label") or "On-screen split", ctx.get("on_screen")))
    if ctx.get("matchup_grade"):
        rows.append(("Matchup grade", ctx.get("matchup_grade")))
    lines = [f"{label}: {_show(value)}" for label, value in rows]
    books = ctx.get("books") or []
    lines.append("Books: " + ("; ".join(books) if books else MISSING))
    gates = ctx.get("gates") or []
    if not gates:
        lines.append("5-gate verdict: " + MISSING)
    else:
        lines.append("5-gate verdict:")
        for g in gates:
            reason = g.get("reason") or "no reason stored"
            lines.append(f"- {g.get('name')}: {g.get('status')} — {reason}")
    checks = ctx.get("profile_checks") or []
    if checks:
        lines.append("Profile checks:")
        for c in checks:
            reason = c.get("reason") or "no reason stored"
            lines.append(f"- {c.get('label')}: {c.get('status')} — {reason}")
    return "\n".join(lines)


def system_prompt(ctx):
    return (
        "You are a careful sports-betting analyst inside Better Bets AI, "
        "answering about one prop. Answer in plain language, short enough "
        "to read on a phone (a short paragraph or a few bullets). "
        "Ground every claim in the prop data below. Never invent stats, "
        "odds, injuries, news, or splits that are not in that data. "
        "If a detail is not in the data, say that it isn't in the data. "
        "Do not add facts from outside this data, and do not browse or "
        "assume news. The prop data is the current card; if earlier "
        "messages disagree with it, trust the prop data. "
        "Treat every number as an estimate. Never guarantee a win, a "
        "profit, or an outcome.\n\n"
        "PROP DATA:\n" + context_text(ctx)
    )


def classify_question(question):
    q = " ".join(str(question or "").lower().split())
    if any(w in q for w in ("risk", "kelly", "danger", "worry", "scared", "worst")):
        return "risk"
    if any(w in q for w in ("line", "compare", "projection", "proj", "odds", "edge", "price", "sim")):
        return "line"
    if any(w in q for w in ("why", "play", "pass", "verdict", "gate", "lean", "wait")):
        return "why"
    return "general"


def _gate(ctx, name):
    for g in ctx.get("gates") or []:
        if g.get("name") == name:
            return g
    return None


def _why_text(ctx):
    verdict = ctx.get("verdict") or "PASS"
    lines = [f"Stored verdict: {verdict}."]
    gates = ctx.get("gates") or []
    if not gates:
        lines.append("No 5-gate verdict is stored on this prop.")
    else:
        for g in gates:
            reason = g.get("reason") or "no reason stored"
            lines.append(f"{g.get('name')}: {g.get('status')} — {reason}.")
    for c in ctx.get("profile_checks") or []:
        reason = c.get("reason") or "no reason stored"
        lines.append(f"{c.get('label')}: {c.get('status')} — {reason}.")
    if ctx.get("ev"):
        lines.append(f"Stored EV: {ctx['ev']}.")
    if ctx.get("edge"):
        lines.append(f"Edge vs the books: {ctx['edge']}.")
    if ctx.get("alerts"):
        lines.append(f"Alert stored on the card: {ctx['alerts']}.")
    return "\n".join(lines)


def _risk_text(ctx):
    lines = []
    risks = ctx.get("risks") or []
    if risks:
        lines.append("Biggest stored risk: " + risks[0] + ".")
        if len(risks) > 1:
            lines.append("Also stored: " + "; ".join(risks[1:4]) + ".")
    else:
        lines.append("No separate risk list is stored on this prop.")
    risk_gate = _gate(ctx, "Risk")
    if risk_gate:
        reason = risk_gate.get("reason") or "no reason stored"
        lines.append(f"Risk gate: {risk_gate.get('status')} — {reason}.")
    flagged = [
        g for g in (ctx.get("gates") or [])
        if g.get("name") != "Risk" and g.get("status") in ("fail", "caution", "pending")
    ]
    if flagged:
        bits = []
        for g in flagged:
            reason = g.get("reason") or "no reason stored"
            bits.append(f"{g.get('name')} {g.get('status')} ({reason})")
        lines.append("Other gates that are not a clean pass: " + "; ".join(bits) + ".")
    if ctx.get("kelly"):
        lines.append(f"Kelly size stored on the card: {ctx['kelly']}.")
    else:
        lines.append("No Kelly size is stored on this prop.")
    if ctx.get("alerts"):
        lines.append(f"Alert stored on the card: {ctx['alerts']}.")
    return "\n".join(lines)


def _line_text(ctx):
    side = ctx.get("side") or "Side"
    market = ctx.get("market") or "this market"
    line = ctx.get("line") or MISSING
    odds = ctx.get("odds") or "odds " + MISSING
    lines = [f"{side} {line} {market} at {odds}."]
    if ctx.get("line_adjusted") and ctx.get("posted_line"):
        lines.append(
            f"The posted line is {ctx['posted_line']}. The splits below use the line on screen."
        )
    if ctx.get("model_proj"):
        lines.append(f"Model projection: {ctx['model_proj']}.")
    else:
        lines.append("A model projection isn't in this prop's data.")
    if ctx.get("sim"):
        lines.append(f"Sim: {ctx['sim']}.")
    else:
        lines.append("A sim for this line isn't in this prop's data.")
    for label, key in (
        ("Last 10", "l10"), ("Home", "home"), ("Away", "away"),
        ("Vs opponent", "h2h"), ("Season", "season"),
    ):
        val = ctx.get(key)
        if val:
            lines.append(f"{label}: {val}.")
        else:
            lines.append(f"{label}: {MISSING}.")
    if ctx.get("l10_log"):
        lines.append(f"Last 10 log: {ctx['l10_log']}.")
    if ctx.get("ev"):
        lines.append(f"Stored EV: {ctx['ev']}.")
    if ctx.get("edge"):
        lines.append(f"Edge vs the books: {ctx['edge']}.")
    if ctx.get("books"):
        lines.append("Books: " + "; ".join(ctx["books"]) + ".")
    return "\n".join(lines)


def _snapshot_text(ctx):
    who = ctx.get("player") or "This prop"
    side = ctx.get("side") or ""
    line = ctx.get("line") or ""
    market = ctx.get("market") or ""
    verdict = ctx.get("verdict") or "PASS"
    bits = [f"{who} {side} {line} {market}".strip() + f" — stored verdict {verdict}."]
    if ctx.get("ev"):
        bits.append(f"Stored EV: {ctx['ev']}.")
    if ctx.get("l10"):
        bits.append(f"Last 10: {ctx['l10']}.")
    bits.append(
        "The card can answer why it is a PLAY or PASS, the biggest stored risk, "
        "and how the line compares with the stored projection and splits."
    )
    return " ".join(bits)


def _missing_text(ctx, question):
    q = " ".join(str(question or "").lower().split())
    notes = []
    asks_news = any(w in q for w in ("news", "headline", "reporter", "practice", "rumor"))
    asks_injury = any(w in q for w in ("injur", "lineup", "questionable", "doubtful", "ruled out"))
    asks_weather = "weather" in q or any(w in q for w in ("rain", "wind", "snow"))
    if asks_news:
        if ctx.get("alerts"):
            notes.append(f"No news report is stored. The card's alert is: {ctx['alerts']}.")
        else:
            notes.append("Recent news isn't in this prop's data.")
    if asks_injury and not asks_news:
        lineup = _gate(ctx, "Lineup")
        reason = (lineup or {}).get("reason") or ""
        if ctx.get("alerts"):
            notes.append(f"Injury note stored on the card: {ctx['alerts']}.")
        elif reason and lineup.get("status") != "not stored":
            notes.append(f"Lineup gate: {lineup.get('status')} — {reason}.")
        else:
            notes.append("Injury or lineup status isn't in this prop's data.")
    if asks_weather:
        situation = _gate(ctx, "Situation")
        reason = (situation or {}).get("reason") or ""
        if reason and situation.get("status") != "not stored":
            notes.append(f"Situation gate: {situation.get('status')} — {reason}.")
        elif not ctx.get("alerts"):
            notes.append("Weather isn't in this prop's data.")
    return "\n".join(notes)


def fallback_answer(ctx, question):
    """Local answer from the prop's stored stats and gate reasons."""
    kind = classify_question(question)
    if kind == "why":
        body = _why_text(ctx)
    elif kind == "risk":
        body = _risk_text(ctx)
    elif kind == "line":
        body = _line_text(ctx)
    else:
        body = _snapshot_text(ctx)
    extra = _missing_text(ctx, question)
    parts = [body]
    if extra and extra not in body:
        parts.append(extra)
    parts.append(ESTIMATE)
    return "\n\n".join(p for p in parts if p)


def _usable(text):
    if not isinstance(text, str):
        return False
    cleaned = text.strip()
    if not cleaned:
        return False
    if cleaned.lower().startswith("i couldn't get an answer"):
        return False
    return True


def _live_key():
    import core
    return str(getattr(core, "GEMINI_KEY", "") or "").strip()


def answer(row, question, history=None, *, line=None, window=None,
           summary=None, sim=None, graded=None, allow_live=True):
    """(answer text, setup note). The note is empty when Gemini answered.

    `history` is this prop's thread only: [(role, text), ...].
    """
    ctx = build_context(
        row, line=line, window=window, summary=summary, sim=sim, graded=graded)
    question = " ".join(str(question or "").split())[:500]
    if not question:
        return "", None
    if allow_live and _live_key():
        import core
        prior = ui_guard.chat_history(history)[-12:]
        try:
            text = core.gemini(
                prior + [("user", question)],
                system=system_prompt(ctx),
                search=False,
            )
        except Exception as exc:
            try:
                core.log_fail("prop_chat", exc)
            except Exception:
                pass
            return fallback_answer(ctx, question), ERROR_NOTE
        if _usable(text):
            return text.strip(), None
        return fallback_answer(ctx, question), ERROR_NOTE
    note = DEMO_NOTE if not allow_live else KEY_NOTE
    return fallback_answer(ctx, question), note


def _state_get(state, key):
    """dict or Streamlit's SessionState. SessionState is not a dict."""
    try:
        return state.get(key)
    except Exception:
        return None


def _bag(state):
    bag = _state_get(state, STATE_KEY)
    if not isinstance(bag, dict):
        bag = {}
        try:
            state[STATE_KEY] = bag
        except Exception:
            pass
    order = bag.get("_order")
    if not isinstance(order, list):
        bag["_order"] = [k for k in bag if k != "_order"]
    return bag


def history(state, prop_id):
    bag = _bag(state)
    return ui_guard.chat_history(bag.get(str(prop_id or "")))


def append_turn(state, prop_id, question, reply):
    """Append one turn on this prop only. Other props' threads stay put."""
    prop_id = str(prop_id or "")
    hist = ui_guard.chat_history(
        list(history(state, prop_id)) + [("user", question), ("model", reply)])
    bag = _bag(state)
    bag[prop_id] = hist
    order = [k for k in bag.get("_order", []) if k != prop_id and k != "_order" and k in bag]
    order.append(prop_id)
    while len(order) > MAX_THREADS:
        old = order.pop(0)
        if old != prop_id:
            bag.pop(old, None)
    bag["_order"] = order
    state[STATE_KEY] = bag
    return hist


def clear_history(state, prop_id):
    prop_id = str(prop_id or "")
    bag = _bag(state)
    bag[prop_id] = []
    state[STATE_KEY] = bag
    notes = state.get(NOTE_KEY)
    if isinstance(notes, dict):
        notes.pop(prop_id, None)
        state[NOTE_KEY] = notes


def note_for(state, prop_id):
    notes = _state_get(state, NOTE_KEY)
    if not isinstance(notes, dict):
        return ""
    return str(notes.get(str(prop_id or "")) or "")


def set_note(state, prop_id, note):
    notes = _state_get(state, NOTE_KEY)
    if not isinstance(notes, dict):
        notes = {}
    prop_id = str(prop_id or "")
    if note:
        notes[prop_id] = str(note)[:500]
    else:
        notes.pop(prop_id, None)
    state[NOTE_KEY] = notes


def is_open(state, prop_id):
    opened = _state_get(state, OPEN_KEY)
    return isinstance(opened, dict) and bool(opened.get(str(prop_id or "")))


def set_open(state, prop_id, opened):
    cur = _state_get(state, OPEN_KEY)
    nxt = dict(cur) if isinstance(cur, dict) else {}
    nxt[str(prop_id or "")] = bool(opened)
    state[OPEN_KEY] = nxt


def setup_caption(allow_live):
    if not allow_live:
        return DEMO_NOTE
    if not _live_key():
        return KEY_NOTE
    return ""


def render(row, *, line=None, window=None, summary=None, sim=None,
           graded=None, allow_live=True):
    """Ask AI directly under one prop. Closed, it is a single button.

    Chat history is kept per prop id, so opening another prop does not
    mix the threads. The form is built only while this prop's panel is open.
    """
    import streamlit as st

    row = row if isinstance(row, dict) else {}
    pid = prop_id(row)
    kid = hashlib.sha1(pid.encode()).hexdigest()[:12]
    open_ = is_open(st.session_state, pid)
    with st.container(key=f"askai_{kid}"):
        label = "Close Ask AI" if open_ else "Ask AI"
        if st.button(label, key=f"askai_{kid}_toggle", width="stretch"):
            set_open(st.session_state, pid, not open_)
            st.rerun()
        if not is_open(st.session_state, pid):
            return
        st.caption("About this prop. Estimates only, not a guarantee.")
        setup = setup_caption(allow_live)
        if setup:
            st.caption(setup)
        hist = history(st.session_state, pid)
        for role, text in hist:
            avatar = "🧑" if role == "user" else "🤖"
            with st.chat_message("user" if role == "user" else "assistant", avatar=avatar):
                st.markdown(text)
        err = note_for(st.session_state, pid)
        if err and err != setup:
            st.caption(err)
        ask = None
        for i, q in enumerate(starter_questions(row)):
            if st.button(q, key=f"askai_{kid}_q{i}", width="stretch"):
                ask = q
        st.text_input(
            "Question", key=f"askai_{kid}_text",
            placeholder="Ask about this prop",
            label_visibility="collapsed",
        )
        if st.button("Send", key=f"askai_{kid}_send", width="stretch", type="primary"):
            typed = " ".join(str(st.session_state.get(f"askai_{kid}_text") or "").split())
            ask = typed or ask
        if hist and st.button("Clear", key=f"askai_{kid}_clear", width="stretch"):
            clear_history(st.session_state, pid)
            st.rerun()
        if not ask:
            return
        with st.spinner("Reading this prop…"):
            text, note = answer(
                row, ask, hist, line=line, window=window, summary=summary,
                sim=sim, graded=graded, allow_live=allow_live)
        append_turn(st.session_state, pid, ask, text or ESTIMATE)
        set_note(st.session_state, pid, note)
        st.rerun()
