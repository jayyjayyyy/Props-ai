"""Pure guards for Streamlit rendering state and saved-board shapes.

The app re-renders from three untrusted shapes: persisted ui_prefs,
session_state left by an older deploy / another tab, and saved boards
written by older code. Streamlit raises (instead of degrading) when a
widget default/state is outside its options or slider range, and one
malformed row used to crash a whole tab. Everything here is pure and
testable without Streamlit: clamp/repair first, render second.
"""
import math
from datetime import date, datetime

MAX_CARD_ROWS = 200          # dataframe tail under show()'s cards
MAX_PLAYER_BLOCKS = 60       # Every-player detail blocks per render
MAX_RECAP_CARDS = 60         # recap cards per league per render
MAX_TABLE_ROWS = 200         # Record dataframes / manual-grade editor
MAX_PARLAY_LEGS = 12
MAX_CHAT = 40
MAX_GAMES = 60               # Tonight matchup blocks per render
MAX_NEWS = 30
MAX_SIM_GAMES = 60
MAX_FLEX_ROWS = 100


def finite(value, default=None):
    """Finite float from int/float/numeric text; bool/NaN/inf/junk -> default."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        out = float(str(value).strip().replace(",", "")) \
            if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def arr_mean(values, default=0.0, over=None):
    """Mean of a Sim result (a numpy array or a list), or the share of
    results above `over`; default when empty or unreadable.

    The Sim's arrays are numpy, often small integers. Python's sum() on
    them wraps around past 127, and `array or []` raises, so on Dec 17
    2026 the Game sim showed 0.0 scores and near-zero player stats. numpy
    is already loaded whenever the Sim has results."""
    if values is None:
        return default
    try:
        import numpy as _np
        a = _np.asarray(values, dtype=float)
        if a.size == 0:
            return default
        m = float((a > over).mean()) if over is not None else float(a.mean())
    except Exception:
        return default
    return m if math.isfinite(m) else default


def clamp(value, lo, hi, default):
    out = finite(value, None)
    if out is None:
        out = finite(default, lo)
    return max(lo, min(hi, out))


def slider_value(value, lo, hi, default, step=None):
    """A slider-safe default: finite, in range, snapped to the step grid
    Streamlit validates against (an off-grid default raises)."""
    out = clamp(value, lo, hi, default)
    if step:
        out = lo + round((out - lo) / step) * step
        out = max(lo, min(hi, out))
        # Kill float dust (0.55000000000000004) so equality checks hold.
        out = round(out, 10)
    return out


def int_slider(value, lo, hi, default, step=1):
    return int(round(slider_value(value, lo, hi, default, step)))


def line_bounds(default_line, vals=(), step=0.5, lo=0.5, hi_cap=400.0):
    """Slider window for a prop line.

    Starts at `lo`, stretches past the posted line and recent games so a
    thumb has room to move, and snaps every edge to `step` (Streamlit
    rejects an off-grid slider)."""
    step = step or 0.5
    default_line = slider_value(default_line, lo, hi_cap, lo, step)
    nums = [default_line]
    for v in vals or ():
        n = finite(v, None)
        if n is not None and n > 0:
            nums.append(float(n))
    peak = max(nums)
    hi = min(hi_cap, max(peak * 1.75, default_line + 10.0, lo + 10.0))
    hi = slider_value(hi, lo, hi_cap, lo + 10.0, step)
    if hi <= lo:
        hi = slider_value(lo + step * 4, lo, hi_cap, lo + step, step)
    return lo, hi, default_line


def choice(value, options, default=None):
    """value if it is still one of options, else default (or first/None)."""
    opts = list(options or [])
    if value in opts:
        return value
    if default in opts:
        return default
    return opts[0] if opts else None


def choices(value, options, cap=50):
    """Multi-select-safe subset: list/tuple/set only, in option order,
    deduped, capped. A bare string is one choice, never per-letter."""
    opts = list(options or [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    wanted = set()
    for v in value:
        try:
            if v in opts:
                wanted.add(v)
        except TypeError:      # unhashable junk in the saved list
            continue
    return [o for o in opts if o in wanted][:cap]


def _repair(state, key, fixed):
    if state.get(key) != fixed:
        state[key] = fixed
    return fixed


def repair_choice_state(state, key, options, default=None):
    """Fix a widget's session value before the widget is created.

    Option sets change under a live session (games finish, books drop,
    a saved view is deleted); Streamlit raises when the stored value is
    no longer an option. Returns the repaired value."""
    opts = list(options or [])
    if not opts:
        state.pop(key, None)
        return None
    fixed = choice(state.get(key), opts, default)
    return _repair(state, key, fixed)


def repair_choices_state(state, key, options, cap=50, default=None):
    raw = state.get(key, default)
    fixed = choices(raw, options, cap=cap)
    return _repair(state, key, fixed)


def repair_slider_state(state, key, lo, hi, default, step=None,
                        integer=False):
    """Repair a keyed slider before creation (stale type/range/grid)."""
    if integer:
        fixed = int_slider(state.get(key, default), lo, hi, default,
                           step or 1)
    else:
        fixed = slider_value(state.get(key, default), lo, hi, default,
                             step)
    return _repair(state, key, fixed)


def repair_number_state(state, key, lo, hi, default):
    fixed = clamp(state.get(key, default), lo, hi, default)
    return _repair(state, key, fixed)


def repair_bool_state(state, key, default=False):
    raw = state.get(key, default)
    if isinstance(raw, bool):
        fixed = raw
    elif raw in (1, "1", "true", "True", "yes", "on"):
        fixed = True
    elif raw in (0, "0", "false", "False", "no", "off", None):
        fixed = False
    else:
        fixed = bool(default)
    return _repair(state, key, fixed)


def repair_text_state(state, key, default="", cap=20000):
    raw = state.get(key, default)
    fixed = raw[:cap] if isinstance(raw, str) else text(default, cap)
    return _repair(state, key, fixed)


def repair_index_state(state, key, count):
    """Index-selectbox state (range(n) options) after the list shrank."""
    n = int(clamp(count, 0, 10 ** 9, 0))
    if n <= 0:
        state.pop(key, None)
        return None
    cur = finite(state.get(key), 0)
    fixed = int(max(0, min(n - 1, int(cur))))
    return _repair(state, key, fixed)



def text(value, cap=300):
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value)[:cap]


def dict_rows(rows, cap=None):
    """List of dict rows only; a dict/str/None board reads as empty."""
    if not isinstance(rows, (list, tuple)):
        return []
    out = [r for r in rows if isinstance(r, dict)]
    return out[:cap] if cap else out


def cap_rows(rows, limit):
    """(shown, total) for a render cap that never hides silently."""
    rows = list(rows or [])
    limit = int(clamp(limit, 0, 10 ** 9, 0))
    return rows[:limit], len(rows)


def sanitize_ui_prefs(raw, sports=()):
    """Persisted sidebar prefs -> widget-safe values.

    Unknown keys ride along (appearance theme/text size live here too);
    every key a widget consumes is clamped/validated so a corrupted or
    older-format prefs row cannot crash the sidebar on load."""
    prefs = dict(raw) if isinstance(raw, dict) else {}
    if sports and prefs.get("sport") not in sports:
        prefs.pop("sport", None)
    if prefs.get("profile") not in ("justin", "standard"):
        prefs.pop("profile", None)
    if prefs.get("h2h_min") is None:
        prefs.pop("h2h_min", None)
    elif "h2h_min" in prefs:
        prefs["h2h_min"] = slider_value(prefs.get("h2h_min"), 0.40, 0.70,
                                        0.55, 0.05)
    if "min_prob" in prefs:
        prefs["min_prob"] = int_slider(prefs.get("min_prob"), 50, 85, 60)
    if "stale_min" in prefs:
        prefs["stale_min"] = int_slider(prefs.get("stale_min"), 5, 120, 30)
    if "parlay_legs" in prefs:
        prefs["parlay_legs"] = int_slider(prefs.get("parlay_legs"), 2, 6, 4)
    if prefs.get("density") not in ("auto", "compact", "full"):
        prefs.pop("density", None)
    for k in ("alts", "sharp", "exchanges"):
        if k in prefs and not isinstance(prefs[k], bool):
            prefs[k] = prefs[k] in (1, "1", "true", "True", "yes")
    markets = prefs.get("markets")
    if markets is not None:
        clean = {}
        if isinstance(markets, dict):
            for k, v in list(markets.items())[:50]:
                if isinstance(v, (list, tuple)):
                    clean[text(k, 80)] = [text(m, 80) for m in v
                                          if isinstance(m, str)][:50]
        prefs["markets"] = clean
    if "your_book" in prefs:
        book = text(prefs.get("your_book"), 80).strip()
        if book:
            prefs["your_book"] = book
        else:
            prefs.pop("your_book", None)
    return prefs


def render_row(row):
    """One saved-board row -> card-safe copy, or None if unrenderable.

    Cards format prob/ev/books and slice pick/player strings directly;
    a row missing those (older board, partial save) crashed the tab.
    Missing display fields get plain defaults; a row with no finite
    probability is dropped rather than shown with an invented number."""
    if not isinstance(row, dict):
        return None
    prob = finite(row.get("prob"), None)
    if prob is None:
        # Older rows may carry only a 0-1 canonical probability.
        share = finite(row.get("p_cal", row.get("p_canonical")), None)
        if share is None:
            return None
        prob = share * 100 if 0 <= share <= 1 else share
    r = dict(row)
    r["prob"] = max(0.0, min(100.0, prob))
    r["ev"] = clamp(r.get("ev"), -1000, 1000, 0.0)
    r["books"] = int(clamp(r.get("books"), 0, 10000, 0))
    for k in ("market", "player/team", "pick", "game", "best odds",
              "book", "time", "agreement", "selection", "side"):
        if not isinstance(r.get(k), str):
            r[k] = text(r.get(k))
    if not r["player/team"]:
        r["player/team"] = r["selection"] or "This pick"
    if not r["pick"]:
        r["pick"] = r["player/team"]
    if not r["market"]:
        r["market"] = "Bet"
    if not isinstance(r.get("alerts"), str):
        r["alerts"] = ""
    if not isinstance(r.get("form"), dict):
        r.pop("form", None)
    if not isinstance(r.get("model"), dict):
        r.pop("model", None)
    if not isinstance(r.get("gates"), dict):
        r.pop("gates", None)
    else:
        gates = {}
        for k, v in r["gates"].items():
            if isinstance(v, (list, tuple)) and v:
                gates[k] = (text(v[0], 20),
                            text(v[1], 500) if len(v) > 1 else "")
        if gates:
            r["gates"] = gates
        else:
            r.pop("gates", None)
    if not isinstance(r.get("profile_checks"), (list, tuple)):
        r.pop("profile_checks", None)
    else:
        r["profile_checks"] = [c for c in r["profile_checks"]
                               if isinstance(c, dict)][:30]
    marks = r.get("l10_marks")
    if isinstance(marks, (list, tuple)):
        r["l10_marks"] = [bool(m) for m in marks][-30:]
    else:
        r.pop("l10_marks", None)
    return r


def render_rows(rows):
    return [r for r in (render_row(x) for x in dict_rows(rows)) if r]


def parlay_legs(value):
    """Session parlay dict -> {key: render-safe leg}, capped.

    A corrupt parlay (list/str/legs without fields) crashed slip_bar,
    which renders under every tab."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for k, leg in value.items():
        r = render_row(leg)
        if r is not None:
            out[text(k, 300) or f"leg{len(out)}"] = r
        if len(out) >= MAX_PARLAY_LEGS:
            break
    return out


