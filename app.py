import hashlib
import json
import os
import re
import requests
import zlib
import streamlit as st
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone

st.set_page_config(page_title="Better Bets AI", layout="wide",
                   page_icon=os.path.join(os.path.dirname(__file__), "static", "icon.png"))

import core  # noqa: E402

# Streamlit re-runs this page on every update but keeps imported files in memory, so after a
# deploy the engine could be an older version than the page. Reload any file that changed.
import importlib  # noqa: E402
bsim = None  # loaded lazily by _load_bsim() when the Sim tab opens;
# importing every bsim submodule (and numpy with them) at startup cost
# ~25MB before Tonight rendered a single card.
def _load_bsim():
    global bsim
    if bsim is not None:
        return bsim
    import bsim as _bsim
    import bsim.common, bsim.nfl_prep, bsim.nfl, bsim.nba, bsim.nhl, bsim.dfs, bsim.splits, bsim.data, bsim.matchup, bsim.engine, bsim.flex, bsim.report  # noqa: E402,F401
    _new = False
    for _mod in (bsim.common, bsim.nfl_prep, bsim.nfl, bsim.nba, bsim.nhl, bsim.dfs, bsim.splits, bsim.data, bsim.matchup, bsim.engine, bsim.flex, bsim.report):
        try:
            _mt = os.path.getmtime(_mod.__file__)
            if getattr(_mod, "_mt", None) is None:
                _mod._mt = _mt
            elif _mt > _mod._mt:
                _mod = importlib.reload(_mod)
                _mod._mt, _new = _mt, True
        except Exception:
            pass
    if _new:
        core.LOADED_AT = 0
    bsim = _bsim
    return bsim


def _pd():
    """pandas, imported on first use (Record/Settings/Sim tables).
    ~77MB RSS that Tonight never needed."""
    import pandas as _pandas
    return _pandas


def button_row(name, n=2, spec=None):
    """st.columns that stay side by side on a phone (Streamlit stacks columns
    under 640px). For rows of buttons only; keyed row_<name> so the CSS can
    find it. Returns the columns."""
    if spec:
        # Streamlit drops the column ratios under 640px (every column gets
        # flex 1 1 100%); put the ratio back as flex-grow per column.
        rules = "".join(
            f'[class*="st-key-row_{name}"] div[data-testid="stHorizontalBlock"]'
            f' > div[data-testid="stColumn"]:nth-child({i + 1}){{flex-grow:{w} !important;}}'
            for i, w in enumerate(spec))
        tag = "style"  # built, not literal: tests split app.py on the main style block
        st.markdown(f"<{tag}>@media (max-width: 640px){{{rules}}}</{tag}>",
                    unsafe_allow_html=True)
    with st.container(key=f"row_{name}"):
        return st.columns(spec or n)


def _model():
    import model as _m
    return _m


import freshen  # noqa: E402
# The engine's own helpers come first; if any of them changed, reload the engine too, since
# it copies names out of them (log_fail, devig, ...). Freshen BEFORE importing names out of
# a helper: Streamlit keeps the old module in memory after a deploy, so
# `from logutil import redact` ahead of this line crashed the whole app when redact was
# added to the already-loaded logutil (PR #93).
if freshen.freshen(("logutil", "pricing", "profiles", "grading", "learn", "judge", "gates", "kalshi_client", "feeds", "signals", "usage_feeds", "role_shift", "role_shift_shadow", "engine_intelligence", "price_first", "rush_under", "propline", "pull_progress", "bg_refresh", "credit_pace", "names", "game_rules", "board_pack", "bettingpros", "system_builder"),
                   changed_only=True):
    core.LOADED_AT = 0  # core copies names out of these (pack_board_rows, fmt_odds, ...): rebind them
try:
    from logutil import redact  # noqa: E402
except Exception:  # stale/partial deploy: never let a scrubber import kill the app
    try:
        import logutil as _logutil  # noqa: E402
        importlib.reload(_logutil)
        redact = _logutil.redact
    except Exception:
        def redact(text):  # minimal local scrubber until the next clean deploy
            if text is None:
                return ""
            text = re.sub(r'(?i)\b(api[_-]?key|key|token|secret|password|pin|authorization)(["\']?\s*[:=]\s*["\']?)[^\s&;,\'")\]}]+',
                          r'\1\2***', str(text))
            text = re.sub(r'(?i)\bBearer\s+[^\s&;,\'")\]}]+', 'Bearer ***', text)
            text = re.sub(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '***', text)
            return re.sub(r'\bAIza[A-Za-z0-9_-]+', '***', text)
for _mod in (core,):
    try:
        if os.path.getmtime(_mod.__file__) > getattr(_mod, "LOADED_AT", 0):
            importlib.reload(_mod)
    except Exception:
        pass
# Files that build on the engine: refresh after it.
freshen.freshen(("teams", "team_colors", "sim_dist", "page_text", "league_priors", "moneypuck", "nfl_team_stats", "backfill_5wk", "sim", "model", "share", "quickadd", "scoreboard", "slip", "ui_guard", "ui_auth", "ui_board", "ui_panels", "demo_board", "watchlist", "signals", "bankroll", "validation", "nba_prior", "backtest", "sim_cal", "auto_backfill", "experience", "ease", "appearance", "usage_feeds", "app_style", "lineup_auto", "close_shots", "live_scores", "warehouse_store", "ui_propsmadness", "prop_insights", "polymarket_combos", "prop_chat", "prop_slider", "prop_lab", "diamond_finder", "role_shift", "role_shift_shadow", "slate_ui", "value_discovery", "streaks", "wave1", "ui_wave1", "live_pbp", "kalshi_scanner", "kalshi_portfolio"))
from core import *  # noqa: E402,F401,F403  (constants + engine functions)
from core import (pk, conflict, american, list_events, tonight_games,  # noqa: E402
                  load_game, load_boards, board_age_min, place_bet, my_bets,
                  grade_bets, closing_line_value)

from page_text import (  # noqa: E402  (moved out of this file; same names here)
    CHECK_WHY, LEGEND, GATE_LEGEND, _PM_SCROLL_JS, _PM_NARROW_JS,
    _CENTER_PILLS_JS, _VIEWPORT_JS, _SIDE_MENU_JS, _LIVE_CSS)
import bankroll  # noqa: E402
import feeds  # noqa: E402
import signals  # noqa: E402
import watchlist  # noqa: E402
import system_builder  # noqa: E402
import ui_auth  # noqa: E402
import ui_guard  # noqa: E402
import ui_panels  # noqa: E402
import close_shots  # noqa: E402
import live_scores  # noqa: E402
import bettingpros  # noqa: E402
import warehouse_store  # noqa: E402
import validation  # noqa: E402
import experience  # noqa: E402
import ease  # noqa: E402
import quickadd  # noqa: E402
import scoreboard  # noqa: E402
execution = experience  # seen-vs-got helpers live in experience.py
import appearance  # noqa: E402
import demo_board  # noqa: E402
import ui_propsmadness as pm_ui  # noqa: E402
import prop_insights  # noqa: E402
import prop_slider  # noqa: E402
import prop_lab  # noqa: E402
import ui_wave1  # noqa: E402
import diamond_finder  # noqa: E402
import role_shift  # noqa: E402
import engine_intelligence  # noqa: E402
import price_first  # noqa: E402
import propline  # noqa: E402
import rush_under  # noqa: E402
import bg_refresh  # noqa: E402
import credit_pace  # noqa: E402
import pull_progress  # noqa: E402
import value_discovery  # noqa: E402
import polymarket_combos  # noqa: E402
import prop_chat  # noqa: E402
import slate_ui  # noqa: E402
for _mod in (ui_auth, ui_panels, demo_board, role_shift, engine_intelligence):
    try:
        if os.path.getmtime(_mod.__file__) > getattr(_mod, "LOADED_AT", 0):
            importlib.reload(_mod)
            _mod.LOADED_AT = os.path.getmtime(_mod.__file__)
    except Exception:
        pass

DEMO_MODE = demo_board.board_mode(os.environ, getattr(st, "query_params", {}))
DEMO = bool(DEMO_MODE)

from app_style import FONTS  # noqa: E402  (the base stylesheet lives in app_style.py)
import app_style  # noqa: E402
import ui_board  # noqa: E402  (the look on top of it, and the nightly board's pieces)

st.markdown("<style>" + FONTS + app_style.BASE_CSS, unsafe_allow_html=True)
st.markdown("<style>" + ui_board.SKIN_CSS + "</style>", unsafe_allow_html=True)
# Theme + text size (Settings -> Appearance), applied before the lock
# screen too. Session copy wins; first load reads the saved prefs.
_appr_prefs = st.session_state.get("ui_prefs")
if not isinstance(_appr_prefs, dict):
    _appr_prefs = core.setting("ui_prefs") if SB_ON else None
_theme, _text_size = appearance.parse_appearance(_appr_prefs)
st.markdown("<style>" + appearance.appearance_css(_theme, _text_size)
            + "</style>", unsafe_allow_html=True)
ui_auth.gate()

# Grade finished picks and placed bets in the background when the app opens
# (at most hourly), since the scheduled grading job often doesn't run. When a
# background grade has saved results since this session last looked, drop the
# cached Record reads so the results show.
if SB_ON and not DEMO:
    core.auto_grade()
    _grade_gen = core.auto_grade_gen()
    if st.session_state.get("_grade_gen") not in (None, _grade_gen):
        _memo_pending_clear = True
    else:
        _memo_pending_clear = False
    st.session_state["_grade_gen"] = _grade_gen
else:
    _memo_pending_clear = False

if not DEMO and not core.odds_key() and not core.SB_ON:
    st.markdown(
        '<div class="mast"><div class="wm">Better Bets <i>AI</i></div></div>',
        unsafe_allow_html=True)
    st.error("Add ODDS_API_KEY to the app's secrets.")
    st.stop()



# ---------- display ----------
def skeleton(label):
    """Pulsing placeholder while a pull runs; call .empty() when done.
    Shows progress shaped like the result instead of a blank gap
    under a spinner on the phone."""
    ph = st.empty()
    ph.markdown(appearance.skeleton_html(label), unsafe_allow_html=True)
    return ph


def describe(c):
    bits = []
    if c.get("venue"):
        bits.append(f"🏟️ {c['venue']}" + (" (indoor)" if c.get("indoor") else ""))
    c = c if isinstance(c, dict) else {}
    if isinstance(c.get("records"), dict) and c["records"]:
        bits.append("📊 " + " · ".join(
            f"{str(k).split()[-1]} {v}" for k, v in c["records"].items()
            if str(k).split()))
    if isinstance(c.get("probables"), dict) and c["probables"]:
        bits.append("🧤 Probable starters: " + " vs ".join(
            str(v) for v in c["probables"].values() if v))
    w = c.get("weather") if isinstance(c.get("weather"), dict) else None
    if w and all(ui_guard.finite(w.get(k), None) is not None
                 for k in ("temp_f", "wind_mph", "gust_mph", "rain_pct")):
        bits.append(f"🌤️ {w['temp_f']}°F · wind {w['wind_mph']} mph (gusts {w['gust_mph']}) · "
                    f"rain {w['rain_pct']}%")
    elif c.get("espn_weather"):
        bits.append(f"🌤️ {c['espn_weather']}")
    if isinstance(c.get("b2b"), (list, tuple)) and c["b2b"]:
        bits.append("😴 Back-to-back: " + ", ".join(str(x) for x in c["b2b"]))
    try:
        import usage_feeds as _uf
        crew = _uf.officials_text(c.get("officials"))
        if crew:
            bits.append(crew)
    except Exception:
        pass
    return bits


def H(html):
    """Flatten HTML onto one line so Markdown never mistakes it for a code block."""
    return " ".join(line.strip() for line in html.splitlines() if line.strip())


def level_color(p):
    return "#FF5A5F" if p < 40 else "#FFB020" if p < 55 else "#B7E36B" if p < 66 else "#2FD17C"


GAUGE_N = [0]


def ring(pct, value=None, sub="", size=104, color=None, big=False):
    """Futuristic ring gauge: a 270° arc with tick marks, a glowing gradient fill and a lit end
    point, with the value bold in the middle."""
    import math
    GAUGE_N[0] += 1
    gid = f"rg{GAUGE_N[0]}"
    p = ui_guard.clamp(pct, 0.0, 100.0, 0.0)
    col = color or level_color(p)
    value = f"{p:.0f}%" if value is None else str(value)
    head, _, tail = value.partition(" ")
    ang = math.radians(135 + 270 * p / 100)
    kx, ky = 50 + 38 * math.cos(ang), 52 + 38 * math.sin(ang)
    # 28 tick marks every 10 degrees, drawn as two dashed arcs (dim, then the lit part) instead
    # of 28 separate lines: a ring is about a fifth the size, and a card holds a dozen of them.
    def tick_arc(n_ticks, stroke):
        if n_ticks <= 0:
            return ""
        pad = math.degrees(0.75 / 46)
        a0, a1 = math.radians(135 - pad), math.radians(135 + 10 * (n_ticks - 1) + pad)
        large = 1 if (a1 - a0) > math.pi else 0
        return (f'<path d="M{50 + 46 * math.cos(a0):.2f},{52 + 46 * math.sin(a0):.2f} A46,46 0 {large} 1 '
                f'{50 + 46 * math.cos(a1):.2f},{52 + 46 * math.sin(a1):.2f}" fill="none" stroke="{stroke}" '
                f'stroke-width="3" stroke-dasharray="1.5 6.529"/>')
    n_lit = sum(1 for i in range(28) if i * 10 <= 270 * p / 100)
    ticks = [tick_arc(28, "rgba(160,195,240,.22)"), tick_arc(n_lit, col)]
    arc = "M23.13,78.87 A38,38 0 1 1 76.87,78.87"
    fs = 25 if len(head) <= 4 else 20 if len(head) <= 6 else 15
    # The label under the arc ("to hit") scales with the ring: at 8.5 units a 72px card ring
    # drew it about 6px tall, too small to read on a phone. Kept near 9-10px on screen.
    sub_fs = 13 if size < 90 else 10.5 if size < 110 else 8.5
    return H(f"""<svg class="ring" viewBox="0 0 100 100" width="{size}" height="{size}">
      <defs>
        <linearGradient id="{gid}g" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stop-color="{col}" stop-opacity=".55"/><stop offset="1" stop-color="{col}"/></linearGradient>
        <radialGradient id="{gid}c" cx="50%" cy="45%" r="55%">
          <stop offset="0" stop-color="{col}" stop-opacity=".18"/><stop offset="1" stop-color="{col}" stop-opacity="0"/></radialGradient>
        <filter id="{gid}f" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="2.4" result="b"/>
          <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
      </defs>
      <circle cx="50" cy="52" r="30" fill="url(#{gid}c)"/>
      <circle cx="50" cy="52" r="31.5" fill="none" stroke="rgba(160,195,240,.12)" stroke-width=".8"/>
      {''.join(ticks)}
      <path d="{arc}" fill="none" stroke="rgba(160,195,240,.14)" stroke-width="{9 if big else 8}" stroke-linecap="round"/>
      <path d="{arc}" fill="none" stroke="url(#{gid}g)" stroke-width="{9 if big else 8}" stroke-linecap="round"
            pathLength="100" stroke-dasharray="{max(p, 0.5):.1f} 100" filter="url(#{gid}f)" class="ga"/>
      <g class="gk"><circle cx="{kx:.2f}" cy="{ky:.2f}" r="5.2" fill="{col}" filter="url(#{gid}f)"/>
      <circle cx="{kx:.2f}" cy="{ky:.2f}" r="2.4" fill="#F2EFE6"/></g>
      <text x="50" y="{58 if not tail else 55}" text-anchor="middle" font-size="{fs}" font-weight="900" fill="{col}"
            font-family="Barlow Condensed,Arial Narrow,sans-serif" class="rv">{head}</text>
      {f'<text x="50" y="67" text-anchor="middle" font-size="8.5" fill="#C9D6E6" font-family="Barlow,sans-serif">{tail}</text>' if tail else ''}
      {f'<text x="50" y="{95 if size < 90 else 94}" text-anchor="middle" font-size="{sub_fs}" fill="#8A9BB0" font-family="Barlow,sans-serif">{sub}</text>' if sub else ''}
    </svg>""")


def gauge(pct, width=118, sub="to hit", big=False):
    return ring(pct, sub=sub, size=width, big=big)


def factors(r):
    """(label, 0-100 bar, value text) for every signal behind a pick."""
    clamp = lambda x: ui_guard.clamp(x, 0.0, 100.0, 0.0)
    r = ui_guard.render_row(r) or {"prob": 0.0, "ev": 0.0, "books": 0,
                                   "agreement": ""}
    k = ui_panels.kalshi_quote(r)
    if k:
        depth = k.get("depth")
        thin = bool(k.get("thin"))
        if depth is None:
            depth_bar, depth_txt = (25, "Thin") if thin else (40, "Unknown")
        else:
            depth_n = ui_guard.finite(depth, None)
            if depth_n is None:
                depth_bar, depth_txt = (25, "Thin") if thin else (40, "Unknown")
            else:
                depth_bar = 30 if thin else min(100, 40 + depth_n / 5)
                depth_txt = (f"{int(depth_n):,} available" if not thin
                             else f"Thin · {int(depth_n):,}")
        out = [
            ("Hit chance", r["prob"], f"{r['prob']:.0f}%"),
            ("Edge vs ask", clamp(50 + r["ev"] * 5), f"{r['ev']:+.1f}%"),
            ("Contracts available", depth_bar, depth_txt),
        ]
    else:
        out = [
            ("Hit chance", r["prob"], f"{r['prob']:.0f}%"),
            ("Edge vs fair", clamp(50 + r["ev"] * 5), f"{r['ev']:+.1f}%"),
            ("Book agreement", clamp(100 - r.get("spread_pp", 0) * 10), r["agreement"]),
            ("Books offering it", clamp(r["books"] * 10), f"{r['books']} books"),
        ]
    if r.get("recent_n"):
        out.append(("Recent form", r["recent_rate"] * 100,
                    f"hit {round(r['recent_rate'] * r['recent_n'])} of {r['recent_n']}"))
    mv = r.get("move_pp", 0) or 0
    out.append(("Line movement", clamp(50 + mv * 8), f"{mv:+.0f} pts" if mv else "Steady"))
    risks = [a for a in (r.get("alerts") or "").split(" · ") if a and "disagree" not in a]
    out.append(("Risk check", clamp(100 - 34 * len(risks)), "Clear" if not risks else f"{len(risks)} flag"
                + ("s" if len(risks) > 1 else "")))
    return out


def tap_gauge(ring_svg, label, why):
    """A gauge you can tap: it opens across the row with a plain-words explanation."""
    if not why:
        return f'<div class="gzc">{ring_svg}<div class="gzl">{label}</div></div>'
    return (f'<details class="gzc gx"><summary>{ring_svg}<div class="gzl">{label} <span class="gxi">ⓘ</span></div>'
            f'</summary><div class="gxp"><b>{label}</b>{why}<div class="gxc">Tap again to close</div></div></details>')


def money(ev):
    return f"&#36;{abs(ev):.2f}"  # &#36; = $, so Streamlit doesn't read it as math


def who_of(r):
    """(name, short name, the bet in words, is a player) for the card a gauge sits on."""
    r = r if isinstance(r, dict) else {}
    name = ui_guard.text(r.get("selection") or r.get("player/team")) or "This pick"
    player = r.get("market") not in TEAM_MARKETS
    short = name.split()[-1] if player and " " in name else name
    mk = ui_guard.text(r.get("market"))
    if player:
        pk = ui_guard.text(r.get("pick"))
        bet = (f"{name} {mk}" if pk.startswith("Yes") else f"{name} no {mk}" if pk.startswith("No")
               else f"{name} {pk} {mk}").strip()
    elif core.base_market(mk) == "Moneyline":
        bet = f"{r.get('pick', name)} to win"
    else:
        bet = f"{r.get('pick', '')} ({mk})".strip()
    return name, short, bet, player


def factor_why(lab, r):
    """Plain-words meaning of each factor gauge, about this card's player and bet."""
    name, short, bet, player = who_of(r)
    r = ui_guard.render_row(r) or {"prob": 0.0, "ev": 0.0, "best odds": "",
                                   "book": "", "price": None}
    p, ev, odds = r["prob"], r["ev"], r["best odds"]
    try:
        imp = implied(r["price"]) * 100
    except Exception:
        imp = None
    if lab in ("Edge vs fair", "Edge vs ask"):
        k = ui_panels.kalshi_quote(r)
        if k:
            action = (k.get("action") or "YES").upper()
            cents = k["ask_cents"]
            depth_n = ui_guard.finite(k.get("depth"), None)
            depth = ("unknown" if depth_n is None
                     else f"{int(depth_n):,} contracts")
            thin = " The book is thin, so the stake is capped." if k.get("thin") else ""
            return (f"<p>Buy <b>{action}</b> on Kalshi at <b>{cents}¢</b>, which is a <b>{cents}%</b> "
                    f"implied chance before the fee. The model has this at <b>{p:.0f}%</b>.</p>"
                    f"<p><b>{ev:+.1f}%</b> is the edge after the fee, against that ask. "
                    f"Contracts available at this price: {depth}.{thin}</p>")
        pays = f" pays like a <b>{imp:.0f}%</b> chance" if imp is not None else ""
        verdict = ("That's a real edge: the book is paying more than this bet is worth." if ev >= 2.5 else
                   "Slightly positive, but under the +2.5% needed to call it a play." if ev > 0 else
                   "No edge: the price is about what this bet is worth." if abs(ev) < 0.05 else
                   f"Negative: the book is paying less than {bet} is worth, so it loses money over time.")
        return (f"<p>For <b>{bet}</b>, the best price is <b>{odds}</b> at {r['book']}, which{pays}. "
                f"The fair chance of it hitting is <b>{p:.0f}%</b>.</p>"
                f"<p><b>{ev:+.1f}%</b> means that if you bet {bet} at {odds} over and over, you'd "
                f"{'win' if ev >= 0 else 'lose'} about <b>{money(ev)} per &#36;100</b> on average. {verdict}</p>"
                f"<p class=gxs>The gauge sits at the middle with no edge; each 1% moves it 5 points.</p>")
    if lab == "Book agreement":
        sp = r.get("spread_pp", 0) or 0
        verdict = ("They're close, so the " + f"{p:.0f}% is solid." if sp < 3 else
                   f"That's a wide gap: some books see {bet} very differently, so the {p:.0f}% is less trustworthy.")
        return (f"<p>The books' fair chances for <b>{bet}</b> are <b>{sp:.1f} points</b> apart "
                f"(<b>{r['agreement']}</b>). {verdict}</p>")
    if lab == "Contracts available":
        k = ui_panels.kalshi_quote(r) or {}
        depth = "unknown" if k.get("depth") is None else f"{int(k['depth']):,} contracts"
        if k.get("thin"):
            return (f"<p>Only <b>{depth}</b> are offered at this ask. That's a thin Kalshi book, "
                    f"so the stake takes at most a quarter of it.</p>")
        return f"<p><b>{depth}</b> are resting at this ask. That's enough size to take the price shown.</p>"
    if lab == "Books offering it":
        return (f"<p><b>{r['books']}</b> books are offering <b>{bet}</b>. "
                + ("That's plenty, so the fair chance is built from a lot of prices and is reliable."
                   if r["books"] >= 5 else
                   "That's thin, so the fair chance rests on only a few prices; treat it with some caution.")
                + "</p><p class=gxs>The gauge fills 10 points per book.</p>")
    if lab == "Recent form":
        n = r.get("recent_n") or 0
        if not n:
            return ""
        hits = round((r.get("recent_rate") or 0) * n)
        subj = f"{short}'s" if player else f"the {name}'"
        agree = ("Both are high, so recent form backs this bet." if hits / n >= .6 and p >= 55 else
                 f"That's below the {p:.0f}% fair chance, so recent form is a caution." if hits / n * 100 < p - 10 else
                 f"That's in line with the {p:.0f}% fair chance.")
        return (f"<p>{bet} would have hit in <b>{hits} of {subj} last {n}</b> games ({hits / n:.0%}). {agree}</p>")
    if lab == "Line movement":
        mv = r.get("move_pp", 0) or 0
        if not mv:
            return (f"<p>The fair chance for <b>{bet}</b> hasn't really moved since the line opened. "
                    f"No sign of sharp money either way.</p>")
        return (f"<p>The fair chance for <b>{bet}</b> has moved <b>{mv:+.0f} points</b> "
                f"{'toward' if mv > 0 else 'against'} it since the line opened. "
                + ("Money is coming in on this side, which usually means sharp bettors agree."
                   if mv > 0 else "The market is backing the other side, which is a warning.") + "</p>")
    if lab == "Risk check":
        risks = [x for x in (r.get("alerts") or "").split(" · ") if x and "disagree" not in x]
        lst = "".join(f"<li>{x}</li>" for x in risks)
        return (f"<p>Looks for things that could sink <b>{bet}</b> that the odds don't show yet: injuries, "
                f"lineup news, stale prices, the market moving the other way.</p>"
                + (f"<p>Flags on this bet:</p><ul>{lst}</ul>" if risks else f"<p><b>No flags</b> for {short}.</p>")
                + "<p class=gxs>Each flag takes about a third off the gauge.</p>")
    return ""


def bars_html(r):
    cells = "".join(tap_gauge(ring(val, txt, size=86), lab, factor_why(lab, r))
                    for lab, val, txt in factors(r) if lab != "Hit chance")
    return f'<div class="gz">{cells}</div>'


def history_chart(r):
    """Bar chart of the real results behind a pick: each of the last 10 games (oldest → newest),
    a dashed line at the betting line, green where the pick would have won."""
    if not r.get("recent_games"):
        return ""
    team = r["market"] in TEAM_MARKETS
    line = (-(r["point"] or 0) if core.base_market(r["market"]) in ("Moneyline", "Spread") else r["point"])
    out = []
    for name, games in r["recent_games"]:
        games = list(reversed(games))  # oldest on the left
        if not games:
            continue
        vals = [v for _, v in games]
        lo, hi = min(vals + [line, 0]), max(vals + [line, 0])
        base = 0.0
        mn, mx = min(vals + [line]), max(vals + [line])
        if not team and mn > 0.4 * mx:  # e.g. 250-295 yards: zoom in so differences show
            base = lo = max(0.0, mn - 0.6 * (mx - mn) - 1)
        hi += (hi - lo) * .18 or 1
        W, H_, top, bot = 320, 124, 14, 26
        y = lambda v: top + (hi - v) / (hi - lo) * (H_ - top - bot)
        bw = (W - 8) / len(games)
        hits = 0
        bars = []
        for i, (opp, v) in enumerate(games):
            win = v > line if r["side"] != "Under" else v < line
            hits += win
            x = 4 + i * bw + bw * .14
            y0, y1 = sorted((y(base), y(v)))
            col = "#22c55e" if win else "#ef4444"
            lab = f"{v:+.0f}" if team and core.base_market(r["market"]) in ("Moneyline", "Spread") else f"{v:g}"
            bars.append(
                f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw * .72:.1f}" height="{max(y1 - y0, 1.5):.1f}" rx="2" fill="{col}" opacity=".9"/>'
                f'<text x="{x + bw * .36:.1f}" y="{(y(v) - 3) if v >= 0 else (y(v) + 9):.1f}" font-size="8" text-anchor="middle" fill="#e2e8f0">{lab}</text>'
                f'<text x="{x + bw * .36:.1f}" y="{H_ - 8}" font-size="6.5" text-anchor="middle" fill="#94a3b8">{opp}</text>')
        what = {"Moneyline": "Final margin (win if above 0)",
                "Spread": f"Final margin (covers {r['pick'].split()[-1]} if above the line)",
                "Game Total": f"{name}: total points in each game",
                "Team Total": f"{name} in each game"}.get(core.base_market(r["market"]), f"{r['market']} in each game")
        out.append(H(f"""
        <div class="hist"><div class="hist-t">{what} · last {len(games)} · <b style="color:{level_color(hits / len(games) * 100)}">
        {hits}/{len(games)} would have hit</b> · <span style="color:#fbbf24">- - {"margin needed: above " if core.base_market(r["market"]) in ("Moneyline", "Spread") else "line "}{line:g}</span></div>
        <svg viewBox="0 0 {W} {H_}" width="100%" style="max-width:560px;display:block">
          <line x1="0" x2="{W}" y1="{y(base):.1f}" y2="{y(base):.1f}" stroke="rgba(148,163,184,.25)" stroke-width="1"/>
          {''.join(bars)}
          <line x1="0" x2="{W}" y1="{y(line):.1f}" y2="{y(line):.1f}" stroke="#fbbf24" stroke-width="1.3" stroke-dasharray="4 3"/>
        </svg><div class="hist-n">older ← → newest · source: ESPN</div></div>"""))
    return "".join(out)


def fmt_line(x, market):
    if x is None:
        return ""
    return f"{x:+g}" if core.base_market(market) == "Spread" else f"{x:g}"


def books_html(r):
    lines = [b for b in r.get("book_lines", []) if str(b.get("book", "")).lower() != "kalshi"]
    if ui_panels.kalshi_quote(r):
        if not lines:
            return ""
        rows = "".join(
            f'<div class="bk"><span>{b["book"]}{" ⭐" if b["sharp"] else ""}</span>'
            f'<span>{r["side"] if core.base_market(r["market"]) not in ("Moneyline", "Spread") else ""} {fmt_line(b["line"], r["market"])}'
            f'{" (converted)" if b["converted"] else ""}</span>'
            f'<b>{fmt_odds(b["price"])}</b><span>fair {b["fair"]:.0f}%</span></div>'
            for b in lines)
        return (f'<details class="bks"><summary>Sportsbook prices ({len(lines)})</summary>'
                f'{rows}<div class="hist-n">American odds. Justin\'s price is the Kalshi ask above.</div></details>')
    rows = "".join(
        f'<div class="bk"><span>{b["book"]}{" ⭐" if b["sharp"] else ""}</span>'
        f'<span>{r["side"] if core.base_market(r["market"]) not in ("Moneyline", "Spread") else ""} {fmt_line(b["line"], r["market"])}'
        f'{" (converted)" if b["converted"] else ""}</span>'
        f'<b>{fmt_odds(b["price"])}</b><span>fair {b["fair"]:.0f}%</span></div>'
        for b in r.get("book_lines", []))
    return (f'<details class="bks"><summary>See every book\'s price ({len(r.get("book_lines", []))})</summary>'
            f'{rows}<div class="hist-n">⭐ = sharp book, counts extra · "converted" = book uses a '
            f'different line, adjusted to this one · fair = that book\'s chance with its cut removed</div></details>')



def why_html(r, nested=True):
    """Why this pick: 3 plain reasons + 1 risk (experience.why_pick).
    nested=False drops its own fold, for a section that is already behind a tap."""
    try:
        w = experience.why_pick(r)
    except Exception:
        return ""
    items = "".join(f"<li>{_esc(x)}</li>" for x in w["reasons"])
    body = f'<ul>{items}</ul><div class="gw"><b>⚠️ Risk:</b> {_esc(w["risk"])}</div>'
    try:
        evidence = experience.evidence_snapshot(r)
        evidence_rows = "".join(
            f'<div class="gw"><b>{_esc(x["label"])}:</b> {_esc(x["detail"])}</div>'
            for x in evidence["items"])
        evidence_limits = "".join(
            f'<div class="gw">ⓘ {_esc(x)}</div>' for x in evidence["limitations"])
        if evidence_rows or evidence_limits:
            body += (f'<div class="more-sec"><div class="more-h">Evidence behind this estimate</div>'
                     f'{evidence_rows}{evidence_limits}'
                     '<div class="hist-n">Evidence coverage is not a confidence score. '
                     'Recent results are descriptive, and books may not be independent.</div></div>')
    except Exception:
        pass
    if not nested:
        return f'<div class="more-sec"><div class="more-h">Why this pick</div>{body}</div>'
    return f'<details class="bks why"><summary>Why this pick</summary>{body}</details>'


_SKIP_REASON = ("model gives", "model:", "price is", "price:", "kalshi ask", "model floor", "risk:",
                "lineup:", "data freshness", "it cleared", "recent form and", "the price hasn't")


def kind_record_cached():
    """Track record per kind of highlighted bet (experience.kind_record), from
    the graded picks; empty off-line or in the demo."""
    if not SB_ON or DEMO:
        return {}
    try:
        return experience.kind_record(core.tier_picks())
    except Exception:
        return {}


def suggested_stake(r):
    """(dollars, which cap clipped it, Kelly % of bankroll) for one bet, or
    (None, None, None) without a Kelly size. The card and the save form both
    read this one number."""
    pct = ui_guard.finite(r.get("units"), None)
    if not pct:
        return None, None, None
    usd, capped = bankroll.stake_for_kelly(pct, bankroll_cfg(),
                                           bankroll.exposure(open_exposure_items())["total"])
    return usd, capped, pct


def top_reason(r):
    """The one line that stays on a card. A play or high-% bet gets the first
    reason the ring, odds and edge line don't already say (form, matchup, line
    move), plus how bets of its kind have done this season; anything else
    gets the main thing holding it back."""
    # The bottom line first: what to do with this bet and the one reason why.
    v = ui_panels.effective_verdict(r)
    try:
        _usd = suggested_stake(r)[0] if v == "PLAY" else None
    except Exception:
        _usd = None
    try:
        line = experience.bottom_line(r, _usd)
    except Exception:
        line = ""
    cls = {"PLAY": "bl-play", "HIGH": "bl-high", "PENDING": "bl-wait"}.get(v, "bl-skip")
    out = f'<div class="tk-why tk-bl {cls}">{_esc(line)}</div>' if line else ""
    if v not in ("PLAY", "HIGH"):
        return out
    try:
        kl = experience.kind_line(kind_record_cached(), r)
    except Exception:
        kl = ""
    if kl:
        out += f'<div class="tk-why tk-kind">{_esc(kl)}</div>'
    return out


def line_shop_html(r):
    """Best price across books + your-book-worse warning."""
    try:
        shop = experience.line_shop(r, your_book=ui_prefs().get("your_book"))
    except Exception:
        return ""
    if not shop["rows"]:
        return ""
    warn = f'<div class="gw">{_esc(shop["warning"])}</div>' if shop["warning"] else ""
    return warn


def tonight_10s(rows, games):
    """Tonight in 10 seconds, under the cards: one status strip (next game,
    exposure) with the safest/biggest-edge grid folded into an expander. The
    best PLAY is the ticket at the top of the page. PLAY/HIGH counts live
    in tonight_digest's strip only -- they used to print in both places."""
    try:
        cfg = bankroll_cfg()
        exp_total = bankroll.exposure(open_exposure_items())["total"] if SB_ON else 0.0
        snap = experience.tonight_snapshot(rows, games=games, exposure_total=exp_total,
                                           bankroll=cfg["bankroll"])
    except Exception:
        return
    def cell(title, r, sub=""):
        if not r:
            return f'<div class="ten-c"><small>{title}</small><b>—</b><span>none yet</span></div>'
        prob = r.get("prob")
        prob_s = f"{prob:.0f}% to hit" if isinstance(prob, (int, float)) else ""
        odds = r.get("best odds") or ""
        detail = " · ".join(x for x in (prob_s, odds, sub) if x)
        return (f'<div class="ten-c"><small>{title}</small>'
                f'<b>{_esc(experience.pick_label(r))}</b><span>{_esc(detail)}</span></div>')
    nxt = snap["next_game"]
    nxt_s = ""
    if nxt:
        nxt_s = (f"{nxt.get('away_team', '')} @ {nxt.get('home_team', '')} · "
                 f"{local_time(nxt.get('commence_time') or nxt.get('commence'))}")
    exp_s = f"${snap['exposure']:,.0f} open"
    if snap["exposure_pct"] is not None:
        exp_s += f" ({snap['exposure_pct']:.0f}% of bankroll)"
    edge_r = snap["biggest_edge"]
    edge_sub = ""
    if edge_r is not None:
        e = edge_r.get("edge_pp", edge_r.get("ev"))
        edge_sub = (f"{e:+.1f} pts {'over the books' if edge_r.get('edge_kind') == 'model' else 'edge'}"
                    if isinstance(e, (int, float)) else "")
    strip_bits = []
    if snap["exposure"]:
        strip_bits.append(f'<span class="ss-dim">{_esc(exp_s)}</span>')
    if strip_bits:
        st.markdown(H(f'<div class="status-strip">{"".join(strip_bits)}</div>'),
                    unsafe_allow_html=True)
    with st.expander("Safest bet, biggest edge and next game", expanded=False):
        st.markdown(H(
            '<section class="ten"><div class="ten-g">'
            + cell("Best PLAY", snap["best_play"])
            + cell("Safest", snap["safest"])
            + cell("Biggest edge", edge_r, edge_sub)
            + f'<div class="ten-c"><small>Next game</small><b>{_esc(nxt_s or "—")}</b>'
              f'<span>{_esc(exp_s)}</span></div>'
            + "</div></section>"), unsafe_allow_html=True)


def read_strip(r):
    """Vantic-style read: tier + stake, 1-10 conviction, edge, EV per unit, what the bet is worth."""
    if r.get("conviction") is None:
        return ""
    v = ui_panels.effective_verdict(r)
    lean = core.lean_word(r["conviction"], v)
    c = r["conviction"]
    col = LEAN_COL.get(lean, "#64748b")
    dots = "".join(f'<i style="background:{col if i < c else "rgba(255,255,255,.14)"}"></i>' for i in range(10))
    # The three numbers the bet comes down to, side by side (the card already
    # shows the edge and EV, so they aren't repeated here).
    app_p = experience._prob_pct(r)
    books = ui_panels.books_pct(r)
    need = experience._needs_pct(r)
    bits = []
    for lab, val, col in (("App", app_p, "#2FD17C" if (app_p or 0) >= (need or 101) else "#F3F5F8"),
                          ("Books", books, "#F3F5F8"), ("Price needs", need, "#FFC93C")):
        if val is not None:
            bits.append(f'{lab} <b style="color:{col}">{val:.0f}%</b>')
    stake = r.get("units")
    stake = f" · {stake:g}% stake" if stake and v == "PLAY" else ""
    lean_cls = " lean-pass" if lean == "Pass" else ""
    return (f'<div class="vr"><div class="vr-top"><span class="vr-l{lean_cls}" style="color:{col}">{lean}{stake}</span>'
            f'<span class="vr-c">Conviction <b>{c}</b>/10</span></div><div class="vr-d">{dots}</div>'
            f'<div class="vr-b">{" · ".join(bits)}</div></div>')


def verdict_pill(r):
    v = ui_panels.effective_verdict(r)
    if v not in VERDICT:
        return ""
    lab, col = VERDICT[v]
    cls = v.lower()
    if r.get("_pick_of_night") and v not in ("PLAY", "OUT"):
        lab, col, cls = "🎯 PICK · not a play", "#0ea5e9", "pick"
    units = f" · {r['units']:g}% stake" if v == "PLAY" and r.get("units") else ""
    return f'<span class="vd vd-{cls}" style="background:{col}">{lab}{units}</span>'


ICON_FALLBACK = {"fail": "❌", "pending": "⏳"}
CHIP_ROOM = 6   # named not-passed chips on a compact card before the rest fold into "+N more"


def gates_html(r, detail=True):
    """The 5 gates as chips, plus the reason behind each one and the devil's-advocate list."""
    if "gates" not in r:
        if detail:
            return ui_panels.checks_html(r)
        bad = "".join(f'<span class="pill p-warn">{ICON_FALLBACK.get(c.get("status"), "⚠️")} '
                      f'{_esc(c.get("label"))}</span>'
                      for c in (r.get("profile_checks") or [])
                      if c.get("status") in ("fail", "pending"))
        return bad
    gates = (ui_guard.render_row(r) or {}).get("gates") or {}
    chips = "".join(
        f'<span class="gt g-{gates.get(g, ("na", ""))[0]}">'
        f'{GATE_ICON.get(gates.get(g, ("na", ""))[0], "➖")} {g}</span>'
        for g in GATES)
    if not detail and isinstance(r.get("_close"), dict):
        return ""  # Close shots lists every missed check under the card, with what it needs
    if not detail:
        # One line on a phone: the passes collapse to a count, and only the
        # gates that did not pass are named.
        st_ = {g: gates.get(g, ("na", ""))[0] for g in GATES}
        passed = sum(1 for g in GATES if st_[g] == "pass")
        not_ok = [g for g in GATES if st_[g] != "pass"]
        chips = (f'<span class="gt g-pass">✅ {len(GATES)} gates</span>' if not not_ok else
                 (f'<span class="gt g-pass">✅ {passed} of {len(GATES)}</span>' if passed else "")
                 + "".join(f'<span class="gt g-{st_[g]}">{GATE_ICON.get(st_[g], "➖")} {g}</span>'
                           for g in not_ok))
        # Compact: chips only, but failed/pending profile checks stay
        # visible — compact must never hide why a bet is not a play.
        # Profile checks that failed sit on the same line as the gates, so a
        # "No bet" card shows its reason right beside "✅ 5 gates".
        named = {g.lower() for g in not_ok}
        prof = [c for c in (r.get("profile_checks") or [])
                if isinstance(c, dict) and c.get("status") in ("fail", "pending")
                and not c.get("demoted") and str(c.get("label") or "").lower() not in named]
        # A dozen red chips took four rows of a phone card. Name the first few (failed before
        # pending); the rest count into one chip, and "Why this bet" lists them all.
        prof.sort(key=lambda c: c.get("status") != "fail")
        room = max(0, CHIP_ROOM - len(not_ok))
        bad = "".join(f'<span class="gt g-{c.get("status")} g-prof">{ICON_FALLBACK.get(c.get("status"), "⚠️")} '
                      f'{_esc(c.get("label"))}</span>' for c in prof[:room])
        if len(prof) > room:
            bad += f'<span class="gt g-more">+{len(prof) - room} more</span>'
        return f'<div class="gates">{chips}{bad}</div>'
    why = "".join(
        f'<div class="gw"><b>{GATE_ICON.get(gates.get(g, ("na", ""))[0], "➖")} {g}</b> '
        f'{_esc(gates.get(g, ("na", ""))[1])}</div>' for g in GATES)
    risks = "".join(f"<li>{_esc(x)}</li>" for x in r.get("risks", [])
                    if isinstance(x, str))
    risks = f'<div class="gw"><b>😈 Devil\'s advocate</b><ul>{risks}</ul></div>' if risks else ""
    return (f'<div class="gates">{chips}</div><details class="bks"><summary>Why — every check</summary>'
            f'{why}{risks}</details>' + ui_panels.checks_html(r))


def gates_why_html(r):
    """Every check's reason and the devil's-advocate list, without the chips
    (the card already shows them): the full card's More section."""
    if "gates" not in r:
        return ui_panels.checks_html(r)
    gates = (ui_guard.render_row(r) or {}).get("gates") or {}
    why = "".join(
        f'<div class="gw"><b>{GATE_ICON.get(gates.get(g, ("na", ""))[0], "➖")} {g}</b> '
        f'{_esc(gates.get(g, ("na", ""))[1])}</div>' for g in GATES)
    risks = "".join(f"<li>{_esc(x)}</li>" for x in r.get("risks", [])
                    if isinstance(x, str))
    risks = f'<div class="gw"><b>😈 Devil\'s advocate</b><ul>{risks}</ul></div>' if risks else ""
    return f'<div class="more-sec"><div class="more-h">Every check</div>{why}{risks}</div>' + ui_panels.checks_html(r)


def gate_board_html(r):
    """Tappable 5-gate grid. The open panel is that gate's stored reason,
    plus the numbers that gate already computed. One radio group per card
    so a tap selects a gate and a second tap closes it."""
    r = ui_guard.render_row(r) or {}
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else None
    if not gates:
        return ""
    try:
        raw_id = str(pk(r))
    except Exception:
        raw_id = "|".join(str(r.get(k) or "") for k in
                          ("event_id", "market", "selection", "side", "point", "pick"))
    gid = f"{zlib.crc32(raw_id.encode()) & 0xFFFFFFFF:x}"
    inputs, tiles, panels = [], [], []
    n_pass = 0
    for name in GATES:
        status, lines = ui_panels.gate_explain(r, name)
        if status == "pass":
            n_pass += 1
        word = ui_panels.GATE_STATUS.get(status, "NO DATA")
        slug = name.lower()
        fid = f"g5-{gid}-{slug}"
        inputs.append(
            f'<input class="g5-in g5-pick-{slug}" type="radio" name="g5-{gid}" id="{fid}">')
        tiles.append(
            f'<label class="g5-tile g5-lab-{slug} g5-{status}" for="{fid}">'
            f'<b>{_esc(name)}</b><span>{word}</span></label>')
        body = "".join(f"<p>{_esc(line)}</p>" for line in lines)
        panels.append(
            f'<div class="g5-why g5-panel-{slug}"><div class="g5-why-h">{_esc(name)}'
            f' · <span>{word}</span></div>{body}</div>')
    # Failed profile checks stay visible: compact cards used to name them
    # beside the gates, and the grid must not hide why a bet is not a play.
    prof = [c for c in (r.get("profile_checks") or [])
            if isinstance(c, dict) and c.get("status") in ("fail", "pending")
            and not c.get("demoted")]
    prof.sort(key=lambda c: c.get("status") != "fail")
    chips = "".join(
        f'<span class="gt g-{c.get("status")} g-prof">{ICON_FALLBACK.get(c.get("status"), "⚠️")} '
        f'{_esc(c.get("label"))}</span>' for c in prof[:CHIP_ROOM])
    if len(prof) > CHIP_ROOM:
        chips += f'<span class="gt g-more">+{len(prof) - CHIP_ROOM} more</span>'
    chip_row = f'<div class="gates">{chips}</div>' if chips else ""
    verdict = ui_panels.effective_verdict(r) or "NO"
    return (
        f'<section class="g5"><div class="g5-h">5-GATE VERDICT</div>'
        f'<div class="g5-grid">{"".join(inputs)}{"".join(tiles)}{"".join(panels)}</div>'
        f'<div class="g5-foot">{n_pass} of 5 passing. Tap a gate to see why. '
        f'The engine verdict stays {verdict}.</div>{chip_row}</section>')


def dots_html(marks):
    """Last-10 results as dots, oldest → newest: green = this side would have hit."""
    if not marks:
        return ""
    return '<span class="dots">' + "".join(
        f'<i class="{"h" if m else "m"}"></i>' for m in marks) + "</span>"


def initials(name):
    """'Jayson Tatum' -> 'JT'; 'Shai Gilgeous-Alexander' -> 'SG'. Up to two letters."""
    words = [w for w in re.split(r"[\s\-]+", str(name or "")) if w and w[0].isalpha()]
    words = [w for w in words if w.rstrip(".").lower() not in ("jr", "sr", "ii", "iii", "iv")]
    return "".join(w[0].upper() for w in words[:2])


def img(src, cls, name=None):
    """Picture as a background, so a missing headshot/logo just shows the placeholder circle.
    A headshot with a name shows the player's initials under the photo: when the photo is
    missing or fails to load, the circle reads "JT" instead of sitting empty."""
    if name and "hs" in cls.split():
        ini = _esc(initials(name))
        pic = f'<i class="pic" style="background-image:url(\'{src}\')"></i>' if src else ""
        return f'<span class="im {cls} ini">{f"<b>{ini}</b>" if ini else ""}{pic}</span>'
    return f'<span class="im {cls}" style="background-image:url(\'{src}\')"></span>' if src else ""


def local_time(iso):
    try:
        return ts(iso).astimezone(LOCAL_TZ).strftime("%-I:%M %p")
    except Exception:
        return str(iso)


def extra_lines(r):
    """Projection, teammates-out splits and defense-vs-position, in plain words."""
    r = ui_guard.render_row(r) or {}
    f = r.get("form") or {}
    out = []
    proj, point = ui_guard.finite(r.get("proj"), None), ui_guard.finite(r.get("point"), None)
    if proj is not None and r.get("market") not in TEAM_MARKETS and point is not None:
        diff = proj - point
        out.append(f"📐 Market projects <b>{proj:g}</b> ({diff:+.1f} vs line)")
    for w in f.get("without", []) if isinstance(f.get("without"), (list, tuple)) else []:
        if not isinstance(w, dict) or ui_guard.finite(w.get("avg"), None) is None:
            continue
        tag = "is out" if w.get("kind") == "out" else "is questionable"
        out.append(f"👥 {_esc(w.get('name'))} {tag} — without him: hit {w.get('hits')} of {w.get('n')}, averaged {float(w['avg']):.1f} per game")
    if f.get("defense"):
        out.append(f"🛡️ {f.get('opp', 'Opponent')}: {f['defense']}")
    m = r.get("model") if isinstance(r.get("model"), dict) else None
    for c in (m or {}).get("checks", []) if isinstance((m or {}).get("checks"), (list, tuple)) else []:
        if not isinstance(c, dict):
            continue
        icons = {"env": "🎯", "volume": "📦", "rest": "🧳", "defout": "🚑", "return": "🩹", "mateback": "👥",
                 "luck": "🎲", "nhlrole": "🏒", "targets": "📡"}
        if c.get("key") in icons:
            icon = icons[c["key"]]
            out.append(f"{icon} {c['label']}: {c['detail']}")
    if m and r.get("market") not in TEAM_MARKETS \
            and ui_guard.finite(m.get("prob"), None) is not None \
            and ui_guard.finite(m.get("proj"), None) is not None:
        try:
            be = implied(r["price"]) * 100
        except Exception:
            be = 50.0
        word = "agrees" if float(m["prob"]) >= be else "disagrees"
        out.append(f"🧮 Stats model <b>{float(m['prob']):.0f}%</b> (projects {float(m['proj']):g}, "
                   f"{ui_guard.text(m.get('confidence')).lower() or 'unknown'} confidence) — {word}")
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else None
    if sm and ui_guard.finite(sm.get("prob"), None) is not None:
        med_n = ui_guard.finite(sm.get("median"), None)
        med = f", median {med_n:g}" if med_n is not None else ""
        src = ("full-roster sim with tonight's lineups, calibrated" if sm.get("src") == "full rosters"
               else f"from the {ui_guard.text(sm.get('src')) or 'simulation'}")
        runs = int(ui_guard.clamp(sm.get("runs"), 0, 10 ** 9, 0))
        out.append(f"🎲 Game simulation: hits in <b>{float(sm['prob']):.0f}%</b> of {runs:,} runs{med} ({src})")
    pace = ui_guard.finite(f.get("pace"), None)
    if pace:
        pc = (pace - 1) * 100
        if abs(pc) >= 2:
            out.append(f"⏱️ Total is {abs(pc):.0f}% {'higher' if pc > 0 else 'lower'} than these teams' average game")
    pm = ui_guard.finite(r.get("prob_market"), None)
    if pm is not None:
        out.append(f"🎯 Calibrated from {pm:.0f}% using your track record")
    return out


def fit(text, mid, long):
    """Size class so long names and picks shrink instead of spilling out of the card."""
    n = len(text)
    return "fit-s" if n > long else "fit-m" if n > mid else ""


def streak_pill(r):
    m = r.get("l10_marks") or []
    if len(m) >= 5 and all(m[-5:]):
        run = next((i for i, x in enumerate(reversed(m)) if not x), len(m))
        return f'<span class="pill p-hot">🔥 {run} straight</span>'
    if len(m) >= 10 and sum(m[-10:]) >= 8:
        return f'<span class="pill p-hot">Hot: hit {sum(m[-10:])} of last 10</span>'
    return ""


def stat_strip(r):
    """Research-app strip: white tiles (odds, implied, projection, difference) and hit-rate chips
    (L5 / L10 / season / head-to-head) outlined green when they clear the price's break-even, red when not."""
    try:
        be = implied(r["price"]) * 100 if r.get("price") is not None else 50.0
    except Exception:
        be = 50.0
    m = r.get("model") or {}
    proj = r.get("proj") if r.get("proj") is not None else m.get("proj")
    k = ui_panels.kalshi_quote(r)
    if k:
        action = (k.get("action") or "YES").upper()
        tiles = [("Ask", f"{action} {int(k['ask_cents'])}¢", "")]
        tiles.append(("Implied", f"{int(k['ask_cents'])}%", ""))
        be = float(k["ask_cents"])
    else:
        tiles = [("Odds", f"{r.get('best odds', '')}", "")]
        tiles.append(("Implied", f"{be:.1f}%", ""))
    if proj is not None and r.get("point") is not None and r["market"] not in TEAM_MARKETS:
        d = float(proj) - float(r["point"])
        good = d > 0 if r.get("side") != "Under" else d < 0
        tiles.append(("Projection", f"{float(proj):g}", ""))
        tiles.append(("Difference", f'<i class="ar">{"▲" if d > 0 else "▼"}</i>{d:+.1f}', "up" if good else "dn"))
    else:
        tiles.append(("AI chance", f"{r['prob']:.1f}%", "up" if r["prob"] >= be else "dn"))
        e = r.get("edge_pp")
        tiles.append(("vs books" if r.get("edge_kind") == "model" else "Edge",
                      f"{e:+.1f}" if e is not None else "–", "up" if (e or 0) > 0 else "dn" if e else ""))
    tiles_html = "".join(f'<div class="pt"><span>{lab}</span><b class="{cls}">{val}</b></div>' for lab, val, cls in tiles)

    r = ui_guard.render_row(r) or {"prob": 0.0, "market": "Bet"}
    f = r.get("form") or {}
    marks = r.get("l10_marks") or []
    chips = []
    if len(marks) >= 5:
        chips.append(("Last 5", sum(marks[-5:]) / 5 * 100, f"{sum(marks[-5:])}/5"))
    if f.get("l10"):
        chips.append(("Last 10", f["l10"][0] * 100, f"{f['l10'][1]}/{f['l10'][2]}"))
    elif r.get("recent_n"):
        n = r["recent_n"]
        chips.append((f"Last {n}", r["recent_rate"] * 100, f"{round(r['recent_rate'] * n)}/{n}"))
    if f.get("season") and f["season"][2]:
        chips.append(("Season", f["season"][0] * 100, f"{f['season'][1]}/{f['season'][2]}"))
    if f.get("h2h") and f["h2h"][2]:
        chips.append(("Vs opponent", f["h2h"][0] * 100, f"{f['h2h'][1]}/{f['h2h'][2]}"))
    elif f.get("venue") and f["venue"][2]:
        chips.append((f.get("venue_lbl", "Venue"), f["venue"][0] * 100, f"{f['venue'][1]}/{f['venue'][2]}"))
    chips_html = "".join(f'<div class="hc {"g" if v >= be else "r"}">{lab}: {v:.0f}%<small>{n}</small></div>'
                         for lab, v, n in chips[:4])
    cols = f' style="grid-template-columns:repeat({len(chips[:4])},minmax(0,1fr))"' if chips else ""
    return f'<div class="ps">{tiles_html}</div>' + (f'<div class="hr"{cols}>{chips_html}</div>' if chips else "")


def team_vars(r):
    """CSS variables for a row's team color from ESPN, lifted a little when it's too dark to glow."""
    c = str(r.get("color") or "").lstrip("#")
    if len(c) != 6:
        return ""
    try:
        rgb = [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return ""
    lift = max(0, 110 - max(rgb))
    r_, g_, b_ = (min(255, v + lift) for v in rgb)
    return f"--tc:rgb({r_},{g_},{b_});--tcg:rgba({r_},{g_},{b_},.38);"



def _esc(x):
    return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def profit_chart_html(points, width=600, height=150):
    """Running profit as a glowing line, green above zero and red below. points: [(label, profit)] oldest first."""
    clean = []
    for item in points or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            v = ui_guard.finite(item[1], None)
            if v is not None:
                clean.append(v)
    if len(clean) < 2:
        return ""
    run, total = [], 0.0
    for p in clean:
        total += p
        run.append(total)
    lo, hi = min(0.0, min(run)), max(0.0, max(run))
    span = (hi - lo) or 1.0
    pad = 10
    xs = [pad + i * (width - 2 * pad) / (len(run) - 1) for i in range(len(run))]
    y = lambda v: pad + (hi - v) * (height - 2 * pad) / span
    line = " ".join(f"{x:.1f},{y(v):.1f}" for x, v in zip(xs, run))
    area = f"{xs[0]:.1f},{y(0):.1f} {line} {xs[-1]:.1f},{y(0):.1f}"
    col = "#2FD17C" if total >= 0 else "#FF5A5F"
    GAUGE_N[0] += 1
    gid = f"pc{GAUGE_N[0]}"
    return H(f"""<div class="pch"><div class="pch-h"><span>Profit over time</span>
      <b style="color:{col}">{'+' if total >= 0 else '−'}&#36;{abs(total):,.2f}</b></div>
      <svg viewBox="0 0 {width} {height}" style="width:100%;height:auto;display:block">
      <defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="{col}" stop-opacity=".35"/><stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient></defs>
      <line x1="0" x2="{width}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="rgba(160,195,240,.25)" stroke-dasharray="4 4"/>
      <polygon points="{area}" fill="url(#{gid})"/>
      <polyline points="{line}" fill="none" stroke="{col}" stroke-width="2.5" stroke-linejoin="round"
        stroke-linecap="round" class="pch-l" pathLength="100" style="color:{col}"/>
      <circle cx="{xs[-1]:.1f}" cy="{y(run[-1]):.1f}" r="4.5" fill="{col}" class="pch-d"/></svg></div>""")


def streak_badge(results):
    """Hot or cold run from graded results, newest first: 'win' or 'loss'."""
    results = [x for x in (results or []) if x in ("win", "loss")]
    if not results:
        return ""
    first, n = results[0], 0
    for x in results:
        if x != first:
            break
        n += 1
    if n < 2:
        return ""
    if first == "win":
        return H(f'<div class="stk hot">🔥 Hot streak · {n} straight wins</div>')
    return H(f'<div class="stk cold">🧊 Cold streak · {n} straight losses</div>')


def win_burst(tix):
    """A one-time burst for each saved ticket that graded as a win in the last two days."""
    since = datetime.now(timezone.utc) - timedelta(days=2)
    fresh = []
    for t in ui_guard.dict_rows(tix):
        if t.get("result") != "win" or not t.get("graded_at"):
            continue
        try:
            if ts(t["graded_at"]) > since:
                fresh.append(t)
        except Exception:
            continue
    if not fresh:
        return
    raw = core.setting("celebrated_tickets")
    try:
        seen = set(json.loads(raw) if isinstance(raw, str) else (raw or []))
    except (TypeError, ValueError):
        seen = set()
    new = [t for t in fresh if str(t.get("id")) not in seen]
    if not new:
        return
    won = 0.0
    for t in new:
        stake = ui_guard.finite(t.get("stake"), None)
        try:
            if stake and t.get("price"):
                won += stake * (decimal(t["price"]) - 1)
        except Exception:
            continue
    sparks = "".join(f'<i style="--a:{a}deg;--d:{60 + (a * 7) % 50}px;--c:{c};animation-delay:{(a % 3) * 60}ms"></i>'
                     for a, c in zip(range(0, 360, 20), ["#2FD17C", "#D2FF3C", "#40AAFF", "#FF6A3D", "#B9A6FF", "#8CFFC4"] * 3))
    label = (f"+&#36;{won:,.2f}" if won else f"{len(new)} ticket{'s' if len(new) > 1 else ''} cashed")
    st.markdown(H(f'<div class="burst"><div class="bst">{sparks}</div><div class="bw">WINNER<span>{label}</span></div></div>'),
                unsafe_allow_html=True)
    try:
        core.save_setting("celebrated_tickets", json.dumps(sorted(seen | {str(t["id"]) for t in new})[-200:]))
    except Exception as _exc:
        core.log_fail("win burst", _exc)


def score_strip_html(info):
    """Compact live/final score pill for a card; '' pregame or unmatched,
    so the card renders exactly as it did without scores."""
    if not isinstance(info, dict) or not info.get("text"):
        return ""
    text = str(info["text"]).replace("🔴 ", "", 1)
    state = ui_guard.text(info.get("state"), 30) or "live"
    return f'<div><span class="lv lv-{_esc(state)}">{_esc(text)}</span></div>'


def scores_for_rows(rows):
    """{(sport, event_id): score info} for a slate of bet rows — one ESPN
    fetch per league (45s cache in core), never per card. Fail-soft."""
    by_sport = {}
    for r in ui_guard.dict_rows(rows):
        if r.get("sport") and r.get("event_id") and r.get("home") and r.get("away"):
            by_sport.setdefault(r["sport"], {})[r["event_id"]] = (
                r["event_id"], r["home"], r["away"], r.get("commence"))
    out = {}
    for sport, games in by_sport.items():
        try:
            for gid, info in core.live_scores(sport, list(games.values())).items():
                out[(sport, gid)] = info
        except Exception:
            pass  # scores are decoration; never break the cards
    return out


def scores_for_games(sport, games):
    """{game id: score info} for tonight's game list. Fail-soft."""
    try:
        return core.live_scores(sport, [(g["id"], g["home_team"], g["away_team"],
                                         g["commence_time"])
                                        for g in ui_guard.dict_rows(games)
                                        if g.get("id") and g.get("home_team")
                                        and g.get("away_team")
                                        and g.get("commence_time")])
    except Exception:
        return {}


@st.cache_data(ttl=600, show_spinner=False, max_entries=6)
def _bp_index(sport):
    """BettingPros' latest picks for this sport (last 30 hours), keyed to our markets.

    Display only: their number never enters our probability or verdict until
    scripts/bp_eval.py shows it helps on graded props."""
    if not core.SB_ON or not sport:
        return {}
    try:
        mmap = bettingpros.as_obj(core.setting(bettingpros.SETTING_MAP))
        if not mmap.get(sport):
            return {}
        since = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
        # Newest first and paged: one read stops at 1000 rows in no set order,
        # so cards could miss their note or show an older run's pick.
        rows = core._paged(bettingpros.TABLE, {
            "select": "sport,market_id,pkey,line,rec_side,prob,bet_rating,fetched_at",
            "sport": f"eq.{sport}", "fetched_at": f"gte.{since}",
            "order": "fetched_at.desc,market_id.asc,pkey.asc,line.asc"}, cap=10000) or []
        return bettingpros.lookup_index(rows, mmap)
    except Exception as exc:
        core.log_fail("app.bp_index", exc)
        return {}


def bp_note_html(r):
    note = bettingpros.card_note(
        {**r, "sport": r.get("sport") or st.session_state.get("sport")},
        _bp_index(r.get("sport") or st.session_state.get("sport")))
    return f'<div class="tk-bp">{_esc(note)}</div>' if note else ""


def card_title(r):
    """(big title, line under it). Players: name / "Points Over 27.5".
    Team bets lead with the team so the card says who you're backing:
    "Boston Celtics" / "to win" or "Spread -3.5". Totals keep the market
    as the title: "Game Total" / "Over 220.5"."""
    who, full, mkt = r.get("player/team") or "", r.get("pick") or "", r.get("market") or ""
    rest = full[len(who):].strip() if who and full.startswith(who) else full
    if mkt not in TEAM_MARKETS:
        return who, rest
    team = who if who and who.split(" ")[0] not in ("Over", "Under") else ""
    if not team:
        return mkt, full
    if mkt == "Moneyline":
        return team, "to win"
    if mkt.startswith("Moneyline"):
        return team, "to win " + mkt[len("Moneyline"):].strip(" ·()")
    return team, f"{mkt} {rest}".strip()


def short_game(r):
    """'GSW @ TOR' for the card header: full names ran past a phone's
    width and were cut off mid-team ('Golden State Warriors @ Toronto Ra...')."""
    game = str(r.get("game") or "")
    try:
        ab = core._team_abbr(r.get("sport")) or {}
    except Exception:
        ab = {}
    away, home = r.get("away"), r.get("home")
    if away in ab and home in ab:
        return f"{ab[away]} @ {ab[home]}"
    return game


def face_pill(r):
    """The verdict on a compact card: a word on its color, no emoji."""
    v = ui_panels.effective_verdict(r)
    word = {"PLAY": "Play", "HIGH": "High %", "PENDING": "Waiting on news", "OUT": "Out"}.get(v)
    if r.get("_pick_of_night") and v not in ("PLAY", "OUT"):
        word, v = "Pick, not a play", "pick"
    if not word:
        return ""
    stake = f", {r['units']:g}% stake" if v == "PLAY" and r.get("units") else ""
    return f'<span class="vd vd-{v.lower()}">{word}{stake}</span>'


def bottom_line_text(r):
    """The one-sentence read top_reason() leads with, as plain text."""
    try:
        return experience.bottom_line(r, suggested_stake(r)[0]) or ""
    except Exception:
        return ""


def card(r, highlight, compact=False, score=None, ticket=False):
    r = ui_guard.render_row(r)
    if r is None:
        return ""
    pill = (verdict_pill(r) if highlight == "gate"
            else f'<span class="vd" style="background:#2FD17C">+{r["ev"]}% EV</span>' if highlight == "ev"
            else f'<span class="vd" style="background:#F2EFE6">{r["agreement"]} agreement</span>')
    player = r["market"] not in TEAM_MARKETS
    name, pick = card_title(r)
    sub = " · ".join(x for x in (f"📈 {r['move']}" if r.get("move") else "",
                                 ui_panels.recent_label(r.get("recent"))) if x)
    good = '<span class="pill p-good">Market backing it</span>' if r.get("move_pp", 0) >= 3 else ""
    warns = "".join(f'<span class="pill p-warn">{_esc(a)}</span>'
                    for a in (r.get("alerts") or "").split(" · ") if a)
    alt = '<span class="pill p-pr">Alt line</span>' if r.get("alt") else ""
    alt += streak_pill(r)
    extra = "".join(f'<div class="xl">{x}</div>' for x in extra_lines(r))
    when = r["time"].split(" ", 1)[-1] if r.get("time") else ""
    mk = f"{r['market']} " if player else ""
    gm = short_game(r)
    tv = team_vars(r)
    vcls = (ui_panels.effective_verdict(r) or "no").lower()
    sample_cls = " tk-sample" if r.get("sample") else ""
    sample_badge = '<span class="sample-badge">SAMPLE</span>' if r.get("sample") else ""
    edge = ui_panels.edge_html(r, label=compact or r.get("conviction") is None)
    flag = signals.flag_label(r)
    flag_html = f'<span class="pill p-warn">{_esc(flag)}</span>' if flag else ""
    if compact:
        # The face answers three things: what the bet is, what it pays, and
        # whether the chance beats the price. Everything else is one tap away.
        play = vcls == "play"
        kq = ui_panels.kalshi_quote(r)
        price, book = ((f"{int(kq['ask_cents'])}¢", "Kalshi") if kq and kq.get("ask_cents")
                       else (r.get("best odds"), r.get("book")))
        need = experience._needs_pct(r)
        where = ", ".join(x for x in (gm, when) if x)
        detail_bits = (edge + (gate_board_html(r) if play else "") + stat_strip(r) + extra
                       + why_html(r, nested=False) + line_shop_html(r)
                       + gates_why_html(r) + history_chart(r)
                       + model_table(r.get('model'), (r.get('selection', ''), r.get('market', '')))
                       + bars_html(r)
                       + ui_panels.options_html(r, limit=None) + books_html(r))
        more = (f'<details class="bks tk-more"><summary>Why, every check and every price</summary>'
                f'{read_strip(r)}{detail_bits}</details>')
        notes = (ui_panels.kalshi_line(r) + bp_note_html(r) + ui_panels.tags_html(r))
        if ticket:
            return H(f"""<div class="tk tk-compact bt bt-ticket b-{vcls}{sample_cls}">
    {ui_board.ticket_html(name, mk + pick, where, r['prob'], need, price, book, bottom_line_text(r))}
    <div class="tk-foot">{score_strip_html(score)}{notes}{warns}{flag_html}{more}</div></div>""")
        if highlight == "gate":
            pill = face_pill(r)
        return H(f"""<div class="tk tk-compact bt b-{vcls}{sample_cls}">
    <div class="bt-top"><span class="gm">{_esc(where)}</span>{sample_badge}{pill}</div>
    {score_strip_html(score)}
    <div class="bt-main"><div class="tk-who">{img(r.get('head'), 'hs', r.get('selection')) if player else ''}<div style="min-width:0">
      <div class="tk-name {fit(name, 16, 21)}">{_esc(name)}</div><div class="tk-pick">{_esc(mk)}{_esc(pick)}</div></div></div>
      {ui_board.price_html(price, book)}</div>
    {ui_board.rail_html(r['prob'], need)}
    {ui_panels.vs_books_html(r)}{ui_panels.hit_read_html(r)}{prop_insights.card_html(r)}{notes}
    {f'<div class="pc-sub">{dots_html(r.get("l10_marks"))} {sub}</div>' if (sub or r.get("l10_marks")) else ''}
    <div class="tk-foot">{top_reason(r)}{alt}{good}{warns}{flag_html}{'' if play else gate_board_html(r)}
    {more}</div></div>""")
    return H(f"""<div class="tk v-{vcls}{sample_cls}{' tc' if tv else ''}" style="{tv}">
    <div class="tk-head"><span class="gm">{img(r.get('logo'), 'lg')}{_esc(gm)} · {_esc(when)}</span>{sample_badge}{pill}</div>
    {score_strip_html(score)}
    <div class="tk-body">
      <div class="sb rg">{ring(r['prob'], sub="to hit", size=112, big=True)}</div>
      <div>
        <div class="tk-who">{img(r.get('head'), 'hs', r.get('selection')) if player else ''}<div style="min-width:0">
          <div class="tk-name {fit(name, 16, 21)}">{_esc(name)}</div><div class="tk-pick {fit(mk + pick, 14, 20)}">{_esc(mk)}{_esc(pick)}</div></div></div>
        {ui_panels.vs_books_html(r)}{ui_panels.hit_read_html(r)}
        <div class="tk-odds">{ui_panels.price_line(r)}</div>
        {ui_panels.kalshi_line(r)}
        {bp_note_html(r)}
        {ui_panels.options_html(r)}
        {edge}
        {ui_panels.tags_html(r)}
        {f'<div class="pc-sub">{dots_html(r.get("l10_marks"))} {sub}</div>' if (sub or r.get("l10_marks")) else ''}
      </div>
    </div>
    {stat_strip(r)}
    {prop_insights.card_html(r)}
    <div class="tk-foot">{read_strip(r)}{top_reason(r)}{alt}{good}{warns}{flag_html}{gate_board_html(r)}
    <details class="bks tk-more"><summary>More: why, every check, charts and books</summary>
    {extra}{why_html(r, nested=False)}{line_shop_html(r)}{gates_why_html(r)}
    {bars_html(r)}
    {history_chart(r)}
    {model_table(r.get('model'), (r.get('selection', ''), r.get('market', '')))}
    {ui_panels.options_html(r, limit=None)}{books_html(r)}</details></div></div>""")


SHOW_COLS = ["game", "time", "market", "player/team", "pick", "lean", "conviction", "prob", "best odds", "book",
             "edge_pp", "ev_units", "worth", "ev", "books", "agreement", "move", "recent", "alerts"]
COLS = {
    "prob": st.column_config.ProgressColumn("Hit %", format="%.1f%%", min_value=0, max_value=100),
    "ev": st.column_config.NumberColumn("EV %", format="%+.1f%%"),
    "books": st.column_config.NumberColumn("Books"),
    "lean": st.column_config.TextColumn("Verdict"),
    "conviction": st.column_config.NumberColumn("Conv.", format="%d/10"),
    "edge_pp": st.column_config.NumberColumn("vs books (pts)", format="%+.1f",
                                             help="The app's chance minus the books' no-vig chance"),
    "ev_units": st.column_config.NumberColumn("EV / 1u", format="%+.2f"),
    "worth": st.column_config.TextColumn("Worth"),
}


def parse_odds(x):
    try:
        v = int(float(str(x).replace("+", "").strip()))
        return v if abs(v) >= 100 else None
    except ValueError:
        return None


def placed_it(r, key):
    r = ui_guard.render_row(r)
    if r is None:
        return
    saved = ui_guard.key_set(st.session_state.get("placed_keys"))
    st.session_state["placed_keys"] = saved
    label = "✓ Saved" if pk(r) in saved else "Placed"
    with st.popover(label, width="stretch"):
        if pk(r) in saved:
            st.success("Already saved in Props-ai — saving again would duplicate it.")
            if not st.checkbox("Add another (same bet twice)", key=f"again_{key}"):
                return
        _who, _pick = str(r.get("player/team") or ""), str(r.get("pick") or "")
        st.markdown(f"**{_esc(_pick if _pick.startswith(_who) else (_who + ' ' + _pick).strip())}** · "
                    f"{_esc(r.get('market') or '')}")
        if core.row_link(r):
            st.link_button(f"Open this bet at {r['book']}", core.row_link(r), width="stretch")
        cfg = bankroll_cfg()
        _pc = bankroll.parse_config(cfg)
        # r["units"] is quarter-Kelly as a PERCENT of bankroll (core), so it
        # becomes dollars through the bankroll, not the 1u size: at a $5,000
        # bankroll and $10 units, 1.5% showed $15 instead of $75.
        sugg, capped, _ku = suggested_stake(r)
        if r.get("day_capped"):
            st.caption("Trimmed to fit today's stake limit across all your plays.")
        if _ku is None:
            sugg, capped = bankroll.stake_for_units(
                r.get("tier_units") or 1.0, cfg, bankroll.exposure(open_exposure_items())["total"])
        else:
            st.caption(f"Kelly {_ku:g}% of your ${_pc['bankroll']:,.0f} bankroll = ${sugg:,.0f}"
                       + (f" (clipped by your {capped} cap)" if capped else ""))
        stake = st.number_input(
            "Stake ($)", min_value=1.0,
            value=ui_guard.clamp(sugg, 1.0, 10 ** 9, 10.0),
            step=5.0, key=f"stk_{key}")
        exposure_candidate_warnings([r], stake)
        # Odds and book side by side so Save stays in view without scrolling the menu.
        _oa, _ob = button_row(f"plc_{key}")
        odds_default, book_default = r["best odds"], r["book"]
        _kq = ui_panels.kalshi_quote(r)
        if _kq:
            # The card's buy is the Kalshi contract ("That's your bet"), so the form starts
            # there: the ask plus the fee, as American odds.
            try:
                import pricing
                _cost = pricing.cost_per_contract(_kq["ask_cents"] / 100.0)
                if 0 < _cost < 1:
                    odds_default, book_default = american(1 / _cost), "Kalshi"
            except Exception:
                pass
        odds = _oa.text_input("Odds you got", value=odds_default, key=f"odd_{key}",
                              help=f"The app saw {odds_default} at {book_default}"
                                   + (f" (Kalshi {_kq.get('action', 'YES')} {_kq['ask_cents']}¢ with the fee)"
                                      if book_default == "Kalshi" and _kq else "")
                                   + ". If the price moved, put what you actually got: your ROI uses it.")
        book = _ob.text_input("Where", value=book_default, key=f"bk_{key}")
        if st.button("Save bet", key=f"sv_{key}", type="primary", width="stretch"):
            price = parse_odds(odds)
            if price is None:
                st.error("Odds look off — use American odds like -110 or +125.")
            else:
                err = place_bet(r, stake, price, book, seen_price=parse_odds(odds_default), seen_book=book_default)
                if not err:
                    ui_guard.key_set(st.session_state.get("placed_keys")).add(pk(r))
                    st.session_state["placed_keys"] = ui_guard.key_set(
                        st.session_state.get("placed_keys")) | {pk(r)}
                    refresh_record()
                st.error(err) if err else st.success("Saved — it'll be graded after the game.")


# ---- cached reads for the Record and Settings screens ----
# Streamlit re-runs the open section on each tap. st.cache_data alone
# still deep-copies its return value on EVERY call (pickle round-trip),
# and these payloads are the biggest in the app: saved boards (every
# row of every game) and the whole pick record. So each read is also
# memoized in session state for the same TTL and the same objects are
# handed back between taps; the cache_data layer underneath still
# serves a fresh session without a database read. Callers must treat
# results as read-only except rejudge(), whose verdict stamping is
# idempotent and recomputed from stored gates on every call. Ages are
# unchanged: board pull times are labeled on screen, and every save /
# grade / pull path calls the same .clear()s as before.
def _session_memo(key, ttl, fetch):
    memo = st.session_state.get("_memo")
    if not isinstance(memo, dict):
        memo = st.session_state["_memo"] = {}
    hit = memo.get(key)
    now = datetime.now(timezone.utc).timestamp()
    if isinstance(hit, (list, tuple)) and len(hit) == 2:
        at = ui_guard.finite(hit[0], None)
        if at is not None and now - at <= ttl:
            return hit[1]
    value = fetch()
    memo[key] = (now, value)
    # Total-entry cap: distinct memo keys (per sport/scope/fingerprint)
    # otherwise accumulate for the life of the session. Oldest first.
    if len(memo) > 24:
        def _at(k):
            v = memo.get(k)
            return ui_guard.finite(v[0], 0) if isinstance(v, (list, tuple)) and v else 0
        for k in sorted(memo, key=_at)[:len(memo) - 24]:
            if k != key:
                memo.pop(k, None)
    # Memory cap (Streamlit Cloud OOM, Dec 16): boards are the biggest
    # objects in the session. Keep the open Tonight sport (scoped by
    # tonight's game ids) alongside Explore's limit-capped boards, so
    # switching views doesn't re-download Tonight. Other big keys keep
    # only the latest fingerprint.
    def _board_at(k):
        v = memo.get(k)
        return ui_guard.finite(v[0], 0) if isinstance(v, (list, tuple)) and v else 0

    def _limit_scope(k):
        return (isinstance(k, tuple) and len(k) > 2 and isinstance(k[2], tuple)
                and k[2][:1] == ("limit",))

    board_keys = [k for k in memo if isinstance(k, tuple) and k and k[0] == "boards"]
    for keys, keep in (
            ([k for k in board_keys if not _limit_scope(k)], 1),
            ([k for k in board_keys if _limit_scope(k)], 4)):
        keys.sort(key=_board_at)
        for k in keys[:-keep] if len(keys) > keep else []:
            memo.pop(k, None)
    for kind, keep in (("cached_clv", 1), ("ticket_leg_results", 1)):
        keys = [k for k in memo if isinstance(k, tuple) and k and k[0] == kind]
        keys.sort(key=lambda k: ui_guard.finite(
            memo[k][0] if isinstance(memo.get(k), (list, tuple)) else None, 0) or 0)
        for k in keys[:-keep] if len(keys) > keep else []:
            memo.pop(k, None)
    return value


def _memo_clear(*keys):
    memo = st.session_state.get("_memo")
    if not isinstance(memo, dict):
        st.session_state["_memo"] = {}
        return
    for k in list(memo):
        if not keys or k in keys or (isinstance(k, tuple) and k and k[0] in keys):
            memo.pop(k, None)


@st.cache_data(ttl=300, show_spinner=False, max_entries=2)
def odds_key_status(key):
    return core.check_odds_key(key)


# Only the columns Record actually reads. select=* dragged book_probs /
# model_checks-sized JSON for every pick (up to the 50k cap) over the
# phone connection on every Record load; the big JSON that IS needed
# (book_probs for Kalshi CLV, model_checks for check accuracy) stays.
RECORD_PICK_COLS = ("id,pick_key,sport,event_id,game,home_team,away_team,team,"
                    "commence_time,market,selection,side,point,prob,price,book,ev,"
                    "alerts,book_probs,verdict,model_prob,model_checks,units,"
                    "market_prob,sim_prob,p_canonical,p_cal,actual,result,"
                    "board_pulled_at,graded_at,created_at")


def _record_picks_fetch():
    # Paged: Supabase returns at most 1000 rows a request, so one big read would count only the newest 1000.
    try:
        return core._paged("props_picks",
                           {"select": RECORD_PICK_COLS,
                            "order": "commence_time.desc,pick_key.asc"},
                           cap=50000, strict=True)
    except Exception as e:
        if getattr(getattr(e, "response", None), "status_code", None) != 400:
            raise
        # Older DB missing a newer column (400): fall back to select=*
        # rather than breaking Record (schema.sql adds the columns).
        return core._paged("props_picks", {"select": "*", "order": "commence_time.desc,pick_key.asc"},
                           cap=50000, strict=True)


def _bets_fetch():
    return my_bets()


def _tickets_fetch():
    return core.my_tickets()


def _watchlist_fetch():
    return watchlist.list_entries(core.sb)


def record_picks():
    return _session_memo("record_picks", 120, _record_picks_fetch)


def cached_bets():
    return _session_memo("cached_bets", 120, _bets_fetch)


def cached_tickets():
    return _session_memo("cached_tickets", 120, _tickets_fetch)


def cached_watchlist():
    return _session_memo("cached_watchlist", 60, _watchlist_fetch)


# No st.cache_data layer under these: the session memo already holds
# the one copy, and cache_data kept a second pickled copy of every
# board/record row resident (half the OOM). A fresh session re-reads
# the DB once, exactly as it did on a cache miss before.
record_picks.clear = lambda: _memo_clear("record_picks")
cached_bets.clear = lambda: _memo_clear("cached_bets")
cached_tickets.clear = lambda: _memo_clear("cached_tickets",
                                           "ticket_leg_results")
cached_watchlist.clear = lambda: _memo_clear("cached_watchlist")


def plain_db_error(e, what=None):
    """Phone-readable, accurate Supabase diagnosis (see logutil.classify_db_error):
    403/RLS on one table is NOT a wrong key when other tables read fine.
    No default table: a network error must not be labeled watchlist."""
    from logutil import classify_db_error
    table = getattr(e, "db_table", None)
    if table == "props_tracked_games":
        what = "tracked games"
    elif table == "props_watchlist" and what is None:
        what = "watchlist"
    return classify_db_error(e, what=what, table=table, key_kind=core.key_kind())



def _watch_form(r, key):
    """The watch price-target form itself, so card actions can render it
    inline inside the More popover instead of nesting popovers."""
    r = ui_guard.render_row(r)
    if r is None:
        st.caption("This bet can't be watched — its saved row is incomplete.")
        return
    if True:
        st.caption(f"{r['player/team']} — {r['pick']} ({r['market']}) · now {r.get('best odds', '')}")
        if not SB_ON:
            st.caption("Turn on Supabase in ⚙️ Settings to save a watchlist.")
            return
        label = st.selectbox("Alert me when", ["Odds at least", "Kalshi cents at most"],
                             key=f"wb_type_{key}")
        ttype = "american" if label == "Odds at least" else "cents"
        kq = ui_panels.kalshi_quote(r) or {}
        price_n = ui_guard.finite(r.get("price"), None)
        default = price_n if ttype == "american" and price_n is not None else \
            float(kq.get("ask_cents") or watchlist.implied_cents(price_n) or 55)
        default = ui_guard.clamp(default, -100000, 100000, 55.0)
        target = st.number_input(label, value=default, step=1.0,
                                 key=f"wb_target_{key}_{ttype}")
        if st.button("⭐ Watch this price", key=f"wb_add_{key}", type="primary", width="stretch"):
            try:
                entry = watchlist.entry_from_row(r, target, ttype)
                already = any(watchlist.entry_key(e) == watchlist.entry_key(entry)
                              for e in cached_watchlist())
                watchlist.add_entry(core.sb, entry)
                try:
                    watchlist.track_game(core.sb, r.get("sport"), {
                        "id": r.get("event_id"), "away_team": r.get("away", ""),
                        "home_team": r.get("home", ""),
                        "commence_time": r.get("commence")})
                except Exception:
                    pass
                cached_watchlist.clear()
                st.toast("Already watching that one." if already else
                         "Watching — you'll get a push when the price hits.")
            except Exception as e:
                st.error(plain_db_error(e))


def cached_clv(rows):
    # Fingerprint by pick keys: st.cache_data hashed all 400 record
    # dicts (book_probs JSON included) on every Record rerun just to
    # find the cached answer. Snapshot rows themselves are memoized
    # in core._clv_snapshots; refresh_record() clears this too.
    rows = ui_guard.dict_rows(rows)
    fp = (len(rows), hash(tuple(str(r.get("pick_key")) for r in rows)))
    return _session_memo(("cached_clv", fp), 300,
                         lambda: closing_line_value(rows))


cached_clv.clear = lambda: _memo_clear("cached_clv")


def refresh_record():
    for f in (record_picks, cached_bets, cached_tickets, cached_clv, cached_watchlist):
        f.clear()


if _memo_pending_clear:   # a background grade landed since this session last looked
    refresh_record()


@st.cache_data(ttl=900, show_spinner=False, max_entries=20)
def share_png(payload):
    import share as _share
    return _share.card_png(**dict(payload))


def share_payload(r):
    r = ui_guard.render_row(r) or {"market": "Bet", "player/team": "This pick",
                                   "pick": "This pick", "prob": 0.0,
                                   "best odds": "", "book": "", "game": ""}
    player = r["market"] not in TEAM_MARKETS
    pick = r["pick"][len(r["player/team"]):].strip() if r["pick"].startswith(r["player/team"]) else r["pick"]
    lab, col = VERDICT.get(r.get("verdict", "NO"), ("", "#2FD17C"))
    return tuple(sorted({
        "title": (f"{r['player/team']} · {r.get('team', '')}".strip(" ·") if player else r["market"]),
        "pick": f"{r['market']} {pick}" if player else pick,
        "prob": round((core.canonical_prob(r) or r["prob"] / 100) * 100, 1),
        "odds": r["best odds"], "book": r["book"], "game": r["game"], "when": r.get("time", ""),
        "verdict": lab if r.get("verdict") in ("PLAY", "HIGH") else "", "verdict_col": col,
        "head": r.get("head", ""), "l10": tuple(r.get("l10_marks") or ()),
        "gates": tuple((g, (r.get("gates") or {}).get(g, ("na", ""))[0])
                       for g in GATES) if r.get("gates") else None,
        "model": (r.get("model") or {}).get("prob")
        if isinstance(r.get("model"), dict) else None,
        "units": r.get("units") if r.get("verdict") == "PLAY" else None,
    }.items()))


def share_button(r, key, lazy=False):
    """Share-card download. lazy=True renders no PNG until tapped: show()
    used to PIL-render a share card for every pick on every rerun, for a
    button almost never pressed."""
    flag = f"sh_want_{key}"
    if lazy and not st.session_state.get(flag):
        if st.button("📤 Share card", key=f"sh_make_{key}", width="stretch"):
            st.session_state[flag] = True
            st.rerun()
        return
    try:
        png = share_png(share_payload(r))
    except Exception:
        return
    r = ui_guard.render_row(r) or {"player/team": "pick", "pick": ""}
    name = re.sub(r"[^A-Za-z0-9]+", "-", f"{r['player/team']} {r['pick']}").strip("-")[:60] or "pick"
    st.download_button("📤 Share", data=png, file_name=f"{name}.png", mime="image/png", key=f"sh_{key}",
                       width="stretch")


def _nice_day(v):
    """'2026-12-19' -> 'Dec 19' (other text passes through, trimmed)."""
    t = ui_guard.text(v, 60)
    try:
        return datetime.strptime(t[:10], "%Y-%m-%d").strftime("%b %-d") if len(t) >= 10 else t
    except ValueError:
        return t


def _nice_night(v):
    """'2026-12-18' -> 'Fri Dec 18' for the night-by-night tables."""
    t = ui_guard.text(v, 60)
    try:
        return datetime.strptime(t[:10], "%Y-%m-%d").strftime("%a %b %-d")
    except ValueError:
        return t


def _go_section(name):
    """Button callback: open another section on the next run (the nav reads this first)."""
    st.session_state["pending_section"] = name


def _close_note(r):
    """Under each close shot: what stands between it and a play, one line per check."""
    ms = close_shots.misses(r)
    if not ms:
        return ""
    k = close_shots.kind(ms)
    gap = close_shots.price_gap(r)
    hard = close_shots.hard(ms)
    soft = [m for m in ms if m not in hard]
    lines = "".join(
        f'<div class="csm"><b>{"⏳" if m in soft else "❌"} {_esc(m[0])}</b> '
        f'{_esc(close_shots.short_detail(m[2]))}</div>' for m in hard + soft)
    head = (f"Missed {len(hard)} check{'s' if len(hard) != 1 else ''}" if hard
            else "Only waiting on tip-off")
    gap_txt = f" · price {gap:.1f} pts off" if gap and k == "price" else ""
    return (f'<div class="cs"><div class="csh">{head}{gap_txt}</div>{lines}</div>')


def close_shots_tab(sport, min_prob):
    """Bets that didn't clear every check but came nearest, from the saved boards (free)."""
    st.subheader("🎯 Close shots")
    st.caption("Bets that missed a check but came closest to a play: fewest checks in the way first, "
               "then the ones tonight's news or a better price would clear. These are not plays; "
               "each card lists the checks it missed.")
    rows = []
    try:
        boards = boards_cached(sport, limit=40)
    except Exception as e:
        core.log_fail("app", e)
        boards = {}
    for gv in list((boards or {}).values())[:40]:
        if not isinstance(gv, dict) or not isinstance(gv.get("rows"), list):
            continue
        try:
            judged = rejudge(gv, min_prob)
        except Exception as e:
            core.log_fail("app", e)
            continue
        for r in ui_guard.render_rows(judged.get("rows") if isinstance(judged, dict) else []):
            if not r.get("commence_time") and gv.get("commence_time"):
                r = {**r, "commence_time": gv["commence_time"]}
            rows.append(r)
    if not rows:
        st.markdown(ui_panels.empty_html(
            "No saved boards yet",
            "Open 🏟️ Tonight to load tonight's games, then come back here."), unsafe_allow_html=True)
        return
    try:
        cards = core.combine_cards(rows)
    except Exception:
        cards = rows
    shots = close_shots.rank(cards, limit=40)
    if not shots:
        st.markdown(ui_panels.empty_html(
            "No close shots",
            "Every bet on the board either passed or missed too many checks to be close."), unsafe_allow_html=True)
        return
    n1 = sum(1 for r in shots if len(close_shots.hard(r["_close"]["misses"])) <= 1)
    games = len({r.get("event_id") for r in shots})
    st.caption(f"{len(shots)} bets across {games} game{'s' if games != 1 else ''}"
               + (f" · {n1} within one check of a play." if n1 else ".")
               + " ⏳ checks clear on their own as tip-off nears.")
    for k in ("wait", "price", "other"):
        group = [r for r in shots if r["_close"]["kind"] == k]
        if not group:
            continue
        st.markdown(f"#### {close_shots.KIND_LABEL[k]} · {len(group)}")
        show(group, "gate", f"close_{k}", limit=6, compact=True, note=_close_note)


def pick_of_the_night_section(rows, tab, when_play=False):
    """Always one answer. core.pick_of_the_night ranks every headline card
    the sim and the stats model both looked at on this season's record and
    hands back the best; when it is not a PLAY it is shown as a forced read
    with the checks it missed, never as a play."""
    try:
        picks = core.pick_of_the_night(rows)
    except Exception as e:
        core.log_fail("app", e)
        picks = []
    if not picks:
        return None
    top = picks[0]
    if not top["forced"] and not when_play:
        return None  # a real PLAY is on the board and already shown as the pick
    st.subheader("🎯 Pick of the night")
    if top["forced"]:
        st.caption("Nothing cleared every check, so the sim and the model were made to pick anyway: "
                   "the bet this season's games back most. Not a PLAY — the checks it missed are below.")
    else:
        st.caption("The strongest play on the board tonight.")
    show([{**top["row"], "_pick_of_night": True}], "gate", tab, limit=1)
    why = list(top.get("why") or [])
    try:
        kl = experience.kind_line(kind_record_cached(), {**top["row"], "verdict": top["row"].get("verdict")
                                                        if top["row"].get("verdict") in ("PLAY", "HIGH") else "HIGH"})
    except Exception:
        kl = ""
    if kl:
        why.append(kl.replace("📒 ", "Bets of this kind — "))
    if why:
        st.markdown("\n".join(f"- {ui_guard.text(w, 200)}" for w in why))
    if top["forced"] and top.get("short"):
        st.caption("Short of a play on: " + ", ".join(ui_guard.text(x, 60) for x in top["short"][:6]) + ".")
    # One Gemini call, on demand, cached per pick: the news check the sim cannot do.
    if core.GEMINI_KEY and not DEMO:
        _vk = f"ai_vet_{pk(top['row'])}"
        if st.button("🤖 Vet this pick with AI (news check)", key=f"{tab}_vet_btn", width="stretch",
                     disabled=_vk in st.session_state):
            with st.spinner("Checking the last 48 hours of news…"):
                try:
                    st.session_state[_vk] = core.ai_vet_pick(top["row"], why, top["forced"])
                except Exception as e:
                    st.session_state[_vk] = f"AI check failed: {redact(e)}"
            st.rerun()
        if isinstance(st.session_state.get(_vk), str):
            st.markdown(st.session_state[_vk])
    if len(picks) > 1:
        bits = []
        for d in picks[1:]:
            r = d["row"]
            bits.append(f"{ui_guard.text(r.get('selection') or r.get('side'), 40)} "
                        f"{ui_guard.text(r.get('pick') or '', 30)} ({ui_guard.text(r.get('market'), 20)})")
        st.caption("Next best: " + " · ".join(bits))
    return top


def show(picks, highlight, tab, limit=8, compact=False, rest_note=None, note=None,
         adjust_lines=False, adjust_rows=None, ticket=False):
    """note: optional fn(row) -> HTML shown inside each card, under it (Close shots: what it missed)."""
    # Auto = compact: Justin is phone-only, so the default card is the
    # small-ring one with why/stats folded; Full is the explicit opt-in
    # for charts/books/history on every card.
    _density = ui_prefs().get("density") or "auto"
    if _density in ("compact", "auto"):
        compact = True
    elif _density == "full":
        compact = False
    legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
    st.session_state["parlay"] = legs
    limit = ui_guard.int_slider(limit, 0, 50, 8)
    try:
        combined = core.combine_cards(ui_guard.dict_rows(picks))
    except Exception:
        combined = ui_guard.dict_rows(picks)
    seen = set()
    picks = []
    for raw in ui_guard.dict_rows(combined):
        r = ui_guard.render_row(raw)
        if r is None:
            continue
        try:
            k = str(pk(r))
        except Exception:
            k = f"{r['market']}|{r['player/team']}|{r['pick']}"
        if k in seen:
            continue
        seen.add(k)
        r["_ui_key"] = k
        picks.append(r)
    # 📌 Pinned players/teams surface first, but never above a higher
    # verdict tier (a pinned HIGH % still sits below every PLAY).
    _favs = favorites()
    if _favs["players"] or _favs["teams"]:
        _tier = {"PLAY": 0, "HIGH": 1}
        picks = sorted(picks, key=lambda r: (
            _tier.get(signals.effective_verdict(r), 2),
            not quickadd.is_favorite(r, _favs)))
    scores = scores_for_rows(picks[:limit])
    _line_rows = ui_guard.render_rows(adjust_rows) if adjust_lines else []
    for r in picks[:limit]:
        k = r.get("_ui_key") or str(pk(r))
        with st.container(border=True):
            st.markdown(card(r, highlight, compact, ticket=ticket,
                             score=scores.get((r.get("sport"), r.get("event_id")))),
                        unsafe_allow_html=True)
            if note:
                try:
                    _nh = note(r)
                except Exception:
                    _nh = ""
                if _nh:
                    st.markdown(H(_nh), unsafe_allow_html=True)
            # Two primary actions on the card; Watch / Share / copy fold
            # into More so each card is one row shorter on a phone.
            _row = st.container(key=f"btnrow_{tab}_{zlib.crc32(k.encode())}")
            # The nightly shortlist is the fastest route to a prop. Put its
            # line control on the same card, using the full board for the sim.
            _sid = prop_slider.stat_id_for_market(r.get("market")) if adjust_lines else None
            _adjust_rows = _line_rows if _sid else []
            _host = next((x for x in _adjust_rows
                          if x.get("event_id") == r.get("event_id")
                          and x.get("selection") == r.get("selection")
                          and prop_slider.stat_id_for_market(x.get("market")) == _sid), r) if _sid else None
            _cols = _row.columns(4) if _sid and _host else _row.columns(3)
            if _sid and _host:
                _adj_tag = hashlib.sha1(f"{tab}|{k}".encode()).hexdigest()[:10]
                with _cols.pop(0), st.popover("Adjust", width="stretch"):
                    st.caption(f"Adjust {r.get('selection') or 'this player'}'s {r.get('market') or 'prop'} line. Change the stat or move the slider to recalculate the simulated hit chance.")
                    _prop_line_slider(
                        lambda _stat_id, _rows=_adjust_rows, _row=_host:
                            _dist_for_stat(_rows, _row, _stat_id, None, None, True),
                        lambda _stat_id, _rows=_adjust_rows, _row=_host:
                            _book_line_for(_rows, _row, _stat_id),
                        f"bestprop_{_adj_tag}",
                        default_label=prop_slider.label_for(_sid) or "Points",
                        sport=r.get("sport"), who=r.get("selection") or "")
            a, b, c = _cols
            a.button("✓ Parlay" if k in legs else "Parlay", key=f"{tab}_{k}",
                     on_click=toggle_leg, args=(k, r), type="primary" if k in legs else "secondary",
                     width="stretch")
            with b:
                placed_it(r, f"{tab}_{k}")
            with c:
                with st.popover("More", width="stretch"):
                    _pin_kind, _pin_name = pin_target(r)
                    _pinned = quickadd.is_favorite(r, favorites())
                    st.button("📌 Pinned — tap to unpin" if _pinned else
                              f"📌 Pin {_pin_name}",
                              key=f"pin_{tab}_{k}", width="stretch",
                              on_click=_toggle_pin, args=(_pin_kind, _pin_name),
                              help="Pinned players/teams show first in "
                                   "highlights, Scan and Every player.")
                    st.divider()
                    st.caption("⭐ Watch this price")
                    _watch_form(r, f"{tab}_{k}")
                    # News check on any card: same one-call AI vet as the pick of the night.
                    if core.GEMINI_KEY and not DEMO:
                        st.divider()
                        _vk = f"ai_vet_{pk(r)}"
                        if _vk not in st.session_state:
                            if st.button("🤖 Check the news with AI", key=f"vet_{tab}_{k}", width="stretch",
                                         help="Searches the last 48 hours for lineup, minutes or line news "
                                              "that would break this read. One call per bet."):
                                with st.spinner("Checking the last 48 hours…"):
                                    try:
                                        st.session_state[_vk] = core.ai_vet_pick(
                                            r, experience.why_pick(r, limit=4).get("reasons"),
                                            r.get("verdict") != "PLAY")
                                    except Exception as e:
                                        st.session_state[_vk] = f"AI check failed: {redact(e)}"
                        if isinstance(st.session_state.get(_vk), str):
                            st.markdown(st.session_state[_vk])
                    st.divider()
                    share_button(r, f"{tab}_{k}", lazy=True)
                    clip = ui_panels.copy_text(r)
                    if clip:
                        st.caption("📋 Kalshi code — copy it to find this exact market on Kalshi")
                        st.code(clip, language=None)
    if len(picks) > limit and rest_note:
        # The rest are already listed elsewhere on the page (Every player): say where instead
        # of repeating them in a long table.
        st.caption(rest_note.format(n=len(picks) - limit))
    elif len(picks) > limit:
        rest = picks[limit:]
        shown, total = ui_guard.cap_rows(rest, ui_guard.MAX_CARD_ROWS)
        # Inside one game the matchup repeats on every row: leave it out there.
        one_game = len({r.get("event_id") for r in shown}) == 1
        lines = []
        for r in shown:
            _name, _pick = card_title(r)
            _what = f"{r['market']} {_pick}" if r["market"] not in TEAM_MARKETS else _pick
            lines.append({**r, "_v": ui_panels.effective_verdict(r), "_title": _name,
                          "_sub": _what if one_game else f"{_what}, {short_game(r)}"})
        st.html(ui_board.more_html(lines, f"{total} more props" if total == len(shown) else
                                   f"{total} more props (first {len(shown)} here, open the game for the rest)"))


def _has_leg_links(legs):
    """True when links_html() will explain the leg links itself."""
    try:
        return any(not conflict(a, b) and core.leg_link(a, b)
                   for i, a in enumerate(legs) for b in legs[i + 1:])
    except Exception:
        return False


def links_html(legs, prob, indep):
    """How the same-game legs affect each other, in plain words."""
    links = [x for i, l1 in enumerate(legs) for l2 in legs[i + 1:]
             if not conflict(l1, l2) and (x := core.leg_link(l1, l2))]
    if not links:
        return
    bad = [x for x in links if x[0] < 0]
    good = [x for x in links if x[0] > 0]
    if bad:
        st.warning(f"⚠️ {len(bad)} pair{'s' if len(bad) > 1 else ''} of legs work against each other. "
                   + (f"Overall the links drop the hit chance to {prob:.1%}, from {indep:.1%} if the legs were unrelated. "
                      "Consider swapping one out." if prob < indep else
                      f"Other legs that hit together still net out ahead: {prob:.1%} vs {indep:.1%} if unrelated."))
    elif good:
        st.success(f"🤝 These legs tend to hit together: {prob:.1%} vs {indep:.1%} if they were unrelated. "
                   "Books often shorten the payout for that, so check the real price.")
    rows = "".join(
        f'<div class="lk {"lk-b" if rho < 0 else "lk-g"}"><div class="lk-h">{"⚠️ Works against" if rho < 0 else "🤝 Hits together"}'
        f' <span>· {strength} linked</span></div><div class="lk-p"><b>{A[0].upper() + A[1:]}</b> + <b>{B}</b></div>'
        f'<div class="lk-w">{why}</div></div>'
        for rho, A, B, why, strength in sorted(links, key=lambda x: x[0]))
    st.markdown(H(f'<div class="lks"><div class="lks-t">How these legs fit together</div>{rows}</div>'),
                unsafe_allow_html=True)


def night_pool(min_prob):
    """Every league's saved boards for tonight, judged, one flat row list.
    Free (saved pulls only). Session-memoized for 5 minutes."""
    if DEMO:
        return demo_board.night_rows()
    key = "night_pool"
    at = st.session_state.get(key + "_at")
    if isinstance(at, datetime) and (datetime.now(timezone.utc) - at).total_seconds() < 300 \
            and isinstance(st.session_state.get(key), list):
        return st.session_state[key]
    out = []
    for sp in SPORTS:
        try:
            boards = boards_cached(sp, limit=20)
        except Exception as e:
            core.log_fail("app", e)
            continue
        if not isinstance(boards, dict):
            continue
        for gv in list(boards.values())[:20]:
            if not isinstance(gv, dict):
                continue
            try:
                judged = rejudge(gv, min_prob)
            except Exception as e:
                core.log_fail("app", e)
                continue
            for r in ui_guard.render_rows(judged.get("rows") if isinstance(judged, dict) else []):
                r.setdefault("sport", sp)
                out.append(r)
                if len(out) >= 6000:
                    break
    st.session_state[key], st.session_state[key + "_at"] = out, datetime.now(timezone.utc)
    return out


def _load_slip(legs):
    st.session_state.parlay = {pk(r): r for r in legs}
    st.session_state.parlay_tier_label = "Best 5-leg of the night"


def best_parlay_section(min_prob):
    """🏆 The best 5-leg parlays tonight across every league, from the saved
    boards. One leg per game and per player; PLAYs first, HIGHs next, then
    the strongest reads; priced push-correct at one book that has every leg."""
    st.subheader("🏆 Best 5-leg parlay of the night")
    st.caption("Every league, one leg per game, priced at one book that offers all five. "
               "PLAY legs first, HIGH next, then the strongest reads from this season's games.")
    rows = night_pool(min_prob)
    try:
        slips = core.best_parlay_of_night(rows, n=5, top_k=3)
    except Exception as e:
        core.log_fail("app", e)
        slips = []
    if not slips:
        n_games = len({r.get("event_id") for r in rows if r.get("event_id")})
        st.markdown(ui_panels.empty_html(
            "Not enough for five legs yet",
            f"{n_games} game{'s' if n_games != 1 else ''} saved tonight with a usable leg. "
            "Pull more games (Tonight or Scan) and this fills in."), unsafe_allow_html=True)
        return
    # The runners-up share most legs with the best one: they sit folded under it.
    more = None
    for i, sl in enumerate(slips):
        if i == 1:
            n_more = len(slips) - 1
            more = st.expander(f"{n_more} more 5-leg option{'s' if n_more != 1 else ''}")
        box = st if more is None else more
        d, legs = sl["detail"], sl["legs"]
        prob, dec, book = sl["prob"], d.get("dec"), d.get("book")
        t = sl["tiers"]
        mix = " · ".join(f"{v} {k}" for k, v in t.items() if v)
        head = "Best of the best" if i == 0 else f"Option {i + 1}"
        leg_rows = "".join(
            f'<div class="nl"><span class="nl-s">{_esc(SPORT_LABEL.get(l.get("sport"), l.get("sport") or ""))}</span>'
            f'<span class="nl-w"><b>{_esc(ui_guard.text(l.get("player/team") or l.get("selection"), 40))}</b> '
            f'{_esc(ui_guard.text(l.get("pick"), 30))} <i>{_esc(ui_guard.text(l.get("market"), 20))}</i></span>'
            f'<span class="nl-p">{_esc(l.get("best odds") or "")}</span>'
            f'<span class="nl-c">{(core.canonical_prob(l) or 0):.0%}</span></div>'
            for l in legs)
        ev_s = f"{sl['ev']:+.0%}" if sl.get("ev") is not None else "—"
        box.markdown(H(
            f'<div class="night"><div class="night-h"><span>{head} · {mix}</span>'
            f'<span><b>{prob:.1%}</b> to hit · {american(dec) if dec and dec > 1 else "—"}'
            f'{" at " + _esc(book) if book else ""} · EV <b>{ev_s}</b></span></div>{leg_rows}'
            f'<div class="night-f">&#36;10 pays <b>&#36;{10 * dec:,.2f}</b></div></div>' if dec else
            f'<div class="night"><div class="night-h"><span>{head} · {mix}</span>'
            f'<span><b>{prob:.1%}</b> to hit</span></div>{leg_rows}</div>'),
            unsafe_allow_html=True)
        box.button("🎰 Load into slip" if i == 0 else f"Load option {i + 1}", key=f"night_load_{i}",
                   on_click=_load_slip, args=(legs,), width="stretch")


def parlay_tab(rows, n_games):
    best_parlay_section(st.session_state.get("f_min_prob", 60))
    st.divider()
    st.caption("Add picks with ➕ on any card, or let the app build one. Same-game legs are "
               "simulated together, because their results are linked (a QB's yards and his WR's "
               "yards rise together). The payout is priced at one book that offers every leg.")
    quickadd_ui()
    n = st.slider("Legs", 2, 6, 3, help="Auto-build uses one leg per game so legs stay "
                  f"independent, so it can use at most {n_games} (games loaded).")
    c2, c3 = button_row("parlay_auto")
    c2.button("⚡ Best value", on_click=auto_parlay, args=(rows, n, "ev"), width="stretch")
    c3.button("🛡️ Safest", on_click=auto_parlay, args=(rows, n, "prob"), width="stretch")
    _smart_parlay_builder(rows)
    leg_map = ui_guard.parlay_legs(st.session_state.get("parlay"))
    st.session_state["parlay"] = leg_map
    legs = list(leg_map.values())
    if len(legs) > 1:
        ui_panels.slip_warning(legs)
    if not legs:
        st.info("No legs yet.")
        return
    detail = core.parlay_detail(legs)
    prob, book, dec, indep = detail["prob"], detail["book"], detail["dec"], detail["indep"]
    # The slip bar's 📝 Place bet button lands here: show the save form
    # first instead of below the gauge, legs and copy slip.
    place_first = bool(st.session_state.pop("place_bet_first", False))
    if place_first:
        place_bet_ui(legs, dec, book)
        st.divider()
    g, m = st.columns([1.1, 1])
    with g:
        st.markdown(H(f'<div style="text-align:center">{gauge(prob * 100, width=300, sub=f"{len(legs)}-leg parlay hits", big=True)}</div>'),
                    unsafe_allow_html=True)
        fair_dec = detail.get("fair_dec")
        st.markdown(H(f'<div class="bigodds">Fair odds <b>{american(fair_dec) if fair_dec and fair_dec > 1 else american(1 / prob) if prob > 0 else "—"}</b></div>'),
                    unsafe_allow_html=True)
        if detail["p_no_loss"] > prob + 0.0005:
            st.caption(f"Whole-line legs can push (that leg refunds, the rest still pays "
                       f"at reduced odds): {detail['p_no_loss']:.1%} chance of no loss vs "
                       f"{prob:.1%} all hit outright."
                       + (" Push chance estimated." if detail["push_est"] else "")
                       + (" Push correction is approximate for linked legs."
                          if detail["push_approx"] else ""))
        has_links = _has_leg_links(legs)
        if abs(prob - indep) >= 0.002:
            how = (" Priced from full-roster trials." if detail["method"] == "bsim"
                   else " Priced from 10,000 simulated games." if detail["method"] == "sim" else "")
            # With linked pairs, the "How these legs fit together" box below
            # gives these numbers once; repeating them here made three
            # boxes in a row saying "5.1% vs 27.6%".
            st.caption(how.strip() if has_links and how else
                       f"Linked legs: {prob:.1%} together vs {indep:.1%} if they were unrelated.{how}")
    same_game = len(legs) != len({l["event_id"] for l in legs})
    with m:
        if book:
            ev = detail["ev"] if detail["ev"] is not None else prob * dec - 1
            st.metric(f"Best price ({book})", american(dec))
            st.metric("$10 pays", f"${10 * dec:,.2f}")
            _parlay_stake_calculator(legs, dec)
            st.metric("Edge", f"{ev:+.1%}", help="Push-correct expected profit per unit: "
                      "pushes refund that leg instead of paying the full payout. "
                      "Positive = good price.")
            if same_game:
                st.caption("Books price same-game parlays with their own (usually shorter) odds, "
                           "not legs multiplied together. Check the real price in the app before "
                           "trusting this edge.")
        elif all(l.get("src") == "Underdog" for l in legs):
            st.metric("Where", "Underdog pick'em")
            st.caption("Underdog pays its fixed pick'em table (Flex or Standard), not sportsbook odds. "
                       "The Flex picks tab shows the estimated return for these picks.")
        else:
            st.warning("No single sportsbook offers all of these legs at these lines, so there's "
                       "no real price for this parlay.")
    for i, a in enumerate(legs):
        for b in legs[i + 1:]:
            if conflict(a, b):
                st.warning(f"{a['player/team']} {a['pick']} and {b['player/team']} {b['pick']} can't both win.")
    try:
        corr = experience.correlation_summary(legs, joint=prob, indep=indep)
        if corr["warning"] and not _has_leg_links(legs):
            st.warning(corr["warning"])
    except Exception:
        pass
    links_html(legs, prob, indep)
    try:
        import ui_bsim
        ui_bsim.sgp_fragment(legs, key_prefix="b2_sgp")
    except Exception as exc:
        try:
            core.log_fail("app.sgp_panel", exc)
        except Exception:
            pass
    if any(l.get("alerts") for l in legs):
        st.warning("At least one leg has an alert (injury, weather, rest or books disagreeing).")
    team_mkts = ("Moneyline", "Spread", "Game Total", "Team Total")
    dup_sel = {}
    for l in legs:
        if l.get("market") not in team_mkts:
            k = (l.get("event_id"), (l.get("selection") or "").lower())
            dup_sel[k] = dup_sel.get(k, 0) + 1
    st.markdown("**Legs**")
    for l in legs:
        a, b = st.container(key=f"legrow_{zlib.crc32(str(pk(l)).encode())}").columns([5, 1])
        corr = same_game or dup_sel.get((l.get("event_id"), (l.get("selection") or "").lower()), 0) > 1
        tag = '<span class="tag corr">Correlated</span>' if corr else ""
        a.markdown(H(f'<div class="leg"><div>{img(l.get("head"), "hs sm", l.get("player/team"))}<b>{l["player/team"]}</b> '
                     f'{l["pick"] if not l["pick"].startswith(l["player/team"]) else l["pick"][len(l["player/team"]):]} '
                     f'<span>· {l["market"]} · {l["game"]}</span>{tag}</div><div><b>{l["prob"]:.0f}%</b></div></div>'),
                   unsafe_allow_html=True)
        b.button("✕", key=f"rm_{pk(l)}", on_click=toggle_leg, args=(pk(l), l))
    polymarket_combo_panel(legs)
    st.button("Clear parlay", on_click=lambda: st.session_state.update(parlay={}))
    with st.expander("📋 Copy slip"):
        st.caption("Tap the copy icon — legs, lines, odds and payout, ready to paste.")
        st.code(experience.slip_text(legs, dec=dec, book=book, prob=prob, indep=indep,
                                     detail=detail),
                language=None)
    if not place_first:
        place_bet_ui(legs, dec, book)
    hedge_ui(dec)
    price = f"{american(dec)} at {book}" if book else "no single book offers every leg"
    summary = (f"{len(legs)} legs; app's chance all hit outright {prob:.1%} "
               f"({indep:.1%} if unrelated; {detail['p_no_loss']:.1%} no loss with pushes); fair odds "
               f"{american(detail['fair_dec']) if detail.get('fair_dec') and detail['fair_dec'] > 1 else 'n/a'}; best price {price}"
               + (f"; push-correct edge {detail['ev']:+.1%}" if book and detail["ev"] is not None else "")
               + ("; includes same-game legs" if same_game else ""))
    parlay_chat_section(legs, summary)


def _smart_parlay_builder(rows):
    """Quick Build: 2-8 legs by BetScore / EV in Standard, SGP, or SGPx mode."""
    with st.expander("Quick Build", expanded=False):
        st.caption("Fills the slip from tonight's board using BetScore, then EV. "
                   "Standard keeps one leg per game. SGP stays in one game. SGPx mixes both.")
        n = st.slider("Quick Build legs", 2, 8, 3, key="qb_legs")
        ui_guard.repair_choice_state(st.session_state, "qb_mode", list(prop_lab.PARLAY_MODES), "Standard")
        mode = st.segmented_control("Mode", list(prop_lab.PARLAY_MODES), key="qb_mode",
                                    required=True) or "Standard"
        if st.button("Build slip", key="qb_go", type="primary", width="stretch"):
            scores = {}
            prepared = []
            for row in ui_guard.dict_rows(rows):
                card = pm_ui.prepare(row, window="L10")
                row = dict(row)
                row["bet_score"] = card.get("bet_score")
                prepared.append(row)
                scores[prop_lab._row_score_key(row)] = card.get("bet_score")
            chosen = prop_lab.generate_parlay(prepared, n=n, mode=mode, scores=scores)
            if not chosen:
                st.warning("The board didn't have enough priced props for that build.")
            else:
                st.session_state["parlay"] = {pk(r): r for r in chosen}
                st.session_state.pop("poly_combo_result", None)
                st.rerun()


def _parlay_stake_calculator(legs, dec=None):
    stake = st.number_input("Stake $", min_value=0.0, value=10.0, step=5.0, key="parlay_stake_calc")
    priced = legs
    if dec and dec > 1 and legs:
        # Prefer the slip's combined book price when every leg is offered together.
        result = prop_lab.parlay_payout(
            [{"price": None, "best odds": None}] * 0 + list(legs), stake)
        if result.get("ok"):
            # Combined book decimal overrides the product of leg prices when known.
            payout = stake * dec
            result = {
                "ok": True, "reason": "", "decimal": dec,
                "american": american(dec),
                "breakeven": (1.0 / dec) * 100.0,
                "payout": payout, "profit": payout - stake, "legs": len(legs),
            }
    else:
        result = prop_lab.parlay_payout(priced, stake)
    st.markdown(prop_lab.payout_html(result, stake), unsafe_allow_html=True)


def _american_int(dec):
    """Decimal odds -> American odds as a whole number (+250, -130)."""
    return int(round((dec - 1) * 100)) if dec >= 2 else int(round(-100 / (dec - 1)))



def hedge_ui(dec):
    """Hedge / cash-out calculator for a bet already placed (Parlay tab)."""
    with st.expander("🛡️ Hedge or cash out? — lock in a profit either way"):
        st.caption("Already placed a bet and the other side is priced now? "
                   "This works out the hedge stake that pays the same profit "
                   "whichever way it lands, and whether the book's cash-out "
                   "offer beats it.")
        a, b = st.columns(2)
        stake = a.number_input("Stake you already bet $", min_value=0.0,
                               value=float(bankroll_cfg()["unit_dollars"]),
                               step=5.0, key="hedge_stake")
        orig = b.text_input("Odds you got", key="hedge_orig",
                            value=american(dec) if dec and dec > 1 else "",
                            placeholder="+250")
        c, d = st.columns(2)
        hedge_odds = c.text_input("Hedge odds (other side now)", key="hedge_odds",
                                  placeholder="-110")
        cashout = d.number_input("Cash-out offer $ (optional)", min_value=0.0,
                                 value=0.0, step=5.0, key="hedge_cashout",
                                 help="The total the book would pay you to settle now.")
        if not (stake > 0 and orig.strip() and hedge_odds.strip()):
            st.caption("Fill in your stake, the odds you got, and the hedge odds.")
            return
        m = ease.hedge_math(stake, parse_odds(orig), parse_odds(hedge_odds),
                            cashout=cashout or None)
        if not m:
            st.error("Odds look off. Use American odds like +250 or -130.")
            return
        x, y = st.columns(2)
        x.metric("Bet this on the other side", f"${m['hedge_stake']:,.2f}")
        y.metric("Profit locked in either way", f"${m['locked_profit']:+,.2f}")
        st.caption(f"Without hedging: {m['if_orig_wins_no_hedge']:+,.2f} if your bet "
                   f"wins, {m['if_orig_loses_no_hedge']:+,.2f} if it loses. "
                   "Hedging trades the big win for certainty — it's only worth "
                   "it if the locked number beats what you'd accept.")
        if m["cashout_verdict"]:
            st.success(m["cashout_verdict"])


def _set_stake(key, dollars):
    st.session_state[key] = float(dollars)


def place_bet_ui(legs, dec, book):
    """Record the parlay you're about to bet so it's graded after the games and feeds the learning.

    Only saves it in the app. Nothing is sent to a sportsbook."""
    if not SB_ON:
        st.caption("Turn on Supabase in ⚙️ Settings to save and grade the bets you place.")
        return
    sig = "|".join(sorted(pk(l) for l in legs))
    placed = st.session_state.setdefault("placed_parlays", {})
    if sig in placed:
        st.success(placed[sig])
        return
    st.markdown("**📝 Place bet**: save these legs as a bet you're placing. They're checked against the "
                "box scores after the games (by the next morning), the result shows in 📈 Record, and "
                "every leg feeds the learning. This only records it here; place the bet at your book.")
    stake_key = f"pb_stake_{zlib.crc32(sig.encode())}"
    cfg = bankroll_cfg()
    ladder = ease.stake_ladder(
        cfg, dec=dec if book else None,
        open_exposure=bankroll.exposure(open_exposure_items())["total"])
    if ladder:
        st.caption(f"💵 Stake ladder — tap to fill the stake "
                   f"(1u = ${cfg['unit_dollars']:g}"
                   + ("" if bankroll_saved() else ", default — set yours in ⚙️ Settings")
                   + "):")
        # Rows of 3: six columns stacked into six full-width buttons on a phone.
        _lk = zlib.crc32(sig.encode())
        cols = [c for i in range(0, len(ladder), 3)
                for c in st.container(key=f"btnrow_ladder_{_lk}_{i}").columns(3)[:len(ladder[i:i + 3])]]
        for col, rung in zip(cols, ladder):
            label = f"${rung['dollars']:,.0f}\n{rung['units']:g}u"
            if rung["profit"] is not None:
                label += f"\n+${rung['profit']:,.0f}"
            col.button(label, key=f"pb_ladder_{zlib.crc32(sig.encode())}_{rung['units']}",
                       width="stretch", on_click=_set_stake,
                       args=(stake_key, rung["dollars"]),
                       help=(f"{rung['pct']:.1f}% of bankroll"
                             + (f" — clipped by your {rung['capped']} cap"
                                if rung["capped"] else "")
                             + (f" · pays ${rung['payout']:,.2f}" if rung["payout"] else "")))
    if book and dec and dec > 1:
        st.caption(f"App saw {american(dec)} at {book}. If your book moved, "
                   "fix the odds/book below — one tap saves it unchanged.")
    a, b, c = st.columns(3)
    odds = a.text_input("Odds you got", value=american(dec) if book and dec and dec > 1 else "",
                        placeholder="+250", key=f"pb_odds_{zlib.crc32(sig.encode())}")
    stake = b.number_input("Stake $ (optional)", min_value=0.0, value=0.0, step=5.0,
                           key=stake_key)
    where = c.text_input("Book (optional)", value=book or "", placeholder="FanDuel, Underdog…",
                         key=f"pb_book_{zlib.crc32(sig.encode())}")
    exposure_candidate_warnings(legs, stake)
    parlay_check_ui(legs, parse_odds(odds) if odds.strip() else None)
    go = st.button("📝 Place bet", type="primary", width="stretch",
                   key=f"pb_go_{zlib.crc32(sig.encode())}")
    if not go:
        return
    price = parse_odds(odds) if odds.strip() else None
    if odds.strip() and price is None:
        st.error("Odds look off. Use American odds like +250 or -130, or leave it empty.")
        return
    if price is None and book and dec and dec > 1:
        price = _american_int(dec)
    seen_rows = []
    for l in legs:
        d = dict(l)
        d["seen_price"] = d.get("price")
        d["seen_book"] = d.get("book")
        seen_rows.append(d)
    err = core.save_ticket(seen_rows, price=price, stake=stake or None,
                           book=where.strip() or None, source="parlay",
                           seen_price=_american_int(dec) if book and dec and dec > 1 else None,
                           seen_book=book or None)
    refresh_record()
    if err and not err.startswith(tuple("0123456789")):
        st.error(err)
        return
    placed[sig] = (f"✅ Saved your {len(legs)}-leg bet. It's graded after the games and shows in 📈 Record."
                   + (f" ⚠️ {err}" if err else ""))
    st.rerun()


PARLAY_QS = [
    "Which leg is the weakest link?",
    "Any injury or lineup news that hurts these legs?",
    "Are any of these legs correlated?",
    "Is this worth it at the best price, or should I cut a leg?",
]


def parlay_chat_section(legs, summary):
    st.subheader("💬 Ask about this parlay")
    if not GEMINI_KEY:
        st.info("Add `GEMINI_API_KEY` to the app's secrets (free at aistudio.google.com) to turn on the chat.")
        return
    hist = ui_guard.chat_history(st.session_state.get("parlay_chat"))
    st.session_state["parlay_chat"] = hist
    st.caption("It sees every leg's numbers from the app and searches the web for the latest news.")
    for role, text in hist:
        with st.chat_message("user" if role == "user" else "assistant", avatar="🧑" if role == "user" else "🤖"):
            st.markdown(text)
    ask = None
    if not hist:
        cols = st.columns(2)
        for i, q in enumerate(PARLAY_QS):
            if cols[i % 2].button(q, key=f"pq_{i}", width="stretch"):
                ask = q
    typed = st.chat_input("Ask anything about these legs…", key="parlay_q")
    ask = typed or ask
    if ask:
        with st.chat_message("user", avatar="🧑"):
            st.markdown(ask)
        with st.chat_message("assistant", avatar="🤖"):
            with st.spinner("Checking the legs and the latest news…"):
                try:
                    ans = core.parlay_chat(legs, summary, hist, ask, "/".join(sorted({l.get("sport", "") for l in legs if l.get("sport")})))
                except Exception as e:
                    ans = f"Couldn't reach Gemini: {redact(e)}"
            st.markdown(ans)
        hist = ui_guard.chat_history(hist + [("user", ask), ("model", ans)])
        st.session_state["parlay_chat"] = hist
    if hist and st.button("Clear chat", key="pq_clear"):
        st.session_state.parlay_chat = []
        st.rerun()


def _open_parlay():
    # "section" is the side menu radio's widget key, already
    # instantiated by the time Tonight's Best/Safest buttons run inline,
    # so assigning it here raises StreamlitWidgetAlreadyInstantiatedError
    # (Dec 15 screenshot). Queue the jump instead: the nav block applies
    # pending_section before creating the widget on the rerun. Works from
    # the slip bar's on_click callback too (applied on that same rerun).
    st.session_state.pending_section = "🎰 Parlay"
    st.session_state.last_section = "🎰 Parlay"


def slip_bar():
    """Bet slip pinned to the bottom, with a real button into Parlay."""
    leg_map = ui_guard.parlay_legs(st.session_state.get("parlay"))
    st.session_state["parlay"] = leg_map
    legs = list(leg_map.values())
    if not legs:
        return
    detail = core.parlay_detail(legs, sims=15000)
    prob, book, dec = detail["prob"], detail["book"], detail["dec"]
    price = f" · {american(dec)} at {book}" if book else ""
    # Books shorten same-game parlays; multiplying the legs overstates them.
    same_game = len(legs) != len({l_.get("event_id") for l_ in legs})
    pay = (f'<span class="pay">&#36;10 pays <b>{"up to " if same_game else ""}&#36;{10 * dec:,.2f}</b>'
           f'{" · same-game legs usually pay less, check your book" if same_game else ""}</span>') \
        if dec and dec > 1 else ""
    chips = "".join(f'<i>{_esc((l_.get("player/team") or l_.get("pick") or "").split(" ")[-1])}</i>' for l_ in legs[:6])
    more = f"<i>+{len(legs) - 6}</i>" if len(legs) > 6 else ""
    noloss = (f' · {detail["p_no_loss"]:.0%} no loss'
              if detail["p_no_loss"] > prob + 0.0005 else "")
    st.markdown(H(f'<div class="slip"><span>🎰 <b>{len(legs)}</b> leg{"s" if len(legs) > 1 else ""}</span>'
                  f'<span><b>{prob:.0%}</b> to hit{noloss}{price}</span>{pay}'
                  f'<span class="chips">{chips}{more}</span></div>'), unsafe_allow_html=True)
    if st.session_state.get("section") != "🎰 Parlay":
        a, b = st.columns(2)
        a.button(f"🎰 Open Parlay ({len(legs)} leg{'s' if len(legs) > 1 else ''})",
                 key="slip_open_parlay", on_click=_open_parlay, width="stretch")
        b.button("📝 Place bet", key="slip_place_bet", on_click=_open_place_bet,
                 width="stretch", type="primary",
                 help="Save this slip as a bet you're placing. It's graded after "
                      "the games and feeds the learning. Nothing is sent to a book.")


def _open_place_bet():
    """Slip bar 📝 Place bet: open Parlay with the save form on top."""
    _open_parlay()
    st.session_state.place_bet_first = True


CHECK_NAMES = {
    "proj": "Weighted projection", "l5": "Last 5 games", "l10": "Last 10 games",
    "season": "Season + last season", "venue_home": "Home games", "venue_away": "Away games",
    "venue": "Home/away games", "h2h": "vs tonight's opponent", "env": "Game environment",
    "blowout": "Blowout risk", "rest": "Rest & travel", "return": "Back from injury",
    "mateback": "Teammate returning", "luck": "Shooting luck", "nhlrole": "Ice role",
    "targets": "Target share", "defout": "Opponent missing defenders", "defense": "Opponent defense",
    "volume": "Volume model", "role": "Role change", "weather": "Weather", "starter": "Starting goalie/pitcher",
    "lineup": "Starting lineup", "mates": "Teammates out",
    "permin": "Per-minute rate", "permin_trial": "Per-minute rate (trial)",
    "oppadj": "Opponent-adjusted form", "oppadj_trial": "Opponent-adjusted form (trial)",
    "fresh": "This season's form", "fresh_trial": "This season's form (trial)",
    "stack": "Adjustments together", "stack_trial": "Adjustments together (trial)",
    "skew_trial": "Lopsided curve (trial)", "bell": "Bell curve (comparison)",
}


def check_scores(data):
    """Per stats-model check: how often its lean (over/under 50%) matched the result."""
    per = defaultdict(lambda: [0, 0, 0.0, 0.0])  # picks, right, brier sum, avg prob
    data = ui_guard.dict_rows(data)
    for p in data:
        if p.get("result") not in ("win", "loss") \
                or not isinstance(p.get("model_checks"), dict):
            continue
        hit = p["result"] == "win"
        home = (tkey(p.get("team") or "") == tkey(p.get("home_team") or "")) if p.get("team") else None
        for k, raw_q in p["model_checks"].items():
            q = ui_guard.finite(raw_q, None)
            if q is None or not 0 <= q <= 1 or not isinstance(k, str):
                continue
            if k == "venue" and home is not None:
                k = "venue_home" if home else "venue_away"
            s = per[k]
            s[0] += 1
            s[1] += (q >= 0.5) == hit
            s[2] += (q - hit) ** 2
            s[3] += q
    final = [p for p in data if p.get("result") in ("win", "loss")
             and ui_guard.finite(p.get("model_prob"), None) is not None
             and 0 <= float(p["model_prob"]) <= 1]
    base = (sum((float(p["model_prob"]) >= .5) == (p["result"] == "win") for p in final) / len(final)
            if final else None)
    return per, base, len(final)


def check_accuracy(data):
    st.subheader("🔬 Which checks actually work")
    per, base, n_final = check_scores(data)
    if not per:
        st.caption("Each stats-model check gets scored here once picks that carry the model are graded.")
        return
    st.caption("**Called it right** = the check leaned the right way: above 50% and the bet won, or below 50% "
               "and it lost. 50% is a coin flip. Trust the checks near the top more."
               + (f" The full blended model calls it right **{base:.0%}** of the time ({n_final} picks)." if base else "")
               + " Includes past closing lines the app graded for learning.")
    rows = []
    for k, (n, right, br, _) in per.items():
        rows.append({"Check": CHECK_NAMES.get(k, k), "Picks": n,
                     "Called it right": round(100 * right / n) if n >= 20 else None,
                     "Accuracy score": round(1 - br / n / 0.25, 2) if n >= 20 else None,
                     "Weight now": round(ui_guard.finite(
                         _model().CHECK_W.get(k.split("_")[0], 1.0), 1.0), 2),
                     "_sort": right / n if n >= 20 else -1})
    df = _pd().DataFrame(rows).sort_values(["_sort", "Picks"], ascending=False).drop(columns="_sort")
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "Called it right": st.column_config.ProgressColumn(
            "Called it right", format="%d%%", min_value=0, max_value=100,
            help="Blank until a check has 20 graded picks."),
        "Accuracy score": st.column_config.NumberColumn(
            help="How close its percentages were to what happened. 0 = no better than always saying 50%, "
                 "higher is better, below 0 is worse than a coin flip."),
        "Weight now": st.column_config.NumberColumn(
            help="How much the model currently leans on this check (1.0 = default). The app adjusts this "
                 "automatically once it has 150+ graded picks."),
    })
    good = df[df["Called it right"].notna()]
    if len(good) >= 2:
        top, low = good.iloc[0], good.iloc[-1]
        st.caption(f"Best so far: **{top['Check']}** ({top['Called it right']:.0f}% of {top['Picks']}). "
                   f"Weakest: **{low['Check']}** ({low['Called it right']:.0f}% of {low['Picks']}).")


def tickets_section(league="All"):
    st.subheader("🎟️ My tickets")
    tix = pm_ui.filter_by_league(ui_guard.dict_rows(cached_tickets()), league)
    for t in tix:
        t["legs"] = [l for l in ui_guard.dict_rows(t.get("legs"))
                     if l.get("label") or l.get("market")]
        for l in t["legs"]:
            l.setdefault("label", l.get("selection") or "Leg")
            l.setdefault("market", "")
    if not tix:
        if getattr(core, "TICKETS_ERROR", None):
            st.caption(core.TICKETS_ERROR)
            if league not in (None, "All"):
                return
        if league not in (None, "All"):
            st.caption(f"No {league} tickets.")
            return
        st.caption("No bets saved yet. Add one in My bets → 📸 Add a bet and it shows here, then it's graded "
                   "after the games.")
        return
    done = [t for t in tix if t.get("result") in ("win", "loss")]
    w = sum(t["result"] == "win" for t in done)
    staked = [t for t in done
              if ui_guard.finite(t.get("stake"), None) is not None
              and float(t["stake"]) > 0]
    prof = 0.0
    for t in staked:
        try:
            prof += (float(t["stake"]) * (decimal(t["price"]) - 1)
                     if t["result"] == "win" and t.get("price")
                     else -float(t["stake"]) if t["result"] == "loss" else 0.0)
        except Exception:
            continue
    keys = [str(l_["pick_key"]) for t in tix for l_ in t["legs"]
            if l_.get("pick_key")]

    def _leg_results():
        # Chunked pick_key lookup, memoized by the key set: Record
        # reruns on every tap and this re-read the same results each
        # time. refresh_record() (via cached_tickets.clear) drops it.
        out = {}
        for i in range(0, len(keys), 40):
            chunk = ",".join('"' + k.replace('"', '') + '"' for k in keys[i:i + 40])
            try:
                for p in sb("GET", "props_picks", params={"select": "pick_key,result,market,side,sport",
                                                          "pick_key": f"in.({chunk})", "result": "not.is.null"}) or []:
                    out[p["pick_key"]] = p
            except Exception:
                pass
        return out

    res = _session_memo(("ticket_leg_results", hash(tuple(keys))), 120,
                        _leg_results)
    legs_done = [res[k] for k in keys if k in res and res[k]["result"] in ("win", "loss")]
    lw = sum(p["result"] == "win" for p in legs_done)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Tickets", len(tix), f"{len(tix) - len(done)} open")
    c2.metric("Record", f"{w}-{len(done) - w}" if done else "—")
    c3.metric("Legs hit", f"{lw}/{len(legs_done)}" if legs_done else "—",
              f"{lw / len(legs_done):.0%}" if legs_done else None)
    c4.metric("Profit", f"${prof:+,.2f}" if staked else "—")
    win_burst(tix)
    st.markdown(streak_badge([t["result"] for t in done]), unsafe_allow_html=True)
    pts = []
    for t in staked:
        if not (t.get("graded_at") or t.get("created_at")):
            continue
        try:
            if t["result"] == "win" and not t.get("price"):
                continue  # no price: profit unknown (the Profit total counts it as $0, not a loss)
            pts.append((str(t.get("graded_at") or t.get("created_at")),
                        float(t["stake"]) * (decimal(t["price"]) - 1)
                        if t["result"] == "win" else -float(t["stake"])))
        except Exception:
            continue
    pts.sort(key=lambda x: x[0])
    st.markdown(profit_chart_html(pts), unsafe_allow_html=True)
    for t in tix[:15]:
        lr = t.get("leg_results") or {}
        icon = {"win": "✅", "loss": "❌", "push": "↩️"}.get(t.get("result"), "⏳")
        legs_ = "".join(
            f'<br><span>{ {"win": "✅", "loss": "❌", "push": "↩️", "void": "↩️"}.get(lr.get(l_.get("pick_key")) or (res.get(l_.get("pick_key")) or {}).get("result"), "⏳")} '
            f'{l_["label"]} {l_["market"]}{"" if l_.get("pick_key") else " (not graded)"}</span>' for l_ in t["legs"])
        try:
            when = ts(t["created_at"]).astimezone(LOCAL_TZ).strftime("%b %-d")
        except Exception:
            when = "saved"
        _got = execution.label(t.get("paid_seen_price") or t.get("seen_price"), t.get("paid_price") or t.get("price"),
                               t.get("seen_book"), t.get("book"))
        st.markdown(H(f'<div class="leg"><div>{icon} <b>{len(t["legs"])}-leg</b> {fmt_odds(t.get("paid_price") or t["price"]) if t.get("price") else ""}'
                      f'{" (paid about " + fmt_odds(t["price"]) + " after a push)" if t.get("paid_price") else ""}'
                      f'{" · $" + format(float(t["stake"]), "g") if t.get("stake") else ""} · {when}'
                      f'{"<br><span>" + _got + "</span>" if _got else ""}'
                      f'{legs_}</div></div>'),
                    unsafe_allow_html=True)
    if len(legs_done) >= 5:
        st.markdown("**What your legs say for next week**")
        agg = {}
        for p in legs_done:
            k = (p["sport"], p["market"], p["side"] if p["side"] in ("Over", "Under", "Yes", "No") else "Side")
            a_ = agg.setdefault(k, [0, 0])
            a_[0] += p["result"] == "win"
            a_[1] += 1
        tab = _pd().DataFrame([{"Sport": k[0], "Bet type": f"{k[1]} {k[2]}", "Hit": f"{v[0]}/{v[1]}",
                             "Hit %": round(100 * v[0] / v[1]), "n": v[1]} for k, v in agg.items()])
        st.dataframe(tab.sort_values(["n", "Hit %"], ascending=[False, False]).drop(columns="n"), hide_index=True,
                     width="stretch")
        st.caption("Each leg is also saved as a graded pick, so the learning re-weights its checks with your "
                   "real results. Bet types under about 52% over 20+ legs are worth dropping from parlays.")


def learned_card_html(lines, title="🧠 What it learned"):
    """The 'What it learned' card: one row per thing learning switched on or is still testing."""
    rows = "".join(f'<div class="lr"><b>{_esc(a)}</b><span>{_esc(b)}</span></div>' for a, b in lines)
    return H(f'<div class="learned"><div class="lt">{_esc(title)}</div>{rows}</div>')



@st.cache_data(ttl=600, show_spinner=False, max_entries=1)
def _cached_validation():
    try: rows = core.validation_rows()
    except Exception: rows = []
    # Qualifying closes so Record backtest/signal CLV is real, not n=0
    # (same attach jobs/backtest.py does; diagnostic only).
    try: core.attach_closes(rows)
    except Exception: pass
    import backtest as _bt, model as _m
    return rows, validation.walk_forward(rows), _bt.run(rows, base_weights=_m.BASE_W, gate_ev=2.5)

# ---- Recap: end-of-night scores for every game, every league ----
@st.cache_data(ttl=60, show_spinner=False, max_entries=3)
def _recap_fetch(day_iso):
    """Merged stored finals + live ESPN games for one ET sports night.
    ESPN is free (no odds credits); stored props_game_results covers
    ESPN outages and older nights. Either source failing degrades to
    the other, never an error page."""
    from datetime import date as _date
    day = _date.fromisoformat(day_iso)
    stored = []
    if SB_ON:
        start = datetime(day.year, day.month, day.day, 6, tzinfo=core.LOCAL_TZ)
        end = start + timedelta(days=1)
        try:
            # One night across all leagues is well under Supabase's
            # 1000-row page; list params carry both date bounds.
            rows = core.sb("GET", "props_game_results", params=[
                ("select", "league,espn_event_id,game_date,status,completed,"
                           "home_team,home_abbr,home_score,home_record,"
                           "away_team,away_abbr,away_score,away_record,venue"),
                ("game_date", f"gte.{start.astimezone(timezone.utc).isoformat()}"),
                ("game_date", f"lt.{end.astimezone(timezone.utc).isoformat()}"),
                ("order", "game_date.asc"), ("limit", "1000")])
            stored = [g for g in (feeds.recap_from_stored(r) for r in rows or [])
                      if g and feeds.recap_sports_date(g["start"]) == day]
        except Exception:
            stored = []
    espn_games = []
    for league in feeds.RECAP_LEAGUES:
        path = SPORTS[league][1]
        extra = feeds.RECAP_ESPN_EXTRA.get(league, ())
        for delta in (0, 1):  # after-midnight starts sit on the next board
            board_day = (day + timedelta(days=delta)).strftime("%Y%m%d")
            for event in core._espn_scoreboard(path, board_day, extra):
                game = feeds.recap_from_espn(league, event)
                if game and feeds.recap_sports_date(game["start"]) == day:
                    espn_games.append(game)
    return feeds.merge_recap(stored, espn_games)


def _recap_card(game, markers):
    import html as _html
    esc = lambda v: _html.escape(str(v or ""))
    game = game if isinstance(game, dict) else {}
    state = ui_guard.text(game.get("state"), 30) or "scheduled"
    if state == "scheduled":
        start = game.get("start")
        try:
            when = start.astimezone(core.LOCAL_TZ).strftime("%-I:%M %p ET")
        except Exception:
            when = "Time TBD"
        pill, pill_cls = f"🕐 {when}", "rcap-pre"
    elif state in ("live", "delayed"):
        pill, pill_cls = f"🔴 {game.get('label') or 'Live'}", "rcap-live"
    elif state == "final":
        pill, pill_cls = f"🏁 {game.get('label') or 'Final'}", "rcap-final"
    else:
        pill, pill_cls = f"⏸ {game.get('label') or state.title()}", "rcap-off"
    rows = ""
    for side in ("away", "home"):
        won = game.get("winner") == side
        score = game.get(f"{side}_score")
        score_txt = "—" if score is None or state == "scheduled" else str(score)
        record = game.get(f"{side}_record")
        rows += (f'<div class="rcap-row{" rcap-won" if won else ""}">'
                 f'<span class="rcap-team">{"🏆 " if won else ""}{esc(game.get(side) or side.title())}'
                 f'{" <small>(" + esc(record) + ")</small>" if record else ""}</span>'
                 f'<span class="rcap-score">{score_txt}</span></div>')
    marks = "".join(f'<div class="rcap-mark">{esc(m)}</div>' for m in markers or [])
    venue = (f'<div class="rcap-venue">{esc(game["venue"])}</div>'
             if game.get("venue") else "")
    st.markdown(H(f'<div class="rcap"><div class="rcap-head">'
                  f'<span class="rcap-pill {pill_cls}">{esc(pill)}</span></div>'
                  f'{rows}{venue}{marks}</div>'), unsafe_allow_html=True)


def recap_tab():
    st.subheader("🏁 Game recap")
    st.caption("Every game, every league — who won and the score. "
               "Live scores come from ESPN (free, no odds credits); "
               "finished games also read from your stored game memory.")
    today = feeds.recap_sports_date(datetime.now(timezone.utc))
    day = ui_guard.safe_date(st.session_state.get("recap_day"), today)
    # One row of buttons (stays one row on a phone), date picker under it:
    # mixed with the date input, all four stacked full-width on a phone.
    c1, c2, c3 = st.container(key="btnrow_recap").columns(3)
    if c1.button("← Prev night", width="stretch"):
        day = day - timedelta(days=1)
    if c2.button("Next night →", width="stretch", disabled=day >= today):
        day = day + timedelta(days=1)
    if c3.button("🔄 Refresh", width="stretch"):
        _recap_fetch.clear()
    picked = st.date_input("Night", value=day, max_value=today,
                           label_visibility="collapsed")
    if picked != day:
        day = picked
    st.session_state.recap_day = day
    st.markdown(f"**{day:%A, %B %-d}**" + (" — tonight" if day == today else ""))
    with st.spinner("Loading scores…"):
        games = [g for g in ui_guard.dict_rows(_recap_fetch(day.isoformat()))
             if g.get("league") and (g.get("away") or g.get("home"))]
    if not games:
        st.info("No games found for this night yet. Scores appear here as "
                "games are scheduled, live, and final.")
        return
    counts = feeds.recap_summary(games)
    counts = counts if isinstance(counts, dict) else {}
    cnt = lambda k: int(ui_guard.clamp(counts.get(k), 0, 10 ** 9, 0))
    bits = [f"{cnt('final')} final"]
    if cnt("live"):
        bits.append(f"{cnt('live')} live")
    if cnt("scheduled"):
        bits.append(f"{cnt('scheduled')} still to come")
    if cnt("postponed") or cnt("canceled"):
        bits.append(f"{cnt('postponed') + cnt('canceled')} postponed/canceled")
    st.caption(" · ".join(bits) + f" · {len(games)} games total")
    leagues = [lg for lg in feeds.RECAP_LEAGUES
               if any(g.get("league") == lg for g in games)]
    ui_guard.repair_choice_state(st.session_state, "recap_league",
                                 ["All leagues"] + leagues, "All leagues")
    choice = st.segmented_control("League", ["All leagues"] + leagues,
                                  default="All leagues", key="recap_league",
                                  label_visibility="collapsed")
    # Your PLAY/HIGH picks + placed bets on these games, won/lost when graded.
    markers = {}
    if SB_ON:
        try:
            near = {(day + timedelta(days=d)).isoformat() for d in (-1, 0, 1)}
            picks = [p for p in ui_guard.dict_rows(record_picks())
                     if str(p.get("commence_time") or "")[:10] in near]
            bets = [b for b in ui_guard.dict_rows(cached_bets())
                    if str(b.get("commence_time") or "")[:10] in near]
            markers = feeds.recap_markers(games, picks, bets)
        except Exception:
            markers = {}
    for league in leagues:
        if choice not in (None, "All leagues", league):
            continue
        league_games = [g for g in games if g.get("league") == league]
        name = feeds.RECAP_LEAGUE_NAMES.get(league, league)
        shown, total = ui_guard.cap_rows(league_games, ui_guard.MAX_RECAP_CARDS)
        note = (f"Showing {len(shown)} of {total} games — pick this league "
                "above to narrow the list." if total > len(shown) else "")
        if len(league_games) > 25 and choice in (None, "All leagues"):
            # College slates run 100+ games; expander content still
            # renders, so cap the cards inside it too.
            with st.expander(f"{name} — {len(league_games)} games", expanded=False):
                if note:
                    st.caption(note)
                for game in shown:
                    _recap_card(game, markers.get(id(game)))
        else:
            st.markdown(f"### {name}")
            if note:
                st.caption(note)
            for game in shown:
                _recap_card(game, markers.get(id(game)))


def shadow_likeliest_section():
    """Record tab: the test model's likeliest near-even bets on the saved
    boards. Shown whether or not any live pick is graded yet; never a pick."""
    with st.expander("🧪 Test model's likeliest bets (not picks)"):
        st.caption("What the test model rates most likely on the saved boards, near-even "
                   "book lines only. It is still being graded, so these are not picks and "
                   "never feed Tonight, Parlay or Place bet.")

        def fetch():
            rows = []
            for sp in SPORTS:
                for gv in (boards_cached(sp, limit=20) or {}).values():
                    if not isinstance(gv, dict):
                        continue
                    g = gv.get("game") if isinstance(gv.get("game"), dict) else {}
                    label = (f"{g.get('away_team', '')} @ {g.get('home_team', '')}"
                             if g.get("home_team") else "")
                    rows.extend(core.shadow_likeliest(
                        [{**r, "sport": r.get("sport") or gv.get("sport") or sp,
                          "game": r.get("game") or label}
                         for r in ui_guard.dict_rows(gv.get("rows"))], n=12))
            # Only the compact ranking is kept, so reruns don't reload six
            # sports' boards (the boards memo keeps one sport at a time).
            return core.shadow_likeliest(
                [dict(d, shadow_prob=d["test"], market_prob=d["book"],
                      prob=d["live"]) for d in rows])
        try:
            top = _session_memo(("shadow_top",), 90, fetch)
        except Exception as e:
            top = []
            st.caption(f"Test model list unavailable: {redact(e)}")
        if top:
            st.dataframe([{
                "Sport": d["sport"], "Game": d["game"], "Market": d["market"],
                "Bet": " ".join(dict.fromkeys(str(x) for x in (d["selection"], d["side"], d["point"])
                                              if x not in (None, ""))),
                "Test model %": d["test"],
                "Live model %": "" if d["live"] is None else d["live"],
                "Books %": d["book"],
            } for d in top], hide_index=True, width="stretch")
        else:
            st.caption("No test-model chances on the saved boards yet. They show after the next pull.")


def kinds_section(league="All"):
    """What has been working: the app's highlighted bets by kind (sport,
    market, side, verdict) with W-L, hit rate, what the app said, and ROI
    at the pick's price. Best ROI first; eight or more decided picks."""
    rec = kind_record_cached()
    if not rec:
        return
    _sf = core.learn_mod.LAST_SAFE or {}
    if _sf.get("rule"):
        _t, _h = _sf["train"], _sf["holdout"]
        st.caption(f"🛡️ Lowest-loss search: {core.learn_mod.safe_rule_text(_sf['rule'])} — older nights "
                   f"{_t['loss']:.0%} lost of {_t['n']} ({_t['roi']:+.0%} ROI), newest "
                   + (f"{_h['loss']:.0%} of {_h['n']} ({_h['roi']:+.0%})" if _h.get("loss") is not None else "none")
                   + (". On the board." if _sf.get("adopted") else f". Not on the board yet: {_sf.get('reason')}."))
    st.subheader("📒 What's been working")
    st.caption("Every kind of bet the app has highlighted this season, graded. 'Said' is the average "
               "chance the app gave them; a kind that hits under what it said is one to size down.")
    rows = []
    for (sp, mk, sk, v), x in rec.items():
        if league not in (None, "All") and sp != league:
            continue
        rows.append({"Kind": f"{sp} {mk} {({'Over': 'Overs', 'Under': 'Unders'}).get(sk, sk)}".strip(),
                     "Rated": v, "W-L": f"{x['w']}-{x['l']}", "Hit": round(x["hit"] * 100, 1),
                     "Said": round(x["said"] * 100, 1) if x.get("said") is not None else None,
                     "ROI": round(x["roi"] * 100, 1), "n": x["n"]})
    rows.sort(key=lambda r: (-r["ROI"], -r["n"]))
    if not rows:
        if league not in (None, "All"):
            st.caption(f"No graded {league} kinds yet.")
        return
    st.dataframe(rows[:ui_guard.MAX_TABLE_ROWS], hide_index=True, width="stretch",
                 column_config={"Hit": st.column_config.NumberColumn(format="%.0f%%"),
                                "Said": st.column_config.NumberColumn(format="%.0f%%"),
                                "ROI": st.column_config.NumberColumn(format="%+.0f%%"),
                                "n": st.column_config.NumberColumn("Picks")})


def _graded_league_bar(rows):
    """All plus the leagues on these graded bets. Default All."""
    opts = pm_ui.graded_league_options(rows)
    if len(opts) < 2:
        return "All"
    ui_guard.repair_choice_state(st.session_state, "graded_league", opts, "All")
    with st.container(key="graded_league_bar"):
        picked = st.segmented_control(
            "League", opts, key="graded_league",
            label_visibility="collapsed", required=True)
    if picked not in opts:
        picked = "All"
    if picked != "All":
        st.caption(f"{picked} only — record, win %, profit, units, ROI, and the profit curve "
                   "follow this league.")
    return picked


def system_builder_tab():
    """Competitor-inspired rule builder over the app's own graded picks."""
    st.subheader("🧪 Prop system builder")
    st.caption("Build a repeatable filter and see how the app's recorded picks performed. "
               "Only graded picks with a pre-game board timestamp and valid odds count.")
    if not SB_ON:
        st.info("Connect Supabase in Settings to load your graded pick history.")
        return
    try:
        rows = ui_guard.dict_rows(record_picks())
    except Exception as e:
        st.error(f"Couldn't load pick history: {plain_db_error(e, 'pick history')}")
        return
    usable, excluded = system_builder.point_in_time(rows)
    if not usable:
        st.info("No eligible graded picks yet. The system builder needs saved outcomes, "
                "a pre-game board timestamp and the price you recorded.")
        skipped = sum(excluded.values())
        st.caption(f"{skipped:,} saved rows were excluded because timestamps, prices, or graded outcomes were missing, or the pick was recorded after tip.")
        return

    sports = ["All"] + sorted({str(r.get("sport") or "").upper()
                               for r in usable if r.get("sport")})
    markets = ["All"] + sorted({str(r.get("market") or "")
                                for r in usable if r.get("market")})
    verdicts = ["All"] + sorted({str(r.get("verdict") or "").upper()
                                 for r in usable if r.get("verdict")})
    a, b = st.columns(2)
    picked_sport = a.selectbox("League", sports, key="sys_sport")
    picked_market = b.selectbox("Market", markets, key="sys_market")
    c, d = st.columns(2)
    picked_verdict = c.selectbox("Rating", verdicts, key="sys_verdict")
    picked_side = d.selectbox("Side", ["All", "Over", "Under"], key="sys_side")
    e, f = st.columns(2)
    min_prob = e.slider("Minimum recorded probability", 0, 95, 50, 5,
                        key="sys_min_prob") / 100.0
    days = f.selectbox("History window", [0, 30, 90, 180, 365],
                       format_func=lambda x: "All available" if x == 0 else f"Last {x} days",
                       key="sys_days")
    report = system_builder.evaluate(
        rows, sport=picked_sport, market=picked_market,
        verdict=picked_verdict, side=picked_side,
        min_prob=min_prob, days=days)
    st.divider()
    st.caption(f"System: {picked_sport} · {picked_market} · {picked_verdict} · "
               f"{picked_side} · probability ≥ {min_prob:.0%}")
    n = report["n"]
    if n:
        c1, c2 = st.columns(2)
        c1.metric("Graded picks", f"{n:,}", f"{report['wins']}-{report['losses']}")
        c2.metric("Hit rate", f"{report['hit_rate']:.1%}")
        c3, c4 = st.columns(2)
        c3.metric("Flat 1u ROI", f"{report['roi']:+.1%}")
        c4.metric("Profit", f"{report['profit_units']:+.2f}u")
        avg_prob = report.get("avg_prob")
        brier = report.get("brier")
        st.caption(f"Sample: {report['sample_strength']} · "
                   f"Average recorded chance: {avg_prob:.1%} · "
                   f"Brier score: {brier:.4f} (lower is better)")
        holdout = report.get("holdout") or {}
        st.subheader("🧪 Out-of-sample check")
        if holdout.get("available"):
            train, test = holdout["train"], holdout["test"]
            st.caption(f"{holdout['split']} · test window: "
                       f"{str(holdout['test_start'])[:10]} to "
                       f"{str(holdout['test_end'])[:10]}")
            h1, h2, h3 = st.columns(3)
            h1.metric("Earlier sample", f"{train['wins']}-{train['losses']}",
                      f"{train['hit_rate']:.1%} hit rate")
            h2.metric("Later holdout", f"{test['wins']}-{test['losses']}",
                      f"{test['hit_rate']:.1%} hit rate")
            h3.metric("Holdout ROI", f"{test['roi']:+.1%}",
                      f"Brier {test['brier']:.3f}")
            st.caption("The later sample is held out chronologically by game start. "
                       "It is a reality check, not proof of future performance; "
                       "small holdouts remain noisy.")
        else:
            st.info(f"Out-of-sample check unavailable: {holdout.get('reason', 'Not enough data.')}")
        if report.get("calibration"):
            calibration_rows = [{
                "Probability band": bucket["Probability band"],
                "Picks": bucket["Picks"],
                "Average chance": f"{bucket['Average chance']:.1%}",
                "Actual hit rate": f"{bucket['Actual hit rate']:.1%}",
            } for bucket in report["calibration"]]
            with st.expander("Probability calibration", expanded=False):
                st.caption("Compare the app's recorded confidence with outcomes. "
                           "Treat small buckets as descriptive only.")
                st.dataframe(_pd().DataFrame(calibration_rows), hide_index=True,
                             width="stretch")
        if n < 30:
            st.warning("Fewer than 30 picks: this is a very small sample, not evidence of an edge.")
        elif n < 100:
            st.info("Developing sample. Keep collecting results before trusting the ROI.")
        else:
            st.caption("Historical results are descriptive, not a guarantee of future performance.")
        display = []
        for r in report["rows"][-30:][::-1]:
            display.append({
                # Eastern date: a 7 PM tip is 00:00Z on the next UTC date.
                "Date": learn_mod._night(r.get("commence_time")) or str(r.get("commence_time") or "")[:10],
                "Player / team": r.get("selection") or r.get("team") or "—",
                "Prop": f"{r.get('side') or '—'} {r.get('point') if r.get('point') is not None else '—'} {r.get('market') or ''}".strip(),
                "Odds": r.get("price"),
                "Chance": (f"{system_builder._prob(r.get('p_canonical') or r.get('p_cal') or r.get('prob') or r.get('market_prob')):.1%}"
                           if system_builder._prob(r.get('p_canonical') or r.get('p_cal') or r.get('prob') or r.get('market_prob')) is not None
                           else "—"),
                "Result": "Win" if r.get("_system_win") else "Loss",
            })
        with st.expander("Recent graded picks", expanded=False):
            st.dataframe(_pd().DataFrame(display), hide_index=True, width="stretch")
    else:
        st.info("No graded picks match these rules. Widen the filters or use a longer history window.")
    skipped = sum(excluded.values())
    st.caption(f"Data quality: {len(usable):,} eligible historical picks · "
               f"{excluded.get('push', 0):,} pushes/ties and {excluded.get('void', 0):,} void/refunds "
               f"excluded from win rate and ROI · "
               f"{skipped - excluded.get('push', 0) - excluded.get('void', 0):,} other rows "
               "excluded for missing timestamps/outcomes/prices or recorded after tip. "
               "This tests your saved picks, not every possible player prop in past seasons.")

def kalshi_sync_panel(key_prefix="kalshi_sync"):
    """Read-only Kalshi fill sync, true-fill CLV, and Sell vs Hold advice."""
    import kalshi_portfolio as kp
    st.subheader("Kalshi fills")
    status = kp.setup_status()
    if not status.get("configured"):
        st.caption(status.get("hint") or kp.SETUP_HINT)
        st.button("Sync Kalshi Bets", key=f"{key_prefix}_btn", disabled=True)
        return
    if st.button("Sync Kalshi Bets", key=f"{key_prefix}_btn"):
        with st.spinner("Reading Kalshi fills, positions, and settlements…"):
            result = core.sync_kalshi_bets()
        if not result.get("ok"):
            st.warning(result.get("hint") or "Kalshi sync failed.")
        else:
            st.success(f"Synced {result.get('added', 0)} new fill(s). Read-only: no orders were placed.")
            st.session_state[f"{key_prefix}_last"] = result
    store = kp.load_store()
    bets = store.get("bets") or []
    if bets:
        try:
            clv = core.kalshi_true_fill_clv(bets)
        except Exception:
            clv = {}
        if isinstance(clv, dict) and clv.get("n"):
            st.caption(f"True-fill CLV: {clv['avg']:+.1f}¢ on {clv['n']} synced fill(s) "
                       f"({(clv.get('beat') or 0):.0%} beat the close).")
        show = [{
            "ticker": b.get("kalshi_ticker"),
            "fill ¢": b.get("fill_cents"),
            "fee $": b.get("fill_fee"),
            "maker/taker": "taker" if b.get("is_taker") else "maker",
            "contracts": b.get("contracts"),
            "result": b.get("result") or "open",
        } for b in bets[:40]]
        st.dataframe(show, hide_index=True, width="stretch")
    positions = store.get("positions") or []
    if positions:
        quotes = []
        try:
            import kalshi_client as kc
            for pos in positions[:12]:
                q = kc.fetch_market(pos.get("ticker"))
                if q:
                    quotes.append(q)
        except Exception:
            quotes = []
        board_rows = []
        try:
            boards = boards_cached(sport, limit=20) if "boards_cached" in globals() else {}
            if isinstance(boards, dict):
                for gv in boards.values():
                    if isinstance(gv, dict):
                        board_rows.extend(gv.get("rows") or [])
        except Exception:
            board_rows = []
        live_fairs = {}
        try:
            import live_scores
            path = (SPORTS.get(sport) or (None, None))[1]
            if path:
                games = live_scores.parse_games(live_scores.scoreboard(
                    path, None if sport == "NFL" else live_scores.sports_day()))
                in_ids = {str(g.get("id")) for g in games if g.get("state") == "in"}
                if in_ids:
                    import bsim_wire as wire
                    tried = 0
                    for row in board_rows:
                        if tried >= 4:
                            break
                        if str(row.get("event_id") or "") not in in_ids:
                            continue
                        k = row.get("kalshi") if isinstance(row.get("kalshi"), dict) else {}
                        ticker = k.get("ticker")
                        if not ticker:
                            continue
                        tried += 1
                        packed = wire.live_resim_board(sport, {
                            "state": "in",
                            "id": row.get("event_id"),
                            "home": {"name": row.get("home") or row.get("home_team")},
                            "away": {"name": row.get("away") or row.get("away_team")},
                        }, rows=[row], demo=False)
                        for item in (packed.get("props") or []) if isinstance(packed, dict) else []:
                            if item.get("prob") is not None:
                                live_fairs[ticker] = item.get("prob")
        except Exception:
            live_fairs = {}
        advice = core.kalshi_position_advice(positions, quotes=quotes, board_rows=board_rows,
                                             live_fairs=live_fairs)
        rows = []
        for item in advice:
            adv = item.get("advice") or {}
            rows.append({
                "ticker": item.get("ticker"),
                "contracts": item.get("contracts"),
                "cost basis": item.get("cost_basis"),
                "Sell vs Hold": (adv.get("action") or "—") + (
                    " · experimental" if adv.get("experimental") else " · advisory"),
                "note": adv.get("label") or "",
            })
        if rows:
            st.caption("Sell vs Hold is advisory. In-game numbers are experimental.")
            st.dataframe(rows, hide_index=True, width="stretch")


def track_record():
    kalshi_sync_panel("record_kalshi")
    # Rarely used: folded so the record itself is the first thing on the page.
    with st.expander("📥 Import a picks log (CSV)"):
        ui_panels.import_picks(core.save_imported_picks if core.SB_ON else None)
    if st.session_state.get("imported_picks") and not core.SB_ON:
        pass  # the importer already drew the ROI panel
    if not SB_ON:
        st.info("Add `SUPABASE_URL` and `SUPABASE_KEY` to your Streamlit secrets to turn on "
                "line movement and the track record. A CSV import above still shows ROI.")
        return
    if st.button("Grade finished picks and bets"):
        with st.spinner("Checking final scores and box scores…"):
            g_, n_ = core.grade_boards()
            n_picks = grade_pending(200) + grade_pending(300, oldest_first=True)
            st.toast(f"Graded {n_picks} picks, {grade_bets()} bets and {core.grade_tickets()} tickets, "
                     f"plus {n_:,} bets from {g_} finished game boards for learning")
            refresh_record()
    try:
        _bet_rows = ui_guard.dict_rows(cached_bets())
    except Exception:
        _bet_rows = []
    try:
        _pick_rows = ui_guard.dict_rows(record_picks())
    except Exception:
        _pick_rows = []
    _rec_league = _graded_league_bar(_bet_rows + _pick_rows)
    scoreboard_section(_rec_league)
    closing_line_section(pm_ui.filter_by_league(_bet_rows, _rec_league),
                         pm_ui.filter_by_league(ui_guard.dict_rows(cached_tickets()), _rec_league))
    bankroll_record_section(_rec_league)
    kinds_section(_rec_league)
    tickets_section(_rec_league)

    _league_bets = pm_ui.filter_by_league(_bet_rows, _rec_league)
    _league_tix = pm_ui.filter_by_league(ui_guard.dict_rows(cached_tickets()), _rec_league)
    try:
        _exec = execution.summary(_league_bets, _league_tix)
    except Exception:
        _exec = {}
    if isinstance(_exec, dict) and _exec.get("n"):
        st.subheader("🎯 Price you got vs price the app saw")
        c1, c2, c3 = st.columns(3)
        c1.metric("Avg slippage", f"{_exec['avg_pp']:+.1f} pts",
                  help="Stake-weighted. Positive = you got better prices "
                       "than the app showed; negative = the book moved "
                       "against you before you bet.")
        c2.metric("Better / same / worse",
                  f"{_exec['beat']} / {_exec['matched']} / {_exec['worse']}",
                  f"{_exec['n']} bets with both prices")
        c3.metric("Slippage profit", f"${_exec['profit_delta']:+,.2f}",
                  help="Graded profit at the price you got, minus what "
                       "the app-seen price would have paid.")
    st.subheader("💵 My bets")
    bets = _pd().DataFrame(_league_bets)
    if bets.empty:
        if _rec_league not in (None, "All"):
            st.caption(f"No {_rec_league} bets logged.")
        else:
            st.caption("Tap **💵 Placed it** on any card to log a bet you actually made.")
    else:
        for col in ("stake", "price", "result"):
            if col not in bets:
                bets[col] = None
        bets["stake"] = _pd().to_numeric(bets["stake"], errors="coerce").fillna(0.0)
        bets.loc[~bets["stake"].apply(lambda x: ui_guard.finite(x, None) is not None),
                 "stake"] = 0.0
        done_b = bets[bets["result"].isin(["win", "loss", "push", "void"])].copy()
        def _bet_profit(b):
            try:
                return (b["stake"] * (decimal(b["price"]) - 1)
                        if b["result"] == "win" and b.get("price")
                        else -b["stake"] if b["result"] == "loss" else 0.0)
            except Exception:
                return 0.0
        done_b["profit"] = done_b.apply(_bet_profit, axis=1)
        # ROI's base: settled stakes only (a push or void risked nothing that
        # counts), and a win with no price isn't known profit either.
        done_b["roi_stake"] = done_b.apply(
            lambda b: b["stake"] if b["result"] == "loss"
            or (b["result"] == "win" and pm_ui.decimal_odds(b.get("price")) is not None) else 0.0,
            axis=1)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Bets", len(bets), f"{len(bets) - len(done_b)} open")
        c2.metric("Staked", f"${bets['stake'].sum():,.0f}")
        pl = done_b["profit"].sum() if len(done_b) else 0.0
        c3.metric("Profit", f"${pl:+,.2f}")
        staked_done = done_b["roi_stake"].sum() if len(done_b) else 0.0
        c4.metric("ROI", f"{pl / staked_done:+.1%}" if staked_done else "—")
        _ts = pm_ui.tracker_stats(done_b.to_dict("records"))
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Record", _ts["record"] or "0-0")
        r2.metric("Win %", "—" if _ts["win_pct"] is None else f"{_ts['win_pct']:.1%}")
        r3.metric("Units", f"{_ts['units']:+.2f}u", help="1 unit on every graded bet at the price you logged.")
        r4.metric("Graded", f"{_ts['wins'] + _ts['losses'] + _ts['pushes']}")
        st.markdown(pm_ui.profit_svg(_ts["curve"]), unsafe_allow_html=True)
        _cols = ["sport", "game", "market", "selection", "side", "point", "seen_price", "price", "book", "stake", "result"]
        show_b = bets[[c for c in _cols if c in bets.columns]].copy()
        show_b = show_b.rename(columns={"seen_price": "app saw", "price": "you got"})
        if "result" not in show_b:
            show_b["result"] = "open"
        show_b["result"] = show_b["result"].fillna("open")
        if len(show_b) > ui_guard.MAX_TABLE_ROWS:
            st.caption(f"Showing the newest {ui_guard.MAX_TABLE_ROWS} of "
                       f"{len(show_b)} bets in this table.")
        st.dataframe(show_b.head(ui_guard.MAX_TABLE_ROWS),
                     hide_index=True, width="stretch")
        try:
            import ui_wave1
            ui_wave1.diagnostics_block(_league_bets, title="Record diagnostics")
        except Exception:
            pass
    try:
        tend = experience.tendencies(_league_bets, _league_tix)
        if tend["n"] or tend.get("n_legs"):
            st.subheader("🧭 Your tendencies")
            st.caption("From bets you actually placed — small samples are labeled, not judged.")
            for title, rows_ in (("By sport", tend["by_sport"]), ("By market", tend["by_market"])):
                if rows_:
                    st.caption(title)
                    st.dataframe(_pd().DataFrame([{
                        "": x.get("name", ""), "Record": f"{x.get('w', 0)}-{int(ui_guard.clamp(x.get('n'), 0, 10**9, 0)) - int(ui_guard.clamp(x.get('w'), 0, 10**9, 0))}",
                        "Hit %": f"{float(x['hit']):.0%}" if ui_guard.finite(x.get("hit"), None) is not None else "—",
                        "ROI": f"{float(x['roi']):+.0%}" if ui_guard.finite(x.get("roi"), None) is not None else "—",
                        "Read": x.get("read", "")}
                       for x in ui_guard.dict_rows(rows_, cap=ui_guard.MAX_TABLE_ROWS)]),
                    hide_index=True, width="stretch")
    except Exception:
        pass

    shadow_likeliest_section()
    try:
        data = ui_guard.dict_rows(record_picks())
    except Exception as e:
        st.error(f"Couldn't load picks: {redact(e)}")
        return
    st.subheader("🤖 The app's picks")
    if not data:
        st.info("No picks logged yet. Every highlighted pick is saved automatically, then "
                "graded after the game.")
        return
    df = _pd().DataFrame(data)
    for col in ("prob", "result", "verdict", "price", "market",
                "commence_time", "id", "game", "selection", "side", "point"):
        if col not in df:
            df[col] = None
    df["prob"] = _pd().to_numeric(df["prob"], errors="coerce")
    # Stored prob is a 0-1 share; tolerate percent rows from older saves.
    df.loc[df["prob"] > 1, "prob"] = df.loc[df["prob"] > 1, "prob"] / 100
    df = df[df["prob"].between(0, 1)]
    if _rec_league not in (None, "All") and "sport" in df.columns:
        df = df[df["sport"].fillna("").astype(str) == _rec_league]
    if df.empty:
        if _rec_league not in (None, "All"):
            st.info(f"No graded {_rec_league} picks in this record.")
        else:
            st.info("No usable picks logged yet — saved rows are missing "
                    "probabilities.")
        return
    hist = df[df["verdict"] == "HIST"]
    if len(hist):
        st.caption(f"🧠 {hist['result'].isin(['win', 'loss']).sum():,} past closing lines are used for "
                   "learning only — not counted below.")
    df = df[df["verdict"] != "HIST"]
    done = df[df["result"].isin(["win", "loss"])].copy()
    # Above the win/loss block so a league with only pushes still shows them.
    _pts = pm_ui.tracker_stats(df[df["result"].isin(["win", "loss", "push"])].to_dict("records"))
    if _pts["wins"] or _pts["losses"] or _pts["pushes"]:
        _win = "—" if _pts["win_pct"] is None else f"{_pts['win_pct']:.1%}"
        st.caption(f"Record {_pts['record'] or '0-0'} · win {_win} · {_pts['units']:+.2f}u flat")

    if len(done):
        done["hit"] = (done["result"] == "win").astype(int)
        def _pick_profit(r):
            # No usable price: left out on both sides (a no-price loss used to
            # count -1 while a no-price win was dropped, dragging ROI down).
            try:
                d = decimal(r["price"]) if r.get("price") is not None else None
            except Exception:
                d = None
            if d is None or not ui_guard.finite(d, None) or d <= 1:
                return float("nan")
            return d - 1 if r["hit"] else -1.0
        done["profit"] = done.apply(_pick_profit, axis=1)
        brier = ((done["prob"] - done["hit"]) ** 2).mean()
        c1, c2, c3, c4 = st.container(key="metricrow_picks").columns(4)
        c1.metric("Graded picks", len(done))
        c2.metric("Hit rate", f"{done['hit'].mean():.0%}", f"expected {done['prob'].mean():.0%}")
        c3.metric("ROI (1u flat)", f"{done['profit'].mean():+.1%}")
        c4.metric("Brier score", f"{brier:.3f}", help="Lower = more accurate. 0.25 = coin flip.")
        if "verdict" in done and done["verdict"].notna().any():
            byv = done[done["verdict"].notna()].groupby("verdict").agg(
                picks=("hit", "size"), hit_rate=("hit", "mean"), roi=("profit", "mean"))
            st.caption("By highlight")
            byv = byv.reset_index().rename(columns={"verdict": "Rated", "picks": "Picks",
                                                    "hit_rate": "Hit rate", "roi": "ROI"})
            st.dataframe(byv.style.format({"Hit rate": "{:.0%}", "ROI": "{:+.1%}"}),
                         width="stretch", hide_index=True)
        try:
            # Running profit: 1 unit on every graded highlighted pick
            # (PLAY/HIGH), by sport. The whole board is learning data,
            # not bets, so it stays out of the money line.
            _hl = done[done["verdict"].isin(["PLAY", "HIGH"])] if "verdict" in done else done
            _days, _series = ui_panels.profit_by_day(_hl.to_dict("records"), days=60)
            if _days and len(_days) >= 2:
                st.subheader("📈 Profit over time")
                _league_note = "" if _rec_league in (None, "All") else f", {_rec_league} only"
                st.caption("1 unit on every graded PLAY and HIGH pick at the price the app saw, "
                           f"last 60 days{_league_note}.")
                _pf = _pd().DataFrame(_series, index=_pd().to_datetime(_days))
                st.line_chart(_pf, y_label="Units", height=260)
                _tot = sum(v[-1] for v in _series.values())
                _who = "All sports" if _rec_league in (None, "All") else _rec_league
                st.caption(f"{_who} together: {_tot:+.1f} units in the last 60 days.")
        except Exception:
            pass

        clv = cached_clv(done.head(400).to_dict("records"))
        if clv and clv.get("n"):
            c1, c2, c3 = st.columns(3)
            c1.metric("Model CLV (vs seen price)", f"{clv['avg']:+.1f} pts",
                      help="Fair chance at a qualifying close (last pull within 90m of start), "
                           "minus the chance implied by the price you got.")
            c2.metric("Beat the close", f"{clv['beat']:.0%}")
            cov = f" ({clv['coverage']:.0%} of {clv['eligible']})" if clv.get("coverage") is not None else ""
            c3.metric("Picks with a closing price", f"{clv['n']}{cov}")
        elif clv:
            st.caption(f"No qualifying closing prices yet (0 of {clv.get('eligible', 0)} eligible; "
                       "a close must be within 90m of start).")
        kclv = core.kalshi_clv(done.head(2000).to_dict("records")) if "event_id" in done.columns else None
        if kclv and kclv.get("n"):
            cov = f", {kclv['coverage']:.0%} coverage" if kclv.get("coverage") is not None else ""
            st.caption(f"Kalshi CLV: {kclv['avg']:+.1f}¢ on average "
                       f"({kclv['beat']:.0%} beat the closing ask, {kclv['n']} picks{cov}).")

        try:
            aut = experience.autopsy(done.head(2000).to_dict("records"))
            if aut["items"]:
                st.subheader("🔎 Post-game autopsy")
                st.caption("Why recent losses lost: " + " · ".join(
                    f"{k} ×{v}" for k, v in sorted(aut["counts"].items(), key=lambda x: -x[1])))
                # One line per cause, not per loss: eight rows of the same two reasons read as noise.
                by_cause = {}
                for it in aut["items"][:12]:
                    if isinstance(it, dict):
                        by_cause.setdefault((it.get("cause"), it.get("why")), []).append(it.get("label"))
                for (cause, why), labels in by_cause.items():
                    names = ", ".join(_esc(str(x)) for x in labels[:5]) + (
                        f" +{len(labels) - 5} more" if len(labels) > 5 else "")
                    st.markdown(H(f'<div class="aut"><div class="aut-h">❌ {_esc(str(cause).capitalize())} · '
                                  f'{len(labels)}</div><div class="aut-w">{_esc(str(why))}</div>'
                                  f'<div class="aut-n">{names}</div></div>'), unsafe_allow_html=True)
        except Exception:
            pass
        accuracy_check_panel()
        over_lean_panel()
        st.subheader("Calibration")
        st.caption("If the chances are accurate, the dots sit on the green line.")
        done["bucket"] = _pd().cut(done["prob"], [0, .4, .5, .55, .6, .65, .7, .75, .8, 1.0])
        cal = done.groupby("bucket", observed=True).agg(
            picks=("hit", "size"), predicted=("prob", "mean"), actual=("hit", "mean"))
        cal.index = cal.index.astype(str)
        st.markdown(ui_panels.calibration_svg(
            list(cal.index.astype(str)),
            [float(x) for x in cal["predicted"]],
            [float(x) for x in cal["actual"]]), unsafe_allow_html=True)

        st.subheader("By market")
        done["market"] = done["market"].fillna("Unknown").astype(str)
        bym = done.groupby("market").agg(picks=("hit", "size"), predicted=("prob", "mean"),
                                         actual=("hit", "mean"), roi=("profit", "mean"))
        bym = bym.reset_index().rename(columns={"market": "Market", "picks": "Picks",
                                                "predicted": "App said", "actual": "Hit", "roi": "ROI"})
        st.dataframe(bym.style.format({"App said": "{:.0%}", "Hit": "{:.0%}", "ROI": "{:+.1%}"}),
                     width="stretch", hide_index=True)

        check_accuracy(data)

        # The validation numbers are for checking the model, not for picking bets: they sit in
        # one closed section instead of a long run of statistics on the Record page.
        _val_box = st.expander("🔬 Validation details (walk-forward, backtest, calibration fits)")
        _shown_lines = set()

        def _val_line(text):
            if text not in _shown_lines:      # the steam/stale line came from two reports
                _shown_lines.add(text)
                _val_box.caption(text)
        with _val_box:
            try:
                # Whole-board outcomes, not just highlighted picks: scoring
                # PLAY/HIGH only would measure the selection, not calibration.
                vrows, vrep, _bt_cached = _cached_validation()
                if not vrows:
                    vrep = validation.walk_forward(done.to_dict("records"))
                for line in validation.report_lines(vrep):
                    _val_line(line)
                if isinstance(vrep, dict) and vrep.get("folds"):
                    st.dataframe(_pd().DataFrame(ui_guard.dict_rows(
                        vrep["folds"], cap=ui_guard.MAX_TABLE_ROWS)),
                        hide_index=True, width="stretch")
                if vrep.get("by_verdict"):
                    st.caption("By verdict (whole board; BOARD = unhighlighted outcomes)")
                    st.dataframe(_pd().DataFrame(
                        [{"verdict": k, "n": v["n"], "predicted": v.get("predicted"),
                          "actual": v.get("actual"),
                          "actual_ci95": (f"{float(v['actual_ci95'][0]):.0%}-{float(v['actual_ci95'][1]):.0%}"
                                          if isinstance(v.get("actual_ci95"), (list, tuple))
                                          and len(v["actual_ci95"]) == 2
                                          and all(ui_guard.finite(x, None) is not None
                                                  for x in v["actual_ci95"]) else None),
                          "ece": v.get("ece"), "brier": v.get("brier"),
                          "log_loss": v.get("log_loss")}
                         for k, v in vrep["by_verdict"].items()]),
                        hide_index=True, width="stretch")
                if vrep.get("by_price_bucket"):
                    st.caption("By price bucket")
                    st.dataframe(_pd().DataFrame(
                        [{"bucket": k, **{kk: vv for kk, vv in v.items() if kk != "reliability"}}
                         for k, v in vrep["by_price_bucket"].items()]),
                        hide_index=True, width="stretch")
                # Same-pick app-vs-market breakdowns: show sample size and
                # uncertainty so thin segments cannot masquerade as edges.
                for title, key in (("App vs market by sport", "market_by_sport"),
                                   ("App vs market by prop market", "market_by_market")):
                    groups = vrep.get(key) or {}
                    rows = []
                    for group, item in groups.items():
                        if not isinstance(item, dict) or not item.get("n"):
                            continue
                        ll_ci = item.get("delta_log_loss_ci95")
                        br_ci = item.get("delta_brier_ci95")
                        rows.append({
                            "Group": group, "Paired rows": item.get("n"),
                            "Games": item.get("games", 0),
                            "Δ log-loss": item.get("delta_log_loss"),
                            "Δ Brier": item.get("delta_brier"),
                            "Log-loss 95% CI": (f"{ll_ci[0]:+.3f} to {ll_ci[1]:+.3f}"
                                                if isinstance(ll_ci, (list, tuple)) and len(ll_ci) == 2 else "—"),
                            "Brier 95% CI": (f"{br_ci[0]:+.3f} to {br_ci[1]:+.3f}"
                                             if isinstance(br_ci, (list, tuple)) and len(br_ci) == 2 else "—"),
                            "Evidence": item.get("evidence", "inconclusive"),
                            "Sample": "Low" if item.get("games", 0) < 30 else "—"
                        })
                    if rows:
                        st.caption(title + " · negative deltas favor the app · intervals are clustered by game")
                        st.dataframe(_pd().DataFrame(rows), hide_index=True, width="stretch")
            except Exception as e:
                st.caption(f"Validation unavailable: {redact(e)}")
            try:
                import backtest as backtest_mod
                import model as model_mod
                import sim_cal as sim_cal_mod
                for line in sim_cal_mod.report_lines(
                        sim_cal_mod.load_from_setting(core.setting)):
                    _val_line(line)
                bt = _bt_cached if vrows else backtest_mod.run(
                    done.to_dict("records"), base_weights=model_mod.BASE_W, gate_ev=2.5)
                for line in backtest_mod.report_lines(bt):
                    _val_line(line)
            except Exception as e:
                st.caption(f"Backtest unavailable: {redact(e)}")

        st.subheader("🧠 What the app has learned")
        import time as _t
        if _t.time() - st.session_state.get("_learn_at", 0) > 3600:
            st.session_state["_learn_n"] = core.learn()
            st.session_state["_learn_at"] = _t.time()
        n = st.session_state.get("_learn_n", 0)
        st.markdown(learned_card_html(core.learn_summary()), unsafe_allow_html=True)
        st.caption(core.learn_mod.blend_line())
        for _ln in (core.flagged_line(), core.learned_by_line()):
            if _ln:
                st.caption(_ln)
        try:
            _train_lines = core.training_report()
        except Exception as e:
            _train_lines = []
            st.caption(f"Training report unavailable: {redact(e)}")
        if _train_lines:
            st.subheader("📊 Training report")
            st.caption("How the newest graded bets score, player props and team props apart. "
                       "It refreshes each time the app learns.")
            st.markdown(learned_card_html(_train_lines, "📊 Newest graded bets"),
                        unsafe_allow_html=True)
        wf = core.learn_mod.LAST_WF
        if n < 150:
            st.caption(f"{n} graded picks so far. Book weights wait for 150. "
                       f"Probabilities are calibrated per sport and market as soon as a bucket has results, "
                       f"shrunk toward the market while the sample is small. "
                       f"Check weights: {wf.get('reason') or 'not run'}.")
        else:
            if core.LEARNED_WEIGHT:
                st.caption("Book weights from their accuracy on your graded picks (1.0 = unchanged):")
                st.dataframe(_pd().DataFrame([{"Book": b, "Weight": round(w, 2)} for b, w in
                                           sorted(core.LEARNED_WEIGHT.items(), key=lambda x: -x[1])]),
                             hide_index=True, width="stretch")
    else:
        st.info("No graded picks yet - check back after games finish.")

    st.subheader("Needs a manual grade")
    commence = _pd().to_datetime(df["commence_time"], utc=True, errors="coerce")
    past = df[df["result"].isna() & commence.notna()
              & (commence < _pd().Timestamp.now(tz="UTC") - _pd().Timedelta(hours=4))]
    if past.empty:
        st.caption("Nothing waiting.")
        return
    st.caption("Auto-grading couldn't settle these (e.g. Total Bases, or a name mismatch).")
    if len(past) > ui_guard.MAX_TABLE_ROWS:
        st.caption(f"Showing {ui_guard.MAX_TABLE_ROWS} of {len(past)} waiting "
                   "picks — grade these and the rest will surface.")
    past = past.head(ui_guard.MAX_TABLE_ROWS)
    edit = st.data_editor(
        past[["id", "game", "market", "selection", "side", "point", "result"]].assign(
            result=past["result"].fillna("")),
        column_config={"result": st.column_config.SelectboxColumn(
            "Result", options=["", "win", "loss", "push", "void"]), "id": None},
        disabled=["game", "market", "selection", "side", "point"], hide_index=True, width="stretch")
    if st.button("Save grades"):
        n = 0
        for _, r in edit[edit["result"] != ""].iterrows():
            sb("PATCH", "props_picks", params={"id": f"eq.{r['id']}"},
               json={"result": r["result"], "graded_at": datetime.now(timezone.utc).isoformat()})
            n += 1
        refresh_record()
        st.toast(f"Saved {n} grades")


# ---------- tonight: home → game → every player ----------
def side_label(r):
    if core.base_market(r["market"]) == "Spread":
        return f"{r['side'].split()[-1]} {fmt_line(r['point'], 'Spread')}"
    return r["side"].split()[-1] if core.base_market(r["market"]) == "Moneyline" else r["side"]


def model_tag(r):
    m = r.get("model")
    if not m:
        return ""
    good = m["prob"] >= implied(r["price"]) * 100
    return f'<div class="od">model <b style="color:{"#2FD17C" if good else "#FF5A5F"}">{m["prob"]:.0f}%</b></div>'




def check_why(c, m, who=None):
    """Plain-words meaning of one stats-model check, about this card's player and bet."""
    p = c["prob"] * 100
    name, stat = who or ("", "")
    name = name or "He"
    short = name.split()[-1] if " " in name else name
    line, side, n = m.get("line"), m.get("side"), c.get("n") or 0
    bet = (f"{side.lower()} {line:g}{' ' + stat if stat else ''}" if line is not None and side else "this line")
    key = c.get("key", "")
    tail = (f"<p>On this check alone, <b>{short} {bet}</b> has a <b>{p:.0f}%</b> chance. The final "
            f"{m['prob']:.0f}% blends every check, giving more weight to the ones with more games behind them.</p>")
    if key in ("l5", "l10", "season", "venue", "h2h"):
        hits = round(c["prob"] * n)
        avg = f", averaging <b>{c['avg']:.1f}</b>" if c.get("avg") is not None else ""
        scope = {"l5": "his last 5 games", "l10": "his last 10 games",
                 "season": "his games this season and last",
                 "venue": f"his {c['label'].lower()} (last 2 seasons)",
                 "h2h": f"his games {c['label']} (last 2 seasons)"}[key]
        intro = ""
        if key == "venue":
            where = "at home" if c["label"].startswith("Home") else "on the road"
            intro = f"<p>{short} plays <b>{where}</b> tonight, so this only looks at {scope}.</p>"
        elif key == "h2h":
            intro = f"<p>Only {short}'s games against tonight's opponent.</p>"
        small = " That's a small sample, so it counts for less." if n and n < 5 else ""
        count = (f"<b>{hits}</b> of his last <b>{n}</b> games" if key in ("l5", "l10")
                 else f"<b>{hits} of {n}</b> of {scope}")
        return f"{intro}<p><b>{name}</b> went <b>{bet}</b> in {count}{avg}.{small}</p>{tail}"
    base = CHECK_WHY.get(key, "")
    return ((f"<p>{base}</p>" if base else "")
            + (f"<p>For {name}: {c['detail']}</p>" if c.get("detail") else "") + tail)


def model_table(m, who=None, compact=False):
    """The stats model's checks, PropEdge-style. compact: one text row per check instead of a
    ring per check, for lists that hold dozens of these (Every player, Game lines): a ring is
    about 3 KB of SVG, so one NBA game's Every player list came to 10 MB of page."""
    if not m:
        return ""
    if not isinstance(m, dict) or ui_guard.finite(m.get("prob"), None) is None:
        return ""
    checks = [c for c in ui_guard.dict_rows(m.get("checks"))
              if ui_guard.finite(c.get("prob"), None) is not None
              and 0 <= float(c["prob"]) <= 1]
    if not checks:
        return ""
    scored = [c for c in checks if not c.get("trial")]
    if compact:
        rows = '<div class="mcx">' + "".join(
            f'<div class="mcr"><b>{_esc(c.get("label"))}</b>'
            + ("" if c.get("trial") else
               f'<span class="mcp" style="color:{level_color(float(c["prob"]) * 100)}">{float(c["prob"]) * 100:.0f}%</span>')
            + (f'<span class="mcd">{_esc(c.get("detail"))}</span>' if c.get("detail") else "") + "</div>"
            for c in checks) + "</div>"
        notes = "".join(f"<li>{_esc(n)}</li>" for n in m.get("notes", []) if isinstance(n, str))
        return (f'<details class="bks"><summary>Stats model breakdown ({float(m["prob"]):.0f}%, {len(checks)} checks)</summary>'
                f'{rows}{f"<ul class=mn>{notes}</ul>" if notes else ""}</details>')
    rows = '<div class="gz">' + "".join(
        tap_gauge(ring(float(c["prob"]) * 100, size=86),
                  ui_guard.text(c.get("label")), check_why(c, m, who))
        for c in scored) + "</div>"
    rows += "".join(f'<div class="mc2"><b>{_esc(c.get("label"))}</b> '
                    f'{_esc(c.get("detail"))}</div>' for c in checks)
    notes = "".join(f"<li>{_esc(n)}</li>" for n in m.get("notes", [])
                    if isinstance(n, str))
    return (f'<details class="bks"><summary>Stats model breakdown ({float(m["prob"]):.0f}%, {len(checks)} checks)</summary>'
            f'{rows}{f"<ul class=mn>{notes}</ul>" if notes else ""}</details>')


def accuracy_check_panel(rows=None):
    """App vs books on every graded bet, night by night: did the newest
    change to the numbers help?"""
    try:
        acc = experience.nightly_accuracy(core.accuracy_rows() if rows is None else rows)
    except Exception:
        return
    if not acc["nights"]:
        return
    st.subheader("📏 App vs books, night by night")
    st.caption("Both chances scored on the same graded bets (Brier score: lower is better). "
               "Beating the books' own number is the real test of the app.")
    aft, bef = acc.get("after"), acc.get("before")
    if aft and acc.get("since"):
        word = {"app": "ahead of", "books": "behind", "tie": "even with"}[aft["winner"]]
        st.markdown(f"Since **{_nice_night(acc['since'])}** ({aft['nights']} night{'s' if aft['nights'] != 1 else ''}, "
                    f"{aft['bets']:,} bets): the app is "
                    f"**{word}** the books, {aft['app']:.4f} vs {aft['books']:.4f}."
                    + (f" Before that it scored {bef['app']:.4f} vs {bef['books']:.4f}." if bef else ""))
    elif acc.get("since"):
        st.caption(f"No graded nights since the {_nice_night(acc['since'])} change yet. They show here after "
                   "the morning grading run.")
    mark = {"app": "✅ App", "books": "📚 Books", "tie": "➖ Tie"}
    st.dataframe(_pd().DataFrame([{
        "Night": _nice_night(n["night"]), "Bets": n["bets"], "Games": n["games"],
        "App": f"{n['app']:.4f}", "Books": f"{n['books']:.4f}", "Closer": mark[n["winner"]]}
        for n in acc["nights"]]), width="stretch", hide_index=True)


@st.cache_data(ttl=600, show_spinner=False, max_entries=1)
def _cached_over_lean():
    """The lean panel's numbers: the graded-board read is ~17k rows, so it is read at most every
    10 minutes, not on every tap of the Record page."""
    return experience.over_lean(core.validation_rows())


def over_lean_panel(rows=None):
    """Did the Over chances match how often Overs hit? The sim's lean, per sport and market."""
    try:
        lean = _cached_over_lean() if rows is None else experience.over_lean(rows)
    except Exception as e:
        core.log_fail("app", e)
        return
    if not lean.get("all"):
        return
    st.subheader("⚖️ Over/under lean")
    st.caption("The Over chance the sim gave next to how often the Over hit, one player's market in "
               "one game counted once. A bar to the left means it leaned Under, to the right Over.")
    new = lean.get("new") or []
    if new:
        st.caption("Since the sim fix (results priced by the current sim only):")
        st.markdown(ui_panels.lean_bars(new), unsafe_allow_html=True)
        with st.expander("Every graded result, old sim included"):
            st.markdown(ui_panels.lean_bars(lean["all"]), unsafe_allow_html=True)
    else:
        st.markdown(ui_panels.lean_bars(lean["all"]), unsafe_allow_html=True)
        st.caption("These were priced before the sim fix. Results from the fixed sim show here "
                   "on their own once games are graded.")
    with st.expander("The app's shown number and the books' on the same bets"):
        st.caption("App (what the cards show)")
        st.markdown(ui_panels.lean_bars(new or lean["all"], "app"), unsafe_allow_html=True)
        st.caption("Books (no-vig)")
        st.markdown(ui_panels.lean_bars(new or lean["all"], "books"), unsafe_allow_html=True)


def side_cell(r, solo=False):
    if not r:
        return '<div class="sd"><div class="od">—</div></div>'
    cls = {"PLAY": " play", "HIGH": " hi"}.get(r.get("verdict"), "")
    lab, col = VERDICT[r.get("verdict", "NO")]
    tag = f'<div class="tg" style="color:{col}">{lab if r.get("verdict") != "NO" else ""}</div>'
    gates = (ui_guard.render_row(r) or {}).get("gates") or {}
    icons = "".join(GATE_ICON.get(gates.get(g, ("na", ""))[0], "➖")
                    for g in GATES) if gates else ""
    b = ui_panels.books_pct(r)
    bks = f'<div class="od bkp">books {b:.0f}%</div>' if b is not None else ""
    if solo:
        cls += " solo"
    where = 'Kalshi' if ui_panels.kalshi_quote(r) else r['book']
    # A solo cell is twice as wide, so the price and the book share a line there.
    price = (f'<div class="od">{side_label(r)} · <b>{ui_panels.price_vs(r)}</b> · {where}</div>' if solo else
             f'<div class="od">{side_label(r)} · <b>{ui_panels.price_vs(r)}</b></div><div class="od">{where}</div>')
    return H(f"""<div class="sd{cls}"><div class="pc" style="color:{level_color(r['prob'])}">{r['prob']:.0f}%</div>{bks}
    {price}
    <div class="od">{dots_html(r.get('l10_marks'))}</div>{model_tag(r)}<div class="od gi">{icons}</div>{tag}</div>""")


def side_detail(r, breakdown=True, other=None):
    """breakdown False: the stats model's checks are the mirror image of the other side's (the
    same games, 1 - p), so this side names its model % and points there instead of repeating
    a dozen rows. Halves Every player's page weight."""
    r = ui_guard.render_row(r)
    if not r:
        return ""
    f = r.get("form") or {}
    extra = f" · season {f['season'][1]}/{f['season'][2]}" if f.get("season") and f["season"][2] else ""
    xl = "".join(f'<div class="xl">{x}</div>' for x in extra_lines(r))
    return H(f"""<div class="gw" style="margin-top:6px"><b>{r['pick']} —
    app {r['prob']:.0f}%{f" · books {ui_panels.books_pct(r):.0f}%" if ui_panels.books_pct(r) is not None else ""} · {r['ev']:+.1f}% EV{core.ev_backed(r)} at {ui_panels.price_vs(r)}</b>{extra}</div>{xl}{gates_html(r)}{model_table(r.get('model'), (r.get('selection', ''), r.get('market', '')), compact=True) if breakdown else _mirror_note(r, other)}""")


def _mirror_note(r, other):
    m = r.get("model")
    if not isinstance(m, dict) or ui_guard.finite(m.get("prob"), None) is None:
        return ""
    where = _esc(side_label(other)) if other else "the other side"
    return (f'<div class="xl">Stats model {float(m["prob"]):.0f}% — same checks as {where}, '
            f'mirrored. Open its breakdown above.</div>')


def market_rows(rows):
    """Each market: the line most books hang (over + under paired), plus every other line."""
    by = defaultdict(lambda: defaultdict(dict))
    for r in ui_guard.render_rows(rows):
        point = ui_guard.finite(r.get("point"), None)
        key = abs(point) if (core.base_market(r["market"]) == "Spread"
                             and point is not None) else point
        sel = r.get("selection") or r["player/team"]
        mk_ = (f"{sel.split()[-1]} {r['market']}"
               if core.base_market(r["market"]) == "Team Total" and sel.split()
               else r["market"])
        by[mk_][key][r["side"] or "Side"] = r
    out = []
    for mk, lines in by.items():
        main = [kv for kv in lines.items() if not any(x.get("alt") for x in kv[1].values())] or list(lines.items())
        key, sides = max(main, key=lambda kv: sum(
            ui_guard.clamp(x.get("books"), 0, 10000, 0)
            for x in kv[1].values()))
        alts = {k: v for k, v in lines.items() if k != key}
        out.append((mk, key, sides, alts))
    order = list(MARKET_NAMES.values())
    return sorted(out, key=lambda x: order.index(x[0]) if x[0] in order else 99)


def alt_table(mk, alts):
    if not alts:
        return ""
    cell = lambda r: (f'<span style="color:{level_color(r["prob"])}">{r["prob"]:.0f}%</span> {ui_panels.price_vs(r)}'
                      + (" ✅" if r.get("verdict") == "PLAY" else " 🔥" if r.get("verdict") == "HIGH" else "")
                      ) if r else "—"
    body = "".join(f'<div class="alt"><span>{fmt_line(k, mk)}</span><span>O {cell(s.get("Over"))}</span>'
                   f'<span>U {cell(s.get("Under"))}</span></div>'
                   for k, s in sorted(
                       ((k, v) for k, v in (alts or {}).items()
                        if isinstance(v, dict)),
                       key=lambda kv: ui_guard.finite(kv[0], 0)))
    return f'<details class="bks"><summary>Other lines ({len(alts)})</summary>{body}</details>'


def market_block(mk, line, sides, alts=None, team_names=None):
    if team_names:  # moneyline / spread: one column per team
        a, b = (next((s for k, s in sides.items() if tkey(k) == tkey(t)), None) for t in team_names)
    else:
        a, b = sides.get("Over") or sides.get("Yes"), sides.get("Under") or sides.get("No")
    lab = f"<b>{mk.replace('+', '+&#8203;')}</b>" + (f"<br>{fmt_line(line, mk)}" if line is not None and not mk.endswith("Spread") else "")
    # Only one side priced: it takes both columns instead of sitting beside an empty box.
    cells = side_cell(a or b, solo=True) if bool(a) != bool(b) else side_cell(a) + side_cell(b)
    return H(f"""<details class="pm"><summary><div class="mk">{lab}</div>{cells}</summary>
    <div class="pmb">{_pair_detail(a, b)}{alt_table(mk, alts)}</div></details>""")


def _pair_detail(a, b):
    """Both sides' details; the stats model breakdown goes once, under the first side that has
    one, since the other side's is the same checks mirrored."""
    has = lambda r: bool(r) and isinstance(r.get("model"), dict) and bool(r["model"].get("checks"))
    if has(a) and has(b):
        return side_detail(a) + side_detail(b, breakdown=False, other=a)
    return side_detail(a) + side_detail(b)


def best_verdict(rs):
    order = {"PLAY": 0, "HIGH": 1, "PENDING": 2, "NO": 3, "OUT": 4}
    return min((order.get(r.get("verdict"), 3)
                for r in ui_guard.dict_rows(rs)), default=3)


def player_summary(rs):
    """Pick the most useful status-first row for a player's collapsed summary."""
    order = {"PLAY": 0, "HIGH": 1, "PENDING": 2, "NO": 3, "OUT": 4}
    top = min(rs, key=lambda r: (
        order.get(str(r.get("verdict") or "").strip().upper(), 3),
        -(ui_guard.finite(r.get("prob"), 0) or 0)))
    verdict = str(top.get("verdict") or "").strip().upper()
    label = "top rated" if verdict in ("PLAY", "HIGH") else "highest estimate"
    return top, label


def player_html(name, rs, open_):
    rs = ui_guard.render_rows(rs)
    if not rs:
        return ""
    r0 = rs[0]
    _cards = core.combine_cards(rs)
    flags = sum(r.get("verdict") in ("PLAY", "HIGH") for r in _cards)
    plays = sum(r.get("verdict") == "PLAY" for r in _cards)
    pend_n = sum(r.get("verdict") == "PENDING" for r in _cards)
    pend = bool(pend_n)
    top, top_label = player_summary(rs)
    chips = ('<span class="sample-badge">SAMPLE</span>' if r0.get("sample") else "") + \
            (f'<span class="ch c-play">✅ {plays}</span>' if plays else "") + \
            (f'<span class="ch c-hi">🔥 {flags - plays}</span>' if flags - plays else "") + \
            (f'<span class="ch c-pend">⏳ {pend_n}</span>' if pend else "")
    body = "".join(market_block(mk, line, sides, alts) for mk, line, sides, alts in market_rows(rs))
    return H(f"""<details class="pl"{" open" if open_ else ""}><summary>
      {img(r0.get('head'), 'hs', r0.get('selection') or name) if r0.get('market') not in TEAM_MARKETS else img(r0.get('head'), 'hs')}<div class="pn"><b class="{fit(name, 16, 21)}">{_esc(name)}</b><div>{img(r0.get('logo'), 'lg')}{_esc(r0.get('team', ''))}
      · {_esc(top_label)}: {_esc(top['market'])} {_esc(top['side'])} <span style="color:{level_color(top['prob'])}">{top['prob']:.0f}%</span></div></div>
      <div class="chs">{chips}</div></summary><div class="plb">{body}</div></details>""")


def game_header(gv, score=None):
    gv = gv if isinstance(gv, dict) else {}
    g = gv.get("game") if isinstance(gv.get("game"), dict) else {}
    ctx = gv.get("ctx") if isinstance(gv.get("ctx"), dict) else {}
    c = ctx.get(gv.get("id"), {})
    c = c if isinstance(c, dict) else {}
    when = local_time(g["commence_time"])
    logo = lambda t: img((c.get("logo") or {}).get(tkey(t), ""), "tlogo")
    col = lambda t: (c.get("color") or {}).get(tkey(t), "334155")
    src = "auto-pull" if gv.get("credits") is None else "live"
    if gv.get("sample"):
        meta = '<span class="sample-badge">SAMPLE</span> Example props, not live odds'
    else:
        meta = f"{c.get('listed') or when} · odds from {local_time(gv['pulled'])} ({src})"
    return H(f"""<div class="gh" style="background:linear-gradient(110deg, #{col(g['away_team'])}55, #131a26 45%, #131a26 55%, #{col(g['home_team'])}55)">
      <div class="ghm"><div class="tm">{logo(g['away_team'])}<span class="{fit(g['away_team'], 16, 21)}">{g['away_team']}</span></div><div class="at">@</div>
      <div class="tm">{logo(g['home_team'])}<span class="{fit(g['home_team'], 16, 21)}">{g['home_team']}</span></div></div>
      {score_strip_html(score)}
      <div>{meta}</div>
      <div>{" · ".join(describe(c))}</div></div>""")


VIEW_OPTS = ["All", "🔥 + ✅", "✅ only"]
BOARD_VIEW_LABEL = {"All": "All bets", "🔥 + ✅": "🔥 60%+ and ✅", "✅ only": "✅ Plays"}   # what the chips say


def filter_player_items(items, search):
    """Filter player tuples by a trimmed, case-insensitive name query."""
    query = str(search or "").strip().casefold()
    return [item for item in items if not query or query in str(item[0]).casefold()]


def _clear_board_filters(pills_key, search_key):
    """Reset only the current game-board filters; keep sport and other settings."""
    st.session_state["view"] = "All"
    st.session_state[pills_key] = []
    st.session_state[search_key] = ""


def openers_button(gv, min_prob):
    cfg = st.session_state.get("pull_cfg")
    cfg = cfg if isinstance(cfg, dict) else {}
    markets, sharp, exchanges = cfg.get("markets", []), cfg.get("sharp", True), cfg.get("exchanges", False)
    if gv.get("openers"):
        st.caption(f"📜 Opening lines loaded (from {local_time(gv['openers'])}). Movement is measured from them.")
        return

    def use_saved_snapshot():
        """Fallback opener: earliest snapshot the app saved itself."""
        _fk = f"hist_fallback_{gv.get('id')}"
        if _fk in st.session_state:
            return bool(st.session_state[_fk])
        saved = core.saved_opening_snapshot(gv.get("id"))
        st.session_state[_fk] = bool(saved)
        if not saved:
            return False
        core.refresh_moves(gv, min_prob)
        gv["openers"] = saved["taken_at"]
        st.session_state.gv = gv
        return True

    if core.historical_unavailable():
        # Known plan limitation: don't offer a button that can only fail.
        if use_saved_snapshot():
            st.caption("📜 Opening-line history isn't in your Odds API plan, so movement is "
                       f"measured from the earliest saved snapshot ({local_time(gv['openers'])}). "
                       "Live odds are unaffected.")
        else:
            st.caption("📜 Opening-line history isn't in your Odds API plan, so true openers "
                       "can't be pulled. Movement is measured from the first saved pull "
                       "instead. Live odds are unaffected.")
        return
    cost = core.opening_cost(markets, sharp, exchanges)
    if st.button(f"📜 Add opening lines (up to ~{cost} credits)", width="stretch", key=f"open_{gv['id']}",
                 help="Uses historical odds to see where every line opened, so line movement and "
                      "reverse-line-movement flags work right away."):
        with st.spinner("Pulling the opening market from historical odds…"):
            try:
                res = core.opening_lines(gv["sport"], gv["game"], markets, sharp, exchanges)
            except core.HistoricalOddsUnavailable:
                if use_saved_snapshot():
                    st.info("Opening-line history isn't in your Odds API plan, so movement is "
                            f"measured from the earliest saved snapshot ({local_time(gv['openers'])}). "
                            "Live odds are unaffected, and this won't be retried.")
                    st.rerun()
                st.info("Opening-line history isn't in your Odds API plan, so true openers "
                        "can't be pulled. Movement is measured from the first saved pull "
                        "instead. Live odds are unaffected, and this won't be retried.")
                return
            except requests.HTTPError as e:
                st.error(f"Couldn't pull opening lines right now. {redact(e)}")
                return
            if not res["rows"]:
                st.warning("No early odds found for this game.")
                return
            core.refresh_moves(gv, min_prob)
            gv["openers"] = res["when"] or datetime.now(timezone.utc).isoformat()
            st.session_state.gv = gv
            st.toast(f"Opening lines added · {res['used']} credits used")
            st.rerun()


def game_view(gv, min_prob):
    gv = gv if isinstance(gv, dict) else {}
    rows = ui_guard.render_rows(gv.get("rows"))
    gv = {**gv, "rows": rows,
          "game": gv.get("game") if isinstance(gv.get("game"), dict) else {},
          "inj": ui_guard.dict_rows(gv.get("inj"))}
    for r in rows:
        r["verdict"] = ui_panels.effective_verdict(r)
        conv = ui_guard.finite(r.get("conviction"), None)
        if conv is not None:
            r["lean"] = core.lean_word(int(ui_guard.clamp(conv, 0, 10, 0)),
                                       r["verdict"])
    # Card lists and counts use combined cards (one per bet, headline =
    # most likely to hit); Every player / Game lines below keep the full
    # alt-line ladders from the ungrouped rows.
    cards = core.combine_cards(rows)
    # One strip, not a hero block plus a strip saying the same numbers: the
    # matchup is the game header right here, and the counts live in the tiles.
    st.markdown(game_header(gv, score=scores_for_games(
        gv.get("sport"), [{**gv["game"], "id": gv["id"]}]).get(gv["id"])),
        unsafe_allow_html=True)
    openers_button(gv, min_prob)
    count = lambda v: sum(r.get("verdict") == v for r in cards)
    _plays = [r for r in cards if r.get("verdict") == "PLAY"]
    _evs = [v for r in _plays if (v := ui_guard.finite(r.get("ev"), None)) is not None]
    _best = f"{max(_evs):+.1f}%" if _evs else "—"
    tiles = [("✅ Plays", count("PLAY"), "#4ade80"),
             (f"🔥 {min_prob}%+", count("HIGH"), "#fbbf24"),
             ("⏳ Pending", count("PENDING"), "#c4b5fd"),
             ("Best edge", _best, "#4ade80" if _evs else "")]
    st.markdown(H('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="tl">{a}</div><div class="tv" style="color:{col or "#f8fafc"}">{b}</div></div>'
        for a, b, col in tiles) + "</div>"), unsafe_allow_html=True)
    _thin = sum(1 for r in _plays if (ui_panels.kalshi_quote(r) or {}).get("thin"))
    if _thin:
        st.caption(f"⚠️ {_thin} play{'s' if _thin != 1 else ''} on a thin Kalshi book — size down "
                   f"({len(cards)} bets priced on this board).")
    if gv.get("sport") in ("NCAAB", "NCAAF") and not any(r.get("model") for r in rows):
        st.caption("🎓 College games have no stats model yet, so these chances match the books. "
                   "The schedule pulls a college game only when it's on your watchlist.")
    if not rows:
        st.markdown(ui_panels.empty_html(
            "No prices yet",
            "Books have not posted this game. Props usually show up the morning of."),
            unsafe_allow_html=True)
        return

    ui_guard.repair_choice_state(st.session_state, "view", VIEW_OPTS, "All")
    # Put live counts on the three most-used filters so people can scan the
    # board before tapping. Counts are based on the same combined cards shown
    # below and never alter the underlying rows or parlay pool.
    _view_counts = {
        "All": len(cards),
        "🔥 + ✅": sum(r.get("verdict") in ("PLAY", "HIGH") for r in cards),
        "✅ only": count("PLAY"),
    }
    _view_labels = {
        value: f"{BOARD_VIEW_LABEL.get(value, value)} · {_view_counts[value]}"
        for value in VIEW_OPTS
    }
    # Markets and player search stay in the collapsed drawer so the first
    # prop card remains high on the screen.
    with st.container(key="board_show"):
        view = st.segmented_control(
            "Show", VIEW_OPTS, key="view", label_visibility="collapsed",
            format_func=_view_labels.get,
            **({} if "view" in st.session_state else {"default": "All"})) or "All"
    present_set = {r["market"] for r in rows}
    present = [m for m in MARKET_NAMES.values() if m in present_set]
    present += sorted(present_set - set(present))
    pills_key = f"pills_{gv.get('id') or 'game'}"
    ui_guard.repair_choices_state(st.session_state, pills_key, present)
    search_key = f"player_search_{gv.get('id') or 'game'}"
    with st.expander("Filters — markets and player", expanded=False):
        st.button("↺ Clear filters", key=f"clear_board_filters_{gv.get('id') or 'game'}",
                  on_click=_clear_board_filters, args=(pills_key, search_key),
                  width="stretch", help="Reset the show mode, selected markets, and player search.")
        with st.container(key="nav_markets"):  # market chips: one swipeable row on phones
            picked = st.pills("Markets", present, selection_mode="multi", key=pills_key,
                              label_visibility="collapsed") or []
    keep = lambda r: (not picked or r["market"] in picked) and \
        (view != "🔥 + ✅" or r.get("verdict") in ("PLAY", "HIGH")) and (view != "✅ only" or r.get("verdict") == "PLAY")

    _favs = favorites()
    hl = sorted([r for r in cards if r.get("verdict") in ("PLAY", "HIGH") and keep(r)],
                key=lambda r: (r["verdict"] != "PLAY",
                               not quickadd.is_favorite(r, _favs), -r["prob"]))
    st.subheader("Highlighted bets")
    if SB_ON and not DEMO:
        try:
            _tl = experience.tier_line(experience.tier_record(core.tier_picks()))
        except Exception:
            _tl = ""
        if _tl:
            st.caption(_tl)
    st.caption(f"✅ PLAY = every check passed, but not proven: 19-35 through Dec 16, 2026. 🔥 HIGH = {min_prob}%+ to hit, but the price is short of +2.5% EV.")
    # Lowest-loss bets: only when the learned rule held up on the newest nights.
    _safe = core.safest_bets([r for r in cards if keep(r)])
    if _safe:
        _sf = core.learn_mod.LAST_SAFE
        st.subheader("🛡️ Lowest-loss bets")
        st.caption(f"{core.learn_mod.safe_rule_text()}. On your graded bets this kind lost "
                   f"{_sf['holdout']['loss']:.0%} of the time on the newest nights at "
                   f"{_sf['holdout']['roi']:+.0%} ROI. Fewer losses, not bigger wins.")
        show(_safe[:4], "gate", "safe", limit=4)
    if hl:
        show(hl, "gate", "g")
    _forced = None
    if not any(r.get("verdict") == "PLAY" for r in hl):
        _forced = pick_of_the_night_section([r for r in cards if keep(r)], "pick")
    if not hl and not _forced:
        st.markdown(ui_panels.empty_html(
            "No plays in the highlights",
            "Nothing cleared every check. That is a result, not a miss. The prices below show what it would take."),
            unsafe_allow_html=True)
    best_prices_section({gv.get("id") or "game": gv}, limit=4)
    missed = [r for r in cards if r.get("verdict") == "NO" and keep(r)]
    if missed:
        # Nearest misses first: fewest failed checks, then the app's chance.
        missed.sort(key=lambda r: (ui_panels.fails_short(r), -(ui_guard.finite(r.get("prob"), 0) or 0)))
        st.subheader("Didn't clear a check" if hl else "Closest to a play")
        n1 = sum(1 for r in missed if ui_panels.fails_short(r) == 1)
        st.caption(("Each of these failed a check, so it isn't a play. The ❌ chip names the check."
                    if hl else "Nothing cleared every check tonight. These came closest, nearest first.")
                   + (f" {n1} missed by just one." if n1 else ""))
        show(missed, "gate", "no", limit=4, compact=True,
             rest_note="{n} more below, under each player in Every player.")
    with st.expander("ℹ️ What the gates and numbers mean"):
        st.markdown(GATE_LEGEND + LEGEND)

    # Above the player list: at the bottom with Game lines it sat dozens of blocks down.
    _sides = (gv["game"].get("away_team", ""), gv["game"].get("home_team", ""))
    _board_margin_slider(rows, _sides, "gl" + hashlib.sha1("|".join(_sides).encode()).hexdigest()[:8], sport)

    st.subheader("Every player")
    search = st.text_input(
        "Find a player",
        placeholder="Search players…",
        key=search_key,
        help="Search the player list by name. Market filters above still apply.",
    )
    st.caption("Expand a player to see posted markets and details. Use that player's Adjust lines control to switch stats and move the line; probabilities use the available simulation data.")
    # One pass for both lists: highlighted players keep every line in
    # Every player, without rescanning the whole board per player.
    filtered = ui_guard.group_players(rows, TEAM_MARKETS, keep)
    if view != "All":
        players = ui_guard.group_players(
            rows, TEAM_MARKETS,
            lambda r: r.get("selection") in filtered
            and (not picked or r["market"] in picked))
    else:
        players = filtered
    items = sorted(players.items(), key=lambda kv: (
        not quickadd.is_favorite({"selection": kv[0]}, _favs),
        best_verdict(kv[1]),
        -max((r["prob"] for r in kv[1]), default=0)))
    items = filter_player_items(items, search)
    st.caption(f"{len(items)} players · {sum(len(v) for _, v in items)} props match the current filters.")
    if not items:
        if str(search or "").strip():
            st.markdown(ui_panels.empty_html(
                "No players found",
                "Try another name or clear the player search above."),
                unsafe_allow_html=True)
        else:
            st.markdown(ui_panels.empty_html(
                "No props match these filters",
                "Change the market or Show filters, or use Clear filters to reset the board."),
                unsafe_allow_html=True)
    if items:
        shown, total = ui_guard.cap_rows(items, ui_guard.MAX_PLAYER_BLOCKS)
        if total > len(shown):
            st.caption(f"Showing {len(shown)} of {total} players — "
                       "search or filter markets to narrow it.")
        # Render each player card separately so its own line controls stay attached
        # to that player instead of making users choose a name from one global dropdown.
        for i, (n, rs) in enumerate(shown):
            st.markdown(player_html(("📌 " if quickadd.is_favorite(
                {"selection": n}, _favs) else "") + n, rs,
                i < 2 and best_verdict(rs) <= 1), unsafe_allow_html=True)
            player_props = {}
            for _r in rs:
                # Use the primary sportsbook line as the slider anchor; alternate
                # lines remain available in the player's detail view.
                if _r.get("alt"):
                    continue
                _sid = prop_slider.stat_id_for_market(_r.get("market"))
                if _sid:
                    player_props.setdefault(_sid, dict(_r, sport=gv.get("sport")))
            if player_props:
                _tag = hashlib.sha1(
                    f"{gv.get('id')}|{n}".encode()).hexdigest()[:10]
                # Put the adjuster in a real popover attached to this player,
                # rather than a second collapsed expander below the player.
                # The unique label and stable key prefix keep every player's
                # selected stat and dragged line independent across reruns.
                with st.container(key=f"gvprop_action_{_tag}"):
                    with st.popover(f"🎚️ Adjust {n}'s lines", width="stretch"):
                        st.caption("Choose a stat, then move the line. The hit chance and fair odds update from this player's saved simulation.")
                        def _player_dist(_stat_id, _props=player_props):
                            _host = _props.get(_stat_id)
                            return (_dist_for_stat(rows, _host, _stat_id, None, None, True)
                                    if _host else {"kind": "none"})
                        def _player_book(_stat_id, _props=player_props):
                            _host = _props.get(_stat_id)
                            return _book_line_for(rows, _host, _stat_id) if _host else None
                        _prop_line_slider(
                            _player_dist, _player_book, f"gvprop_{_tag}",
                            default_label=prop_slider.label_for(next(iter(player_props))) or "Points",
                            sport=gv.get("sport"), who=n)
    else:
        st.caption("No players match." if (search or picked or view != "All") else "No player props posted yet.")

    team_rows = [r for r in rows if r["market"] in TEAM_MARKETS and keep(r)]
    if team_rows:
        st.subheader("Game lines")
        teams = (gv["game"].get("away_team", ""), gv["game"].get("home_team", ""))
        order = lambda t: (t[0].startswith(("1H", "1Q", "1P")), t[0].endswith("Team Total"), t[0])
        st.markdown("".join(market_block(mk, line, sides, alts, teams if core.base_market(mk) in ("Moneyline", "Spread") else None)
                            for mk, line, sides, alts in sorted(market_rows(team_rows), key=order)),
                    unsafe_allow_html=True)

    inj = [i for i in gv["inj"]
           if status_kind(i.get("status")) != "ok"]
    if inj:
        with st.expander(f"🩹 Injury report ({len(inj)})"):
            st.dataframe(inj[:ui_guard.MAX_TABLE_ROWS],
                         hide_index=True, width="stretch")


def _boards_fetch(sport, event_ids=None, limit=None):
    # strict: a failed read raises instead of returning {}, so the
    # wrapper below can tell "database unreachable" from "no boards
    # pulled yet" (the old code showed the second for both).
    return load_boards(sport, event_ids, strict=True, limit=limit)


def boards_cached(sport, event_ids=None, limit=None):
    """Saved boards, with last-board resilience: if the database read
    fails, serve the last boards this session loaded (Tonight labels
    them) instead of an empty slate that reads as "not pulled yet".
    Session-memoized 90s (same TTL as the fetch cache): Tonight,
    best-bets, Sim and Parlay each asked for the boards on one rerun,
    and every cache_data return was a pickle copy of every row."""
    # Scope the read: Tonight passes tonight's game ids, so opening the
    # app no longer drags every upcoming board (tomorrow's slate too,
    # ~24MB JSON for one NBA night) into memory. limit caps the
    # every-sport / parlay / sim reads at the nearest games.
    ids = tuple(str(i) for i in event_ids) if event_ids else None
    scope = ids if ids else (("limit", int(limit)) if limit else None)
    def fetch():
        fb = st.session_state.get("board_fallback")
        if not hasattr(fb, "get"):
            fb = st.session_state["board_fallback"] = appearance.BoardFallback()
        boards, _offline = fb.get(
            f"{sport}|{scope}",
            lambda: _boards_fetch(sport, list(ids) if ids else None, limit))
        return boards if isinstance(boards, dict) else {}
    return _session_memo(("boards", sport, scope), 90, fetch)


def lineup_checks():
    """{event id: saved lineup check}. One read a minute at most, even when it fails."""
    import lineup_auto
    return _session_memo(("lineup_checks",), 60, lambda: lineup_auto.unpack_cached(
        core.setting(lineup_auto.SETTING_KEY)))


def rejudge(gv, min_prob):  # noqa: F811  (core's, with the newest lineup news on the board first)
    """Every page that judges a saved board comes through here, so Upcoming, the
    game page, Close calls and the parlay builders can't disagree about who's out."""
    try:
        import lineup_auto
        gv["_lineup_news"] = lineup_auto.hold(gv, lineup_checks().get(gv.get("id")), TEAM_MARKETS)
    except Exception as exc:
        core.log_fail("app.lineup_hold", exc)  # judged as pulled
    return core.rejudge(gv, min_prob)


def lineup_news_line(boards):
    """When the scheduled check last ran for these games and what it changed; "" before it has."""
    try:
        import lineup_auto
        checks, entries, news, moved = lineup_checks(), [], [], 0
        for gv in boards.values():
            entry = checks.get(gv.get("id")) if isinstance(gv, dict) else None
            if entry and lineup_auto.is_newer(entry, gv.get("pulled")):
                entries.append(lineup_auto.brief(entry, changes=False))
                got = list((gv.get("_lineup_news") or {}).values())
                news, moved = news + got, moved + bool(got)
        if not entries:
            return ""
        line = lineup_auto.status_line(entries, len(boards))
        if news:
            line += (" " + "; ".join(news[:3]) + (f" and {len(news) - 3} more" if len(news) > 3 else "")
                     + f". Picks in {'that game' if moved == 1 else 'those games'} wait for fresh prices.")
        return line
    except Exception as exc:
        core.log_fail("app.lineup_news_line", exc)
        return ""


def judged(gv, min_prob):
    """rejudge(), at most every 45 seconds per board. Every tap re-ran every check
    on every saved line (thousands a slate) to reach the same verdicts. Changing
    the profile, a slider or a setting, or a new fit or pull, re-judges at once;
    the freshness limits the checks use are 45 minutes and up."""
    if not isinstance(gv, dict):
        return gv
    key = (core.ACTIVE_PROFILE, core.H2H_MIN, min_prob, core._SETTINGS.get("gen"),
           core._LEARN_MEMO.get("t"), gv.get("pulled"), id(gv.get("rows")),
           (lineup_checks().get(gv.get("id")) or {}).get("checked_at"))
    now = datetime.now(timezone.utc).timestamp()
    stamp = gv.get("_judged")
    if stamp and stamp[0] == key and 0 <= now - stamp[1] < 45:
        return gv
    gv = rejudge(gv, min_prob)
    if isinstance(gv, dict):
        gv.pop("_cards", None)
        gv["_judged"] = (key, now)
    return gv


def board_cards(gv):
    """One board's combined cards, built once per judging. Copies, so a page can't edit the kept ones."""
    if not isinstance(gv, dict):
        return []
    cards = gv.get("_cards") if gv.get("_judged") else None
    if cards is None:
        cards = core.combine_cards(ui_guard.dict_rows(gv.get("rows")))
        if gv.get("_judged"):
            gv["_cards"] = cards
    return [dict(c) for c in cards]


def warm_up(sport):
    """Ask for everything a page needs side by side: six schedules, the
    scoreboard and the saved boards used to load one after another before
    anything showed. Best effort: whatever fails is read again, and reported,
    by the page itself."""
    now = datetime.now(timezone.utc).timestamp()
    seen = st.session_state.setdefault("_warm_at", {})
    first, fresh = now - seen.get("*", 0) > 280, now - seen.get(sport, 0) < 85
    if fresh and not first:
        return
    seen["*"] = now if first else seen.get("*", 0)
    seen[sport] = now
    key = core.odds_key()

    def slate():
        ids = [g["id"] for g in tonight_games(list_events(sport))[1]]
        if ids:
            core.prefetch_boards([(sport, ids, None)])

    jobs = [slate, lambda: core.setting("lineup_auto_v1")]
    if first:
        jobs += [lambda sp=sp: list_events(sp) for sp in SPORTS if sp != sport]
        if key:
            jobs.append(lambda: odds_key_status(key))
    path = (SPORTS.get(sport) or (None, None))[1]
    if path:
        day = None if sport in ("NFL", "NCAAF") else live_scores.sports_day()
        jobs.append(lambda: live_scores.scoreboard(path, day))

    def quiet(job):
        try:
            job()
        except Exception:
            pass
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(quiet, jobs))


def _boards_clear():
    _memo_clear("boards", "explore_rows")
    st.session_state.pop("_best_memo", None)
    st.session_state.pop("_warm_at", None)
    # Board rows are the biggest objects in the process; collect the
    # dropped copies now instead of letting arenas sit at the peak.
    import gc as _gc
    _gc.collect()


boards_cached.clear = _boards_clear


def boards_offline(sport):
    fb = st.session_state.get("board_fallback")
    if not (fb and hasattr(fb, "offline")):
        return False
    return any(fb.offline(k) for k in list(getattr(fb, "_offline", {}))
               if str(k).startswith(f"{sport}|")) or fb.offline(sport)


@st.cache_data(ttl=1800, show_spinner=False, max_entries=4)
def team_look(sport, games):
    """{team key: (logo, record, abbreviation)} from ESPN's scoreboard for these games' dates."""
    espn = SPORTS[sport][1]
    out = {}
    days = set()
    for g in ui_guard.dict_rows(games):
        try:
            days.add(ts(g["commence_time"]).astimezone(LOCAL_TZ).strftime("%Y%m%d"))
        except Exception:
            continue
    for day in sorted(days):
        for e in core.espn_day(espn, day) or []:
            if not isinstance(e, dict):
                continue
            comps = e.get("competitions") or [{}]
            first = comps[0] if isinstance(comps, (list, tuple)) and comps else {}
            for c in (first.get("competitors", [])
                      if isinstance(first, dict) else []):
                if not isinstance(c, dict):
                    continue
                t = c.get("team", {}) if isinstance(c.get("team"), dict) else {}
                records = c.get("records") or [{}]
                rec = records[0] if isinstance(records, (list, tuple)) and records else {}
                out[tkey(t.get("displayName", ""))] = (
                    t.get("logo", ""),
                    rec.get("summary", "") if isinstance(rec, dict) else "",
                    t.get("abbreviation", ""), t.get("color", ""))
    return out


def matchup_html(g, look, status, score=None):
    def side(name, right=False):
        logo, rec, ab = look.get(tkey(name), ("", "", "", ""))[:3]
        nick = name.split()[-1] if not name.endswith("Sox") else " ".join(name.split()[-2:])
        return (f'<div class="tm{" r" if right else ""}">{img(logo, "tlogo")}'
                f'<div class="tx"><div class="nm {fit(nick, 8, 11)}">{nick}</div><div class="rc">{rec}</div></div></div>')
    mins = (ts(g["commence_time"]) - datetime.now(timezone.utc)).total_seconds() / 60
    _cd = experience.countdown_label(mins)
    soon = f'<div class="cd">{_cd}</div>' if _cd else ""
    def glow(name):
        c = (look.get(tkey(name), ("", "", "", ""))[3:4] or [""])[0] or "334155"
        r_, g_, b_ = (int(c[i:i + 2], 16) for i in (0, 2, 4)) if len(c) == 6 else (51, 65, 85)
        return f"rgba({r_},{g_},{b_},.42)", f"rgb({r_},{g_},{b_})"
    (ga, ca), (gb, cb) = glow(g["away_team"]), glow(g["home_team"])
    if score and score["state"] in ("live", "final"):
        # Live/final: the score takes the tip-time slot (away–home, same
        # orientation as the team columns either side of it).
        mid = (f'<div class="sc">{score["away_score"]}–{score["home_score"]}</div>'
               f'<div class="lvp{" fin" if score["state"] == "final" else ""}">'
               f'{_esc(score["period"])}</div>'
               f'<div class="s">{status}</div>')
    elif score and score["state"] == "postponed":
        mid = (f'{soon}<div class="t">{local_time(g["commence_time"])}</div>'
               f'<div class="lvp fin">⏸ Postponed</div><div class="s">{status}</div>')
    else:
        mid = (f'{soon}<div class="t">{local_time(g["commence_time"])}</div>'
               f'<div class="s">{status}</div>')
    return H(f"""<div class="mu" style="--ga:{ga};--gb:{gb};--ca:{ca};--cb:{cb}">{side(g['away_team'])}<div class="mid">{mid}</div>{side(g['home_team'], True)}</div>""")


def open_game(g, sport):
    st.session_state.game = {**(g if isinstance(g, dict) else {}),
                             "sport": sport}
    st.session_state.pop("gv", None)


def close_game():
    st.session_state.pop("game", None)
    st.session_state.pop("gv", None)


def credits_per_game(markets, sharp, exchanges, alts):
    # Same multiplier the pull bills (named-book groups or regions).
    regions = core.region_count(sharp, exchanges)
    n = 3 + len(with_alts(markets) if alts else markets)
    if st.session_state.get("team_props", core.team_props_on()):
        n += len(core.TEAM_PROPS.get(st.session_state.get("sport", ""), []))
    return n * regions


def _pull_games_parallel(jobs, on_done=None, workers=2, on_tick=None):
    """Run per-game pulls concurrently (network + sim bound), results in
    job order as (gv, None) / (None, exception). Games are independent:
    shared caches are lock-guarded, learn() is memoized under its lock,
    and each game saves its own board. Callers pre-budget credits for
    the whole slate before this runs, so parallelism cannot overspend
    beyond the estimate they already approved. Sequential pulls made a
    9-game NBA slate wait on 9 full odds+context+sim pipelines in a row.
    on_done(done_count, label) fires on the calling thread for progress.
    on_tick() fires there about once a second while games are still running."""
    results = [None] * len(jobs)
    if len(jobs) <= 1 and on_tick is None:
        for i, (label, fn) in enumerate(jobs):
            try:
                results[i] = (fn(), None)
            except Exception as e:
                results[i] = (None, e)
            if on_done:
                on_done(i + 1, label)
        return results
    with ThreadPoolExecutor(min(workers, len(jobs))) as ex:
        futs = {ex.submit(fn): i for i, (_label, fn) in enumerate(jobs)}
        done, open_ = 0, set(futs)
        while open_:
            ended, open_ = wait(open_, timeout=1 if on_tick else None, return_when=FIRST_COMPLETED)
            for fut in ended:
                i = futs[fut]
                try:
                    results[i] = (fut.result(), None)
                except Exception as e:
                    results[i] = (None, e)
                done += 1
                if on_done:
                    on_done(done, jobs[i][0])
            if on_tick:
                on_tick()
    return results


def pull_watched(games, run, title, slots=None, workers=2):
    """Pull `games` with run(game) while a live meter shows each one's progress.
    Returns _pull_games_parallel's results, in order. The meter clears when it ends."""
    track = pull_progress.Tracker([(g["id"], pull_progress.short_name(g)) for g in games], workers)
    head, rows = slots or (st.empty(), st.empty())

    def job(g):
        def go():
            track.begin(g["id"])
            try:
                with pull_progress.watching(track, g["id"]):
                    gv = run(g)
            except Exception:
                track.end(g["id"], pull_progress.FAILED)
                raise
            track.end(g["id"])
            return gv
        return pull_progress.short_name(g), go

    def draw():
        snap = track.snapshot()
        head.markdown(pull_progress.html(snap, title), unsafe_allow_html=True)
        rows.markdown(pull_progress.rows_html(snap), unsafe_allow_html=True)
    draw()
    results = _pull_games_parallel([job(g) for g in games], workers=workers, on_tick=draw)
    head.empty()
    rows.empty()
    return results


def refresh_tonight_board(sport, due, markets, sharp, exchanges, stale_min, min_prob, alts):
    """🔄 Refresh tonight's board: re-pull only the stale games (moved
    markets only, via core.refresh_game) under the same credit floor and
    budget as auto-pull. The games are pulled in the background
    (bg_refresh), so opening one or changing pages doesn't stop the rest.
    Returns a plain line, or "" when the pull has started and the progress
    bar is telling the story. AUTO_FLOOR is defined with auto_pull below
    and resolved at call time."""
    if bg_refresh.active(sport):
        return ""
    if not due:
        boards_cached.clear()
        odds_key_status.clear()
        core.list_events.clear()
        return "Board already fresh — reloaded the saved boards, no credits used."
    ok, left, _, _ = odds_key_status(core.odds_key())
    left = core.parse_credits(left)
    if not ok or left is None:
        return ("⚠️ Didn't refresh: couldn't verify API credits left, so it "
                "won't spend blind. Try again in a minute.")
    if left < AUTO_FLOOR:
        return (f"⚠️ Didn't refresh: only {left:,} API credits left "
                f"(refresh stops under {AUTO_FLOOR:,}).")
    est_each = credits_per_game(markets, sharp, exchanges, alts)
    total_due = len(due)
    limited = ""
    if left - est_each * len(due) < AUTO_FLOOR:
        fit = max(0, (left - AUTO_FLOOR) // max(est_each, 1))
        if fit < len(due):
            limited = (f"limited to {fit} of {len(due)} games to stay above "
                       f"{AUTO_FLOOR:,} credits")
            due = due[:fit]
    if not due:
        return f"⚠️ Didn't refresh: {limited} ({left:,} left)."
    # Everything the thread needs is read here: it has no session of its own.
    _tp = st.session_state.get("team_props", True)
    markets = list(markets)

    def _pull(g):
        core.evict_cached_odds(g["id"])  # never stamp cached quotes as fresh
        return core.refresh_game(sport, g, markets, sharp, exchanges, stale_min,
                                 min_prob, alts=alts, team_props=_tp)

    def _describe(e):
        core.log_fail(f"{sport} board refresh", e)
        if isinstance(e, requests.HTTPError):
            return f"Odds API error: {redact(e)}"
        return f"{type(e).__name__}: {redact(e)}"

    bg_refresh.start(sport, due, _pull, left=left, floor=AUTO_FLOOR, cost=est_each,
                     total_due=total_due, limited=limited, describe=_describe,
                     credits_of=lambda gv: core.parse_credits((gv or {}).get("credits")))
    return ""


def bg_refresh_sync():
    """Bring this session up to date with background refreshes, once per page run and before
    anything reads a board: games that just finished drop their old copies."""
    seen = st.session_state.setdefault("_bg_seen", {})
    for sp in SPORTS:
        snap = bg_refresh.snapshot(sp)
        if snap is None or not bg_refresh.unseen(snap, seen.get(sp)):
            continue
        if sp not in seen and snap["finished"] and datetime.now(timezone.utc).timestamp() - snap["finished_at"] > 120:
            seen[sp] = bg_refresh.mark(snap)  # over before this session opened: old news
            continue
        fresh = bg_refresh.newly_ended(snap, seen.get(sp))
        if fresh:
            boards_cached.clear()
            open_id = (st.session_state.get("gv") or {}).get("id") \
                if isinstance(st.session_state.get("gv"), dict) else None
            if str(open_id) in fresh:
                st.session_state.pop("gv", None)
        if snap["finished"]:
            odds_key_status.clear()
            core.list_events.clear()
            st.session_state["refresh_msg"] = (sp, bg_refresh.result_line(snap))
            # It did auto-pull's job; don't let that re-check and re-spend.
            _auto_at = st.session_state.get("auto_at")
            if not isinstance(_auto_at, dict):
                _auto_at = st.session_state["auto_at"] = {}
            _auto_at[sp] = datetime.fromtimestamp(snap["finished_at"], timezone.utc)
        seen[sp] = bg_refresh.mark(snap)


# Pages that list boards redraw when a refresh ends; the rest wait for the next tap, so a
# slip or a form being filled in isn't redrawn under him.
_BG_REDRAW = ("🏟️ Tonight", "🧭 Explore", "🎯 Close shots")


def _bg_meter_html(sport, snap):
    if "progress" not in snap:  # started by the version before this one, seconds after an update
        return ""
    return pull_progress.html(snap["progress"], f"Refreshing {SPORT_LABEL.get(sport, sport)}")


def _bg_rows(sports):
    for sp in sports:
        snap = bg_refresh.snapshot(sp)
        if snap and not snap["finished"] and "progress" in snap:
            st.markdown(pull_progress.rows_html(
                snap["progress"], "Keep using the app. This runs in the background."), unsafe_allow_html=True)


def _bg_refresh_body(sports, section):
    seen = st.session_state.get("_bg_seen") or {}
    sel = st.session_state.get("game")
    sel = sel if isinstance(sel, dict) else {}
    for sp in sports:
        snap = bg_refresh.snapshot(sp)
        if snap is None:
            continue
        if section in _BG_REDRAW and bg_refresh.unseen(snap, seen.get(sp)):
            opened = section == "🏟️ Tonight" and sel.get("sport") == sp \
                and str(sel.get("id")) in bg_refresh.newly_ended(snap, seen.get(sp))
            if snap["finished"] or opened:
                st.rerun()
        if snap["finished"]:
            st.caption(f"🔄 {SPORT_LABEL.get(sp, sp)}: {bg_refresh.result_line(snap)}")
        else:
            st.markdown(_bg_meter_html(sp, snap), unsafe_allow_html=True)


def bg_refresh_strip(section):
    """Progress on every page while boards refresh. Only this strip re-runs, not the page.
    The bar sticks to the top while he scrolls (app_style): the refresh button is far down the list."""
    running = [sp for sp in SPORTS if bg_refresh.active(sp)]
    if running:
        with st.container(key="bg_refresh"):
            st.fragment(_bg_refresh_body, run_every=2)(running, section)
        st.fragment(_bg_rows, run_every=2)(running)


def sample_banner():
    """Full-width banner. Sample props must not be readable as live picks."""
    st.markdown(
        '<div class="sample-banner">Sample data — not live picks. '
        'These props are examples for layout only. Pull a game for real odds.</div>',
        unsafe_allow_html=True)


def _pull_missing(sport, missing, markets, sharp, exchanges, stale_min, min_prob, alts, primary):
    if not missing:
        return
    cost = credits_per_game(markets, sharp, exchanges, alts) * len(missing)
    if st.button(f"⚡ Pull {len(missing)} game{'s' if len(missing) > 1 else ''} without a board (~{cost} credits)",
                 width="stretch", type="primary" if primary else "secondary",
                 key=f"pull_missing_{sport}"):
        _tp, stop = st.session_state.get("team_props", True), []

        def _pull_new(g):
            if stop:  # one game failed: don't spend credits on the rest
                raise stop[0]
            try:
                return load_game(sport, g, markets, sharp, exchanges, stale_min, min_prob,
                                 alts=alts, team_props=_tp)
            except Exception as e:
                stop.append(e)
                raise
        for _gv, e in pull_watched(missing, _pull_new, f"Pulling {SPORT_LABEL.get(sport, sport)}", workers=1):
            if isinstance(e, requests.HTTPError):
                st.error(f"Odds API error: {redact(e)}")
                break
            if e is not None:
                raise e
        boards_cached.clear()
        st.rerun()


def best_tonight(sport, games, boards, min_prob, markets, sharp, exchanges, alts, stale_min):
    games = [g for g in ui_guard.dict_rows(games) if g.get("id")]
    boards = boards if isinstance(boards, dict) else {}
    have = {g["id"]: boards[g["id"]] for g in games
            if isinstance(boards.get(g["id"]), dict)}
    missing = [g for g in games if g["id"] not in have]
    if not have:
        # Live mode never fills the board with sample props on its own.
        # Preview is an explicit opt-in, and those rows stay out of the
        # parlay pool (returned as []).
        if st.session_state.get("preview_samples"):
            sample_banner()
            if st.button("Hide sample props", key="preview_samples_off", width="stretch"):
                st.session_state["preview_samples"] = False
                st.rerun()
            show(demo_board.sample_rows(), "gate", "sample", limit=4)
        elif st.button("Preview sample props", key="preview_samples_on", width="stretch"):
            st.session_state["preview_samples"] = True
            st.rerun()
        _pull_missing(sport, missing, markets, sharp, exchanges, stale_min, min_prob, alts, True)
        return []
    st.session_state["preview_samples"] = False
    _top_slot = st.container(key="top_play")
    _best_head = st.container(key="best_head", horizontal=True, vertical_alignment="center",
                              horizontal_alignment="distribute")
    with _best_head:
        st.subheader("Tonight's best bets", width="content", help=(
            "Ranked across the full saved slate. Search, verdict and order only change "
            "what is shown; filters affect this list only, not parlay building or engine rankings."))
    st.caption("Model picks. Not proven: in our own tests they haven't beaten the books' closing price.")
    scope_opts = [f"{SPORT_LABEL.get(sport, sport)} only", "⭐ Every sport"]
    ui_guard.repair_choice_state(st.session_state, "best_scope",
                                 scope_opts, scope_opts[0])
    # Read before it is drawn: the picker itself sits in the options menu.
    scope = st.session_state.get("best_scope") or scope_opts[0]
    rows = [r for gv in have.values()
            for r in ui_guard.dict_rows(gv.get("rows"))]
    pool, pool_games, pool_boards = None, games, list(have.values())
    if scope and scope.startswith("⭐"):
        _now = datetime.now(timezone.utc)
        cutoff = _now + timedelta(hours=30)
        _boards = []
        for sp in SPORTS:
            for gv in (boards_cached(sp, limit=20) or {}).values():
                if not isinstance(gv, dict):
                    continue
                game = gv.get("game") if isinstance(gv.get("game"), dict) else {}
                try:
                    if _now < ts(game["commence_time"]) < cutoff:
                        _boards.append(gv)
                except Exception:
                    continue
        pool_boards = [judged(gv, min_prob) for gv in _boards]
        # Next-game/exposure card must describe the same every-sport pool
        # as the picks below it, not just this sport's slate.
        pool_games = [gv["game"] for gv in _boards]
    pool = [c for gv in pool_boards for c in board_cards(gv)]
    _best_sig = tuple((gv.get("id"), gv.get("_judged")) for gv in pool_boards)
    _best_hit = st.session_state.get("_best_memo")
    if not (_best_hit and _best_hit[0] == _best_sig):
        _best_hit = st.session_state["_best_memo"] = (_best_sig, core.rank_best(pool))
    best = [dict(r) for r in _best_hit[1]]
    books_seen = sorted({b.get("book") for r in pool for b in (r.get("book_lines") or [])
                         if b.get("book")})
    # One line of board age above the cards. Refresh, parlay builders and
    # the book picker sit under the first card so a phone doesn't scroll
    # through them to reach a prop.
    age = max((board_age_min(gv) or 0) for gv in have.values())
    ok_, left_, _, _ = odds_key_status(core.odds_key())
    left_n = core.parse_credits(left_)
    credits = ""
    if left_n is not None:
        _pace, _today, _floor, _ = credit_day(left_n)
        _day = credit_pace.summary(_pace, _today, left_n, _floor)
        credits = f" · {left_n:,} credits left · {_day['spent']:,} used today (budget {_day['budget']:,})"
    mins_to_start = min((ts(g["commence_time"]) - datetime.now(timezone.utc)).total_seconds() / 60
                        for g in games) if games else None
    far = mins_to_start is not None and mins_to_start > 180
    if age is not None and age > 60 and not far:
        st.warning("⏳ Board is over an hour old — prices are too old for PLAY checks. "
                   "Tap 🔄 Refresh tonight's board below.")
    due = core.refresh_due_games(games, have)
    est = credits_per_game(markets, sharp, exchanges, alts) * len(due)
    refresh_label = (f"🔄 Refresh tonight's board ({len(due)} stale "
                     f"game{'s' if len(due) != 1 else ''} · up to ~{est} credits)"
                     if due else
                     "🔄 Refresh tonight's board (already fresh — reload saved boards)")
    if best:
        # Search and verdict filters only narrow what is displayed. The
        # complete ranked pool remains untouched for parlays and engine logic.
        with st.container(key="best_filters"):
            _best_tier = st.segmented_control(
                "Verdict", ["All", "PLAY", "HIGH", "Pending"],
                default="All", key=f"best_prop_tier_{sport}",
                format_func={"All": "All", "PLAY": "Plays", "HIGH": "High %",
                             "Pending": "Waiting"}.get,
                label_visibility="collapsed")
        with _best_head, st.popover("Search and sort"):
            _best_query = st.text_input(
                "Search best props", key=f"best_prop_search_{sport}",
                placeholder="Player, team or market")
            _best_sort = st.selectbox(
                "Order picks", list(slate_ui.PICK_SORTS),
                key=f"best_prop_sort_{sport}",
                help=("Changes display order only. Engine verdicts, confidence, "
                      "gates, and parlay selection are unchanged."))
            st.segmented_control("Leagues", scope_opts, default=scope_opts[0],
                                 key="best_scope")
        visible_best = best
        if _best_tier == "Pending":
            # The ranked list only holds plays and high-chance picks, so this
            # filter was always empty. Read the bets on hold from the board.
            visible_best = sorted((r for r in pool if signals.effective_verdict(r) == "PENDING"),
                                  key=lambda r: ui_guard.finite(core.edge_of(r), -1e9), reverse=True)
        if _best_query.strip():
            _q = _best_query.strip().casefold()
            visible_best = [r for r in visible_best if _q in " ".join((
                str(r.get("selection") or ""), str(r.get("player/team") or ""),
                str(r.get("market") or ""), str(r.get("pick") or ""),
                str(r.get("team") or ""))).casefold()]
        _tier_map = {"PLAY": "PLAY", "HIGH": "HIGH", "Pending": "PENDING"}
        if _best_tier in _tier_map:
            _wanted = _tier_map[_best_tier]
            visible_best = [r for r in visible_best
                            if signals.effective_verdict(r) == _wanted]
        visible_best = slate_ui.sort_props(visible_best, _best_sort)
        # The first-ranked PLAY is printed as the ticket at the top, so the list
        # under it starts at the second. Any filter or sort shows the whole list.
        top = best[0] if signals.effective_verdict(best[0]) == "PLAY" else None
        if top:
            with _top_slot:
                show([top], "gate", "top", limit=1, compact=True, ticket=True,
                     adjust_lines=True, adjust_rows=pool)
            if not _best_query.strip() and _best_tier in (None, "All") \
                    and _best_sort == slate_ui.PICK_SORTS[0]:
                visible_best = [r for r in visible_best if r is not top]
        if visible_best:
            with st.container(key="best_cards"):
                show(visible_best, "gate", "b", limit=6, compact=True,
                     adjust_lines=True, adjust_rows=pool)
        elif top:
            st.caption("That's the only one that made the list tonight.")
        else:
            st.info("No top-ranked props match those filters. Clear the search or choose All.")

        tonight_10s(pool, pool_games)

        # Research-only opportunity panel. Use the engine's canonical
        # probability, same-contract no-vig market anchor and best executable
        # American price; never changes gates, verdicts, ranking or parlays.
        value_rows = value_discovery.discover_board(
            pool, core.canonical_prob, core.market_anchor)
        if value_rows:
            longshots = [r for r in value_rows if r.get("longshot_value")]
            with st.expander("💎 Value Finder & Longshot Radar", expanded=False):
                st.caption(
                    "Price-aware research: positive expected value and edge versus "
                    "the no-vig market. This does not override the five gates or "
                    "change the engine's picks, stakes or parlays.")
                left, right = st.columns(2, gap="medium")
                with left:
                    st.markdown("**Best mispriced opportunities**")
                    for candidate in value_rows[:5]:
                        name = ui_guard.text(candidate.get("selection") or
                                             candidate.get("player/team") or "Prop", 48)
                        pick = ui_guard.text(candidate.get("pick") or
                                             candidate.get("market") or "", 48)
                        edge = candidate["edge_pp"]
                        ev = candidate["ev_per_unit"] * 100
                        odds = ui_guard.text(candidate.get("best odds") or
                                             candidate.get("price"), 12)
                        st.markdown(
                            f"- **{name}** · {pick} · Edge **{edge:+.1f} pp** · "
                            f"EV **{ev:+.1f}% / unit** · {odds}")
                with right:
                    st.markdown("**Longshot Radar**")
                    if not longshots:
                        st.caption("No longshots currently clear both the EV and market-edge checks.")
                    for candidate in longshots[:5]:
                        name = ui_guard.text(candidate.get("selection") or
                                             candidate.get("player/team") or "Prop", 48)
                        pick = ui_guard.text(candidate.get("pick") or
                                             candidate.get("market") or "", 48)
                        prob = core.canonical_prob(candidate)
                        edge = candidate["edge_pp"]
                        ev = candidate["ev_per_unit"] * 100
                        odds = ui_guard.text(candidate.get("best odds") or
                                             candidate.get("price"), 12)
                        st.markdown(
                            f"- **{name}** · {pick} · {prob:.1%} model chance · "
                            f"{edge:+.1f} pp edge · {ev:+.1f}% EV / unit · {odds}")
        n_legs = ui_guard.int_slider(ui_prefs().get("parlay_legs"), 2, 6, 4)
        st.caption("Fill a parlay slip from tonight's list")
        c1, c2, c3 = button_row("best_parlay", spec=[3, 2, 3])
        if c1.button(f"Best {n_legs} plays", width="stretch", type="primary"):
            chosen, built = auto_parlay(pool, n_legs, "ev")
            st.toast(f"Built {len(chosen)}-leg slip: {built}")
            _open_parlay()
            st.rerun()
        if c2.button(f"Safest {n_legs}", width="stretch"):
            chosen, built = auto_parlay(pool, n_legs, "prob")
            st.toast(f"Built {len(chosen)}-leg slip: {built}")
            _open_parlay()
            st.rerun()
        picked_n = c3.selectbox("Parlay legs", [2, 3, 4, 5, 6],
                                index=[2, 3, 4, 5, 6].index(n_legs)
                                if n_legs in (2, 3, 4, 5, 6) else 2,
                                format_func=lambda n: f"{n} legs",
                                label_visibility="collapsed", key="parlay_legs_pick")
        if picked_n != n_legs:
            save_ui_prefs(parlay_legs=picked_n)
            st.rerun()
    else:
        far_only = games and min((ts(g["commence_time"]) - datetime.now(timezone.utc)).total_seconds() / 60
                                 for g in games) > 180
        st.markdown(ui_panels.empty_html(
            "Preview board" if far_only else "Nothing passes yet",
            "PLAY checks run closer to game time when prices refresh." if far_only else
            "Nothing passes the checks in tonight's pulled games yet — no forced picks."),
            unsafe_allow_html=True)
        if not far_only:
            st.button("🎯 See the close shots — bets nearest to a play", key="to_close_shots",
                      width="stretch", on_click=_go_section, args=("🎯 Close shots",))
    st.caption(f"Oldest board {age_words(age)} old{credits}."
               + (" Saved board only — it refreshes closer to game time." if far else ""))
    refreshing = bg_refresh.active(sport)
    if refreshing:
        refresh_label = "🔄 Refreshing in the background…"
    if st.button(refresh_label, width="stretch", key=f"refresh_tonight_{sport}", disabled=refreshing,
                 type="primary" if age is not None and age > 60 and not far else "secondary"):
        _msg = refresh_tonight_board(
            sport, due, markets, sharp, exchanges, stale_min, min_prob, alts)
        if _msg:
            st.session_state["refresh_msg"] = (sport, _msg)
        else:
            st.session_state.pop("refresh_msg", None)
        st.rerun()
    rm = st.session_state.pop("refresh_msg", None)
    if rm and rm[0] == sport:
        st.caption("🔄 " + rm[1])
    if books_seen:
        # Below the cards, collapsed: picking your book is a once-ever
        # setting, not something between Justin and the first pick. The
        # cards above already use the saved book for line-shop warnings;
        # changing it reruns and repaints them.
        cur = ui_prefs().get("your_book")
        book_label = f"🏦 Your book: {cur} (line-shop warnings)" if cur else \
            "🏦 Your book (for line-shop warnings)"
        with st.expander(book_label, expanded=False):
            opts = ["(pick your book)"] + books_seen[:100]
            ui_guard.repair_choice_state(st.session_state, "your_book_pick",
                                         opts, opts[0])
            picked_book = st.selectbox("Your book (for line-shop warnings)", opts,
                                       index=opts.index(cur) if cur in opts else 0,
                                       key="your_book_pick")
            if picked_book != "(pick your book)" and picked_book != cur:
                save_ui_prefs(your_book=picked_book)
                st.rerun()
    _pull_missing(sport, missing, markets, sharp, exchanges, stale_min, min_prob, alts, False)
    return rows


@st.cache_data(ttl=600, show_spinner=False, max_entries=1)
def record_strip():
    """How the app's own highlights have done over the last 30 days."""
    if not SB_ON:
        return ""
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    try:
        done = core._paged("props_picks", {"select": "verdict,result,price", "result": "in.(win,loss)",
                                           "commence_time": f"gt.{since}", "order": "pick_key.asc"},
                           strict=True)
    except Exception:
        return ""
    cells = []
    for v, lab, col in (("PLAY", "✅ PLAY", "#2FD17C"), ("HIGH", "🔥 HIGH %", "#FFB020")):
        rs = [p for p in ui_guard.dict_rows(done) if p.get("verdict") == v]
        if len(rs) < 3:
            continue
        w = sum(p.get("result") == "win" for p in rs)
        roi = 0.0
        for p_ in rs:
            try:
                roi += (decimal(p_["price"]) - 1
                        if p_.get("result") == "win" and p_.get("price")
                        else -1)
            except Exception:
                roi -= 1
        roi /= len(rs)
        cells.append(f'<div class="vr"><span>{lab}</span><b style="color:{col}">{w}-{len(rs) - w}</b>'
                     f'<em>{roi:+.0%} ROI</em></div>')
    if not cells:
        return ""
    return H(f'<div class="rstrip"><div class="rt">Last 30 days</div>{"".join(cells)}</div>')


def age_words(m):
    m = int(ui_guard.clamp(m, 0, 10 ** 9, 0))
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m < 24 * 60 else f"{m // 1440} days"




def bankroll_cfg():
    """Bankroll settings from props_settings (JSON), defaults if unset/offline."""
    try:
        return bankroll.parse_config(core.setting(bankroll.SETTING_KEY) if SB_ON else None)
    except Exception:
        return bankroll.parse_config(None)


def bankroll_saved():
    try:
        return bool(SB_ON and bankroll.is_saved_config(core.setting(bankroll.SETTING_KEY)))
    except Exception:
        return False
def open_exposure_items():
    if not SB_ON:
        return []
    return (bankroll.normalize(ui_guard.dict_rows(cached_tickets()), "ticket")
            + bankroll.normalize(ui_guard.dict_rows(cached_bets()), "bet"))


def bankroll_panel(compact=False):
    """Bankroll, open exposure and concentration warnings in one glance.
    Compact (Tonight) is one line; defaults are labeled until saved."""
    if not SB_ON:
        return
    cfg = bankroll_cfg()
    items = open_exposure_items()
    exp = bankroll.exposure(items)
    default_note = "" if bankroll_saved() else " (default — set yours in ⚙️ Settings)"
    if compact:
        st.caption(f"💰 Bankroll ${cfg['bankroll']:,.0f}{default_note} · 1u = "
                   f"${cfg['unit_dollars']:g} · open ${exp['total']:,.0f} "
                   f"({exp['count']} open, {100 * exp['total'] / cfg['bankroll']:.0f}%)")
        for w in bankroll.overlap_warnings(items, cfg)[:2]:
            st.caption(w)
        return
    cols = st.container(key="metricrow_bankroll").columns(4)
    cols[0].metric("💰 Bankroll" + ("" if bankroll_saved() else " (default)"),
                   f"${cfg['bankroll']:,.0f}", f"1u = ${cfg['unit_dollars']:g}", delta_color="off", delta_arrow="off")
    if default_note and st.session_state.get("last_section") != "⚙️ Settings":
        # In Settings the bankroll form sits right above this and says the same.
        st.caption("Bankroll and unit are defaults — set yours in ⚙️ Settings.")
    cols[1].metric("Open exposure", f"${exp['total']:,.0f}",
                   f"{exp['count']} open · {100 * exp['total'] / cfg['bankroll']:.0f}% of bankroll", delta_color="off", delta_arrow="off")
    cols[2].metric("Max bet", f"${cfg['bankroll'] * cfg['max_bet_pct'] / 100:,.0f}",
                   f"{cfg['max_bet_pct']:g}% cap", delta_color="off", delta_arrow="off")
    cols[3].metric("Day cap left",
                   f"${max(0.0, cfg['bankroll'] * cfg['max_day_pct'] / 100 - exp['total']):,.0f}",
                   f"{cfg['max_day_pct']:g}% cap", delta_color="off", delta_arrow="off")
    for w in bankroll.overlap_warnings(items, cfg)[:8]:
        st.caption(w)
    if exp["total"]:
        for title, rows in (("By game", exp["by_game"]), ("By player", exp["by_player"]),
                            ("By market", exp["by_market"])):
            if rows:
                st.caption(title + ": " + " · ".join(
                    f"{r['name']} ${r['dollars']:,.0f}" for r in rows[:6]))
def bankroll_record_section(league="All"):
    """Bankroll curve + drawdown/ROI from graded tickets and bets."""
    if not SB_ON:
        return
    cfg = bankroll_cfg()
    graded = [t for t in ui_guard.dict_rows(cached_tickets())
              if t.get("result")] + \
             [b for b in ui_guard.dict_rows(cached_bets())
              if b.get("result")]
    graded = pm_ui.filter_by_league(graded, league)
    curve = bankroll.bankroll_curve(graded, cfg)
    st.subheader("💰 Bankroll")
    bankroll_panel()
    if not curve["n"]:
        st.caption("Set your bankroll in ⚙️ Settings. The curve starts once tickets/bets "
                   "with a stake are graded.")
        return
    cols = st.container(key="metricrow_curve").columns(4)
    cols[0].metric("Bankroll now", f"${curve['current']:,.0f}",
                   f"{curve['profit']:+,.0f} from ${curve['start']:,.0f} start")
    cols[1].metric("ROI on stakes", f"{curve['roi']:+.1%}" if curve["roi"] is not None else "—",
                   f"${curve['staked']:,.0f} staked · {curve['n']} graded")
    cols[2].metric("Max drawdown", f"${curve['max_drawdown']:,.0f}",
                   f"{curve['max_drawdown_pct']:.1f}% from peak")
    cols[3].metric("Open exposure",
                   f"${bankroll.exposure(open_exposure_items())['total']:,.0f}")
    # The chart adds up each bet's profit itself, so hand it the change per bet,
    # not the running balance.
    _pts = curve["points"]
    st.markdown(profit_chart_html([(now[0], now[1] - was[1])
                                    for was, now in zip(_pts, _pts[1:])]),
                unsafe_allow_html=True)
    scope = f"{league} only. " if league not in (None, "All") else ""
    st.caption(f"{scope}Curve = starting bankroll (⚙️ Settings) + graded ticket/bet profit. "
               "Open stakes are exposure above, not subtracted until graded.")


def exposure_candidate_warnings(legs, stake=0.0):
    if not SB_ON or not legs:
        return
    for w in bankroll.candidate_warnings(open_exposure_items(), legs, stake, bankroll_cfg()):
        st.caption(w)


def watchlist_panel(gv=None):
    """Star a prop with a target price; the scheduled pull ntfy-alerts on a hit."""
    with st.expander("⭐ Watchlist — price-target alerts", expanded=False):
        if not SB_ON:
            st.caption("Turn on Supabase in ⚙️ Settings to save a watchlist.")
            return
        try:
            entries = ui_guard.dict_rows(cached_watchlist())
        except Exception as e:
            st.caption(plain_db_error(e))
            return
        gv = gv if isinstance(gv, dict) else {}
        rows = ui_guard.dict_rows(gv.get("rows"))
        if rows and ui_guard.render_rows(core.combine_cards(rows)):
            event_id = (gv or {}).get("id") or rows[0].get("event_id") or "game"
            # Star the combined card's headline option, not one line of
            # the same prop per book/line. Hit checks below still scan
            # every row, so an entry watched at a non-headline line
            # still matches its exact line.
            cards = ui_guard.render_rows(core.combine_cards(rows))
            labels = [f"{r['player/team']} {r['pick']} ({r['market']}) {r['best odds']}"
                      for r in cards]
            # Widget keys carry the event/selection: a target typed for one
            # pick must never carry over to the next pick or game.
            ui_guard.repair_index_state(st.session_state,
                                        f"wl_pick_{event_id}", len(cards))
            pick_i = st.selectbox("Star a bet from this game", range(len(cards)),
                                  format_func=lambda i: labels[i],
                                  key=f"wl_pick_{event_id}")
            r = cards[pick_i]
            pick_key = f"{event_id}_{r.get('selection')}_{r.get('side')}_{r.get('point')}"
            c1, c2 = st.columns(2)
            label = c1.selectbox("Alert me when", ["Odds at least", "Kalshi cents at most"],
                                 key=f"wl_type_{pick_key}")
            ttype = "american" if label == "Odds at least" else "cents"
            kq = ui_panels.kalshi_quote(r) or {}
            price_n = ui_guard.finite(r.get("price"), None)
            default = price_n if ttype == "american" and price_n is not None else \
                float(kq.get("ask_cents") or watchlist.implied_cents(price_n) or 55)
            default = ui_guard.clamp(default, -100000, 100000, 55.0)
            target = c2.number_input(label, value=default, step=1.0,
                                     key=f"wl_target_{pick_key}_{ttype}")
            if st.button("⭐ Add to watchlist", key=f"wl_add_{pick_key}"):
                try:
                    entry = watchlist.entry_from_row(r, target, ttype)
                    already = any(watchlist.entry_key(e) == watchlist.entry_key(entry)
                                  for e in entries)
                    watchlist.add_entry(core.sb, entry)
                    try:
                        watchlist.track_game(core.sb, r.get("sport"),
                                         gv.get("game") or {},
                                             opening_at=gv.get("pulled"))
                    except Exception:
                        pass
                    cached_watchlist.clear()
                    st.toast("Already watching that one." if already else
                             "Watching — you'll get a push when the price hits.")
                    st.rerun()
                except Exception as e:
                    st.error(plain_db_error(e))
        if not entries:
            st.caption("Nothing watched yet. Open a game and star a bet above, "
                       "or tap ⭐ Watch on any bet card.")
        for e in entries:
            c1, c2 = st.columns([5, 1])
            hit = any(watchlist.target_hit(e, r) for r in rows)
            c1.markdown(f"{'🟢 ' if hit else ''}**{watchlist.label(e)}**"
                        f"<br><small>{e.get('game') or ''}</small>", unsafe_allow_html=True)
            if c2.button("Remove", key=f"wl_rm_{e.get('id') or id(e)}"):
                try:
                    watchlist.remove_entry(core.sb, e.get("id"))
                    cached_watchlist.clear()
                    st.rerun()
                except Exception as exc:
                    st.error(plain_db_error(exc))
def tonight_digest(boards, total_games=None, game_ids=None):
    """One status strip: PLAY / HIGH / Pending + pulled scope.

    Was three big metric columns plus captions repeating what Tonight-10s
    and best_tonight already said; the first card now comes sooner. Counts
    still come from signals.digest_counts on the rejudged boards, so the
    strip can never disagree with the cards (verdict logic untouched)."""
    # boards holds every upcoming board for the sport; the digest is about
    # tonight's slate only, or it reads "2 of 1 games pulled".
    boards = boards if isinstance(boards, dict) else {}
    if game_ids is not None:
        boards = {k: v for k, v in boards.items() if k in set(game_ids)}
    cards = [c for b in boards.values() for c in board_cards(b)]
    if not cards:
        # Sample props are never the default. The preview button under
        # Tonight's best bets is the only way to see them, and it labels
        # every card SAMPLE. Skip this box once that preview is open so
        # it doesn't sit above the sample cards.
        if total_games and not st.session_state.get("preview_samples"):
            st.markdown(ui_panels.empty_html(
                "No games pulled yet",
                f"0 of {total_games} games on the board. Pull a game below for real odds."),
                unsafe_allow_html=True)
        return
    d = signals.digest_counts(cards)
    bits = [f'<span class="play"><b>{d["play"]}</b> play{"" if d["play"] == 1 else "s"}</span>',
            f'<span class="high"><b>{d["high"]}</b> high %</span>']
    if d["pending"]:
        bits.append(f"<span><b>{d['pending']}</b> waiting on news</span>")
    if d.get("steam"):
        bits.append(f"<span><b>{d['steam']}</b> moving fast</span>")
    if d.get("stale"):
        bits.append(f'<span class="warn"><b>{d["stale"]}</b> with an old price, check the book</span>')
    st.markdown(H(
        '<section class="bb-board-pulse" aria-label="Tonight at a glance">'
        f'<div class="status-strip">{"".join(bits)}</div></section>'),
        unsafe_allow_html=True)


def tonight_slate_header(sport, day, games, boards):
    """A compact, honest slate overview above ranked picks and matchups."""
    games = ui_guard.dict_rows(games)
    boards = boards if isinstance(boards, dict) else {}
    pulled = sum(1 for g in games if isinstance(boards.get(g.get("id")), dict))
    try:
        date_label = "tonight" if day == slate_night().date() else day.strftime("%A")
    except Exception:
        date_label = "up next"
    sport_label = str(SPORT_LABEL.get(sport, sport))
    sport_label = sport_label.split(" ", 1)[-1] if not sport_label[:1].isalnum() else sport_label
    n = len(games)
    loaded = ("every game has prices" if pulled == n else
              "no prices yet" if not pulled else f"{pulled} with prices")
    st.markdown(ui_board.slate_head_html(
        f"{sport_label} {date_label}",
        f"{n} game{'' if n == 1 else 's'}, {loaded}"), unsafe_allow_html=True)


def clear_slate_filters(sport):
    """Reset Tonight's search, verdict filter and sort before widget creation."""
    st.session_state[f"tonight_game_search_{sport}"] = ""
    st.session_state[f"slate_filter_{sport}"] = "All"
    st.session_state[f"slate_sort_{sport}"] = "Start time"


def tonight_tab(sport, markets, sharp, exchanges, stale_min, min_prob, alts):
    sel = st.session_state.get("game")
    if not isinstance(sel, dict) or not sel.get("id"):
        sel = None
        st.session_state.pop("game", None)
    if sel and sel.get("sport") == sport:
        a, b = button_row("game_nav")
        a.button("← All games", on_click=close_game, width="stretch")
        # Already on its way: show the saved board and don't pay for this game twice.
        coming = bg_refresh.pending(sport, sel["id"])
        refresh = b.button("🔄 Refreshing…" if coming else "🔄 Pull fresh odds",
                           width="stretch", disabled=coming) and not coming
        gv = st.session_state.get("gv")
        if not isinstance(gv, dict) or gv.get("id") != sel["id"]:
            gv = None
        if not gv and not refresh:
            stored = boards_cached(sport, [sel["id"]]).get(sel["id"])
            if isinstance(stored, dict) and (
                    coming or (board_age_min(stored) or 10 ** 9) <= core.reuse_min()):
                gv = stored  # saved pull: costs no credits
        if refresh or not gv:
            if refresh:
                core.evict_cached_odds(sel["id"])
            _meter = (st.empty(), st.empty())
            _skel = skeleton("Your board shows here when it's ready.")
            fn, _tp = core.refresh_game if refresh else load_game, st.session_state.get("team_props", True)
            gv, _err = pull_watched(
                [sel], lambda g: fn(sport, g, markets, sharp, exchanges, stale_min, min_prob,
                                    alts=alts, team_props=_tp),
                "Refreshing this game" if refresh else "Pulling this game", slots=_meter)[0]
            _skel.empty()
            if isinstance(_err, requests.HTTPError):
                st.error(f"Odds API error: {redact(_err)}. Check your key or remaining credits.")
                return []
            if _err is not None:
                raise _err
            boards_cached.clear()
            gv = gv if isinstance(gv, dict) else {}
            rf = gv.get("refresh") if isinstance(gv.get("refresh"), dict) else None
            if rf and not rf.get("full"):
                name = lambda k: MARKET_NAMES.get(
                    str(k).removesuffix("_alternate"), str(k))
                if rf.get("changed"):
                    st.toast(f"Re-pulled {len(rf['changed'])} market(s) that moved: "
                             + ", ".join(dict.fromkeys(
                                 name(k) for k in rf["changed"]))
                             + f". Kept {len(rf.get('kept') or [])} unchanged from your saved pull.")
                else:
                    st.toast("No prices moved since your last pull — used the saved odds (1 credit to check). "
                             "Injuries and stats were refreshed.")
            if refresh and not gv.get("rows"):
                kept = boards_cached(sport, [sel["id"]]).get(sel["id"])
                if isinstance(kept, dict) and kept.get("rows"):
                    gv = kept  # core.save_board kept it too
                    st.warning("The odds service sent no prices for this game just now, so this is "
                               "your last saved board. Try again in a few minutes.")
        gv = rejudge(gv, min_prob)
        gv = gv if isinstance(gv, dict) else {"rows": []}
        st.session_state.gv = gv
        if gv.get("credits"):
            st.session_state.last_credits = gv["credits"]
        if SB_ON and st.session_state.get("tracked_game") != sel["id"]:
            st.session_state.tracked_game = sel["id"]
            try:  # opening snapshot already saved by the pull; closing is forced pre-game
                watchlist.track_game(core.sb, sport, sel, opening_at=gv.get("pulled"))
            except Exception:
                pass
        age = board_age_min(gv)
        st.caption(f"💾 Odds pulled {age_words(age)} ago and saved — reopening costs no credits. "
                   "Tap 🔄 for fresh prices (lines move, especially near game time).")
        # A saved board can still be useful for research, but old prices should
        # never look current when someone is deciding whether to place a bet.
        if age is not None and age > 60:
            st.warning(
                f"⏳ These saved odds are {age_words(age)} old. Treat prices and "
                "edge estimates as potentially outdated; pull fresh odds before acting."
            )
        game_view(gv, min_prob)
        watchlist_panel(gv)
        if gv.get("credits"):
            st.caption(f"API credits left: {gv['credits']}")
        return ui_guard.dict_rows(gv.get("rows"))

    offline_note = ""
    try:
        day, games = tonight_games(list_events(sport))
    except Exception as e:
        # Last-board resilience: the Odds API being unreachable must
        # not blank a slate we already pulled. Fall back to the saved
        # boards' games, clearly labeled; only error when there is
        # genuinely nothing saved to show.
        core.log_fail("odds api", e)
        saved = boards_cached(sport, limit=20)
        games = sorted(
            (gv["game"] for gv in saved.values()
             if isinstance(gv, dict) and isinstance(gv.get("game"), dict)
             and gv["game"].get("id") and gv["game"].get("commence_time")),
            key=lambda g: str(g["commence_time"]))
        if not games:
            if isinstance(e, requests.HTTPError):
                st.error(f"Odds API error: {redact(e)}. Check your key.")
            else:
                st.error("Couldn't get tonight's odds, and there's no saved "
                         "board to show instead. Check your connection and try "
                         "again in a minute.")
            return []
        try:
            day = ts(games[0]["commence_time"]).astimezone(LOCAL_TZ).date()
        except Exception:
            day = datetime.now(LOCAL_TZ).date()
        offline_note = ("📴 Couldn't reach the Odds API — showing your "
                        "last saved board. Prices may have moved; "
                        "pulls resume when it's back.")
    games = [g for g in ui_guard.dict_rows(games)
             if g.get("id") and g.get("home_team") and g.get("away_team")
             and g.get("commence_time")]
    games = list({str(g["id"]): g for g in games}.values())
    if not games:
        st.markdown(ui_panels.empty_html(
            f"No {sport} games up",
            "Nothing is on the board for this sport. The next slate usually posts the day before."),
            unsafe_allow_html=True)
        return []
    boards = boards_cached(sport, [g["id"] for g in games])
    boards = boards if isinstance(boards, dict) else {}
    if offline_note:
        st.warning(offline_note)
    elif boards_offline(sport):
        st.warning("📴 Couldn't reach your saved boards — showing the "
                   "last ones loaded this session. Prices may have "
                   "moved since.")
    # Rejudge ONCE before the overview/digest/best/games so every count
    # on screen agrees with the cards below.
    for g in games:
        if isinstance(boards.get(g["id"]), dict):
            boards[g["id"]] = judged(boards[g["id"]], min_prob)
    tonight_slate_header(sport, day, games, boards)
    tonight_digest(boards, total_games=len(games), game_ids=[g["id"] for g in games])
    _lineup_line = lineup_news_line({g["id"]: boards[g["id"]] for g in games
                                     if isinstance(boards.get(g["id"]), dict)})
    if _lineup_line:
        st.caption(_lineup_line)
    # Price first: it's the only part of a bet's value that doesn't need the model to be right (SIM_REVIEW.md).
    best_prices_section(boards, show_empty=bool(boards))
    rows = best_tonight(sport, games, boards, min_prob, markets, sharp, exchanges, alts, stale_min)
    today = datetime.now(LOCAL_TZ).date()
    _games_head = st.container(key="games_head", horizontal=True, vertical_alignment="center",
                               horizontal_alignment="distribute")
    with _games_head:
        st.subheader("Tonight's games" if day == today else f"{day:%A, %b %-d}", width="content")
    am = st.session_state.get("auto_msg")
    if isinstance(am, (list, tuple)) and len(am) == 2 and am[0] == sport:
        st.caption("⚡ " + str(am[1]))
    # Search, filter and sort the whole slate, then cap what's drawn: capping
    # first hid every game past #60 from the search and the PLAY filter on big
    # college nights (Dec 24 2026 review).
    shown_games, total_games = list(games), len(games)
    _filter_slot = st.container(key="slate_controls")
    with _games_head, st.popover("Search and sort"):
        matchup_query = st.text_input(
            "Find a matchup", key=f"tonight_game_search_{sport}",
            placeholder="Either team")
        ui_guard.repair_choice_state(st.session_state, f"slate_sort_{sport}",
                                     list(slate_ui.SORTS), "Start time")
        st.selectbox("Sort games", list(slate_ui.SORTS), key=f"slate_sort_{sport}")
    if matchup_query.strip():
        _q = matchup_query.strip().casefold()
        shown_games = [g for g in shown_games
                       if _q in str(g.get("away_team") or "").casefold()
                       or _q in str(g.get("home_team") or "").casefold()]
        st.caption(f"{len(shown_games)} matching matchup(s) · best bets above still scan the full slate.")
    # Build status counts once from the already-loaded boards. These controls
    # only filter/sort the current slate; they never trigger another data pull.
    slate_status = {}
    for _game in shown_games:
        _board = boards.get(_game["id"])
        if isinstance(_board, dict):
            # Cards built once from core.combine_cards; existing board only,
            # no new odds pull.
            _cards = board_cards(_board)
            slate_status[str(_game["id"])] = {
                "pulled": True,
                "plays": sum(signals.effective_verdict(r) == "PLAY" for r in _cards),
                "high": sum(signals.effective_verdict(r) == "HIGH" for r in _cards),
                "pending": sum(signals.effective_verdict(r) == "PENDING" for r in _cards),
                "props": len(_cards),
            }
        else:
            slate_status[str(_game["id"])] = {
                "pulled": False, "plays": 0, "high": 0, "pending": 0, "props": 0,
            }
    _filter_key = f"slate_filter_{sport}"
    _sort_key = f"slate_sort_{sport}"
    ui_guard.repair_choice_state(st.session_state, _filter_key,
                                 list(slate_ui.FILTERS), "All")
    _filter_counts = slate_ui.filter_counts(shown_games, slate_status)
    _filter_names = {"All": "All", "PLAY": "With plays", "HIGH": "High %", "Unpulled": "No prices"}
    _filter_labels = {
        name: f"{_filter_names.get(name, name)} {_filter_counts.get(name, 0)}"
        for name in slate_ui.FILTERS
    }
    _filter_slot.segmented_control(
        "Show games", list(slate_ui.FILTERS), key=_filter_key,
        format_func=_filter_labels.get, label_visibility="collapsed",
        required=True)
    _visible = slate_ui.filter_games(
        shown_games, slate_status,
        show=st.session_state.get(_filter_key, "All"),
        sort=st.session_state.get(_sort_key, "Start time"))
    _n_match = len(_visible)
    _visible, _ = ui_guard.cap_rows(_visible, ui_guard.MAX_GAMES)
    if _n_match > len(_visible):
        st.caption(f"Showing the first {len(_visible)} of {_n_match} matching games "
                   "so this page stays fast on your phone. Best bets above still "
                   "scan the full slate.")
    if not _visible:
        if matchup_query.strip() and not shown_games:
            st.info("No matchups found. Try a shorter team name or clear the search.")
        else:
            st.info("No games match these filters. Choose All or reset the search and filters.")
        st.button("Clear search & filters", key=f"slate_clear_{sport}",
                  width="stretch", on_click=clear_slate_filters, args=(sport,))
    look = team_look(sport, [{"commence_time": g["commence_time"]}
                             for g, *_ in _visible])
    scores = scores_for_games(sport, [g for g, *_ in _visible])
    if not isinstance(scores, dict):
        scores = {}
    _grid = st.container(key="games_grid")
    for g, _stat, _p, _h, _props in _visible:
        if _stat.get("pulled"):
            status = ", ".join(x for x in (
                f"<b>{_stat['plays']} play{'' if _stat['plays'] == 1 else 's'}</b>" if _stat["plays"] else "",
                f"<em>{_stat['high']} high %</em>" if _stat["high"] else "",
                f"{_stat['pending']} waiting" if _stat["pending"] else "") if x) \
                or "no plays yet"
        else:
            status = "no prices yet"
        # The whole tile is the button: it lies over the matchup, and its
        # words are there for screen readers.
        with _grid.container(key=f"gametile_{zlib.crc32(str(g['id']).encode())}"):
            st.markdown(matchup_html(g, look, status, score=scores.get(g["id"])),
                        unsafe_allow_html=True)
            st.button(f"View props for {g['away_team']} at {g['home_team']}",
                      key=f"g_{sport}_{g['id']}",
                      on_click=open_game, args=(g, sport), width="stretch")
    bankroll_panel(compact=True)
    watchlist_panel()
    strip = record_strip()
    if strip:
        st.markdown(strip, unsafe_allow_html=True)
    return rows
def toggle_leg(k, r):
    legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
    r = ui_guard.render_row(r)
    if r is None:
        st.session_state["parlay"] = legs
        return
    k = str(k)
    if k in legs:
        del legs[k]
    else:
        # One leg per combined card: adding a different line of a prop
        # already on the slip replaces it instead of nesting both.
        for old in [x for x, leg in legs.items()
                    if core.card_key(leg) == core.card_key(r)]:
            del legs[old]
        if len(legs) < ui_guard.MAX_PARLAY_LEGS:
            legs[k] = r
    st.session_state["parlay"] = legs




def auto_parlay(rows, n, by):
    """Build a slip from PLAY legs first, HIGH only to fill, never NO/PENDING
    silently. Returns (chosen, tier_label)."""
    chosen, games = [], set()
    # Headline options only: Safest must not pick a deep alt line whose
    # card displays a different (most-likely main) line.
    n = ui_guard.int_slider(n, 1, 6, 3)
    pool = [r for r in ui_guard.render_rows(
                core.combine_cards(ui_guard.dict_rows(rows)))
            if not r.get("alerts")
            and (by == "prob" or (ui_guard.finite(r.get("ev"), 0) or 0) > 0)
            and signals.effective_verdict(r) in ("PLAY", "HIGH")
            and not (r.get("sport") == "NHL" and r.get("market") == "Team Total")]
    for tier in ("PLAY", "HIGH"):
        for r in sorted([r for r in pool if signals.effective_verdict(r) == tier],
                        key=lambda r: ui_guard.finite(r.get(by), 0) or 0,
                        reverse=True):
            event_id = r.get("event_id")
            if event_id in games or pk(r) in {pk(c) for c in chosen}:
                continue
            chosen.append(r)
            games.add(event_id)
            if len(chosen) == n:
                break
        if len(chosen) == n:
            break
    st.session_state.parlay = {pk(r): r for r in chosen}
    plays = sum(signals.effective_verdict(r) == "PLAY" for r in chosen)
    label = (f"{plays} PLAY" if plays == len(chosen)
             else f"{plays} PLAY + {len(chosen) - plays} HIGH — not all clean")
    st.session_state.parlay_tier_label = label
    return chosen, label












def _check_cards(cards, res, min_prob):
    """Run the checks on combined-card headline copies, then write the
    results back onto the board rows they came from, so the next rerun
    inherits the gates instead of re-checking the same cards."""
    todo = [r for r in ui_guard.dict_rows(cards) if "gates" not in r]
    if not todo or not isinstance(res, dict):
        return
    add_recent(todo, res.get("sport"), res.get("ctx") or {})
    apply_checks(todo, res.get("sport"), res.get("ctx") or {},
                 res.get("inj") or [], min_prob)
    by_pk = {pk(r): r for r in ui_guard.dict_rows(res.get("rows"))}
    for r in todo:
        orig = by_pk.get(pk(r))
        if orig is not None:
            orig.update({k: v for k, v in r.items()
                         if k not in ("options", "best_value", "card_key")})


def scan_tab(sport, max_games, min_prob, min_ev, sharp, exchanges, stale_min, hide_flagged):
    st.subheader("🔍 Scan games")
    st.caption("Scans several games at once and ranks the best value and most likely bets "
               "across all of them. Uses more API credits than opening one game.")
    st.caption("Games you've already pulled today are reused from your saved pulls (no credits); "
               "only games without one get pulled.")
    a_, b_ = st.container(key="btnrow_scan").columns(2)
    go = a_.button("🔍 Scan games", type="primary", width="stretch")
    force = b_.button("🔄 Re-pull all (credits)", width="stretch", help="Ignore saved pulls and spend credits on fresh odds for every game scanned")
    if go or force:
        _skel = skeleton("Scanning games — loading saved pulls, "
                         "pulling only what's missing…")
        with st.spinner("Loading saved pulls, pulling only what's missing…"):
            try:
                res = scan(sport, max_games, sharp, exchanges, stale_min, min_prob, force=force)
            except requests.HTTPError as e:
                _skel.empty()
                st.error(f"Odds API error: {redact(e)}. Check your key or remaining credits.")
                return []
            _skel.empty()
            boards_cached.clear()
            res = res if isinstance(res, dict) else {}
            st.toast(f"{res.get('reused', 0)} game(s) from saved pulls, "
                     f"{res.get('fresh', 0)} pulled with credits")
            v, l = filtered(ui_guard.dict_rows(res.get("rows")),
                            min_ev, min_prob, hide_flagged)
            _check_cards(v[:15] + l[:15], res, min_prob)
            log_picks(v + l)
            grade_pending(40)
            try:
                if core.grade_boards(5)[0]:   # finished games: save every bet's result for learning
                    core._graded_picks.clear()
            except Exception:
                pass
            st.session_state.res = res
            st.session_state.res_at = datetime.now(timezone.utc)
            st.session_state.pop("ai", None)

    res = st.session_state.get("res")
    if not isinstance(res, dict) or res.get("sport") != sport:
        return []
    games = [g for g in ui_guard.dict_rows(res.get("games"))
             if g.get("id") and g.get("home_team") and g.get("away_team")]
    ctx = res.get("ctx") if isinstance(res.get("ctx"), dict) else {}
    if not games:
        st.warning("No upcoming games found.")
        return []

    value, likely = filtered(ui_guard.dict_rows(res.get("rows")),
                             min_ev, min_prob, hide_flagged)
    value, likely = ui_guard.render_rows(value), ui_guard.render_rows(likely)
    _check_cards(value[:15] + likely[:15], res, min_prob)
    add_recent(value[:15] + likely[:15], res.get("sport"), ctx)

    _res_at = st.session_state.get("res_at")
    if isinstance(_res_at, datetime):
        if _res_at.tzinfo is None:
            _res_at = _res_at.replace(tzinfo=timezone.utc)
        _age_min = max(0.0, (datetime.now(timezone.utc) - _res_at).total_seconds() / 60)
        if _age_min > 120:
            st.warning(f"⏳ This scan is from {_res_at.astimezone(LOCAL_TZ):%-I:%M %p} "
                       f"({age_words(_age_min)} ago) — prices have moved. "
                       "Tap 🔍 Scan games for a fresh one.")
        elif _age_min > 20:
            st.caption(f"Scanned {age_words(_age_min)} ago.")
    tiles = [("Games scanned", len(games), ""), ("Value bets", len(value), "#4ade80"),
             ("Best edge", f"+{value[0]['ev']:.1f}%" if value else "—", "#4ade80"),
             ("API credits left", res.get("credits") or "—", "")]
    st.markdown(H('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="tl">{a}</div><div class="tv" style="color:{c or "#f8fafc"}">{b}</div></div>'
        for a, b, c in tiles) + "</div>"), unsafe_allow_html=True)
    if res.get("stale"):
        st.caption(f"Dropped {res['stale']} stale price(s) older than {stale_min} min.")
    try:
        _cov = core.setting("pull_coverage") if core.SB_ON else None
        import logutil as _lu
        _cline = _lu.credit_line(_cov, res.get("credits"),
                                 credits_at=st.session_state.get("res_at"))
        if _cline:
            st.caption(_cline)
    except Exception:
        pass
    # One answer across every game scanned, forced when nothing is a play.
    pick_of_the_night_section(
        [r for r in ui_guard.render_rows(res.get("rows")) if not (hide_flagged and r.get("alerts"))],
        "scanpick", when_play=True)

    t1, t2, t3, t4, t5 = st.tabs(["💰 Value bets", "🎯 Most likely", "🤖 AI breakdown",
                                  "🏟️ Game info", "🩹 Injuries & news"])
    with t1:
        st.caption(f"Priced better than fair odds at one book. Odds pulled {res.get('pulled', '')}.")
        with st.expander("ℹ️ What every number means"):
            st.markdown(GATE_LEGEND + LEGEND)
        if not value:
            st.info("No bets cleared the edge threshold. That's a valid result — no forced picks.")
        show(value, "ev", "v")
    with t2:
        st.caption(f"Highest chance to hit. Usually heavy favorites — often no edge at these prices. "
                   f"Odds pulled {res.get('pulled', '')}.")
        if not likely:
            st.info("Nothing cleared the probability threshold.")
        show(likely, "prob", "l")
    with t3:
        st.caption("Gemini gets the app's full read on each pick (chance vs the books, model, sim, "
                   "this season vs the line, checks failed) plus the pick of the night and the best "
                   "5-leg parlay, then searches the last 48 hours for the news the sim can't know: "
                   "lineups, minutes, roles, goalies, lines that moved after news.")
        if st.button("Run AI breakdown", disabled=not (value or likely)):
            ctx_text = {f"{g['away_team']} @ {g['home_team']}": describe(ctx.get(g["id"], {}))
                        for g in games}
            with st.spinner("Researching picks…"):
                try:
                    _all_rows = ui_guard.render_rows(res.get("rows"))
                    try:
                        _pick = (core.pick_of_the_night(_all_rows) or [None])[0]
                    except Exception:
                        _pick = None
                    try:
                        _slips = core.best_parlay_of_night(night_pool(min_prob), n=5, top_k=1)
                        _legs = _slips[0]["legs"] if _slips else None
                    except Exception:
                        _legs = None
                    st.session_state.ai = ai_breakdown(
                        res.get("sport"), value, likely,
                        ui_guard.dict_rows(res.get("inj")), ctx_text,
                        res.get("news") or [], pick=_pick, parlay=_legs)
                except Exception as e:
                    st.error(f"Gemini error: {redact(e)}")
        if isinstance(st.session_state.get("ai"), str):
            st.markdown(st.session_state.ai)
    with t4:
        for g in games:
            start = g.get("_start")
            when = (start.astimezone(LOCAL_TZ).strftime("%a %-I:%M %p")
                    if isinstance(start, datetime) else "")
            with st.expander(f"{g['away_team']} @ {g['home_team']}"
                             + (f" · {when}" if when else ""), expanded=True):
                bits = describe(ctx.get(g["id"], {}))
                st.markdown("\n\n".join(bits) if bits else "No extra info from ESPN for this game.")
    with t5:
        st.subheader("Injuries")
        inj = ui_guard.dict_rows(res.get("inj"))
        if inj:
            st.dataframe(inj[:ui_guard.MAX_TABLE_ROWS],
                         hide_index=True, width="stretch")
        else:
            st.info("No injuries listed for these teams (or ESPN didn't respond).")
        st.subheader("Latest news")
        news = [h for h in ui_guard.dict_rows(res.get("news"))
                if ui_guard.text(h.get("headline"))]
        if news:
            for h in news[:ui_guard.MAX_NEWS]:
                link_url = ui_guard.text(h.get("link"), 1000)
                link = f" [→]({link_url})" if link_url.startswith(
                    ("https://", "http://")) else ""
                st.markdown(
                    f"**{ui_guard.text(h.get('headline'), 300)}**{link}  \n"
                    f"{ui_guard.text(h.get('summary'), 1000)}  \n"
                    "<span style='opacity:.6;font-size:.8rem'>"
                    f"{ui_guard.text(h.get('published'), 100)}</span>",
                    unsafe_allow_html=True)
            if len(news) > ui_guard.MAX_NEWS:
                st.caption(f"Showing {ui_guard.MAX_NEWS} of {len(news)} headlines.")
        else:
            st.info("No recent headlines about these teams or players.")
    return [r for r in ui_guard.render_rows(res.get("rows"))
            if not (hide_flagged and r.get("alerts"))]




# ---------- check any prop (from PropEdge) ----------
def board_row_for(sport, name, market, nxt=None, team_name=None):
    """Tonight's board row for this player + market, pinned to the
    player's next game (core.board_rows_for): no doubleheader game 2 or
    tomorrow bleed."""
    boards = boards_cached(sport, limit=20)
    values = boards.values() if isinstance(boards, dict) else []
    out = core.board_rows_for(values, ui_guard.text(name, 120), market,
                              nxt=nxt if isinstance(nxt, dict) else None,
                              team_name=team_name)
    if not isinstance(out, dict):
        return {}
    return {k: v for k, v in out.items() if isinstance(v, dict)}


def log_chart(log, line):
    """Bars for the player's recent games vs the line, oldest → newest."""
    line = ui_guard.clamp(line, -100000, 100000, 0.5)
    clean = []
    for g in ui_guard.dict_rows(log)[:12]:
        v = ui_guard.finite(g.get("v"), None)
        if v is not None:
            clean.append({"v": v, "hit": bool(g.get("hit")),
                          "opp": ui_guard.text(g.get("opp"), 20)})
    if not clean:
        return ""
    games = list(reversed(clean))
    vals = [g["v"] for g in games]
    hi = max(vals + [line, 0]) * 1.18 or 1
    W, H_, top, bot = 320, 120, 12, 24
    y = lambda v: top + (hi - v) / hi * (H_ - top - bot)
    bw = (W - 8) / len(games)
    bars = "".join(
        f'<rect x="{4 + i * bw + bw * .14:.1f}" y="{y(g["v"]):.1f}" width="{bw * .72:.1f}" '
        f'height="{max(y(0) - y(g["v"]), 1.5):.1f}" rx="2" fill="{"#2FD17C" if g["hit"] else "#FF5A5F"}"/>'
        f'<text x="{4 + i * bw + bw * .5:.1f}" y="{y(g["v"]) - 3:.1f}" font-size="8" text-anchor="middle" fill="#F2EFE6">{g["v"]:g}</text>'
        f'<text x="{4 + i * bw + bw * .5:.1f}" y="{H_ - 8}" font-size="6.5" text-anchor="middle" fill="#8A9BB0">{g["opp"]}</text>'
        for i, g in enumerate(games))
    hits = sum(g["hit"] for g in games)
    return H(f"""<div class="hist"><div class="hist-t">Last {len(games)} · <b style="color:{level_color(hits / len(games) * 100)}">
    {hits}/{len(games)} hit</b> · <span style="color:#FFB020">- - line {line:g}</span></div>
    <svg viewBox="0 0 {W} {H_}" width="100%" style="max-width:560px;display:block">{bars}
    <line x1="0" x2="{W}" y1="{y(line):.1f}" y2="{y(line):.1f}" stroke="#FFB020" stroke-width="1.3" stroke-dasharray="4 3"/>
    </svg></div>""")


def past_seasons_panel(sport, name, market):
    """Past seasons for one player and stat, loaded from the GitHub warehouse
    only when asked (warehouse_store.season_averages)."""
    if not (warehouse_store.MARKET_STATS.get(sport) or {}).get(market):
        return
    flag = f"ps_open_{sport}_{core.pkey(name)}"
    with st.expander("Past seasons", expanded=bool(st.session_state.get(flag))):
        if not warehouse_store.token():
            st.caption("Past seasons live in the GitHub warehouse. Add a read-only WAREHOUSE_TOKEN "
                       "to the app's secrets to load them here.")
            return
        if not st.session_state.get(flag):
            if st.button("Load past seasons", key=f"ps_btn_{sport}_{core.pkey(name)}"):
                st.session_state[flag] = True
                st.rerun()
            st.caption("Downloads this league's season averages once, then they're kept.")
            return
        with st.spinner("Loading past seasons…"):
            rows = warehouse_store.season_averages(sport, core.pkey(name))
        if rows is None:
            st.caption("Couldn't reach the warehouse right now. Try again in a few minutes.")
            return
        lines, mixed = [], 0
        for r in rows:
            if not warehouse_store.plausible(r, sport):
                mixed += 1
                continue
            got = warehouse_store.market_average(r, sport, market)
            if got is None:
                continue
            mean, sd = got
            lines.append({"Season": warehouse_store.season_label(sport, r.get("season")),
                          "Games": r.get("games"), f"{market} a game": mean,
                          **({"Spread (SD)": sd} if sd is not None else {})})
        if not lines:
            st.caption(f"No past seasons on file for {name} in {market}.")
            return
        st.dataframe(lines, hide_index=True, use_container_width=True)
        if mixed:
            st.caption(f"{mixed} season{'s' if mixed != 1 else ''} left out: the source mixes two players "
                       "with this name there.")
        st.caption("From the warehouse of past seasons. The model's numbers above use this season's games.")


def _set_line(key, value):
    st.session_state[key] = value


def _nudge_line(key, delta, lo, hi, step):
    cur = st.session_state.get(key, lo)
    if not isinstance(cur, (int, float)):
        cur = lo
    st.session_state[key] = ui_guard.slider_value(cur + delta, lo, hi, lo, step)


def prop_line_control(key, default_line, vals, book_line=None, step=0.5):
    """Full-width line control for a thumb: big value, +/- steps, presets, slider.

    The slider spans the posted line and recent games. Reaching the top
    end widens the window on the next run so + keeps working."""
    vals = [float(v) for v in (vals or []) if isinstance(v, (int, float))]
    lo, hi, snapped = ui_guard.line_bounds(default_line, vals, step=step)
    saved = st.session_state.get(key)
    if isinstance(saved, (int, float)) and float(saved) >= hi - step:
        hi = ui_guard.slider_value(min(400.0, max(hi + 10.0, float(saved))),
                                   lo, 400.0, hi, step)
    ui_guard.repair_slider_state(st.session_state, key, lo, hi, snapped, step)
    cur = st.session_state.get(key, snapped)
    presets = []
    if isinstance(book_line, (int, float)):
        presets.append(("Book", ui_guard.slider_value(book_line, lo, hi, snapped, step)))
    if vals:
        avg = sum(vals) / len(vals)
        presets.append(("Avg", ui_guard.slider_value(avg, lo, hi, snapped, step)))
    with st.container(key="line_slider"):
        st.markdown(f'<div class="line-now">Line <b>{float(cur):g}</b></div>',
                    unsafe_allow_html=True)
        minus, plus = button_row("line_step")
        minus.button(f"− {step:g}", key=f"{key}_minus", width="stretch",
                     on_click=_nudge_line, args=(key, -step, lo, hi, step))
        plus.button(f"+ {step:g}", key=f"{key}_plus", width="stretch",
                    on_click=_nudge_line, args=(key, step, lo, hi, step))
        if presets:
            cols = button_row("line_presets", spec=[1] * len(presets))
            for col, (lab, val) in zip(cols, presets):
                col.button(f"{lab} {val:g}", key=f"{key}_pre_{lab}", width="stretch",
                           on_click=_set_line, args=(key, val))
        line = st.slider("Line", min_value=float(lo), max_value=float(hi),
                         step=float(step), key=key, label_visibility="collapsed")
    return float(line)


def _two_teams(prof, opp):
    """The names injuries() needs for one player's game: his team and the opponent."""
    names = (ui_guard.text((prof or {}).get("team_name")), ui_guard.text((opp or {}).get("name")))
    return tuple(sorted({n for n in names if n}))


def check_tab(sport):
    st.subheader("🧮 Check any prop")
    st.caption("Pick any player, stat and line. The stats model runs every check on his games and, "
               "if tonight's odds are pulled, puts the market's number next to it.")
    check_markets = _model().CHECK_MARKETS if isinstance(
        getattr(_model(), "CHECK_MARKETS", None), dict) else {}
    if sport not in check_markets:
        st.info(f"Not available for {sport} yet.")
        return
    ui_guard.repair_text_state(st.session_state, f"cq_{sport}", "", 120)
    q = st.text_input("Player", placeholder="🔎 Search a player", key=f"cq_{sport}", label_visibility="collapsed")
    if len(q.strip()) < 2:
        return
    found = [x for x in ui_guard.dict_rows(
        _model().search_players(sport, q.strip()))
        if x.get("id") is not None and ui_guard.text(x.get("name"))]
    # Duplicate ids would make the selectbox state ambiguous.
    found = list({str(x["id"]): x for x in found}.values())[:50]
    if not found:
        st.caption("No players found.")
        return
    ui_guard.repair_choice_state(st.session_state, f"cp_{sport}", found,
                                 found[0])
    pick = st.selectbox(
        "Player", found,
        format_func=lambda p: (
            f"{ui_guard.text(p.get('name'))}  ·  "
            f"{ui_guard.text(p.get('team'))}  {ui_guard.text(p.get('pos'))}"),
        key=f"cp_{sport}", label_visibility="collapsed")
    prof_raw = _model().profile(sport, pick["id"])
    prof = prof_raw if isinstance(prof_raw, dict) else {}
    prof = {**pick, **prof}
    prof.setdefault("team_id", "")
    prof.setdefault("status", None)
    prof.setdefault("status_note", "")
    prof.setdefault("logo", "")
    if not ui_guard.text(prof.get("name")):
        prof["name"] = pick["name"]
    games = [g for g in ui_guard.dict_rows(
        _model().season_log(SPORTS[sport][1], pick["id"]))
        if isinstance(g.get("stats"), dict)]
    market_opts = [m for m in check_markets.get(sport, [])
                   if isinstance(m, str)]
    markets = [m for m in market_opts
               if sum(ui_guard.finite(_model().value(m, g["stats"]), None)
                      is not None for g in games) >= 3]
    if not markets:
        st.warning("Not enough games on record for this player yet.")
        return
    nxt_raw = (_model().next_game(sport, prof["team_id"])
               if prof.get("team_id") else None)
    nxt = nxt_raw if isinstance(nxt_raw, dict) and nxt_raw.get("date") else None
    status = (f' · <b style="color:#FFB020">'
              f'{ui_guard.text(prof.get("status"), 80)}</b> '
              f'{ui_guard.text(prof.get("status_note"), 200)}'
              if prof.get("status") else "")
    when = ""
    weekday = ""
    if nxt:
        try:
            when = local_time(nxt["date"])
            weekday = ts(nxt["date"]).astimezone(LOCAL_TZ).strftime("%a")
        except Exception:
            nxt = None
    game_line = (f"Next: {'vs' if nxt.get('home') else '@'} "
                 f"{ui_guard.text(nxt.get('opp'))} · {weekday} {when}"
                 if nxt else "No upcoming game found")
    st.markdown(H(f"""<div class="pl" style="padding:10px 12px;display:flex;gap:12px;align-items:center">
      {img(prof.get('head') or pick.get('head'), 'hs', ui_guard.text(prof.get('name')) or pick.get('name'))}<div class="pn"><b>{ui_guard.text(prof.get('name')) or pick['name']}</b>
      <div>{img(prof.get('logo'), 'lg')}{ui_guard.text(prof.get('team_name') or pick.get('team_name', ''))} · {ui_guard.text(prof.get('pos', ''))}{status}</div>
      <div>{game_line}</div></div></div>"""), unsafe_allow_html=True)

    ui_guard.repair_choice_state(
        st.session_state, f"cm_{sport}_{pick['id']}", markets, markets[0])
    mk = st.pills("Stat", markets, default=markets[0], key=f"cm_{sport}_{pick['id']}", label_visibility="collapsed") \
        or markets[0]
    if mk not in markets:
        mk = markets[0]
    try:
        past_seasons_panel(sport, prof.get("name") or pick["name"], mk)
    except Exception as _exc:
        core.log_fail("app.past_seasons", _exc, level="debug")
    market_row = board_row_for(sport, prof["name"] or pick["name"], mk,
                               nxt=nxt, team_name=prof.get("team_name"))
    vals = [v for g in games
            if (v := ui_guard.finite(_model().value(mk, g["stats"]), None))
            is not None][:10]
    _mr_point = next((ui_guard.finite(r.get("point"), None)
                      for r in market_row.values()
                      if ui_guard.finite(r.get("point"), None) is not None),
                     None)
    default_line = _mr_point if _mr_point is not None else \
        (round(sum(vals) / len(vals) * 2) / 2 - 0.5 if vals else 0.5)
    default_line = ui_guard.clamp(default_line, 0.5, 100000, 0.5)
    line = prop_line_control(
        f"cl_{sport}_{pick['id']}_{mk}", default_line, vals, book_line=_mr_point)
    ui_guard.repair_choice_state(
        st.session_state, f"cs_{sport}_{pick['id']}",
        ["Over", "Under"], "Over")
    side = st.segmented_control("Side", ["Over", "Under"], default="Over",
                                key=f"cs_{sport}_{pick['id']}", width="stretch") or "Over"
    if side not in ("Over", "Under"):
        side = "Over"
    mr_raw = market_row.get(side)
    mr = (ui_guard.render_row(mr_raw)
          if isinstance(mr_raw, dict)
          and ui_guard.finite(mr_raw.get("point"), None) == line else None)
    odds_default = ui_guard.text((mr or {}).get("best odds"), 30) or "-110"
    ui_guard.repair_text_state(
        st.session_state, f"co_{sport}_{pick['id']}_{mk}_{side}",
        odds_default, 30)
    odds_txt = st.text_input("Odds", value=odds_default, key=f"co_{sport}_{pick['id']}_{mk}_{side}")
    tl = [t for t in ui_guard.dict_rows(_model().teams(sport))
          if t.get("id") is not None and ui_guard.text(t.get("name"))]
    tl = list({str(t["id"]): t for t in tl}.values())[:100]
    opp_default = next((t for t in tl
                        if nxt and t["id"] == nxt.get("opp_id")),
                       tl[0] if tl else None)
    with st.expander("Opponent and venue"):
        if tl:
            ui_guard.repair_choice_state(
                st.session_state, f"cop_{sport}_{pick['id']}", tl,
                opp_default)
            opp = st.selectbox(
                "Opponent", tl,
                index=tl.index(opp_default) if opp_default in tl else 0,
                format_func=lambda t: ui_guard.text(t.get("name")),
                key=f"cop_{sport}_{pick['id']}")
        else:
            opp = None
            st.caption("No opponent list available.")
        venue_default = "Home" if (nxt or {}).get("home", True) else "Away"
        ui_guard.repair_choice_state(
            st.session_state, f"cv_{sport}_{pick['id']}",
            ["Home", "Away"], venue_default)
        home = st.segmented_control("Venue", ["Home", "Away"], default=venue_default,
                                    key=f"cv_{sport}_{pick['id']}") == "Home"
    kind_ = (_model().KIND.get(sport)
             if isinstance(getattr(_model(), "KIND", None), dict) else None)
    with st.expander("⏱️ Minutes / role (what if)"):
        minutes = usage_pct = None
        if kind_ in ("nba", "nhl"):
            usage = (_model().USAGE_STAT.get(kind_)
                     if isinstance(getattr(_model(), "USAGE_STAT", None), dict)
                     else None)
            uk, lbl = usage if isinstance(usage, (list, tuple)) \
                and len(usage) == 2 else ("min", "minutes")
            used = []
            for g in games[:10]:
                nums = g.get("nums") if isinstance(g.get("nums"), dict) else {}
                v = ui_guard.finite(nums.get(uk), None)
                if v is not None and v > 0:
                    used.append(ui_guard.clamp(v, 0, 60, 0))
            avg_m = round(sum(used) / len(used), 1) if used else None
            st.caption(f"He's averaged {avg_m:g} {lbl} over his last {len(used)} games. Set what you expect "
                       "tonight (a late scratch, a minutes limit, a bigger role) and the model re-projects him."
                       if avg_m else "No minutes on record to compare against.")
            ui_guard.repair_bool_state(
                st.session_state, f"cmo_{sport}_{pick['id']}", False)
            if avg_m and st.toggle("Use my minutes", key=f"cmo_{sport}_{pick['id']}"):
                minute_default = ui_guard.clamp(round(avg_m), 1, 60, 1)
                ui_guard.repair_number_state(
                    st.session_state, f"cmn_{sport}_{pick['id']}",
                    1.0, 60.0, minute_default)
                minutes = st.number_input(f"Expected {lbl}", min_value=1.0, max_value=60.0, step=1.0,
                                          value=float(minute_default), format="%.0f",
                                          key=f"cmn_{sport}_{pick['id']}")
        else:
            st.caption("Change his expected role tonight (targets, carries, at-bats) and the model re-projects him.")
            ui_guard.repair_slider_state(
                st.session_state, f"cmu_{sport}_{pick['id']}",
                -60, 60, 0, 5, integer=True)
            pct_ = st.slider("Role change (%)", -60, 60, 0, 5, key=f"cmu_{sport}_{pick['id']}")
            usage_pct = pct_ or None

    with st.spinner("Running every check…"):
        inj = [i for i in ui_guard.dict_rows(injuries(SPORTS[sport][1], _two_teams(prof, opp)))
               if ui_guard.text(i.get("player"))]
        mine = tkey(prof.get("team_name", ""))
        opp_name = tkey(opp.get("name")) if opp else ""
        mates_out = [i["player"] for i in inj
                     if tkey(i.get("team")) == mine
                     and status_kind(i.get("status")) == "out"
                     and pkey(i["player"]) != pkey(prof["name"])]
        opp_out = [i["player"] for i in inj
                   if tkey(i.get("team")) == opp_name
                   and status_kind(i.get("status")) == "out"]
        probables = {}
        prob_raw = nxt.get("probables") if nxt else None
        if isinstance(prob_raw, dict):
            for tid, p in prob_raw.items():
                probables["me" if tid == prof.get("team_id") else "opp"] = p
        res_raw = _model().evaluate(sport, pick["id"], prof["name"] or pick["name"], prof.get("pos", ""), mk, line, side,
                             games=games, home=home, opp_id=opp["id"] if opp else None,
                             opp_abbr=ui_guard.text(opp.get("abbr")) if opp else "", status=prof.get("status"), mates_out=mates_out,
                             opp_out=opp_out, starters=probables, team_key="me", opp_key="opp",
                             espn_event=(nxt or {}).get("event_id") if sport in ("NBA", "NCAAB") else None,
                             book_line_mu=line if mr else None, team_id=prof.get("team_id") or None,
                             game_time=(nxt or {}).get("date"), minutes=minutes, usage_pct=usage_pct)
    res = res_raw if isinstance(res_raw, dict) else {}
    model_prob = ui_guard.finite(res.get("prob"), None)
    if model_prob is None:
        st.warning("Not enough games with this stat to run the model.")
        return
    res = dict(res)
    res["prob"] = ui_guard.clamp(model_prob, 0, 100, 0)
    res["proj"] = ui_guard.clamp(res.get("proj"), -100000, 100000, 0)
    res["confidence"] = ui_guard.text(res.get("confidence"), 40) or "unknown"
    res["n"] = int(ui_guard.clamp(res.get("n"), 0, 100000, len(games)))
    notes_raw = res.get("notes")
    res["notes"] = ([ui_guard.text(x, 500) for x in notes_raw
                     if ui_guard.text(x, 500)][:20]
                    if isinstance(notes_raw, (list, tuple)) else [])
    res["log"] = ui_guard.dict_rows(res.get("log"))[:30]
    res["checks"] = ui_guard.dict_rows(res.get("checks"))[:50]
    price = parse_odds(odds_txt)
    if odds_txt.strip() and price is None:
        st.caption("⚠️ Odds look off — use American odds like -110 or "
                   "+150 to see the edge.")
    be = implied(price) * 100 if price else None
    # Headline = the shipped canonical number when tonight's board has
    # this exact line; the stats model is then a diagnostic only. The
    # board number already blends model + market + calibration, so
    # calling it "Market says" (the old label) was wrong on both counts.
    head_raw = experience.check_headline(res["prob"], mr, price)
    head = head_raw if isinstance(head_raw, dict) else {}
    prob_h = ui_guard.clamp(head.get("prob_pct"), 0, 100, res["prob"])
    edge = ui_guard.finite(head.get("edge_pp"), None)
    head = {**head, "prob_pct": prob_h, "edge_pp": edge,
            "source": head.get("source") if head.get("source") in
            ("board", "model") else "model",
            "ev_units": ui_guard.clamp(head.get("ev_units"), -100, 100, 0)}
    market_bit = ""
    if head["source"] == "board":
        agree = (res["prob"] >= be) == (prob_h >= be) if be else True
        market_bit = (f'<div class="xl">🤖 Stats model says <b>{res["prob"]:.0f}%</b> — '
                      f'{"agrees" if agree else "disagrees"} with the shipped '
                      f'<b>{prob_h:.0f}%</b> ({mr["books"]} books, best {mr["best odds"]} '
                      f'at {ui_guard.text(mr.get("book"))})</div>')
    else:
        market_bit = ('<div class="xl">🤖 Model only — tonight\'s board has no row at '
                      'this line, so there is no shipped number to headline.</div>')
    edge_bit = (f'<span class="vd" style="background:{"#2FD17C" if edge >= 2.5 else "#FFB020" if edge >= 0 else "#FF5A5F"}">'
                f'{"no edge" if abs(edge) < 0.05 else f"{edge:+.1f}% edge"}</span>') if edge is not None else ""
    rd = {}
    if price:
        evu_ = head["ev_units"]
        cv = conviction(edge, confidence=res.get("confidence"), n_risks=len(res["notes"]),
                        model_pp=(res["prob"] - prob_h) if head["source"] == "board" else None,
                        ev_units=evu_,
                        move_pp=ui_guard.clamp((mr or {}).get("move_pp"),
                                               -100, 100, 0),
                        gates={"Lineup": "pending" if prof.get("status") else "pass"})
        rd = {"prob": prob_h, "implied": round(be, 1), "edge_pp": round(edge, 1),
              "edge_kind": "implied", "ev_units": evu_, "conviction": cv, "lean": lean_word(cv),
              "tier_units": TIER_UNITS[lean_word(cv)], "best odds": odds_txt,
              "worth": american(100 / prob_h) if 0 < prob_h < 100 else ""}
        if head["source"] == "board":
            rd["true_prob"] = prob_h
        else:
            rd["model_only"] = True
    box = st.container(border=True)
    box.markdown(H(f"""<div class="tk"><div class="tk-head"><span class="gm">{game_line}</span>{edge_bit}</div>
      <div class="tk-body">
      <div class="sb rg">{ring(prob_h, sub="shipped" if head['source'] == 'board' else "model only", size=112, big=True)}</div>
      <div><div class="tk-name">{ui_guard.text(prof.get('name')) or pick['name']}</div><div class="tk-pick">{mk} {side} {line:g}</div>
      <div class="tk-odds"><b>{_model().fair_odds(prob_h)}</b> fair odds · projects {res['proj']:g}</div>
      <div class="pc-sub">{res['confidence']} confidence · {res['n']} games</div></div></div>
      <div style="padding:0 12px">{read_strip(rd)}</div>{market_bit}{"".join(f'<div class="xl">⚠️ {n}</div>' for n in res['notes'])}
      {log_chart(res['log'], line)}</div>"""), unsafe_allow_html=True)
    box.markdown(H(model_table(res, (prof['name'] or pick['name'], mk)).replace("<details class=\"bks\">", "<details class=\"bks\" open>")),
                 unsafe_allow_html=True)
    pseudo = {"player/team": prof["name"] or pick["name"], "pick": f"{side} {line:g}", "market": mk,
              "prob": prob_h, "best odds": odds_txt, "book": (mr or {}).get("book", "your book"),
              "game": game_line.replace("Next: ", ""), "time": "", "team": prof.get("team", ""),
              "head": prof.get("head") or pick.get("head", ""),
              "l10_marks": [bool(g.get("hit"))
                            for g in reversed(res["log"][:10])],
              "model": res,
              **({"true_prob": prob_h} if head["source"] == "board"
                 else {"model_only": True})}
    with box:
        share_button(pseudo, f"chk_{pick['id']}_{mk}")
    line_history_block(sport, prof, pick, mk, games, line, side)

# ---------- analyze a bet (Vantic-style: paste a bet or upload a slip) ----------
import slip  # noqa: E402


def _team_hit(name, r):
    r = r if isinstance(r, dict) else {}
    n = tkey(ui_guard.text(name))
    if not n:
        return False
    words = [w for w in n.split() if len(w) > 2]
    hay = tkey(f"{r.get('side', '')} {r.get('selection', '')}")
    return n in hay or any(w in hay.split() for w in words[-1:])


def find_board_row(leg, sports):
    """Best matching row from tonight's pulled boards (same line first, else the nearest line)."""
    leg = ui_guard.clean_leg(leg)
    best, best_d = None, None
    seen_sports = []
    for sp in sports if isinstance(sports, (list, tuple)) else []:
        if sp in SPORTS and sp not in seen_sports:
            seen_sports.append(sp)
    for sp in seen_sports:
        boards = boards_cached(sp, limit=20)
        if not isinstance(boards, dict):
            continue
        for gv in boards.values():
            if not isinstance(gv, dict):
                continue
            for r in ui_guard.render_rows(gv.get("rows")):
                if r["market"] != leg["market"] or r.get("alt") and leg["line"] is None:
                    continue
                if leg["player"]:
                    a_, b_ = pkey(r["selection"]), pkey(leg["player"])
                    same = a_ == b_ or (" " not in b_.strip() and a_.split()[-1:] == [b_.strip()])
                    if not same or r["side"] != leg["side"]:
                        continue
                elif leg["market"] == "Game Total":
                    if r["side"] != leg["side"] or not (_team_hit(leg["team"], {"side": r["game"]})):
                        continue
                elif not _team_hit(leg["team"] or leg["side"], r):
                    continue
                point = ui_guard.finite(r.get("point"), None)
                d = (abs((point or 0) - (leg["line"] or point or 0))
                     if leg["line"] is not None else 0)
                if best is None or d < best_d:
                    best, best_d = {**r, "_sport": sp}, d
                    if d == 0:
                        return best, best_d
    return best, best_d


def model_leg(leg, sports):
    """No board row: run the stats model on the player's games, like Check a prop."""
    leg = ui_guard.clean_leg(leg)
    check_markets = _model().CHECK_MARKETS if isinstance(
        getattr(_model(), "CHECK_MARKETS", None), dict) else {}
    for sp in sports if isinstance(sports, (list, tuple)) else []:
        if sp not in SPORTS or leg["market"] not in check_markets.get(sp, []):
            continue
        found = [x for x in ui_guard.dict_rows(
            _model().search_players(sp, leg["player"]))
            if x.get("id") is not None and ui_guard.text(x.get("name"))]
        hit = next((x for x in found
                    if pkey(x["name"]) == pkey(leg["player"])),
                   found[0] if found else None)
        if not hit:
            continue
        prof_raw = _model().profile(sp, hit["id"])
        prof = {**hit, **(prof_raw if isinstance(prof_raw, dict) else {})}
        prof.setdefault("team_id", "")
        prof.setdefault("status", None)
        games = [g for g in ui_guard.dict_rows(
            _model().season_log(SPORTS[sp][1], hit["id"]))
            if isinstance(g.get("stats"), dict)]
        nxt_raw = (_model().next_game(sp, prof["team_id"])
                   if prof.get("team_id") else None)
        nxt = nxt_raw if isinstance(nxt_raw, dict) else None
        tl = [t for t in ui_guard.dict_rows(_model().teams(sp))
              if t.get("id") is not None and ui_guard.text(t.get("name"))]
        opp = next((t for t in tl if nxt and t["id"] == nxt.get("opp_id")), None)
        inj = [i for i in ui_guard.dict_rows(injuries(SPORTS[sp][1], _two_teams(prof, opp)))
               if ui_guard.text(i.get("player"))]
        mine = tkey(prof.get("team_name", ""))
        mates_out = [i["player"] for i in inj if tkey(i.get("team")) == mine and status_kind(i.get("status")) == "out"
                     and pkey(i["player"]) != pkey(hit["name"])]
        opp_out = [i["player"] for i in inj if opp and tkey(i.get("team")) == tkey(opp.get("name"))
                   and status_kind(i.get("status")) == "out"]
        line = leg["line"] if leg["line"] is not None else 0.5
        res = _model().evaluate(sp, hit["id"], hit["name"], prof.get("pos", hit.get("pos", "")), leg["market"], line,
                             leg["side"] or "Over", games=games, home=(nxt or {}).get("home", True),
                             opp_id=opp["id"] if opp else None, opp_abbr=ui_guard.text(opp.get("abbr")) if opp else "",
                             status=prof.get("status"), mates_out=mates_out, opp_out=opp_out,
                             team_id=prof.get("team_id") or None, game_time=(nxt or {}).get("date"))
        if isinstance(res, dict) and ui_guard.finite(res.get("prob"), None) is not None:
            res = dict(res)
            res["prob"] = ui_guard.clamp(res["prob"], 0, 100, 0)
            notes = res.get("notes")
            res["notes"] = ([ui_guard.text(x, 500) for x in notes
                             if ui_guard.text(x, 500)][:20]
                            if isinstance(notes, (list, tuple)) else [])
            checks = []
            for c in ui_guard.dict_rows(res.get("checks"))[:50]:
                prob = ui_guard.finite(c.get("prob"), None)
                if prob is not None:
                    prob = ui_guard.clamp(prob, 0, 1, 0)
                checks.append({**c, "prob": prob,
                               "label": ui_guard.text(c.get("label"), 100),
                               "detail": ui_guard.text(c.get("detail"), 300)})
            res["checks"] = checks
            res["confidence"] = ui_guard.text(res.get("confidence"), 40)
            return res, sp, hit, prof, nxt, opp
    return None, None, None, None, None, None


def read_legs(legs, sports_for):
    """read_leg for every leg at once, in order: [(row or None, error or None), ...].

    A leg that isn't on tonight's board makes about six ESPN calls (player search, profile,
    season log, next game, teams, injuries), and legs used to wait on each other: a 6-leg slip
    off the board meant about 36 calls one after another. Each leg now runs on its own thread, with
    the session attached so the board cache and session state work there."""
    legs = list(legs or [])
    if len(legs) <= 1:
        out = []
        for leg in legs:
            try:
                out.append((read_leg(leg, sports_for(leg)), None))
            except Exception as e:
                out.append((None, e))
        return out
    import threading
    try:
        from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx
        ctx = get_script_run_ctx()
    except Exception:
        add_script_run_ctx, ctx = None, None

    def one(leg):
        if ctx is not None and add_script_run_ctx is not None:
            add_script_run_ctx(threading.current_thread(), ctx)
        try:
            return read_leg(leg, sports_for(leg)), None
        except Exception as e:
            return None, e
    with ThreadPoolExecutor(min(6, len(legs))) as ex:
        return list(ex.map(one, legs))


def read_leg(leg, sports):
    """One leg -> a row with prob, price, conviction, lean, factors and risks."""
    leg = ui_guard.clean_leg(leg)
    price = leg["odds"] or -110
    r, d = find_board_row(leg, sports)
    if r:
        r = ui_guard.render_row(r)
        if r is None:
            return None
        note = ""
        point = ui_guard.finite(r.get("point"), None)
        if d and point is not None and leg["line"] is not None:
            note = f"Tonight's board has {point:g}, not {leg['line']:g} — read is for {point:g}."
        if leg["odds"]:  # judge it at YOUR price
            r["_board_price"], r["_board_book"] = r.get("price"), r.get("book")
            r["price"], r["best odds"], r["book"] = price, fmt_odds(price), "your book"
            q_ = ui_guard.clamp(core.push_prob(r), 0, 1, 0)
            dec = decimal(price) or 1.0
            r["ev"] = round((1 - q_) * (r["prob"] / 100 * dec - 1) * 100, 1)
        score_bet(r)
        gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
        factors_ = [f"{GATE_ICON['pass']} {g}: {v[1]}"
                    for g, v in gates.items()
                    if isinstance(v, (list, tuple)) and len(v) > 1
                    and v[0] == "pass"]
        if ui_guard.clamp(r.get("move_pp"), -100, 100, 0) >= 3:
            factors_.insert(0, f"📈 Line moving this way ({r.get('move') or 'sharp money'})")
        if ui_guard.clamp(r.get("rest_edge"), -100, 100, 0) > 0:
            factors_.insert(0, "😴 Rest edge: the other team is on a back-to-back")
        raw_risks = r.get("risks")
        risks = ([ui_guard.text(x, 300) for x in raw_risks
                  if ui_guard.text(x, 300)][:20]
                 if isinstance(raw_risks, (list, tuple)) else [])
        risks += [f"{g}: {v[1]}" for g, v in gates.items()
                  if isinstance(v, (list, tuple)) and len(v) > 1
                  and v[0] in ("fail", "pending")]
        if ui_guard.clamp(r.get("move_pp"), -100, 100, 0) <= -3:
            risks.insert(0, f"📉 Line moving against it ({r.get('move') or 'sharp money the other way'})")
        # The sim's own number and this season against the line, up front:
        # the two reads a pasted slip can't see anywhere else.
        _imp0 = implied(r["price"]) or 0.5
        _sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
        _sp = ui_guard.finite(_sm.get("prob"), None)
        if _sp is not None:
            _line = (f"🎲 Sim: {_sp:.0f}% over {int(ui_guard.clamp(_sm.get('runs'), 1, 10**7, 10000)):,} runs"
                     + (" with tonight's lineups" if _sm.get("src") == "full rosters" else ""))
            (factors_ if _sp / 100 >= _imp0 else risks).append(_line)
        _form = r.get("form") if isinstance(r.get("form"), dict) else {}
        _sea = _form.get("season")
        if isinstance(_sea, (list, tuple)) and len(_sea) == 3 and _sea[0] is not None and _sea[2]:
            _line = (f"📅 This season: {int(_sea[1])} of {int(_sea[2])} {ui_guard.text(r.get('side'), 10)} "
                     f"{ui_guard.text(r.get('point'), 10)} ({_sea[0]:.0%})")
            (factors_ if _sea[0] >= _imp0 else risks).append(_line)
        m = r.get("model") if isinstance(r.get("model"), dict) else None
        if m:
            imp = implied(r["price"]) or 0.5
            checks = []
            for c in ui_guard.dict_rows(m.get("checks")):
                prob = ui_guard.finite(c.get("prob"), None)
                if prob is not None and not c.get("trial"):
                    checks.append({**c, "prob": ui_guard.clamp(prob, 0, 1, 0),
                                   "label": ui_guard.text(c.get("label"), 100),
                                   "detail": ui_guard.text(c.get("detail"), 300)})
            top = sorted(checks, key=lambda c: -abs(c["prob"] - imp))[:3]
            factors_ += [f"📊 {c['label']}: {c['prob'] * 100:.0f}% — {c.get('detail', '')}".rstrip(" —") for c in top
                         if c["prob"] >= imp]
            risks += [f"📊 {c['label']}: only {c['prob'] * 100:.0f}%" for c in top if c["prob"] < imp]
        return {**r, "source": "board", "factors": factors_, "risk_list": risks, "note": note, "_leg": leg,
                "_line_diff": d}
    if leg["player"]:
        res, sp, hit, prof, nxt, opp = model_leg(leg, sports)
        if res:
            imp = implied(price) or 0.5
            line_ = leg["line"] if leg["line"] is not None else 0.5
            edge = round(res["prob"] - imp * 100, 1)
            q_ = ui_guard.clamp(core.push_prob(
                {"market": leg["market"], "point": leg["line"],
                 "sport": sp, "model": res}), 0, 1, 0)
            evu_ = round((1 - q_) * (res["prob"] / 100 * (decimal(price) or 1.0) - 1), 2)
            c = conviction(edge, confidence=res.get("confidence"), n_risks=len(res["notes"]),
                           gates={"Lineup": "pending" if prof.get("status") else "pass"}, ev_units=evu_)
            top = sorted([x for x in res["checks"] if x["prob"] is not None and not x.get("trial")], key=lambda x: -abs(x["prob"] - imp))[:4]
            pick = f"{leg['side']} {line_:g}"
            return {"source": "model", "player/team": hit["name"], "selection": hit["name"], "market": leg["market"],
                    "pick": f"{hit['name']} {pick}", "side": leg["side"], "point": leg["line"],
                    # Model-only: prob field + flag, never true_prob/p_cal --
                    # it must not masquerade as the shipped canonical number.
                    # canonical/parlay read prob as the fallback estimate and
                    # parlay_detail labels the leg model_only.
                    "prob": res["prob"], "model_only": True, "push_prob": round(q_, 4),
                    "price": price, "best odds": fmt_odds(price), "book": "your book",
                    "ev": round(evu_ * 100, 1), "implied": round(imp * 100, 1),
                    "edge_pp": edge, "ev_units": evu_, "edge_kind": "implied",
                    "worth": american(100 / res["prob"]) if 0 < res["prob"] < 100 else "",
                    "conviction": c, "lean": lean_word(c), "tier_units": TIER_UNITS[lean_word(c)], "model": res, "event_id": f"model-{hit['id']}",
                    "game": f"{ui_guard.text(prof.get('team'))} {'vs' if (nxt or {}).get('home') else '@'} "
                            f"{ui_guard.text((opp or {}).get('abbr'))}".strip() if nxt else "",
                    "head": prof.get("head") or hit.get("head", ""),
                    "factors": [f"📊 {x['label']}: {x['prob'] * 100:.0f}% — {x.get('detail', '')}".rstrip(" —")
                                for x in top if x["prob"] >= imp],
                    "risk_list": res["notes"] + [f"📊 {x['label']}: only {x['prob'] * 100:.0f}%" for x in top
                                                 if x["prob"] < imp]
                                 + ([f"Listed {ui_guard.text(prof.get('status'), 80)}"] if prof.get("status") else [])
                                 + ["Stats model only — no market price to compare (pull the game in Tonight "
                                    "for the full 5-gate read)"],
                    "note": "", "_sport": sp, "_leg": leg, "sport": sp, "book_probs": {},
                    **({"event_id": f"espn-{nxt['event_id']}", "commence": nxt["date"],
                        "home": prof.get("team_name", "") if nxt.get("home") else nxt.get("opp_name", ""),
                        "away": nxt.get("opp_name", "") if nxt.get("home") else prof.get("team_name", "")}
                       if nxt and nxt.get("event_id") else {})}
    return None


def leg_label(leg):
    leg = ui_guard.clean_leg(leg)
    who = leg["player"] or leg["team"] or ""
    ln = f" {leg['line']:g}" if leg["line"] is not None else ""
    side = leg["side"] if core.base_market(leg["market"]) not in ("Moneyline", "Spread") else ""
    od = f" ({fmt_odds(leg['odds'])})" if leg["odds"] else ""
    return f"{who} {leg['market']} {side}{ln}{od}".replace("  ", " ").strip()


def leg_card(r):
    r = ui_guard.render_row(r) or {}
    lean = ui_guard.text(r.get("lean"), 40) or "No lean"
    c = int(ui_guard.clamp(r.get("conviction"), 0, 10, 0))
    r["lean"], r["conviction"] = lean, c
    col = LEAN_COL.get(lean, "#64748b")
    li = lambda xs: "".join(
        f"<li>{_esc(ui_guard.text(x, 500))}</li>"
        for x in (xs if isinstance(xs, (list, tuple)) else [])
        if ui_guard.text(x, 500))
    body = (f'<div class="gw"><b>🔑 Key factors</b><ul>{li(r.get("factors")) or "<li>None stand out</li>"}</ul></div>'
            f'<div class="gw"><b>⚠️ Risks</b><ul>{li(r.get("risk_list")) or "<li>No red flags found</li>"}</ul></div>')
    pick = ui_guard.text(r.get("pick"), 300)
    r.setdefault("player/team", "Bet")
    r.setdefault("best odds", "")
    r.setdefault("market", "Bet")
    r.setdefault("source", "model")
    r.setdefault("prob", 0)
    shown_pick = pick[len(r['player/team']):].strip() if pick.startswith(r['player/team']) else pick
    return H(f"""<div class="tk v-{'play' if lean in ('Top play', 'Solid play') else 'no'}">
      <div class="tk-head"><span class="gm">{_esc(r.get('game', ''))}</span>
        <span class="vd" style="background:{col}">{_esc(lean)} · {c}/10</span></div>
      <div class="tk-body">
      <div class="sb rg">{ring(ui_guard.clamp(r.get('true_prob', r.get('prob')), 0, 100, 0), sub="model only" if r.get('model_only') else "true %", size=104, big=True)}</div>
      <div><div class="tk-name">{_esc(r['player/team'])}</div>
      <div class="tk-pick">{_esc(shown_pick)}</div>
      <div class="tk-odds"><b>{_esc(r['best odds'])}</b> · {_esc(r['market'])}</div>
      <div class="pc-sub">{"Full 5-gate read" if r["source"] == "board" else "Stats model read"}</div></div></div>
      <div class="tk-foot">{read_strip(r)}{f'<div class="xl">ℹ️ {_esc(r["note"])}</div>' if r.get("note") else ""}
      {body}</div></div>""")


def analyze_tab(sport):
    st.subheader("🧾 Analyze a bet")
    st.caption("Paste a bet or parlay, or upload a slip screenshot. You get a lean, a 1–10 conviction, "
               "the true chance vs what the odds imply, EV per unit, key factors and risks.")
    ui_guard.repair_text_state(st.session_state, "ab_text", "", 20000)
    text = st.text_area("Bet", placeholder="LeBron James over 25.5 points -110\nCeltics -3.5 -110\n"
                        "Jokic 10+ rebounds -150", height=110, label_visibility="collapsed", key="ab_text")
    up = st.file_uploader("…or a slip screenshot", type=["png", "jpg", "jpeg", "webp"], key="ab_img")
    if up is not None and ui_guard.clamp(getattr(up, "size", 0), 0, 10**12, 0) > 12 * 1024 * 1024:
        st.error("That screenshot is over 12 MB — too big to read. "
                 "Crop it to the slip or take a smaller screenshot.")
        up = None
    if st.button("Analyze", type="primary", width="stretch", disabled=not (text.strip() or up)):
        _skel = skeleton("Reading the bet…")
        img_bytes = None
        if up:
            try:
                img_bytes = up.getvalue()
            except Exception:
                img_bytes = None
        with st.spinner("Reading the bet…"):
            parsed_raw, note_raw = slip.parse(
                text.strip() or None, img_bytes,
                (ui_guard.text(getattr(up, "type", None), 100)
                 if up else "image/png"))
        _skel.empty()
        st.session_state.ab = {
            "parsed": ui_guard.clean_parsed(parsed_raw),
            "note": ui_guard.text(note_raw, 1000),
            "img_hash": (hashlib.sha256(img_bytes).hexdigest()[:32]
                         if img_bytes else None),
            "text_hash": hashlib.sha256(text.encode()).hexdigest()[:12]}
    ab_raw = st.session_state.get("ab")
    if not isinstance(ab_raw, dict):
        if "ab" in st.session_state:
            st.session_state.pop("ab", None)
        return
    ab = dict(ab_raw)
    ab["parsed"] = ui_guard.clean_parsed(ab.get("parsed"))
    ab["note"] = ui_guard.text(ab.get("note"), 1000)
    for hash_key in ("img_hash", "text_hash"):
        ab[hash_key] = ui_guard.text(ab.get(hash_key), 64) or None
    if isinstance(ab.get("saved"), str):
        ab["saved"] = ab["saved"][:1000]
    else:
        ab.pop("saved", None)
    st.session_state.ab = ab
    # Inputs edited since the analysis: the legs below no longer
    # match what's in the box/photo. Label them and don't let the
    # stale read save as a ticket.
    _cur_text = hashlib.sha256(text.encode()).hexdigest()[:12]
    _cur_img = None
    if up:
        try:
            _cur_img = hashlib.sha256(up.getvalue()).hexdigest()[:32]
        except Exception:
            _cur_img = None
    stale_inputs = (_cur_text != ab.get("text_hash")
                    or _cur_img != ab.get("img_hash"))
    if stale_inputs:
        st.warning("✏️ You changed the bet above — the read below is "
                   "for the old one. Tap Analyze to re-read it.")
    if ab["note"]:
        st.warning(ab["note"])
    legs = ab["parsed"]["legs"]
    if len(legs) >= ui_guard.MAX_PARLAY_LEGS:
        st.caption(f"Reading the first {ui_guard.MAX_PARLAY_LEGS} legs; "
                   "split a longer slip to read the rest.")
    if not legs:
        st.info("Couldn't find a bet in that. Try one per line, like “Tatum over 27.5 points -115”.")
        return
    order = [sport] + [s for s in SPORTS if s != sport]
    rows, unread = [], []
    with st.spinner("Running the checks…"):
        _reads = read_legs(legs, lambda lg: [lg["sport"]] if lg.get("sport") in SPORTS else order)
        for leg, (r, _err) in zip(legs, _reads):
            try:
                if _err is not None:
                    raise _err
                r = ui_guard.render_row(r) if isinstance(r, dict) else None
                if r is not None:
                    r["risk_list"] = (r.get("risk_list")
                                      if isinstance(r.get("risk_list"),
                                                    (list, tuple)) else [])
                    r["conviction"] = int(ui_guard.clamp(
                        r.get("conviction"), 0, 10, 0))
                    r["price"] = ui_guard.clean_leg(
                        {"odds": r.get("price")})["odds"] or -110
            except Exception as e:
                r = None
                st.caption(f"⚠️ {leg_label(leg)}: {ui_guard.text(e, 300)}")
            if r:
                rows.append(r)
                st.markdown(leg_card(r), unsafe_allow_html=True)
            else:
                unread.append(leg)
                st.markdown(H(f'<div class="tk"><div class="tk-head"><span class="gm">{_esc(leg_label(leg))}</span>'
                              f'<span class="vd" style="background:#64748b">No read</span></div><div class="tk-foot">'
                              f'<div class="xl">Not on a pulled board and the stats model can\'t cover it. '
                              f'Open that game in Tonight, then analyze again.</div></div></div>'), unsafe_allow_html=True)
    if len(legs) > 1 and len(rows) == len(legs):
        dec = 1.0
        for r in rows:
            dec *= decimal(r["price"])
        po = ab["parsed"].get("parlay_odds")
        if po:
            dec = decimal(po)
        # Push-correct for board and model-only legs alike; model-only
        # legs are labeled in detail, not masquerading as shipped.
        detail_raw = core.parlay_detail(rows, sims=20000, dec=dec)
        detail = detail_raw if isinstance(detail_raw, dict) else {}
        prob = ui_guard.clamp(detail.get("prob"), 0, 1, 0)
        indep = ui_guard.clamp(detail.get("indep"), 0, 1, prob)
        detail = {**detail, "prob": prob, "indep": indep,
                  "p_no_loss": ui_guard.clamp(detail.get("p_no_loss"),
                                              prob, 1, prob),
                  "model_only": int(ui_guard.clamp(
                      detail.get("model_only"), 0, len(rows), 0)),
                  "approximate": bool(detail.get("approximate")),
                  "push_approx": bool(detail.get("push_approx"))}
        evu = ui_guard.finite(detail.get("ev"), None)
        if evu is None:
            evu = prob * dec - 1
        evu = ui_guard.clamp(evu, -100, 100, 0)
        imp = 1 / dec if dec > 1 else 1.0
        c = conviction((prob - imp) * 100 * min(1.0, 3 / len(rows)),
                       n_risks=sum(len(r["risk_list"]) for r in rows) // 2)
        c = int(ui_guard.clamp(c, 0, 10, 0))
        c = min(c, min(r["conviction"] for r in rows))  # a ticket is only as good as its weakest leg
        lean = lean_word(c)
        col = LEAN_COL.get(lean, "#64748b")
        st.markdown(H(f"""<div class="tk"><div class="tk-head"><span class="gm">{len(rows)}-leg parlay ·
          {american(dec)}</span><span class="vd" style="background:{col}">{lean} · {c}/10</span></div>
          <div class="tk-body"><div class="sb rg">{ring(prob * 100, sub="all hit", size=104, big=True)}</div>
          <div><div class="tk-name">Whole ticket</div>
          <div class="pc-sub">Implied {imp:.1%} · all hit outright {prob:.1%}{" (legs move together)" if abs(prob - indep) > .005 else ""}{f" · {detail['p_no_loss']:.1%} no loss (pushes refund that leg)" if detail["p_no_loss"] > prob + 0.0005 else ""}{f" · {detail['model_only']} model-only leg(s)" if detail["model_only"] else ""}</div>
          <div class="tk-odds">EV <b style="color:{"#2FD17C" if evu > 0 else "#FF5A5F"}">{evu:+.2f} units</b> per 1 unit{" (approx.)" if detail["approximate"] or detail["push_approx"] else ""}</div>
          <div class="pc-sub">Weakest leg: {_esc(ui_guard.text(min(rows, key=lambda r: r["conviction"]).get("player/team")))}</div></div></div></div>"""),
                    unsafe_allow_html=True)
    if not stale_inputs:
        save_ticket_ui(ab, rows, legs, unread)
    st.caption("Analysis for information only, not a guarantee. Bet responsibly.")


def _ticket_rows(rows):
    """The legs as YOU bet them: your line and your price, even when the board had a different number."""
    out = []
    for raw in ui_guard.dict_rows(rows):
        r = dict(raw)
        leg = ui_guard.clean_leg(r.get("_leg"))
        r["_leg"] = leg
        point = ui_guard.finite(r.get("point"), None)
        if (leg.get("line") is not None and point is not None
                and abs(point - leg["line"]) > 1e-9):
            r["point"] = leg["line"]
            # The checks AND the shipped probability were for a different
            # line; saving that prob against the new point trains learning
            # on a probability for a bet that was never priced.
            r["model"], r["book_probs"] = None, {}
            for k in ("p_cal", "p_canonical", "prob_canonical", "true_prob",
                      "prob", "ev", "verdict", "push_prob", "push_est"):
                r[k] = None
        # Seen = board price the app showed; execution = the slip's
        # price for this leg, when the slip carried one.
        r["seen_price"] = r.get("_board_price", None if r.get("model_only") else r.get("price"))
        r["seen_book"] = r.get("_board_book", r.get("book"))
        if point is not None and r.get("point") != point:
            r["seen_price"] = r["seen_book"] = None  # the board had another line
        if leg.get("odds"):
            r["execution_price"] = leg["odds"]
            r["price"] = leg["odds"]
        point = ui_guard.finite(r.get("point"), None)
        r["point"] = point
        r["pick"] = (f"{ui_guard.text(r.get('selection'))} "
                     f"{ui_guard.text(r.get('side'))} "
                     f"{'' if point is None else format(point, 'g')}").strip()
        out.append(r)
    return out


def _unread_leg_row(leg, sport=None):
    """A leg kept on the ticket but not graded. Leaving it off would let the
    ticket be marked a win while that leg lost."""
    leg = ui_guard.clean_leg(leg)
    who = leg["player"] or leg["team"] or leg["side"] or "Leg"
    return {"market": leg["market"], "selection": who, "side": leg["side"] or who,
            "point": leg["line"], "price": leg["odds"], "execution_price": leg["odds"],
            "prob": None, "pick": " ".join(x for x in (
                who, leg["side"] if leg["side"] != who else "",
                "" if leg["line"] is None else f"{leg['line']:g}") if x), "game": "",
            "sport": sport if sport in SPORTS else None}


def _leg_when(row):
    """The game a leg was matched to, with its start in local time."""
    game = ui_guard.text((row or {}).get("game"), 120)
    try:
        when = ts(row["commence"]).astimezone(LOCAL_TZ).strftime("%a %b %-d, %-I:%M %p")
    except Exception:
        when = ""
    return " · ".join(x for x in (game, when) if x)


def upload_bet_tab(sport):
    """📸 Add a bet: a slip photo or typed bet -> check the legs -> save.

    Saved as a ticket (one leg or many): graded from the box scores after
    the games, and every graded leg feeds the learning."""
    st.subheader("📸 Add a bet you placed")
    done = st.session_state.pop("ub_done", None)
    if isinstance(done, str) and done:
        st.success(done[:1000])
        st.toast(done[:200])   # the page may be scrolled past the message above
    if not SB_ON:
        st.info("Turn on Supabase in ⚙️ Settings to save and grade the bets you place.")
        return
    st.caption("Upload your slip or type the bet. Add it before the game starts, so it's matched "
               "to the right one. It's graded after the game and teaches the app.")
    round_ = int(ui_guard.clamp(st.session_state.get("ub_round"), 0, 10**6, 0))
    up = None
    if core.GEMINI_KEY:
        up = st.file_uploader("Bet slip photo or screenshot", type=["png", "jpg", "jpeg", "webp"],
                              key=f"ub_img_{round_}")
        if up is not None and ui_guard.clamp(getattr(up, "size", 0), 0, 10**12, 0) > 12 * 1024 * 1024:
            st.error("That photo is over 12 MB. Crop it to the slip and try again.")
            up = None
    else:
        st.info("Photo reading is off: it needs a GEMINI_API_KEY in the app's Streamlit secrets. "
                "You can type your bet below for now.")
    ui_guard.repair_text_state(st.session_state, f"ub_text_{round_}", "", 20000)
    text = st.text_area("Or type it, one leg per line", key=f"ub_text_{round_}", height=100,
                        placeholder="LeBron James over 25.5 points -110\nCeltics -3.5 -110")
    go = st.button("Read my bet", type="primary", width="stretch", key="ub_read")
    if go and not (text.strip() or up):
        st.warning("Add a photo or type your bet first.")
    elif go:
        img = up.getvalue() if up else None
        with st.spinner("Reading your bet and finding the games…"):
            if img:
                raw, note = slip.parse(None, img, ui_guard.text(getattr(up, "type", None), 100) or "image/png")
            else:
                raw, note = quickadd.parse_paste(text), ""
                if not ui_guard.clean_parsed(raw)["legs"]:
                    raw, note = slip.parse(text.strip())
            parsed = ui_guard.clean_parsed(raw)
            order = ([sport] if sport in SPORTS else []) + [x for x in SPORTS if x != sport]
            matched = []
            _reads = read_legs(parsed["legs"], lambda lg: [lg["sport"]] if lg["sport"] in SPORTS else order)
            for leg, (row, exc) in zip(parsed["legs"], _reads):
                try:
                    if exc is not None:
                        raise exc
                    row = ui_guard.render_row(row) if isinstance(row, dict) else None
                except Exception as exc:
                    core.log_fail("add a bet: match leg", exc)
                    row = None
                # Without a game there is nothing to grade it against.
                matched.append(row if row and all(row.get(k) for k in (
                    "event_id", "home", "away", "commence", "sport")) else None)
        st.session_state.ub = {
            "parsed": parsed, "matched": matched, "note": ui_guard.text(note, 1000),
            "hash": hashlib.sha256(img or text.encode()).hexdigest()[:32], "photo": bool(img)}
    ub = st.session_state.get("ub")
    if isinstance(ub, dict):
        _upload_bet_confirm(ub, sport, round_)
    st.divider()
    tickets_section()


def parlay_check_ui(rows, price):
    """Before you save: the ticket's chance, what the price costs you, and its least likely leg."""
    rows = [r for r in rows if isinstance(r, dict)]
    if len(rows) < 2 or price is None:
        return
    legs = []
    for r in rows:
        p = core.canonical_prob(r)
        if p is None and r.get("prob") is not None:
            p = r["prob"] / 100
        legs.append({"p": p, "label": r.get("pick") or r.get("selection"), "event_id": r.get("event_id")})
    dec = decimal(price)
    detail = {}
    if all(l["p"] is not None for l in legs):
        try:
            detail = core.parlay_detail(rows, sims=20000, dec=dec)
        except Exception as exc:
            core.log_fail("parlay check", exc)
    c = scoreboard.parlay_check(legs, detail, dec)
    if not c:
        return
    if not c["known"]:
        st.caption("No parlay check: the app has no chance for "
                   + (f"{c['missing']} of these legs at your line." if c["missing"] else "this ticket."))
        return
    cost = -c["ev"] * 100
    text = (f"**{c['prob']:.0%} chance {'both' if len(legs) == 2 else f'all {len(legs)}'} legs hit.** You need {c['need']:.0%} to break even at "
            f"{fmt_odds(price)}"
            + (f", so this price costs you about ${cost:.0f} per $100 bet." if cost >= 1 else ".")
            + f" Least likely leg: {ui_guard.text(c['weakest'], 120)} ({c['weakest_p']:.0%}).")
    if c["bad"]:
        st.warning("⚠️ Weak parlay. " + text + (
            "" if c["same_game"] else " Parlays priced this badly lost money in every group tested."))
    else:
        st.info(text)
    if c["same_game"]:
        st.caption("Some legs share a game, so the chance is a rougher estimate.")


def scoreboard_section(league="All"):
    """What's making or losing money, with a plain read on whether there's enough to tell."""
    st.subheader("🏁 Scoreboard")
    days = st.segmented_control("Period", [14, 30, 365], default=14, key="score_days", required=True,
                                label_visibility="collapsed",
                                format_func={14: "Last 14 days", 30: "30 days", 365: "All"}.get) or 14
    try:
        rows = core.scoreboard_rows(days)
    except Exception as exc:
        core.log_fail("scoreboard", exc, optional=True)
        st.caption("The scoreboard couldn't load just now. Try again in a minute.")
        return
    if not rows:
        st.caption("No graded results in this period yet.")
        return
    st.caption("Every line the app graded, not only the ones you bet. **Read** says Winning or Losing only "
               "when the result is too big to be luck across 30+ games.")
    views = {"By value": "value", "By bet type": "type", "Said vs hit": "said"}
    for tab, sec in zip(st.tabs(list(views)), views.values()):
        with tab:
            shown = scoreboard.table(rows, sec, league)
            if not shown:
                st.caption("Nothing graded here yet.")
                continue
            if sec == "type":
                st.caption("Only lines the app rated 2%+ good value.")
            elif sec == "said":
                st.caption("When the app gives a bet this chance, how often does it hit?")
            st.dataframe(shown, hide_index=True, width="stretch", column_order=(
                ["League", "App said", "Hit", "Read", "Games"] if sec == "said" else
                ["League", "Value" if sec == "value" else "Bet type", "Per $1", "Read", "Games"]),
                column_config={"Per $1": st.column_config.NumberColumn(format="%+.0f¢"),
                               "Hit": st.column_config.NumberColumn(format="%.0f%%")})


def closing_line_section(bets, tickets):
    """Did you get a better price than the final line? Singles and slip legs."""
    st.subheader("🎯 You vs the closing line")
    rows = ui_guard.dict_rows(bets) + scoreboard.leg_bets(tickets)
    started = [r for r in rows if r.get("commence_time") and ts(r["commence_time"]) < datetime.now(timezone.utc)]
    if not started:
        st.caption("Save the bets you place in 📸 Add a bet. After the game starts, this shows whether you beat "
                   "the final price. In the app's graded lines, beating it by 2%+ returned about +9¢ per $1 and "
                   "trailing it by 5%+ lost about 9¢.")
        return
    clv = core.execution_clv(started) or {}
    if clv.get("n"):
        a, b = st.columns(2)
        a.metric("Beat the close", f"{clv['beat']:.0%}", f"{clv['n']} of {clv['eligible']} bets had a closing price",
                 delta_color="off")
        b.metric("Average edge", f"{clv['avg']:+.1f} pts")
    st.caption(scoreboard.clv_read(clv))


def _upload_bet_confirm(ub, sport, round_):
    parsed, h = ui_guard.clean_parsed(ub.get("parsed")), ui_guard.text(ub.get("hash"), 64)
    legs, matched = parsed["legs"], list(ub.get("matched") or [])
    matched += [None] * (len(legs) - len(matched))
    if ub.get("note"):
        st.warning(ub["note"])
    if parsed["unparsed"]:
        st.warning("Couldn't read: " + " · ".join(parsed["unparsed"]) + ". Fix that line and read it again, "
                   "or the ticket will be missing a leg.")
    if not legs:
        st.info("Couldn't find a bet in that. Try typing it, one leg per line.")
        return
    st.markdown("**Check your legs.** Uncheck one if its game is wrong: it stays on the ticket "
                "but won't be graded.")
    keep = []
    for i, (leg, row) in enumerate(zip(legs, matched)):
        if row:
            on = st.checkbox(f"{quickadd.leg_label(leg)}  \n{_leg_when(row)}", value=True, key=f"ub_leg_{h}_{i}")
        else:
            on = False
            st.caption(f"⚠️ {quickadd.leg_label(leg)}: couldn't find the game, so this leg won't be graded.")
        keep.append(on)
    slip_odds = parsed["parlay_odds"] or (legs[0]["odds"] if len(legs) == 1 else None)
    a, b, c = st.columns(3)
    stake = a.number_input("Stake $", min_value=0.0, value=float(parsed["stake"] or 0), step=5.0,
                           key=f"ub_stake_{h}")
    odds = b.text_input("Total odds", value=f"{slip_odds:+d}" if slip_odds else "", placeholder="+650",
                        key=f"ub_odds_{h}")
    book = c.text_input("Book (optional)", placeholder="FanDuel…", key=f"ub_book_{h}")
    price = parse_odds(odds) if odds.strip() else None
    rows = []
    for leg, row, on in zip(legs, matched, keep):
        rows += _ticket_rows([{**row, "_leg": leg}]) if row and on else [
            _unread_leg_row(leg, leg["sport"] or sport)]
    parlay_check_ui(rows, price)
    if not st.button("💾 Save my bet", type="primary", width="stretch", key=f"ub_save_{h}"):
        return
    if price is None:
        st.error("Enter the total odds from your slip, like +650 or -110.")
        return
    err = core.save_ticket(rows, price=price, stake=stake or None, book=book.strip() or None,
                           source="photo" if ub.get("photo") else "text",
                           img_hash=h if ub.get("photo") else None)
    err = ui_guard.text(err, 1000) if err else ""
    refresh_record()
    if err and "already saved" not in err and not err[0].isdigit():
        st.error(err)
        return
    n_off = sum(not k for k in keep)
    st.session_state.ub_done = (
        "✅ You already saved this bet." if "already saved" in err else
        f"✅ Saved your {len(rows)}-leg bet. It'll be graded after the game."
        if not n_off else
        f"✅ Saved your {len(rows)}-leg bet. {n_off} leg(s) won't be graded, so the app can't "
        "mark the ticket a win.")
    st.session_state.pop("ub", None)
    st.session_state.ub_round = round_ + 1   # empty the photo and text boxes
    st.rerun()


def save_ticket_ui(ab, rows, legs, unread=()):
    rows = ui_guard.dict_rows(rows)
    legs = [ui_guard.clean_leg(x) for x in ui_guard.dict_rows(legs)]
    if not SB_ON or not rows or not isinstance(ab, dict):
        return
    ab["parsed"] = ui_guard.clean_parsed(ab.get("parsed"))
    h = ui_guard.text(ab.get("img_hash"), 64) or None
    if isinstance(ab.get("saved"), str) and ab["saved"]:
        st.success(ab["saved"][:1000])
        return
    st.markdown("**💾 Save this ticket**: it's graded automatically after the games (next morning at the "
                "latest), and every leg feeds the learning for next week.")
    a, b, c = st.columns(3)
    ticket_key = h or ui_guard.text(ab.get("text_hash"), 64) or "ticket"
    ui_guard.repair_number_state(
        st.session_state, f"tk_stake_{ticket_key}", 0.0, 1000000.0, 0.0)
    stake = a.number_input("Stake $ (optional)", min_value=0.0, value=0.0, step=5.0,
                           key=f"tk_stake_{ticket_key}")
    _slip_odds = ab["parsed"].get("parlay_odds")
    odds_default = f"{_slip_odds:+d}" if _slip_odds else ""
    ui_guard.repair_text_state(
        st.session_state, f"tk_odds_{ticket_key}", odds_default, 30)
    odds = b.text_input("Odds you got", value=odds_default,
                        placeholder="+650", key=f"tk_odds_{ticket_key}")
    ui_guard.repair_text_state(
        st.session_state, f"tk_book_{ticket_key}", "", 80)
    book = c.text_input("Book (optional)", placeholder="FanDuel, Underdog…",
                        key=f"tk_book_{ticket_key}")
    exposure_candidate_warnings(rows, stake)
    go = st.button("Save ticket", type="primary", width="stretch",
                   key=f"tk_go_{ticket_key}")
    auto = (h and ui_guard.repair_bool_state(
        st.session_state, "auto_save_slips", True)
        and not ab.get("tried"))
    if go or auto:
        ab["tried"] = True
        price = parse_odds(odds) if odds.strip() else ab["parsed"].get("parlay_odds")
        if odds.strip() and price is None:
            st.error("Odds look off. Use American odds like +650, or leave it empty.")
            return
        err_raw = core.save_ticket(_ticket_rows(rows) + [_unread_leg_row(x) for x in unread], price=price,
                               stake=stake or None, book=book.strip() or None, source="photo" if h else "text",
                               img_hash=h)
        err = ui_guard.text(err_raw, 1000) if err_raw else None
        n = len(rows)
        refresh_record()
        if err and "already saved" in err:
            ab["saved"] = "✅ Already saved: this slip is in your tickets."
        elif err and not err.startswith(tuple("0123456789")):
            st.error(err)
            return
        else:
            ab["saved"] = (f"✅ Saved {n}-leg ticket" + (" from your photo" if h else "") +
                           ". It's graded from the box scores after the last game, and shows in 📈 Record."
                           + (f" ⚠️ {err}" if err else ""))
            if len(rows) < len(legs):
                ab["saved"] += f" ⚠️ {len(legs) - len(rows)} leg(s) couldn't be matched, so they won't be graded."
        st.rerun()


def line_history_html(hist, side):
    """His closing line vs what he did in each game, oldest → newest."""
    clean = []
    for h in ui_guard.dict_rows(hist):
        actual = ui_guard.finite(h.get("actual"), None)
        line = ui_guard.finite(h.get("line"), None)
        if actual is None or line is None:
            continue
        fair = ui_guard.finite(h.get("fair_over"), None)
        clean.append({"actual": actual, "line": line,
                      "opp": ui_guard.text(h.get("opp"), 20),
                      "fair_over": (ui_guard.clamp(fair, 0, 1, 0)
                                    if fair is not None else None)})
    rows = list(reversed(clean[:30]))
    if not rows:
        return ""
    W, H_, top, bot = 330, 140, 16, 26
    hi = max([h["actual"] for h in rows] + [h["line"] for h in rows] + [0]) * 1.18 or 1
    y = lambda v: top + (hi - v) / hi * (H_ - top - bot)
    bw = (W - 8) / len(rows)
    parts = []
    beat = 0
    for i, h in enumerate(rows):
        a, ln = h["actual"], h["line"]
        over = a > ln
        won = over if side == "Over" else a < ln
        beat += won
        col = "#2FD17C" if won else "#FF5A5F"
        x = 4 + i * bw
        parts.append(f'<rect x="{x + bw * .18:.1f}" y="{y(a):.1f}" width="{bw * .64:.1f}" height="{max(y(0) - y(a), 1.5):.1f}" '
                     f'rx="2" fill="{col}" fill-opacity=".9"/>'
                     f'<line x1="{x + bw * .06:.1f}" x2="{x + bw * .94:.1f}" y1="{y(ln):.1f}" y2="{y(ln):.1f}" '
                     f'stroke="#FFB020" stroke-width="2.2" stroke-linecap="round"/>'
                     f'<text x="{x + bw / 2:.1f}" y="{y(max(a, ln)) - 4:.1f}" font-size="8" text-anchor="middle" '
                     f'fill="#F2EFE6">{a:g}</text>'
                     f'<text x="{x + bw / 2:.1f}" y="{H_ - 14}" font-size="6.5" text-anchor="middle" fill="#FFB020">{ln:g}</text>'
                     f'<text x="{x + bw / 2:.1f}" y="{H_ - 5}" font-size="6.2" text-anchor="middle" fill="#8A9BB0">{h.get("opp", "")}</text>')
    n = len(rows)
    avg_line = sum(h["line"] for h in rows) / n
    avg_act = sum(h["actual"] for h in rows) / n
    fo = [h["fair_over"] for h in rows if h.get("fair_over") is not None]
    priced = (sum(fo) / len(fo)) if fo else None
    priced_side = (priced if side == "Over" else 1 - priced) if priced is not None else None
    verdict = ("the books have been setting him too low" if avg_act > avg_line * 1.04 else
               "the books have been setting him too high" if avg_act < avg_line * 0.96 else
               "the books have had him about right")
    return H(f"""<div class="hist"><div class="hist-t"><b style="color:{level_color(beat / n * 100)}">{side} beat his
      closing line {beat} of {n}</b> · books' avg line {avg_line:.1f} vs his avg {avg_act:.1f} — {verdict}
      {f" · books priced the {side.lower()} at {priced_side:.0%}" if priced_side is not None else ""}</div>
      <svg viewBox="0 0 {W} {H_}" width="100%" style="max-width:560px;display:block">{"".join(parts)}</svg>
      <div class="hist-n">Bars = what he did · amber dash = the books' closing line that game</div></div>""")


def line_history_block(sport, prof, pick, mk, games, line, side):
    name_to_key = core.NAME_TO_KEY if isinstance(
        getattr(core, "NAME_TO_KEY", None), dict) else {}
    if mk not in name_to_key or not isinstance(pick, dict):
        return
    prof = prof if isinstance(prof, dict) else {}
    st.markdown("##### 📜 Against the books' closing lines")
    if core.historical_unavailable() and f"lh_{sport}_{pick.get('id')}_{mk}" not in st.session_state:
        st.caption("Closing-line history isn't in your Odds API plan, so this can't be "
                   "pulled. Live odds are unaffected.")
        return
    key = f"lh_{sport}_{pick.get('id')}_{mk}"
    if key not in st.session_state:
        ui_guard.repair_choice_state(
            st.session_state, f"lhn_{key}", [4, 6, 8, 10], 6)
        n = st.select_slider("Games", [4, 6, 8, 10], value=6, key=f"lhn_{key}", label_visibility="collapsed")
        cost = int(ui_guard.clamp(core.line_history_cost(n), 0, 100000, 0))
        if st.button(f"Load his last {n} closing lines (up to ~{cost} credits · saved games are free)",
                     key=f"lhb_{key}", width="stretch"):
            with st.spinner("Pulling closing lines from historical odds…"):
                try:
                    hist, used = core.line_history(
                        sport,
                        ui_guard.text(prof.get("name")) or ui_guard.text(pick.get("name")),
                        ui_guard.text(prof.get("team_name") or pick.get("team_name", "")),
                        mk, ui_guard.dict_rows(games), n=n)
                except core.HistoricalOddsUnavailable:
                    st.info("Closing-line history isn't in your Odds API plan, so this "
                            "can't be pulled. Live odds are unaffected, and this "
                            "won't be retried.")
                    return
                except requests.HTTPError as e:
                    st.error(f"Couldn't pull closing lines right now. {redact(e)}")
                    return
            st.session_state[key] = ui_guard.dict_rows(hist)[:30]
            used_n = int(ui_guard.clamp(used, 0, 100000, 0))
            if used_n:
                st.toast(f"{used_n} credits used")
            st.rerun()
        return
    hist = ui_guard.dict_rows(st.session_state.get(key))[:30]
    st.session_state[key] = hist
    html = line_history_html(hist, side)
    if html:
        st.markdown(html, unsafe_allow_html=True)
    else:
        st.caption("The books didn't have lines for him in those games.")


# ---------- settings ----------
def mask(k):
    k = k if isinstance(k, str) else ""
    return f"••••••••{k[-4:]}" if len(k) > 4 else "—"


def _save_key():
    k = ui_guard.repair_text_state(
        st.session_state, "new_odds_key", "", 500).strip()
    checked = core.check_odds_key(k)
    ok, left, msg = False, None, "unknown error"
    if isinstance(checked, (list, tuple)) and len(checked) >= 4:
        ok, left, msg = bool(checked[0]), checked[1], ui_guard.text(checked[3], 300)
    if not ok:
        st.session_state.key_msg = ("error", f"That key didn't work: {msg}. Nothing was changed.")
        return
    if not core.SB_ON:
        st.session_state.key_msg = ("error", "Saving needs the database (SUPABASE_URL and SUPABASE_KEY) "
                                             "in the server settings.")
        return
    try:
        core.save_setting("odds_api_key", k)
    except Exception as e:
        st.session_state.key_msg = ("error", f"Couldn't save the key: {redact(e)}")
        return
    core.get.clear()
    core.list_events.clear()
    st.cache_data.clear()
    _memo_clear()  # session memo must not outlive a full cache reset
    st.session_state.new_odds_key = ""
    left_n = ui_guard.finite(left, None)
    st.session_state.key_msg = ("success", f"Saved. The app and the scheduled pulls now use the key ending {k[-4:]}"
                                + (f" ({int(left_n):,} credits left)." if left_n is not None else "."))


def _reset_key():
    try:
        core.clear_setting("odds_api_key")
    except Exception as e:
        st.session_state.key_msg = ("error", f"Couldn't remove it: {redact(e)}")
        return
    core.get.clear()
    st.cache_data.clear()
    _memo_clear()  # session memo must not outlive a full cache reset
    st.session_state.key_msg = ("success", "Removed. Back to the key in the server settings.")


def _warehouse_status_line():
    """One line on whether past seasons can be loaded from the GitHub warehouse."""
    if not warehouse_store.token():
        st.caption("Past seasons: add a read-only WAREHOUSE_TOKEN to the app's secrets to load "
                   "them from the GitHub warehouse (Check a prop → Past seasons).")
        return
    if st.button("Check the past-seasons warehouse", key="wh_check"):
        warehouse_store.manifest(force=True)
    s = warehouse_store.status()
    if s["loaded"]:
        st.caption(f"Past seasons: connected · {s['files']} files, {s['rows']:,} rows "
                   f"(built {str(s['created_at'] or '')[:10]}).")
    elif s["error"]:
        st.caption(f"Past seasons: token set but the warehouse couldn't be read ({s['error']}).")


def settings_tab():
    try:
        _warehouse_status_line()
    except Exception as _exc:
        core.log_fail("app.warehouse_status", _exc, level="debug")
    st.subheader("🎨 Appearance")
    st.caption("Look and text size for this app on your phone. Saved "
               "with your other settings, so it follows you.")
    _theme, _size = appearance.parse_appearance(ui_prefs())
    ui_guard.repair_choice_state(st.session_state, "appr_theme",
                                 list(appearance.THEMES), _theme)
    ui_guard.repair_choice_state(st.session_state, "appr_text_size",
                                 list(appearance.TEXT_SIZES), _size)
    _a, _b = st.columns(2)
    _new_theme = _a.segmented_control(
        "Theme", list(appearance.THEMES), default=_theme,
        format_func=lambda k: appearance.THEMES[k], key="appr_theme")
    _new_size = _b.segmented_control(
        "Text size", list(appearance.TEXT_SIZES), default=_size,
        format_func=lambda k: appearance.TEXT_SIZES[k],
        key="appr_text_size")
    if (_new_theme and _new_theme != _theme) or \
            (_new_size and _new_size != _size):
        save_ui_prefs(theme=_new_theme or _theme,
                      text_size=_new_size or _size)
        st.rerun()

    st.subheader("💰 Bankroll & exposure")
    st.caption("Kelly units become dollars here. Caps clip suggested stakes and warn when "
               "open tickets stack the same game or player. Saved in the app settings.")
    cfg_raw = bankroll_cfg()
    cfg = bankroll.parse_config(cfg_raw) if hasattr(
        bankroll, "parse_config") else {}
    for field, default in (("bankroll", 1000), ("unit_dollars", 10),
                           ("max_bet_pct", 5), ("max_day_pct", 20),
                           ("max_game_pct", 10)):
        cfg[field] = ui_guard.clamp(cfg.get(field), 0, 1000000, default)
    for key, field, hi in (("bk_bankroll", "bankroll", 1000000),
                           ("bk_unit", "unit_dollars", 1000000),
                           ("bk_max_bet", "max_bet_pct", 100),
                           ("bk_max_day", "max_day_pct", 100),
                           ("bk_max_game", "max_game_pct", 100)):
        ui_guard.repair_number_state(st.session_state, key, 0.0, hi,
                                     cfg[field])
    if not bankroll_saved():
        st.caption("These are defaults (not saved yet) — set yours and tap Save.")
    # Two to a row on a phone too (button_row keeps columns side by side).
    a, b = button_row("bk_money")
    br = a.number_input("Bankroll $", min_value=0.0, value=float(cfg["bankroll"]),
                        step=50.0, key="bk_bankroll")
    unit = b.number_input("Unit $ (1u)", min_value=0.0, value=float(cfg["unit_dollars"]),
                          step=5.0, key="bk_unit")
    c, d = button_row("bk_caps")
    max_bet = c.number_input("Max bet %", min_value=0.0, value=float(cfg["max_bet_pct"]),
                             step=0.5, key="bk_max_bet", help="Largest single bet, as a % of bankroll")
    max_day = d.number_input("Max open/day %", min_value=0.0, value=float(cfg["max_day_pct"]),
                             step=1.0, key="bk_max_day", help="Most of the bankroll open at once in a day")
    max_game = st.number_input("Warn over % on one game/player", min_value=0.0,
                               value=float(cfg["max_game_pct"]), step=1.0, key="bk_max_game")
    if st.button("Save bankroll settings", type="primary", disabled=not core.SB_ON):
        new_cfg = {"bankroll": br, "unit_dollars": unit, "max_bet_pct": max_bet,
                   "max_day_pct": max_day, "max_game_pct": max_game,
                   "max_player_pct": max_game}
        errs_raw = bankroll.config_errors(new_cfg)
        errs = ([ui_guard.text(x, 300) for x in errs_raw
                 if ui_guard.text(x, 300)]
                if isinstance(errs_raw, (list, tuple)) else [])
        if errs:
            st.error("Not saved: " + " ".join(errs))
        else:
            try:
                core.save_setting(bankroll.SETTING_KEY, bankroll.config_json(new_cfg))
                st.success("Saved. Suggested stakes and exposure warnings use these now.")
            except Exception as exc:
                st.error(plain_db_error(exc, "bankroll settings"))
    bankroll_panel()

    st.subheader("🔔 Phone alerts")
    st.caption("Pushes from the scheduled pulls when a bet newly becomes PLAY or "
               "HIGH %, plus your ⭐ watchlist price hits. One summary per pull "
               "instead of a buzz for every bet.")
    prefs_raw = ease.parse_alert_prefs(core.setting(ease.ALERT_SETTING_KEY) if SB_ON else None)
    prefs = prefs_raw if isinstance(prefs_raw, dict) else {}
    modes = {"digest": "One summary per pull (recommended)",
             "each": "Separate push for each bet",
             "off": "Off — no bet alerts"}
    mode_default = prefs.get("mode") if prefs.get("mode") in modes else "digest"
    ui_guard.repair_choice_state(st.session_state, "alert_mode",
                                 list(modes), mode_default)
    mode = st.radio("How alerts arrive", list(modes), index=list(modes).index(mode_default),
                    format_func=lambda m: modes[m], key="alert_mode")
    levels = {"high": "PLAY and HIGH % bets", "play": "PLAY bets only"}
    level_default = prefs.get("level") if prefs.get("level") in levels else "high"
    ui_guard.repair_choice_state(st.session_state, "alert_level",
                                 list(levels), level_default)
    level = st.radio("Alert me about", list(levels),
                     index=list(levels).index(level_default),
                     format_func=lambda m: levels[m], key="alert_level")
    min_default = ui_guard.int_slider(prefs.get("min_prob"), 0, 90, 0, 5)
    ui_guard.repair_slider_state(st.session_state, "alert_min_prob",
                                 0, 90, min_default, 5, integer=True)
    min_prob = st.slider("Only if the chance to hit is at least", 0, 90,
                         min_default, step=5, format="%d%%",
                         key="alert_min_prob",
                         help="0% means every PLAY/HIGH bet alerts. Raise it if "
                              "you only want the surest ones. Watchlist hits "
                              "always alert — you picked those prices.")
    ui_guard.repair_bool_state(st.session_state, "alert_price", bool(prefs.get("price", True)))
    price_on = st.toggle(
        "Best prices near the start", value=bool(prefs.get("price", True)), key="alert_price",
        help="A push when one of your books pays more than the others say a bet is worth, in the "
             f"last {price_first.ALERT_MIN} minutes before the start. Still a test, not PLAYs.")
    if st.button("Save alert settings", type="primary", disabled=not core.SB_ON):
        try:
            core.save_setting(ease.ALERT_SETTING_KEY, ease.alert_prefs_json(
                {"mode": mode, "level": level, "min_prob": min_prob, "price": price_on}))
            st.success("Saved. Takes effect on the next scheduled pull.")
        except Exception as exc:
            st.error(plain_db_error(exc, "alert settings"))

    st.subheader("📌 Pinned players & teams")
    st.caption("Pinned players and teams show first in highlights, Scan "
               "and Every player. Pin from any card's ⋯ More menu, or "
               "add a name here.")
    _favs = favorites()
    for _kind, _label in (("players", "Players"), ("teams", "Teams")):
        names = [ui_guard.text(x, 120) for x in _favs.get(_kind, [])
                 if ui_guard.text(x, 120)]
        names = list(dict.fromkeys(names))[:50]
        if names:
            st.markdown(f"**{_label}**")
            for _i, _name in enumerate(names):
                _a, _b = st.columns([4, 1])
                _a.markdown(f"📌 {_name}")
                _b.button("Unpin", key=f"unpin_{_kind}_{_i}_{_name}",
                          on_click=_toggle_pin, args=(_kind, _name),
                          width="stretch")
    ui_guard.repair_text_state(st.session_state, "pin_new_player", "", 120)
    ui_guard.repair_text_state(st.session_state, "pin_new_team", "", 120)
    _a, _b = st.columns(2)
    _new_player = _a.text_input("Pin a player", key="pin_new_player",
                                placeholder="Jayson Tatum")
    _new_team = _b.text_input("Pin a team", key="pin_new_team",
                              placeholder="Boston Celtics")
    _a, _b = st.columns(2)
    if _a.button("📌 Pin player", width="stretch",
                 disabled=not _new_player.strip()):
        _toggle_pin("players", _new_player.strip())
        st.rerun()
    if _b.button("📌 Pin team", width="stretch",
                 disabled=not _new_team.strip()):
        _toggle_pin("teams", _new_team.strip())
        st.rerun()
    if not (_favs["players"] or _favs["teams"]):
        st.caption("Nothing pinned yet.")

    st.subheader("🔑 Odds API key")
    st.caption("The key from the-odds-api.com that pulls every sportsbook's prices. A key saved here "
               "replaces the one in the server settings for the app and the scheduled pulls.")
    saved = core.setting("odds_api_key")
    saved = saved if isinstance(saved, str) and saved else None
    current = core.odds_key()
    current = current if isinstance(current, str) and current else None
    src = "saved in the app" if saved else "from the server settings" if current else "none set"
    checked = odds_key_status(current) if current else (False, None, None, "No key yet")
    ok, left, used, msg = False, None, None, "No key yet"
    if isinstance(checked, (list, tuple)) and len(checked) >= 4:
        ok, left, used = bool(checked[0]), checked[1], checked[2]
        msg = ui_guard.text(checked[3], 300) or "Not working"
    status = '<b style="color:#2FD17C">● Working</b>' if ok else f'<b style="color:#FF5A5F">● {msg}</b>'
    left_n, used_n = ui_guard.finite(left, None), ui_guard.finite(used, None)
    credits = (f"{int(left_n):,} credits left · {int(used_n or 0):,} used"
               if left_n is not None else "")
    st.markdown(H(f"""<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>{mask(current)}</b>
      <span style="color:#8A9BB0">({src})</span></div><div>{status}</div><div>{credits}</div></div>"""),
                unsafe_allow_html=True)
    key_msg = st.session_state.pop("key_msg", None)
    if isinstance(key_msg, (list, tuple)) and len(key_msg) >= 2:
        kind, text = key_msg[0], ui_guard.text(key_msg[1], 1000)
        if kind in ("success", "error") and text:
            (st.success if kind == "success" else st.error)(text)
    ui_guard.repair_text_state(st.session_state, "new_odds_key", "", 500)
    st.text_input("New key", type="password", placeholder="Paste your new Odds API key", key="new_odds_key")
    a, b = button_row("odds_key")
    a.button("Test and save", type="primary", width="stretch", on_click=_save_key)
    b.button("Use the server key", width="stretch", disabled=not saved, on_click=_reset_key,
             help="Remove the key saved here and go back to the one in the server settings")
    st.caption("Get or upgrade a key at the-odds-api.com. Testing a key doesn't use any credits.")

    st.subheader("🟣 Polymarket US")
    st.caption("Retail API token for Send to Polymarket Combo on Slip & parlay. "
               "Session only — it is not saved in the database. "
               "POLYMARKET_US_API_KEY in the environment or Streamlit secrets also works. "
               "Paste a bearer access token, or a polymarket.us/developer key pair as keyId:secret. "
               "Creating a combo never places an order.")
    _poly = _poly_creds()
    if _poly.get("mode") != "none":
        shown = _poly.get("token") or _poly.get("secret") or ""
        st.caption(f"In use ({_poly.get('source') or 'saved'}): {polymarket_combos.mask_secret(shown)}")
    ui_guard.repair_text_state(st.session_state, "polymarket_us_api_key", "", 4000)
    st.text_input("Polymarket US API token", type="password", key="polymarket_us_api_key",
                  placeholder="Bearer token or keyId:secret")
    if st.session_state.get("polymarket_us_api_key"):
        st.button("Clear session token", key="poly_clear_token",
                  on_click=lambda: st.session_state.update(polymarket_us_api_key=""))

    st.subheader("⚡ Pull when I open the app")
    ui_guard.repair_bool_state(st.session_state, "auto_pull_t",
                               bool(auto_pull_on()))
    on = st.toggle("Pull tonight's games automatically", value=bool(auto_pull_on()), key="auto_pull_t",
                   help="Opening the app (or switching league) pulls every game of that league's slate that has no "
                        "pull yet, and refreshes games starting within 90 minutes whose pull is over 20 minutes old. "
                        "Only odds that moved are re-pulled. Stops when the key is under 1,000 credits.")
    if on != auto_pull_on() and core.SB_ON:
        try:
            core.save_setting("auto_pull", "1" if on else "0")
            st.toast("Saved")
        except Exception as e:
            st.error(f"Couldn't save: {redact(e)}")

    st.subheader("💾 Saved pulls")
    st.caption("Every pull is saved. Until it's older than this, opening the game or scanning reuses it "
               "for free instead of spending credits. 🔄 always pulls fresh.")
    cur = ui_guard.finite(core.reuse_min(), None)
    reuse = core.REUSE_CHOICES if isinstance(
        getattr(core, "REUSE_CHOICES", None), dict) else {}
    names = [ui_guard.text(k, 80) for k in reuse if ui_guard.text(k, 80)]
    if names:
        idx = next((i for i, n in enumerate(names)
                    if ui_guard.finite(reuse.get(n), None) == cur),
                   len(names) - 1)
        ui_guard.repair_choice_state(st.session_state, "reuse_pick",
                                     names, names[idx])
        pick_ = st.selectbox("Reuse a saved pull for", names, index=idx, key="reuse_pick")
    else:
        pick_ = None
        st.caption("No saved-pull choices available.")
    if pick_ and ui_guard.finite(reuse.get(pick_), None) != cur and core.SB_ON:
        try:
            core.save_setting("reuse_min", str(reuse[pick_]))
            st.toast("Saved")
        except Exception as e:
            st.error(f"Couldn't save: {redact(e)}")
    ui_auth.account_section()

BOOK_CHOICES = [  # Odds API key -> label (US books the feed carries, plus the sharp/offshore ones)
    ("draftkings", "DraftKings"), ("fanduel", "FanDuel"), ("betmgm", "BetMGM"),
    ("williamhill_us", "Caesars"), ("betrivers", "BetRivers"), ("fanatics", "Fanatics"),
    ("espnbet", "ESPN BET"), ("ballybet", "Bally Bet"), ("hardrockbet", "Hard Rock Bet"),
    ("bovada", "Bovada (offshore)"), ("betonlineag", "BetOnline (offshore)"), ("lowvig", "LowVig (offshore)"),
    ("mybookieag", "MyBookie (offshore)"), ("pinnacle", "Pinnacle"), ("circasports", "Circa Sports"),
    ("coolbet", "Coolbet"), ("unibet_us", "Unibet"), ("betparx", "betPARX"), ("fliff", "Fliff"),
]


def my_books_section():
    """Which books may headline a price. Every book still feeds the consensus."""
    st.subheader("🏦 Books you can bet at")
    st.caption("Only these books can be the 'best price' a pick is judged at; every book still counts "
               "toward the fair line. Graded picks show offshore outlier prices (Bovada was the best "
               "price on most rows) running worse than the books you can actually use. Empty = any book.")
    keys = [k for k, _ in BOOK_CHOICES]
    labels = dict(BOOK_CHOICES)
    current = sorted(core.my_books())
    default = [k for k in current if k in keys]
    picked = st.multiselect("Books", keys, default=default, format_func=lambda k: labels.get(k, k),
                            key="my_books_pick")
    a, b = button_row("books")
    if a.button("Save books", type="primary", width="stretch", disabled=not core.SB_ON):
        try:
            core.save_setting("my_books", json.dumps(sorted(picked)))
            core._MY_BOOKS_MEMO["v"] = None
            st.success("Saved. New pulls use these books for the best price.")
        except Exception as e:
            st.error(f"Couldn't save: {redact(e)}")
    if b.button("Profile default", width="stretch", disabled=not core.SB_ON):
        try:
            core.clear_setting("my_books")
            core._MY_BOOKS_MEMO["v"] = None
            st.session_state.pop("my_books_pick", None)
            st.rerun()
        except Exception as e:
            st.error(f"Couldn't reset: {redact(e)}")


def train_section(sport):
    st.subheader("🧠 Train on past games")
    if core.historical_preflight():
        # Known plan limitation: don't offer sliders/button that can
        # only fail with a 401 (Dec 16 screenshot class of error).
        st.caption("Historical closing lines aren't in your Odds API plan, so "
                   "training on past games can't pull them. Live odds and "
                   "grading are unaffected, and this won't be retried.")
        return
    st.caption("Buys closing lines for finished games the app doesn't already have and grades them. It teaches "
               "which books are most accurate, not the stats model or the sim. Games already graded are "
               "skipped, so a run may find nothing to buy. These don't count toward your record.")
    ui_guard.repair_slider_state(st.session_state, "tr_days", 1, 14, 3,
                                 1, integer=True)
    ui_guard.repair_slider_state(st.session_state, "tr_per_day", 1, 20, 8,
                                 1, integer=True)
    c1, c2 = st.columns(2)
    days = c1.slider("Days back", 1, 14, 3, key="tr_days")
    per_day = c2.slider("Max games per day", 1, 20, 8, key="tr_per_day")
    prop_markets = PROP_MARKETS if isinstance(PROP_MARKETS, dict) else {}
    opts = [x for x in prop_markets.get(sport, [])
            if isinstance(x, str)]
    market_opts = list(dict.fromkeys(opts + ["h2h", "spreads", "totals"]))
    ui_guard.repair_choices_state(
        st.session_state, f"tr_mk_{sport}", market_opts,
        default=opts[:3])
    tmk = st.multiselect("Markets", market_opts,
                         default=opts[:3], format_func=lambda k: MARKET_NAMES.get(k, k), key=f"tr_mk_{sport}")
    ui_guard.repair_bool_state(st.session_state, "tr_sharp", True)
    # Pinnacle is one of the 10 named books, and the Odds API bills each 10 named books as one
    # region, so it costs nothing extra (it used to mean adding the whole EU region: double).
    sharp = st.toggle("Include Pinnacle (sharpest book — no extra cost)", value=True, key="tr_sharp")
    if not tmk:
        return
    est = days * per_day * 10 * len(tmk) * core.region_count(sharp, False) + days
    st.caption(f"Up to ≈ {est:,} credits for {sport}. Games already trained on are skipped.")
    if st.button(f"Train on the last {days} day{'s' if days > 1 else ''} of {sport}", type="primary", width="stretch"):
        done_raw = core.backfilled_events(sport)
        done_ids = set(done_raw) if isinstance(
            done_raw, (list, tuple, set)) else set()
        today = datetime.now(LOCAL_TZ).date()
        bar = st.progress(0.0, "Finding games…")
        saved = used = 0
        for d in range(1, days + 1):
            day = today - timedelta(days=d)
            try:
                evs = [e for e in ui_guard.dict_rows(
                    core.past_games(sport, day))
                    if e.get("id") is not None
                    and e["id"] not in done_ids
                    and ui_guard.text(e.get("away_team"))
                    and ui_guard.text(e.get("home_team"))][:per_day]
            except core.HistoricalOddsUnavailable:
                st.info("Historical closing lines aren't in your Odds API plan, so "
                        "training on past games can't pull them. Live odds and "
                        "grading are unaffected, and this won't be retried.")
                return
            except requests.HTTPError as e:
                st.error(f"Couldn't pull past games right now. {redact(e)}")
                return
            for i, ev in enumerate(evs):
                bar.progress(min(1.0, (d - 1 + (i + 1) / max(len(evs), 1)) / days),
                             f"{day:%b %-d}: {ui_guard.text(ev.get('away_team'))} @ {ui_guard.text(ev.get('home_team'))}")
                try:
                    result = core.backfill_game(sport, ev, tmk, sharp, False)
                except core.HistoricalOddsUnavailable:
                    st.info("Historical closing lines aren't in your Odds API plan; "
                            "stopping here. Live odds are unaffected.")
                    return
                except requests.HTTPError as e:
                    st.warning(f"Skipped a game: {redact(e)}")
                    continue
                if isinstance(result, (list, tuple)) and len(result) >= 2:
                    saved += int(ui_guard.clamp(result[0], 0, 1000000, 0))
                    used += int(ui_guard.clamp(result[1], 0, 1000000, 0))
        bar.progress(1.0, "Grading against box scores…")
        graded = int(ui_guard.clamp(
            core.grade_pending(5000, oldest_first=True), 0, 1000000, 0))
        grade_boards = core.grade_boards(200)
        if isinstance(grade_boards, (list, tuple)) and len(grade_boards) > 1:
            graded += int(ui_guard.clamp(grade_boards[1], 0, 1000000, 0))
        core._graded_picks.clear()
        n_all = int(ui_guard.clamp(core.learn(force=True), 0, 1000000, 0))
        if not saved and not used:
            st.info("The app already has every game from those days, so no credits were spent on lines.")
            return
        st.success(f"Saved {saved:,} closing lines ({used:,} credits) and graded {graded:,}. "
                   f"The learning now has {n_all:,} graded lines to work with.")


# ---------- open the app -> tonight's games for this league pulled and ready ----------
AUTO_EVERY_MIN = 15     # don't re-check more often than this in one session
AUTO_NEAR_MIN = 90      # games starting this soon get a fresh pull...
AUTO_NEAR_AGE = 20      # ...whenever their saved pull is older than this (minutes)
AUTO_FAR_H = 12         # games further out than this wait for the scheduled pull
AUTO_FLOOR = 1000       # stop pulling when the key has fewer credits than this


def ui_prefs():
    """Justin's last sport/profile/pull config, persisted in props_settings
    so a new phone session opens where he left off (and auto-pull spends
    credits on HIS config, not sidebar defaults)."""
    if "ui_prefs" not in st.session_state:
        raw = core.setting("ui_prefs") if SB_ON else None
        try:
            prefs = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            prefs = {}
        st.session_state.ui_prefs = prefs if isinstance(prefs, dict) else {}
    clean = ui_guard.sanitize_ui_prefs(
        st.session_state.get("ui_prefs"), sports=SPORTS)
    st.session_state.ui_prefs = clean
    return clean


def save_ui_prefs(**kw):
    # Write only keys this session actually changed, merged over a
    # fresh DB read: the main flow re-saves every pref on every tap,
    # and the old whole-JSON write let one open session (phone)
    # silently undo another's (desktop) changes to different keys.
    session = ui_prefs()
    kw = ui_guard.sanitize_ui_prefs(kw, sports=SPORTS)
    if all(session.get(k) == v for k, v in kw.items()):
        return
    fresh = {}
    if SB_ON:
        try:
            raw = core.setting_fresh("ui_prefs")
            fresh = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            fresh = {}
    fresh = ui_guard.sanitize_ui_prefs(fresh, sports=SPORTS)
    merged, new_session, changed = appearance.merge_changed(
        fresh, session, kw)
    if not changed:
        return
    merged = ui_guard.sanitize_ui_prefs(merged, sports=SPORTS)
    new_session = ui_guard.sanitize_ui_prefs(new_session, sports=SPORTS)
    st.session_state.ui_prefs = new_session
    if SB_ON:
        try:
            core.save_setting("ui_prefs", json.dumps(merged))
        except Exception:
            pass


# ---------- 📌 favorites + 💾 saved views (props_settings JSON) ----------

def favorites(force=False):
    """Pinned players/teams, cached per session; saved to props_settings.
    force=True re-reads first, so a pin/unpin applies to the newest
    saved list instead of resurrecting another session's unpin."""
    if force or "favorites" not in st.session_state:
        raw = (core.setting_fresh(quickadd.FAVORITES_SETTING_KEY)
               if force else core.setting(quickadd.FAVORITES_SETTING_KEY)) \
            if SB_ON else None
        st.session_state.favorites = quickadd.parse_favorites(raw)
    else:
        st.session_state.favorites = quickadd.parse_favorites(
            st.session_state.get("favorites"))
    return st.session_state.favorites


def _save_favorites(favs):
    st.session_state.favorites = quickadd.parse_favorites(favs)
    if SB_ON:
        try:
            core.save_setting(quickadd.FAVORITES_SETTING_KEY,
                              quickadd.favorites_json(favs))
        except Exception as e:
            st.toast(f"Couldn't save pins: {plain_db_error(e, 'pins')}")


def pin_target(r):
    """(kind, name) a card's 📌 button pins: team markets pin the team."""
    r = r if isinstance(r, dict) else {}
    name = ui_guard.text(r.get("selection") or r.get("player/team"), 120)
    kind = "teams" if r.get("market") in TEAM_MARKETS else "players"
    return kind, name


def _toggle_pin(kind, name):
    kind = kind if kind in ("players", "teams") else "players"
    name = ui_guard.text(name, 120)
    if not name:
        return
    favs, pinned = quickadd.toggle_favorite(favorites(force=True),
                                            kind, name)
    _save_favorites(favs)
    st.toast(f"📌 Pinned {name} — it shows first now" if pinned
             else f"Unpinned {name}")


def saved_views(force=False):
    if force or "saved_views" not in st.session_state:
        raw = (core.setting_fresh(quickadd.VIEWS_SETTING_KEY)
               if force else core.setting(quickadd.VIEWS_SETTING_KEY)) \
            if SB_ON else None
        st.session_state.saved_views = quickadd.parse_views(raw)
    else:
        st.session_state.saved_views = quickadd.parse_views(
            st.session_state.get("saved_views"))
    return st.session_state.saved_views


def _save_views(views):
    st.session_state.saved_views = quickadd.parse_views(views)
    if SB_ON:
        try:
            core.save_setting(quickadd.VIEWS_SETTING_KEY,
                              quickadd.views_json(views))
            return True
        except Exception as e:
            st.error(plain_db_error(e, "saved views"))
    return False


def quickadd_ui():
    """📋 Paste a slip -> confirm the legs -> add to parlay or save ticket.

    Parsing is offline/tolerant (quickadd.parse_paste); Gemini slip
    parsing is only a fallback when nothing readable was found. Nothing
    is added or saved until Justin confirms the checked legs.
    """
    qa_done = st.session_state.pop("qa_done", None)
    if isinstance(qa_done, str) and qa_done:
        # Outside the expander: it collapses on rerun and would hide this.
        st.success(qa_done[:1000])
    with st.expander("📋 Quick-add — paste a slip"):
        st.caption("Paste a bet or parlay from your book (one leg per line). "
                   "Check the legs it found, then add them to this parlay "
                   "or save the whole thing as a ticket. Nothing is saved "
                   "until you tap.")
        ui_guard.repair_text_state(st.session_state, "qa_text", "", 20000)
        text = st.text_area(
            "Slip", key="qa_text", height=110, label_visibility="collapsed",
            placeholder="LeBron James over 25.5 points -110\n"
                        "Celtics -3.5 -110\nJokic 10+ rebounds -150")
        if st.button("Read slip", type="primary", width="stretch",
                     disabled=not text.strip(), key="qa_read"):
            parsed = ui_guard.clean_parsed(quickadd.parse_paste(text))
            if not parsed["legs"]:
                try:  # Gemini fallback for shapes the offline parser misses
                    ai_raw, _note = slip.parse(text.strip())
                    ai = ui_guard.clean_parsed(ai_raw)
                    if ai["legs"]:
                        parsed = {**ai, "stake": parsed["stake"],
                                  "unparsed": []}
                except Exception:
                    pass
            current_sport = st.session_state.get("sport")
            order = ([current_sport] if current_sport in SPORTS else []) + \
                [s for s in SPORTS if s != current_sport]
            matched = []
            with st.spinner("Matching legs to tonight's boards…"):
                for row, _err in read_legs(parsed["legs"], lambda lg: (
                        [lg["sport"]] if lg.get("sport") in SPORTS else order)):
                    try:
                        matched.append(ui_guard.render_row(row)
                                       if isinstance(row, dict) and _err is None else None)
                    except Exception:
                        matched.append(None)
            st.session_state.qa = {"parsed": parsed, "matched": matched,
                                   "hash": hashlib.sha256(
                                       text.encode()).hexdigest()[:12]}
            st.session_state.pop("qa_done", None)
        qa_raw = st.session_state.get("qa")
        if not isinstance(qa_raw, dict):
            if "qa" in st.session_state:
                st.session_state.pop("qa", None)
            return
        parsed = ui_guard.clean_parsed(qa_raw.get("parsed"))
        matched_raw = qa_raw.get("matched")
        matched = []
        if isinstance(matched_raw, (list, tuple)):
            for row in matched_raw[:len(parsed["legs"])]:
                matched.append(ui_guard.render_row(row)
                               if isinstance(row, dict) else None)
        matched += [None] * (len(parsed["legs"]) - len(matched))
        qa = {"parsed": parsed, "matched": matched,
              "hash": ui_guard.text(qa_raw.get("hash"), 64) or "qa"}
        st.session_state.qa = qa
        if len(parsed["legs"]) >= ui_guard.MAX_PARLAY_LEGS:
            st.caption(f"Reading the first {ui_guard.MAX_PARLAY_LEGS} legs; "
                       "split a longer slip to read the rest.")
        if parsed.get("unparsed"):
            st.warning("Couldn't read: " + " · ".join(parsed["unparsed"]) +
                       " — fix the wording and read it again, or leave "
                       "those legs out.")
        if not parsed["legs"]:
            st.info("No legs found. Try one per line, like "
                    "“Tatum over 27.5 points -115”.")
            return
        st.markdown("**Confirm the legs** — uncheck any you don't want:")
        checked = []
        for i, (leg, row) in enumerate(zip(parsed["legs"], matched)):
            if row:
                note = f" — {ui_guard.clamp(row.get('prob'), 0, 100, 0):.0f}% to hit"
                if ui_guard.text(row.get("note")):
                    note += f" · {ui_guard.text(row.get('note'), 300)}"
            else:
                note = (" — ⚠️ couldn't match to a pulled board (open that "
                        "game in Tonight first); it can still save on a "
                        "ticket, ungraded")
            ui_guard.repair_bool_state(
                st.session_state, f"qa_leg_{qa['hash']}_{i}", True)
            checked.append(st.checkbox(
                quickadd.leg_label(leg) + note, value=True,
                key=f"qa_leg_{qa['hash']}_{i}"))
        a, b, c = st.columns(3)
        stake_default = ui_guard.clamp(parsed.get("stake"), 0, 1000000, 0)
        ui_guard.repair_number_state(
            st.session_state, f"qa_stake_{qa['hash']}",
            0.0, 1000000.0, stake_default)
        stake = a.number_input("Stake $ (optional)", min_value=0.0,
                               value=float(stake_default),
                               step=5.0, key=f"qa_stake_{qa['hash']}")
        odds_default = (f"{parsed['parlay_odds']:+d}"
                        if parsed.get("parlay_odds") else "")
        ui_guard.repair_text_state(
            st.session_state, f"qa_odds_{qa['hash']}", odds_default, 30)
        odds = b.text_input("Odds you got (optional)",
                            value=odds_default,
                            placeholder="+650", key=f"qa_odds_{qa['hash']}")
        ui_guard.repair_text_state(
            st.session_state, f"qa_book_{qa['hash']}", "", 80)
        qa_book = c.text_input("Book (optional)", placeholder="FanDuel…",
                               key=f"qa_book_{qa['hash']}")
        picked = [(leg, row) for leg, row, on in
                  zip(parsed["legs"], matched, checked) if on]
        c, d = st.columns(2)
        if c.button("➕ Add to parlay", type="primary", width="stretch",
                    key="qa_add", disabled=not picked):
            legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
            added = skipped = 0
            for leg, row in picked:
                row = ui_guard.render_row(row) if isinstance(row, dict) else None
                if not row:
                    skipped += 1
                elif pk(row) in legs or len(legs) >= ui_guard.MAX_PARLAY_LEGS:
                    skipped += 1
                else:
                    legs[pk(row)] = row
                    added += 1
            st.session_state["parlay"] = legs
            st.session_state.qa_done = (
                f"✅ Added {added} leg(s) to your parlay below."
                + (f" {skipped} skipped (unmatched or already in)."
                   if skipped else ""))
            st.session_state.pop("qa", None)
            st.rerun()
        if d.button("💾 Save as ticket", width="stretch", key="qa_save",
                    disabled=not picked or not SB_ON,
                    help=None if SB_ON else
                    "Turn on Supabase in ⚙️ Settings to save tickets"):
            rows = []
            seen_dec = 1.0
            seen_ok = bool(picked)
            for leg, row in picked:
                if row:
                    r2 = dict(row)
                    old_leg = row.get("_leg") if isinstance(
                        row.get("_leg"), dict) else {}
                    r2["_leg"] = {**old_leg, "odds": leg.get("odds")}
                    rows.extend(_ticket_rows([r2]))
                    dec = ui_guard.finite(
                        execution.decimal(row.get("price")), None)
                    if dec is not None and dec > 1:
                        seen_dec *= dec
                    else:
                        seen_ok = False
                else:  # unmatched: keep it on the ticket, ungraded
                    seen_ok = False
                    who = leg.get("player") or leg.get("team") or leg["side"]
                    current_sport = st.session_state.get("sport")
                    rows.append({
                        "market": leg["market"], "selection": who,
                        "side": leg["side"], "point": leg.get("line"),
                        "price": leg.get("odds"),
                        "execution_price": leg.get("odds"), "prob": None,
                        "pick": quickadd.leg_label(leg), "game": "",
                        "sport": current_sport if current_sport in SPORTS else None})
            price = parse_odds(odds) if odds.strip() else None
            if odds.strip() and price is None:
                st.error("Odds look off. Use American odds like "
                         "+650, or leave it empty.")
                return
            seen_price = _american_int(seen_dec) if seen_ok and seen_dec > 1 else None
            if price is None:
                price = seen_price
            err_raw = core.save_ticket(rows, price=price, stake=stake or None,
                                   book=qa_book.strip() or None,
                                   source="text", seen_price=seen_price)
            err = ui_guard.text(err_raw, 1000) if err_raw else None
            refresh_record()
            if err and "already saved" in err:
                st.session_state.qa_done = "✅ Already saved: this slip is in your tickets."
            elif err and not err.startswith(tuple("0123456789")):
                st.error(err)
                return
            else:
                st.session_state.qa_done = (
                    f"✅ Saved {len(rows)}-leg ticket. It's graded after "
                    "the games and shows in 📈 Record."
                    + (f" ⚠️ {err}" if err else ""))
            st.session_state.pop("qa", None)
            st.rerun()


def auto_pull_on():
    v = core.setting("auto_pull")
    return v is None or str(v) not in ("0", "false", "False")


def credit_day(left, save=False):
    """(pace state, today, the scheduled pull's floor, credits it keeps for tonight's closing lines).
    save: this caller is about to spend, so a new day's starting balance is written down. Without it,
    every check before the day's first scheduled pull started the budget over."""
    cov = credit_pace.as_dict(core.setting("pull_coverage"))
    floor = ui_guard.finite(cov.get("min_credits"), None)
    reserve = ui_guard.finite(credit_pace.as_dict(cov.get("pace")).get("closing_reserve"), 0)
    today = datetime.now(LOCAL_TZ).date()
    state, new_day = credit_pace.roll(core.setting(credit_pace.STATE_KEY), today, left)
    if save and new_day:
        try:
            # The scheduled pull may have started the day since this copy was read: its state wins.
            # Nothing read back means the read failed; saving then would forget the plan's refill day.
            fresh = credit_pace.as_dict(core.setting_fresh(credit_pace.STATE_KEY))
            if fresh and core.SB_ON:
                state, new_day = credit_pace.roll(fresh, today, left)
                if new_day:
                    core.save_setting(credit_pace.STATE_KEY, state)
        except Exception as e:
            core.log_fail("credit pace save", e)
    return state, today, int(1500 if floor is None else floor), int(reserve or 0)


def auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts, slots=None):
    """Pulls every game of tonight's slate that needs it: games with no pull yet, games starting within
    90 minutes whose pull is over 20 minutes old (re-pulls only the odds that moved; injuries, lineups
    and stats always refresh), and anything older than the 'Reuse a saved pull' setting."""
    if sport not in SPORTS or not auto_pull_on():
        return
    if bg_refresh.active(sport):
        return  # those games are already being pulled
    last = st.session_state.get("auto_at")
    if not isinstance(last, dict):
        last = st.session_state["auto_at"] = {}
    now_ = datetime.now(timezone.utc)
    previous = last.get(sport)
    if isinstance(previous, datetime):
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        if 0 <= (now_ - previous).total_seconds() < AUTO_EVERY_MIN * 60:
            return
    try:
        tonight = tonight_games(list_events(sport))
        games = tonight[1] if isinstance(tonight, (list, tuple)) \
            and len(tonight) > 1 else []
        games = [g for g in ui_guard.dict_rows(games)
                 if g.get("id") and g.get("commence_time")
                 and ui_guard.text(g.get("away_team"))
                 and ui_guard.text(g.get("home_team"))]
        games = list({str(g["id"]): g for g in games}.values())
    except Exception as e:
        # Say so and leave the throttle unarmed so the next open retries;
        # silently returning here left 11h-old boards with no explanation.
        core.log_fail(f"{sport} auto-pull", e)
        st.session_state["auto_msg"] = (sport, "⚠️ Automatic pull couldn't check "
                                               "tonight's games — tap 🔄 Refresh "
                                               "tonight's board for fresh prices.")
        return
    # Stamp auto_at only after the credit check and pull succeed. A
    # transient credit-check error used to lock Tonight out for 15 minutes.
    # Ages only (no rows): the full boards are fetched below just when
    # nothing needs a pull, to seed Tonight. When something is due they
    # were downloaded and thrown away.
    try:
        boards = core.board_ages(sport, [g["id"] for g in games]) if games else {}
    except Exception as e:
        core.log_fail(f"{sport} auto-pull", e)
        boards = load_boards(sport, [g["id"] for g in games]) if games else {}
    if not isinstance(boards, dict):
        boards = {}
    due = []
    for g in games:
        try:
            mins = (ts(g["commence_time"]) - now_).total_seconds() / 60
        except Exception:
            continue
        b = boards.get(g["id"])
        if not isinstance(b, dict):
            b = None
        age = board_age_min(b) if b else None
        age = ui_guard.finite(age, None)
        if mins > AUTO_FAR_H * 60:
            continue
        if b is None:
            due.append((g, "new"))
        elif mins <= AUTO_NEAR_MIN and age >= AUTO_NEAR_AGE:
            due.append((g, "refresh"))
        elif age is not None and age > 45 and mins <= 180:
            # PLAY freshness caps are 45-60m: a board older than that for a
            # game within 3h is stale for PLAY purposes, refresh it. Older
            # boards for far games stay saved/free (they'd stale again).
            due.append((g, "refresh"))
    if not due:
        def _far_stale(g):
            try:
                far = (ts(g["commence_time"]) - now_).total_seconds() / 60 > AUTO_FAR_H * 60
            except Exception:
                return False
            board = boards.get(g["id"])
            return bool(far and isinstance(board, dict)
                        and ui_guard.clamp(board_age_min(board), 0, 100000, 0) > 60)
        # Seed Tonight's memo with the boards auto-pull just read, so
        # Tonight doesn't re-download the same slate seconds later.
        _memo = st.session_state.get("_memo")
        _seed_key = ("boards", sport, tuple(str(g["id"]) for g in games))
        _shown = _memo.get(_seed_key) if isinstance(_memo, dict) else None
        _shown = _shown[1] if isinstance(_shown, (list, tuple)) and len(_shown) == 2 else None
        # Tonight draws first now, so these boards are usually already on screen.
        _same = isinstance(_shown, dict) and bool(_shown) and set(_shown) == set(boards) and all(
            isinstance(_shown[i], dict) and _shown[i].get("pulled") == boards[i].get("pulled")
            for i in boards)
        if isinstance(_memo, dict) and games and not _same:
            try:
                full = load_boards(sport, [g["id"] for g in games])
            except Exception as e:
                core.log_fail(f"{sport} auto-pull", e)
                full = None
            if isinstance(full, dict) and full:
                _memo[_seed_key] = (
                    datetime.now(timezone.utc).timestamp(), full)
        far_stale = any(_far_stale(g) for g in games)
        st.session_state["auto_msg"] = (sport,
            f"Saved {sport} board ready — fresh pull closer to game time." if far_stale
            else f"All {len(games)} {sport} games already pulled and up to date.")
        last[sport] = now_
        st.session_state["auto_at"] = last
        return
    checked = odds_key_status(core.odds_key())
    ok, left = False, None
    if isinstance(checked, (list, tuple)) and len(checked) >= 2:
        ok, left = bool(checked[0]), checked[1]
    left = core.parse_credits(left)
    left = ui_guard.finite(left, None)
    if left is not None:
        left = int(left)
    if not ok or left is None:
        # Automatic pulls fail CLOSED on unknown balance: unknown used
        # to skip every floor/budget check and spend blind.
        st.session_state["auto_msg"] = (sport, "⚠️ Skipped the automatic pull: "
                                               "couldn't verify API credits left.")
        return
    if left < AUTO_FLOOR:
        st.session_state["auto_msg"] = (sport, f"⚠️ Skipped the automatic pull: only {left:,} API credits left "
                                               f"(it stops under {AUTO_FLOOR:,}).")
        last[sport] = now_
        st.session_state["auto_at"] = last
        return
    est_each = int(ui_guard.clamp(
        credits_per_game(markets, sharp, exchanges, alts), 1, 100000, 1))
    if due and left - est_each * len(due) < AUTO_FLOOR:
        # Budget: only pull what fits above the credit floor, nearest first.
        due.sort(key=lambda gd: gd[0]["commence_time"])
        fit = max(0, (left - AUTO_FLOOR) // max(est_each, 1))
        if fit < len(due):
            st.session_state["auto_msg"] = (sport, f"⚠️ Auto-pull limited to {fit} of {len(due)} games "
                                                   f"to stay above {AUTO_FLOOR:,} credits ({left:,} left).")
            due = due[:fit]
            if not due:
                last[sport] = now_
                st.session_state["auto_at"] = last
                return
    # Opening the app shares the scheduled pull's daily budget. It used to ignore it: on Dec 30 2026
    # it spent 1,100+ credits against a budget of 250, on course to leave no closing lines for weeks.
    pace, today, floor, reserve = credit_day(left, save=True)
    fit = credit_pace.games_that_fit(pace, today, left, est_each, len(due), floor, reserve)
    if fit < len(due):
        due = sorted(due, key=lambda gd: gd[0]["commence_time"])[:fit]
        if not due:
            day = credit_pace.summary(pace, today, left, floor)
            st.session_state["auto_msg"] = (sport, f"Showing saved {sport} prices: today's odds budget is used or kept "
                                                   f"for closing lines ({day['spent']:,} spent, {day['budget']:,} a day). "
                                                   "Tap 🔄 Refresh for fresh ones.")
            last[sport] = now_
            st.session_state["auto_at"] = last
            return
    done, failed = 0, 0
    _tp = ui_guard.repair_bool_state(st.session_state, "team_props", True)
    _kinds = {g["id"]: kind for g, kind in due}

    def _run(g):
        if _kinds[g["id"]] == "refresh":
            core.evict_cached_odds(g["id"])  # never stamp cached quotes as fresh
        fn = load_game if _kinds[g["id"]] == "new" else core.refresh_game
        return fn(sport, g, markets, sharp, exchanges, stale_min, min_prob,
                  alts=alts, team_props=_tp)
    # At the top of the page, and open: it used to sit inside a closed box under the games.
    pulled = pull_watched([g for g, _kind in due], _run,
                          f"Pulling tonight's {SPORT_LABEL.get(sport, sport)}", slots=slots)
    with st.status(f"{sport}: finishing up…", expanded=False) as box:
        _left_after = []
        for (g, _kind), (gv, e) in zip(due, pulled):
            if e is None:
                done += 1
                c = core.parse_credits(
                    gv.get("credits") if isinstance(gv, dict) else None)
                c = ui_guard.finite(c, None)
                if c is not None:
                    _left_after.append(int(c))
            else:
                failed += 1
                if isinstance(e, requests.HTTPError):
                    box.write(f"Odds API error: {redact(e)}")
                else:
                    # say why a game failed instead of failing quietly
                    core.log_fail(f"{sport} game pull", e)
                    if failed == 1:
                        box.write(f"{ui_guard.text(g.get('away_team'))} @ {ui_guard.text(g.get('home_team'))} failed: {type(e).__name__}: {ui_guard.text(e, 300)}")
        if done and not _left_after:
            box.write("Credit balance unknown after pull.")
        elif _left_after and min(_left_after) < AUTO_FLOOR:
            box.write(f"Credits down to {min(_left_after):,}.")
        box.update(label=f"{sport}: pulled {done} game{'s' if done != 1 else ''}"
                         + (f", {failed} failed" if failed else "") + " · injuries, lineups and matchups updated",
                   state="complete" if not failed else "error")
    boards_cached.clear()
    odds_key_status.clear()
    st.session_state.pop("gv", None)
    core.trim_memory()
    spent = f" · ~{est_each * done} credits" if done else ""
    st.session_state["auto_msg"] = (sport, f"Pulled {done} of {len(due)} {sport} games when you opened the app "
                                           f"({datetime.now(LOCAL_TZ):%-I:%M %p}){spent}.")
    if done:
        last[sport] = now_
        st.session_state["auto_at"] = last


# ---------- 🎲 Sim: Betting Sim's full-roster simulator, Flex picks, and totals & moneyline ----------
SIM_SPORTS = ("NFL", "NBA", "NHL")  # bsim.engine.SPORTS, without importing bsim
NBA_COLS = [("min", "Min"), ("pts", "Pts"), ("reb", "Reb"), ("ast", "Ast"), ("fg3m", "3PM")]
NHL_COLS = [("toi", "TOI"), ("hsog", "SOG"), ("hpts", "Pts"), ("hg", "G"), ("ha", "A"), ("hhit", "Hits"), ("hblk", "Blk")]
NFL_COLS = [("pyds", "Pass yds"), ("cmp", "Cmp"), ("ryds", "Rush yds"), ("rec", "Rec"), ("recyds", "Rec yds"), ("td", "TD")]
SIM_COLS = {"NBA": NBA_COLS, "NHL": NHL_COLS, "NFL": NFL_COLS}


@st.cache_resource(ttl=1200, show_spinner=False, max_entries=1)
def sim_data(sport):
    return bsim.data.load(sport)


@st.cache_data(ttl=600, show_spinner=False, max_entries=2)
def ud_lines(sport):
    return bsim.flex.pull_underdog(sport)


@st.cache_data(ttl=600, show_spinner=False, max_entries=2)
def kalshi_props(sport):
    return bsim.flex.pull_kalshi(sport)


def sim_lines(sport, D):
    """{sim game id: (lines, board rows)}: live lines pulled on this tab, else a saved board (free)."""
    D = D if isinstance(D, dict) else {}
    out = {}
    boards = boards_cached(sport, limit=20)
    for gv in boards.values() if isinstance(boards, dict) else []:
        if not isinstance(gv, dict):
            continue
        game = gv.get("game") if isinstance(gv.get("game"), dict) else {}
        home, away = ui_guard.text(game.get("home_team")), ui_guard.text(game.get("away_team"))
        if not home or not away:
            continue
        g = bsim.engine.game_for(D, sport, home, away)
        if isinstance(g, dict) and g.get("id") is not None:
            rows = ui_guard.render_rows(gv.get("rows"))
            lines = bsim.engine.lines_from_rows(rows, home)
            out[g["id"]] = (lines if isinstance(lines, dict) else {}, rows)
    live = st.session_state.get(f"sim_live_{sport}")
    if isinstance(live, dict) and isinstance(live.get("lines"), dict):
        for gid, L in list(live["lines"].items())[:200]:
            if not isinstance(L, dict):
                continue
            old = out.get(gid, ({}, []))
            out[gid] = ({**old[0], **L}, old[1])
    return out


def pull_live_lines(sport, D):
    result = core.get(f"{BASE}/{SPORTS[sport][0]}/odds", apiKey=core.odds_key(), regions="us",
                      markets="h2h,spreads,totals", oddsFormat="american")
    data, left = [], None
    if isinstance(result, (list, tuple)) and len(result) >= 2:
        data, left = result[0], result[1]
    lines = {}
    for ev in ui_guard.dict_rows(data)[:200]:
        home, away = ui_guard.text(ev.get("home_team")), ui_guard.text(ev.get("away_team"))
        if not home or not away:
            continue
        g = bsim.engine.game_for(D if isinstance(D, dict) else {}, sport, home, away)
        if isinstance(g, dict) and g.get("id") is not None:
            made = bsim.engine.lines_from_odds(ev)
            lines[g["id"]] = made if isinstance(made, dict) else {}
    st.session_state[f"sim_live_{sport}"] = {"lines": lines, "at": datetime.now(LOCAL_TZ), "left": left}
    return len(lines)


def _game_label(g):
    g = g if isinstance(g, dict) else {}
    try:
        when = bsim.engine.start_of(g).astimezone(LOCAL_TZ).strftime("%a %-I:%M %p")
    except Exception:
        when = ui_guard.text(g.get("day"), 40)
    return (f"{ui_guard.text(g.get('away')) or 'Away'} @ "
            f"{ui_guard.text(g.get('home')) or 'Home'} · {when}")


def pc_(p):
    n = ui_guard.finite(p, None)
    return "—" if n is None else f"{ui_guard.clamp(n, 0, 1, 0) * 100:.0f}%"


def _am(p):
    n = ui_guard.finite(p, None)
    if n is None or not 0 < n < 1:
        return "—"
    a = ui_guard.finite(bsim.common.prob_to_am(n), None)
    if a is None:
        return "—"
    a = int(round(a))
    return f"+{a}" if a > 0 else str(a)


def sim_sig(sport, D):
    """Changes whenever new stats, a new pull or new live lines come in, so cached results rerun."""
    live = st.session_state.get(f"sim_live_{sport}")
    boards = boards_cached(sport, limit=20)
    pulls = tuple(sorted(
        (str(k), ui_guard.text(v.get("pulled"), 100)
         if isinstance(v, dict) else "")
        for k, v in boards.items())) if isinstance(boards, dict) else ()
    at = live.get("at") if isinstance(live, dict) else None
    at_text = at.isoformat() if isinstance(at, datetime) else ui_guard.text(at, 100) or None
    return (sport, (D or {}).get("loaded") if isinstance(D, dict) else None,
            pulls, at_text)


def sim_memo(name, sig, fn):
    """Small session LRU for expensive simulator outputs.

    Full-roster game results can contain 100k-run NumPy arrays. Keep only
    four recent results overall, and only one full per-game result across
    sports; switching leagues must not retain three full simulations.
    """
    cache = st.session_state.get("_sim_memo_cache")
    if not isinstance(cache, dict):
        cache = {}
    k = str(name)
    if k.startswith("sgplay_"):
        # A full game simulation is the largest entry. The user is only
        # viewing one game at a time, so discard the previous league/game.
        for old_key in list(cache):
            if old_key.startswith("sgplay_") and old_key != k:
                cache.pop(old_key, None)
    hit = cache.get(k)
    if isinstance(hit, (list, tuple)) and len(hit) >= 2 and hit[0] == sig:
        cache.pop(k, None)  # LRU touch
        cache[k] = hit
        st.session_state["_sim_memo_cache"] = cache
        return hit[1]
    v = fn()
    cache.pop(k, None)
    cache[k] = (sig, v)
    while len(cache) > 4:
        cache.pop(next(iter(cache)))
    st.session_state["_sim_memo_cache"] = cache
    # Remove the legacy per-name keys left by older app sessions.
    st.session_state.pop(f"memo_{name}", None)
    return v


def _fmt_moves(moves, as_list=False):
    out = []
    if not isinstance(moves, (list, tuple)):
        return ""
    for item in moves[:20]:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        name, changes = ui_guard.text(item[0], 100), item[2]
        if not name or not isinstance(changes, (list, tuple)):
            continue
        bits = []
        for change in changes[:10]:
            if not isinstance(change, (list, tuple)) or len(change) < 2:
                continue
            delta = ui_guard.finite(change[1], None)
            if delta is not None:
                bits.append(f"{delta:+.1f} {ui_guard.text(change[0], 60)}")
        if bits:
            out.append(f"{name} " + ", ".join(bits))
    return out if as_list else "; ".join(out)


def _bullets(items, intro=""):
    """A short list, one player per line: the sim notes ran as one long paragraph of
    semicolons on a phone."""
    items = [i for i in items if i]
    if not items:
        return ""
    return (f'<span>{intro}</span>' if intro else "") + '<ul class="sl">' + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


def _real(x):
    rs = ui_guard.dict_rows((x or {}).get("real"))[:20] \
        if isinstance(x, dict) else []
    bits = []
    for r in rs:
        without = ui_guard.finite(r.get("without"), None)
        with_ = ui_guard.finite(r.get("with"), None)
        if without is None or with_ is None:
            continue
        n_without = int(ui_guard.clamp(r.get("n_without"), 0, 10000, 0))
        bits.append(
            f'{ui_guard.text(r.get("name"))} {ui_guard.text(r.get("label"))} '
            f'{without:.1f} without vs {with_:.1f} with '
            f'({n_without} game{"s" if n_without != 1 else ""} without)')
    return _bullets(bits, "📒 This season, real games:")


def sim_splits(sport, D):
    st.caption("From this season's real box scores. With / without: how each teammate did in games a player "
               "played vs games he missed (only games where both were on the team). Plays well together: whose "
               "numbers rise and fall with his, for combos and Flex entries.")
    D = D if isinstance(D, dict) else {}
    L = D.get("logs") if isinstance(D.get("logs"), dict) else None
    if not L:
        st.info("Game logs didn't load. Try again in a few minutes.")
        return
    slate = bsim.engine.slate(sport, D)
    games = ui_guard.dict_rows(slate) or ui_guard.dict_rows(D.get("games"))
    games = [g for g in games if g.get("id") is not None
             and ui_guard.text(g.get("away")) and ui_guard.text(g.get("home"))]
    games = list({str(g["id"]): g for g in games}.values())[:200]
    if not games:
        st.info("No upcoming games.")
        return
    game_ids = [g["id"] for g in games]
    by_id = {g["id"]: g for g in games}
    ui_guard.repair_choice_state(st.session_state, f"sp_g_{sport}",
                                 game_ids, game_ids[0])
    gid = st.selectbox("Game", game_ids, key=f"sp_g_{sport}",
                       format_func=lambda i: _game_label(by_id.get(i)))
    g = by_id[gid]
    teams = list(dict.fromkeys([g["away"], g["home"]]))
    ui_guard.repair_choice_state(st.session_state, f"sp_t_{sport}_{gid}",
                                 teams, teams[0])
    team = st.radio("Team", teams, horizontal=True, key=f"sp_t_{sport}_{gid}")
    players_by_team = D.get("players") if isinstance(D.get("players"), dict) else {}
    tonight = {}
    for p in ui_guard.dict_rows(players_by_team.get(team))[:100]:
        out_ = bsim.nfl.OUT(p.get("st")) if sport == "NFL" else p.get("out")
        q = p.get("st") == "Questionable" if sport == "NFL" else p.get("q")
        if (out_ or q) and ui_guard.text(p.get("n")):
            tonight[bsim.common.norm(p["n"])] = "out tonight" if out_ else "questionable"
    names = L.get("names") if isinstance(L.get("names"), dict) else {}
    keyp_raw = bsim.splits.key_players(sport, L, team, 16)
    keyp = []
    if isinstance(keyp_raw, (list, tuple)):
        for pid0 in keyp_raw:
            if pid0 in names and ui_guard.text(names.get(pid0)) and pid0 not in keyp:
                keyp.append(pid0)
    keyp = keyp[:50]
    def nm(pid):
        name = ui_guard.text(names.get(pid), 100)
        note = tonight.get(bsim.common.norm(name))
        return name + (f" ({note})" if note else "")
    keyp.sort(key=lambda pid: bsim.common.norm(names[pid]) not in tonight)
    if not keyp:
        st.info("No game logs for this team yet.")
        return
    ui_guard.repair_choice_state(
        st.session_state, f"sp_p_{sport}_{gid}_{team}", keyp, keyp[0])
    pid = st.selectbox("Player", keyp, format_func=nm, key=f"sp_p_{sport}_{gid}_{team}")
    who = ui_guard.text(names.get(pid), 100)
    st.markdown(f"**With / without {who}**")
    ww = [r for r in ui_guard.dict_rows(
        bsim.splits.with_without(sport, L, team, pid))
        if all(ui_guard.finite(r.get(k), None) is not None
               for k in ("with", "without", "diff"))]
    if not ww:
        st.caption(f"{who} hasn't missed enough games this season (or played enough) to compare.")
    else:
        df = _pd().DataFrame([{"Teammate": ui_guard.text(r.get("name")),
                            "Stat": ui_guard.text(r.get("label")),
                            "With him": round(ui_guard.clamp(r["with"], -10000, 10000, 0), 1),
                            "Without him": round(ui_guard.clamp(r["without"], -10000, 10000, 0), 1),
                            "Change": round(ui_guard.clamp(r["diff"], -10000, 10000, 0), 1),
                            "Games (with / without)": (
                                f'{int(ui_guard.clamp(r.get("n_with"), 0, 10000, 0))} / '
                                f'{int(ui_guard.clamp(r.get("n_without"), 0, 10000, 0))}')}
                           for r in ww[:14]])
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption("A handful of games swings a lot: treat 2–4 games without him as a hint, 5+ as a pattern. "
                   "The sim's version (Injuries & matchups tab) accounts for tonight's matchup too.")
    mains_raw = bsim.splits.main_stats(sport, L, pid, team)
    mains = [k for k in mains_raw if isinstance(k, str)
             and k not in ("min", "toi")] \
        if isinstance(mains_raw, (list, tuple)) else []
    mains = list(dict.fromkeys(mains))[:20]
    if not mains:
        st.caption("No teammate-link stats for this player yet.")
        return
    stats_map = bsim.splits.STATS if isinstance(
        getattr(bsim.splits, "STATS", None), dict) else {}
    try:
        lab = dict(stats_map.get(sport) or [])
    except Exception:
        lab = {}
    ui_guard.repair_choice_state(
        st.session_state, f"sp_k_{sport}_{gid}_{pid}", mains, mains[0])
    k = st.radio(f"Plays well together: {who}'s", mains,
                 format_func=lambda x: ui_guard.text(lab.get(x), 80) or x,
                 horizontal=True, key=f"sp_k_{sport}_{gid}_{pid}")
    together = bsim.splits.together(sport, L, team, pid, k)
    tg = together[1] if isinstance(together, (list, tuple)) \
        and len(together) > 1 else []
    tg = [r for r in ui_guard.dict_rows(tg)
          if all(ui_guard.finite(r.get(x), None) is not None
                 for x in ("hi", "lo", "r"))]
    if not tg:
        st.caption("Not enough games together yet.")
        return
    rows_ = []
    for r in tg[:12]:
        corr = ui_guard.clamp(r["r"], -1, 1, 0)
        rows_.append({"Teammate": ui_guard.text(r.get("name")),
                      "Stat": ui_guard.text(r.get("label")),
                      f"When {who.split(' ')[-1]} is above his avg": round(ui_guard.clamp(r["hi"], -10000, 10000, 0), 1),
                      "When he's below": round(ui_guard.clamp(r["lo"], -10000, 10000, 0), 1),
                      "Link": ("▲ " if corr > 0 else "▼ ") + ui_guard.text(bsim.splits.strength(corr), 40),
                      "Games": int(ui_guard.clamp(r.get("n"), 0, 10000, 0))})
    st.dataframe(_pd().DataFrame(rows_), hide_index=True, width="stretch")
    st.caption("▲ = they tend to hit together: pairing both Overs (or both Unders) in a combo or Flex entry is "
               "more likely than the separate chances suggest, and riskier if one misses. ▼ = when one is up the "
               "other tends to be down: don't stack both Overs. Strong ≥ 0.5 correlation, moderate ≥ 0.3.")


def sim_team_research(sport, D):
    """Team-level form and venue research from the same verified game log as the sim."""
    D = D if isinstance(D, dict) else {}
    teams = D.get("teams") if isinstance(D.get("teams"), dict) else {}
    log = D.get("log") if isinstance(D.get("log"), (list, tuple)) else []
    names = sorted(str(t) for t in teams if str(t).strip())
    if not names or not log:
        st.info("Team research needs the season's completed game logs. Try again after the stats refresh.")
        return
    ui_guard.repair_choice_state(st.session_state, f"tr_team_{sport}", names, names[0])
    team = st.selectbox("Team", names, key=f"tr_team_{sport}")
    if team not in names:
        team = names[0]

    # Logs are one row per completed game: (date, home, away, home score, away score).
    played = []
    for raw in log:
        if not isinstance(raw, (list, tuple)) or len(raw) < 5:
            continue
        day, home, away, hs, aws = raw[:5]
        if team == home:
            opponent, pf, pa, venue = str(away), ui_guard.finite(hs, None), ui_guard.finite(aws, None), "Home"
        elif team == away:
            opponent, pf, pa, venue = str(home), ui_guard.finite(aws, None), ui_guard.finite(hs, None), "Away"
        else:
            continue
        if pf is None or pa is None:
            continue
        played.append({"date": str(day), "opponent": opponent, "venue": venue,
                       "pf": float(pf), "pa": float(pa),
                       "result": "W" if pf > pa else "L" if pf < pa else "T"})
    played.sort(key=lambda x: x["date"])
    if not played:
        st.info("No completed games found for this team.")
        return

    def summary(xs):
        n = len(xs)
        if not n:
            return {"n": 0, "record": "—", "pf": None, "pa": None, "margin": None}
        w = sum(x["result"] == "W" for x in xs)
        l = sum(x["result"] == "L" for x in xs)
        t = n - w - l
        return {"n": n, "record": f"{w}-{l}" + (f"-{t}" if t else ""),
                "pf": sum(x["pf"] for x in xs) / n,
                "pa": sum(x["pa"] for x in xs) / n,
                "margin": sum(x["pf"] - x["pa"] for x in xs) / n}

    recent5, recent10 = summary(played[-5:]), summary(played[-10:])
    season = summary(played)
    home = summary([x for x in played if x["venue"] == "Home"])
    away = summary([x for x in played if x["venue"] == "Away"])
    st.caption(f"{sport} · {len(played)} completed games · through {played[-1]['date']}")
    cols = st.columns(4)
    for col, title_, item in ((cols[0], "Season", season), (cols[1], "Last 10", recent10),
                              (cols[2], "Last 5", recent5), (cols[3], "Home / away", None)):
        if item is None:
            col.metric(title_, f"{home['record']} / {away['record']}")
            col.caption(f"Home {home['pf']:.1f} PF · {home['pa']:.1f} PA" if home["n"] else "No home sample")
            col.caption(f"Away {away['pf']:.1f} PF · {away['pa']:.1f} PA" if away["n"] else "No away sample")
        else:
            col.metric(title_, item["record"])
            col.caption(f"{item['pf']:.1f} scored · {item['pa']:.1f} allowed" if item["n"] else "No sample")
            if item["margin"] is not None:
                col.caption(f"Average margin {item['margin']:+.1f}")

    slate = ui_guard.dict_rows(bsim.engine.slate(sport, D))
    next_game = next((g for g in slate if team in (g.get("home"), g.get("away"))), None)
    if next_game:
        home_name, away_name = str(next_game.get("home") or ""), str(next_game.get("away") or "")
        opponent = away_name if team == home_name else home_name
        st.markdown(f"**Next matchup:** {opponent} · {'Home' if team == home_name else 'Away'}")
        try:
            factors = bsim.matchup.factors(D, sport, home_name, away_name)
        except Exception:
            factors = {}
        notes = factors.get("notes") if isinstance(factors, dict) else None
        if isinstance(notes, (list, tuple)) and notes:
            st.markdown("**Venue and head-to-head context**")
            for note in notes[:4]:
                st.markdown(f"- {ui_guard.text(note, 500)}")
        else:
            st.caption("Not enough completed matchup history to calculate a venue adjustment.")
    else:
        st.caption("No upcoming game for this team in the current slate.")

    st.markdown("**Recent results**")
    recent = list(reversed(played[-10:]))
    rows = []
    for x in recent:
        rows.append({"Date": x["date"], "Opponent": f"{'vs' if x['venue'] == 'Home' else '@'} {x['opponent']}",
                     "Venue": x["venue"], "Result": x["result"],
                     "Score": f"{x['pf']:.0f}–{x['pa']:.0f}",
                     "Margin": f"{x['pf'] - x['pa']:+.1f}"})
    st.dataframe(_pd().DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Team form is descriptive, not a guarantee. Venue and head-to-head adjustments are shrunk toward neutral when samples are small.")


def sim_report(sport, D):
    st.caption("Built from the simulator for every game on the slate, no credits used. Injuries: each game is "
               "simulated with tonight's lineup and again with the missing player back, so you see who picks up "
               "his share. Questionable: what changes if he sits. Matchups: what each defense gives up.")
    lines = sim_lines(sport, D)

    D = D if isinstance(D, dict) else {}
    def build():
        out = []
        slate = ui_guard.dict_rows(bsim.engine.slate(sport, D))
        for g in slate[:ui_guard.MAX_SIM_GAMES]:
            if g.get("id") is None:
                continue
            L, rows = lines.get(g["id"], ({}, []))
            try:
                made = bsim.report.game_report(sport, D, g, L, rows)
            except Exception:
                continue
            if isinstance(made, dict):
                out.append(made)
        return out
    with st.spinner("Simulating every game with and without the injured players…"):
        reps_raw = sim_memo(f"rep_{sport}", sim_sig(sport, D), build)
    reps = ui_guard.dict_rows(reps_raw)
    if not reps:
        st.info("No upcoming games to report on.")
        return
    if len(reps) > ui_guard.MAX_SIM_GAMES:
        st.caption(f"Showing {ui_guard.MAX_SIM_GAMES} of {len(reps)} games.")
        reps = reps[:ui_guard.MAX_SIM_GAMES]
    unit = "goals" if sport == "NHL" else "pts"
    big = 1.0 if sport == "NBA" else 0.3 if sport == "NHL" else 0.8
    for r in reps:
        g = r.get("g") if isinstance(r.get("g"), dict) else {}
        parts = []
        tl = r.get("tl") if isinstance(r.get("tl"), dict) else None
        if tl and ui_guard.finite(tl.get("tot"), None) is not None:
            tot_line = ui_guard.clamp(tl["tot"], -10000, 10000, 0)
            lean = (f' <span class="pill p-ev">Lean {ui_guard.text(tl.get("side"))} {tot_line:g}</span>'
                    if tl.get("lean") else "")
            parts.append(f'<div class="leg"><div>Total <b>{tot_line:g}</b> · sim {ui_guard.clamp(tl.get("proj"), -10000, 10000, 0):.1f} · Over '
                         f'{pc_(tl.get("pO"))} vs books {pc_(tl.get("fairO"))}{lean}</div></div>')
        for x in ui_guard.dict_rows(r.get("inj"))[:20]:
            total = ui_guard.clamp(x.get("total"), -10000, 10000, 0)
            tot = (f' · game total {total:+.1f} {unit}' if abs(total) >= big else "")
            mv = _fmt_moves(x.get("moves"), as_list=True)
            mv = (_bullets(mv, "Picks up the slack:") if mv else
                  "<span>Picks up the slack: his minutes spread thin across the lineup (no one moves much)</span>")
            parts.append(f'<div class="leg"><div>🚑 <b>{ui_guard.text(x.get("name"))}</b> ({ui_guard.text(x.get("team"))}, {ui_guard.text(x.get("status"))}){tot}<br>'
                         f'{mv}{_real(x)}</div></div>')
        for x in ui_guard.dict_rows(r.get("q"))[:20]:
            total = ui_guard.clamp(x.get("total"), -10000, 10000, 0)
            tot = (f' · game total {total:+.1f} {unit}' if abs(total) >= big else "")
            mv = _bullets(_fmt_moves(x.get("moves"), as_list=True)) or "<span>small effect either way</span>"
            parts.append(f'<div class="leg"><div>❓ <b>{ui_guard.text(x.get("name"))}</b> ({ui_guard.text(x.get("team"))}, {ui_guard.text(x.get("status"))}): if he sits{tot}<br>'
                         f'{mv}{_real(x)}</div></div>')
        match_raw = r.get("match")
        match = ([ui_guard.text(x, 500) for x in match_raw
                  if ui_guard.text(x, 500)][:6]
                 if isinstance(match_raw, (list, tuple)) else [])
        if match:
            parts.append('<div class="leg"><div>🆚 <b>Matchups</b><br><span>' + "<br>".join(match)
                         + "</span></div></div>")
        props = ui_guard.dict_rows(r.get("props"))[:30]
        if props:
            rows_ = "".join(
                f'<br><span>{"🔺" if ui_guard.clamp(p.get("diff"), -1, 1, 0) > 0 else "🔻"} {ui_guard.text(p.get("name"))} {ui_guard.text(p.get("bet"))}: lean <b style="color:#F2EFE6">'
                f'{ui_guard.text(p.get("side"))}</b> · sim {pc_(p.get("sim"))} vs books {pc_(p.get("books"))}'
                f'{" · " + ui_guard.text(p.get("why"), 300) if ui_guard.text(p.get("why"), 300) else ""}</span>'
                for p in props)
            parts.append(f'<div class="leg"><div>🎯 <b>Props where the sim and books disagree</b>{rows_}</div></div>')
        elif not r.get("has_board"):
            parts.append('<div class="leg"><div><span>Props compare once the game is pulled.</span></div></div>')
        proj = r.get("proj")
        a_ = ui_guard.clamp(proj[0], -10000, 10000, 0) \
            if isinstance(proj, (list, tuple)) and len(proj) > 0 else 0
        h_ = ui_guard.clamp(proj[1], -10000, 10000, 0) \
            if isinstance(proj, (list, tuple)) and len(proj) > 1 else 0
        label_parts = _game_label(g).split(" · ")
        when = label_parts[1] if len(label_parts) > 1 else ""
        st.markdown(H(f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>{ui_guard.text(g.get("away"))} {a_:.1f} @ {ui_guard.text(g.get("home"))} '
                      f'{h_:.1f}</b> <span style="color:#8A9BB0">{when} · {ui_guard.text(g.get("home"))} '
                      f'{pc_(prop_slider.win_chances(r.get("ph"), r.get("pa"))[0] if r.get("pa") is not None else r.get("ph"))} to win</span></div>{"".join(parts)}</div>'), unsafe_allow_html=True)


def sim_flex(sport, D):
    st.caption("Every Underdog Higher/Lower line the simulator covers, called Higher or Lower. Each chance is the "
               "calibrated sim blended with the market (sportsbooks from your saved pulls, plus Kalshi). "
               "With no market to check against, a pick has to clear a higher bar.")
    D = D if isinstance(D, dict) else {}
    ui_guard.repair_choice_state(st.session_state, "fx_n", [6, 5], 6)
    ui_guard.repair_slider_state(st.session_state, "fx_hl", 52, 70, 58,
                                 1, integer=True)
    ui_guard.repair_slider_state(st.session_state, "fx_mw", 0, 90, 60,
                                 10, integer=True)
    c1, c2, c3 = st.columns(3)
    n_pick = c1.radio("Entry", [6, 5], format_func=lambda n: f"{n}-pick Flex", horizontal=True, key="fx_n")
    if n_pick not in (5, 6):
        n_pick = 6
    hl = c2.slider("Pick only if it hits at least (%)", 52, 70, 58, key="fx_hl") / 100
    mw = c3.slider("Lean on the market (%)", 0, 90, 60, 10, key="fx_mw",
                   help="How far each chance moves toward the sportsbooks / Kalshi when they have the line") / 100
    need = bsim.dfs.flex_need(n_pick, bsim.dfs.PAY[n_pick])
    st.caption(f"A {n_pick}-pick Flex breaks even at {need:.1%} per pick (payouts {bsim.dfs.PAY[n_pick][0]}× / "
               f"{bsim.dfs.PAY[n_pick][1]}× / {bsim.dfs.PAY[n_pick][2]}×).")
    key = f"fx_res_{sport}"
    go = st.button("🔄 Rescan Underdog" if st.session_state.get(key) else "Find Flex picks", type="primary",
                   width="stretch", key=f"fx_go_{sport}")
    auto = f"fx_auto_{sport}" not in st.session_state
    if go or auto:
        st.session_state[f"fx_auto_{sport}"] = True
        with st.status("Pulling Underdog and Kalshi lines…", expanded=False) as box:
            ud_raw = ud_lines(sport)
            ud = ud_raw if isinstance(ud_raw, dict) else {}
            ks_result = kalshi_props(sport)
            ks, kerr = [], None
            if isinstance(ks_result, (list, tuple)) and len(ks_result) >= 2:
                ks = ks_result[0] if isinstance(ks_result[0], (list, tuple, dict)) else []
                kerr = ui_guard.text(ks_result[1], 300) or None
            ud_n = int(ui_guard.clamp(ud.get("n"), 0, 100000, 0))
            if not ud_n:
                box.update(label=f"No Underdog lines: {ui_guard.text(ud.get('err'), 300) or 'none for these stats'}", state="error")
                st.session_state.pop(key, None)
                return
            bar = st.progress(0.0)
            def prog(i, n, g):
                g = g if isinstance(g, dict) else {}
                bar.progress(ui_guard.clamp((i + 1) / max(n, 1), 0, 1, 0),
                             f"Simulating {ui_guard.text(g.get('away'))} @ {ui_guard.text(g.get('home'))}")
            scan = bsim.flex.scan(
                sport, D,
                ud.get("byKey") if isinstance(ud.get("byKey"), dict) else {},
                ks, sim_lines(sport, D), n_pick, hl=hl, mw=mw, progress=prog)
            found, ent, ev, n_g = [], [], None, 0
            if isinstance(scan, (list, tuple)) and len(scan) >= 4:
                found, ent, ev, n_g = scan[0], scan[1], scan[2], scan[3]
            found = ui_guard.dict_rows(found)[:ui_guard.MAX_FLEX_ROWS]
            ent = ui_guard.dict_rows(ent)[:12]
            n_g = int(ui_guard.clamp(n_g, 0, 10000, 0))
            st.session_state[key] = {"found": found, "ent": ent, "ev": ev, "n_g": n_g, "n": n_pick, "ud": ud_n,
                                     "ks": len(ks), "kerr": kerr, "at": datetime.now(LOCAL_TZ)}
            box.update(label=f"Underdog: {ud_n} lines · Kalshi: {kerr or str(len(ks)) + ' prices'} · "
                             f"{n_g} games simulated", state="complete")
    res_raw = st.session_state.get(key)
    if not isinstance(res_raw, dict):
        return
    res = dict(res_raw)
    found = ui_guard.dict_rows(res.get("found"))[:ui_guard.MAX_FLEX_ROWS]
    ent = ui_guard.dict_rows(res.get("ent"))[:12]
    res["found"], res["ent"] = found, ent
    res["n"] = res.get("n") if res.get("n") in (5, 6) else n_pick
    if not found:
        st.info("No Underdog line clears the bar right now. That's normal: lines are usually close to fair.")
        return

    def _flex_ok(x):
        if not isinstance(x, dict):
            return False
        c = x.get("c") if isinstance(x.get("c"), dict) else {}
        u = x.get("u") if isinstance(x.get("u"), dict) else {}
        player = x.get("p") if isinstance(x.get("p"), dict) else {}
        game = x.get("g") if isinstance(x.get("g"), dict) else {}
        labels = bsim.dfs.LABEL if isinstance(
            getattr(bsim.dfs, "LABEL", None), dict) else {}
        return bool(ui_guard.text(player.get("n"))
                    and ui_guard.finite(u.get("line"), None) is not None
                    and ui_guard.finite(c.get("p"), None) is not None
                    and x.get("k") in labels
                    and game.get("id") is not None)
    found = [x for x in found if _flex_ok(x)]
    ent = [x for x in ent if _flex_ok(x)]
    res["found"], res["ent"] = found, ent
    if not found:
        st.info("No Underdog line clears the bar right now. That's normal: lines are usually close to fair.")
        return
    def row(x, i=None):
        c = x["c"]
        side = "▲ Higher" if c.get("side") == "higher" else "▼ Lower"
        mk = (f"market {pc_(c.get('k'))}"
              if ui_guard.finite(c.get("k"), None) is not None else "sim only")
        warn = []
        if x.get("q"):
            warn.append(f"{ui_guard.text(x.get('inj'), 100) or 'Questionable'}: check before the game")
        for field, label in (("neg", "works against"),
                             ("pos", "tends to hit or miss with")):
            values = x.get(field)
            if isinstance(values, (list, tuple)):
                names = [ui_guard.text(v, 60) for v in values
                         if ui_guard.text(v, 60)]
                if names:
                    warn.append(label + " " + ", ".join(dict.fromkeys(names))[:60])
        tier = ui_guard.text(c.get("tier"), 40) or "Lean"
        tier_col = {"Strong": "p-ev", "Lean": "p-pr",
                    "Check news": "p-warn"}.get(tier, "p-pr")
        w = f'<div style="color:#FFB020;font-size:.8rem">⚠ {" · ".join(warn)}</div>' if warn else ""
        line = ui_guard.clamp(x["u"].get("line"), -10000, 10000, 0)
        median = ui_guard.clamp(x.get("med"), -10000, 10000, 0)
        return (f'<div class="leg"><div><b>{"" if i is None else f"{i}. "}{ui_guard.text(x["p"].get("n"))}</b> {side} {line:g} '
                f'{ui_guard.text(bsim.dfs.LABEL.get(x.get("k")))}<br><span>{ui_guard.text(x["g"].get("away"))} @ {ui_guard.text(x["g"].get("home"))} · {pc_(c.get("p"))} to hit · '
                f'{mk} · sim median {median:g}</span>{w}</div><div><span class="pill {tier_col}">{tier}</span>'
                f'</div></div>')
    n = res["n"]

    def as_leg(x):
        """An Underdog Flex pick as a parlay leg."""
        name = ui_guard.text(x["p"].get("n"), 120)
        line = ui_guard.clamp(x["u"].get("line"), -10000, 10000, 0)
        lab = ui_guard.text(bsim.dfs.LABEL.get(x.get("k")), 80) or "Bet"
        hi = x["c"].get("side") == "higher"
        prob = round(ui_guard.clamp(x["c"].get("p"), 0, 1, 0) * 100, 1)
        return {"sport": sport, "event_id": f"ud-{x['g']['id']}",
                "game": f"{ui_guard.text(x['g'].get('away'))} @ {ui_guard.text(x['g'].get('home'))}",
                "time": "", "market": lab, "selection": name,
                "player/team": name, "side": "Over" if hi else "Under",
                "point": line,
                "pick": f"{'Higher' if hi else 'Lower'} {line:g}",
                "prob": prob, "prices": {}, "best odds": "Underdog",
                "book": "Underdog", "src": "Underdog", "head": "",
                "alerts": (ui_guard.text(x.get("inj"), 100) or "Questionable")
                          if x.get("q") else "",
                "lean": ui_guard.text(x["c"].get("tier"), 40),
                "sim": {"prob": prob,
                        "median": ui_guard.clamp(x.get("med"), -10000, 10000, 0),
                        "runs": int(ui_guard.clamp(
                            getattr(bsim.common, "GAME_RUNS", 0), 0, 1000000, 0))}}

    def add_all(xs):
        legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
        added = 0
        for x in xs if isinstance(xs, (list, tuple)) else []:
            if not _flex_ok(x) or len(legs) >= ui_guard.MAX_PARLAY_LEGS:
                continue
            leg = ui_guard.render_row(as_leg(x))
            if leg and pk(leg) not in legs:
                legs[pk(leg)] = leg
                added += 1
        st.session_state["parlay"] = legs
        st.toast(f"Sent {added} picks to the Parlay tab")
    ev_raw = res.get("ev") if isinstance(res.get("ev"), dict) else None
    if len(ent) == n and ev_raw:
        ev = {"ev": ui_guard.clamp(ev_raw.get("ev"), -100, 100, 0),
              "all": ui_guard.clamp(ev_raw.get("all"), 0, 1, 0)}
        st.markdown(H(f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>Suggested {n}-pick entry</b></div>'
                      + "".join(row(x, i + 1) for i, x in enumerate(ent))
                      + f'<div style="margin-top:8px">Estimated return <b style="color:#F2EFE6">${ev["ev"]:.2f} per $1</b> '
                        f'(above $1.00 is a long-run profit if these chances are right) · all {n} hit {pc_(ev["all"])}. '
                        f'At most 2 per game; skips picks that work against each other.</div></div>'),
                    unsafe_allow_html=True)
        st.button(f"🎲 Send all {n} to Parlay", type="primary", width="stretch", key=f"fx_add_{sport}",
                  on_click=add_all, args=(ent,))
    else:
        st.markdown(H('<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>Best picks</b></div>'
                      + "".join(row(x, i + 1) for i, x in enumerate(ent))
                      + f'<div style="margin-top:8px">Only {len(ent)} pick{"" if len(ent) == 1 else "s"} clear the bar '
                        f'without conflicts, short of a {n}-pick entry. Waiting for more lines beats forcing weak picks in.'
                        f'</div></div>'), unsafe_allow_html=True)
    rest = [x for x in found if x not in ent][:15]
    if rest:
        st.markdown(H('<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>Other highlighted picks</b></div>'
                      + "".join(row(x) for x in rest) + "</div>"), unsafe_allow_html=True)
    scanned = res.get("at")
    scanned_text = (scanned.strftime("%-I:%M %p")
                    if isinstance(scanned, datetime)
                    else ui_guard.text(scanned, 60) or "earlier")
    st.caption(f"Scanned {scanned_text}. Strong = the market agrees; Check news = the market strongly "
               "disagrees, which usually means news the stats don't know yet.")


def sim_totals(sport, D):
    st.caption("Every game simulated. Backtested on 2022–25 closing lines: the sim showed no moneyline edge, so "
               "moneylines are information only. A total is a Lean (never Strong) when the sim gives one side "
               "4+ points more chance than the books.")
    D = D if isinstance(D, dict) else {}
    live_raw = st.session_state.get(f"sim_live_{sport}")
    live = live_raw if isinstance(live_raw, dict) else None
    a, b = button_row(f"tl_{sport}")
    if a.button("Pull live lines (about 3 credits)", width="stretch", key=f"tl_pull_{sport}"):
        try:
            k = pull_live_lines(sport, D)
            st.toast(f"Lines for {k} games")
        except Exception as e:
            st.error(f"Couldn't pull lines: {redact(e)}")
    if b.button("🔄 Re-run every game", width="stretch", key=f"tl_run_{sport}"):
        st.session_state.pop(f"memo_tl_{sport}", None)
    if live:
        at = live.get("at")
        at_text = (at.strftime("%-I:%M %p") if isinstance(at, datetime)
                   else ui_guard.text(at, 60) or "earlier")
        left_n = ui_guard.finite(live.get("left"), None)
        st.caption(f"Live lines from {at_text}" +
                   (f" · {int(left_n):,} credits left"
                    if left_n is not None else ""))
    def build():
        lines = sim_lines(sport, D)
        res = []
        slate = ui_guard.dict_rows(bsim.engine.slate(sport, D))
        for g in slate[:ui_guard.MAX_SIM_GAMES]:
            if g.get("id") is None:
                continue
            L = lines.get(g["id"], ({}, []))[0]
            try:
                R = bsim.engine.run(sport, D, g, L, n=bsim.common.GAME_RUNS)
            except Exception:
                continue
            if not isinstance(R, dict):
                continue
            sides = R.get("sides") if isinstance(R.get("sides"), (list, tuple)) else []
            def _mean(values):
                try:
                    return ui_guard.clamp(ui_guard.arr_mean(values), -10000, 10000, 0)
                except Exception:
                    return 0.0
            hs = _mean(sides[0].get("score")) if len(sides) > 0 and isinstance(sides[0], dict) else 0
            as_ = _mean(sides[1].get("score")) if len(sides) > 1 and isinstance(sides[1], dict) else 0
            tl = bsim.engine.total_lean(R)
            res.append({"g": g, "L": L if isinstance(L, dict) else {},
                        **dict(zip(("ph", "pa"), prop_slider.win_chances(R.get("ph"), R.get("pa")))),
                        "tl": tl if isinstance(tl, dict) else None,
                        "proj": _mean(R.get("total")), "hs": hs, "as": as_})
        return res
    with st.spinner("Simulating every game…"):
        res_raw = sim_memo(f"tl_{sport}", sim_sig(sport, D), build)
    res = [r for r in ui_guard.dict_rows(res_raw)
           if isinstance(r.get("g"), dict)]
    if len(res) > ui_guard.MAX_SIM_GAMES:
        st.caption(f"Showing {ui_guard.MAX_SIM_GAMES} of {len(res)} games.")
        res = res[:ui_guard.MAX_SIM_GAMES]
    if not res:
        if not live and sport != "NFL":
            st.caption("Without lines the sim still projects every game; pull live lines (or open games on the "
                       "Tonight tab) to compare with the books.")
        return

    def card(r):
        g = r["g"]
        L = r.get("L") if isinstance(r.get("L"), dict) else {}
        tl = r.get("tl") if isinstance(r.get("tl"), dict) else None
        unit = "goals" if sport == "NHL" else "points"
        if tl and ui_guard.finite(tl.get("tot"), None) is not None:
            tot_line = ui_guard.clamp(tl["tot"], -10000, 10000, 0)
            edge = ui_guard.clamp(tl.get("edge"), -1, 1, 0)
            lean = (f'<span class="pill p-ev">Lean {ui_guard.text(tl.get("side"))} {tot_line:g}</span> sim gives it '
                    f'{abs(edge) * 100:.1f} points more chance' if tl.get("lean") else '<span class="pill p-pr">Pass</span>')
            p_over = ui_guard.clamp(tl.get("pO"), 0, 1, 0)
            tot = (f'<div class="leg"><div>Total <b>{tot_line:g}</b> · sim projects <b>{ui_guard.clamp(tl.get("proj"), -10000, 10000, 0):.1f}</b><br>'
                   f'<span>Over {pc_(p_over)} · Under {pc_(1 - p_over)} · books\' no-vig Over {pc_(tl.get("fairO"))}</span>'
                   f'</div><div style="text-align:right">{lean}</div></div>')
        else:
            tot = f'<div class="leg"><div>Sim projects <b>{ui_guard.clamp(r.get("proj"), -10000, 10000, 0):.1f}</b> total {unit}. No line to compare yet.</div></div>'
        def bk(am):
            odds = ui_guard.clean_leg({"odds": am})["odds"]
            return f" · book {fmt_odds(odds)}" if odds else ""
        ml = (f'<div class="leg"><div><b>{ui_guard.text(g.get("away"))} {pc_(r.get("pa"))}</b><br><span>fair {_am(r.get("pa"))}{bk(L.get("aml"))}</span></div>'
              f'<div style="text-align:right"><b>{ui_guard.text(g.get("home"))} {pc_(r.get("ph"))}</b><br><span>fair {_am(r.get("ph"))}{bk(L.get("hml"))}'
              f'</span></div></div>')
        label_parts = _game_label(g).split(" · ")
        when = label_parts[1] if len(label_parts) > 1 else ""
        return (f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>{ui_guard.text(g.get("away"))} {ui_guard.clamp(r.get("as"), -10000, 10000, 0):.1f} @ {ui_guard.text(g.get("home"))} '
                f'{ui_guard.clamp(r.get("hs"), -10000, 10000, 0):.1f}</b> <span style="color:#8A9BB0">{when}</span></div>{tot}'
                f'<div style="margin-top:6px">Moneyline (info only)</div>{ml}</div>')
    leans = sorted(
        [r for r in res if isinstance(r.get("tl"), dict) and r["tl"].get("lean")],
        key=lambda r: -abs(ui_guard.clamp(r["tl"].get("edge"), -1, 1, 0)))
    others = [r for r in res if r not in leans]
    if leans:
        st.markdown("**Totals with a lean**")
        st.markdown(H("".join(card(r) for r in leans)), unsafe_allow_html=True)
    else:
        st.caption("No total clears the 4-point lean right now.")
    st.markdown("**All other games**")
    st.markdown(H("".join(card(r) for r in others)), unsafe_allow_html=True)
    st.caption("Keep any total Lean small and track it: in the backtest totals swung from 44% to 64% by season.")


def _player_stat_bundles(played):
    """Compact histograms of the slider stats from one sim result."""
    out = {}
    try:
        people = bsim.engine.players(played)
    except Exception:
        return out
    for item in people or []:
        if not (isinstance(item, (list, tuple)) and len(item) >= 4 and isinstance(item[2], dict)):
            continue
        name = ui_guard.text(item[2].get("n"), 120)
        stats = item[3] if isinstance(item[3], dict) else None
        if not name or not isinstance(stats, dict):
            continue
        bag = prop_slider.bundle_from_stats(stats)
        if bag:
            out[bsim.common.norm(name)] = {"name": name, "stats": bag}
    return out


def _render_game_line_slider(bundles, rows, gid, sport):
    """Slider over a player's props, using the trials already in this game's sim."""
    stats_here = prop_slider.stats_for(sport)
    if not stats_here or not isinstance(bundles, dict) or not bundles:
        return
    props = [r for r in rows or [] if isinstance(r, dict) and not r.get("alt")
             and prop_slider.stat_id_for_market(r.get("market"))]
    booked = {bsim.common.norm(ui_guard.text(r.get("selection"))) for r in props}
    names = [bundles[k]["name"] for k in sorted(bundles, key=lambda k: bundles[k]["name"].lower())
             if k in booked or any(not prop_slider.is_extra(s) for s in bundles[k].get("stats") or {})]
    if not names:
        return
    st.markdown("**Move the line**")
    st.caption("Any player, any prop on tonight's board. The hit rate is how often the simulated "
               "games cleared that number, adjusted for past results.")
    safe = re.sub(r"[^A-Za-z0-9_]+", "", str(gid))[:24] or "g"
    who_key = f"sg_line_who_{safe}"
    ui_guard.repair_choice_state(st.session_state, who_key, names, names[0])
    who = st.selectbox("Player", names, key=who_key)
    if who not in names:
        who = names[0]
    norm = bsim.common.norm(who)
    stats = (bundles.get(norm) or {}).get("stats") or {}
    books = {}
    for row in props:
        if bsim.common.norm(ui_guard.text(row.get("selection"))) != norm:
            continue
        sid = prop_slider.stat_id_for_market(row.get("market"))
        point = _slider_point(row)
        if sid and point is not None and sid not in books:
            books[sid] = point

    def dist_for(stat_id, stats=stats):
        packed = stats.get(stat_id)
        return packed if isinstance(packed, dict) else {"kind": "none"}

    def book_for(stat_id, books=books):
        return books.get(stat_id)

    _prop_line_slider(dist_for, book_for, f"sgl{safe}", sport=sport, who=norm)


def sim_game(sport, D):
    from datetime import datetime as _dt, timezone as _tz
    D = D if isinstance(D, dict) else {}
    games = []
    for g in ui_guard.dict_rows(D.get("games")):
        if g.get("id") is None or not ui_guard.text(g.get("away")) \
                or not ui_guard.text(g.get("home")):
            continue
        try:
            if bsim.engine.start_of(g) > _dt.now(_tz.utc):
                games.append(g)
        except Exception:
            continue
    games = list({str(g["id"]): g for g in games}.values())[:200]
    if not games:
        st.info("No upcoming games in the schedule yet.")
        return
    lines = sim_lines(sport, D)
    game_ids = [g["id"] for g in games]
    by_id = {g["id"]: g for g in games}
    ui_guard.repair_choice_state(st.session_state, f"sg_{sport}",
                                 game_ids, game_ids[0])
    gid = st.selectbox("Game", game_ids, key=f"sg_{sport}",
                       format_func=lambda i: _game_label(by_id.get(i)))
    g = by_id[gid]
    L, rows = lines.get(gid, ({}, []))
    L = L if isinstance(L, dict) else {}
    rows = ui_guard.render_rows(rows)
    ui_guard.repair_slider_state(st.session_state, f"sg_mkt_{sport}",
                                 0, 100, 80, 10, integer=True)
    mkt = st.slider("Lean on Vegas (%)", 0, 100, 80, 10, key=f"sg_mkt_{sport}",
                    help="How far the game's score leans on the books' spread and total. 80% tested best.") / 100
    players_by_team = D.get("players") if isinstance(D.get("players"), dict) else {}
    roster = {t: [p for p in ui_guard.dict_rows(players_by_team.get(t))
                  if p.get("side", "O") == "O"
                  and p.get("id") is not None and ui_guard.text(p.get("n"))]
              for t in (g["away"], g["home"])}
    is_out = (lambda p: bsim.nfl.OUT(p.get("st"))) if sport == "NFL" else (lambda p: bool(p.get("out")))
    with st.expander("Lineups and injuries"):
        st.caption(ui_guard.text(D.get("inj_msg"), 500))
        out = {}
        for t in (g["away"], g["home"]):
            cand = [p for p in roster[t]
                    if ui_guard.clamp(p.get("missed"), 0, 10000, 0) <= 6][:22]
            cand = list({str(p["id"]): p for p in cand}.values())
            dflt = [p["id"] for p in cand if is_out(p)]
            names = {}
            for p in cand:
                note = ui_guard.text(p.get("inj") or p.get("st"), 80)
                names[p["id"]] = ui_guard.text(p.get("n"), 100) + \
                    (f" ({note})" if note else "")
            ui_guard.repair_choices_state(
                st.session_state, f"sg_out_{sport}_{gid}_{t}",
                list(names), default=dflt)
            pick_ = st.multiselect(f"{t}: out tonight", list(names), default=dflt, format_func=names.get,
                                   key=f"sg_out_{sport}_{gid}_{t}")
            for p in cand:
                out[p["id"]] = p["id"] in pick_
        goalie = None
        if sport == "NHL":
            goalie = {}
            goalies = D.get("goalies") if isinstance(D.get("goalies"), dict) else {}
            for t in (g["away"], g["home"]):
                gl = [x for x in ui_guard.dict_rows(goalies.get(t))
                      if x.get("id") is not None and ui_guard.text(x.get("n"))]
                gl = list({str(x["id"]): x for x in gl}.values())[:20]
                if gl:
                    named = (g.get("goalie_ids") or {}).get(t)
                    named_g = next((x for x in gl if str(x.get("id")) == str(named)), None) if named else None
                    starter = named_g or bsim.nhl.starter(D, t, g)
                    starter_id = starter.get("id") if isinstance(starter, dict) else None
                    goalie_ids = [x["id"] for x in gl]
                    default_id = starter_id if starter_id in goalie_ids else goalie_ids[0]
                    by_goalie = {x["id"]: x for x in gl}
                    def _goalie_label(i, by_goalie=by_goalie):
                        x = by_goalie.get(i) or {}
                        svp = ui_guard.clamp(x.get("svp"), 0, 1, 0)
                        return f"{ui_guard.text(x.get('n'))} (.{round(svp * 1000)} sv%)"
                    ui_guard.repair_choice_state(
                        st.session_state, f"sg_gk_{gid}_{t}",
                        goalie_ids, default_id)
                    gid_ = st.selectbox(
                        f"{t} starting goalie", goalie_ids,
                        key=f"sg_gk_{gid}_{t}",
                        index=goalie_ids.index(default_id),
                        format_func=_goalie_label)
                    goalie[t] = gid_
    def _play_game():
        raw = bsim.engine.run_adaptive(sport, D, g, L, mkt=mkt, out=out, goalie=goalie)
        played = raw if isinstance(raw, dict) else {}
        return played, _player_stat_bundles(played)

    _gk = tuple(sorted((str(k), str(v)) for k, v in goalie.items())) if isinstance(goalie, dict) else ()
    _outs = tuple(sorted((str(k), bool(v)) for k, v in out.items()))
    _played, stat_bundles = sim_memo(
        f"sgplay_{sport}",
        (sim_sig(sport, D), str(gid), round(float(mkt), 4), _outs, _gk),
        _play_game)
    R = _played if isinstance(_played, dict) else {}
    stat_bundles = stat_bundles if isinstance(stat_bundles, dict) else {}
    sides = R.get("sides") if isinstance(R.get("sides"), (list, tuple)) else []
    def _score_mean(index):
        if len(sides) <= index or not isinstance(sides[index], dict):
            return 0.0
        try:
            return ui_guard.clamp(ui_guard.arr_mean(sides[index].get("score")),
                                  -10000, 10000, 0)
        except Exception:
            return 0.0
    hs, as_ = _score_mean(0), _score_mean(1)
    tl_raw = bsim.engine.total_lean(R)
    tl = tl_raw if isinstance(tl_raw, dict) else None
    tot_txt = (f"Total {ui_guard.clamp(tl.get('tot'), -10000, 10000, 0):g}: Over {pc_(tl.get('pO'))} (books {pc_(tl.get('fairO'))})"
               if tl and ui_guard.finite(tl.get("tot"), None) is not None
               else f"Projected total {hs + as_:.1f}")
    wx_obj = R.get("wx") if isinstance(R.get("wx"), dict) else {}
    wx = ui_guard.text(wx_obj.get("note"), 300) if sport == "NFL" else ""
    runs = int(ui_guard.clamp(R.get("runs"), 0, 1000000, 0))
    st.markdown(H(f'<div class="gh"><div class="ghm"><div class="tm">{ui_guard.text(g.get("away"))}<span style="font-size:2rem">{as_:.1f}'
                  f'</span><span style="font-size:.9rem;color:#8A9BB0">{pc_(prop_slider.win_chances(R.get("ph"), R.get("pa"))[1])} to win</span></div><div class="at">@</div>'
                  f'<div class="tm">{ui_guard.text(g.get("home"))}<span style="font-size:2rem">{hs:.1f}</span><span style="font-size:.9rem;'
                  f'color:#8A9BB0">{pc_(prop_slider.win_chances(R.get("ph"), R.get("pa"))[0])} to win</span></div></div><div>{tot_txt} · {runs:,} simulated games'
                  f'{" · " + wx if wx else ""}</div></div>'), unsafe_allow_html=True)
    mu = R.get("matchup") if isinstance(R.get("matchup"), dict) else {}
    notes_raw = mu.get("notes")
    notes = ([ui_guard.text(x, 500) for x in notes_raw
              if ui_guard.text(x, 500)][:20]
             if isinstance(notes_raw, (list, tuple)) else [])
    if notes:
        pc = lambda v: f"{(ui_guard.clamp(v, 0, 2, 1) - 1) * 100:+.1f}%"
        with st.expander(f"⚔️ Matchup: {ui_guard.text(g.get('home'))} scoring {pc(mu.get('h'))}, {ui_guard.text(g.get('away'))} scoring {pc(mu.get('a'))}",
                         expanded=False):
            for x in notes:
                st.markdown(f"- {x}")
            st.caption("On top of each team's season offense and defense ratings and the normal home edge. "
                       "Small samples are pulled toward no effect, and the total is capped at ±8% per team. "
                       "Defense \"allows +x%\" means it gives up more than usual there.")
    cols = SIM_COLS.get(sport, []) if isinstance(SIM_COLS, dict) else []
    pl_raw = bsim.engine.players(R)
    pl = []
    if isinstance(pl_raw, (list, tuple)):
        for item in pl_raw[:500]:
            if isinstance(item, (list, tuple)) and len(item) >= 4 \
                    and isinstance(item[2], dict) \
                    and isinstance(item[3], dict) \
                    and ui_guard.text(item[2].get("n")):
                pl.append(item)
    for i, t in ((1, g["away"]), (0, g["home"])):
        tab = []
        for side, team, p, stt in pl:
            if side != i or p.get("goalie"):
                continue
            r = {"Player": ui_guard.text(p.get("n"), 100)}
            for k, lab in cols:
                a = stt.get(k)
                try:
                    empty = a is None or not len(a)
                except Exception:
                    empty = True
                if empty:
                    r[lab] = None
                elif k == "td":
                    try:
                        r[lab] = f"{ui_guard.clamp(ui_guard.arr_mean(a, over=0.5), 0, 1, 0):.0%}"
                    except Exception:
                        r[lab] = None
                else:
                    try:
                        r[lab] = round(ui_guard.clamp(ui_guard.arr_mean(a), -10000, 10000, 0), 1)
                    except Exception:
                        r[lab] = None
            tab.append(r)
        if sport == "NFL":
            tab = [r for r in tab if any(isinstance(v, (int, float)) and v >= 5 for k, v in r.items()
                                         if k in ("Pass yds", "Rush yds", "Rec yds"))]
        total_tab = len(tab)
        tab = tab[:60]
        st.markdown(f"**{ui_guard.text(t)}** · average in the simulated games")
        st.dataframe(_pd().DataFrame(tab), hide_index=True, width="stretch")
        if total_tab > len(tab):
            st.caption(f"Showing {len(tab)} of {total_tab} players.")
        s_ = sides[i] if len(sides) > i and isinstance(sides[i], dict) else {}
        goalie_obj = s_.get("goalie") if isinstance(s_.get("goalie"), dict) else None
        if sport == "NHL" and goalie_obj:
            gstats = s_.get("gStats") if isinstance(s_.get("gStats"), dict) else {}
            try:
                saves = ui_guard.clamp(ui_guard.arr_mean(gstats.get("hsv")), 0, 1000, 0)
            except Exception:
                saves = 0
            svp = ui_guard.clamp(goalie_obj.get("svp"), 0, 1, 0)
            st.caption(f"🥅 {ui_guard.text(goalie_obj.get('n'))} in goal: {saves:.1f} saves on average "
                       f"(.{round(svp * 1000)} save % after shrinking toward league average)")
    # the board's props, if this game has been pulled
    market_keys = bsim.dfs.MARKET_KEY if isinstance(
        getattr(bsim.dfs, "MARKET_KEY", None), dict) else {}
    keys = market_keys.get(sport) if isinstance(
        market_keys.get(sport), dict) else {}
    by = {}
    for _, _, p, stt in pl:
        by.setdefault(bsim.common.norm(ui_guard.text(p.get("n"))), stt)
    props = []
    for r in rows:
        k = keys.get(r.get("market"))
        if not k or r.get("alt") or r.get("side") not in ("Over", "Yes"):
            continue
        stt = by.get(bsim.common.norm(ui_guard.text(r.get("selection"))))
        a = bsim.dfs.arr_for(stt, k) if stt else None
        try:
            empty = a is None or not len(a)
        except Exception:
            empty = True
        if empty:
            continue
        line = ui_guard.finite(r.get("point"), 0.5)
        p_ = ui_guard.clamp(bsim.dfs.calibrate(
            bsim.common.over_prob(a, line), k), 0, 1, 0)
        bk_raw = ui_guard.finite(r.get("prob_market"), None)
        if bk_raw is None:
            bk_raw = ui_guard.finite(r.get("prob"), 0)
        bk = ui_guard.clamp(bk_raw / 100 if bk_raw > 1 else bk_raw, 0, 1, 0)
        props.append({"Player": ui_guard.text(r.get("selection")),
                      "Bet": f"{ui_guard.text(r.get('market'))} {'Over ' + format(line, 'g') if r.get('side') == 'Over' else 'Yes'}",
                      "Sim": f"{p_:.0%}", "Books": f"{bk:.0%}",
                      "Sim − books": round((p_ - bk) * 100, 1)})
    if props:
        st.markdown("**Props on your saved pull: sim vs books (Over side)**")
        df = _pd().DataFrame(props).sort_values("Sim − books", key=abs, ascending=False)
        shown = df.head(ui_guard.MAX_TABLE_ROWS)
        st.dataframe(shown, hide_index=True, width="stretch")
        if len(df) > len(shown):
            st.caption(f"Showing {len(shown)} of {len(df)} props, biggest sim-vs-books gaps first.")
    else:
        st.caption("Open this game on the Tonight tab to pull its props, and they'll be compared with the sim here.")
    if R.get("margin") is not None and len(R["margin"]):
        _win, _lose = prop_slider.win_chances(R.get("ph"), R.get("pa"))
        _mgn = {g["home"]: (R["margin"], _win), g["away"]: (-R["margin"].astype(int), _lose)}
        _hs = ui_guard.finite(L.get("spread"), None)
        _margin_slider(
            [g["away"], g["home"]], lambda t: prop_slider.margin_from_trials(*_mgn[t]),
            lambda t: None if _hs is None else (-_hs if t == g["home"] else _hs),
            lambda t, line: ui_guard.finite(L.get("hml" if t == g["home"] else "aml"), None) if line == 0 else None,
            "sgm" + re.sub(r"[^A-Za-z0-9_]+", "", str(gid))[:24], sport)
    _render_game_line_slider(stat_bundles, rows, gid, sport)
    with st.expander("Check any line"):
        names = sorted({ui_guard.text(p.get("n"), 100)
                        for _, _, p, _ in pl
                        if ui_guard.text(p.get("n"), 100)})[:200]
        keys_for = bsim.dfs.KEYS_FOR if isinstance(
            getattr(bsim.dfs, "KEYS_FOR", None), dict) else {}
        stat_keys = [x for x in keys_for.get(sport, [])
                     if isinstance(x, str)]
        stat_keys = list(dict.fromkeys(stat_keys))[:50]
        labels = bsim.dfs.LABEL if isinstance(
            getattr(bsim.dfs, "LABEL", None), dict) else {}
        if not names or not stat_keys:
            st.caption("No player stats to check in this sim yet.")
        else:
            ui_guard.repair_choice_state(
                st.session_state, f"sg_who_{gid}", names, names[0])
            ui_guard.repair_choice_state(
                st.session_state, f"sg_k_{gid}", stat_keys, stat_keys[0])
            a, b = button_row("sim_line_who")
            who = a.selectbox("Player", names, key=f"sg_who_{gid}")
            kk = b.selectbox(
                "Stat", stat_keys,
                format_func=lambda x: ui_guard.text(labels.get(x), 80) or x,
                key=f"sg_k_{gid}")
            stt = by.get(bsim.common.norm(who))
            arr = bsim.dfs.arr_for(stt, kk) if stt else None
            try:
                empty = arr is None or not len(arr)
                sim_vals = [] if empty else [float(x) for x in list(arr)[:30]
                                              if isinstance(x, (int, float))]
            except Exception:
                empty = True
                sim_vals = []
            sim_default = 0.5
            if sim_vals:
                mid = sorted(sim_vals)[len(sim_vals) // 2]
                sim_default = ui_guard.slider_value(mid, 0.5, 400.0, 0.5, 0.5)
            ln = prop_line_control(f"sg_ln_{gid}", sim_default, sim_vals)
            if empty:
                st.caption("The sim doesn't track that stat for this player.")
            else:
                p_ = ui_guard.clamp(bsim.dfs.calibrate(
                    bsim.common.over_prob(arr, ln), kk), 0, 1, 0)
                median = ui_guard.clamp(bsim.common.median(arr),
                                        -10000, 10000, 0)
                st.markdown(f"Over {ln:g}: **{p_:.0%}** · Under: **{1 - p_:.0%}** · sim median "
                            f"{median:g} (calibrated on past seasons' stat lines)")



ENGINE_HEALTH_ROWS = 5000  # newest graded predictions the page reviews


@core.cache(300, max_entries=4, max_bytes=12 * 1024 * 1024)
def _engine_health_data(sport):
    """Bounded, cached read of existing prediction and market archives."""
    since = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    outcomes = core._paged("props_outcomes", {
        "select": "sport,event_id,commence_time,market,selection,side,point,prob,market_prob,true_prob,price,model_prob,sim_prob,result,actual,graded_at,board_pulled_at",
        "sport": f"eq.{sport}", "graded_at": f"gte.{since}",
        "order": "graded_at.desc"}, cap=ENGINE_HEALTH_ROWS, window=True)
    snapshots = core._paged("props_snapshots", {
        "select": "sport,event_id,market,selection,side,point,fair_prob,best_price,best_book,taken_at",
        "sport": f"eq.{sport}", "taken_at": f"gte.{since}",
        "order": "taken_at.desc"}, cap=10000, window=True)
    return (outcomes or []), (snapshots or [])


def best_prices_section(boards, limit=6, show_empty=False):
    """Lines one of your books pays noticeably more for than the others (price_first)."""
    likely = st.session_state.get("bp_order") == "Most likely to hit"
    try:
        found = price_first.tonight(boards, core.BOOK_WEIGHT, signals.stale_flag, datetime.now(timezone.utc),
                                    price_first.likeliest_per_bet if likely else None)
    except Exception as exc:
        core.log_fail("best_prices_section", exc)
        return
    if not found and not show_empty:
        return
    st.subheader("💲 Best prices")
    if found:
        # Same lines either way: every one still pays more than the other books say it's worth.
        st.radio("Order", ["Biggest edge", "Most likely to hit"], key="bp_order", horizontal=True,
                 label_visibility="collapsed")
    try:
        rep = price_first.report(core.price_first_rows())
    except Exception as exc:
        core.log_fail("best_prices_record", exc)
        rep = {"n": 0}
    record = ""
    if rep["n"] and rep.get("low") is not None:
        record = (f" Since Dec 24 at your books: {rep['n']} practice bets, {rep['roi']:+.1%} each "
                  f"(likely range {rep['low']:+.0%} to {rep['high']:+.0%}).")
    st.caption(f"One of your books pays {price_first.MIN_EV:g}–{price_first.MAX_EV:g}% more than the others say "
               f"it's worth. These aren't PLAYs.{record} Best in the last {price_first.ALERT_MIN} minutes: lines bet "
               "as soon as they showed up lost money. Not proven.")
    early = [r for r in found if r["early"]]
    found = [r for r in found if not r["early"]]
    if not found:
        st.caption("No lines qualify right now. Check again after the next pull." if not early else
                   f"Nothing to bet yet. Lines count once prices are pulled within {price_first.WINDOW_H:g} hours "
                   "of the start.")

    def line(r):
        who = str(r["selection"] or "")
        side = "" if r["side"] in (None, r["selection"]) else str(r["side"])
        pt = "" if r["point"] is None else f'{r["point"]:g}'
        pick = " ".join(x for x in (who, side, pt, str(r["market"] or "")) if x)
        chance = f'others say {r["fair"]:.0%} to hit · ' if likely and r.get("fair") else ""
        return (f'- **{pick}** {fmt_odds(r["price"])} at {r["book"]} · {chance}{r["ev_price"]:.1f}% better · '
                f'skip below {fmt_odds(r["down_to"])}')
    for i, r in enumerate(found[:limit]):
        st.markdown(line(r))
        url = core.row_link(r.get("row"))
        a, b = button_row(f"bp_{i}")
        if url:
            a.link_button(f"Open {r['book']}", url, width="stretch")
        # This price is the sportsbook's, so the form starts there, not at Kalshi.
        with b if url else a:
            placed_it({**r["row"], "kalshi": None}, f"bp_{r['pick_key']}")
    if len(found) > limit:
        with st.expander(f"{len(found) - limit} more"):
            st.markdown("\n".join(line(r) for r in found[limit:limit + 40]))
    if early:
        with st.expander(f"⏳ Too early to bet ({len(early)})"):
            st.caption(f"About {price_first.GONE_BY_LAST * 10:.0f} in 10 early lines are gone by game time, and those "
                       "lost money. Look again closer to the start.")
            st.markdown("\n".join(line(r) for r in early[:40]))


def price_first_section(sport):
    """Paper-only record of picks chosen on price alone (price_first.py)."""
    st.subheader("🧪 Price-first test")
    st.caption(f"Practice picks only, no bets. A line counts when one of your books pays "
               f"{price_first.MIN_EV:g}% to {price_first.MAX_EV:g}% more than the other books say it is worth. "
               "Your picks and stakes don't use this.")
    if not SB_ON:
        st.info("Connect the saved prediction database to track this test.")
        return
    try:
        rep = price_first.report(core.price_first_rows())
    except Exception as exc:
        st.warning("The price-first record couldn't be read. Please try again shortly.")
        core.log_fail("price_first_section", exc)
        rep = None
    if rep is not None and not rep["n"]:
        st.info("No results yet. Picks are added as games finish and get graded.")
    elif rep is not None:
        practice_record(rep, f"All sports together, equal stakes. {price_first.STATUS_TEXT[rep['status']]}")
    if st.toggle(f"Show {sport} lines that qualify now", key="price_first_now"):
        now = price_first.upcoming(boards_cached(sport, limit=8), core.BOOK_WEIGHT, signals.stale_flag)
        if not now:
            st.caption("Nothing qualifies on the saved boards for the next 8 games.")
            return
        st.dataframe([{
            "Game": r["game"], "Pick": f'{r["selection"]} {r["side"] if r["side"] != r["selection"] else ""} '
                                       f'{"" if r["point"] is None else r["point"]}'.replace("  ", " ").strip(),
            "Market": r["market"], "Book": r["book"], "Price": fmt_odds(r["price"]),
            "Edge": f'{r["ev_price"]:.1f}%'} for r in now[:50]], width="stretch", hide_index=True)
        st.caption("Practice only. The record uses the last prices saved before each game, so this list can change.")


def practice_record(rep, note):
    """Three numbers and a plain sentence for a practice-only record."""
    c1, c2, c3 = st.columns(3)
    c1.metric("Practice picks", f'{rep["n"]:,}', f'{rep["games"]:,} games', delta_color="off")
    c2.metric("Hit rate", "—" if rep["hit"] is None else f'{rep["hit"]:.1%}',
              None if rep["breakeven"] is None else f'needs {rep["breakeven"]:.1%} to break even',
              delta_color="off")
    c3.metric("Return per bet", f'{rep["roi"]:+.1%}', f'{rep["units"]:+.1f} units', delta_color="off")
    if rep["low"] is not None and rep["status"] != "early":
        note += f' Likely range: {rep["low"]:+.1%} to {rep["high"]:+.1%} per bet.'
    st.caption(note)


def rush_under_section():
    """Paper-only record of NFL rushing yards Unders (rush_under.py)."""
    st.subheader("🏈 Rushing Unders test")
    st.caption("Practice picks only, no bets. Rushing yards Overs lost more than half the time this season. "
               "This checks if the Under pays at your books' real prices, one line per player per game.")
    if not SB_ON:
        return
    try:
        rep = rush_under.report(core.rush_under_rows())
    except Exception as exc:
        st.warning("The rushing Unders record couldn't be read. Please try again shortly.")
        core.log_fail("rush_under_section", exc)
        return
    if not rep["n"]:
        st.info("No results yet. It counts NFL games from December 30 on.")
        return
    practice_record(rep, {
        "early": f"Too early to tell: it needs {rush_under.MIN_BETS} picks, so probably not before next season.",
        "ahead": "Ahead so far, by more than luck usually explains.",
        "behind": "Losing so far, by more than luck usually explains.",
        "unclear": "Could still be luck either way."}[rep["status"]])


def propline_section():
    """Paper-only record of the second odds feed (propline.py)."""
    st.subheader("📡 Second odds feed test")
    st.caption("Practice picks only, no bets. PropLine checks prices every 2 minutes in the last 45 minutes "
               "before games. This counts the good prices it finds and how many your main feed missed.")
    if not SB_ON:
        return
    state = propline.clean_state(core.setting(propline.STATE_KEY),
                                 datetime.now(timezone.utc))
    if not state["since"]:
        st.info("Not started. It begins once the PropLine key is saved in GitHub.")
        return
    rep = propline.report(state)
    c1, c2 = st.columns(2)
    c1.metric("Good prices found", f'{rep["found"]:,}')
    c2.metric("Your main feed missed", f'{rep["found_missed"]:,}')
    if rep["missed"]["n"]:
        st.markdown("**The ones your main feed missed**")
        practice_record(rep["missed"], price_first.STATUS_TEXT[rep["missed"]["status"]])
    elif rep["found"]:
        st.caption("None of the missed ones are graded yet.")


def engine_health_tab(sport):
    """Transparent diagnostics; reports performance but never adjusts picks."""
    st.subheader("📊 Engine Health")
    st.caption("A reality check on graded predictions, calibration, returns, and same-line market movement. "
               "This page is diagnostic only — it does not change probabilities or recommendations.")
    if not SB_ON:
        st.info("Connect the saved prediction database to inspect engine performance.")
        return
    try:
        with st.spinner("Reviewing graded predictions and market snapshots…"):
            outcomes, snapshots = _engine_health_data(sport)
    except Exception as exc:
        st.warning("Engine diagnostics are temporarily unavailable. Please try again shortly.")
        core.log_fail("engine_health_tab", exc)
        return
    report = engine_intelligence.analyze(outcomes, snapshots, sport=sport)
    overall = report["overall"]
    if not overall["n"]:
        st.info("No usable graded predictions are available for this sport in the last 120 days.")
        return
    def _pct(v):
        return "—" if v is None else f"{v:.1%}"
    def _num(v, digits=3):
        return "—" if v is None else f"{v:.{digits}f}"
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Graded picks", f'{overall["n"]:,}', f'{overall["games"]:,} games')
    ci = overall.get("hit_rate_ci95")
    ci_label = ("95% game-adjusted CI " + _pct(ci[0]) + "–" + _pct(ci[1])) if ci else "95% game-adjusted CI unavailable"
    c2.metric("Hit rate", _pct(overall["hit_rate"]), ci_label)
    c3.metric("Brier score", _num(overall["brier"]), "Lower is better")
    c4.metric("Calibration error", _pct(overall["ece"]), "Lower is better")
    c5, c6, c7 = st.columns(3)
    c5.metric("Tracked ROI", _pct(overall["roi"]), "1-unit flat stake, priced picks")
    c6.metric("Same-line CLV", "—" if overall["clv_pp"] is None else f'{overall["clv_pp"]:+.2f} pp',
              f'{overall["clv_n"]:,} matched closes')
    c7.metric("Model / sim gap", "—" if overall["avg_model_sim_gap_pp"] is None
              else f'{overall["avg_model_sim_gap_pp"]:.2f} pp')
    st.caption(f'Sample status: **{overall["sample"].title()}**. '
               "Meaningful requires at least 200 distinct games and 200 graded predictions. "
               "Hit rate alone does not establish value or profitability.")
    if len(outcomes) >= ENGINE_HEALTH_ROWS:
        st.caption(f"Covers the newest {ENGINE_HEALTH_ROWS:,} graded predictions for {sport}.")
    if report["markets"]:
        st.markdown("**Performance by sport and prop market**")
        display = []
        for row in report["markets"]:
            display.append({
                "Sport": row["sport"], "Market": row["market"],
                "Picks": row["n"], "Games": row["games"],
                "Sample": row["sample"].title(),
                "Hit rate": _pct(row["hit_rate"]),
                "Avg probability": _pct(row["avg_probability"]),
                "Brier": _num(row["brier"]),
                "ECE": _pct(row["ece"]),
                "ROI": _pct(row["roi"]),
                "CLV": "—" if row["clv_pp"] is None else f'{row["clv_pp"]:+.2f} pp',
                "Line move": "—" if row["line_move_avg"] is None else f'{row["line_move_avg"]:+.2f} pts',
            })
        st.dataframe(display, use_container_width=True, hide_index=True)
    if report.get("components"):
        with st.expander("Model component diagnostics"):
            st.caption("Independently stored component probabilities evaluated against the same graded outcomes. Small samples are descriptive only.")
            st.dataframe([{
                "Sport": r["sport"], "Market": r["market"],
                "Component": r["component"], "Picks": r["n"], "Games": r["games"],
                "Sample": r["sample"].title(),
                "Hit rate": _pct(r["hit_rate"]),
                "95% game-adjusted interval": (_pct(r["hit_rate_ci95"][0]) + "–" + _pct(r["hit_rate_ci95"][1])
                                          if r["hit_rate_ci95"] else "—"),
                "Brier": _num(r["brier"]), "ECE": _pct(r["ece"]),
            } for r in report["components"]], use_container_width=True, hide_index=True)
    bands = engine_intelligence.line_range_report(outcomes, snapshots, sport=sport)
    if bands:
        with st.expander("Line-range performance (within each market)"):
            st.caption("Low, middle, and high are relative to the observed line distribution for that market; unlike stat units are never mixed.")
            st.dataframe([{
                "Market": r["market"], "Line band": r["line_band"].title(),
                "Range": f'{r["from_line"]:g}–{r["to_line"]:g}',
                "Picks": r["n"], "Games": r["games"],
                "Hit rate": _pct(r["hit_rate"]), "Brier": _num(r["brier"]),
                "ROI": _pct(r["roi"]), "Sample": r["sample"].title(),
            } for r in bands], use_container_width=True, hide_index=True)
    profile = engine_intelligence.failure_profile(outcomes)
    with st.expander("Miss and data-quality review"):
        st.write({
            "Graded outcomes reviewed": profile["graded"],
            "Over misses": profile["over_misses"],
            "Under misses": profile["under_misses"],
            "Pushes excluded from hit rate": profile["pushes"],
            "Rows missing model probability": profile["missing_probability"],
        })
        st.caption("These are observed miss directions and data gaps, not inferred causes. "
                   "Injury, role, matchup, blowout, and stale-line explanations require timestamped supporting evidence.")
    st.caption(f'Archive coverage: {report["rows_seen"]:,} outcome rows and '
               f'{report["market_snapshot_rows"]:,} market snapshots read. '
               "Only same-player, same-market, same-side, same-line snapshots strictly before tip count toward CLV.")

def shadow_trainer_tab(sport):
    """Dedicated, read-only home for the independent challenger experiments."""
    def _confidence_lcb(group, comparator):
        checks = group.get("event_weighted_brier_improvement")
        checks = checks if isinstance(checks, dict) else {}
        result = checks.get(comparator)
        result = result if isinstance(result, dict) else {}
        value = result.get("lower_95_pp")
        return f"{value:+.3f} pp" if isinstance(value, (int, float)) else "—"

    st.subheader("🧠 Shadow Trainer")
    st.caption("A separate research track that learns from historical seasons and grades "
               "challenger predictions against the live model and market. Nothing here "
               "changes live probabilities, rankings, gates, or recommendations.")
    try:
        raw = core.setting("shadow_trainer")
        status = json.loads(raw) if isinstance(raw, str) else raw
        status = status if isinstance(status, dict) else {}
    except Exception as exc:
        core.log_fail("shadow_trainer_tab", exc)
        status = {}
    leagues = status.get("per_league") if isinstance(status.get("per_league"), dict) else {}
    report = leagues.get(sport) if isinstance(leagues.get(sport), dict) else {}
    if not report:
        st.info(f"No {sport} Shadow Trainer report is available yet. It will appear after "
                "the historical training and shadow-grading jobs have usable data.")
        st.caption("The research track runs separately from the live betting engine and "
                   "does not spend additional odds credits.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("History seasons", str(report.get("seasons_loaded", report.get("seasons", 0))))
    c2.metric("Historical test rows", f'{int(report.get("history_test_rows") or 0):,}')
    c3.metric("Graded shadow picks", f'{int(report.get("graded_shadow") or 0):,}')
    c4.metric("Games graded", f'{int(report.get("graded_shadow_games") or 0):,}')
    pending = int(status.get("shadow_pending") or 0)
    st.caption(f"{pending:,} shadow picks are still awaiting a final result. "
               f"Last status update: {status.get('at') or 'not recorded'}.")

    ready = report.get("promotion_ready_markets") or []
    if ready:
        st.success("Research gate passed for: " + ", ".join(str(x) for x in ready)
                   + ". This is research eligibility only, not automatic deployment.")
    else:
        st.info("No market has cleared the independent promotion gate yet. "
                "The challenger stays in shadow while evidence accumulates.")
    if report.get("this_season_games") is not None:
        st.markdown("**Current-season challenger fit · Season {}**".format(
            report.get("this_season") or "current"))
        season_cols = st.columns(3)
        season_cols[0].metric("Completed games", f'{int(report.get("this_season_games") or 0):,}')
        season_cols[1].metric("Player-game rows", f'{int(report.get("this_season_player_rows") or 0):,}')
        season_cols[2].metric("Team markets fitted", len(report.get("this_season_team_markets") or []))
        coverage = report.get("this_season_player_markets")
        if isinstance(coverage, dict) and coverage:
            st.dataframe([{
                "Player market": market,
                "Players retained": int((item or {}).get("players") or 0),
                "Player-game samples (retained pool)": int((item or {}).get("player_games") or 0),
            } for market, item in sorted(coverage.items())],
                use_container_width=True, hide_index=True)
        st.caption("Counts describe the current-season training fit, not unique games or graded betting outcomes. "
                   "Player coverage is the retained projection pool; the same athlete can appear in multiple markets. "
                   "Fit status: " + str(report.get("this_season_fit_status") or "legacy") +
                   " · Last refresh: " + str(report.get("this_season_at") or "not recorded"))
    if report.get("this_season_error"):
        st.warning("Current-season refresh issue: " + str(report.get("this_season_error")))

    markets = report.get("market_reports")
    markets = markets if isinstance(markets, dict) else {}
    st.markdown("**Market-by-market walk-forward validation**")
    if markets:
        rows = []
        for market, item in sorted(markets.items()):
            item = item if isinstance(item, dict) else {}
            gate = item.get("promotion_gate")
            gate = gate if isinstance(gate, dict) else {}
            rows.append({
                "Market": market,
                "Test picks": int(item.get("test_rows") or 0),
                "Distinct games": int(item.get("test_games") or 0),
                "Sample": str(item.get("sample_strength") or "not available").title(),
                "Research gate": "Passed" if gate.get("passed") else "Gathering evidence",
            })
        st.dataframe(rows, use_container_width=True, hide_index=True)
        for market, item in sorted(markets.items()):
            item = item if isinstance(item, dict) else {}
            gate = item.get("promotion_gate")
            gate = gate if isinstance(gate, dict) else {}
            reasons = gate.get("reasons") or []
            if not gate.get("passed") and reasons:
                st.caption(f"{market}: " + "; ".join(str(x) for x in reasons[:3]))
    else:
        st.caption("No market has enough graded out-of-sample rows to report yet.")

    role = status.get("role_shift_shadow")
    role = role if isinstance(role, dict) else {}
    groups = role.get("groups") if isinstance(role.get("groups"), list) else []
    groups = [x for x in groups if isinstance(x, dict) and x.get("sport") == sport]
    st.markdown("**Role-shift feature experiment**")
    if groups:
        st.dataframe([{
            "Market": x.get("market"),
            "Role": str(x.get("direction") or "").title(),
            "Test games": int(x.get("test_games") or 0),
            "Test picks": int(x.get("test_rows") or 0),
            "Base Brier": (round(x["base_brier"], 4)
                           if x.get("base_brier") is not None else "—"),
            "Adjusted Brier": (round(x["adjusted_brier"], 4)
                               if x.get("adjusted_brier") is not None else "—"),
            "Base 95% LCB": _confidence_lcb(x, "base"),
            "Current 95% LCB": _confidence_lcb(x, "current"),
            "Market 95% LCB": _confidence_lcb(x, "market"),
            "Research gate": "Passed" if x.get("promotion_gate") else "Not passed",
        } for x in groups], use_container_width=True, hide_index=True)
    else:
        st.caption("{} eligible snapshots · {} evaluated rows · {} groups. "
                   "Each group needs at least 50 earlier games before later-game testing.".format(
                       int(status.get("role_shift_snapshot_rows") or 0),
                       int(role.get("evaluated_rows") or 0),
                       int(role.get("eligible_groups") or 0)))
    st.caption("Promotion is evaluated independently by market on paired out-of-sample "
               "predictions. The event-weighted 95% lower confidence bound must be positive "
               "against the baseline, current model, and market. A result from one market cannot supply another market's sample size, and passing this research gate "
               "never silently switches the live model.")


def role_shift_shadow_panel(sport):
    """Show the independently graded role-feature experiment beside the radar."""
    def _confidence_lcb(group, comparator):
        checks = group.get("event_weighted_brier_improvement")
        checks = checks if isinstance(checks, dict) else {}
        result = checks.get(comparator)
        result = result if isinstance(result, dict) else {}
        value = result.get("lower_95_pp")
        return f"{value:+.3f} pp" if isinstance(value, (int, float)) else "—"

    try:
        raw = core.setting("shadow_trainer")
        status = json.loads(raw) if isinstance(raw, str) else raw
        status = status if isinstance(status, dict) else {}
    except Exception:
        status = {}
    report = status.get("role_shift_shadow")
    groups = report.get("groups", []) if isinstance(report, dict) else []
    groups = [x for x in groups if isinstance(x, dict) and x.get("sport") == sport]
    with st.expander("🧠 Shadow Trainer · role-feature validation", expanded=False):
        if groups:
            st.dataframe([{
                "Market": x.get("market"),
                "Role": str(x.get("direction", "")).title(),
                "Test games": x.get("test_games", 0),
                "Picks": x.get("test_rows", 0),
                "Base Brier": (round(x["base_brier"], 4)
                               if x.get("base_brier") is not None else "—"),
                "Adjusted Brier": (round(x["adjusted_brier"], 4)
                                   if x.get("adjusted_brier") is not None else "—"),
                "Base 95% LCB": _confidence_lcb(x, "base"),
                "Current 95% LCB": _confidence_lcb(x, "current"),
                "Market 95% LCB": _confidence_lcb(x, "market"),
                "Adjusted Log Loss": (round(x["adjusted_log_loss"], 4)
                                      if x.get("adjusted_log_loss") is not None else "—"),
                "Adjusted ECE": (round(x["adjusted_ece"], 4)
                                 if x.get("adjusted_ece") is not None else "—"),
                "Research gate": ("passed" if x.get("promotion_gate")
                                  else "not passed"),
            } for x in groups], use_container_width=True, hide_index=True)
        else:
            st.caption("Collecting timestamped pregame role snapshots · "
                       "{} eligible snapshots · {} sport/market/direction groups. "
                       "Each group needs 50 earlier games before later-game testing begins.".format(
                           status.get("role_shift_snapshot_rows", 0),
                           report.get("eligible_groups", 0) if isinstance(report, dict) else 0))
        st.caption("The walk-forward adjustment is trained only on earlier dates, "
                   "weighted by distinct game, capped at 3 percentage points, and checked "
                   "against the live model and market. Promotion also requires positive "
                   "event-weighted 95% lower confidence bounds for all three comparisons. "
                   "It never changes live probabilities.")


def role_shift_radar_tab(sport):
    """Surface sustained opportunity changes from the existing cached game-log pull."""
    st.subheader("📡 Role-Shift Radar")
    st.caption("Find players whose repeatable workload is changing — before treating a recent box-score streak as a new normal. "
               "This is a research signal only; it never changes live probabilities or recommendations.")
    if not SB_ON:
        st.info("Connect the saved game-log database to use Role-Shift Radar.")
        return
    try:
        with st.spinner("Checking recent player opportunities…"):
            rows = _model()._dvp_rows(sport)
            candidates = role_shift.analyze(rows or [], sport)
    except Exception as exc:
        core.log_fail("role_shift_radar_tab", exc)
        st.warning("Role data is temporarily unavailable. Please try again shortly.")
        return
    if not rows:
        st.info("No recent player game logs are available for this league yet.")
        return
    up_n = sum(1 for x in candidates if x["direction"] == "up")
    down_n = sum(1 for x in candidates if x["direction"] == "down")
    mixed_n = sum(1 for x in candidates if x["direction"] == "mixed")
    c1, c2, c3 = st.columns(3)
    c1.metric("Growing roles", up_n)
    c2.metric("Shrinking roles", down_n)
    c3.metric("Mixed signals", mixed_n)
    role_shift_shadow_panel(sport)
    st.caption("Signals compare the last 3 games with the previous 3–8 games. "
               "At least 3 games in each window and sustained movement are required. "
               "Data is drawn from the existing league game-log cache; no odds credits or extra per-player requests.")
    mode = st.selectbox("Show role changes", ["All changes", "Growing", "Shrinking", "Mixed"],
                        key=f"role_shift_mode_{sport}")
    search = st.text_input("Find a player", key=f"role_shift_search_{sport}",
                           placeholder="Search player name…")
    wanted = {"All changes": None, "Growing": "up", "Shrinking": "down", "Mixed": "mixed"}[mode]
    shown = [x for x in candidates
             if (wanted is None or x["direction"] == wanted)
             and (not search.strip() or search.strip().lower() in x["player"].lower())]
    if not shown:
        st.info("No players currently meet the sustained-change threshold for this filter. "
                "That is better than promoting a one-game spike into a role change.")
        return
    st.caption(f"{len(shown)} qualifying player(s) · showing the strongest signals first")
    for item in shown[:40]:
        title = {"up": "↑ Growing opportunity", "down": "↓ Shrinking opportunity",
                 "mixed": "↕ Mixed workload"}[item["direction"]]
        with st.container(border=True):
            left, right = st.columns([3, 1])
            left.markdown(f"**{_esc(item['player'])}**")
            left.caption(f"{title} · {item['sample_label']} · {item['games_seen']} games checked")
            right.caption("Latest log")
            right.markdown(f"**{_esc(str(item.get('latest_game') or '—')[:10])}**")
            for signal in item["signals"][:3]:
                arrow = "↑" if signal["direction"] == "up" else "↓"
                label = f"{arrow} {signal['metric']}"
                a, b, c = st.columns([1.4, 1, 1])
                a.markdown(f"**{label}**")
                b.metric("Recent", signal["recent_avg"])
                c.metric("Prior avg", signal["baseline_avg"],
                         delta=f"{signal['change_pct']:+.0f}%", delta_color="normal")
                st.caption(f"{signal['recent_n']} recent games vs {signal['baseline_n']} prior games · "
                           f"{signal['aligned_recent']}/3 recent games moved in the same direction")
    if len(shown) > 40:
        st.caption(f"{len(shown) - 40} additional candidates not shown.")
    st.info("Interpretation: increased opportunity can create a projection mismatch, but it is not automatically a bet. "
            "Check confirmed availability, returning teammates, matchup, line movement, and the current price before acting.")


def diamond_finder_tab(sport, min_prob):
    """Find overlooked longshots from saved boards without spending odds credits."""
    st.subheader("💎 Diamond Finder")
    st.caption("Overlooked plus-money props through +3000 with a real price edge — not just high odds. "
               "Uses the board's shipped probability and saved odds; it does not create a new model.")
    # Make the research layer visible without allowing it to alter live picks.
    try:
        _shadow_raw = core.setting("shadow_trainer")
        _shadow_status = json.loads(_shadow_raw) if isinstance(_shadow_raw, str) else _shadow_raw
        _shadow_status = _shadow_status if isinstance(_shadow_status, dict) else {}
    except Exception:
        _shadow_status = {}
    _shadow_leagues = _shadow_status.get("per_league") if isinstance(
        _shadow_status.get("per_league"), dict) else {}
    _shadow = _shadow_leagues.get(sport) if isinstance(_shadow_leagues.get(sport), dict) else {}
    with st.expander("🧠 Shadow Trainer · independent challenger research", expanded=False):
        if _shadow:
            _sc1, _sc2, _sc3 = st.columns(3)
            _sc1.metric("History seasons", str(_shadow.get("seasons_loaded", 0)))
            _sc2.metric("Shadow games graded", str(_shadow.get("graded_shadow_games", 0)))
            _sc3.metric("Historical test rows", str(_shadow.get("history_test_rows", 0)))
            if _shadow.get("this_season_games") is not None:
                st.caption("Current-season feed: {} games · last refresh {}".format(
                    _shadow.get("this_season_games"), _shadow.get("this_season_at") or "not recorded"))
            if _shadow.get("this_season_error"):
                st.warning("Current-season refresh issue: {}".format(
                    _esc(str(_shadow["this_season_error"]))))
            _market_reports = _shadow.get("market_reports") if isinstance(
                _shadow.get("market_reports"), dict) else {}
            if _market_reports:
                st.markdown("**Market-by-market shadow validation**")
                for _market, _report in sorted(_market_reports.items()):
                    _gate = _report.get("promotion_gate") if isinstance(
                        _report.get("promotion_gate"), dict) else {}
                    _gate_label = "passed research gate" if _gate.get("passed") else "still gathering evidence"
                    st.caption("{} · {} out-of-sample rows across {} games · {}".format(
                        _esc(str(_market)), _report.get("test_rows", 0),
                        _report.get("test_games", 0), _gate_label))
                    if not _gate.get("passed") and _gate.get("reasons"):
                        st.caption("   " + _esc("; ".join(str(x) for x in _gate["reasons"][:2])))
            _role_report = _shadow_status.get("role_shift_shadow")
            _role_groups = (_role_report.get("groups", [])
                            if isinstance(_role_report, dict) else [])
            _role_groups = [x for x in _role_groups
                            if isinstance(x, dict) and x.get("sport") == sport]
            st.markdown("**Role-shift feature · walk-forward experiment**")
            if _role_groups:
                st.dataframe([{
                    "Market": x.get("market"),
                    "Role": str(x.get("direction", "")).title(),
                    "Test games": x.get("test_games", 0),
                    "Test picks": x.get("test_rows", 0),
                    "Base Brier": (round(x["base_brier"], 4)
                                   if x.get("base_brier") is not None else "—"),
                    "Adjusted Brier": (round(x["adjusted_brier"], 4)
                                       if x.get("adjusted_brier") is not None else "—"),
                    "Base Log Loss": (round(x["base_log_loss"], 4)
                                      if x.get("base_log_loss") is not None else "—"),
                    "Adjusted Log Loss": (round(x["adjusted_log_loss"], 4)
                                          if x.get("adjusted_log_loss") is not None else "—"),
                    "Adjusted ECE": (round(x["adjusted_ece"], 4)
                                     if x.get("adjusted_ece") is not None else "—"),
                    "Adjustment": "{:+.2f} pp".format(
                        x.get("mean_adjustment_pp", 0)),
                    "Research gate": ("passed" if x.get("promotion_gate")
                                      else "not passed"),
                } for x in _role_groups], use_container_width=True, hide_index=True)
            else:
                _snapshot_n = _shadow_status.get("role_shift_snapshot_rows", 0)
                _eligible_n = (_role_report.get("eligible_groups", 0)
                               if isinstance(_role_report, dict) else 0)
                st.caption("Collecting timestamped pregame role snapshots · "
                           "{} eligible snapshots · {} sport/market/direction groups. "
                           "Each group needs 50 earlier games before later-game testing begins.".format(
                               _snapshot_n, _eligible_n))
            st.caption("Role corrections are capped at 3 percentage points and learned only "
                       "from earlier dates. They are shadow-only; live probabilities are unchanged.")
        else:
            st.caption("No league-specific shadow report is available yet. The challenger remains "
                       "separate from live probabilities while it gathers evidence.")
        st.caption("Shadow results are research only. A challenger must beat the live model and "
                   "market out of sample before any production change is considered.")
    boards = boards_cached(sport, limit=30)
    boards = boards if isinstance(boards, dict) else {}
    rows = []
    for gv in boards.values():
        if not isinstance(gv, dict):
            continue
        game = gv.get("game") if isinstance(gv.get("game"), dict) else {}
        age = board_age_min(gv)
        judged = rejudge(gv, min_prob)
        judged = judged if isinstance(judged, dict) else {}
        for raw in ui_guard.dict_rows(judged.get("rows")):
            row = dict(raw)
            row["_diamond_game"] = (
                f"{game.get('away_team', 'Away')} @ {game.get('home_team', 'Home')}"
                if game else "Saved game")
            row["_diamond_age"] = age
            rows.append(row)
    if not rows:
        st.info("No saved prop boards for this league yet. Open Upcoming, pull the slate, "
                "then return here. Diamond Finder reads saved boards and uses no extra odds credits.")
        return

    sort_key = f"diamond_sort_{sport}"
    sort_opts = ["Best value", "Most likely"]
    ui_guard.repair_choice_state(st.session_state, sort_key, sort_opts, sort_opts[0])
    sort_label = st.segmented_control("Rank candidates", sort_opts, key=sort_key,
                                      label_visibility="collapsed")
    candidates = diamond_finder.rank_candidates(
        rows,
        sort_by="probability" if sort_label == "Most likely" else "value")
    st.caption(f"{len(candidates)} qualifying longshot candidates from {len(rows)} saved prop rows. "
               "Candidates require plus-money odds, a model edge, and positive expected value.")
    if not candidates:
        st.markdown(ui_panels.empty_html(
            "No diamonds on this board",
            "No saved prop currently clears the value and price checks. That is a valid result — "
            "we won't manufacture longshots to fill the page."),
            unsafe_allow_html=True)
        return

    for item in candidates[:30]:
        r = item["row"]
        player = r.get("selection") or r.get("player") or "Player"
        market = r.get("market") or "Prop"
        point = r.get("point")
        line = f" · {point:g}" if isinstance(point, (int, float)) else ""
        age = r.get("_diamond_age")
        stale = age is None or age > 60
        book = r.get("book") or r.get("best_book") or "listed book"
        with st.container(border=True):
            st.markdown(f"**{_esc(str(player))} · {_esc(str(market))}{_esc(line)}**")
            st.caption(f"{_esc(str(r.get('_diamond_game') or 'Saved game'))} · "
                       f"{_esc(str(r.get('side') or 'Over'))} · {item['odds_label']} at {_esc(str(book))} · "
                       + (f"board {age_words(age)} old" if age is not None else "board age unknown"))
            if stale:
                st.warning("Stale or unknown board age — verify current availability and price before relying on this.")
            a, b, c = st.columns(3)
            a.metric("Model chance", f"{item['probability']:.1%}")
            b.metric("Price break-even", f"{item['listed_implied']:.1%}")
            c.metric("Model edge", f"{item['edge_pp']:+.1f} pp")
            st.markdown(f"**Estimated EV:** {item['ev_pct']:+.1f}% per unit staked · "
                        f"**{item['tier']}**")
            st.caption(diamond_finder.explain(item))
            _why = experience.why_pick(r, limit=3)
            if _why.get("reasons"):
                st.markdown("**Supporting evidence** · " + " · ".join(
                    _esc(str(x)) for x in _why["reasons"]))
            if _why.get("risk"):
                st.caption("Risk / counterpoint: " + _esc(str(_why["risk"])))
            if item["evidence_checks"]:
                st.caption(f"{item['evidence_checks']} non-trial model checks have usable probabilities.")
            else:
                st.caption("No separate model-check sample count is available; treat this as a price-screen candidate, not a validated edge.")
    st.caption("Price-implied break-even includes sportsbook vig. EV is a model estimate, not a guaranteed return. "
               "Longshots lose more often; use the current line and price, not the saved snapshot, when deciding.")


def sim_tab(sport):
    _load_bsim()
    st.subheader(f"🎲 {sport} game simulator" if sport in SIM_SPORTS else "🎲 Game simulator")
    if sport not in SIM_SPORTS:
        st.info("The full-roster simulator covers the NFL, NBA and NHL. Pick one of those sports at the top.")
        return
    try:
        with st.spinner(f"Loading {sport} box scores and injuries…"):
            D = sim_data(sport)
    except Exception as e:
        st.error(f"Couldn't load the {sport} stats: {redact(e)}")
        return
    D = D if isinstance(D, dict) else {}
    if sport == "NFL":
        week = ui_guard.finite(D.get("through_week"), None)
        thru = f"stats through week {week:g}" if week is not None else "stats loaded"
    else:
        thru = f"stats through {_nice_day(D.get('through')) or 'latest games'}"
    st.caption(f"{sport} simulator · {thru} · {ui_guard.text(D.get('inj_msg'), 500)}")
    labels = ["📰 Injuries & matchups", "📈 Team research", "👥 Teammate splits", "🏟️ Game sim", "📊 Totals & moneyline"]
    if ui_guard.repair_bool_state(st.session_state, "show_flex", False):
        labels.insert(2, "🎯 Flex picks")
    # One part at a time, like the main sections: st.tabs ran all four on
    # every tap, so opening Injuries also simulated every game's total
    # (~13 of the ~17 seconds the Sim took to open, Dec 16).
    key = f"sim_part_{sport}"
    if st.session_state.get(key) not in labels:
        st.session_state[key] = st.session_state.get(f"sim_last_{sport}") \
            if st.session_state.get(f"sim_last_{sport}") in labels else labels[0]
    with st.container(key="nav_sim_part"):  # one swipeable row on phones
        part = st.segmented_control("Sim part", labels, key=key, label_visibility="collapsed")
    if part not in labels:  # tapping the open part again un-picks it; keep showing it
        last = st.session_state.get(f"sim_last_{sport}")
        part = last if last in labels else labels[0]
    st.session_state[f"sim_last_{sport}"] = part
    dispatch = {"📰 Injuries & matchups": sim_report,
                "📈 Team research": sim_team_research,
                "👥 Teammate splits": sim_splits,
                "🎯 Flex picks": sim_flex,
                "🏟️ Game sim": sim_game,
                "📊 Totals & moneyline": sim_totals}
    dispatch.get(part, sim_report)(sport, D)


# ---------- UI ----------
SPORT_LABEL = {"NBA": "🏀 NBA", "NHL": "🏒 NHL", "NFL": "🏈 NFL", "NCAAB": "🏀 College BB", "NCAAF": "🏈 College FB",
               "MLB": "⚾ MLB"}


@st.cache_data(ttl=300, show_spinner=False, max_entries=6)
def games_tonight(sp):
    """How many games this sport has today (or on its next game day). Free call."""
    try:
        result = tonight_games(list_events(sp))
    except Exception:
        return None, None  # schedule unknown (feed down / no key), not "no games"
    if not isinstance(result, (list, tuple)) or len(result) < 2:
        return None, None
    day, gs = result[0], result[1]
    return len(gs) if isinstance(gs, (list, tuple)) else 0, day


def slate_night(now=None):
    """The night whose games are on the board: until 6 AM it is still last night's slate
    (a 12:30 AM check of Friday's late games read "Saturday night")."""
    now = now or datetime.now(LOCAL_TZ)
    return now - timedelta(days=1) if now.hour < 6 else now


_night = slate_night()
st.html(H(f"""<div class="mast"><div class="wm">Better Bets <i>AI</i></div>
<div class="dt">{_night:%a, %b %-d}</div>
<button type="button" class="bb-menu-open"><span class="bb-menu-icon">☰</span> Menu</button></div>"""))
_mem = core.memory_guard_check()
ui_panels.health_banner()
if isinstance(_mem, dict) and _mem.get("action") == "evict":
    # core.cache() is only one of the app's memory stores. Streamlit's
    # cache_data, this browser session's board/record memo, and the
    # read-only model/warehouse indexes otherwise survive the eviction.
    # Drop those too, then collect before rendering another large board.
    try:
        st.cache_data.clear()
    except Exception:
        pass
    # The full-roster simulator keeps parsed season data in a module-level
    # memo as well as Streamlit's resource cache. Clear both: otherwise a
    # 100k-run simulation can leave three large league datasets resident
    # even after the visible board caches have been evicted.
    try:
        st.cache_resource.clear()
    except Exception:
        pass
    _bsim_data_mod = __import__("sys").modules.get("bsim.data")
    if _bsim_data_mod is not None:
        try:
            _sim_lock = getattr(_bsim_data_mod, "_MEM_LOCK", None)
            _sim_mem = getattr(_bsim_data_mod, "_MEM", None)
            if isinstance(_sim_mem, dict):
                if _sim_lock is not None:
                    with _sim_lock:
                        _sim_mem.clear()
                else:
                    _sim_mem.clear()
        except Exception:
            pass
    _memo = st.session_state.get("_memo")
    if isinstance(_memo, dict):
        _memo.clear()
    # Session-state simulation and research caches are independent of
    # core.cache(). They can retain NumPy trial arrays and large result sets.
    st.session_state.pop("_sim_memo_cache", None)
    st.session_state.pop("pm_sim_cache", None)
    try:
        import bsim_wire
        bsim_wire.clear_trial_cache()
    except Exception:
        pass
    for _key in list(st.session_state.keys()):
        if isinstance(_key, str) and _key.startswith("memo_"):
            st.session_state.pop(_key, None)
    st.session_state.pop("board_fallback", None)
    _model_mod = __import__("sys").modules.get("model")
    if _model_mod is not None:
        try:
            _lock = getattr(_model_mod, "_DVP_ROWS_LOCK", None)
            _rows = getattr(_model_mod, "_DVP_ROWS", None)
            if _rows is not None:
                if _lock is not None:
                    with _lock:
                        _rows.clear()
                else:
                    _rows.clear()
        except Exception:
            pass
    _warehouse_mod = __import__("sys").modules.get("warehouse_store")
    if _warehouse_mod is not None:
        try:
            _state = getattr(_warehouse_mod, "_STATE", {})
            _avgs = _state.get("avgs")
            if isinstance(_avgs, dict):
                _avgs.clear()
        except Exception:
            pass
    core.trim_memory()
    st.caption("🧹 Memory was running high, so cached data was cleared to "
               "keep the app up — boards may take a moment to reload.")


def _pm_styles():
    st.markdown("<style>" + pm_ui.CSS + "</style>", unsafe_allow_html=True)
    st.markdown('<div class="pm" style="display:none"></div>', unsafe_allow_html=True)


def _pm_ensure_stars():
    """Session list is the only star state. Seed it once from saved pins."""
    if isinstance(st.session_state.get("pm_stars"), list):
        return
    names = []
    if SB_ON and not DEMO:
        try:
            fav = favorites()
            if isinstance(fav, dict):
                names.extend(str(n) for n in (fav.get("players") or []) if str(n).strip())
                names.extend(str(n) for n in (fav.get("teams") or []) if str(n).strip())
        except Exception:
            pass
    st.session_state["pm_stars"] = names


def _pm_star_names():
    _pm_ensure_stars()
    return [str(x) for x in (st.session_state.get("pm_stars") or []) if str(x).strip()]


def _pm_star_on(name, persist=False):
    """Flip the session star. persist writes Supabase only outside demo/sample."""
    name = str(name or "").strip()
    if not name:
        return
    _pm_ensure_stars()
    cur = _pm_star_names()
    on = any(x.lower() == name.lower() for x in cur)
    if on:
        cur = [x for x in cur if x.lower() != name.lower()]
    else:
        cur.append(name)
    st.session_state["pm_stars"] = cur
    if not persist or not SB_ON or DEMO:
        return
    try:
        fav = favorites(force=True)
        db_on = any(str(n).strip().lower() == name.lower()
                    for n in ((fav or {}).get("players") or []))
        if db_on != (not on):
            _toggle_pin("players", name)
    except Exception:
        pass


def _pm_open_row(rid, back="board"):
    st.session_state["pm_open"] = rid
    st.session_state["pm_origin"] = back if back == "favorites" else "board"
    st.session_state["pm_line_off"] = 0.0
    st.session_state.pop("pm_mkt", None)
    st.session_state.pop("pm_mkt_id", None)
    st.session_state["pm_scroll_top"] = True


def _pm_open_row_from_board(rid, back="board"):
    """Open Research from a board card. Full rerun: the board is a fragment."""
    _pm_open_row(rid, back)
    st.rerun()


def _pm_close_row():
    st.session_state.pop("pm_open", None)
    st.session_state["pm_scroll_top"] = True
    st.rerun()


def _pm_track_row(row):
    row = row if isinstance(row, dict) else {}
    bag = [b for b in (st.session_state.get("pm_tracked") or []) if isinstance(b, dict)]
    bag.insert(0, pm_ui.as_bet(row))
    st.session_state["pm_tracked"] = bag[:80]
    st.toast(f"Tracking {row.get('selection') or 'prop'}")


def _pm_seed_stars(sample):
    if sample and "pm_stars" not in st.session_state:
        st.session_state["pm_stars"] = ["Jayson Tatum", "Connor McDavid"]


def _pm_auto_lineup(event_id, pulled, rows):
    """This game's rows with the scheduled lineup check on them, when it's newer
    than the board. Copying a board is slow on a phone rerun, so it's kept until
    the check or the board changes."""
    import lineup_auto
    entry = lineup_auto.unpack_cached(core.setting(lineup_auto.SETTING_KEY)).get(event_id)
    if not lineup_auto.is_newer(entry, pulled):
        return rows
    seen = st.session_state.setdefault("pm_auto_lineup", {})
    seen[event_id] = lineup_auto.brief(entry)
    cache = st.session_state.setdefault("pm_auto_rows", {})
    stamp = (entry.get("checked_at"), str(pulled), len(rows))
    hit = cache.get(event_id)
    if not hit or hit[0] != stamp:
        hit = cache[event_id] = (stamp, lineup_auto.apply(rows, entry, pulled))
        while len(cache) > 30:
            cache.pop(next(iter(cache)))
    return hit[1]


def _pm_live_rows():
    """Explore's rows, kept 90 seconds like the boards they come from. Only one
    league's boards are kept per session, so four leagues in a row pushed each
    other out and every tap here read all four again."""
    return _session_memo(("explore_rows", st.session_state.get("sport")), 90, _pm_read_rows)


def _pm_read_rows():
    """Player props on every saved board. No new odds pull."""
    import lineup_check
    found = []
    st.session_state["pm_auto_lineup"], games = {}, 0
    sports = [s for s in ("NBA", "NHL", "NFL", "MLB") if s in SPORTS]
    extra = st.session_state.get("sport")
    if extra in SPORTS and extra not in sports:
        sports.append(extra)
    try:
        core.prefetch_boards([(sp, None, 16) for sp in sports])
    except Exception:
        pass  # each league is read below either way
    for sp in sports:
        try:
            boards = boards_cached(sp, limit=16)
        except Exception:
            boards = {}
        if not isinstance(boards, dict):
            continue
        for gv in list(boards.values())[:16]:
            if not isinstance(gv, dict):
                continue
            board_ctx = gv.get("ctx") if isinstance(gv.get("ctx"), dict) else None
            props = [row for row in ui_guard.dict_rows(gv.get("rows"))
                     if row.get("market") not in TEAM_MARKETS and not row.get("alt")
                     and ui_guard.text(row.get("selection"), 120)]
            # Context goes on first: the check adds to it.
            props = [pm_ui.attach_board_context(row, board_ctx) for row in props]
            # A lineup reprice needs this game's total and spread, which aren't props.
            props = lineup_check.with_game_lines(
                props, gv.get("rows"), (gv.get("game") or {}).get("home_team"))
            if props:
                games += 1
                try:
                    props = _pm_auto_lineup(gv.get("id"), gv.get("pulled"), props)
                except Exception as exc:
                    core.log_fail("app.auto_lineup", exc)  # the board still shows as pulled
            found += props
    st.session_state["pm_auto_games"] = games
    return pm_ui.dedupe_rows(found)


_PM_LABELS = {
    "pm_league": "League", "pm_window": "Window", "pm_minhit": "Min hit rate",
    "pm_grade": "Matchup grade", "pm_odds": "Odds", "pm_sort": "Sort",
    "pm_r_window": "Window", "pm_venue": "Home / away", "pm_rest": "Rest",
    "pm_venue_filter": "Home / away", "pm_rest_filter": "Rest",
    "pm_mate": "Teammate",
    "pm_minutes": "Minutes",
    "pm_mate_mode": "With / without",
    "pm_mate_pick": "Teammate",
}


def _pm_choice(key, options, default):
    options = list(options)
    ui_guard.repair_choice_state(st.session_state, key, options, default)
    return st.segmented_control(_PM_LABELS.get(key, "Filter"), options,
                                key=key, required=True)


_PM_NARROW_PX = 800
_PM_HIT_MIN = {"Any": 0, "50%+": 50, "60%+": 60, "70%+": 70, "80%+": 80}


def _pm_scroll_reset():
    """Jump the main scroller to the top once, after Research opens or closes."""
    if not st.session_state.pop("pm_scroll_top", False):
        return
    with st.container(key="pm_scroll"):
        st.html(_PM_SCROLL_JS, unsafe_allow_javascript=True)


def _pm_query_flag(name):
    try:
        raw = st.query_params.get(name)
    except Exception:
        return ""
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    return str(raw or "")


def _pm_user_narrow():
    try:
        headers = st.context.headers
        ua = headers.get("User-Agent") or headers.get("user-agent") or ""
    except Exception:
        ua = ""
    ua = str(ua).lower()
    return any(tok in ua for tok in ("iphone", "ipod", "android", "mobile"))


def _pm_is_narrow():
    """True on a phone-width viewport. Query param wins, then the synced flag."""
    q = _pm_query_flag("pm_narrow")
    if q in ("1", "0"):
        return q == "1"
    if "pm_narrow" in st.session_state:
        return bool(st.session_state["pm_narrow"])
    narrow = _pm_user_narrow()
    st.session_state["pm_narrow"] = narrow
    return narrow


def _pm_set_narrow(flag):
    st.session_state["pm_narrow"] = bool(flag)


def _pm_narrow_sync():
    with st.container(key="pm_narrow_sync"):
        st.button("Phone layout", key="pm_narrow_yes", on_click=_pm_set_narrow, args=(True,))
        st.button("Desk layout", key="pm_narrow_no", on_click=_pm_set_narrow, args=(False,))
    st.html(_PM_NARROW_JS, unsafe_allow_javascript=True)


def _pm_hit_min(hit_pick):
    return _PM_HIT_MIN.get(hit_pick or "Any", 0)


def _pm_filter_fields(fav_only):
    """Form, matchup context, price, and starred-player filters. League has its own chips."""
    window = _pm_choice("pm_window", pm_ui.BOARD_WINDOWS, "L10")
    hit_pick = _pm_choice("pm_minhit", list(_PM_HIT_MIN), "Any")
    grade = _pm_choice("pm_grade", pm_ui.GRADE_FILTERS, "Any")
    odds = _pm_choice("pm_odds", pm_ui.ODDS_CHIPS, "Any")
    sort = _pm_choice("pm_sort", pm_ui.SORTS, "Hit rate")
    venue = _pm_choice("pm_venue_filter", pm_ui.VENUES, "All")
    rest = _pm_choice("pm_rest_filter", pm_ui.RESTS, "All")
    star_only = fav_only
    if not fav_only:
        ui_guard.repair_bool_state(st.session_state, "pm_star_only", False)
        star_only = st.toggle("Starred only", key="pm_star_only")
    return {
        "window": window or "L10",
        "min_hit": _pm_hit_min(hit_pick),
        "grade": grade or "Any",
        "odds": odds or "Any",
        "favorites_only": bool(star_only),
        "sort": sort or "Hit rate",
        "venue": venue or "All",
        "rest": rest or "All",
    }


def _pm_filters(fav_only=False):
    """Board filters: search, a Filters menu, and league chips. Laid out open, the
    filters pushed every prop off a computer screen, so they stay in the menu."""
    narrow = _pm_is_narrow()
    # League sits on the board as chips, so it isn't counted on the Filters button.
    active = pm_ui.active_filter_count(
        window=st.session_state.get("pm_window") or "L10",
        min_hit=_pm_hit_min(st.session_state.get("pm_minhit") or "Any"),
        grade=st.session_state.get("pm_grade") or "Any",
        odds=st.session_state.get("pm_odds") or "Any",
        sort=st.session_state.get("pm_sort") or "Hit rate",
        favorites_only=False if fav_only else bool(st.session_state.get("pm_star_only")),
        venue=st.session_state.get("pm_venue_filter") or "All",
        rest=st.session_state.get("pm_rest_filter") or "All",
    )
    active += len(st.session_state.get("pm_quick") or [])
    ui_guard.repair_text_state(st.session_state, "pm_q", "", 80)
    with st.container(key="pm_filters"):
        st.markdown(
            f'<div class="pm-narrow-flag" data-narrow="{"1" if narrow else "0"}" hidden></div>',
            unsafe_allow_html=True)
        label = "Filters" if not active else f"Filters ({active})"
        with st.container(key="pm_filterbar"):
            search_col, pop_col = st.columns([2.4, 1.15])
            with search_col:
                query = st.text_input("Search", key="pm_q", placeholder="Player or team",
                                      label_visibility="collapsed")
            with pop_col:
                with st.popover(label, width="stretch"):
                    quick_slot = st.container()
                    chosen = _pm_filter_fields(fav_only)
        with st.container(key="pm_leaguebar"):
            league = _pm_choice("pm_league", pm_ui.LEAGUES, "All")
    chosen = dict(chosen)
    chosen["league"] = league or "All"
    chosen["query"] = query or ""
    chosen["names"] = _pm_star_names()
    return chosen, quick_slot


def _pm_quick():
    """One-tap filters, first in the Filters menu. Returns filter_board flags."""
    labels = [label for _, label in pm_ui.QUICK_FILTERS]
    ui_guard.repair_choices_state(st.session_state, "pm_quick", labels, default=[])
    with st.container(key="pm_chips"):
        picked = st.pills("Quick filters", labels, selection_mode="multi", key="pm_quick",
                          label_visibility="collapsed", wrap=True)
    picked = set(picked or [])
    return {key: label in picked for key, label in pm_ui.QUICK_FILTERS}


def _pm_leg_key(row):
    try:
        return str(pk(row))
    except Exception:
        return pm_ui.row_id(row) if isinstance(row, dict) else ""


def _pm_in_slip(row):
    key = _pm_leg_key(row)
    legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
    return bool(key) and key in legs, key


def _pm_toggle_parlay(key, row):
    """+ Parlay writes the same slip the Slip & parlay view reads."""
    legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
    st.session_state["parlay"] = polymarket_combos.toggle_slip(
        legs, key, row, same_card=core.card_key,
        max_legs=ui_guard.MAX_PARLAY_LEGS, render=ui_guard.render_row)
    st.session_state.pop("poly_combo_result", None)


def _pm_open_slip():
    if DEMO:
        st.session_state["pm_demo_view"] = "slip"
        return
    _open_parlay()


def _pm_slip_back():
    st.session_state["pm_demo_view"] = st.session_state.get("pm_origin") or "board"
    if st.session_state["pm_demo_view"] not in ("board", "favorites", "tracker"):
        st.session_state["pm_demo_view"] = "board"


def _pm_clear_slip():
    st.session_state["parlay"] = {}
    st.session_state.pop("poly_combo_result", None)


def _pm_parlay_bar():
    legs = ui_guard.parlay_legs(st.session_state.get("parlay"))
    st.session_state["parlay"] = legs
    n = len(legs)
    if n < 1:
        return
    st.button(polymarket_combos.bar_label(n), key="pm_slip_jump",
              on_click=_pm_open_slip, width="stretch")


def _poly_secrets():
    try:
        return st.secrets
    except Exception:
        return {}


def _poly_creds():
    return polymarket_combos.resolve_credentials(
        os.environ, _poly_secrets(),
        st.session_state.get("polymarket_us_api_key"))


def _poly_markets():
    now = datetime.now(timezone.utc).timestamp()
    hit = st.session_state.get("_poly_mkts")
    if isinstance(hit, tuple) and len(hit) == 3 and now - (hit[0] or 0) < 300:
        return hit[1], hit[2]
    err = ""
    try:
        markets = polymarket_combos.fetch_markets(timeout=5, pages=8)
        if getattr(polymarket_combos.fetch_markets, "truncated", False):
            err = ("Showing the first 800 Polymarket sports markets; "
                   "some listings may be missing.")
    except Exception as exc:
        markets = []
        err = ("Polymarket US market list didn't load, so every leg is marked "
               "not listed instead of guessed.")
        try:
            core.log_fail("polymarket_combos.fetch", exc)
        except Exception:
            pass
    if not isinstance(markets, list):
        markets = []
    st.session_state["_poly_mkts"] = (now, markets[:800], err)
    return markets[:800], err


def polymarket_combo_panel(legs):
    """Send to Polymarket Combo. Shown once a slip has two or more legs."""
    legs = [leg for leg in (legs or []) if isinstance(leg, dict)]
    if len(legs) < 2:
        return
    markets, note = _poly_markets()
    creds = _poly_creds()
    report = polymarket_combos.plan(legs, markets, creds)
    sig = tuple((m.get("symbol"), m.get("side"), m.get("status")) for m in report["matches"])
    if st.session_state.get("poly_combo_sig") != sig:
        st.session_state["poly_combo_sig"] = sig
        st.session_state.pop("poly_combo_result", None)
    result = st.session_state.get("poly_combo_result")
    shown = result if isinstance(result, dict) else report
    st.markdown(polymarket_combos.card_html(shown, markets_note=note),
                unsafe_allow_html=True)
    if report["mode"] == "ready" and not (isinstance(result, dict) and result.get("ok")):
        if st.button("Build Polymarket Combo", key="poly_build", type="primary",
                     width="stretch"):
            with st.spinner("Creating the combo on Polymarket US…"):
                built = polymarket_combos.submit(legs, markets, creds)
            st.session_state["poly_combo_result"] = built
            st.rerun()
    st.caption("Copy the legs, then open Polymarket US to review them. This app does not place the order.")
    with st.container(key="pm_combo_copy"):
        st.code(polymarket_combos.checklist(legs, (shown.get("matches") or report["matches"])),
                language=None)
    link = shown.get("link") or polymarket_combos.COMBOS_HOME
    label = "Open this combo on Polymarket US" if isinstance(shown.get("combo"), dict) and shown["combo"].get("id") \
        else "Open Polymarket US combos"
    st.markdown(
        f'<a class="pm-link" href="{link}" target="_blank" rel="noopener noreferrer">{label}</a>',
        unsafe_allow_html=True)


def _pm_card_row(card, back="board"):
    """One prop. The whole card is a button that opens Research, and the + in its
    corner adds it to the parlay. Starring, tracking and Ask AI live in Research."""
    rid = card["id"]
    kid = hashlib.sha1(rid.encode()).hexdigest()[:10]
    with st.container(key=f"pmrow_{kid}"):
        st.markdown(pm_ui.card_html(card), unsafe_allow_html=True)
        st.button(f"Research {pm_ui.research_bar_title(card['row'])}", key=f"pm_go_{kid}",
                  width="stretch", on_click=_pm_open_row_from_board, args=(rid, back))
        on_slip, leg_key = _pm_in_slip(card["row"])
        with st.container(key=f"pmadd_{'on' if on_slip else 'off'}_{kid}"):
            st.button(f"{'Remove from' if on_slip else 'Add to'} parlay: {pm_ui.research_bar_title(card['row'])}",
                      key=f"pm_add_{kid}", on_click=_pm_toggle_parlay, args=(leg_key, card["row"]))


def _pm_card_actions(card, sample, back="board"):
    """The featured pick, with its own row of actions."""
    row = card["row"]
    rid = card["id"]
    kid = hashlib.sha1(rid.encode()).hexdigest()[:10]
    who = str(row.get("selection") or "")
    persist = (not sample) and (not DEMO)
    on_slip, leg_key = _pm_in_slip(row)
    st.markdown(pm_ui.hero_html(card), unsafe_allow_html=True)
    with st.container(key=f"btnrow_pm_{kid}"):
        a, b, c, d = st.columns(4)
        a.button("★" if card.get("starred") else "☆", key=f"pm_star_{kid}", width="content",
                 on_click=_pm_star_on, args=(who, persist), help="Star this player")
        b.button("Research", key=f"pm_go_{kid}", type="primary", width="content",
                 on_click=_pm_open_row_from_board, args=(rid, back))
        if sample or not SB_ON:
            slim = {k: row.get(k) for k in (
                "sport", "market", "selection", "player/team", "side", "point",
                "price", "book", "game", "best odds", "event_id", "team",
                "home_team", "away_team", "prob")}
            c.button("Track", key=f"pm_tr_{kid}", width="content",
                     on_click=_pm_track_row, args=(slim,))
        else:
            with c:
                placed_it(row, f"pm_{kid}")
        d.button("✓ Parlay" if on_slip else "+ Parlay", key=f"pm_parlay_{kid}",
                 type="primary" if on_slip else "secondary", width="content",
                 on_click=_pm_toggle_parlay, args=(leg_key, row))


def _pm_apply_lineup(rows):
    """Session copies from the last lineup check. Cached board rows stay put."""
    import lineup_check as lc
    overlay = st.session_state.get("pm_lineup_overlay")
    # A tap on the button and the scheduled check can both cover a game: newest wins.
    newer = {pm_ui.row_id(r): str(r.get("_lineup_at") or "") for r in rows
             if isinstance(r, dict) and r.get("_lineup_at")}
    if newer and isinstance(overlay, dict):
        overlay = {rid: hit for rid, hit in overlay.items()
                   if str(((hit or {}).get("ctx") or {}).get("feeds_at") or "") >= newer.get(rid, "")}
    return lc.overlay_rows(rows, overlay)


def _pm_lineup_bar(rows, sample, scope):
    """Check Team Lineup. Explore refreshes the filtered slate; Research, one game."""
    import lineup_check as lc
    key = lc.RESEARCH_KEY if scope == "research" else lc.EXPLORE_KEY
    bar = "pm_lineup_bar_research" if scope == "research" else "pm_lineup_bar_explore"
    with st.container(key=bar):
        clicked = st.button(
            lc.BUTTON_LABEL, key=key, width="stretch",
            help="Refresh who's starting, questionable, or out, then reprice these props.")
        if not sample:
            import lineup_auto
            checks = st.session_state.get("pm_auto_lineup") or {}
            if scope == "research":
                eid = rows[0].get("event_id") if rows else None
                line = lineup_auto.status_line([checks[eid]] if eid in checks else [], 1)
            else:
                line = lineup_auto.status_line(list(checks.values()),
                                               int(st.session_state.get("pm_auto_games") or 0))
            if line:
                st.caption(line)
    if clicked:
        with st.spinner("Checking lineups and repricing props…"):
            try:
                result = lc.check_lineup(
                    rows, demo=bool(sample or DEMO),
                    previous=st.session_state.get("pm_lineup_states"),
                    session=st.session_state)
            except Exception as exc:
                try:
                    core.log_fail("app.lineup_check", exc)
                except Exception:
                    pass
                result = lc.failed_result(
                    "Lineup check didn't finish. The board is unchanged.")
        result = dict(result or {})
        result["scope"] = scope
        st.session_state["pm_lineup_panel"] = result
        overlay = dict(st.session_state.get("pm_lineup_overlay") or {})
        if isinstance(result.get("overlay"), dict):
            overlay.update(result["overlay"])
        st.session_state["pm_lineup_overlay"] = overlay
        if isinstance(result.get("states"), dict) and result["states"]:
            states = dict(st.session_state.get("pm_lineup_states") or {})
            states.update(result["states"])
            st.session_state["pm_lineup_states"] = states
        st.rerun()
    panel = st.session_state.get("pm_lineup_panel")
    if isinstance(panel, dict) and panel.get("scope") == scope:
        html = pm_ui.lineup_panel_html(panel)
        if html:
            st.markdown(html, unsafe_allow_html=True)


def _pm_kalshi_scan(rows, sample):
    """Show Kalshi ladder flags from quotes already on the slate. Hidden when none."""
    if sample:
        quotes = []
        for r in rows or []:
            k = r.get("kalshi") if isinstance(r, dict) else None
            if isinstance(k, dict) and k.get("line") is not None:
                quotes.append(k)
    else:
        quotes = []
        sports = sorted({str(r.get("sport") or "") for r in rows or [] if isinstance(r, dict)})
        for sport in sports:
            if not sport:
                continue
            try:
                quotes.extend(core.kalshi_board(sport) or [])
            except Exception as exc:
                try:
                    core.log_fail("kalshi scan", exc)
                except Exception:
                    pass
    try:
        import kalshi_scanner
        html = kalshi_scanner.flags_html(kalshi_scanner.scan_quotes(quotes))
    except Exception:
        html = ""
    if html:
        st.markdown(html, unsafe_allow_html=True)


@st.fragment
def _pm_board(rows, sample, fav_only=False, back="board"):
    _pm_styles()
    kicker = "Favorites" if fav_only else "Explore"
    st.markdown(
        f'<div class="pm-head"><div>'
        f'<h2>{kicker}</h2><div class="sub">{"Props you starred, still on the board." if fav_only else "Tonight&#39;s props, graded and filterable."}</div></div></div>',
        unsafe_allow_html=True)
    if sample:
        sample_banner()
    _pm_narrow_sync()
    filt, quick_slot = _pm_filters(fav_only=fav_only)
    with quick_slot:
        quick = _pm_quick()
    cards = pm_ui.filter_board(
        rows, five_gate=quick["five_gate"], confirmed=quick["confirmed"],
        kalshi_ev=quick["kalshi_ev"], positive_ev=quick["positive_ev"],
        discrepancy=quick.get("discrepancy"), **filt)
    _pm_parlay_bar()
    if cards:
        st.markdown(pm_ui.board_summary_html(cards), unsafe_allow_html=True)
    if not cards:
        _pm_lineup_bar([], sample, "explore")
        if not rows:
            title = "No prop data loaded"
            body = ("The game schedule is available, but player-prop boards haven't loaded yet. "
                    "Open Games to pull the slate or try again after the next scheduled odds refresh.")
        else:
            title = "No props match these filters"
            body = ("Clear the hit-rate, matchup, venue, rest, or odds filters to see more props. "
                    "A blank result means no rows match this view—not that every bet is a bad bet.")
        st.markdown(pm_ui.empty_html(title, body), unsafe_allow_html=True)
        return
    # Picked from every match, not just the ones on screen, so sorting or a long
    # slate can't change which prop is called the top pick.
    top = pm_ui.top_card(cards)
    if top:
        _pm_card_actions(top, sample, back=back)
    passing, missed, out = pm_ui.board_groups([c for c in cards if not top or c["id"] != top["id"]])
    more = len(passing) - 23
    passing = passing[:23]
    _pm_card_grid(passing, "pass", back)
    if more > 0:
        st.caption(f"{more} more prop{'s' if more != 1 else ''} pass{'es' if more == 1 else ''} all 5 checks. "
                   "Pick a league or use Filters to see them.")
    # Fresh lineups and Kalshi flags sit between the picks and the rest, not above the first pick.
    _pm_lineup_bar([c["row"] for c in cards], sample, "explore")
    _pm_kalshi_scan(rows, sample)
    room = max(6, 23 - len(passing))
    good, dear = pm_ui.split_by_price(missed)
    for title, group, key, cap in (("Slight edge, not a play", good, "good", room),
                                   ("Price too high", dear, "miss", max(6, room - len(good))),
                                   ("Out or in doubt", out, "out", 6)):
        if not group:
            continue
        count = f"Showing {cap} of {len(group)}" if len(group) > cap else str(len(group))
        st.markdown(f'<div class="pm-more"><h3>{title}</h3><span>{count}</span></div>', unsafe_allow_html=True)
        _pm_card_grid(group[:cap], key, back)


def _pm_card_grid(cards, name, back):
    if not cards:
        return
    with st.container(key=f"pm_grid_{name}"):
        for i in range(0, len(cards), 2):
            for col, card in zip(st.columns(2), cards[i:i + 2]):
                with col:
                    _pm_card_row(card, back=back)


def _pm_nudge_line(step):
    cur = pm_ui._num(st.session_state.get("pm_line_off")) or 0.0
    cur = round(cur * 2) / 2
    st.session_state["pm_line_off"] = max(-8.0, min(8.0, cur + step))


def _pm_run_sim(row, line):
    """On-demand 50k prop sim, selectively deepened to 100k for close calls.
    A failed run does not reuse the posted-line sim."""
    saved = row.get("sim") if isinstance(row.get("sim"), dict) else {}
    if DEMO:
        if pm_ui.same_line(line, row.get("point")):
            sim = dict(saved)
            sim["runs"] = max(int(sim.get("runs") or 0), 100000)
            sim["src"] = sim.get("src") or "full rosters"
            return {"ok": True, "sim": sim,
                    "note": "Sample slate keeps the stored 100k read at the posted line."}
        return {"ok": False, "sim": None,
                "note": "The sample sim is only for the posted line."}
    sport = row.get("sport")
    if sport == "MLB":
        return _pm_run_mlb(row, line)
    if sport not in ("NBA", "NHL", "NFL"):
        return {"ok": False, "sim": None,
                "note": "Full-roster sim covers NBA, NHL, and NFL. MLB uses the plate-appearance sim."}
    try:
        import copy
        sim_mod = _load_bsim()
        trial = copy.deepcopy(row)
        if line is not None:
            trial["point"] = line
        game = str(trial.get("game") or "")
        away, home = "", ""
        if " @ " in game:
            away, home = [p.strip() for p in game.split(" @ ", 1)]
        home = trial.get("home_team") or home
        away = trial.get("away_team") or away
        def _price():
            # Standard on-demand pricing starts at 50k. The engine selectively
            # deepens close calls to 100k when the estimated edge is near the
            # decision boundary, avoiding 100k arrays for every slider move.
            return sim_mod.engine.prop_checks(sport, [trial], home, away,
                                              n=50000, deep=100000)
        n, played = _capture_sim_run(sim_mod.engine, _price)
        dists = _bundles_from_R(sim_mod, played, trial.get("selection") or trial.get("player/team"))
        if n and isinstance(trial.get("rsim"), dict):
            actual_runs = int(trial["rsim"].get("runs") or 0)
            run_label = f"{actual_runs:,} full-roster runs"
            return {"ok": True, "sim": trial["rsim"], "dists": dists,
                    "note": f"{run_label} for this line"
                            + (" (deepened for a close call)." if actual_runs > 50000 else ".")}
        return {"ok": False, "sim": None, "dists": dists,
                "note": "No matching lineup in the sim for this line."}
    except Exception as exc:
        try:
            core.log_fail("app.pm_sim", exc)
        except Exception:
            pass
        return {"ok": False, "sim": None, "note": "The sim didn't finish for this line."}


def _pm_run_mlb(row, line):
    """MLB plate-appearance sim. The NBA/NHL/NFL engine does not cover baseball."""
    try:
        import copy
        _load_bsim()
        from bsim import mlb_props
        trial = copy.deepcopy(row)
        if line is not None:
            trial["point"] = line
        ctx = trial.get("ctx") if isinstance(trial.get("ctx"), dict) else {}
        game = str(trial.get("game") or "")
        away, home = "", ""
        if " @ " in game:
            away, home = [p.strip() for p in game.split(" @ ", 1)]
        home = trial.get("home_team") or trial.get("home") or home
        away = trial.get("away_team") or trial.get("away") or away
        n = mlb_props.prop_checks([trial], ctx, home, away, n=100000)
        if n and isinstance(trial.get("rsim"), dict):
            return {"ok": True, "sim": trial["rsim"],
                    "note": "MLB plate-appearance sim for this line."}
        return {"ok": False, "sim": None,
                "note": "MLB sim needs tonight's lineup and probable starters. No fresh run."}
    except Exception as exc:
        try:
            core.log_fail("app.pm_sim_mlb", exc)
        except Exception:
            pass
        return {"ok": False, "sim": None, "note": "The MLB sim didn't finish for this line."}


def _capture_sim_run(engine_mod, fn):
    """Run fn while remembering the last engine.run result. Always restores run.

    prop_checks keeps the trial arrays inside the run and only stamps a
    summary. Wrapping run (and putting it back) reads those trials without
    editing the simulator. A busy lock skips the capture; the summary still prices.
    """
    import threading
    # On the engine module, not this function: app.py is executed again on every
    # rerun, so a lock kept here would be a new one each time and two sessions
    # could both wrap run, leaving a stale wrapper behind.
    lock = vars(engine_mod).setdefault("_capture_lock", threading.Lock())
    owner = threading.get_ident()
    captured = {}
    if not lock.acquire(blocking=False):
        return fn(), None
    orig = engine_mod.run
    def wrapped(*args, **kwargs):
        result = orig(*args, **kwargs)
        # Another session's game can go through this wrapper too. Not ours to keep.
        if isinstance(result, dict) and threading.get_ident() == owner:
            captured["R"] = result
        return result
    engine_mod.run = wrapped
    try:
        return fn(), captured.get("R")
    finally:
        engine_mod.run = orig
        lock.release()


def _bundles_from_R(sim_mod, played, name):
    if not isinstance(played, dict) or not name:
        return {}
    try:
        people = sim_mod.engine.players(played)
    except Exception:
        return {}
    want = sim_mod.common.norm(name)
    for item in people or []:
        if not (isinstance(item, (list, tuple)) and len(item) >= 4 and isinstance(item[2], dict)):
            continue
        if sim_mod.common.norm(item[2].get("n")) != want:
            continue
        stats = item[3] if isinstance(item[3], dict) else None
        return prop_slider.bundle_from_stats(stats) if isinstance(stats, dict) else {}
    return {}


def _trial_key(row):
    row = row if isinstance(row, dict) else {}
    return (
        str(row.get("sport") or ""),
        str(row.get("selection") or row.get("player/team") or "").strip().lower(),
        str(row.get("event_id") or row.get("game") or ""),
    )


def _remember_trials(row, dists):
    bag = dict(st.session_state.get("pm_trial_cache") or {})
    # A new run replaces the old one. If it brought no trials, the slider goes
    # back to the saved summary instead of quoting the previous run.
    bag.pop(_trial_key(row), None)
    if isinstance(dists, dict) and dists:
        bag[_trial_key(row)] = dists
    if len(bag) > 24:
        for old in list(bag)[:-24]:
            bag.pop(old, None)
    st.session_state["pm_trial_cache"] = bag


def _slider_point(row):
    """A prop's line. Anytime TD posts none: it is over half a touchdown."""
    point = pm_ui._num(row.get("point"))
    return 0.5 if point is None and row.get("market") == "Anytime TD" else point


def _dist_for_stat(rows, row, stat_id, live_sim, live_line, posted):
    """Trial histogram when this game was simulated, else the saved summary, else none."""
    cache = st.session_state.get("pm_trial_cache") or {}
    found = cache.get(_trial_key(row)) if isinstance(cache, dict) else None
    packed = found.get(stat_id) if isinstance(found, dict) else None
    if isinstance(packed, dict) and (packed.get("counts") or packed.get("trials") or packed.get("values")):
        return dict(packed, kind="trials")
    host = None
    # The open bet first: its Under and Over were simulated separately.
    for candidate in [row] + pm_ui.siblings(rows, row):
        if prop_slider.stat_id_for_market(candidate.get("market")) == stat_id:
            host = candidate
            break
    if host is None:
        return {"kind": "none"}
    sm = host.get("sim") if isinstance(host.get("sim"), dict) else {}
    anchor = _slider_point(host)
    side = host.get("side") or "Over"
    same = pm_ui.row_id(host) == pm_ui.row_id(row)
    if same and isinstance(live_sim, dict) and live_sim:
        sm = live_sim
        if not posted and live_line is not None:
            anchor = live_line
    if isinstance(sm, dict) and (sm.get("counts") or sm.get("trials") or sm.get("values")):
        if sm.get("counts"):
            return dict(sm, kind="trials")
        built = prop_slider.pack_counts(sm.get("trials") if sm.get("trials") is not None else sm.get("values"))
        if built:
            return built
    if not isinstance(sm, dict) or (sm.get("prob") is None and sm.get("median") is None and sm.get("mean") is None):
        return {"kind": "none"}
    return {
        "kind": "summary",
        "stat": stat_id,
        "sport": row.get("sport"),
        "median": sm.get("median"),
        "mean": sm.get("mean"),
        "p10": sm.get("p10"),
        "p90": sm.get("p90"),
        "prob": sm.get("prob"),
        "side": side,
        "anchor": anchor,
        "runs": sm.get("runs"),
    }


def _book_line_for(rows, row, stat_id):
    for candidate in [row] + pm_ui.siblings(rows, row):
        if prop_slider.stat_id_for_market(candidate.get("market")) != stat_id:
            continue
        line = _slider_point(candidate)
        if line is not None:
            return line
    return None


def _margin_slider(teams, dist_for, posted_for, price_for, key_prefix, sport):
    """Moneyline and spread on one slider: pick a team, then how much it has to win by."""
    teams = [t for t in teams if t]
    if len(set(teams)) != 2 or not prop_slider.margin_options(sport) \
            or all(dist_for(t).get("kind") == "none" for t in teams):
        return
    st.markdown("**Moneyline slider**")
    st.caption("Start at the moneyline. Slide right for winning by more, left for getting points.")
    team_key = f"{key_prefix}_mlteam"
    ui_guard.repair_choice_state(st.session_state, team_key, teams, teams[0])
    with st.container(key=f"{key_prefix}_ml_simstat"):
        team = st.segmented_control("Team", teams, key=team_key, label_visibility="collapsed", required=True)
    team = team if team in teams else teams[0]
    opts = prop_slider.margin_options(sport, posted_for(team))
    line_key = f"{key_prefix}_mlline_{teams.index(team)}"
    ui_guard.repair_choice_state(st.session_state, line_key, opts, 0.0)
    with st.container(key=f"{key_prefix}_ml_simslide"):
        line = st.select_slider("Win margin", opts, key=line_key, label_visibility="collapsed",
                                format_func=prop_slider.margin_label)
    at = opts.index(line)
    easier, harder = button_row(f"{key_prefix}_ml_step")
    easier.button("← Easier", key=f"{key_prefix}_ml_dn", width="stretch", disabled=at == 0,
                  on_click=_set_line, args=(line_key, opts[max(0, at - 1)]))
    harder.button("Harder →", key=f"{key_prefix}_ml_up", width="stretch", disabled=at == len(opts) - 1,
                  on_click=_set_line, args=(line_key, opts[min(len(opts) - 1, at + 1)]))
    st.markdown(prop_slider.quote_html(prop_slider.margin_quote(
        dist_for(team), team, line, price_for(team, line))), unsafe_allow_html=True)


def _board_margin_slider(rows, teams, key_prefix, sport):
    """The moneyline slider from a pulled board: no new sim, no odds pull."""
    main = [r for r in rows or [] if isinstance(r, dict) and r.get("market") in ("Moneyline", "Spread")]

    def posted_for(team):
        return next((pm_ui._num(r.get("point")) for r in main
                     if r["market"] == "Spread" and r.get("side") == team and not r.get("alt")), None)

    def price_for(team, line):
        for r in main:
            at = 0.0 if r["market"] == "Moneyline" else pm_ui._num(r.get("point"))
            if r.get("side") == team and at == line:
                return pm_ui._num(r.get("price"))
        return None
    _margin_slider(teams, lambda team: prop_slider.margin_from_board(main, team, sport),
                   posted_for, price_for, key_prefix, sport)


def _sim_calibrate(share, key):
    """Raw over share -> the calibrated chance the sim card shows for that stat."""
    return _load_bsim().dfs.calibrate(share, key)


def _slider_specs(sport, dist_for, book_for):
    """Stats worth a chip: a posted line, or a main stat this game's sim has."""
    return tuple(s for s in prop_slider.stats_for(sport) if book_for(s["id"]) is not None
                 or (not prop_slider.is_extra(s["id"])
                     and prop_slider.kind_of(dist_for(s["id"])) != "none"))


def _prop_line_slider(dist_for, book_for, key_prefix, default_label="Points", sport=None, who=""):
    """Stat chips plus a threshold slider. Hit % updates from dist_for, no new sim.

    who keeps each player's dragged line to that player."""
    labels = [spec["label"] for spec in _slider_specs(sport, dist_for, book_for)]
    if not labels:
        return
    default_label = default_label if default_label in labels else labels[0]
    stat_key = f"{key_prefix}_stat"
    ui_guard.repair_choice_state(st.session_state, stat_key, labels, default_label)
    with st.container(key=f"{key_prefix}_simstat"):
        pick = st.segmented_control(
            "Stat", labels, key=stat_key, label_visibility="collapsed", required=True)
    if pick not in labels:
        pick = default_label
    spec = prop_slider.spec_by_label(pick) or prop_slider.STATS[0]
    dist = dist_for(spec["id"]) or {"kind": "none"}
    book = book_for(spec["id"])
    lo, hi, step, default = prop_slider.slider_bounds(dist, book, spec["id"])
    tag = hashlib.sha1(str(who).encode()).hexdigest()[:8]
    line_key = f"{key_prefix}_line_{spec['id']}_{tag}"
    # Streamlit drops a widget key on any run that does not draw that widget.
    # Switching Points -> Threes -> Points would otherwise snap the thumb back
    # to the book line while the card still priced the line from the last drag.
    kept_key = f"{key_prefix}_kept_lines"
    kept = st.session_state.get(kept_key)
    if not isinstance(kept, dict):
        kept = {}
    kept_id = f"{tag}:{spec['id']}"
    remembered = kept.get(kept_id, default)
    if line_key not in st.session_state:
        st.session_state[line_key] = remembered
    ui_guard.repair_slider_state(st.session_state, line_key, lo, hi, default, step)
    shown = st.session_state.get(line_key, default)
    st.caption("Move the threshold to see how the estimated Over chance and model fair odds change. This does not change the sportsbook's posted line.")
    with st.container(key=f"{key_prefix}_simslide"):
        chosen = st.slider(
            f"{spec['label']} line", min_value=float(lo), max_value=float(hi),
            value=float(shown), step=float(step), key=line_key,
            label_visibility="collapsed")
    if book is not None:
        st.caption(f"Testing {spec['label']} at {prop_slider.fmt_num(chosen)} · "
                   f"{prop_slider.versus(chosen, book)}")
    else:
        st.caption(f"Testing {spec['label']} at {prop_slider.fmt_num(chosen)} · "
                   "No posted line is available for comparison.")
    minus, plus = button_row(f"{key_prefix}_simstep")
    minus.button(f"− {step:g}", key=f"{key_prefix}_sim_dn", width="stretch",
                 disabled=chosen <= lo, on_click=_nudge_line, args=(line_key, -step, lo, hi, step),
                 help="Lower the selected threshold by one step.")
    plus.button(f"+ {step:g}", key=f"{key_prefix}_sim_up", width="stretch",
                disabled=chosen >= hi, on_click=_nudge_line, args=(line_key, step, lo, hi, step),
                help="Raise the selected threshold by one step.")
    kept.pop(kept_id, None)
    kept[kept_id] = chosen
    for old in list(kept)[:-60]:
        kept.pop(old, None)
    st.session_state[kept_key] = kept
    st.markdown(prop_slider.quote_html(
        prop_slider.quote(dist, chosen, book_line=book, stat=spec["label"],
                          calibrate=_sim_calibrate)),
        unsafe_allow_html=True)


def _pm_accuracy_rows():
    """Graded props_outcomes for the historical accuracy pill. Cached 10 min."""
    if DEMO or not SB_ON:
        return []

    def fetch():
        try:
            return core._paged("props_outcomes", {
                "select": "sport,market,side,result",
                "result": "in.(win,loss)",
                "order": "commence_time.desc,pick_key.asc",
            }, cap=4000, window=True) or []
        except Exception as exc:
            try:
                core.log_fail("app.pm_accuracy", exc)
            except Exception:
                pass
            return []
    return _session_memo(("pm_accuracy",), 600, fetch)


def _pm_espn_path(sport):
    return (SPORTS.get(sport) or (None, None))[1]


def _pm_athlete_id(row, name=None):
    sport = row.get("sport") if isinstance(row, dict) else None
    espn = _pm_espn_path(sport)
    ctx = row.get("ctx") if isinstance(row, dict) and isinstance(row.get("ctx"), dict) else {}
    who = name or (row.get("selection") if isinstance(row, dict) else "")
    if not espn or not ctx or not who:
        return None, espn
    try:
        ix = core.player_index(espn, ctx)
        hit = ix.get(core.pkey(who))
        return (hit[0] if hit else None), espn
    except Exception:
        return None, espn


def _pm_season_log(row, name=None):
    aid, espn = _pm_athlete_id(row, name)
    if not aid or not espn:
        return []
    try:
        import model as _model
        log = _model.season_log(espn, aid)
        if log:
            return log
    except Exception:
        pass
    try:
        return core.gamelog(espn, aid) or []
    except Exception:
        return []


def _pm_enrich_research_row(row, rows, sample):
    """Attach a full stored game log (minutes, rest, teammate flags) for research.

    Sample slates already carry pm_games. Live boards keep last-10 pairs, so
    research loads the cached ESPN/season log and degrades to those pairs.
    """
    row = dict(row) if isinstance(row, dict) else {}
    existing = pm_ui.games_of(row)
    rich = any(g.get("home") is not None or g.get("minutes") is not None for g in existing)
    if sample or rich:
        games = existing
    else:
        log = _pm_season_log(row)
        games = prop_lab.logs_to_pm_games(
            log, row.get("market"), core.stat_value, opp_abbr=pm_ui._opp_abbr(row)
        ) if log else existing
    mates = prop_lab.roster_teammates(rows, row)
    if not sample and mates and games:
        logs = {}
        for mate in mates[:12]:
            got = _pm_season_log(row, mate["name"])
            if got:
                logs[mate["name"]] = got
        if logs:
            games = prop_lab.attach_teammate_flags(games, logs)
    row["pm_games"] = games
    row["_pm_mates"] = mates
    row = _pm_refresh_kalshi_row(row, sample)
    return row


def _pm_refresh_kalshi_row(row, sample):
    """Live ticker refresh + orderbook walk when a Kalshi card is opened.

    Failures leave the board quote in place. Sample slates skip the network.
    """
    row = dict(row) if isinstance(row, dict) else {}
    quote = row.get("kalshi") if isinstance(row.get("kalshi"), dict) else None
    if sample or not quote or not quote.get("ticker"):
        return row
    ticker = quote.get("ticker")
    try:
        import kalshi_client
        import pricing
        live = kalshi_client.fetch_market(ticker)
        if isinstance(live, dict) and (live.get("yes_ask") or live.get("no_ask")):
            action = str(quote.get("action") or "YES").upper()
            ask = live.get("yes_ask") if action == "YES" else live.get("no_ask")
            depth = live.get("yes_depth") if action == "YES" else live.get("no_depth")
            if ask:
                refreshed = kalshi_client._order(live, action, ask, depth)
                refreshed["model_p"] = quote.get("model_p")
                refreshed["entry"] = kalshi_client.quote_entry_plan(
                    refreshed, quote.get("model_p"))
                refreshed["settlement_note"] = kalshi_client.settlement_warning(live, row)
                refreshed["market_url"] = kalshi_client.market_url(ticker)
                quote = {**quote, **refreshed, "stale": False}
        book = kalshi_client.fetch_orderbook(ticker)
        if book:
            action = str(quote.get("action") or "YES").upper()
            levels = kalshi_client.ask_levels_from_book(book, action)
            stake = 20.0
            ask = quote.get("ask") or ((quote.get("ask_cents") or 0) / 100.0)
            contracts = pricing.contracts_for_stake(stake, ask) if ask else 1.0
            taker_rate, _, _ = pricing.series_fee_rates(
                quote.get("fee_type"), quote.get("fee_multiplier"))
            fair = quote.get("model_p")
            walk = kalshi_client.walk_orderbook(
                levels, action, contracts, fair, 0.0,
                lambda price, n: pricing.kalshi_fee(price, n, taker_rate))
            quote = dict(quote)
            quote["book"] = book
            quote["walk"] = walk
        row["kalshi"] = quote
    except Exception as exc:
        try:
            core.log_fail("research kalshi refresh", exc)
        except Exception:
            pass
    return row


def _pm_mate_market_rows(rows, row):
    """Teammate Points/Rebounds/Assists (or sport keys) with posted lines."""
    keys = prop_lab.KEY_MARKETS.get(row.get("sport"), ("Points", "Rebounds", "Assists"))
    me = str(row.get("selection") or "").strip().lower()
    team = str(row.get("team") or row.get("abbr") or "").strip().lower()
    out = []
    for other in rows or []:
        if not isinstance(other, dict) or other.get("event_id") != row.get("event_id"):
            continue
        who = str(other.get("selection") or "").strip()
        if not who or who.lower() == me:
            continue
        other_team = str(other.get("team") or other.get("abbr") or "").strip().lower()
        if team and other_team and other_team != team:
            continue
        if other.get("market") not in keys:
            continue
        if str(other.get("side") or "Over") not in ("Over", "Yes"):
            continue
        out.append(other)
    return out


def _pm_open_kalshi(row):
    """Copy ticker/side/ask and open Kalshi. Safe no-op when the row has no contract."""
    quote = row.get("kalshi") if isinstance(row, dict) else None
    if not isinstance(quote, dict) or not quote.get("ticker"):
        return
    ticker = str(quote.get("ticker"))
    action = str(quote.get("action") or "YES")
    cents = quote.get("ask_cents")
    text = f"{ticker} {action} {cents}¢" if cents is not None else f"{ticker} {action}"
    try:
        import kalshi_client
        url = quote.get("market_url") or kalshi_client.market_url(
            ticker, quote.get("event_ticker"))
    except Exception:
        url = "https://kalshi.com/markets"
    if st.button("Copy ticker and open Kalshi", key=f"pm_kx_open_{ticker}", width="stretch"):
        st.session_state["pm_kx_clip"] = text
        try:
            st.components.v1.html(
                f"""<script>
                const text = {text!r};
                const url = {url!r};
                if (navigator.clipboard) navigator.clipboard.writeText(text);
                if (window.BBA && window.BBA.kalshi) window.BBA.kalshi(text, url);
                else window.open(url, "_blank");
                </script>""",
                height=0,
            )
        except Exception:
            pass
        st.caption(f"Copied {text}. Opening Kalshi…")


@st.fragment
def _pm_research(rows, row, sample, back=None):
    _pm_styles()
    back = back or st.session_state.get("pm_origin") or "board"
    sibs = pm_ui.siblings(rows, row)
    labels, ids = [], []
    if len(sibs) > 1:
        for r in sibs:
            lab = f"{r.get('side') or 'Over'} {pm_ui.fmt_line(r.get('point'))} {r.get('market') or ''}".strip()
            if lab in labels:
                lab = f"{lab} · {str(r.get('book') or '')[:12]}"
            labels.append(lab)
            ids.append(pm_ui.row_id(r))
        current = pm_ui.row_id(row)
        default = labels[ids.index(current)] if current in ids else labels[0]
        ui_guard.repair_choice_state(st.session_state, "pm_mkt", labels, default)
        pick = st.session_state.get("pm_mkt")
        if pick in labels:
            chosen = pm_ui.find_row(rows, ids[labels.index(pick)])
            if chosen:
                row = chosen
    rid = pm_ui.row_id(row)
    if st.session_state.get("pm_mkt_id") != rid:
        st.session_state["pm_mkt_id"] = rid
        st.session_state["pm_line_off"] = 0.0
    off = pm_ui._num(st.session_state.get("pm_line_off")) or 0.0
    base = pm_ui._num(row.get("point")) or 0.0
    shown = max(0.0, round(base + float(off), 2))
    back_label = "← Favorites" if back == "favorites" else "← Board"
    with st.container(key="pm_backbar"):
        bcol, tcol = st.columns([1, 2.6], vertical_alignment="center")
        bcol.button(back_label, key="pm_back", on_click=_pm_close_row, width="content")
        tcol.markdown(
            f'<div class="pm-back-title">{pm_ui.esc(pm_ui.research_bar_title(row, shown))}</div>',
            unsafe_allow_html=True)
    if labels:
        pick = st.segmented_control("Market", labels, key="pm_mkt", required=True)
        if pick in labels:
            chosen = pm_ui.find_row(rows, ids[labels.index(pick)])
            if chosen:
                row = chosen
    row = _pm_enrich_research_row(row, rows, sample)
    ui_guard.repair_slider_state(st.session_state, "pm_line_off", -8.0, 8.0, 0.0, 0.5)
    base = pm_ui._num(row.get("point")) or 0.0
    shown_off = pm_ui._num(st.session_state.get("pm_line_off")) or 0.0
    shown_line = max(0.0, round(base + float(shown_off), 2))
    # The header and chart need the line, window and splits, which are widgets
    # below them, so their spots are held first and filled once those are read.
    split = st.container(key="pm_split")
    left, right = split.columns([1.25, 1])
    with left:
        head_slot = st.container()
        action_slot = st.container()
        a_line, mid, b_line = button_row("pm_line_step", 3)
        a_line.button("− 0.5", key="pm_dn", on_click=_pm_nudge_line, args=(-0.5,), width="stretch")
        mid.markdown(
            f'<div class="line-now"><b>{pm_ui.esc(str(row.get("side") or "Over"))} {shown_line:g}</b>'
            f'{pm_ui.esc(row.get("market") or "")}</div>', unsafe_allow_html=True)
        b_line.button("+ 0.5", key="pm_up", on_click=_pm_nudge_line, args=(0.5,), width="stretch")
        with st.container(key="pm_line_slider"):
            off = st.slider("Line adjust", -8.0, 8.0, 0.0, 0.5, key="pm_line_off",
                            label_visibility="collapsed")
        line = max(0.0, round(base + float(off or 0), 2))
        window = _pm_choice("pm_r_window", pm_ui.WINDOWS, "L10") or "L10"
        chart_slot = st.container()
        games_all = pm_ui.games_of(row)
        rich = any(g.get("home") is not None or g.get("minutes") is not None
                   or g.get("mates") for g in games_all)
        venue, rest, mate, h2h = "All", "All", "All", False
        mate_name, mate_mode, minutes = "", "All", "All"
        mates = row.get("_pm_mates") or prop_lab.roster_teammates(rows, row)
        if rich or mates:
            with st.expander("Situational splits", expanded=False):
                venue = _pm_choice("pm_venue", pm_ui.VENUES, "All") or "All"
                rest = _pm_choice("pm_rest", prop_lab.RESEARCH_RESTS, "All") or "All"
                floors = prop_lab.minutes_floors_for(row.get("sport"))
                if prop_lab.sample_minutes_floor_ok(games_all):
                    minutes = _pm_choice("pm_minutes", floors, "All") or "All"
                ui_guard.repair_bool_state(st.session_state, "pm_h2h", False)
                h2h = st.toggle("Head-to-head vs opponent", key="pm_h2h")
                if mates:
                    labels_m = ["All"] + [
                        (f"{m['name']} (OUT)" if m.get("out") else m["name"]) for m in mates]
                    ui_guard.repair_choice_state(st.session_state, "pm_mate_pick", labels_m, "All")
                    pick_m = st.selectbox("Teammate", labels_m, key="pm_mate_pick")
                    if pick_m and pick_m != "All":
                        mate_name = pick_m.replace(" (OUT)", "")
                        mate_mode = _pm_choice("pm_mate_mode", ("All", "With", "Without"), "Without") or "Without"
                elif any(g.get("mate") for g in games_all):
                    mate = _pm_choice("pm_mate", ("All", "On", "Off"), "All") or "All"
                    mate_name = str(games_all[0].get("mate") or "")
                    mate_mode = {"On": "With", "Off": "Without"}.get(mate, "All")
        else:
            st.caption("Home, rest, minutes, and teammate splits show up when the saved log has them. "
                       "The chart still uses every result on the card.")
    opp = pm_ui._opp_abbr(row)
    picked = prop_lab.filter_research_games(
        games_all, window=window, venue=venue, rest=rest, minutes=minutes,
        teammate=mate_name, teammate_mode=mate_mode, h2h=h2h, opp=opp)
    splits = (venue != "All" or rest != "All" or minutes != "All"
              or (mate_name and mate_mode != "All") or (bool(h2h) and window != "H2H"))
    summary = pm_ui.window_summary(row, picked, line, window, row.get("side"), splits=splits)
    scratch = dict(row)
    scratch["pm_games"] = picked
    scratch["_posted_point"] = row.get("point")
    scratch["point"] = line
    graded = pm_ui.matchup_grade(scratch, window=window or "L10", line=line,
                                 use_form=not splits)
    rid = pm_ui.row_id(row)
    cache_key = pm_ui.sim_cache_key(rid, line)
    cached = (st.session_state.get("pm_sim_cache") or {}).get(cache_key) or {}
    posted = pm_ui.same_line(line, row.get("point"))
    compare = False
    sim = {}
    note = ""
    if cached.get("ok") and isinstance(cached.get("sim"), dict):
        sim, note, compare = cached["sim"], cached.get("note") or "", True
    elif cached and not cached.get("ok"):
        note = cached.get("note") or "The sim didn't finish for this line."
    elif posted and isinstance(row.get("sim"), dict):
        sim, compare = row["sim"], True
    elif not posted:
        note = "Run the 100k sim to price this adjusted line."
    sim_p = pm_ui.as_percent(sim.get("prob")) if compare else None
    l5 = pm_ui.board_hit(row, "L5", line=line)
    l10 = pm_ui.board_hit(row, "L10", line=line)
    scored = prop_lab.bet_score(row, hit_l5=l5, hit_l10=l10, matchup_score=graded.get("score"),
                                games=games_all, line=line)
    acc = prop_lab.market_accuracy(_pm_accuracy_rows(), row.get("sport"), row.get("market"),
                                   row.get("side"))
    if sample and (not acc or not acc.get("n")):
        acc = {"label": "Historical accuracy: sample slate has no graded board history",
               "rate": None, "small": True, "n": 0}
    head_slot.markdown(pm_ui.research_head(
        row, line, summary, grade=graded.get("grade"),
        bet_score=scored.get("score"), accuracy_html=prop_lab.accuracy_html(acc)),
                       unsafe_allow_html=True)
    who = str(row.get("selection") or "")
    slip_row = dict(row)
    slip_row["point"] = line
    on_slip, leg_key = _pm_in_slip(slip_row)
    # Star, Track and Parlay sit right under the header, not three screens down.
    with action_slot:
        _pm_parlay_bar()
        with st.container(key="btnrow_pm_research"):
            a, b, c = st.columns(3)
            starred = any(x.lower() == who.lower() for x in _pm_star_names())
            a.button("★ Starred" if starred else "☆ Star",
                     key="pm_star_research", on_click=_pm_star_on,
                     args=(who, (not sample) and (not DEMO)), width="stretch")
            if sample or not SB_ON:
                slim = {k: row.get(k) for k in (
                    "sport", "market", "selection", "player/team", "side", "point",
                    "price", "book", "game", "best odds", "event_id", "team",
                    "home_team", "away_team", "prob")}
                slim["point"] = line
                b.button("Track", key="pm_track_research", on_click=_pm_track_row, args=(slim,),
                         width="stretch")
            else:
                with b:
                    placed_it(row, "pm_research")
            c.button("✓ Parlay" if on_slip else "+ Parlay", key="pm_parlay_research",
                     type="primary" if signals.effective_verdict(row) == "PLAY" else "secondary",
                     width="stretch",
                     on_click=_pm_toggle_parlay, args=(leg_key, slip_row))
    with right:
        st.markdown(pm_ui.chance_html(row, sim_p, line=line, posted=posted)
                    + (pm_ui.both_sides_html(row, graded.get("grade") if not splits else None) if posted else "")
                    + pm_ui.gates_html(row), unsafe_allow_html=True)
        prop_chat.render(
            row, line=line, window=window, summary=summary,
            sim=sim if compare else None, graded=graded, allow_live=not DEMO)
    with chart_slot:
        st.markdown(pm_ui.chart_html(picked, line, row.get("side"), row.get("market") or ""),
                    unsafe_allow_html=True)
        if splits:
            st.markdown(
                f'<div class="pm-split-read">{pm_ui.esc(prop_lab.split_readout(summary, len(picked)))}</div>',
                unsafe_allow_html=True)
            on = [x for x in (
                venue if venue != "All" else "", rest if rest != "All" else "",
                f"{minutes} min" if minutes != "All" else "",
                f"{mate_mode.lower()} {mate_name}" if mate_name and mate_mode != "All" else "",
                "head-to-head" if h2h else "") if x]
            st.caption(f"Split on: {', '.join(on)}.")
    with st.container(key="pm_deep"):
        price_col, sim_col = st.columns(2)
        with price_col:
            st.markdown(pm_ui.prices_html(row, sim_p, compare=compare and posted),
                        unsafe_allow_html=True)
            _pm_open_kalshi(row)
            other = next((r for r in (sibs or []) if r.get("side") != row.get("side")
                          and r.get("market") == row.get("market")), None)
            shop = prop_lab.line_shop_table(row, other)
            st.markdown(prop_lab.line_shop_html(shop), unsafe_allow_html=True)
            gap = prop_lab.discrepancy_info(row, other)
            if gap.get("label"):
                st.caption(gap["label"])
        with sim_col:
            st.markdown(pm_ui.sim_html(sim, line, note), unsafe_allow_html=True)
            if st.button("Run 100k sim", key=f"pm_run_{hashlib.sha1(cache_key.encode()).hexdigest()[:8]}",
                         type="primary"):
                with st.spinner("Playing the game 100,000 times…"):
                    out = _pm_run_sim(row, line)
                _remember_trials(row, out.get("dists") if isinstance(out, dict) else None)
                bag = dict(st.session_state.get("pm_sim_cache") or {})
                bag[cache_key] = out
                st.session_state["pm_sim_cache"] = bag
                st.rerun()
            st.markdown(pm_ui.grade_html(graded), unsafe_allow_html=True)

    def _dist(stat_id):
        return _dist_for_stat(rows, row, stat_id, sim if compare else None, line, posted)

    def _book(stat_id):
        return _book_line_for(rows, row, stat_id)
    _sim_stats = _slider_specs(row.get("sport"), _dist, _book)
    if _sim_stats:
        st.caption(f"Sim line for {', '.join(s['label'].lower() for s in _sim_stats)}. "
                   "Dragging it reprices the hit rate from this game's simulations. "
                   "The chart still follows the game-log line above.")
    _prop_line_slider(
        _dist, _book, "pms",
        prop_slider.label_for(prop_slider.stat_id_for_market(row.get("market"))) or "Points",
        sport=row.get("sport"),
        who="|".join(_trial_key(row)),
    )
    _peers = pm_ui.same_game_peers(rows, row, window=window, limit=4)
    if _peers:
        with st.expander("👥 Compare other players in this game", expanded=False):
            st.caption("Same game, market, and side. Each player is shown against their own posted line; these are historical comparisons, not shared-line predictions.")
            st.markdown(pm_ui.peer_compare_html(_peers), unsafe_allow_html=True)
    _pm_correlated_panel(rows, row, games_all, line, sample)
    try:
        import ui_bsim
        ui_bsim.render_research_panels(row, rows, sample=sample)
    except Exception as exc:
        try:
            core.log_fail("app.bsim_research", exc)
        except Exception:
            pass
        st.caption("Alt ladder and What-If couldn't load this time.")
    _pm_lineup_bar(sibs or [row], sample, "research")


def _pm_correlated_panel(rows, row, games_all, line, sample):
    """Props.cash-style co-hit panel. Hidden when logs cannot support n>=4."""
    mates = _pm_mate_market_rows(rows, row)
    packed = []
    for mate in mates[:18]:
        games = pm_ui.games_of(mate)
        if not sample:
            log = _pm_season_log(row, mate.get("selection"))
            if log:
                games = prop_lab.logs_to_pm_games(
                    log, mate.get("market"), core.stat_value, opp_abbr=pm_ui._opp_abbr(mate))
        packed.append({
            "name": mate.get("selection"),
            "market": mate.get("market"),
            "line": mate.get("point"),
            "side": mate.get("side") or "Over",
            "games": games,
            "row": mate,
        })
    pairs = prop_lab.correlated_teammates(
        games_all, line, row.get("side"), packed, min_n=prop_lab.CORR_MIN_N)
    with st.expander("Correlated teammate props", expanded=bool(pairs)):
        st.caption("When this player clears the active line, how often a teammate's posted "
                   "Points / Rebounds / Assists (or the sport's key stats) hit in the same games. "
                   "Pairs need 4+ overlapping games.")
        st.markdown(prop_lab.correlated_html(pairs[:8]), unsafe_allow_html=True)
        for i, pair in enumerate(pairs[:8]):
            mate_row = pair.get("row")
            if not isinstance(mate_row, dict):
                continue
            on_slip, leg_key = _pm_in_slip(mate_row)
            st.button(
                ("✓ On slip · " if on_slip else "+ Parlay · ")
                + f"{pair['name']} {pair['side']} {pair['line']:g} {pair['market']}",
                key=f"pm_corr_{i}_{hashlib.sha1(str(leg_key).encode()).hexdigest()[:8]}",
                on_click=_pm_toggle_parlay, args=(leg_key, mate_row),
                width="stretch")


def _pm_tracker(sample):
    _pm_styles()
    st.markdown(
        '<div class="pm-head"><div>'
        '<h2>Bet tracker</h2><div class="sub">Profit, ROI, record, streak, and closing line value.</div></div></div>',
        unsafe_allow_html=True)
    tracked = [b for b in (st.session_state.get("pm_tracked") or []) if isinstance(b, dict)]
    saved = []
    if not sample and SB_ON:
        try:
            saved = ui_guard.dict_rows(cached_bets())
        except Exception:
            saved = []
    if sample and not saved:
        book = list(tracked) + pm_ui.sample_bets()
        if tracked:
            st.markdown(pm_ui.note_html(
                "Tracked props from this session sit on top of a sample book."),
                unsafe_allow_html=True)
        else:
            st.markdown(pm_ui.note_html(
                "Sample book so the dashboard has a shape. Saved bets replace it when the record is on."),
                unsafe_allow_html=True)
    else:
        book = list(tracked) + list(saved)
        if not book:
            st.markdown(pm_ui.empty_html(
                "No bets yet",
                "Tap Track on a prop, or log one with Placed on a card."),
                unsafe_allow_html=True)
            return
    clv_avg = None
    if saved and not sample:
        try:
            done = [b for b in saved if b.get("result") in ("win", "loss")]
            clv = cached_clv(done[:400]) if done else None
            if isinstance(clv, dict) and clv.get("n"):
                clv_avg = clv.get("avg")
        except Exception:
            clv_avg = None
    opts = pm_ui.graded_league_options(book)
    league = "All"
    if len(opts) > 1:
        with st.container(key="pm_trk_bar"):
            league = _pm_choice("pm_trk_league", opts, "All") or "All"
        if league != "All":
            st.caption(f"{league} only. Record, win %, profit, units, ROI, and the curve "
                       "follow this league.")
    shown = pm_ui.filter_by_league(book, league)
    if not shown:
        st.markdown(pm_ui.empty_html(
            "No bets in this league",
            "Choose All to see every graded bet."), unsafe_allow_html=True)
        return
    stats = pm_ui.tracker_stats(shown, clv_avg=clv_avg if league == "All" else None)
    st.markdown(pm_ui.tracker_html(stats) + pm_ui.graded_list_html(shown),
                unsafe_allow_html=True)
    _pm_tracker_live_bars(shown)
    try:
        import ui_wave1
        ui_wave1.diagnostics_block(shown, title="Tracker diagnostics")
    except Exception:
        pass


def _pm_tracker_live_bars(bets):
    """Live progress for in-progress tracked props when a box score is available."""
    open_bets = [b for b in bets or [] if isinstance(b, dict) and not b.get("result")]
    if not open_bets:
        return
    try:
        now = datetime.now(timezone.utc)
        pairs = live_scores.bets_live(open_bets, now)
    except Exception:
        return
    live = [(g, p) for g, p in pairs if p and p.get("now") is not None]
    if not live:
        return
    st.markdown("**Live props**")
    blocks = []
    for g, p in live:
        blocks.append(
            f'<div class="pm-card"><b>{pm_ui.esc(p.get("player"))}</b> '
            f'{pm_ui.esc(p.get("side"))} {"" if p.get("line") is None else p["line"]}'
            f'{prop_lab.live_progress_html(p.get("now"), p.get("line"), p.get("side"), p.get("tone"))}'
            f'<div class="pm-muted">{pm_ui.esc(p.get("status") or "")}</div></div>'
        )
    st.markdown("".join(blocks), unsafe_allow_html=True)


def _pm_page(which):
    # Tracker reads the bet log. An empty upcoming board is normal after tip
    # and must not swap saved bets for the sample book.
    _pm_styles()
    _pm_scroll_reset()
    if which == "tracker":
        _pm_tracker(sample=bool(DEMO))
        return
    if DEMO or which == "demo":
        rows, sample = pm_ui.sample_slate(), True
    else:
        rows = _pm_live_rows()
        sample = False
        if not rows:
            rows, sample = pm_ui.sample_slate(), True
    _pm_seed_stars(sample)
    if not sample:
        _pm_ensure_stars()
    rows = _pm_apply_lineup(rows)
    back = "favorites" if which == "favorites" else "board"
    if st.session_state.pop("pm_force_research", False) and which != "favorites" \
            and rows and not st.session_state.get("pm_open"):
        st.session_state["pm_open"] = pm_ui.row_id(rows[0])
        st.session_state["pm_scroll_top"] = True
        _pm_scroll_reset()
    row = pm_ui.find_row(rows, st.session_state.get("pm_open"))
    if not row:   # opened from Streaks, and gone from this board since
        row = pm_ui.find_row([st.session_state.get("pm_extra_row")], st.session_state.get("pm_open"))
        rows = rows + [row] if row else rows
    if row:
        _pm_research(rows, row, sample, back=back)
        return
    if st.session_state.get("pm_open"):
        st.session_state.pop("pm_open", None)
    if which == "favorites":
        _pm_board(rows, sample, fav_only=True, back="favorites")
    else:
        _pm_board(rows, sample, fav_only=False, back="board")


def _streak_open(row):
    """A streak card opens the same Research page Explore does."""
    st.session_state["pm_extra_row"] = row
    _pm_open_row(pm_ui.row_id(row))
    _go_section("🧭 Explore")


def _streak_rows(sport):
    """Every player prop on this league's saved boards. No new odds pull."""
    boards = boards_cached(sport, limit=16)
    out = []
    for gv in list((boards if isinstance(boards, dict) else {}).values()):
        if isinstance(gv, dict):
            ctx = gv.get("ctx") if isinstance(gv.get("ctx"), dict) else None
            out += [pm_ui.attach_board_context(r, ctx) for r in ui_guard.dict_rows(gv.get("rows"))
                    if r.get("market") not in TEAM_MARKETS and not r.get("alt")]
    return out


def streaks_tab(sport):
    import streaks
    _pm_styles()
    index, results, problem = streaks.load(sport)
    rows = []
    if index:
        try:
            rows = _streak_rows(sport)
        except Exception as exc:
            core.log_fail("app.streak_rows", exc)
    streaks.page(sport, rows, index, results, problem, on_open=_streak_open)


def _pm_slip(sample=False):
    """Slip & parlay, including Send to Polymarket Combo. Demo has no other nav."""
    _pm_styles()
    back = st.session_state.get("pm_origin") or "board"
    st.button("← Explore" if back != "favorites" else "← Favorites",
              key="pm_slip_back", on_click=_pm_slip_back)
    leg_map = ui_guard.parlay_legs(st.session_state.get("parlay"))
    st.session_state["parlay"] = leg_map
    legs = list(leg_map.values())
    st.markdown(
        '<div class="pm-head"><div>'
        '<h2>Slip &amp; parlay</h2>'
        f'<div class="sub">{len(legs)} leg{"s" if len(legs) != 1 else ""} on this slip. '
        'Building a Polymarket combo does not place an order.</div></div></div>',
        unsafe_allow_html=True)
    board = []
    try:
        board = _pm_live_rows() if not sample else pm_ui.sample_slate()
    except Exception:
        board = pm_ui.sample_slate() if sample else []
    _smart_parlay_builder(board)
    if not legs:
        st.markdown(pm_ui.empty_html(
            "No legs yet",
            "Tap + Parlay on an Explore card or in Player Research."),
            unsafe_allow_html=True)
        return
    for leg in legs:
        key = _pm_leg_key(leg)
        who = ui_guard.text(leg.get("player/team") or leg.get("selection"), 60)
        market = ui_guard.text(leg.get("market"), 24)
        side = ui_guard.text(leg.get("side"), 24)
        line = leg.get("point")
        line_s = "" if line in (None, "") else f" {line:g}" if isinstance(line, float) else f" {line}"
        box = st.container(key=f"pm_leg_{zlib.crc32(str(key).encode()) & 0xffffffff:x}")
        left, right = box.columns([5, 1])
        left.markdown(
            f'<div class="pm-leg"><b>{who}</b><span>{market} {side}{line_s}</span></div>',
            unsafe_allow_html=True)
        right.button("✕", key=f"pm_rm_{zlib.crc32(str(key).encode()) & 0xffffffff:x}",
                     on_click=_pm_toggle_parlay, args=(key, leg))
    _parlay_stake_calculator(legs)
    try:
        import ui_bsim
        ui_bsim.sgp_fragment(legs, key_prefix="b2_pm_sgp")
    except Exception as exc:
        try:
            core.log_fail("app.pm_sgp_panel", exc)
        except Exception:
            pass
    st.button("Clear parlay", key="pm_clear_slip", on_click=_pm_clear_slip)
    polymarket_combo_panel(legs)


def _pm_demo_go(name):
    if st.session_state.get("pm_open"):
        st.session_state["pm_scroll_top"] = True
    st.session_state["pm_demo_view"] = name
    if name not in ("board", "slip"):
        st.session_state.pop("pm_open", None)


def _pm_demo():
    q = st.query_params.get("view") if "pm_demo_view" not in st.session_state else ""
    if isinstance(q, (list, tuple)):
        q = q[0] if q else ""
    if "pm_demo_view" not in st.session_state:
        q = str(q or "board")
        st.session_state["pm_demo_view"] = {
            "tracker": "tracker", "favorites": "favorites", "slip": "slip", "live": "live",
        }.get(q, "board")
        if q == "research":
            st.session_state["pm_open"] = pm_ui.row_id(pm_ui.sample_slate()[0])
        if q == "live":
            st.session_state["pm_demo_view"] = "live"
        if q == "slip":
            st.session_state["pm_demo_view"] = "slip"
    if st.session_state.get("pm_demo_view") == "slip":
        _pm_slip(sample=True)
        return
    _pm_styles()
    view = st.session_state.get("pm_demo_view") or "board"
    pages = {"board": "Explore", "favorites": "Favorites", "tracker": "Tracker", "slip": "Slip", "live": "Live"}
    st.session_state["pm_demo_pick"] = view if view in pages else "board"
    with st.container(key="demo_nav"):
        st.selectbox("Page", list(pages), key="pm_demo_pick", format_func=pages.get,
                     label_visibility="collapsed", filter_mode=None,
                     on_change=lambda: _pm_demo_go(st.session_state["pm_demo_pick"]))
    if view == "live":
        try:
            import ui_bsim
            ui_bsim.demo_live_page()
        except Exception as exc:
            core.log_fail("app.demo_live", exc)
            st.caption("Sample live re-sim couldn't load.")
        return
    _pm_page({"tracker": "tracker", "favorites": "favorites"}.get(view, "board") if view != "board" else "demo")
    # demo and board both render the explore flow; "demo" forces the sample slate.
    if view == "board":
        return


def render_demo():
    """Sample Explore / Research / Tracker. Off unless DEMO or ?demo=1."""
    if DEMO_MODE == "empty":
        st.markdown(ui_panels.empty_html(
            "No plays tonight",
            "Nothing cleared every check. That is a result, not a miss. Check back after the next pull."),
            unsafe_allow_html=True)
        return
    sample_banner()
    _pm_demo()


if DEMO:
    render_demo()
    st.stop()

_warm_sport = st.session_state.get("sport_pills") or st.session_state.get("sport") or ui_prefs().get("sport")
if core.odds_key():
    warm_up(_warm_sport if _warm_sport in SPORTS else next(iter(SPORTS)))
counts = {}
unknown_sports = set()  # schedule feed failed: chip shows "—", not "off"
for _sp in SPORTS:
    _count = games_tonight(_sp)
    if isinstance(_count, (list, tuple)) and len(_count) >= 2 and _count[0] is not None:
        counts[_sp] = (int(ui_guard.clamp(_count[0], 0, 10000, 0)),
                       _count[1])
    else:
        counts[_sp] = (0, None)
        unknown_sports.add(_sp)
if not any(n for n, _ in counts.values()):
    # The league chips below carry every count; this line is only for a night
    # with no games, or a schedule feed that did not answer.
    st.markdown(ui_panels.slate_html(counts, unknown_sports), unsafe_allow_html=True)
today = datetime.now(LOCAL_TZ).date()
_pending_view = st.session_state.pop("pending_view", None)
if isinstance(_pending_view, str) and _pending_view:
    _view = next((v for v in saved_views()
                  if isinstance(v, dict)
                  and ui_guard.text(v.get("name")).lower()
                  == _pending_view.lower()), None)
    if _view:
        _settings = ui_guard.sanitize_ui_prefs(
            _view.get("settings"), sports=SPORTS)
        save_ui_prefs(**_settings)
        if _settings.get("sport") in SPORTS:
            if st.session_state.get("sport") != _settings["sport"]:
                st.session_state.pop("game", None)
                st.session_state.pop("gv", None)
            st.session_state.sport = _settings["sport"]
        _clear_keys = {"sport_pills", "profile_name", "f_h2h",
                       "f_min_prob", "f_alts", "f_sharp",
                       "f_exchanges", "f_stale", "f_density",
                       "team_props", "show_flex", "scan_max_games",
                       "scan_min_ev", "scan_hide_flagged", "view_pick",
                       "appr_theme", "appr_text_size"}
        for _k in [k for k in list(st.session_state)
                   if isinstance(k, str)
                   and (k in _clear_keys or k.startswith("mk_"))]:
            st.session_state.pop(_k, None)
        st.toast(f"▶️ View applied: {ui_guard.text(_view.get('name'), 100)}")
_prefs = ui_prefs()
if st.session_state.get("sport") not in SPORTS:
    # Reopen on Justin's last sport; only fall back to most-games when unset.
    st.session_state.sport = _prefs.get("sport") if _prefs.get("sport") in SPORTS else \
        max(SPORTS, key=lambda sp: (counts[sp][1] == today, counts[sp][0]))


def sport_chip(sp):
    n, day = counts.get(sp, (0, None))
    label = SPORT_LABEL.get(sp, sp)
    if not n:
        # "off" = schedule known and empty (out of season / no slate);
        # "—"  = schedule could not be read, so don't claim the sport is off.
        return f"{label} · {'—' if sp in unknown_sports else 'off'}"
    day_text = ""
    if day != today:
        try:
            day_text = f" {day:%a}"
        except Exception:
            day_text = ""
    return f"{label} · {n}{day_text}"


# Page navigation is drawn here, at the top (filled in further down, once the
# sidebar settings it does not depend on are read), above the sport chips.
_nav_slot = st.container(key="nav_top")
with _nav_slot:
    _topbar = st.empty()
    # Which page and which league: two drop-downs side by side, so no choice
    # runs off the edge of a phone.
    with st.container(key="nav_pick", horizontal=True):
        _view_slot = st.container(key="nav_views")
        _sport_slot = st.container(key="sport_nav")
ui_guard.repair_choice_state(st.session_state, "sport_pills",
                             list(SPORTS), st.session_state.sport)
# index= only on first render: passing it while repair_choice_state has
# already set the key made Streamlit warn on every rerun.
_pill_kw = {} if "sport_pills" in st.session_state else {"index": list(SPORTS).index(st.session_state.sport)}
with _sport_slot:
    # filter_mode=None: a tap opens the list, not the phone's keyboard.
    picked = st.selectbox("League", list(SPORTS), format_func=sport_chip, key="sport_pills",
                          label_visibility="collapsed", filter_mode=None, **_pill_kw)
if picked in SPORTS and picked != st.session_state.sport:
    st.session_state.sport = picked
    save_ui_prefs(sport=picked)
    st.session_state.pop("game", None)
    st.session_state.pop("gv", None)
sport = st.session_state.sport

with st.sidebar:
    # The section menu sits at the top of the side menu (filled in below,
    # once SECTIONS and any queued jump are known); Settings follow it.
    _menu_slot = st.container(key="side_menu")
    st.header("Settings")
    _profile_default = (_prefs.get("profile")
                        if _prefs.get("profile") in ("justin", "standard")
                        else "justin")
    ui_guard.repair_choice_state(st.session_state, "profile_name",
                                 ["justin", "standard"], _profile_default)
    profile_name = st.radio("Check profile", ["justin", "standard"],
                            index=0 if _profile_default != "standard" else 1,
                            format_func=lambda k: "Justin (default)" if k == "justin" else "Standard 5 gates",
                            horizontal=True, key="profile_name")
    if profile_name not in ("justin", "standard"):
        profile_name = _profile_default
    core.ACTIVE_PROFILE = profile_name
    if profile_name == "justin":
        _h2h_default = ui_guard.slider_value(
            _prefs.get("h2h_min"), 0.40, 0.70, 0.55, 0.05)
        ui_guard.repair_slider_state(st.session_state, "f_h2h",
                                     0.40, 0.70, _h2h_default, 0.05)
        core.H2H_MIN = st.slider("Head-to-head minimum", 0.40, 0.70, _h2h_default, 0.05, key="f_h2h",
                                 help="Hit rate vs this opponent, once there are 2+ games. "
                                      "55% means he has beaten them more often than not. "
                                      "The old bar was 34%, which a 1-for-3 clears.")
        with st.expander("What a PLAY needs on this profile"):
            st.markdown(
                "- Beats the Kalshi ask after fees, and the books' own number clears the price\n"
                "- 2.5+ pts over the market (price alone isn't an edge)\n"
                "- 70%+ on player props; strong last 5 and last 10 vs the line\n"
                "- Board pulled inside 3h of tip\n"
                "- No NBA threes, no 0.5 lines, no NHL player props; NHL moneylines need starting goalies\n"
                "- Only books you can bet at (Settings) can be the headline price")
    else:
        core.H2H_MIN = None
    _min_prob_default = ui_guard.int_slider(
        _prefs.get("min_prob"), 50, 85, 60, 1)
    ui_guard.repair_slider_state(st.session_state, "f_min_prob",
                                 50, 85, _min_prob_default, 1,
                                 integer=True)
    min_prob = st.slider("Highlight bets that hit at least (%)", 50, 85, _min_prob_default, key="f_min_prob",
                         help="🔥 HIGH % on the Standard profile. Justin's profile uses hard checks instead, "
                              "including a 70% model floor on player props.")
    _prop_map = PROP_MARKETS if isinstance(PROP_MARKETS, dict) else {}
    _prop_opts = [m for m in _prop_map.get(sport, [])
                  if isinstance(m, str)]
    _prop_opts = list(dict.fromkeys(_prop_opts))[:100]
    _default_count = int(ui_guard.clamp(
        DEFAULT_PROPS.get(sport) if isinstance(DEFAULT_PROPS, dict) else None,
        0, len(_prop_opts), min(3, len(_prop_opts))))
    if profile_name == "justin" and sport == "NHL":
        _prop_default = []
    elif profile_name == "justin" and sport == "NBA":
        _prop_default = [m for m in _prop_opts[:_default_count]
                         if m != "player_threes"]
    else:
        _prop_default = _prop_opts[:_default_count]
    _markets_pref = _prefs.get("markets") \
        if isinstance(_prefs.get("markets"), dict) else {}
    _saved_mk = _markets_pref.get(f"{sport}:{profile_name}")
    try:
        _saved_mk = core.upgrade_saved_markets(sport, _saved_mk)
    except Exception:
        pass
    if isinstance(_saved_mk, list):
        _prop_default = [m for m in _saved_mk if m in _prop_opts]
    ui_guard.repair_choices_state(
        st.session_state, f"mk_{sport}_{profile_name}", _prop_opts,
        default=_prop_default)
    markets = st.multiselect("Props to pull per game", _prop_opts,
                             default=_prop_default,
                             format_func=lambda k: MARKET_NAMES.get(k, k), key=f"mk_{sport}_{profile_name}",
                             help="Each prop type costs API credits per game opened. "
                                  "NHL player props start off in Justin's profile.")
    ui_guard.repair_bool_state(st.session_state, "f_alts",
                               bool(_prefs.get("alts")))
    alts = st.toggle("Include alt lines", value=bool(_prefs.get("alts")), key="f_alts",
                     help="Every line books hang (e.g. 19.5 → 34.5 points). Sharpens the % and finds "
                          "mispriced lines. Roughly doubles credits per game.")
    ui_guard.repair_bool_state(
        st.session_state, "f_sharp", _prefs.get("sharp", True) is not False)
    sharp = st.toggle("Include Pinnacle (sharpest odds)", value=_prefs.get("sharp", True) is not False, key="f_sharp",
                      help="Most accurate line in the market. +1x credits per pull.")
    # On by default since Dec 17 2026, like the scheduled pull: the exchanges feed
    # the sharp anchor and the game script. A saved preference still wins.
    _exch_default = _prefs.get("exchanges", True) is not False
    ui_guard.repair_bool_state(st.session_state, "f_exchanges", _exch_default)
    exchanges = st.toggle("Include exchanges (Kalshi, Novig…)", value=_exch_default, key="f_exchanges",
                          help="Exchanges are sharp: they feed the sharp anchor and the sim's game script. "
                               "+1x credits per pull.")
    tp_saved = bool(core.team_props_on())
    ui_guard.repair_bool_state(st.session_state, "team_props", tp_saved)
    team_props = st.toggle("Include team props", value=tp_saved, key="team_props",
                           help="Team totals plus 1st-half / 1st-quarter (NHL: 1st-period) lines, priced "
                                "by the team model. Adds a few credits per game.")
    if team_props != tp_saved and core.SB_ON:
        try:
            core.save_setting("team_props", "1" if team_props else "0")
        except Exception:
            pass
    try:
        core.fit_market_blend_soon()
    except Exception:
        pass
    st.caption(ui_guard.text(core.learn_mod.blend_line(), 500))
    _stale_default = ui_guard.int_slider(
        _prefs.get("stale_min"), 5, 120, 30, 1)
    ui_guard.repair_slider_state(st.session_state, "f_stale",
                                 5, 120, _stale_default, 1, integer=True)
    stale_min = st.slider("Drop prices older than (min)", 5, 120, _stale_default, key="f_stale",
                          help="A book that hasn't updated since news broke can show fake value")
    _dens_opts = ["auto", "compact", "full"]
    _density_default = (_prefs.get("density")
                        if _prefs.get("density") in _dens_opts else "auto")
    ui_guard.repair_choice_state(st.session_state, "f_density",
                                 _dens_opts, _density_default)
    density = st.segmented_control(
        "Card density", _dens_opts, key="f_density",
        default=_density_default,
        format_func=lambda k: {"auto": "Auto (compact)", "compact": "Compact", "full": "Full"}[k],
        help="Auto is compact (phone-first): folds why/stats into one tap and "
             "shrinks the ring. Full shows charts and every book on each card. "
             "Failed checks and alerts stay visible either way.")
    ui_guard.repair_bool_state(st.session_state, "show_flex", False)
    st.toggle("Show Underdog Flex", value=False, key="show_flex",
              help="Off by default. Justin doesn't use Underdog Flex.")
    _credits_each = int(ui_guard.clamp(
        credits_per_game(markets, sharp, exchanges, alts), 0, 100000, 0))
    st.caption(f"≈ {_credits_each} credits per game pulled")
    st.divider()
    st.caption("Multi-game scan")
    ui_guard.repair_slider_state(st.session_state, "scan_max_games",
                                 1, 8, 3, 1, integer=True)
    max_games = st.slider("Games to scan", 1, 8, 3, key="scan_max_games",
                          help="Fewer games = fewer API credits used")
    ui_guard.repair_slider_state(st.session_state, "scan_min_ev",
                                 0.0, 10.0, 2.5, 0.5)
    min_ev = st.slider("Min edge / EV (%)", 0.0, 10.0, 2.5, 0.5,
                       key="scan_min_ev")
    ui_guard.repair_bool_state(st.session_state, "scan_hide_flagged", False)
    hide_flagged = st.toggle("Hide picks with alerts", value=False,
                             key="scan_hide_flagged")
    st.divider()
    st.caption("💾 Saved views — your filters, one tap")
    _views = [v for v in saved_views() if isinstance(v, dict)
              and ui_guard.text(v.get("name"), 100)][:20]
    if _views:
        _view_names = list(dict.fromkeys(
            ui_guard.text(v["name"], 100) for v in _views))
        ui_guard.repair_choice_state(st.session_state, "view_pick",
                                     _view_names, _view_names[0])
        _pick = st.selectbox("Saved view", _view_names,
                             key="view_pick", label_visibility="collapsed")
        _a, _b = st.columns(2)
        if _a.button("▶️ Apply view", width="stretch", type="primary"):
            st.session_state.pending_view = _pick
            st.rerun()
        if _b.button("🗑️ Delete", width="stretch"):
            if _save_views(quickadd.delete_view(saved_views(force=True), _pick)):
                st.toast(f"Deleted view “{_pick}”")
            st.rerun()
    else:
        st.caption("No saved views yet. Set the filters how you like "
                   "them, name it, and save — sport, profile, markets "
                   "and sliders all come back in one tap.")
    ui_guard.repair_text_state(st.session_state, "view_name", "", 100)
    _vname = st.text_input("View name", key="view_name",
                           placeholder="NBA plays only",
                           label_visibility="collapsed")
    if st.button("💾 Save current filters as a view", width="stretch",
                 disabled=not _vname.strip()):
        _settings = quickadd.view_settings({
            "sport": sport, "profile": profile_name, "min_prob": min_prob,
            "h2h_min": core.H2H_MIN, "alts": alts, "sharp": sharp,
            "exchanges": exchanges, "stale_min": stale_min,
            "density": density or "auto",
            "markets": {**_markets_pref,
                        f"{sport}:{profile_name}": markets}})
        if _save_views(quickadd.upsert_view(saved_views(force=True), _vname, _settings)):
            st.toast(f"💾 Saved view “{_vname.strip()}”")
        st.rerun()


if not core.odds_key():  # no key anywhere yet: go straight to the place to add one
    settings_tab()
    st.stop()

st.session_state.pull_cfg = {"markets": markets, "sharp": sharp, "exchanges": exchanges}
save_ui_prefs(sport=sport, profile=profile_name, min_prob=min_prob,
              density=density or "auto",
              h2h_min=core.H2H_MIN, alts=alts, sharp=sharp, exchanges=exchanges,
              stale_min=stale_min,
              markets={**_markets_pref, f"{sport}:{profile_name}": markets})


# Tap a 5-gate tile to open its reason; tap the open tile again to close it.
# Radios keep a single gate selected. Installs once per page.
_GATE_JS = """<script>
(function () {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  const win = doc.defaultView || window;
  if (win.__bbGates) return;
  win.__bbGates = true;
  doc.addEventListener("click", function (e) {
    const lab = e.target.closest && e.target.closest("label.g5-tile");
    if (!lab) return;
    const input = lab.htmlFor && doc.getElementById(lab.htmlFor);
    if (!input) return;
    if (input.checked) {
      e.preventDefault();
      input.checked = false;
    }
  }, true);
})();
</script>"""




def _live_label(g):
    a, h = g["away"], g["home"]
    if g["state"] == "in":
        return f'LIVE · {a["abbr"]} {a["score"]}–{h["score"]} {h["abbr"]} · {g["short"]}'
    if g["state"] == "pre":
        return f'{a["abbr"]} @ {h["abbr"]} · {g["start"].astimezone(LOCAL_TZ).strftime("%-I:%M %p") if g.get("start") else ""}'
    return f'{a["abbr"]} {a["score"]} – {h["abbr"]} {h["score"]} · {g["short"]}'


def _live_prop_rows(props):
    """Live prop lines as cards: player and tag, the bet, his number now against the line, a
    progress bar, where it stands and the pace/projection (Figma "Prop row")."""
    out = []
    for p in props:
        side = {"Over": "Over", "Under": "Under", "Yes": "Yes", "No": "No"}.get(p["side"], p["side"])
        line = "" if p["line"] is None else f"{p['line']:g}"
        bet = f"{side} {line} {p['market']}".strip()
        if p["mine"]:
            tag = '<small class="me">YOUR BET</small>'
        elif p["verdict"] in ("PLAY", "HIGH"):
            tag = f"<small>{_esc(p['verdict'])}</small>"
        elif p.get("checks") is not None:
            tag = f"<small>{p['checks']}/5 CHECKS</small>"
        else:
            tag = ""
        sub = [bet]
        if p.get("prob") is not None and not p["mine"]:
            sub.append(f"{p['prob'] * 100:.0f}% pre-game")
        if p["mine"] and p.get("price") not in (None, ""):
            try:
                pr_ = int(float(p["price"]))
                sub.append(f"{'+' if pr_ > 0 else ''}{pr_}" + (f" at {p['book']}" if p.get("book") else ""))
            except (TypeError, ValueError):
                pass
        extra = []
        if p["pace"] is not None:
            extra.append(f"pace {p['pace']:g}")
        if p.get("proj") is not None:
            extra.append(f"proj {p['proj']:g}")
        if p.get("sim") is not None and not p["mine"] and p["pace"] is None:
            extra.append(f"sim {p['sim'] * 100:.0f}%")
        now = "–" if p["now"] is None else f"{p['now']:g}"
        prog = prop_lab.live_progress(p.get("now"), p.get("line"), p.get("side"))
        pct = 0 if not prog else prog["pct"]
        if prog:
            extra.append(f"{prog['pct']:.0f}%")
        out.append(f'<div class="bb-pr t-{p["tone"]}"><div class="p">{_esc(p["player"])}{tag}</div>'
                   f'<div class="n">{now}<span>of {_esc(line)}</span></div>'
                   f'<div class="m">{_esc(" · ".join(sub))}</div>'
                   f'<div class="bar"><i style="width:{pct:.0f}%"></i></div>'
                   f'<div class="f"><span class="s">{_esc(p["status"])}</span>'
                   f'<span class="x">{_esc(" · ".join(extra))}</span></div></div>')
    return "".join(out)


def _live_tiles(c, state):
    """Four count tiles: hit, on pace, behind, out (lost once final)."""
    items = [("hit", c["hit"], "hit")]
    if state == "in":
        items += [("on", c["on"], "on pace"), ("off", c["off"], "behind")]
    else:
        items += [("on", c["wait"], "to go")] if state == "pre" else []
    items.append(("dead", c["dead"], "lost" if state == "post" else "out"))
    cols = len(items)
    return (f'<div class="bb-tiles" style="grid-template-columns:repeat({cols},minmax(0,1fr))">'
            + "".join(f'<div class="bb-tile {k}"><b>{n}</b><span>{_esc(lab)}</span></div>' for k, n, lab in items)
            + "</div>")


def _live_pull(sport, box, cfg, refresh=False):
    """Pull (or update) one upcoming game's props board, exactly as Tonight does."""
    start = box.get("start")
    ev = live_scores.odds_event(sport, (box["home"] or {}).get("name"),
                                (box["away"] or {}).get("name"), start)
    if not ev:
        st.warning("The odds feed doesn't list this game yet. Try again closer to game day.")
        return False
    with st.spinner("Pulling this game's props…"):
        try:
            if refresh:
                core.evict_cached_odds(ev["id"])
                core.refresh_game(sport, ev, cfg["markets"], cfg["sharp"], cfg["exchanges"],
                                  cfg["stale_min"], cfg["min_prob"], alts=cfg["alts"],
                                  team_props=st.session_state.get("team_props", True))
            else:
                load_game(sport, ev, cfg["markets"], cfg["sharp"], cfg["exchanges"],
                          cfg["stale_min"], cfg["min_prob"], alts=cfg["alts"],
                          team_props=st.session_state.get("team_props", True))
        except requests.HTTPError as e:
            st.error(f"Odds API error: {redact(e)}")
            return False
    live_scores.board_rows.clear()
    _boards_clear()
    return True


def _live_props_section(sport, gid, box, raw, cfg):
    """Props for this game, scored live off the box score. Board = the game's saved
    pre-game board (headline line per player/market, the side the app liked);
    Your bets = what's saved in props_bets for this game."""
    start = box.get("start")
    eid, cards = live_scores.board_rows(sport, (box["home"] or {}).get("name"),
                                        (box["away"] or {}).get("name"),
                                        start.isoformat() if start else None)
    bets = live_scores.my_bets(eid)
    bx = live_scores.box_dict(raw)
    frac = live_scores.game_fraction(sport, box.get("period"), box.get("clock")) \
        if box["state"] == "in" else None
    st.markdown("#### 🎯 Player props — live")
    pre = box["state"] == "pre"
    if not cards and not bets:
        if pre and cfg:
            cost = credits_per_game(cfg["markets"], cfg["sharp"], cfg["exchanges"], cfg["alts"])
            st.caption("This game's props haven't been pulled yet.")
            if st.button(f"⚡ Pull this game's props (~{cost} credits)", key=f"live_pull_{sport}_{gid}",
                         type="primary", width="stretch"):
                if _live_pull(sport, box, cfg):
                    st.rerun(scope="fragment")
        elif box["state"] == "in":
            st.caption("No pre-game props board for this game. Props are tracked for games pulled "
                       "before tip-off, so live lines never get logged into your record as pre-game picks.")
        else:
            st.caption("No props board was pulled for this game.")
        return
    if pre and cfg and st.button("🔄 Update lines (pulls only markets that moved)",
                                 key=f"live_upd_{sport}_{gid}", width="stretch"):
        if _live_pull(sport, box, cfg, refresh=True):
            st.rerun(scope="fragment")
    mine = live_scores.live_props(bets, bx, box["state"], frac)
    bet_keys = {(core.pkey(b.get("selection") or ""), b.get("market"), b.get("side")) for b in bets}
    board = [p for p in live_scores.live_props(live_scores.best_side(cards), bx, box["state"], frac)
             if (core.pkey(p["player"]), p["market"], p["side"]) not in bet_keys]
    three = [p for p in board if (p["checks"] or 0) >= 3]
    if box["state"] == "post":
        live_scores.grade_now(eid)  # this game's results go to the sim's training now, not hours later
        sc = live_scores.scorecard(board)
        if sc:
            sb_, sn = sc["sim_brier"]
            ab_, an = sc["app_brier"]
            parts = [f"{sc['won']} of {sc['n']} board props won"]
            if sc["three_n"]:
                parts.append(f"3+ checks: {sc['three_won']} of {sc['three_n']}")
            if sb_ is not None and ab_ is not None:
                parts.append(f"on {sn} props with a sim read, Brier sim {sb_:.3f} vs app {ab_:.3f} "
                             "(lower is better)")
            if sc["proj_mae"] is not None:
                parts.append(f"projections missed by {sc['proj_mae']:g} on average")
            st.markdown("**📊 How the pre-game numbers did**  \n" + " · ".join(parts))
            st.caption("This game's results are sent to grading as soon as it's final, so the sim's "
                       "calibration and the model's weights train on it without waiting for the nightly job.")
    if box["state"] == "in":
        skey = f"live_hits_{sport}_{gid}"
        first = skey not in st.session_state
        seen = st.session_state.setdefault(skey, set())
        fresh = live_scores.new_hits(mine + three, None if first else seen)
        if first:
            live_scores.new_hits(mine + three, seen)  # baseline: no alerts for props already hit
        for p in fresh[:4]:
            side = {"Over": "O", "Under": "U"}.get(p["side"], p["side"])
            who = "Your bet" if p["mine"] else f"{p['checks']}/5 checks"
            st.toast(f"✅ {p['player']} hit {side} {p['line']:g} {p['market']} ({who})")
    views = ["3+ checks"] + (["Your bets"] if mine else []) + ["PLAY & HIGH", "All props"]
    vkey = f"live_pv_{sport}_{gid}"
    if st.session_state.get(vkey) not in views:
        st.session_state[vkey] = "Your bets" if mine and not three else views[0]
    view = st.radio("Props", views, horizontal=True, key=vkey, label_visibility="collapsed",
                    format_func=lambda v: f"{v} ({len(three)})" if v == "3+ checks" else v)
    q = st.text_input("Find a player", key=f"live_pq_{sport}_{gid}", placeholder="Find a player",
                      label_visibility="collapsed").strip().lower()
    if view == "Your bets":
        shown = mine
    elif view == "3+ checks":
        shown = sorted(three, key=lambda p: (-(p["checks"] or 0), -(p["prob"] or 0)))
        if not pre:  # live: same order as elsewhere (hit, on pace, ...) within the 3+ set
            rank = {"hit": 0, "on": 1, "wait": 2, "off": 3, "dead": 4}
            shown.sort(key=lambda p: (rank.get(p["tone"], 5), -(p["checks"] or 0)))
    elif view == "PLAY & HIGH":
        shown = [p for p in board if p["verdict"] in ("PLAY", "HIGH")]
    else:
        shown = board
    if q:
        shown = [p for p in shown if q in p["player"].lower()]
    if not shown:
        st.caption({"3+ checks": "No prop on this game's board passes 3 of the 5 checks. Try All props.",
                    "PLAY & HIGH": "No PLAY or HIGH props on this game's board. Try All props."}
                   .get(view, "Nothing here yet."))
        return
    if view == "3+ checks":
        st.caption("Props that passed at least 3 of the 5 checks (Lineup, Price, Matchup, "
                   "Situation, Risk) on the pre-game board.")
    if not pre:
        c = live_scores.summary_counts(shown)
        left = live_scores.minutes_left(sport, box.get("period"), box.get("clock")) \
            if box["state"] == "in" else None
        st.html(_LIVE_CSS + _live_tiles(c, box["state"]))
        st.caption((f"~{left} min of regulation left · " if left is not None else "")
                   + "pace = his number now ÷ share of the game played")
    cap = 80
    st.html(_LIVE_CSS + _live_prop_rows(shown[:cap]))
    if len(shown) > cap:
        st.caption(f"Showing {cap} of {len(shown)}. Search a player to see the rest.")


@st.fragment(run_every=15)
def _live_fragment(sport, espn_path, day, cfg=None):
    """Re-runs on its own every 15s (only this block, not the whole app)."""
    import pandas as pd
    games = live_scores.parse_games(live_scores.scoreboard(espn_path, day))
    st.caption(f"Updated {datetime.now(LOCAL_TZ).strftime('%-I:%M:%S %p')} · refreshes every 15s")
    if not games:
        st.info("No games on this day (or the live feed didn't answer; it retries on its own).")
        return
    _live_counts = live_scores.filter_counts(games)
    _live_labels = {
        name: f"{name} · {_live_counts.get(name, 0)}"
        for name in live_scores.LIVE_FILTERS
    }
    _live_filter_key = f"live_status_{sport}"
    ui_guard.repair_choice_state(
        st.session_state, _live_filter_key, list(live_scores.LIVE_FILTERS), "All")
    st.segmented_control(
        "Game status", list(live_scores.LIVE_FILTERS), key=_live_filter_key,
        format_func=_live_labels.get, label_visibility="collapsed",
        width="stretch", required=True)
    games = live_scores.filter_games(
        games, st.session_state.get(_live_filter_key, "All"))
    _live_search = st.text_input(
        "Find a team", key=f"live_team_search_{sport}",
        placeholder="Search team name or abbreviation…",
        label_visibility="collapsed")
    games = live_scores.search_games(games, _live_search)
    if not games:
        st.info("No matching games. Try another team or choose All to broaden the list.")
        return
    by_id = {g["id"]: g for g in games if g["id"]}
    ids = list(by_id)
    key = f"live_game_{sport}"
    last = st.session_state.get(f"{key}_last")
    if st.session_state.get(key) not in ids:
        # A tap on the picked game un-picks a pill: keep showing that game.
        st.session_state[key] = last if last in ids else ids[0]
    st.caption("Tap a game for its live score, player props and box score.")
    with st.container(key="live_games"):
        gid = st.pills("Games", ids, format_func=lambda i: _live_label(by_id[i]), key=key,
                       label_visibility="collapsed")
    if gid not in ids:
        gid = last if last in ids else ids[0]
    st.session_state[f"{key}_last"] = gid
    raw = live_scores.summary(espn_path, gid)
    box = live_scores.parse_box(raw)
    a, h = box["away"] or by_id[gid]["away"], box["home"] or by_id[gid]["home"]
    st.html(_LIVE_CSS + _live_hero(box, by_id[gid], a, h, sport) + _live_total(box, a, h, sport))

    try:
        _live_props_section(sport, gid, box, raw, cfg)
    except Exception as exc:  # props are extra: never take the scores down with them
        core.log_fail("app.live_props", exc)
        st.caption("Live props couldn't load this time; they retry on the next refresh.")
    try:
        import ui_bsim
        live_rows = []
        try:
            start = box.get("start")
            _, live_rows = live_scores.board_rows(
                sport, (box["home"] or {}).get("name"), (box["away"] or {}).get("name"),
                start.isoformat() if start else None)
        except Exception:
            live_rows = []
        ui_bsim.render_live_panel(sport, box, raw=raw, rows=live_rows, demo=False,
                                  key_prefix=f"b2_live_{sport}")
    except Exception as exc:
        core.log_fail("app.live_resim", exc)
        st.caption("Live re-sim couldn't load this time; scores stay up.")

    st.markdown("#### 📋 Box score")
    teams = [t for t in box["teams"] if t["groups"]]
    if not teams:
        st.caption("Player stats show up once the game starts.")
        return
    tkey = f"live_team_{sport}_{gid}"
    names = [t["abbr"] or f"Team {i + 1}" for i, t in enumerate(teams)]
    pick = st.radio("Team", names, horizontal=True, key=tkey, label_visibility="collapsed")
    team = teams[names.index(pick)] if pick in names else teams[0]
    _box_search = st.text_input(
        "Find a player", key=f"live_box_search_{sport}_{gid}_{team['abbr']}",
        placeholder="Search player name…", label_visibility="collapsed")
    _matching_players = sum(
        len(live_scores.search_box_rows(grp, _box_search))
        for grp in team["groups"])
    if _box_search.strip() and not _matching_players:
        st.caption(f"No players match “{_box_search.strip()}”. Team totals remain visible below.")
    for grp in team["groups"]:
        cols, seen = [], {}
        for c in grp["columns"]:  # dataframes need unique column names
            seen[c] = seen.get(c, 0) + 1
            cols.append(c if seen[c] == 1 else f"{c} ({seen[c]})")
        player_rows = live_scores.search_box_rows(grp, _box_search)
        rows = player_rows + ([grp["totals"]] if grp["totals"] else [])
        if not rows:
            continue
        st.markdown(f"**{_esc(grp['title'])}**")
        st.dataframe(pd.DataFrame(rows, columns=cols), hide_index=True, width="stretch")


def _live_total(box, a, h, sport):
    """Projected final total next to the pre-game line, while a game is on. "" when there's nothing to say."""
    if box["state"] != "in":
        return ""
    try:
        start = box.get("start")
        eid, _ = live_scores.board_rows(sport, (box["home"] or {}).get("name"), (box["away"] or {}).get("name"),
                                        start.isoformat() if start else None)
        p = live_scores.project_total(sport, live_scores.pregame_total(eid), float(a["score"]) + float(h["score"]),
                                      live_scores.game_fraction(sport, box.get("period"), box.get("clock")))
    except Exception as exc:  # extra: never take the score down with it
        core.log_fail("app.live_total", exc)
        return ""
    if not p:
        return ""
    unit = "goals" if sport == "NHL" else "points"
    small = 0.5 if sport == "NHL" else 1.5
    lean = "right on it" if abs(p["diff"]) < small else f'{abs(p["diff"]):.1f} {"over" if p["diff"] > 0 else "under"} it'
    pace = ("Scoring is on its usual schedule" if abs(p["ahead"]) < small else
            f'Scoring is {abs(p["ahead"]):.0f} {unit} {"ahead of" if p["ahead"] > 0 else "behind"} schedule')
    return (f'<div class="bb-proj"><div><b>{p["proj"]:.1f}</b><small>projected total</small></div>'
            f'<div><b>{p["line"]:g}</b><small>pre-game line</small></div>'
            f'<p>{lean[0].upper() + lean[1:]}. {pace}. Finals usually land within {p["miss"]:.{0 if p["miss"] >= 3 else 1}f} '
            f'of this, and the live line already knows the score.</p></div>')


def _live_hero(box, g, a, h, sport):
    """Score card (Figma "Live game"): live pill, both teams, the big score, score by period."""
    state = box["state"] or g["state"]
    detail = box["detail"] or g["short"]
    pill = f'<div class="bb-pill{" in" if state == "in" else ""}">{"Live · " if state == "in" else ""}{_esc(detail)}</div>'
    def side(t, right):
        img = f'<img src="{_esc(t["logo"])}" alt="">' if t.get("logo") else ""
        return (f'<div class="bb-side{" r" if right else ""}">{img}<div class="n">{_esc(t.get("name") or t["abbr"])}</div>'
                f'<div class="rec">{_esc(t.get("record") or "")}</div></div>')
    if state == "pre":
        mid = '<div class="bb-sc"><span class="lo">vs</span></div>'
    else:
        try:
            lead_home = float(h["score"] or 0) > float(a["score"] or 0)
            lead_away = float(a["score"] or 0) > float(h["score"] or 0)
        except (TypeError, ValueError):
            lead_home = lead_away = False
        mid = (f'<div class="bb-sc"><span class="{"lo" if lead_home else ""}">{_esc(a["score"])}</span>'
               f'<span class="d">–</span><span class="{"lo" if lead_away else ""}">{_esc(h["score"])}</span></div>')
    n = max(len(a.get("lines") or []), len(h.get("lines") or []))
    table = ""
    if n:
        labs = live_scores.period_labels(n, sport)
        def row(t, other):
            try:
                win = float(t["score"] or 0) > float(other["score"] or 0)
            except (TypeError, ValueError):
                win = False
            cells = "".join(f"<td>{_esc(x)}</td>" for x in (list(t.get("lines") or []) + [""] * n)[:n])
            return f'<tr><td>{_esc(t["abbr"])}</td>{cells}<td class="{"w" if win else ""}">{_esc(t["score"])}</td></tr>'
        table = ('<table class="bb-ln"><tr><th></th>' + "".join(f"<th>{_esc(x)}</th>" for x in labs) + "<th>T</th></tr>"
                 + row(a, h) + row(h, a) + "</table>")
    sit = f'<div class="bb-sit2">{_esc(box["situation"])}</div>' if box.get("situation") else ""
    return (f'<div class="bb-hero{" in" if state == "in" else ""}">{pill}<div class="bb-teams">{side(a, False)}{mid}'
            f'{side(h, True)}</div>{table}{sit}</div>')


@st.fragment(run_every=30)
def live_bets_tab():
    """Every bet you placed for tonight, across sports, scored off the live box scores."""
    st.caption("Your placed bets for today, every sport, updating every 30 seconds. "
               "Settled bets are graded and added to your record once each game is final.")
    if not SB_ON:
        st.info("Turn on Supabase to track placed bets.")
        return
    now = datetime.now(timezone.utc)
    bets = live_scores.open_bets(now, hours=10, until=now + timedelta(hours=18))
    if not bets:
        st.info("No open player bets today. Save one in 📸 Add a bet and it shows here live.")
        return
    pairs = live_scores.bets_live(bets, now)
    if not pairs:
        st.caption("Couldn't match your bets to today's games yet; the live feed retries on its own.")
        return
    props = [p for _, p in pairs if p]
    c = live_scores.summary_counts(props)
    won = sum(1 for p in props if p["status"].startswith("✅ Won"))
    lost = sum(1 for p in props if p["status"].startswith("❌ Lost"))
    games_n = len({g["id"] for g, p in pairs if p})
    split = "".join(f'<i style="flex:{n};background:{col}"></i>' for n, col in
                    ((c["hit"], "#2FD17C"), (c["on"], "#4D8DFF"), (c["off"], "#F5B53D"), (c["wait"], "#1E232C"),
                     (c["dead"], "#FF5C61")) if n)
    legend = "".join(f'<span style="--c:{col}">{n} {lab}</span>' for n, lab, col in
                     ((c["hit"], "won / locked", "#2FD17C"), (c["on"], "on pace", "#4D8DFF"),
                      (c["off"], "behind", "#F5B53D"), (c["wait"], "to go", "#8B94A5"),
                      (c["dead"], "lost / out", "#FF5C61")) if n)
    rec = f"{won}–{lost}" if won or lost else f"{len(props)}"
    rec_lab = "settled so far" if won or lost else "open bets"
    st.html(_LIVE_CSS + f'<div class="bb-sum"><div class="top"><div><div class="lab">TONIGHT</div>'
            f'<div class="cnt">{len(props)} bet{"s" if len(props) != 1 else ""} · {games_n} game{"s" if games_n != 1 else ""}</div></div>'
            f'<div class="rec">{_esc(rec)}<span>{rec_lab}</span></div></div>'
            f'<div class="bb-split">{split}</div><div class="bb-leg">{legend}</div></div>')
    rank = {"in": 0, "pre": 1, "post": 2}
    by_game = {}
    for g, p in pairs:
        if p:
            by_game.setdefault(g["id"], (g, []))[1].append(p)
    blocks = []
    for g, ps in sorted(by_game.values(), key=lambda t: (rank.get(t[0]["state"], 3),
                                                          t[0].get("start") or now)):
        a, h = g["away"], g["home"]
        if g["state"] == "pre":
            when = g["start"].astimezone(LOCAL_TZ).strftime("%-I:%M %p") if g.get("start") else g["short"]
            head = f'{a["abbr"]} @ {h["abbr"]} · {when}'
        else:
            head = f'{a["abbr"]} {a["score"]} – {h["score"]} {h["abbr"]} · {g["short"]}'
        blocks.append(f'<div class="bb-gh{" in" if g["state"] == "in" else ""}">{_esc(head)}</div>' + _live_prop_rows(ps))
    st.html(_LIVE_CSS + "".join(blocks))
    st.caption(f"Updated {datetime.now(LOCAL_TZ).strftime('%-I:%M:%S %p')}")


def live_tab(sport, cfg=None):
    espn_path = (SPORTS.get(sport) or (None, None))[1]
    st.caption("Live scores and full player box scores from ESPN. Free: uses no odds credits.")
    if not espn_path:
        st.info("No live feed for this sport.")
        return
    if sport in ("NFL", "NCAAF"):
        day = None  # ESPN's NFL scoreboard defaults to the current week
    else:
        day = st.date_input("Day", value=live_scores.sports_day(), key=f"live_day_{sport}",
                            format="MM/DD/YYYY")
    _live_fragment(sport, espn_path, day, cfg)


def show_sport_nav(section):
    """True when the top NBA / NHL / NFL chips are this view's league control.

    Explore and Favorites carry their own league filter. Tracker, live bets,
    recap, and the record read every league, so the chips would sit there
    doing nothing. Upcoming, Live, Close calls, Parlay, the Tools views, Sim,
    and Settings (its train block) take the selected sport and have no second
    picker — hiding the chips there would drop the only filter.
    """
    return section in {
        "🔥 Streaks",
        "🏟️ Tonight",
        "📺 Live",
        "🎯 Close shots",
        "📡 Role-Shift Radar",
        "📊 Engine Health",
        "🧠 Shadow Trainer",
        "🎰 Parlay",
        "🔍 Scan",
        "💎 Diamond Finder",
        "🧮 Check a prop",
        "🧾 Analyze a bet",
        "🎲 Sim",
        "⚙️ Settings",
        "📉 Line movement",
    }


# Three pages, each a short row of views. Every old section is still a view
# routed by name below, so jumps (Tonight's Best -> Parlay) keep working.
PAGES = {
    # Lead with the actual nightly board: selecting a sport should land on
    # tonight's games and props, not the secondary discovery view.
    "🏟️ Games": ["🏟️ Tonight", "🧭 Explore", "🔥 Streaks", "📺 Live", "🎯 Close shots"],
    "🎟️ My bets": ["⭐ Favorites", "📊 Tracker", "📸 Add a bet", "🎰 Parlay", "📡 Live bets", "🏁 Recap", "📈 Record"],
    "🧰 Tools": ["🔍 Scan", "💎 Diamond Finder", "🧠 Shadow Trainer", "📡 Role-Shift Radar", "📊 Engine Health", "🧮 Check a prop", "🧾 Analyze a bet", "🧪 Systems", "🎲 Sim", "🎁 Promo converter", "📉 Line movement"],
    "⚙️": ["⚙️ Settings"],
}
VIEW_LABEL = {"🧭 Explore": "Explore", "🔥 Streaks": "Streaks", "🏟️ Tonight": "Upcoming", "📺 Live": "Live & final",
              "🎯 Close shots": "Close calls", "⭐ Favorites": "Favorites", "📊 Tracker": "Tracker", "📸 Add a bet": "Add a bet",
              "🎰 Parlay": "Slip & parlay", "📡 Live bets": "Live bets", "🏁 Recap": "Recap",
              "📈 Record": "Record", "🔍 Scan": "Scan", "💎 Diamond Finder": "Diamond Finder", "📡 Role-Shift Radar": "Role-Shift Radar", "📊 Engine Health": "Engine Health", "🧠 Shadow Trainer": "Shadow Trainer", "🧮 Check a prop": "Check a prop",
              "🧾 Analyze a bet": "Analyze a bet", "🧪 Systems": "Systems", "🎲 Sim": "Sim", "⚙️ Settings": "Settings",
              "🎁 Promo converter": "Promo converter", "📉 Line movement": "Line movement"}
PAGE_LABEL = {"🏟️ Games": "Games", "🎟️ My bets": "My bets", "🧰 Tools": "Tools", "⚙️": "Settings"}
SECTIONS = [v for vs in PAGES.values() for v in vs]
PAGE_OF = {v: p for p, vs in PAGES.items() for v in vs}
# Apply a queued section jump (e.g. Tonight's Best 4 PLAYs -> parlay)
# BEFORE the nav widgets exist; assigning their keys afterwards crashes.
if not st.session_state.get("pm_q_applied"):
    _qv = st.query_params.get("view") if hasattr(st, "query_params") else ""
    if isinstance(_qv, (list, tuple)):
        _qv = _qv[0] if _qv else ""
    _qv = str(_qv or "")
    if _qv == "tracker":
        st.session_state["pending_section"] = "📊 Tracker"
    elif _qv == "favorites":
        st.session_state["pending_section"] = "⭐ Favorites"
    elif _qv == "research":
        st.session_state["pending_section"] = "🧭 Explore"
        st.session_state["pm_force_research"] = True
    st.session_state["pm_q_applied"] = True
_pending_section = st.session_state.pop("pending_section", None)
if _pending_section in SECTIONS:
    st.session_state.nav_page = PAGE_OF[_pending_section]
    st.session_state.section = _pending_section
_last_section = st.session_state.get("last_section")
if _last_section not in SECTIONS:
    _last_section = SECTIONS[0]
    st.session_state.last_section = _last_section
ui_guard.repair_choice_state(st.session_state, "nav_page", list(PAGES), PAGE_OF[_last_section])
with _nav_slot, st.container(key="nav_pages"):
    page = st.segmented_control("Page", list(PAGES), key="nav_page", label_visibility="collapsed",
                                width="stretch", required=True, format_func=PAGE_LABEL.get)
if page not in PAGES:  # tapping the open page un-picks it: stay there
    page = PAGE_OF[_last_section]
views = PAGES[page]
_page_last = st.session_state.get(f"last_view_{page}")
ui_guard.repair_choice_state(st.session_state, "section", views,
                             _last_section if _last_section in views else
                             (_page_last if _page_last in views else views[0]))
if len(views) > 1:
    with _view_slot:
        section = st.selectbox("Page", views, key="section", format_func=VIEW_LABEL.get,
                               label_visibility="collapsed", filter_mode=None)
else:
    section = views[0]
    st.session_state.section = section
if section not in views:
    section = _page_last if _page_last in views else views[0]
st.session_state.last_section = section
st.session_state[f"last_view_{page}"] = section
if not show_sport_nav(section):
    # The chips already rendered above; this marker hides them. The widget
    # stays mounted so the saved sport is still there on the next sports page.
    st.markdown('<div class="bb-hide-sports"></div>', unsafe_allow_html=True)
# Favorites and Tracker live under My bets, so from any other page they took
# two taps. These two open them directly. CSS shows the row on a phone only,
# and My bets already leads with the same two pills.
if page != "🎟️ My bets":
    with _nav_slot, st.container(key="phone_jumps"):
        _jump_fav, _jump_trk = st.columns(2)
        _jump_fav.button("Favorites", key="jump_favorites", width="stretch",
                         on_click=_go_section, args=("⭐ Favorites",))
        _jump_trk.button("Tracker", key="jump_tracker", width="stretch",
                         on_click=_go_section, args=("📊 Tracker",))
# Menu button (filters, profile, saved views live in the side menu) and where you are.
_page_context = PAGE_LABEL.get(page, "Games").upper()
_sport_context = (SPORT_LABEL.get(sport, sport).upper()
                  if show_sport_nav(section) else "")
_context_line = " / ".join(x for x in (_page_context, _sport_context) if x)
_topbar.html(
    '<div class="bb-topbar">'
    '<div class="bb-location"><span class="bb-context">' + _esc(_context_line) + '</span>'
    f'<span class="bb-where">{_esc(VIEW_LABEL.get(section, section))}</span></div></div>')
with _menu_slot:
    st.markdown("### ☰ Menu")
    st.caption("Pages are along the bottom: Games, My bets, Tools and Settings.")
    st.divider()
try:
    with st.container(key="js_side_menu"):
        st.html(_SIDE_MENU_JS, unsafe_allow_javascript=True)
        st.html(_VIEWPORT_JS, unsafe_allow_javascript=True)
        st.html(_GATE_JS, unsafe_allow_javascript=True)
except Exception:
    pass
# Auto-pull runs after Tonight has rendered its saved slate below. This
# keeps a slow multi-game refresh from holding the entire first paint hostage.
# The parlay builder uses the bets from Tonight's open game and the last scan, saved when those
# sections were shown, since the hidden sections no longer run.
pools = st.session_state.get("parlay_pools")
if not isinstance(pools, dict):
    pools = st.session_state["parlay_pools"] = {}
for _pool_key in list(pools):
    # 1,000 rows x every sport/section ever opened stayed in session
    # state forever; only the current sport's pools are ever read.
    if not (isinstance(_pool_key, tuple) and _pool_key[:1] == (sport,)):
        pools.pop(_pool_key, None)
        continue
    pools[_pool_key] = ui_guard.render_rows(pools.get(_pool_key))[:300]
bg_refresh_sync()
bg_refresh_strip(section)
# Auto-pull's meter: it runs after the games draw but shows above them.
with st.container(key="pull_auto"):
    _pull_head = st.empty()
_pull_slots = (_pull_head, st.empty())
if section == "🧭 Explore":
    _pm_page("board")
elif section == "🔥 Streaks":
    streaks_tab(sport)
elif section == "⭐ Favorites":
    _pm_page("favorites")
elif section == "📊 Tracker":
    st.button("📸 Add a bet you placed", key="tracker_add_bet", type="primary", width="stretch",
              on_click=_go_section, args=("📸 Add a bet",))
    kalshi_sync_panel("tracker_kalshi")
    _pm_page("tracker")
elif section == "📸 Add a bet":
    upload_bet_tab(sport)
elif section == "🏟️ Tonight":
    # Games already under way leave Upcoming: point at them instead of hiding them.
    try:
        _path = (SPORTS.get(sport) or (None, None))[1]
        _day = None if sport in ("NFL", "NCAAF") else live_scores.sports_day()
        _live_n = _session_memo(("live_n", sport), 60, lambda: sum(
            1 for g in live_scores.parse_games(live_scores.scoreboard(_path, _day))
            if g["state"] == "in")) if _path else 0
    except Exception:
        _live_n = 0
    if _live_n:
        st.button(f"● {_live_n} {sport} game{'s' if _live_n > 1 else ''} live now: scores and live props",
                  key="goto_live", on_click=_go_section, args=("📺 Live",), width="stretch")
    _tonight_rows = tonight_tab(
        sport, markets, sharp, exchanges, stale_min, min_prob, alts)
    pools[(sport, "tonight")] = ui_guard.render_rows(_tonight_rows)[:300]

    # Stale-while-revalidate: render any saved games/props first, then
    # refresh in this Streamlit run. A successful pull reruns once so the
    # just-saved prices appear; auto_at prevents a repeated pull loop.
    _auto_msg_before = st.session_state.get("auto_msg")
    try:
        auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts, slots=_pull_slots)
    except Exception as _auto_pull_error:
        core.log_fail(f"{sport} auto-pull orchestration", _auto_pull_error)
        st.session_state["auto_msg"] = (
            sport,
            "⚠️ Automatic refresh hit an unexpected error. "
            "Showing any available saved boards; use Refresh to retry."
        )
    _auto_msg_after = st.session_state.get("auto_msg")
    if (isinstance(_auto_msg_after, (list, tuple))
            and len(_auto_msg_after) == 2
            and _auto_msg_after[0] == sport
            and _auto_msg_after != _auto_msg_before):
        _auto_text = str(_auto_msg_after[1])
        if _auto_text.startswith("Pulled ") and not _auto_text.startswith("Pulled 0 of "):
            st.rerun()
        elif "⚠️" in _auto_text or _auto_text.startswith("Pulled 0 of "):
            st.warning(_auto_text)
        else:
            st.caption(_auto_text)
elif section == "📺 Live":
    live_tab(sport, {"markets": markets, "sharp": sharp, "exchanges": exchanges,
                     "stale_min": stale_min, "min_prob": min_prob, "alts": alts})
elif section == "🎯 Close shots":
    close_shots_tab(sport, min_prob)
elif section == "🎁 Promo converter":
    ui_wave1.promo_tab()
elif section == "📉 Line movement":
    ui_wave1.line_movement_tab(sport)
elif section == "🎲 Sim":
    sim_tab(sport)
elif section == "🧾 Analyze a bet":
    analyze_tab(sport)
elif section == "🧮 Check a prop":
    check_tab(sport)
elif section == "💎 Diamond Finder":
    diamond_finder_tab(sport, min_prob)
elif section == "📡 Role-Shift Radar":
    role_shift_radar_tab(sport)
elif section == "📊 Engine Health":
    price_first_section(sport)
    st.divider()
    if sport == "NFL":
        rush_under_section()
        st.divider()
    propline_section()
    st.divider()
    engine_health_tab(sport)
elif section == "🧠 Shadow Trainer":
    shadow_trainer_tab(sport)
elif section == "🔍 Scan":
    pools[(sport, "scan")] = ui_guard.render_rows(
        scan_tab(sport, max_games, min_prob, min_ev, sharp, exchanges,
                 stale_min, hide_flagged))[:300]
elif section == "🧪 Systems":
    system_builder_tab()
elif section == "🎰 Parlay":
    pool_rows = (pools.get((sport, "tonight"), [])
                 + pools.get((sport, "scan"), []))
    pool = {pk(r): r for r in ui_guard.render_rows(pool_rows)[:2000]}
    if not pool:  # direct entry in a new session: build from saved boards, free
        boards = boards_cached(sport, limit=20)
        if isinstance(boards, dict):
            for gv in list(boards.values())[:20]:
                if not isinstance(gv, dict):
                    continue
                judged = rejudge(gv, min_prob)
                judged_rows = (judged.get("rows")
                               if isinstance(judged, dict) else [])
                for r in ui_guard.render_rows(judged_rows):
                    pool[pk(r)] = r
                    if len(pool) >= 2000:
                        break
                if len(pool) >= 2000:
                    break
    n_games = len({ui_guard.text(r.get("event_id"), 100)
                   for r in pool.values()
                   if ui_guard.text(r.get("event_id"), 100)}) or 1
    parlay_tab(list(pool.values()), n_games)
elif section == "📡 Live bets":
    live_bets_tab()
elif section == "🏁 Recap":
    recap_tab()
elif section == "📈 Record":
    track_record()
else:
    settings_tab()
    st.divider()
    my_books_section()
    st.divider()
    train_section(sport)

st.divider()
st.caption("Estimates only, not guarantees. Bet responsibly. 1-800-GAMBLER.")
# Swipeable rows (section menu, sports, market chips) start scrolled to the
# left, so on a phone the picked pill (Parlay, Record, Settings...) sat off
# screen and you couldn't see where you were. Slide each row so its picked
# pill is in view. Horizontal only: never moves the page.
try:
    with st.container(key="js_center_pills"):
        # Installs once; a MutationObserver re-centers whenever the
        # picked pill changes, so reruns needn't re-run the script.
        st.html(_CENTER_PILLS_JS, unsafe_allow_javascript=True)
except Exception:
    pass
slip_bar()