def key_set(value):
    if isinstance(value, (set, list, tuple)):
        return {text(v, 300) for v in value if text(v, 300)}
    return set()


def chat_history(value):
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            role = "user" if item[0] == "user" else "model"
            out.append((role, text(item[1], 8000)))
    return out[-MAX_CHAT:]


def safe_date(value, today):
    """Recap day from session: date/datetime/ISO text, never future."""
    day = None
    if isinstance(value, datetime):
        day = value.date()
    elif isinstance(value, date):
        day = value
    elif isinstance(value, str):
        try:
            day = date.fromisoformat(value[:10])
        except ValueError:
            day = None
    if day is None or day > today:
        return today
    return day


def group_players(rows, team_markets, keep=None):
    """{selection: [rows]} in one pass (was O(players x rows) when a
    view filter rebuilt every player's list by rescanning the board)."""
    players = {}
    for r in dict_rows(rows):
        if r.get("market") in team_markets:
            continue
        name = r.get("selection")
        if not isinstance(name, str) or not name:
            continue
        if keep is not None and not keep(r):
            continue
        players.setdefault(name, []).append(r)
    return players


def _american(value):
    n = finite(value, None)
    if n is None or abs(n) < 100 or abs(n) > 100000:
        return None
    return int(round(n))


def clean_leg(value):
    """Parsed slip leg -> the exact shape Analyze/Quick-add consume."""
    leg = value if isinstance(value, dict) else {}
    return {
        "player": text(leg.get("player"), 120),
        "team": text(leg.get("team"), 120),
        "market": text(leg.get("market"), 80) or "Bet",
        "side": text(leg.get("side"), 120),
        "sport": text(leg.get("sport"), 20),
        "line": finite(leg.get("line"), None),
        "odds": _american(leg.get("odds")),
    }


def clean_parsed(value):
    """Slip-parser/session shape -> capped legs and finite money/odds."""
    parsed = value if isinstance(value, dict) else {}
    legs = [clean_leg(x) for x in dict_rows(parsed.get("legs"))[:MAX_PARLAY_LEGS]]
    stake = finite(parsed.get("stake"), None)
    if stake is not None:
        stake = clamp(stake, 0, 1000000, 0)
        stake = stake or None
    unparsed = parsed.get("unparsed")
    if not isinstance(unparsed, (list, tuple)):
        unparsed = []
    return {
        "legs": legs,
        "parlay_odds": _american(parsed.get("parlay_odds")),
        "stake": stake,
        "unparsed": [text(x, 300) for x in unparsed if text(x, 300)][:20],
    }
