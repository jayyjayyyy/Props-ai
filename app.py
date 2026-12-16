import hashlib
import json
import os
import re
import requests
import zlib
import numpy as np
import pandas as pd
import streamlit as st
from collections import defaultdict
from datetime import datetime, timedelta, timezone

st.set_page_config(page_title="Better Bets AI", layout="wide",
                   page_icon=os.path.join(os.path.dirname(__file__), "static", "icon.png"))

import core  # noqa: E402
import model  # noqa: E402
import share  # noqa: E402

# Streamlit re-runs this page on every update but keeps imported files in memory, so after a
# deploy the engine could be an older version than the page. Reload any file that changed.
import importlib  # noqa: E402
import bsim.common, bsim.nfl_prep, bsim.nfl, bsim.nba, bsim.nhl, bsim.dfs, bsim.splits, bsim.data, bsim.matchup, bsim.engine, bsim.flex, bsim.report  # noqa: E402,E401
_bsim_new = False
for _mod in (bsim.common, bsim.nfl_prep, bsim.nfl, bsim.nba, bsim.nhl, bsim.dfs, bsim.splits, bsim.data, bsim.matchup, bsim.engine, bsim.flex, bsim.report):
    try:
        _mt = os.path.getmtime(_mod.__file__)
        if getattr(_mod, "_mt", None) is None:
            _mod._mt = _mt
        elif _mt > _mod._mt:
            _mod = importlib.reload(_mod)
            _mod._mt, _bsim_new = _mt, True
    except Exception:
        pass
import freshen  # noqa: E402
# The engine's own helpers come first; if any of them changed, reload the engine too, since
# it copies names out of them (log_fail, devig, ...).
if freshen.freshen(("logutil", "pricing", "profiles", "grading", "learn", "gates", "kalshi_client", "feeds", "signals", "usage_feeds", "names")):
    _bsim_new = True
if _bsim_new:  # the engine holds the simulator: reload it too so it sees the new version
    core.LOADED_AT = 0
for _mod in (core, model, share):
    try:
        if os.path.getmtime(_mod.__file__) > getattr(_mod, "LOADED_AT", 0):
            importlib.reload(_mod)
    except Exception:
        pass
# Files that build on the engine: refresh after it.
freshen.freshen(("teams", "sim_dist", "league_priors", "moneypuck", "nfl_team_stats", "backfill_5wk", "sim", "slip", "ui_auth", "ui_panels", "demo_board", "watchlist", "signals", "bankroll", "validation", "nba_prior", "backtest", "sim_cal", "auto_backfill", "experience", "ease", "quickadd", "appearance", "usage_feeds"))
from core import *  # noqa: E402,F401,F403  (constants + engine functions)
from core import (pk, conflict, parlay_math, american, list_events, tonight_games,  # noqa: E402
                  load_game, load_boards, board_age_min, rejudge, place_bet, my_bets,
                  grade_bets, closing_line_value)

import bankroll  # noqa: E402
import feeds  # noqa: E402
import signals  # noqa: E402
import watchlist  # noqa: E402
import ui_auth  # noqa: E402
import ui_panels  # noqa: E402
import validation  # noqa: E402
import experience  # noqa: E402
import ease  # noqa: E402
import quickadd  # noqa: E402
execution = experience  # seen-vs-got helpers live in experience.py
import appearance  # noqa: E402
import demo_board  # noqa: E402
for _mod in (ui_auth, ui_panels, demo_board):
    try:
        if os.path.getmtime(_mod.__file__) > getattr(_mod, "LOADED_AT", 0):
            importlib.reload(_mod)
            _mod.LOADED_AT = os.path.getmtime(_mod.__file__)
    except Exception:
        pass

DEMO_MODE = demo_board.board_mode(os.environ, getattr(st, "query_params", {}))
DEMO = bool(DEMO_MODE)

FONTS = "".join(
    f"@font-face {{font-family: '{fam}'; font-weight: {w}; font-style: normal; font-display: swap; "
    f"src: url('/app/static/fonts/{file}-latin-{w}-normal.woff2') format('woff2');}}\n"
    for fam, file, ws in (("Big Shoulders Display", "big-shoulders-display", (700, 800, 900)),
                          ("Barlow", "barlow", (400, 500, 600, 700))) for w in ws)

st.markdown("<style>" + FONTS + """
  :root {
    --night: #070D14; --rink: #101C2C; --rink2: #17283A; --line: rgba(245,193,74,.16);
    --chalk: #F4F1E8; --fog: #9AABBC; --hit: #3DDC97; --miss: #FF5C6C; --heat: #F5C14A;
    --gold: #F5C14A; --wait: #C4B5FD; --display: 'Big Shoulders Display', 'Arial Narrow', sans-serif;
    --body: 'Barlow', system-ui, sans-serif;
  }
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(90% 38% at 50% -6%, rgba(255,214,140,.10), transparent 70%),
      var(--night);
  }
  [data-testid="stAppViewContainer"] :where(p, div, span, label, button, input, li, summary, a, td, th):not([data-testid="stIconMaterial"]):not([data-testid^="stExpanderIcon"]):not(.material-symbols-rounded) {
    font-family: var(--body);
  }
  /* status box icons (the red error one) carry their own test id, so they need the icon font back */
  [data-testid^="stExpanderIcon"] {font-family: "Material Symbols Rounded" !important;}
  h1, h2, h3, [data-testid="stHeading"] * {font-family: var(--display) !important; letter-spacing: .01em;}
  h2, h3 {font-weight: 800 !important;}
  .block-container {padding-top: 2.2rem; padding-bottom: 6.5rem; max-width: 760px;}
  html, body, [data-testid="stAppViewContainer"] {overflow-x: hidden;}
  /* pinned slip + Open Parlay button, clear of the phone home bar */
  .slip {bottom: calc(64px + env(safe-area-inset-bottom, 0px)) !important;}
  .st-key-slip_open_parlay {position: fixed !important; left: 50%; transform: translateX(-50%);
      bottom: calc(10px + env(safe-area-inset-bottom, 0px)); z-index: 999991;
      width: min(560px, calc(100% - 24px));}
  .st-key-slip_open_parlay button {box-shadow: 0 12px 30px rgba(0,0,0,.5);}
  .block-container {padding-bottom: calc(11rem + env(safe-area-inset-bottom, 0px)) !important;}
  /* truly compact cards: smaller ring column, tighter foot */
  .tk-compact .tk-body {grid-template-columns: 76px minmax(0, 1fr) !important; gap: 10px !important;}
  .tk-compact .sb.rg, .tk-compact .sb.rg .ring {width: 72px !important; height: 72px !important;}
  .tk-compact .tk-foot {margin-top: 4px;}
  @media (max-width: 640px) {
    .block-container {padding-left: .7rem; padding-right: .7rem;}
    .stButton button, [data-testid="stPopover"] button, [data-baseweb="tab"] {min-height: 44px;}
    .tk-body {grid-template-columns: 108px minmax(0, 1fr) !important; align-items: start;}
    .bars {grid-template-columns: 92px 1fr 52px;}
    .tiles, .hero-stats {grid-template-columns: repeat(2, 1fr) !important;}
    .mast .wm {font-size: 2.15rem;}
  }

  /* masthead */
  .mast {display: flex; align-items: flex-end; justify-content: space-between; gap: 12px;
      padding: 4px 2px 14px; border-bottom: 2px solid var(--chalk); margin-bottom: 12px;}
  .mast .wm {font-family: var(--display); font-weight: 900; font-size: 2.6rem; line-height: .9;
      color: var(--chalk); letter-spacing: -.01em;}
  .mast .wm i {font-style: normal; color: var(--hit);}
  .mast .dt {text-align: right; color: var(--fog); font-size: .82rem; line-height: 1.3;}
  .mast .dt b {display: block; color: var(--chalk); font-family: var(--display); font-weight: 800;
      font-size: 1.15rem; letter-spacing: .02em;}

  /* sport chips */
  div[data-testid="stElementContainer"]:has(> div[data-testid="stButtonGroup"]) button p {font-weight: 700;}
  /* tabs */
  [data-baseweb="tab-list"] {gap: 4px;}
  [data-baseweb="tab"] p {font-family: var(--display) !important; font-weight: 800; font-size: 1.08rem;}
  [data-baseweb="tab-highlight"] {background: var(--hit) !important; height: 3px !important;}
  /* What it learned card */
  .learned {border: 1px solid rgba(43,212,125,.35); border-radius: 14px; padding: 12px 14px; margin: 6px 0 12px;
      background: linear-gradient(180deg, rgba(43,212,125,.10), rgba(9,19,32,.6)); box-shadow: 0 0 18px rgba(43,212,125,.15);}
  .learned .lt {font-family: var(--display); font-weight: 800; font-size: 1.1rem; margin-bottom: 6px;}
  .learned .lr {display: flex; flex-direction: column; padding: 6px 0; border-top: 1px solid rgba(255,255,255,.07);}
  .learned .lr b {font-size: .92rem;} .learned .lr span {font-size: .9rem; opacity: .85;}
  /* section picker (replaced the 8 top tabs so only the open section runs) */
  .st-key-section_nav button {min-height: 44px;}
  .st-key-section_nav button p {font-family: var(--display) !important; font-weight: 800; font-size: 1.02rem;}

  /* buttons */
  .stButton button, [data-testid="stPopover"] button {border-radius: 10px; font-weight: 600;
      border: 1px solid var(--line); background: var(--rink2); color: var(--chalk);}
  .stButton button[kind="primary"] {background: var(--hit); color: var(--night); border-color: var(--hit);
      font-weight: 700;}
  .stButton button:focus-visible {outline: 2px solid var(--heat); outline-offset: 2px;}

  /* scoreboard strip */
  .tiles {display: grid; grid-template-columns: repeat(4, 1fr); margin: 4px 0 12px;
      background: #0A1522; border: 1px solid var(--line); border-radius: 12px; overflow: hidden;}
  .tile {padding: 8px 10px 9px; border-right: 1px solid var(--line); text-align: center;}
  .tile:last-child {border-right: 0;}
  .tl {font-size: .72rem; color: var(--fog); line-height: 1.2;}
  .tv {font-family: var(--display); font-size: 2rem; font-weight: 900; line-height: 1.05;}
  @media (max-width: 640px) {.tv {font-size: 1.7rem;} .tl {font-size: .66rem;}}

  /* the ticket */
  [data-testid="stHeader"] {background: rgba(13,27,42,.88); backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {
      background: linear-gradient(180deg, var(--rink2), var(--rink) 70px);
      border: 1.5px solid var(--edge) !important; border-radius: 14px; padding: 16px !important;
      box-sizing: border-box;
  }
  .tk-head {display: flex; justify-content: space-between; align-items: center; gap: 8px;
      height: 32px; font-size: .78rem; color: var(--fog);}
  .tk-head .gm {white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;}
  /* live score strip on cards / game header (display only) */
  .lv {display: inline-block; margin: 2px 0 8px; padding: 3px 10px; border-radius: 999px;
      font-family: var(--display); font-weight: 800; font-size: .92rem; letter-spacing: .02em;
      font-variant-numeric: tabular-nums; white-space: nowrap; max-width: 100%;
      overflow: hidden; text-overflow: ellipsis;}
  .lv-live {background: rgba(255,92,108,.16); color: #FFB3BA; border: 1px solid rgba(255,92,108,.45);}
  .lv-final {background: rgba(154,171,188,.14); color: var(--chalk); border: 1px solid var(--line);}
  .lv-postponed {background: rgba(245,193,74,.14); color: var(--heat); border: 1px solid rgba(245,193,74,.4);}
  .mu .mid .sc {font-family: var(--display); font-weight: 900; font-size: 1.45rem; color: var(--chalk);
      font-variant-numeric: tabular-nums; line-height: 1.05;}
  .mu .mid .lvp {font-size: .72rem; font-weight: 700; color: #FFB3BA; white-space: nowrap;}
  .mu .mid .lvp.fin {color: var(--fog);}
  .tk-body {display: grid; grid-template-columns: 104px 1fr; gap: 14px; align-items: center;}
  .sb {text-align: center; padding: 6px 4px 8px; border-radius: 10px; background: #0A1522;
      border: 1px solid var(--line);}
  .sb .num {font-family: var(--display); font-weight: 900; font-size: 3.4rem; line-height: .9;
      font-variant-numeric: tabular-nums;}
  .sb .num span {font-size: 1.5rem; margin-left: 1px;}
  .sb .lbl {font-size: .7rem; color: var(--fog); margin-top: 2px;}
  .meter {height: 5px; border-radius: 9px; background: rgba(138,155,176,.18); margin: 6px 6px 0;
      overflow: hidden;}
  .meter i {display: block; height: 100%; border-radius: 9px;}
  .tk-who {display: flex; align-items: center; gap: 10px; min-width: 0;}
  .tk-name {font-size: .86rem; color: var(--fog); font-weight: 600;}
  .tk-pick {font-family: var(--display); font-weight: 800; font-size: 1.65rem; line-height: 1;
      color: var(--chalk);}
  .tk-odds {margin-top: 6px; font-size: .88rem; color: var(--fog);}
  .vb {margin-top: 4px; font-size: .8rem; color: var(--fog);}
  .vb b {color: #f8fafc; font-weight: 700;}
  .sd .bkp {font-size: .72rem; opacity: .75; margin-top: -2px;}
  .tk-odds b {font-family: var(--display); font-size: 1.25rem; color: var(--chalk); font-weight: 800;
      margin-right: 3px;}
  .pc-sub {font-size: .8rem; color: var(--fog); margin-top: 4px;}
  .tk-foot {margin-top: 10px;}

  .pill {display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: .74rem;
      font-weight: 700; margin: 6px 6px 0 0; white-space: nowrap;}
  .p-ev {background: rgba(43,212,125,.15); color: var(--hit);}
  .p-pr {background: rgba(138,155,176,.16); color: var(--chalk);}
  .p-warn {background: rgba(255,176,32,.14); color: var(--heat);}
  .p-good {background: rgba(43,212,125,.15); color: var(--hit);}
  .vr {margin: 2px 0 8px; text-align: left; padding: 8px 10px; border-radius: 10px; background: rgba(255,255,255,.05);
        border: 1px solid rgba(255,255,255,.08);}
  .vr-top {display: flex; justify-content: space-between; align-items: baseline; gap: 8px;}
  .vr-l {font-family: var(--display); font-weight: 900; font-size: 1.15rem; letter-spacing: .02em; text-transform: uppercase;}
  .vr-c {font-size: .8rem; opacity: .85;} .vr-c b {font-size: 1.05rem;}
  .vr-d {display: flex; gap: 3px; margin: 6px 0;} .vr-d i {flex: 1; height: 5px; border-radius: 3px;}
  .vr-b {font-size: .8rem;} .vr-b b {font-family: var(--display); font-size: 1rem; font-weight: 800;} .vr-s {opacity: .6; font-size: .72rem;}
  .vd {display: inline-block; padding: 3px 10px; border-radius: 6px; font-family: var(--display);
      font-weight: 800; font-size: .95rem; letter-spacing: .02em; white-space: nowrap; color: var(--night);}

  .gates {display: flex; flex-wrap: wrap; gap: 5px; margin: 10px 0 4px;}
  .gt {font-size: .74rem; padding: 3px 8px; border-radius: 6px; font-weight: 700;
      background: rgba(138,155,176,.12); color: var(--fog);}
  .g-pass {background: rgba(43,212,125,.14); color: var(--hit);}
  .g-fail {background: rgba(255,90,95,.12); color: var(--miss);}
  .g-pending {background: rgba(185,166,255,.14); color: var(--wait);}
  .g-caution {background: rgba(255,176,32,.14); color: var(--heat);}
  .gw {font-size: .82rem; color: var(--chalk); padding: 3px 0; opacity: .92;}
  .gw b {color: var(--chalk);} .gw ul {margin: 2px 0 0 18px; padding: 0;}
  .xl {font-size: .84rem; color: var(--chalk); padding: 3px 0; opacity: .9;}
  .xl b {font-family: var(--display); font-size: 1rem;}

  .bars {display: grid; grid-template-columns: 108px 1fr 60px; gap: 6px 10px; align-items: center;
      font-size: .78rem; margin-top: 10px;}
  .bars .l {color: var(--fog);}
  .bars .v {color: var(--chalk); font-weight: 700; text-align: right;}
  .bars .t {height: 6px; border-radius: 99px; background: rgba(138,155,176,.15); overflow: hidden;}
  .bars .f {height: 100%; border-radius: 99px;}
  .hist {margin-top: 12px; padding: 8px 10px 4px; border-radius: 10px; background: #0A1522;}
  .hist-t {font-size: .78rem; color: var(--chalk); margin-bottom: 2px;}
  .hist-n {font-size: .68rem; color: var(--fog); margin-top: 2px;}
  .opts {margin-top: 7px; padding: 7px 9px; border: 1px solid var(--line);
    border-radius: 10px; font-size: .8rem; line-height: 1.45; color: var(--fog);}
  .opt-head {color: var(--chalk);}
  .opt-val {color: var(--hit); font-weight: 600;}
  .opt-books {opacity: .85;}
  .opt-flag {color: var(--heat);}
  .opt-more {opacity: .8; font-style: italic;}
  .bks {margin-top: 8px; font-size: .82rem;}
  .bks summary {cursor: pointer; color: var(--heat); font-size: .8rem; font-weight: 600;}
  /* Full card: the deep detail waits behind one tap so a card reads at a glance on a phone. */
  .tk-more {margin-top: 10px; border-top: 1px solid var(--line); padding-top: 4px;}
  .tk-more > summary {list-style: none; justify-content: center; gap: 6px; border: 1px solid var(--line);
    border-radius: 999px; padding: 6px 14px; margin: 6px auto 0; width: fit-content;
    background: rgba(245,193,74,.06); letter-spacing: .02em;}
  .tk-more > summary::-webkit-details-marker {display: none;}
  .tk-more > summary::after {content: "▾"; transition: transform .2s ease;}
  .tk-more[open] > summary::after {transform: rotate(180deg);}
  .tk-more[open] > summary {margin-bottom: 8px;}
  .more-sec {margin-top: 8px;}
  .tk-why {font-size: .84rem; color: var(--chalk); margin: 2px 0 6px; line-height: 1.35;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;}
  .tk-why-no {color: var(--fog);}
  .more-h {font-family: var(--display); font-weight: 800; letter-spacing: .06em; text-transform: uppercase;
    font-size: .78rem; color: var(--fog); margin-bottom: 4px;}
  .bk {display: grid; grid-template-columns: 1.3fr 1.3fr .8fr .8fr; gap: 6px; padding: 4px 0;
      border-bottom: 1px solid var(--line); color: var(--chalk);}

  .dots {display: inline-flex; gap: 3px; vertical-align: middle;}
  .dots i {width: 9px; height: 9px; border-radius: 2px; display: inline-block;}
  .dots i.h {background: var(--hit);} .dots i.m {background: var(--miss); opacity: .7;}

  .im {display: inline-block; background-size: cover; background-position: center top;
      background-repeat: no-repeat;}
  .im.lg, .im.tlogo {background-size: contain; background-position: center;}
  .lg {width: 18px; height: 18px; vertical-align: -4px; margin-right: 6px;}
  .hs {width: 48px; height: 48px; border-radius: 50%; flex: 0 0 auto; background-color: var(--rink2);
      border: 2px solid var(--line);}
  .hs.sm {width: 26px; height: 26px; vertical-align: -8px; margin-right: 6px; border-width: 1px;}


  /* recap cards: even outline on all sides */
  .rcap {background: linear-gradient(145deg, rgba(31,52,79,.72), rgba(16,30,48,.62));
      border: 1px solid rgba(160,195,240,.35); border-radius: 14px;
      padding: 10px 14px 12px; margin: 0 0 10px; box-sizing: border-box;}
  .rcap-head {display: flex; justify-content: flex-end; margin-bottom: 4px;}
  .rcap-pill {font-family: var(--display); font-weight: 800; font-size: .85rem;
      padding: 2px 10px; border-radius: 999px; border: 1px solid var(--line);
      color: var(--chalk); white-space: nowrap;}
  .rcap-live {background: rgba(255,92,108,.16); color: #FFB3BA; border-color: rgba(255,92,108,.45);}
  .rcap-final {background: rgba(61,220,151,.14); color: var(--hit); border-color: rgba(61,220,151,.4);}
  .rcap-off {background: rgba(245,193,74,.14); color: var(--heat); border-color: rgba(245,193,74,.4);}
  .rcap-row {display: flex; justify-content: space-between; align-items: baseline; gap: 10px;
      padding: 3px 0; color: var(--fog);}
  .rcap-row .rcap-team {font-family: var(--display); font-weight: 700; font-size: 1.15rem;
      min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;}
  .rcap-row .rcap-team small {font-family: var(--body); font-size: .72rem; font-weight: 600;}
  .rcap-row .rcap-score {font-family: var(--display); font-weight: 900; font-size: 1.5rem;
      font-variant-numeric: tabular-nums;}
  .rcap-won {color: var(--chalk);}
  .rcap-won .rcap-score {color: var(--hit);}
  .rcap-venue {font-size: .72rem; color: var(--fog); margin-top: 2px;}
  .rcap-mark {font-size: .8rem; color: var(--heat); margin-top: 4px;}

  /* matchup rows (game list) */
  .mu {display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 8px;
      padding: 12px 14px 10px; background: var(--rink); border: 1px solid var(--line);
      border-radius: 14px 14px 0 0; border-bottom: 0;}
  .mu .tm {display: flex; align-items: center; gap: 8px; min-width: 0;}
  .mu .tm.r {flex-direction: row-reverse; text-align: right;}
  .mu .tm .nm {font-family: var(--display); font-weight: 800; font-size: 1.35rem; line-height: 1;
      color: var(--chalk);}
  .mu .tm .rc {font-size: .72rem; color: var(--fog);}
  .mu .tlogo {width: 40px; height: 40px; flex: 0 0 auto;}
  .mu .mid {text-align: center;}
  .mu .mid .t {font-family: var(--display); font-weight: 900; font-size: 1.3rem; color: var(--chalk);}
  .mu .mid .s {font-size: .72rem; color: var(--fog); white-space: nowrap;}
  .mu .mid .s b {color: var(--hit);} .mu .mid .s em {font-style: normal; color: var(--heat); font-weight: 700;}
  div[data-testid="stElementContainer"]:has(.mu) + div[data-testid="stElementContainer"] .stButton button {
      border-radius: 0 0 14px 14px; margin-top: -16px; background: var(--rink2);
      border-color: var(--line); color: var(--hit); font-weight: 700;}

  /* game header */
  .gh {padding: 14px 16px 12px; border-radius: 14px; margin-bottom: 10px; border: 1px solid var(--line);}
  .gh > div {font-size: .82rem; color: var(--fog);}
  .ghm {display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 8px; margin-bottom: 8px;}
  .ghm .tm {display: flex; flex-direction: column; align-items: center; gap: 4px; text-align: center;
      font-family: var(--display); font-weight: 800; color: var(--chalk); font-size: 1.2rem; line-height: 1;}
  .ghm .at {font-family: var(--display); color: var(--fog); font-weight: 800; font-size: 1.4rem;}
  .tlogo {width: 58px; height: 58px;}

  /* every-player list */
  details.pl {background: var(--rink); border: 1px solid var(--line); border-radius: 14px;
      margin-bottom: 8px; overflow: hidden;}
  details.pl[open] {border-color: rgba(255,176,32,.35);}
  .pl > summary {display: flex; align-items: center; gap: 10px; padding: 9px 12px; cursor: pointer;
      list-style: none;}
  .pl > summary::-webkit-details-marker {display: none;}
  .pn {flex: 1; min-width: 0;}
  .pn b {font-family: var(--display); font-weight: 800; font-size: 1.25rem; color: var(--chalk);}
  .pn div {font-size: .76rem; color: var(--fog); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  .chs {display: flex; gap: 4px;}
  .ch {font-family: var(--display); font-size: .95rem; font-weight: 800; padding: 1px 8px; border-radius: 6px;}
  .c-play {background: var(--hit); color: var(--night);}
  .c-hi {background: var(--heat); color: var(--night);}
  .c-pend {background: rgba(185,166,255,.2);}
  .plb {padding: 0 10px 8px;}
  .pm {border-top: 1px solid var(--line);}
  .pm summary {display: grid; grid-template-columns: 1.05fr 1fr 1fr; gap: 6px; padding: 8px 2px;
      cursor: pointer; list-style: none; align-items: center;}
  .pm summary::-webkit-details-marker {display: none;}
  .pm .mk {font-size: .82rem; color: var(--fog);}
  .pm .mk b {font-family: var(--display); font-weight: 800; font-size: 1.05rem; color: var(--chalk);}
  .sd {border-radius: 10px; padding: 5px 8px; background: #0A1522; line-height: 1.25;
      border: 1px solid transparent;}
  .sd .pc {font-family: var(--display); font-size: 1.6rem; font-weight: 900; line-height: 1;}
  .sd .od {font-size: .72rem; color: var(--fog);} .sd .od b {color: var(--chalk);}
  .sd.hi {border-color: var(--heat); background: rgba(255,176,32,.08);}
  .sd.play {border-color: var(--hit); background: rgba(43,212,125,.1);}
  .sd .tg {font-family: var(--display); font-size: .82rem; font-weight: 800; margin-top: 2px;}
  .sd .gi {letter-spacing: -1px; font-size: .62rem;}
  .pmb {padding: 4px 4px 10px;}
  .alt {display: grid; grid-template-columns: .6fr 1fr 1fr; gap: 6px; padding: 3px 0; font-size: .8rem;
      color: var(--chalk); border-bottom: 1px solid var(--line);}

  .leg {display: flex; justify-content: space-between; gap: 10px; padding: 8px 0;
      border-bottom: 1px solid var(--line); font-size: .9rem;}
  .leg span {color: var(--fog);}
  .bigodds {text-align: center; font-size: .95rem; color: var(--fog); margin-top: -6px;}
  .bigodds b {font-family: var(--display); font-size: 2rem; color: var(--chalk);}

  /* bet slip */
  .slip {position: fixed; left: 50%; transform: translateX(-50%); bottom: 14px; z-index: 999990;
      width: min(560px, calc(100% - 24px)); display: flex; justify-content: space-between; align-items: center;
      gap: 10px; padding: 10px 16px; border-radius: 12px; font-size: .86rem; color: var(--night);
      background: var(--chalk); box-shadow: 0 12px 30px rgba(0,0,0,.5);}
  .slip b {font-family: var(--display); font-size: 1.3rem; font-weight: 900;}
  .slip .go {font-weight: 700; font-size: .78rem; color: var(--night); opacity: .7;}
  .mc {display: grid; grid-template-columns: 1fr 70px 38px; gap: 2px 8px; align-items: center;
      padding: 5px 0; border-bottom: 1px solid var(--line); font-size: .8rem; color: var(--chalk);}
  .mc em {grid-column: 1 / -1; font-style: normal; color: var(--fog); font-size: .74rem;}
  .mc b {text-align: right; font-family: var(--display); font-size: 1rem;}
  .mcb {height: 5px; border-radius: 9px; background: rgba(138,155,176,.16); overflow: hidden;}
  .mcb i {display: block; height: 100%;}
  ul.mn {margin: 6px 0 0 18px; padding: 0; font-size: .78rem; color: var(--heat);}

  /* ================= v3: glass, glow, light ================= */
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(60% 40% at 12% -4%, rgba(43,212,125,.16), transparent 70%),
      radial-gradient(55% 38% at 92% 2%, rgba(64,170,255,.16), transparent 70%),
      radial-gradient(70% 50% at 50% 110%, rgba(255,176,32,.07), transparent 70%),
      linear-gradient(rgba(13,27,42,.0), rgba(13,27,42,.0)),
      repeating-linear-gradient(0deg, rgba(148,190,255,.035) 0 1px, transparent 1px 48px),
      repeating-linear-gradient(90deg, rgba(148,190,255,.035) 0 1px, transparent 1px 48px),
      var(--night);
    background-attachment: fixed;
  }
  .mast {border-bottom: 0; position: relative;}
  .mast::after {content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 2px;
      background: linear-gradient(90deg, transparent, var(--hit) 20%, #40AAFF 60%, transparent);
      box-shadow: 0 0 14px rgba(43,212,125,.55);}
  .mast .wm {background: linear-gradient(180deg, #ffffff 0%, #dfe7f1 42%, #8fa2b8 52%, #f6f3ea 100%);
      -webkit-background-clip: text; background-clip: text; color: transparent;
      filter: drop-shadow(0 2px 10px rgba(120,170,255,.18));}
  .mast .wm i {-webkit-text-fill-color: var(--hit); color: var(--hit);
      text-shadow: 0 0 18px rgba(43,212,125,.65), 0 0 2px rgba(43,212,125,.9);}

  /* glass surfaces */
  .mu, details.pl, .tiles, .gh, .rstrip, .hist, .sb {
      background: linear-gradient(145deg, rgba(31,52,79,.72), rgba(16,30,48,.62)) !important;
      backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
      border: 1px solid rgba(160,195,240,.16) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.07), 0 10px 30px rgba(0,0,0,.25);}
  .mu .tlogo, .ghm .tlogo {filter: drop-shadow(0 0 10px rgba(255,255,255,.18));}
  .mu .cd {font-size: .68rem; font-weight: 700; color: var(--heat); letter-spacing: .02em;
      text-shadow: 0 0 10px rgba(255,176,32,.5);}

  /* LED numbers */
  .sb .num, .tv, .sd .pc, .slip b, .mc b {text-shadow: 0 0 16px currentColor, 0 0 2px currentColor;}
  .meter i, .bars .f, .mcb i {box-shadow: 0 0 10px currentColor;}
  .sb {box-shadow: inset 0 0 24px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,255,255,.06) !important;}

  /* tickets: glass + lit edge + verdict glow + one holographic sweep on the best ones */
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) {
      position: relative; overflow: hidden;
      background: linear-gradient(160deg, rgba(36,60,92,.92), rgba(18,33,53,.94) 55%, rgba(14,26,42,.96)) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 0 1px rgba(160,195,240,.14);}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play) {
      box-shadow: inset 0 1px 0 rgba(255,255,255,.14), inset 0 0 0 1px rgba(43,212,125,.55),
                  inset 0 0 38px rgba(43,212,125,.16);}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high) {
      box-shadow: inset 0 1px 0 rgba(255,255,255,.14), inset 0 0 0 1px rgba(255,176,32,.5),
                  inset 0 0 38px rgba(255,176,32,.12);}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play)::after,
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high)::after {
      content: ""; position: absolute; inset: 0; pointer-events: none;
      background: linear-gradient(105deg, transparent 38%, rgba(255,255,255,.10) 46%, rgba(140,220,255,.12) 50%,
                  rgba(255,230,170,.08) 54%, transparent 62%);
      background-size: 250% 100%; animation: sheen 7s ease-in-out infinite;}
  @keyframes sheen {0%, 55% {background-position: 160% 0;} 100% {background-position: -60% 0;}}
  .vd {box-shadow: 0 0 18px rgba(255,255,255,.12);}
  .tk.v-play .vd {box-shadow: 0 0 20px rgba(43,212,125,.6);}
  .tk.v-high .vd {box-shadow: 0 0 20px rgba(255,176,32,.55);}
  .p-hot {background: linear-gradient(90deg, rgba(255,90,95,.22), rgba(255,176,32,.22)); color: #FFD27A;
      box-shadow: 0 0 12px rgba(255,140,60,.25);}

  /* chips, segmented controls, buttons */
  [data-testid="stButtonGroup"] button {background: rgba(27,47,72,.6); backdrop-filter: blur(8px);
      border: 1px solid rgba(160,195,240,.18); transition: box-shadow .2s, border-color .2s;}
  [data-testid="stButtonGroup"] button[kind*="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"],
  [data-testid="stButtonGroup"] button[aria-pressed="true"] {
      border-color: var(--hit) !important; background: rgba(43,212,125,.14) !important;
      box-shadow: 0 0 0 1px rgba(43,212,125,.5), 0 0 18px rgba(43,212,125,.35);}
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
      background: linear-gradient(180deg, rgba(40,66,99,.75), rgba(24,42,66,.75)); backdrop-filter: blur(8px);
      border: 1px solid rgba(160,195,240,.2); box-shadow: inset 0 1px 0 rgba(255,255,255,.08);}
  .stButton button[kind="primary"] {background: linear-gradient(180deg, #4BE89A, #22B868); color: #062014;
      border-color: #4BE89A; box-shadow: 0 0 22px rgba(43,212,125,.45), inset 0 1px 0 rgba(255,255,255,.4);}
  [data-baseweb="tab-highlight"] {box-shadow: 0 0 12px rgba(43,212,125,.8);}
  [data-baseweb="tab"][aria-selected="true"] p {text-shadow: 0 0 12px rgba(43,212,125,.55);}

  /* every-player rows */
  .sd {background: rgba(9,19,32,.7); box-shadow: inset 0 1px 0 rgba(255,255,255,.04);}
  .sd.play {box-shadow: 0 0 0 1px var(--hit), 0 0 18px rgba(43,212,125,.25); border-color: transparent;}
  .sd.hi {box-shadow: 0 0 0 1px var(--heat), 0 0 18px rgba(255,176,32,.22); border-color: transparent;}
  .c-play {box-shadow: 0 0 14px rgba(43,212,125,.55);} .c-hi {box-shadow: 0 0 14px rgba(255,176,32,.5);}
  .hs {box-shadow: 0 0 0 2px rgba(160,195,240,.25), 0 0 16px rgba(64,170,255,.25);}

  /* record strip */
  .ten {border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px; margin: 2px 0 12px;
      background: linear-gradient(135deg, rgba(245,193,74,.10), rgba(61,220,151,.06));}
  .ten-t {font-family: var(--display); font-weight: 800; font-size: 1.05rem; margin-bottom: 8px;}
  .ten-g {display: grid; grid-template-columns: 1fr 1fr; gap: 8px;}
  .ten-c {background: rgba(255,255,255,.04); border-radius: 10px; padding: 8px 10px; min-width: 0;}
  .ten-c small {display: block; color: var(--fog); font-size: .72rem; text-transform: uppercase; letter-spacing: .04em;}
  .ten-c b {display: block; overflow-wrap: anywhere;}
  .why {margin-top: 8px; font-size: .92rem;}
  .why li {margin: 2px 0;}
  .rstrip {display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-radius: 14px; margin: 2px 0 12px;}
  .rstrip .rt {font-size: .72rem; color: var(--fog); flex: 0 0 auto;}
  .rs {flex: 1; display: flex; flex-direction: column; align-items: center; line-height: 1.15;}
  .rs span {font-size: .72rem; color: var(--fog);}
  .rs b {font-family: var(--display); font-size: 1.5rem; font-weight: 900; text-shadow: 0 0 14px currentColor;}
  .rs em {font-style: normal; font-size: .72rem; color: var(--chalk);}

  /* bet slip: glass with a neon edge */
  .slip {background: rgba(242,239,230,.94); box-shadow: 0 0 0 1px rgba(43,212,125,.7), 0 0 26px rgba(43,212,125,.35),
      0 12px 30px rgba(0,0,0,.5);}
  .slip b {text-shadow: none;}

  /* ================= v4: sharper, glossier, names that fit ================= */
  :root {--gloss: linear-gradient(180deg, rgba(255,255,255,.13) 0%, rgba(255,255,255,.04) 38%,
                                  rgba(255,255,255,0) 50%, rgba(255,255,255,0) 100%);
         --edge: rgba(190,215,250,.26);}
  /* sharper corners everywhere */
  .mu {border-radius: 10px 10px 0 0 !important;}
  div[data-testid="stElementContainer"]:has(.mu) + div[data-testid="stElementContainer"] .stButton button {border-radius: 0 0 10px 10px !important;}
  details.pl, .tiles, .gh, .rstrip, .hist {border-radius: 10px !important;}
  .sb, .sd, .alt, .mc {border-radius: 6px !important;}
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button,
  [data-testid="stButtonGroup"] button, .stTextInput input, [data-baseweb="input"], [data-baseweb="select"] > div {border-radius: 7px !important;}
  .gt, .vd, .ch, .pill {border-radius: 4px !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) {border-radius: 10px !important;}

  /* gloss: a glassy top highlight on every surface, crisp bright top edge */
  .mu, details.pl, .tiles, .gh, .rstrip, .hist {
      background: var(--gloss), linear-gradient(145deg, rgba(33,56,86,.78), rgba(15,28,46,.7)) !important;
      border-color: var(--edge) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.22), inset 0 -1px 0 rgba(0,0,0,.35), 0 12px 28px rgba(0,0,0,.32) !important;}
  .sb {background: linear-gradient(180deg, rgba(255,255,255,.09), rgba(255,255,255,0) 46%), #07111D !important;
      border-color: rgba(190,215,250,.2) !important;}
  .sd {background: linear-gradient(180deg, rgba(255,255,255,.07), rgba(255,255,255,0) 50%), rgba(8,17,29,.78) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) {
      background: var(--gloss), linear-gradient(160deg, rgba(40,66,100,.94), rgba(18,33,53,.96) 55%, rgba(12,23,38,.97)) !important;}
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
      background: linear-gradient(180deg, rgba(255,255,255,.14), rgba(255,255,255,.03) 48%, rgba(0,0,0,.08) 52%),
                  linear-gradient(180deg, #24405F, #172B44) !important;
      border: 1px solid var(--edge) !important; box-shadow: inset 0 1px 0 rgba(255,255,255,.25), 0 2px 8px rgba(0,0,0,.3) !important;}
  .stButton button[kind="primary"] {
      background: linear-gradient(180deg, rgba(255,255,255,.45), rgba(255,255,255,.08) 48%, rgba(0,0,0,.06) 52%),
                  linear-gradient(180deg, #45E596, #1FAE62) !important; border-color: #6CF0AE !important;
      box-shadow: 0 0 22px rgba(43,212,125,.45), inset 0 1px 0 rgba(255,255,255,.55) !important;}
  .vd {background-image: linear-gradient(180deg, rgba(255,255,255,.45), rgba(255,255,255,.05) 50%, rgba(0,0,0,.05) 52%) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 18px rgba(255,255,255,.12);}
  .ch, .c-play, .c-hi {background-image: linear-gradient(180deg, rgba(255,255,255,.4), rgba(255,255,255,0) 55%);}
  .gt {box-shadow: inset 0 1px 0 rgba(255,255,255,.1);}
  .tk-head {position: relative;}

  /* sharper type */
  .tk-pick, .mu .tm .nm, .ghm .tm, .pn b, .sb .num, .tv, .sd .pc, .mast .wm {letter-spacing: -.005em;
      -webkit-font-smoothing: antialiased; text-rendering: geometricPrecision;}
  .tk-pick {text-shadow: 0 1px 0 rgba(0,0,0,.35);}

  /* long names: shrink, then trim — never spill out of the card */
  .tk-body > div:last-child, .tk-who > div, .pn, .mu .tm .tx, .ghm .tm {min-width: 0;}
  .tk-name, .pn b, .pn div {display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  .tk-pick {overflow-wrap: anywhere; hyphens: auto;}
  .tk-pick.fit-m {font-size: 1.38rem;} .tk-pick.fit-s {font-size: 1.16rem; line-height: 1.05;}
  .pn b.fit-m {font-size: 1.08rem;} .pn b.fit-s {font-size: .98rem;}
  .mu .tm .nm {white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  .mu .tm .nm.fit-m {font-size: 1.12rem;} .mu .tm .nm.fit-s {font-size: .98rem;}
  .mu {grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) !important; gap: 6px !important;}
  .mu .tm {gap: 6px !important;} .mu .tlogo {width: 34px; height: 34px;}
  .ghm {grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) !important;}
  .ghm .tm span {display: block; max-width: 100%; overflow-wrap: anywhere;}
  .ghm .tm span.fit-m {font-size: 1.02rem;} .ghm .tm span.fit-s {font-size: .9rem;}
  .sd .od {overflow: hidden; text-overflow: ellipsis;}
  .tk-body {grid-template-columns: 96px minmax(0, 1fr) !important; gap: 12px !important;}
  .sb .num {font-size: 3.1rem;}
  @media (max-width: 380px) {.tk-body {grid-template-columns: 84px minmax(0, 1fr) !important;} .sb .num {font-size: 2.7rem;}}

  .pm summary {grid-template-columns: minmax(0, .78fr) minmax(0, 1fr) minmax(0, 1fr) !important;}
  .pm .mk b {overflow-wrap: anywhere; font-size: .98rem;}
  .sd {min-width: 0; overflow: hidden;}
  .sd .dots {display: flex; width: 100%; gap: 2px;}
  .sd .dots i {flex: 1 1 0; max-width: 9px; width: auto; aspect-ratio: 1; height: auto;}
  .sd .od {white-space: nowrap;}
  .mast .wm {font-size: clamp(1.9rem, 9.4vw, 2.6rem); white-space: nowrap;}
  .mast .dt b {font-size: clamp(.95rem, 4vw, 1.15rem);}

  /* ================= ring gauges ================= */
  .ring {display: block; margin: 0 auto; overflow: visible;}
  .ring .rv {paint-order: stroke; stroke: rgba(0,0,0,.25); stroke-width: .6px;}
  .sb.rg {padding: 2px !important; display: flex; align-items: center; justify-content: center;}
  .tk-body {grid-template-columns: 116px minmax(0, 1fr) !important;}
  @media (max-width: 380px) {.tk-body {grid-template-columns: 104px minmax(0, 1fr) !important;}
      .sb.rg .ring {width: 100px; height: 100px;}}
  .gz {display: grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); gap: 8px; margin: 12px 0 4px;}
  .gzc {text-align: center; padding: 6px 2px 8px; border-radius: 8px;
      background: linear-gradient(180deg, rgba(255,255,255,.07), rgba(255,255,255,0) 50%), rgba(8,17,29,.6);
      border: 1px solid rgba(160,195,240,.14); box-shadow: inset 0 1px 0 rgba(255,255,255,.1);}
  .gzl {font-size: .72rem; color: var(--chalk); opacity: .85; line-height: 1.2; margin-top: -4px; padding: 0 4px;}
  details.gx {cursor: pointer; transition: border-color .15s;}
  details.gx > summary {list-style: none;}
  details.gx > summary::-webkit-details-marker {display: none;}
  details.gx:hover {border-color: rgba(160,195,240,.35);}
  .gxi {font-size: .7rem; color: #7FB8FF; opacity: .9;}
  details.gx[open] {grid-column: 1 / -1; text-align: left; padding: 8px 12px 10px;
      border-color: rgba(127,184,255,.45); box-shadow: 0 0 16px rgba(127,184,255,.15), inset 0 1px 0 rgba(255,255,255,.1);}
  details.gx[open] > summary .ring {float: left; margin: 0 12px 4px 0; width: 72px; height: 72px;}
  details.gx[open] > summary .gzl {display: none;}
  details.gx[open]::after {content: ""; display: block; clear: both;}
  .gxp {font-size: .84rem; line-height: 1.45; color: var(--chalk);}
  .gxp > b:first-child {display: block; font-size: .95rem; margin-bottom: 2px; color: #fff;}
  .gxp p {margin: 0 0 6px;}
  .gxp ul {margin: 0 0 6px 18px; padding: 0;}
  .gxp .gxs {color: var(--fog); font-size: .76rem;}
  .gxc {color: var(--fog); font-size: .7rem; margin-top: 2px;}
  .lks {margin: 10px 0 14px;}
  .lks-t {font-weight: 700; color: var(--chalk); margin-bottom: 6px;}
  .lk {padding: 9px 12px; border-radius: 10px; margin-bottom: 8px; background: rgba(8,17,29,.6);
      border: 1px solid rgba(160,195,240,.14);}
  .lk-g {border-color: rgba(43,212,125,.55);} .lk-b {border-color: rgba(255,90,95,.55);}
  .lk-h {font-size: .78rem; font-weight: 700; color: var(--chalk);} .lk-h span {font-weight: 500; color: var(--fog);}
  .lk-p {font-size: .9rem; color: var(--chalk); margin: 2px 0;}
  .lk-w {font-size: .8rem; color: var(--fog); line-height: 1.4;}
  .mc2 {font-size: .78rem; color: var(--fog); padding: 4px 0; border-bottom: 1px solid var(--line);}
  .mc2 b {color: var(--chalk); font-weight: 600; margin-right: 4px;}
  @media (max-width: 380px) {.gz {grid-template-columns: repeat(3, 1fr);} .gzc .ring {width: 78px; height: 78px;}}

  /* ================= pop ================= */
  @property --spin {syntax: "<angle>"; inherits: false; initial-value: 0deg;}
  /* gauges sweep in, then the end light and number pop */
  .ring .ga {animation: sweep 1.15s cubic-bezier(.2, .85, .25, 1) both;}
  .ring .gk {animation: pop .45s .9s both; transform-box: fill-box; transform-origin: center;}
  .ring .rv {animation: rise .55s .25s both;}
  @keyframes sweep {from {stroke-dasharray: 0 100;}}
  @keyframes pop {from {opacity: 0; transform: scale(.2);} 70% {transform: scale(1.25);} to {opacity: 1; transform: scale(1);}}
  @keyframes rise {from {opacity: 0; transform: translateY(4px);} to {opacity: 1; transform: none;}}

  /* PLAY tickets: a rotating neon border; HIGH: a warm static one */
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play) {
      border: 2px solid transparent !important;
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(40,66,100,.96), rgba(18,33,53,.97) 55%, rgba(12,23,38,.98)) padding-box,
                  conic-gradient(from var(--spin), #2BD47D, #40AAFF, #B9A6FF, #8CFFC4, #2BD47D) border-box !important;
      animation: spin 5s linear infinite;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high) {
      border: 2px solid transparent !important;
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(40,66,100,.96), rgba(18,33,53,.97) 55%, rgba(12,23,38,.98)) padding-box,
                  linear-gradient(120deg, #FFB020, #FF6A3D, #FFD27A) border-box !important;}
  @keyframes spin {to {--spin: 360deg;}}
  .tk.v-play .vd {animation: pulse 2.2s ease-in-out infinite;}
  @keyframes pulse {0%, 100% {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 10px rgba(43,212,125,.45);}
                    50% {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 26px rgba(43,212,125,.95), 0 0 2px #fff;}}

  /* game rows glow in each team's color, with a colored edge on each side */
  .mu {background: radial-gradient(50% 150% at 0% 50%, var(--ga, transparent), transparent 72%),
                   radial-gradient(50% 150% at 100% 50%, var(--gb, transparent), transparent 72%),
                   var(--gloss), linear-gradient(145deg, rgba(33,56,86,.78), rgba(15,28,46,.7)) !important;
       box-shadow: inset 0 1px 0 rgba(255,255,255,.22), 0 12px 28px rgba(0,0,0,.32) !important;}

  /* wordmark: the AI shimmers */
  .mast .wm i {background: linear-gradient(90deg, #2BD47D, #8CFFC4, #40AAFF, #2BD47D); background-size: 300% 100%;
      -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; text-shadow: none;
      filter: drop-shadow(0 0 12px rgba(43,212,125,.55)); animation: shimmer 6s linear infinite;}
  @keyframes shimmer {to {background-position: 300% 0;}}

  /* section headings get a neon underline */
  [data-testid="stHeading"] h3 {position: relative; padding-bottom: 6px;}
  [data-testid="stHeading"] h3::after {content: ""; position: absolute; left: 0; bottom: 0; width: 56px; height: 3px;
      border-radius: 3px; background: linear-gradient(90deg, #2BD47D, #40AAFF); box-shadow: 0 0 12px rgba(43,212,125,.6);}

  /* ================= sportsbook board ================= */
  :root {
    --night: #070D14; --rink: #101C2C; --rink2: #17283A; --line: rgba(245,193,74,.18);
    --chalk: #F4F1E8; --fog: #9AABBC; --hit: #3DDC97; --miss: #FF5C6C; --heat: #F5C14A;
    --gold: #F5C14A; --wait: #C4B5FD; --fuchsia: #F5C14A; --violet: #3DDC97;
    --edge: rgba(245,193,74,.22);
    --gloss: linear-gradient(180deg, rgba(255,255,255,.05) 0%, rgba(255,255,255,0) 40%);
  }
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(70% 40% at 100% 0%, rgba(245,193,74,.16), transparent 68%),
      radial-gradient(55% 40% at 0% 20%, rgba(61,220,151,.10), transparent 70%),
      linear-gradient(180deg, #070D14 0%, #0C1622 60%, #101C2C 100%) !important;
    background-attachment: fixed !important;
  }
  [data-testid="stHeader"] {background: rgba(7,13,20,.9) !important;}
  [data-testid="stSidebar"] {background: #0B1520 !important;}

  /* dark plum rows */
  .mu, details.pl, .tiles, .gh, .rstrip, .hist, .gzc, .lk {
      background: var(--gloss), rgba(16,28,44,.92) !important;
      border: 1px solid var(--edge) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.06), 0 10px 26px rgba(8,0,20,.45) !important;}
  .mu {background: radial-gradient(50% 150% at 0% 50%, var(--ga, transparent), transparent 72%),
                   radial-gradient(50% 150% at 100% 50%, var(--gb, transparent), transparent 72%),
                   rgba(16,28,44,.92) !important;
       box-shadow: 0 10px 26px rgba(8,0,20,.45) !important;}
  .sb, .sd {background: rgba(7,13,20,.72) !important; border-color: var(--edge) !important;}
  details.pl[open] {border-color: rgba(245,193,74,.55) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) {
      background: var(--gloss), linear-gradient(160deg, rgba(23,40,58,.96), rgba(12,22,34,.98) 60%, rgba(7,13,20,.99)) !important;
      box-shadow: inset 0 0 0 1px var(--edge), 0 12px 30px rgba(8,0,20,.5) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play) {
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(40,16,66,.97), rgba(24,9,42,.98)) padding-box,
                  conic-gradient(from var(--spin), #3DDC97, #F5C14A, #3DDC97) border-box !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high) {
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(23,40,58,.97), rgba(12,22,34,.98)) padding-box,
                  linear-gradient(120deg, #F5C14A, #3DDC97) border-box !important;}

  /* pill buttons, outlined dropdowns */
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
      background: rgba(16,28,44,.9) !important; border: 1.5px solid rgba(245,193,74,.7) !important;
      border-radius: 999px !important; color: var(--chalk) !important; box-shadow: none !important;
      min-height: 44px;}
  .stButton button:hover, [data-testid="stPopover"] button:hover {border-color: var(--gold) !important;}
  .stButton button[kind="primary"] {background: linear-gradient(90deg, #F5C14A, #E09A1B) !important;
      border-color: transparent !important; color: #070D14 !important;
      box-shadow: 0 0 18px rgba(245,193,74,.35) !important;}
  [data-baseweb="select"] > div, [data-baseweb="input"], .stTextInput input, .stNumberInput input {
      background: rgba(7,13,20,.85) !important; border: 1.5px solid rgba(245,193,74,.45) !important;
      border-radius: 12px !important; min-height: 44px;}
  [data-testid="stButtonGroup"] button {background: rgba(16,28,44,.85) !important;
      border: 1.5px solid rgba(245,193,74,.4) !important; border-radius: 999px !important; min-height: 44px;}
  [data-testid="stButtonGroup"] button[kind*="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"],
  [data-testid="stButtonGroup"] button[aria-pressed="true"] {
      background: linear-gradient(90deg, #F5C14A, #E09A1B) !important; border-color: transparent !important;
      color: #070D14 !important; box-shadow: 0 0 14px rgba(245,193,74,.4) !important;}
  [data-baseweb="tab-highlight"] {background: var(--gold) !important; box-shadow: 0 0 12px rgba(245,193,74,.7);}
  [data-baseweb="tab"][aria-selected="true"] p {text-shadow: 0 0 12px rgba(245,193,74,.45);}
  .mast::after {background: linear-gradient(90deg, transparent, var(--gold) 20%, var(--hit) 70%, transparent);
      box-shadow: 0 0 14px rgba(245,193,74,.4);}
  .mast .wm i {background: linear-gradient(90deg, #F5C14A, #FFF1C2, #3DDC97, #F5C14A); background-size: 300% 100%;
      -webkit-background-clip: text; background-clip: text; filter: drop-shadow(0 0 10px rgba(245,193,74,.45));}
  [data-testid="stHeading"] h3::after {background: linear-gradient(90deg, #F5C14A, #3DDC97);
      box-shadow: 0 0 12px rgba(245,193,74,.45);}
  .hs {box-shadow: 0 0 0 2px rgba(245,193,74,.4), 0 0 12px rgba(245,193,74,.2);}
  .slip {box-shadow: 0 0 0 1px rgba(245,193,74,.65), 0 0 22px rgba(245,193,74,.22), 0 12px 30px rgba(0,0,0,.5);}
  .gt {background: rgba(245,193,74,.12);}

  /* stat tiles + hit-rate chips */
  .ps {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin: 12px 0 6px;}
  .pt {background: #fff; color: #170A26; border-radius: 8px; text-align: center; padding: 5px 2px 6px;
      box-shadow: 0 4px 14px rgba(8,0,20,.35);}
  .pt span {display: block; font-size: .62rem; color: #7A6A92; font-weight: 600; line-height: 1.2;}
  .pt b {font-family: var(--display); font-size: 1.15rem; font-weight: 800; line-height: 1.1;
      white-space: nowrap; font-variant-numeric: tabular-nums;}
  .pt b.up {color: #0E9F6E;} .pt b.dn {color: #E11D48;}
  .pt b .ar {font-size: .7rem; vertical-align: 2px;}
  .hr {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin-bottom: 4px;}
  .hc {border: 1.5px solid; border-radius: 8px; text-align: center; padding: 5px 2px; font-size: .74rem;
      font-weight: 700; background: rgba(10,3,20,.6); white-space: nowrap; overflow: hidden;}
  .hc small {display: block; font-size: .6rem; font-weight: 500; opacity: .75;}
  .hc.g {border-color: var(--hit); color: var(--hit);}
  .hc.r {border-color: var(--miss); color: var(--miss);}
  .hc.n {border-color: rgba(200,150,255,.28); color: var(--fog);}
  .bx {display: inline-flex; flex-direction: column; align-items: center; justify-content: center;
      border: 1.5px solid rgba(139,92,246,.7); border-radius: 7px; padding: 2px 8px; margin: 6px 6px 0 0;
      font-size: .6rem; color: var(--fog); line-height: 1.15; vertical-align: top;}
  .bx b {font-size: .9rem; color: var(--chalk); font-family: var(--display); font-weight: 800;}
  @media (max-width: 380px) {.pt b {font-size: 1rem;} .hc {font-size: .68rem;}}
  @media (prefers-reduced-motion: reduce) {* {transition: none !important; animation: none !important;}}
  /* board: hero, kalshi ticket, checks, tags */
  .hero {margin: 4px 0 14px; padding: 16px 16px 14px; border-radius: 16px;
      background: linear-gradient(145deg, #1A2C22 0%, #101C2C 55%, #1A2433 100%);
      border: 1px solid rgba(245,193,74,.35);
      box-shadow: 0 0 0 1px rgba(61,220,151,.08), 0 16px 40px rgba(0,0,0,.35);}
  .hero-k {font-family: var(--display); font-weight: 800; letter-spacing: .14em;
      font-size: .78rem; color: var(--gold); text-transform: uppercase;}
  .hero h2, .hero .hero-t {font-family: var(--display); font-weight: 900; font-size: 2rem;
      line-height: .95; margin: 4px 0 10px; color: var(--chalk);}
  .hero-stats {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px;}
  .hero-stats div {background: rgba(0,0,0,.28); border-radius: 10px; padding: 8px 8px 7px; min-width: 0;}
  .hero-stats b {display: block; font-family: var(--display); font-size: 1.55rem; font-weight: 900;
      color: var(--hit); line-height: 1;}
  .hero-stats span {font-size: .68rem; color: var(--fog); letter-spacing: .02em;}
  .kx {display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; padding: 10px 12px;
      border-radius: 12px; background: #070D14; border: 1px solid rgba(245,193,74,.4);}
  .kx-top {display: flex; align-items: center; gap: 10px; width: 100%;}
  .kx-badge {flex: 0 0 auto; font-family: var(--display); font-weight: 900; font-size: 1.05rem;
      letter-spacing: .06em; padding: 6px 10px; border-radius: 8px; color: #070D14;}
  .kx-badge.yes {background: var(--hit);}
  .kx-badge.no {background: var(--miss); color: #fff;}
  .kx-label {flex: 1 0 100%; font-weight: 600; font-size: .82rem; line-height: 1.35;
      color: var(--fog); overflow-wrap: anywhere;}
  .kx-ask {font-family: var(--display); font-weight: 900; font-size: 1.55rem; color: var(--chalk); line-height: 1;}
  .kx-ask small {font-family: var(--body); font-weight: 600; font-size: .72rem; color: var(--fog); margin-left: 6px;}
  .ckmore {margin-top: 6px;}
  .ckmore summary {cursor: pointer; color: var(--fog); font-size: .78rem; min-height: 44px;
      display: flex; align-items: center;}
  .ckrow {display: flex; flex-wrap: wrap; gap: 4px; margin: 8px 0 2px;}
  .ck {font-size: .68rem; font-weight: 700; padding: 3px 7px; border-radius: 999px;
      background: rgba(154,171,188,.12); color: var(--fog); max-width: 100%;}
  .ck.pass {background: rgba(61,220,151,.16); color: var(--hit);}
  .ck.fail {background: rgba(255,92,108,.16); color: var(--miss);}
  .ck.pending {background: rgba(196,181,253,.18); color: var(--wait);}
  .tag {display: inline-block; margin: 6px 6px 0 0; padding: 3px 8px; border-radius: 999px;
      font-size: .7rem; font-weight: 800; letter-spacing: .03em;}
  .tag.thin {background: rgba(255,92,108,.18); color: #FFB3BA;}
  .tag.corr {background: rgba(245,193,74,.16); color: var(--gold);}
  .tag.goalie {background: rgba(196,181,253,.2); color: var(--wait);}
  .spark {display: inline-flex; align-items: flex-end; gap: 2px; height: 18px; margin-right: 6px; vertical-align: middle;}
  .spark i {width: 4px; border-radius: 1px; display: block;}
  .spark i.h {background: var(--hit);} .spark i.m {background: var(--miss);}
  .edge {height: 8px; border-radius: 99px; background: rgba(154,171,188,.16); overflow: hidden; margin-top: 8px;}
  .edge i {display: block; height: 100%; background: linear-gradient(90deg, var(--hit), var(--gold));}
  .lock-hero {text-align: center; padding: 28px 12px 8px;}
  .lock-hero .mark {font-family: var(--display); font-weight: 900; font-size: 2.8rem; letter-spacing: -.02em;
      line-height: .9; color: var(--chalk);}
  .lock-hero .mark i {font-style: normal; color: var(--gold);}
  .lock-hero p {color: var(--fog); margin-top: 8px;}
  .roi-bars {display: flex; flex-direction: column; gap: 6px; margin: 8px 0 12px;}
  .roi-row {display: grid; grid-template-columns: minmax(0,1.4fr) minmax(0,2fr) 64px; gap: 8px; align-items: center;
      font-size: .78rem;}
  .roi-row .nm {color: var(--chalk); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  .roi-track {height: 8px; border-radius: 99px; background: rgba(154,171,188,.15); position: relative;}
  .roi-track i {position: absolute; top: 0; height: 100%; border-radius: 99px;}
  .cal-panel {background: #101C2C; border: 1px solid rgba(245,193,74,.35); border-radius: 14px;
      padding: 8px 10px 4px; max-width: 520px;}
  .cal-svg {width: 100%; height: auto; max-height: 240px; display: block;}
  .empty {margin: 8px 0 16px; padding: 22px 16px 18px; border-radius: 16px; text-align: center;
      background: linear-gradient(160deg, rgba(245,193,74,.12), #101C2C 42%);
      border: 1px solid rgba(245,193,74,.4);}
  .empty b {display: block; font-family: var(--display); font-weight: 800; font-size: 1.45rem;
      color: var(--chalk); letter-spacing: .02em;}
  .empty span {display: block; margin-top: 6px; color: #C5D0DC; font-size: .92rem; line-height: 1.35;}
  .tk-name {font-family: var(--display) !important; font-size: 1.45rem !important; font-weight: 800 !important;
      color: var(--chalk) !important; line-height: 1.05 !important;}
  .tk-pick {color: var(--gold) !important;}
  .hero-stats div {overflow: visible;}
  .hero-stats span, .hero-stats b {overflow: visible; white-space: normal;}
  .sb.rg {width: 112px; max-width: 100%; height: 112px; margin: 0 auto; overflow: hidden;
      display: flex; align-items: center; justify-content: center;}
  .sb.rg .ring {width: 104px !important; height: 104px !important; max-width: 100%;}
  .pt {background: #0A1522 !important; color: #F4F1E8 !important; border: 1px solid rgba(245,193,74,.28);
      box-shadow: none !important;}
  .pt span {color: #C5D0DC !important;}
  .pt b {color: #F4F1E8 !important;}
  .pt b.up {color: #3DDC97 !important;}
  .pt b.dn {color: #FF8A93 !important;}
  html, body, .stApp {
      background: #070D14 !important;
      color: #F4F1E8;
  }
  .tk.v-play {box-shadow: none;}
  .kx {box-shadow: 0 0 18px rgba(245,193,74,.18);}
  .kx-badge {box-shadow: 0 0 12px rgba(61,220,151,.35);}
  .hero {animation: heroIn .45s ease both;}
  @keyframes heroIn {from {opacity: 0; transform: translateY(6px);} to {opacity: 1; transform: none;}}
  /* team color on each pick card: a glow behind the gauge and a lit line under the header */
  .tk.tc .tk-head {box-shadow: none;}
  .tk.tc .tk-body {background: radial-gradient(55% 85% at 10% 50%, var(--tcg), transparent 72%);}
  .tk.tc .sb.rg {box-shadow: 0 0 0 1px var(--tcg), 0 0 26px var(--tcg), inset 0 0 24px rgba(0,0,0,.35) !important;}
  .tk.tc .lg {filter: drop-shadow(0 0 6px var(--tc));}

  /* PLAY badge: gold-green shimmer with a glow; HIGH %: fire orange that flickers */
  .tk.v-play .vd {background-image: linear-gradient(100deg, #F5C14A, #9CF5B8 35%, #2BD47D 55%, #F5C14A 80%) !important;
      background-size: 260% 100% !important; color: #061209 !important;
      animation: pulse 2.2s ease-in-out infinite, shimmer 3.4s linear infinite !important;}
  .tk.v-high .vd {background-image: linear-gradient(100deg, #FF4E1F, #FFB020 38%, #FFE08A 52%, #FF6A3D 75%, #FF4E1F) !important;
      background-size: 260% 100% !important; color: #1A0800 !important;
      animation: flame 1.5s ease-in-out infinite, shimmer 2.6s linear infinite !important;}
  @keyframes flame {0%, 100% {box-shadow: 0 0 10px rgba(255,106,61,.5), 0 0 2px #FFD27A;}
                    45% {box-shadow: 0 0 22px rgba(255,140,40,.95), 0 -3px 12px rgba(255,210,120,.65);}
                    70% {box-shadow: 0 0 14px rgba(255,90,40,.7);}}

  /* tonight's top plays strip */
  .tps {margin: 4px 0 14px;}
  .tps-h {font-family: var(--display); font-weight: 900; font-size: 1.05rem; letter-spacing: .04em;
      text-transform: uppercase; margin-bottom: 6px;
      background: linear-gradient(90deg, #FFD27A, #FF6A3D, #FFD27A); background-size: 200% 100%;
      -webkit-background-clip: text; background-clip: text; color: transparent; animation: shimmer 4s linear infinite;}
  .tps-row {display: flex; gap: 10px; overflow-x: auto; scroll-snap-type: x mandatory; padding: 4px 2px 8px;
      -webkit-overflow-scrolling: touch;}
  .tp {flex: 0 0 132px; scroll-snap-align: start; text-align: center; padding: 8px 8px 10px; border-radius: 14px;
      background: linear-gradient(160deg, rgba(36,60,92,.92), rgba(14,26,42,.96));
      box-shadow: inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 0 1px rgba(160,195,240,.16);
      animation: rise .5s both;}
  .tp.tc {background: radial-gradient(80% 55% at 50% 30%, var(--tcg), transparent 75%),
      linear-gradient(160deg, rgba(36,60,92,.92), rgba(14,26,42,.96));}
  .tp.v-play {box-shadow: inset 0 0 0 1.5px rgba(43,212,125,.75), 0 0 18px rgba(43,212,125,.28);}
  .tp.v-high {box-shadow: inset 0 0 0 1.5px rgba(255,140,40,.75), 0 0 18px rgba(255,120,40,.25);}
  .tp-r {display: flex; justify-content: center;}
  .tp-n {font-weight: 800; font-size: .86rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px;}
  .tp-p {font-size: .76rem; opacity: .85; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  .tp-o {font-family: var(--display); font-weight: 900; font-size: 1rem; color: #F5C14A; margin-top: 2px;}

  /* record: profit line, streak badge, win burst */
  .pch {margin: 6px 0 12px; padding: 10px 12px 6px; border-radius: 14px;
      background: linear-gradient(160deg, rgba(36,60,92,.7), rgba(14,26,42,.85));
      box-shadow: inset 0 0 0 1px rgba(160,195,240,.14);}
  .pch-h {display: flex; justify-content: space-between; align-items: baseline; font-size: .82rem; opacity: .9;}
  .pch-h b {font-family: var(--display); font-size: 1.35rem; text-shadow: 0 0 14px currentColor;}
  .pch-l {stroke-dasharray: 100 100; animation: draw 1.4s cubic-bezier(.2,.8,.25,1) both;
      filter: drop-shadow(0 0 5px currentColor);}
  .pch-d {animation: pop .45s 1.2s both; transform-box: fill-box; transform-origin: center;}
  @keyframes draw {from {stroke-dashoffset: 100;} to {stroke-dashoffset: 0;}}
  .stk {display: inline-block; margin: 4px 0 6px; padding: 5px 12px; border-radius: 999px; font-weight: 800;
      font-size: .86rem; letter-spacing: .02em;}
  .stk.hot {background: linear-gradient(90deg, rgba(255,78,31,.28), rgba(255,176,32,.28)); color: #FFD27A;
      animation: flame 1.6s ease-in-out infinite;}
  .stk.cold {background: linear-gradient(90deg, rgba(64,170,255,.22), rgba(185,166,255,.22)); color: #BFE3FF;
      box-shadow: 0 0 14px rgba(64,170,255,.3);}
  .burst {position: fixed; inset: 0; z-index: 999995; pointer-events: none; display: flex; align-items: center;
      justify-content: center; animation: bfade 3.2s ease both;}
  .bst {position: absolute; left: 50%; top: 50%;}
  .bst i {position: absolute; width: 9px; height: 9px; border-radius: 2px; background: var(--c);
      box-shadow: 0 0 10px var(--c); animation: spark 1.1s cubic-bezier(.15,.8,.3,1) both;}
  @keyframes spark {from {transform: rotate(var(--a)) translateX(0) scale(1.3); opacity: 1;}
                    to {transform: rotate(var(--a)) translateX(calc(var(--d) * 2.4)) scale(.4); opacity: 0;}}
  .bw {font-family: var(--display); font-weight: 900; font-size: 2.6rem; letter-spacing: .08em; text-align: center;
      color: #F5C14A; text-shadow: 0 0 24px rgba(245,193,74,.85), 0 0 4px #fff; animation: pop .6s both;}
  .bw span {display: block; font-size: 1.4rem; color: #2BD47D; text-shadow: 0 0 18px rgba(43,212,125,.9);}
  @keyframes bfade {0%, 70% {opacity: 1;} 100% {opacity: 0; visibility: hidden;}}

  /* sticky parlay bar: legs and payout */
  .slip {flex-wrap: wrap; justify-content: center; animation: slipIn .35s ease both;}
  @keyframes slipIn {from {opacity: 0; transform: translate(-50%, 14px);} to {opacity: 1; transform: translate(-50%, 0);}}
  .slip .pay {font-size: .84rem;} .slip .pay b {color: #0B8F4E; font-size: 1.15rem;}
  .slip .chips {display: flex; gap: 4px; flex-wrap: wrap; max-width: 100%;}
  .slip .chips i {font-style: normal; font-size: .7rem; font-weight: 800; padding: 2px 7px; border-radius: 999px;
      background: rgba(11,21,34,.1); color: var(--night);}
  @media (max-width: 640px) {
    .tk-body {grid-template-columns: 108px minmax(0, 1fr) !important; align-items: start !important; gap: 10px !important;}
    .hero-stats, .tiles {grid-template-columns: repeat(2, minmax(0, 1fr)) !important;}
    .hero-stats b {font-size: 1.35rem;}
    .block-container {padding-left: .7rem !important; padding-right: .7rem !important;}
    .sb.rg, .sb.rg .ring {width: 96px !important; height: 96px !important;}
    /* compact cards stay compact on phones (72px ring in a 76px column);
       without this the 96px rule above wins at equal specificity */
    .tk.tk-compact .tk-body {grid-template-columns: 76px minmax(0, 1fr) !important; gap: 10px !important;}
    .tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring {width: 72px !important; height: 72px !important;}
  }
  /* slim status strips (slate/digest/tonight-10s consolidated) */
  .status-strip {display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline;
      padding: 8px 12px; margin: 2px 0 10px; border: 1px solid var(--line);
      border-radius: 12px; background: rgba(255,255,255,.03); font-size: .92rem;}
  .status-strip b {font-family: var(--display); font-weight: 800; letter-spacing: .02em;}
  .status-strip .ss-dim {color: var(--fog);}

  /* even card outline (Dec 15): one uniform border on all four sides.
     No ticket-stub notches, no dashed stub line, no inset accent bar,
     no rotating gradient edge — verdict shows as the border color. */
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {
      border: 1.5px solid var(--edge) !important; border-radius: 14px !important;
      box-sizing: border-box; padding: 16px !important; overflow: hidden;
      -webkit-mask: none !important; mask: none !important;
      background: var(--gloss), linear-gradient(160deg, rgba(23,40,58,.96), rgba(12,22,34,.98) 60%, rgba(7,13,20,.99)) !important;
      box-shadow: 0 10px 26px rgba(8,0,20,.45) !important; animation: none !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-play) {
      border-color: rgba(61,220,151,.8) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-high) {
      border-color: rgba(245,193,74,.85) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play)::after,
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high)::after {
      content: none !important; animation: none !important;}
  .tk {box-shadow: none !important; box-sizing: border-box;}
  .tk.tc .tk-head {box-shadow: none !important;}

  /* ================= pass 50 slice C: phone polish =================
     Appended last on purpose: every layer above loses to this one. */

  /* 1. edge number on the card, red when EV is negative */
  .edge-l {font-size: .82rem; color: var(--fog); margin-top: 8px;}
  .edge-l b {font-family: var(--display); font-size: 1.05rem; font-weight: 800; color: var(--hit);}
  .edge-l.neg b {color: #FF8A93;}
  .edge {margin-top: 4px;}
  .edge.neg i {background: linear-gradient(90deg, #FF5C6C, #FF8A93);}

  /* 2. verdict borders for NO / PENDING / OUT (PLAY/HIGH already had
     theirs; the rest wore the default gold tint, so PASS looked HIGH) */
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-no),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-no) {
      border-color: rgba(154,171,188,.28) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-pending),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-pending) {
      border-color: rgba(196,181,253,.55) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-out),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-out) {
      border-color: rgba(255,92,108,.55) !important;}
  .tk.v-no .tk-pick, .tk.v-out .tk-pick {color: var(--chalk) !important;}

  /* 3. contrast: no-bet pill, Pass lean, Kalshi NO badge, slip payout */
  .tk.v-no .vd-no {background: #334155 !important; color: var(--chalk) !important;}
  .vr-l.lean-pass {color: #A9BCCF !important;}
  .kx-badge.no {background: #C92A3A;}
  .slip .pay b {color: #067A3F;}

  /* 4. motion: PLAY/HIGH badges hold a static glow instead of pulsing,
     shimmering and flickering forever (and escaping reduced-motion) */
  .tk.v-play .vd, .tk.v-high .vd {animation: none !important; background-position: 50% 0 !important;}
  .tk.v-play .vd {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 18px rgba(61,220,151,.55);}
  .tk.v-high .vd {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 18px rgba(245,193,74,.55);}
  .ring .ga {animation: sweep .45s cubic-bezier(.2, .85, .25, 1) both;}
  .ring .rv {animation: none;}
  .ring .gk {animation: pop .3s .35s both;}

  /* 5. live pill: CSS dot with a soft pulse, no emoji in the text */
  .lv-live::before, .mu .mid .lvp:not(.fin)::before {
      content: ""; display: inline-block; width: 8px; height: 8px; border-radius: 50%;
      background: #FF5C6C; margin-right: 7px; vertical-align: 1px;
      animation: lvPulse 1.6s ease-in-out infinite;}
  .mu .mid .lvp:not(.fin)::before {width: 7px; height: 7px; margin-right: 5px;}
  @keyframes lvPulse {0%, 100% {box-shadow: 0 0 0 0 rgba(255,92,108,.55);}
                      50% {box-shadow: 0 0 0 5px rgba(255,92,108,0);}}

  /* 6. long names shrink on the card, same fit() as the pick line */
  .tk-name.fit-m {font-size: 1.22rem !important;}
  .tk-name.fit-s {font-size: 1.05rem !important;}

  /* 7. tap target: the Why + stats summary was ~20px tall */
  .bks summary {min-height: 40px; display: flex; align-items: center;}

  /* 8. overflow hardening: long labels wrap or trim, never spill */
  .pill {white-space: normal; overflow-wrap: anywhere; max-width: 100%;}
  .bk {grid-template-columns: minmax(0, 1.3fr) minmax(0, 1.3fr) minmax(0, .8fr) minmax(0, .8fr);}
  .bk span {white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;}
  .hc {white-space: normal; line-height: 1.15;}
  .ck {overflow-wrap: anywhere;}

  /* 9. Kalshi: price lives in the .kx box only, a touch tighter */
  .kx {padding: 8px 10px; margin-top: 6px;}
  .kx-ask {font-size: 1.35rem;}
  .tk-odds:empty {display: none;}

  /* 10. tonight: tighter strip, gold Best PLAY, quieter secondary
     buttons so the primary gold fill is the only loud object */
  .status-strip {padding: 6px 10px; margin: 2px 0 8px;}
  .status-strip .ss-best {color: var(--gold); font-weight: 700;}
  .status-strip .ss-best b {color: var(--gold);}
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
      border-color: rgba(245,193,74,.35) !important;
      transition: border-color .15s, background .15s;}

  /* 11. spinner in gold to match the board */
  [data-testid="stSpinner"] {color: var(--gold);}

  /* reduced motion, re-asserted last so no layer above escapes it */
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {animation: none !important; transition: none !important;}
  }
</style>
""", unsafe_allow_html=True)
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
    if c.get("records"):
        bits.append("📊 " + " · ".join(f"{k.split()[-1]} {v}" for k, v in c["records"].items()))
    if c.get("probables"):
        bits.append("🧤 Probable starters: " + " vs ".join(c["probables"].values()))
    w = c.get("weather")
    if w:
        bits.append(f"🌤️ {w['temp_f']}°F · wind {w['wind_mph']} mph (gusts {w['gust_mph']}) · "
                    f"rain {w['rain_pct']}%")
    elif c.get("espn_weather"):
        bits.append(f"🌤️ {c['espn_weather']}")
    if c.get("b2b"):
        bits.append("😴 Back-to-back: " + ", ".join(c["b2b"]))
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
    return "#FF5A5F" if p < 40 else "#FFB020" if p < 55 else "#B7E36B" if p < 66 else "#2BD47D"


GAUGE_N = [0]


def ring(pct, value=None, sub="", size=104, color=None, big=False):
    """Futuristic ring gauge: a 270° arc with tick marks, a glowing gradient fill and a lit end
    point, with the value bold in the middle."""
    import math
    GAUGE_N[0] += 1
    gid = f"rg{GAUGE_N[0]}"
    p = max(0.0, min(100.0, float(pct)))
    col = color or level_color(p)
    value = f"{p:.0f}%" if value is None else str(value)
    head, _, tail = value.partition(" ")
    ang = math.radians(135 + 270 * p / 100)
    kx, ky = 50 + 38 * math.cos(ang), 52 + 38 * math.sin(ang)
    ticks = []
    for i in range(28):
        t = math.radians(135 + i * 10)
        lit = i * 10 <= 270 * p / 100
        ticks.append(f'<line x1="{50 + 44.5 * math.cos(t):.2f}" y1="{52 + 44.5 * math.sin(t):.2f}" '
                     f'x2="{50 + 47.5 * math.cos(t):.2f}" y2="{52 + 47.5 * math.sin(t):.2f}" '
                     f'stroke="{col if lit else "rgba(160,195,240,.22)"}" stroke-width="{1.6 if i % 3 == 0 else 1}" '
                     f'stroke-linecap="round"/>')
    arc = "M23.13,78.87 A38,38 0 1 1 76.87,78.87"
    fs = 25 if len(head) <= 4 else 20 if len(head) <= 6 else 15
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
            font-family="Big Shoulders Display,Arial Narrow,sans-serif" class="rv">{head}</text>
      {f'<text x="50" y="67" text-anchor="middle" font-size="8.5" fill="#C9D6E6" font-family="Barlow,sans-serif">{tail}</text>' if tail else ''}
      {f'<text x="50" y="94" text-anchor="middle" font-size="8.5" fill="#8A9BB0" font-family="Barlow,sans-serif">{sub}</text>' if sub else ''}
    </svg>""")


def gauge(pct, width=118, sub="to hit", big=False):
    return ring(pct, sub=sub, size=width, big=big)


def factors(r):
    """(label, 0-100 bar, value text) for every signal behind a pick."""
    clamp = lambda x: max(0.0, min(100.0, x))
    k = ui_panels.kalshi_quote(r)
    if k:
        depth = k.get("depth")
        thin = bool(k.get("thin"))
        if depth is None:
            depth_bar, depth_txt = (25, "Thin") if thin else (40, "Unknown")
        else:
            depth_bar = 30 if thin else min(100, 40 + depth / 5)
            depth_txt = f"{int(depth):,} available" if not thin else f"Thin · {int(depth):,}"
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
    name = r.get("selection") or r.get("player/team") or "This pick"
    player = r.get("market") not in TEAM_MARKETS
    short = name.split()[-1] if player and " " in name else name
    mk = r.get("market", "")
    if player:
        pk = r.get("pick", "")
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
    p, ev, odds = r["prob"], r["ev"], r["best odds"]
    try:
        imp = implied(r["price"]) * 100
    except Exception:
        imp = None
    if lab in ("Edge vs fair", "Edge vs ask"):
        k = ui_panels.kalshi_quote(r)
        if k:
            action = (k.get("action") or "YES").upper()
            cents = int(k["ask_cents"])
            depth = "unknown" if k.get("depth") is None else f"{int(k['depth']):,} contracts"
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
    if not nested:
        return f'<div class="more-sec"><div class="more-h">Why this pick</div>{body}</div>'
    return f'<details class="bks why"><summary>Why this pick</summary>{body}</details>'


_SKIP_REASON = ("model gives", "model:", "price is", "price:", "kalshi ask", "model floor", "risk:",
                "lineup:", "data freshness", "it cleared", "recent form and", "the price hasn't")


def top_reason(r):
    """The one line that stays on a card. A play or high-% bet gets the first
    reason the ring, odds and edge line don't already say (form, matchup, line
    move); anything else gets the main thing holding it back."""
    try:
        w = experience.why_pick(r, limit=50)
    except Exception:
        return ""
    if ui_panels.effective_verdict(r) not in ("PLAY", "HIGH"):
        risk = w.get("risk")
        return f'<div class="tk-why tk-why-no">⚠️ {_esc(risk)}</div>' if risk else ""
    pick = next((x for x in w.get("reasons") or []
                 if not str(x).lower().startswith(_SKIP_REASON)), None)
    return f'<div class="tk-why">💡 {_esc(pick)}</div>' if pick else ""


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
    """Tonight in 10 seconds, phone-diet style: one status strip (best PLAY,
    next game, exposure) so the first card is on screen fast; the full
    safest/biggest-edge grid folds into an expander. PLAY/HIGH counts live
    in tonight_digest's strip only -- they used to print in both places."""
    try:
        cfg = bankroll_cfg()
        exp_total = bankroll.exposure(open_exposure_items())["total"] if SB_ON else 0.0
        snap = experience.tonight_snapshot(rows, games=games, exposure_total=exp_total,
                                           bankroll=cfg["bankroll"])
    except Exception:
        return ""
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
        edge_sub = f"{e:+.1f} pts edge" if isinstance(e, (int, float)) else ""
    best = snap["best_play"]
    if best:
        prob = best.get("prob")
        prob_s = f" · {prob:.0f}% to hit" if isinstance(prob, (int, float)) else ""
        odds_s = f" · {best.get('best odds')}" if best.get("best odds") else ""
        best_s = (f'<span class="ss-best">⚡ Best PLAY: '
                  f'<b>{_esc(experience.pick_label(best))}</b>{_esc(prob_s + odds_s)}</span>')
    else:
        best_s = "⚡ <b>No PLAY yet</b> on the pulled board"
    strip_bits = [f"<span>{best_s}</span>"]
    if nxt_s:
        strip_bits.append(f'<span class="ss-dim">Next: {_esc(nxt_s)}</span>')
    if snap["exposure"]:
        strip_bits.append(f'<span class="ss-dim">{_esc(exp_s)}</span>')
    st.markdown(H(f'<div class="status-strip">{"".join(strip_bits)}</div>'),
                unsafe_allow_html=True)
    # Detail grid is returned, not rendered: best_tonight shows it BELOW
    # the cards. It repeats the strip + first card, so it must not push
    # the first pick down a phone screen.
    return ('<section class="ten"><div class="ten-g">'
            + cell("Best PLAY", snap["best_play"])
            + cell("Safest", snap["safest"])
            + cell("Biggest edge", edge_r, edge_sub)
            + f'<div class="ten-c"><small>Next game</small><b>{_esc(nxt_s or "—")}</b>'
              f'<span>{_esc(exp_s)}</span></div>'
            + "</div></section>")


def read_strip(r):
    """Vantic-style read: tier + stake, 1-10 conviction, edge, EV per unit, what the bet is worth."""
    if r.get("conviction") is None:
        return ""
    v = ui_panels.effective_verdict(r)
    lean = core.lean_word(r["conviction"], v)
    c = r["conviction"]
    col = LEAN_COL.get(lean, "#64748b")
    dots = "".join(f'<i style="background:{col if i < c else "rgba(255,255,255,.14)"}"></i>' for i in range(10))
    edge, evu = r.get("edge_pp"), r.get("ev_units")
    true, mkt = r.get("true_prob", r.get("prob")), r.get("market_prob")
    bits = []
    if edge is not None:
        vs = (f"{true:.0f}% model vs {mkt:.0f}% market" if r.get("edge_kind") == "model" and mkt is not None
              else f"{(mkt or true):.0f}% fair vs {r['implied']:.0f}% at this price" if r.get("implied") is not None
              else f"{true:.0f}% model vs {r.get('implied', 0):.0f}% implied")
        bits.append(f'Edge <b style="color:{"#2BD47D" if edge > 0 else "#FF5A5F"}">{edge:+.1f} pts</b>'
                    f' <span class="vr-s">({vs})</span>')
    if evu is not None:
        bits.append(f'Value <b style="color:{"#2BD47D" if evu > 0 else "#FF5A5F"}">{evu:+.2f}u</b>'
                    f' <span class="vr-s">expected profit per 1u staked</span>')
    if r.get("worth"):
        worth = r["worth"]
        if ui_panels.kalshi_quote(r) and worth == "Plus money":
            worth = "Above the ask"
        bits.append(f'Worth <b>{worth}</b> <span class="vr-s">vs {ui_panels.price_vs(r)}</span>')
    stake = r.get("tier_units")
    stake = f" · {stake:g} units" if stake and v == "PLAY" else ""
    lean_cls = " lean-pass" if lean == "Pass" else ""
    return (f'<div class="vr"><div class="vr-top"><span class="vr-l{lean_cls}" style="color:{col}">{lean}{stake}</span>'
            f'<span class="vr-c">Confidence <b>{c}</b>/10</span></div><div class="vr-d">{dots}</div>'
            f'<div class="vr-b">{" · ".join(bits)}</div></div>')


def verdict_pill(r):
    v = ui_panels.effective_verdict(r)
    if v not in VERDICT:
        return ""
    lab, col = VERDICT[v]
    units = f" · {r['units']:g} units" if v == "PLAY" and r.get("units") else ""
    return f'<span class="vd vd-{v.lower()}" style="background:{col}">{lab}{units}</span>'


ICON_FALLBACK = {"fail": "❌", "pending": "⏳"}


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
    chips = "".join(f'<span class="gt g-{r["gates"][g][0]}">{GATE_ICON[r["gates"][g][0]]} {g}</span>'
                    for g in GATES)
    if not detail:
        # Compact: chips only, but failed/pending profile checks stay
        # visible — compact must never hide why a bet is not a play.
        bad = "".join(f'<span class="pill p-warn">{ICON_FALLBACK.get(c.get("status"), "⚠️")} '
                      f'{_esc(c.get("label"))}</span>'
                      for c in (r.get("profile_checks") or [])
                      if c.get("status") in ("fail", "pending"))
        return f'<div class="gates">{chips}</div>{bad}'
    why = "".join(f'<div class="gw"><b>{GATE_ICON[r["gates"][g][0]]} {g}</b> {r["gates"][g][1]}</div>'
                  for g in GATES)
    risks = "".join(f"<li>{x}</li>" for x in r.get("risks", []))
    risks = f'<div class="gw"><b>😈 Devil\'s advocate</b><ul>{risks}</ul></div>' if risks else ""
    return (f'<div class="gates">{chips}</div><details class="bks"><summary>Why — every check</summary>'
            f'{why}{risks}</details>' + ui_panels.checks_html(r))


def gates_why_html(r):
    """Every check's reason and the devil's-advocate list, without the chips
    (the card already shows them): the full card's More section."""
    if "gates" not in r:
        return ui_panels.checks_html(r)
    why = "".join(f'<div class="gw"><b>{GATE_ICON[r["gates"][g][0]]} {g}</b> {r["gates"][g][1]}</div>'
                  for g in GATES)
    risks = "".join(f"<li>{x}</li>" for x in r.get("risks", []))
    risks = f'<div class="gw"><b>😈 Devil\'s advocate</b><ul>{risks}</ul></div>' if risks else ""
    return f'<div class="more-sec"><div class="more-h">Every check</div>{why}{risks}</div>' + ui_panels.checks_html(r)


def dots_html(marks):
    """Last-10 results as dots, oldest → newest: green = this side would have hit."""
    if not marks:
        return ""
    return '<span class="dots">' + "".join(
        f'<i class="{"h" if m else "m"}"></i>' for m in marks) + "</span>"


def img(src, cls):
    """Picture as a background, so a missing headshot/logo just shows the placeholder circle."""
    return f'<span class="im {cls}" style="background-image:url(\'{src}\')"></span>' if src else ""


def local_time(iso):
    try:
        return ts(iso).astimezone(LOCAL_TZ).strftime("%-I:%M %p")
    except Exception:
        return str(iso)


def extra_lines(r):
    """Projection, teammates-out splits and defense-vs-position, in plain words."""
    f = r.get("form") or {}
    out = []
    if r.get("proj") is not None and r["market"] not in TEAM_MARKETS and r.get("point") is not None:
        diff = r["proj"] - r["point"]
        out.append(f"📐 Market projects <b>{r['proj']:g}</b> ({diff:+.1f} vs line)")
    for w in f.get("without", []):
        tag = "is out" if w["kind"] == "out" else "is questionable"
        out.append(f"👥 {w['name']} {tag} — without him: hit {w['hits']} of {w['n']}, averaged {w['avg']:.1f} per game")
    if f.get("defense"):
        out.append(f"🛡️ {f.get('opp', 'Opponent')}: {f['defense']}")
    m = r.get("model")
    for c in (m or {}).get("checks", []):
        icons = {"env": "🎯", "volume": "📦", "rest": "🧳", "defout": "🚑", "return": "🩹", "mateback": "👥",
                 "luck": "🎲", "nhlrole": "🏒", "targets": "📡"}
        if c.get("key") in icons:
            icon = icons[c["key"]]
            out.append(f"{icon} {c['label']}: {c['detail']}")
    if m and r["market"] not in TEAM_MARKETS:
        be = implied(r["price"]) * 100
        word = "agrees" if m["prob"] >= be else "disagrees"
        out.append(f"🧮 Stats model <b>{m['prob']:.0f}%</b> (projects {m['proj']:g}, {m['confidence'].lower()} "
                   f"confidence) — {word}")
    sm = r.get("sim")
    if sm:
        med = f", median {sm['median']:g}" if sm.get("median") is not None else ""
        src = ("full-roster sim with tonight's lineups, calibrated" if sm.get("src") == "full rosters"
               else f"from the {sm['src']}")
        out.append(f"🎲 Game simulation: hits in <b>{sm['prob']:.0f}%</b> of {sm['runs']:,} runs{med} ({src})")
    if f.get("pace"):
        pc = (f["pace"] - 1) * 100
        if abs(pc) >= 2:
            out.append(f"⏱️ Total is {abs(pc):.0f}% {'higher' if pc > 0 else 'lower'} than these teams' average game")
    if r.get("prob_market") is not None:
        out.append(f"🎯 Calibrated from {r['prob_market']:.0f}% using your track record")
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
        tiles.append(("Edge", f"{e:+.1f}" if e is not None else "–", "up" if (e or 0) > 0 else "dn" if e else ""))
    tiles_html = "".join(f'<div class="pt"><span>{lab}</span><b class="{cls}">{val}</b></div>' for lab, val, cls in tiles)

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


def top_plays_html(best, n=5):
    """A swipeable strip of tonight's best few picks, each with its own animated gauge."""
    items = []
    for i, r in enumerate(best[:n]):
        player = r["market"] not in TEAM_MARKETS
        name = r["player/team"] if player else r["market"]
        pick = r["pick"][len(r["player/team"]):].strip() if r["pick"].startswith(r["player/team"]) else r["pick"]
        mk = f"{r['market']} " if player else ""
        tv = team_vars(r)
        v = (ui_panels.effective_verdict(r) or "no").lower()
        items.append(f'<div class="tp v-{v}{" tc" if tv else ""}" style="{tv}animation-delay:{i * 90}ms">'
                     f'<div class="tp-r">{ring(r["prob"], size=76)}</div>'
                     f'<div class="tp-n">{_esc(name)}</div><div class="tp-p">{_esc(mk + pick)}</div>'
                     f'<div class="tp-o">{_esc(str(r.get("best odds") or ""))}</div></div>')
    if not items:
        return ""
    return H(f'<div class="tps"><div class="tps-h">🔥 Tonight\'s top plays</div>'
             f'<div class="tps-row">{"".join(items)}</div></div>')


def _esc(x):
    return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def profit_chart_html(points, width=600, height=150):
    """Running profit as a glowing line, green above zero and red below. points: [(label, profit)] oldest first."""
    if len(points) < 2:
        return ""
    run, total = [], 0.0
    for _, p in points:
        total += p
        run.append(total)
    lo, hi = min(0.0, min(run)), max(0.0, max(run))
    span = (hi - lo) or 1.0
    pad = 10
    xs = [pad + i * (width - 2 * pad) / (len(run) - 1) for i in range(len(run))]
    y = lambda v: pad + (hi - v) * (height - 2 * pad) / span
    line = " ".join(f"{x:.1f},{y(v):.1f}" for x, v in zip(xs, run))
    area = f"{xs[0]:.1f},{y(0):.1f} {line} {xs[-1]:.1f},{y(0):.1f}"
    col = "#2BD47D" if total >= 0 else "#FF5A5F"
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
    fresh = [t for t in tix if t.get("result") == "win" and t.get("graded_at") and ts(t["graded_at"]) > since]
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
    won = sum(float(t["stake"]) * (decimal(t["price"]) - 1) for t in new if t.get("stake") and t.get("price"))
    sparks = "".join(f'<i style="--a:{a}deg;--d:{60 + (a * 7) % 50}px;--c:{c};animation-delay:{(a % 3) * 60}ms"></i>'
                     for a, c in zip(range(0, 360, 20), ["#2BD47D", "#F5C14A", "#40AAFF", "#FF6A3D", "#B9A6FF", "#8CFFC4"] * 3))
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
    if not info:
        return ""
    text = str(info["text"]).replace("🔴 ", "", 1)
    return f'<div><span class="lv lv-{info["state"]}">{_esc(text)}</span></div>'


def scores_for_rows(rows):
    """{(sport, event_id): score info} for a slate of bet rows — one ESPN
    fetch per league (45s cache in core), never per card. Fail-soft."""
    by_sport = {}
    for r in rows or []:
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
                                         g["commence_time"]) for g in games or []])
    except Exception:
        return {}


def card(r, highlight, compact=False, score=None):
    pill = (verdict_pill(r) if highlight == "gate"
            else f'<span class="vd" style="background:#2BD47D">+{r["ev"]}% value</span>' if highlight == "ev"
            else f'<span class="vd" style="background:#F2EFE6">{r["agreement"]} agreement</span>')
    player = r["market"] not in TEAM_MARKETS
    pick = r["pick"][len(r["player/team"]):].strip() if r["pick"].startswith(r["player/team"]) else r["pick"]
    name = r["player/team"] if player else r["market"]
    sub = " · ".join(x for x in (f"📈 {r['move']}" if r.get("move") else "",
                                 ui_panels.recent_label(r.get("recent"))) if x)
    good = '<span class="pill p-good">Market backing it</span>' if r.get("move_pp", 0) >= 3 else ""
    warns = "".join(f'<span class="pill p-warn">{a}</span>'
                    for a in (r.get("alerts") or "").split(" · ") if a)
    alt = '<span class="pill p-pr">Alt line</span>' if r.get("alt") else ""
    alt += streak_pill(r)
    extra = "".join(f'<div class="xl">{x}</div>' for x in extra_lines(r))
    when = r["time"].split(" ", 1)[-1] if r.get("time") else ""
    mk = f"{r['market']} " if player else ""
    tv = team_vars(r)
    vcls = (ui_panels.effective_verdict(r) or "no").lower()
    edge = ui_panels.edge_html(r, label=compact or r.get("conviction") is None)
    flag = signals.flag_label(r)
    flag_html = f'<span class="pill p-warn">{_esc(flag)}</span>' if flag else ""
    if compact:
        # Truly compact: smaller ring, gate chips only (failed checks and
        # alerts stay visible), why/stat/extra folded into one details.
        detail_bits = (stat_strip(r) + extra + why_html(r, nested=False) + line_shop_html(r)
                       + gates_why_html(r) + history_chart(r)
                       + model_table(r.get('model'), (r.get('selection', ''), r.get('market', '')))
                       + ui_panels.options_html(r, limit=None) + books_html(r))
        return H(f"""<div class="tk tk-compact v-{vcls}{' tc' if tv else ''}" style="{tv}">
    <div class="tk-head"><span class="gm">{img(r.get('logo'), 'lg')}{r['game']} · {when}</span>{pill}</div>
    {score_strip_html(score)}
    <div class="tk-body">
      <div class="sb rg">{ring(r['prob'], sub="to hit", size=72, big=True)}</div>
      <div>
        <div class="tk-who">{img(r.get('head'), 'hs') if player else ''}<div style="min-width:0">
          <div class="tk-name {fit(name, 16, 21)}">{name}</div><div class="tk-pick {fit(mk + pick, 14, 20)}">{mk}{pick}</div></div></div>
        {ui_panels.vs_books_html(r)}
        <div class="tk-odds">{ui_panels.price_line(r)}</div>
        {ui_panels.kalshi_line(r)}
        {ui_panels.options_html(r)}
        {edge}
        {ui_panels.tags_html(r)}
        {f'<div class="pc-sub">{ui_panels.spark_html(r.get("l10_marks"))}{dots_html(r.get("l10_marks"))} {sub}</div>' if (sub or r.get("l10_marks")) else ''}
      </div>
    </div>
    <div class="tk-foot">{top_reason(r)}{alt}{good}{warns}{flag_html}{gates_html(r, detail=False)}
    <details class="bks tk-more"><summary>More: why, stats, charts and books</summary>{read_strip(r)}{detail_bits}</details></div></div>""")
    return H(f"""<div class="tk v-{vcls}{' tc' if tv else ''}" style="{tv}">
    <div class="tk-head"><span class="gm">{img(r.get('logo'), 'lg')}{r['game']} · {when}</span>{pill}</div>
    {score_strip_html(score)}
    <div class="tk-body">
      <div class="sb rg">{ring(r['prob'], sub="to hit", size=112, big=True)}</div>
      <div>
        <div class="tk-who">{img(r.get('head'), 'hs') if player else ''}<div style="min-width:0">
          <div class="tk-name {fit(name, 16, 21)}">{name}</div><div class="tk-pick {fit(mk + pick, 14, 20)}">{mk}{pick}</div></div></div>
        {ui_panels.vs_books_html(r)}
        <div class="tk-odds">{ui_panels.price_line(r)}</div>
        {ui_panels.kalshi_line(r)}
        {ui_panels.options_html(r)}
        {edge}
        {ui_panels.tags_html(r)}
        {f'<div class="pc-sub">{ui_panels.spark_html(r.get("l10_marks"))}{dots_html(r.get("l10_marks"))} {sub}</div>' if (sub or r.get("l10_marks")) else ''}
      </div>
    </div>
    {stat_strip(r)}
    <div class="tk-foot">{read_strip(r)}{top_reason(r)}{alt}{good}{warns}{flag_html}{gates_html(r, detail=False)}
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
    "ev": st.column_config.NumberColumn("Value %", format="%+.1f%%", help="Expected profit vs the price. Positive = the price is better than fair."),
    "books": st.column_config.NumberColumn("Books"),
    "lean": st.column_config.TextColumn("Verdict"),
    "conviction": st.column_config.NumberColumn("Confidence", format="%d/10"),
    "edge_pp": st.column_config.NumberColumn("Edge (pts)", format="%+.1f"),
    "ev_units": st.column_config.NumberColumn("Value / 1u", format="%+.2f", help="Expected profit per 1 unit staked."),
    "worth": st.column_config.TextColumn("Worth"),
}


def parse_odds(x):
    try:
        v = int(float(str(x).replace("+", "").strip()))
        return v if abs(v) >= 100 else None
    except ValueError:
        return None


def placed_it(r, key):
    saved = st.session_state.setdefault("placed_keys", set())
    label = "✓ Saved" if pk(r) in saved else "💵 Placed"
    with st.popover(label, width="stretch"):
        if pk(r) in saved:
            st.success("Already saved in Props-ai — saving again would duplicate it.")
            if not st.checkbox("Add another (same bet twice)", key=f"again_{key}"):
                return
        st.caption(f"{r['player/team']} — {r['pick']} ({r['market']})")
        cfg = bankroll_cfg()
        sugg, capped = bankroll.stake_for_units(
            r.get("units") or r.get("tier_units") or 1.0, cfg,
            bankroll.exposure(open_exposure_items())["total"])
        if r.get("units"):
            st.caption(f"Kelly {r['units']:g}u = ${sugg:,.0f} at 1u = ${cfg['unit_dollars']:g}"
                       + (f" (clipped by your {capped} cap)" if capped else ""))
        stake = st.number_input("Stake ($)", min_value=1.0, value=max(1.0, sugg or 10.0),
                                step=5.0, key=f"stk_{key}")
        exposure_candidate_warnings([r], stake)
        st.caption(f"App saw {r['best odds']} at {r['book']}. If your book "
                   "moved, fix the odds/book below — your ROI uses what "
                   "you actually got.")
        odds = st.text_input("Odds you got", value=r["best odds"], key=f"odd_{key}")
        book = st.text_input("Where", value=r["book"], key=f"bk_{key}")
        if st.button("Save bet", key=f"sv_{key}", type="primary", width="stretch"):
            price = parse_odds(odds)
            if price is None:
                st.error("Odds look off — use American odds like -110 or +125.")
            else:
                err = place_bet(r, stake, price, book, seen_price=parse_odds(r["best odds"]), seen_book=r["book"])
                if not err:
                    st.session_state.setdefault("placed_keys", set()).add(pk(r))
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
    memo = st.session_state.setdefault("_memo", {})
    hit = memo.get(key)
    now = datetime.now(timezone.utc).timestamp()
    if hit and now - hit[0] <= ttl:
        return hit[1]
    value = fetch()
    memo[key] = (now, value)
    return value


def _memo_clear(*keys):
    memo = st.session_state.get("_memo") or {}
    for k in list(memo):
        if not keys or k in keys or (isinstance(k, tuple) and k and k[0] in keys):
            memo.pop(k, None)


@st.cache_data(ttl=300, show_spinner=False)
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


@st.cache_data(ttl=120, show_spinner=False)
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


@st.cache_data(ttl=120, show_spinner=False)
def _bets_fetch():
    return my_bets()


@st.cache_data(ttl=120, show_spinner=False)
def _tickets_fetch():
    return core.my_tickets()


@st.cache_data(ttl=60, show_spinner=False)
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


record_picks.clear = lambda: (_memo_clear("record_picks"),
                              _record_picks_fetch.clear())
cached_bets.clear = lambda: (_memo_clear("cached_bets"), _bets_fetch.clear())
cached_tickets.clear = lambda: (_memo_clear("cached_tickets",
                                            "ticket_leg_results"),
                               _tickets_fetch.clear())
cached_watchlist.clear = lambda: (_memo_clear("cached_watchlist"),
                                  _watchlist_fetch.clear())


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


def watch_button(r, key):
    """⭐ on the bet card: pre-filled price-target popover."""
    with st.popover("⭐ Watch", width="stretch"):
        _watch_form(r, key)


def _watch_form(r, key):
    """The watch price-target form itself, so card actions can render it
    inline inside the More popover instead of nesting popovers."""
    if True:
        st.caption(f"{r['player/team']} — {r['pick']} ({r['market']}) · now {r.get('best odds', '')}")
        if not SB_ON:
            st.caption("Turn on Supabase in ⚙️ Settings to save a watchlist.")
            return
        label = st.selectbox("Alert me when", ["Odds at least", "Kalshi cents at most"],
                             key=f"wb_type_{key}")
        ttype = "american" if label == "Odds at least" else "cents"
        kq = r.get("kalshi") or {}
        default = float(r["price"]) if ttype == "american" and r.get("price") is not None else \
            float(kq.get("ask_cents") or watchlist.implied_cents(r.get("price")) or 55)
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
    fp = (len(rows), hash(tuple(r.get("pick_key") for r in rows)))
    return _session_memo(("cached_clv", fp), 300,
                         lambda: closing_line_value(rows))


cached_clv.clear = lambda: _memo_clear("cached_clv")


def refresh_record():
    for f in (record_picks, cached_bets, cached_tickets, cached_clv, cached_watchlist):
        f.clear()


if _memo_pending_clear:   # a background grade landed since this session last looked
    refresh_record()


@st.cache_data(ttl=900, show_spinner=False, max_entries=200)
def share_png(payload):
    return share.card_png(**dict(payload))


def share_payload(r):
    player = r["market"] not in TEAM_MARKETS
    pick = r["pick"][len(r["player/team"]):].strip() if r["pick"].startswith(r["player/team"]) else r["pick"]
    lab, col = VERDICT.get(r.get("verdict", "NO"), ("", "#2BD47D"))
    return tuple(sorted({
        "title": (f"{r['player/team']} · {r.get('team', '')}".strip(" ·") if player else r["market"]),
        "pick": f"{r['market']} {pick}" if player else pick,
        "prob": round((core.canonical_prob(r) or r["prob"] / 100) * 100, 1),
        "odds": r["best odds"], "book": r["book"], "game": r["game"], "when": r.get("time", ""),
        "verdict": lab if r.get("verdict") in ("PLAY", "HIGH") else "", "verdict_col": col,
        "head": r.get("head", ""), "l10": tuple(r.get("l10_marks") or ()),
        "gates": tuple((g, r["gates"][g][0]) for g in GATES) if r.get("gates") else None,
        "model": (r.get("model") or {}).get("prob"), "units": r.get("units") if r.get("verdict") == "PLAY" else None,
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
    name = re.sub(r"[^A-Za-z0-9]+", "-", f"{r['player/team']} {r['pick']}").strip("-")[:60]
    st.download_button("📤 Share", data=png, file_name=f"{name}.png", mime="image/png", key=f"sh_{key}",
                       width="stretch")


def show(picks, highlight, tab, limit=8, compact=False):
    # Auto = compact: Justin is phone-only, so the default card is the
    # small-ring one with why/stats folded; Full is the explicit opt-in
    # for charts/books/history on every card.
    _density = ui_prefs().get("density") or "auto"
    if _density in ("compact", "auto"):
        compact = True
    elif _density == "full":
        compact = False
    legs = st.session_state.setdefault("parlay", {})
    picks = core.combine_cards(picks)
    seen = set()
    picks = [r for r in picks if not (pk(r) in seen or seen.add(pk(r)))]
    # 📌 Pinned players/teams surface first, but never above a higher
    # verdict tier (a pinned HIGH % still sits below every PLAY).
    _favs = favorites()
    if _favs["players"] or _favs["teams"]:
        _tier = {"PLAY": 0, "HIGH": 1}
        picks = sorted(picks, key=lambda r: (
            _tier.get(signals.effective_verdict(r), 2),
            not quickadd.is_favorite(r, _favs)))
    scores = scores_for_rows(picks[:limit])
    for r in picks[:limit]:
        k = pk(r)
        with st.container(border=True):
            st.markdown(card(r, highlight, compact,
                             score=scores.get((r.get("sport"), r.get("event_id")))),
                        unsafe_allow_html=True)
            # Two primary actions on the card; Watch / Share / copy fold
            # into More so each card is one row shorter on a phone.
            a, b, c = st.columns(3)
            a.button("✓ Parlay" if k in legs else "➕ Parlay", key=f"{tab}_{k}",
                     on_click=toggle_leg, args=(k, r), type="primary" if k in legs else "secondary",
                     width="stretch")
            with b:
                placed_it(r, f"{tab}_{k}")
            with c:
                with st.popover("⋯ More", width="stretch"):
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
                    st.divider()
                    share_button(r, f"{tab}_{k}", lazy=True)
                    clip = ui_panels.copy_text(r)
                    if clip:
                        st.caption("📋 Kalshi code — copy it to find this exact market on Kalshi")
                        st.code(clip, language=None)
    if len(picks) > limit:
        st.caption(f"{len(picks) - limit} more:")
        st.dataframe([{k: r.get(k, "") for k in SHOW_COLS} for r in picks[limit:]],
                     column_config=COLS, hide_index=True, width="stretch")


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


def parlay_tab(rows, n_games):
    st.caption("Add picks with ➕ on any card, or let the app build one. Same-game legs are "
               "simulated together, because their results are linked (a QB's yards and his WR's "
               "yards rise together). The payout is priced at one book that offers every leg.")
    quickadd_ui()
    c1, c2, c3 = st.columns([2, 1, 1])
    n = c1.slider("Legs", 2, 6, 3, help="Auto-build uses one leg per game so legs stay "
                  f"independent, so it can use at most {n_games} (games loaded).")
    c2.button("⚡ Best value", on_click=auto_parlay, args=(rows, n, "ev"), width="stretch")
    c3.button("🛡️ Safest", on_click=auto_parlay, args=(rows, n, "prob"), width="stretch")
    legs = list(st.session_state.get("parlay", {}).values())
    if len(legs) > 1:
        ui_panels.slip_warning(legs)
    if not legs:
        st.info("No legs yet. Tap ➕ Parlay on any card in Tonight, use "
                "⚡ Best value / 🛡️ Safest above, or paste a slip in "
                "📋 Quick-add at the top.")
        return
    detail = core.parlay_detail(legs)
    prob, book, dec, indep = detail["prob"], detail["book"], detail["dec"], detail["indep"]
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
        if abs(prob - indep) >= 0.002:
            how = (" Priced from 10,000 simulated games." if detail["method"] == "sim" else "")
            st.caption(f"Linked legs: {prob:.1%} together vs {indep:.1%} if they were unrelated.{how}")
    same_game = len(legs) != len({l["event_id"] for l in legs})
    with m:
        if book:
            ev = detail["ev"] if detail["ev"] is not None else prob * dec - 1
            st.metric(f"Best price ({book})", american(dec))
            st.metric("$10 pays", f"${10 * dec:,.2f}")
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
        if corr["warning"]:
            st.warning(corr["warning"])
    except Exception:
        pass
    links_html(legs, prob, indep)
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
        a, b = st.columns([5, 1])
        corr = same_game or dup_sel.get((l.get("event_id"), (l.get("selection") or "").lower()), 0) > 1
        tag = '<span class="tag corr">Correlated</span>' if corr else ""
        a.markdown(H(f'<div class="leg"><div>{img(l.get("head"), "hs sm")}<b>{l["player/team"]}</b> '
                     f'{l["pick"] if not l["pick"].startswith(l["player/team"]) else l["pick"][len(l["player/team"]):]} '
                     f'<span>· {l["market"]} · {l["game"]}</span>{tag}</div><div><b>{l["prob"]:.0f}%</b></div></div>'),
                   unsafe_allow_html=True)
        b.button("✕", key=f"rm_{pk(l)}", on_click=toggle_leg, args=(pk(l), l))
    st.button("Clear parlay", on_click=lambda: st.session_state.update(parlay={}))
    with st.expander("📋 Copy slip"):
        st.caption("Tap the copy icon — legs, lines, odds and payout, ready to paste.")
        st.code(experience.slip_text(legs, dec=dec, book=book, prob=prob, indep=indep,
                                     detail=detail),
                language=None)
    place_bet_ui(legs, dec, book)
    hedge_ui(dec)
    price = f"{american(dec)} at {book}" if book else "no single book offers every leg"
    summary = (f"{len(legs)} legs; app's chance all hit outright {prob:.1%} "
               f"({indep:.1%} if unrelated; {detail['p_no_loss']:.1%} no loss with pushes); fair odds "
               f"{american(detail['fair_dec']) if detail.get('fair_dec') and detail['fair_dec'] > 1 else 'n/a'}; best price {price}"
               + (f"; push-correct edge {detail['ev']:+.1%}" if book and detail["ev"] is not None else "")
               + ("; includes same-game legs" if same_game else ""))
    parlay_chat_section(legs, summary)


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
        cols = st.columns(len(ladder))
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
    hist = st.session_state.setdefault("parlay_chat", [])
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
                    ans = f"Couldn't reach Gemini: {e}"
            st.markdown(ans)
        hist += [("user", ask), ("model", ans)]
    if hist and st.button("Clear chat", key="pq_clear"):
        st.session_state.parlay_chat = []
        st.rerun()


def _open_parlay():
    # "section" is the nav segmented_control's widget key, already
    # instantiated by the time Tonight's Best/Safest buttons run inline,
    # so assigning it here raises StreamlitWidgetAlreadyInstantiatedError
    # (Dec 15 screenshot). Queue the jump instead: the nav block applies
    # pending_section before creating the widget on the rerun. Works from
    # the slip bar's on_click callback too (applied on that same rerun).
    st.session_state.pending_section = "🎰 Parlay"
    st.session_state.last_section = "🎰 Parlay"


def slip_bar():
    """Bet slip pinned to the bottom, with a real button into Parlay."""
    legs = list(st.session_state.get("parlay", {}).values())
    if not legs:
        return
    detail = core.parlay_detail(legs, sims=15000)
    prob, book, dec = detail["prob"], detail["book"], detail["dec"]
    price = f" · {american(dec)} at {book}" if book else ""
    pay = f'<span class="pay">&#36;10 pays <b>&#36;{10 * dec:,.2f}</b></span>' if dec and dec > 1 else ""
    chips = "".join(f'<i>{_esc((l_.get("player/team") or l_.get("pick") or "").split(" ")[-1])}</i>' for l_ in legs[:6])
    more = f"<i>+{len(legs) - 6}</i>" if len(legs) > 6 else ""
    noloss = (f' · {detail["p_no_loss"]:.0%} no loss'
              if detail["p_no_loss"] > prob + 0.0005 else "")
    st.markdown(H(f'<div class="slip"><span>🎰 <b>{len(legs)}</b> leg{"s" if len(legs) > 1 else ""}</span>'
                  f'<span><b>{prob:.0%}</b> to hit{noloss}{price}</span>{pay}'
                  f'<span class="chips">{chips}{more}</span></div>'), unsafe_allow_html=True)
    if st.session_state.get("section") != "🎰 Parlay":
        st.button(f"🎰 Open Parlay ({len(legs)} leg{'s' if len(legs) > 1 else ''})",
                  key="slip_open_parlay", on_click=_open_parlay, width="stretch")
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
    for p in data:
        if p.get("result") not in ("win", "loss") or not p.get("model_checks"):
            continue
        hit = p["result"] == "win"
        home = (tkey(p.get("team") or "") == tkey(p.get("home_team") or "")) if p.get("team") else None
        for k, q in p["model_checks"].items():
            q = float(q)
            if k == "venue" and home is not None:
                k = "venue_home" if home else "venue_away"
            s = per[k]
            s[0] += 1
            s[1] += (q >= 0.5) == hit
            s[2] += (q - hit) ** 2
            s[3] += q
    final = [p for p in data if p.get("result") in ("win", "loss") and p.get("model_prob") is not None]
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
                     "Weight now": round(model.CHECK_W.get(k.split("_")[0], 1.0), 2),
                     "_sort": right / n if n >= 20 else -1})
    df = pd.DataFrame(rows).sort_values(["_sort", "Picks"], ascending=False).drop(columns="_sort")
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


def tickets_section():
    st.subheader("🎟️ My tickets")
    tix = cached_tickets()
    if not tix:
        if getattr(core, "TICKETS_ERROR", None):
            st.caption(core.TICKETS_ERROR)
        st.caption("Upload a slip photo in 🧾 Analyze a bet and it's saved here automatically, then graded "
                   "after the games.")
        return
    done = [t for t in tix if t.get("result") in ("win", "loss")]
    w = sum(t["result"] == "win" for t in done)
    staked = [t for t in done if t.get("stake")]
    prof = sum(float(t["stake"]) * (decimal(t["price"]) - 1) if t["result"] == "win" else -float(t["stake"])
               for t in staked)
    keys = [l_["pick_key"] for t in tix for l_ in t["legs"] if l_.get("pick_key")]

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
    pts = sorted(((t.get("graded_at") or t["created_at"],
                   float(t["stake"]) * (decimal(t["price"]) - 1) if t["result"] == "win" else -float(t["stake"]))
                  for t in staked if t.get("price") or t["result"] == "loss"), key=lambda x: x[0])
    st.markdown(profit_chart_html(pts), unsafe_allow_html=True)
    for t in tix[:15]:
        lr = t.get("leg_results") or {}
        icon = {"win": "✅", "loss": "❌", "push": "↩️"}.get(t.get("result"), "⏳")
        legs_ = "".join(
            f'<br><span>{ {"win": "✅", "loss": "❌", "push": "↩️", "void": "↩️"}.get(lr.get(l_.get("pick_key")) or (res.get(l_.get("pick_key")) or {}).get("result"), "⏳")} '
            f'{l_["label"]} {l_["market"]}{"" if l_.get("pick_key") else " (not graded)"}</span>' for l_ in t["legs"])
        when = ts(t["created_at"]).astimezone(LOCAL_TZ).strftime("%b %-d")
        st.markdown(H(f'<div class="leg"><div>{icon} <b>{len(t["legs"])}-leg</b> {fmt_odds(t["price"]) if t.get("price") else ""}'
                      f'{" · $" + format(float(t["stake"]), "g") if t.get("stake") else ""} · {when}'
                      f'{"<br><span>" + execution.label(t.get("seen_price"), t.get("price"), t.get("seen_book"), t.get("book")) + "</span>" if execution.label(t.get("seen_price"), t.get("price"), t.get("seen_book"), t.get("book")) else ""}'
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
        tab = pd.DataFrame([{"Sport": k[0], "Bet type": f"{k[1]} {k[2]}", "Hit": f"{v[0]}/{v[1]}",
                             "Hit %": round(100 * v[0] / v[1]), "n": v[1]} for k, v in agg.items()])
        st.dataframe(tab.sort_values(["n", "Hit %"], ascending=[False, False]).drop(columns="n"), hide_index=True,
                     width="stretch")
        st.caption("Each leg is also saved as a graded pick, so the learning re-weights its checks with your "
                   "real results. Bet types under about 52% over 20+ legs are worth dropping from parlays.")


def learned_card_html(lines):
    """The 'What it learned' card: one row per thing learning switched on or is still testing."""
    rows = "".join(f'<div class="lr"><b>{_esc(a)}</b><span>{_esc(b)}</span></div>' for a, b in lines)
    return H(f'<div class="learned"><div class="lt">🧠 What it learned</div>{rows}</div>')



@st.cache_data(ttl=600, show_spinner=False)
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
@st.cache_data(ttl=60, show_spinner=False)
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
    state = game["state"]
    if state == "scheduled":
        start = game.get("start")
        when = (start.astimezone(core.LOCAL_TZ).strftime("%-I:%M %p ET")
                if start else "Time TBD")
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
                 f'<span class="rcap-team">{"🏆 " if won else ""}{esc(game[side])}'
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
    day = st.session_state.get("recap_day") or today
    c1, c2, c3, c4 = st.columns([1, 1.4, 1, 1])
    if c1.button("← Prev night", width="stretch"):
        day = day - timedelta(days=1)
    if c3.button("Next night →", width="stretch", disabled=day >= today):
        day = day + timedelta(days=1)
    picked = c2.date_input("Night", value=day, max_value=today,
                           label_visibility="collapsed")
    if picked != day:
        day = picked
    if c4.button("🔄 Refresh", width="stretch"):
        _recap_fetch.clear()
    st.session_state.recap_day = day
    st.markdown(f"**{day:%A, %B %-d}**" + (" — tonight" if day == today else ""))
    with st.spinner("Loading scores…"):
        games = _recap_fetch(day.isoformat())
    if not games:
        st.info("No games found for this night yet. Scores appear here as "
                "games are scheduled, live, and final.")
        return
    counts = feeds.recap_summary(games)
    bits = [f"{counts['final']} final"]
    if counts["live"]:
        bits.append(f"{counts['live']} live")
    if counts["scheduled"]:
        bits.append(f"{counts['scheduled']} still to come")
    if counts["postponed"] or counts["canceled"]:
        bits.append(f"{counts['postponed'] + counts['canceled']} postponed/canceled")
    st.caption(" · ".join(bits) + f" · {len(games)} games total")
    leagues = [lg for lg in feeds.RECAP_LEAGUES
               if any(g["league"] == lg for g in games)]
    choice = st.segmented_control("League", ["All leagues"] + leagues,
                                  default="All leagues", key="recap_league",
                                  label_visibility="collapsed")
    # Your PLAY/HIGH picks + placed bets on these games, won/lost when graded.
    markers = {}
    if SB_ON:
        try:
            near = {(day + timedelta(days=d)).isoformat() for d in (-1, 0, 1)}
            picks = [p for p in record_picks()
                     if str(p.get("commence_time") or "")[:10] in near]
            bets = [b for b in cached_bets()
                    if str(b.get("commence_time") or "")[:10] in near]
            markers = feeds.recap_markers(games, picks, bets)
        except Exception:
            markers = {}
    for league in leagues:
        if choice not in (None, "All leagues", league):
            continue
        league_games = [g for g in games if g["league"] == league]
        name = feeds.RECAP_LEAGUE_NAMES.get(league, league)
        if len(league_games) > 25 and choice in (None, "All leagues"):
            # College slates run 100+ games; keep the phone scroll sane.
            with st.expander(f"{name} — {len(league_games)} games", expanded=False):
                for game in league_games:
                    _recap_card(game, markers.get(id(game)))
        else:
            st.markdown(f"### {name}")
            for game in league_games:
                _recap_card(game, markers.get(id(game)))


def track_record():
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
    bankroll_record_section()
    tickets_section()

    _exec = execution.summary(cached_bets(), cached_tickets())
    if _exec["n"]:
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
        try:
            _eclv = core.execution_clv(cached_bets())
        except Exception:
            _eclv = None
        if _eclv and _eclv.get("n"):
            st.caption(f"Closing-line value vs the price you got (singles) — "
                       f"did you beat the price the market closed at? "
                       f"{_eclv['avg']:+.1f} pts on average, "
                       f"{_eclv['beat']:.0%} beat the close "
                       f"({_eclv['n']} bets). Model-pick CLV below is "
                       "vs the seen price — kept separate on purpose.")
    st.subheader("💵 My bets")
    bets = pd.DataFrame(cached_bets())
    if bets.empty:
        st.caption("Tap **💵 Placed it** on any card to log a bet you actually made.")
    else:
        bets["stake"] = bets["stake"].astype(float)
        done_b = bets[bets["result"].isin(["win", "loss", "push", "void"])].copy()
        done_b["profit"] = done_b.apply(lambda b: b["stake"] * (decimal(b["price"]) - 1) if b["result"] == "win"
                                        else -b["stake"] if b["result"] == "loss" else 0.0, axis=1)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Bets", len(bets), f"{len(bets) - len(done_b)} open")
        c2.metric("Staked", f"${bets['stake'].sum():,.0f}")
        pl = done_b["profit"].sum() if len(done_b) else 0.0
        c3.metric("Profit", f"${pl:+,.2f}")
        staked_done = done_b["stake"].sum()
        c4.metric("ROI", f"{pl / staked_done:+.1%}" if staked_done else "—")
        _cols = ["game", "market", "selection", "side", "point", "seen_price", "price", "book", "stake", "result"]
        show_b = bets[[c for c in _cols if c in bets.columns]].copy()
        show_b = show_b.rename(columns={"seen_price": "app saw", "price": "you got"})
        show_b["result"] = show_b["result"].fillna("open")
        st.dataframe(show_b, hide_index=True, width="stretch")
    try:
        tend = experience.tendencies(cached_bets(), cached_tickets())
        if tend["n"] or tend.get("n_legs"):
            st.subheader("🧭 Your tendencies")
            st.caption("From bets you actually placed — small samples are labeled, not judged.")
            for title, rows_ in (("By sport", tend["by_sport"]), ("By market", tend["by_market"])):
                if rows_:
                    st.caption(title)
                    st.dataframe(pd.DataFrame([{
                        "": x["name"], "Record": f"{x['w']}-{x['n'] - x['w']}",
                        "Hit %": f"{x['hit']:.0%}" if x["hit"] is not None else "—",
                        "ROI": f"{x['roi']:+.0%}" if x["roi"] is not None else "—",
                        "Read": x["read"]} for x in rows_]), hide_index=True, width="stretch")
    except Exception:
        pass

    try:
        data = record_picks()
    except Exception as e:
        st.error(f"Couldn't load picks: {e}")
        return
    st.subheader("🤖 The app's picks")
    if not data:
        st.info("No picks logged yet. Every highlighted pick is saved automatically, then "
                "graded after the game.")
        return
    df = pd.DataFrame(data)
    df["prob"] = df["prob"].astype(float)
    if "verdict" in df:
        hist = df[df["verdict"] == "HIST"]
        if len(hist):
            st.caption(f"🧠 {hist['result'].isin(['win', 'loss']).sum():,} past closing lines are used for "
                       "learning only — not counted below.")
        df = df[df["verdict"] != "HIST"]
    done = df[df["result"].isin(["win", "loss"])].copy()

    if len(done):
        done["hit"] = (done["result"] == "win").astype(int)
        done["profit"] = done.apply(lambda r: decimal(r["price"]) - 1 if r["hit"] else -1, axis=1)
        brier = ((done["prob"] - done["hit"]) ** 2).mean()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Graded picks", len(done))
        c2.metric("Hit rate", f"{done['hit'].mean():.0%}", f"expected {done['prob'].mean():.0%}")
        c3.metric("ROI (1u flat)", f"{done['profit'].mean():+.1%}")
        c4.metric("Brier score", f"{brier:.3f}", help="Lower = more accurate. 0.25 = coin flip.")
        if "verdict" in done and done["verdict"].notna().any():
            byv = done[done["verdict"].notna()].groupby("verdict").agg(
                picks=("hit", "size"), hit_rate=("hit", "mean"), roi=("profit", "mean"))
            st.caption("By highlight")
            st.dataframe(byv.style.format({"hit_rate": "{:.0%}", "roi": "{:+.1%}"}), width="stretch")

        clv = cached_clv(done.head(400).to_dict("records"))
        if clv and clv.get("n"):
            c1, c2, c3 = st.columns(3)
            c1.metric("Beat the closing price (model picks)", f"{clv['avg']:+.1f} pts",
                      help="Closing-line value: fair chance at the close (last pull within "
                           "90m of start) minus the chance implied by the price the app saw. "
                           "Positive over many picks = the app finds prices before they move.")
            c2.metric("Beat the close", f"{clv['beat']:.0%}")
            cov = f" ({clv['coverage']:.0%} of {clv['eligible']})" if clv.get("coverage") is not None else ""
            c3.metric("Picks with a closing price", f"{clv['n']}{cov}")
        elif clv:
            st.caption(f"No qualifying closing prices yet (0 of {clv.get('eligible', 0)} eligible; "
                       "a close must be within 90m of start).")
        kclv = core.kalshi_clv(done.to_dict("records")) if "event_id" in done.columns else None
        if kclv and kclv.get("n"):
            cov = f", {kclv['coverage']:.0%} coverage" if kclv.get("coverage") is not None else ""
            st.caption(f"Kalshi closing-line value: {kclv['avg']:+.1f}¢ on average "
                       f"({kclv['beat']:.0%} beat the closing ask, {kclv['n']} picks{cov}).")

        try:
            aut = experience.autopsy(done.to_dict("records"))
            if aut["items"]:
                st.subheader("🔎 Post-game autopsy")
                st.caption("Why recent losses lost: " + " · ".join(
                    f"{k} ×{v}" for k, v in sorted(aut["counts"].items(), key=lambda x: -x[1])))
                for it in aut["items"][:8]:
                    st.caption(f"❌ **{it['label']}** — {it['cause']}: {it['why']}")
        except Exception:
            pass
        accuracy_check_panel()
        st.subheader("Are the %s honest? (calibration)")
        st.caption("Picks the app called 70% should hit about 70% of the time. "
                   "Each bar pair should be about equal.")
        done["bucket"] = pd.cut(done["prob"], [0, .4, .5, .55, .6, .65, .7, .75, .8, 1.0])
        cal = done.groupby("bucket", observed=True).agg(
            picks=("hit", "size"), predicted=("prob", "mean"), actual=("hit", "mean"))
        cal.index = cal.index.astype(str)
        st.markdown(ui_panels.calibration_svg(
            list(cal.index.astype(str)),
            [float(x) for x in cal["predicted"]],
            [float(x) for x in cal["actual"]]), unsafe_allow_html=True)
        st.bar_chart(cal[["predicted", "actual"]], stack=False)

        st.subheader("By market")
        bym = done.groupby("market").agg(picks=("hit", "size"), predicted=("prob", "mean"),
                                         actual=("hit", "mean"), roi=("profit", "mean"))
        st.dataframe(bym.style.format({"predicted": "{:.0%}", "actual": "{:.0%}", "roi": "{:+.1%}"}),
                     width="stretch")

        check_accuracy(data)

        st.subheader("Does it hold up on newer games? (walk-forward check)")
        try:
            # Whole-board outcomes, not just highlighted picks: scoring
            # PLAY/HIGH only would measure the selection, not calibration.
            vrows, vrep, _bt_cached = _cached_validation()
            if not vrows:
                vrep = validation.walk_forward(done.to_dict("records"))
            for line in validation.report_lines(vrep):
                st.caption(line)
            if vrep.get("folds"):
                st.dataframe(pd.DataFrame(vrep["folds"]), hide_index=True, width="stretch")
            if vrep.get("by_verdict"):
                st.caption("By verdict (whole board; BOARD = unhighlighted outcomes)")
                st.dataframe(pd.DataFrame(
                    [{"verdict": k, "n": v["n"], "predicted": v.get("predicted"),
                      "actual": v.get("actual"),
                      "actual_ci95": (f"{v['actual_ci95'][0]:.0%}-{v['actual_ci95'][1]:.0%}"
                                      if v.get("actual_ci95") else None),
                      "ece": v.get("ece"), "brier": v.get("brier"),
                      "log_loss": v.get("log_loss")}
                     for k, v in vrep["by_verdict"].items()]),
                    hide_index=True, width="stretch")
            if vrep.get("by_price_bucket"):
                st.caption("By price bucket")
                st.dataframe(pd.DataFrame(
                    [{"bucket": k, **{kk: vv for kk, vv in v.items() if kk != "reliability"}}
                     for k, v in vrep["by_price_bucket"].items()]),
                    hide_index=True, width="stretch")
        except Exception as e:
            st.caption(f"Validation unavailable: {e}")
        try:
            import backtest as backtest_mod
            import model as model_mod
            import sim_cal as sim_cal_mod
            for line in sim_cal_mod.report_lines(
                    sim_cal_mod.load_from_setting(core.setting)):
                st.caption(line)
            bt = _bt_cached if vrows else backtest_mod.run(
                done.to_dict("records"), base_weights=model_mod.BASE_W, gate_ev=2.5)
            for line in backtest_mod.report_lines(bt):
                st.caption(line)
        except Exception as e:
            st.caption(f"Backtest unavailable: {e}")

        st.subheader("🧠 What the app has learned")
        import time as _t
        if _t.time() - st.session_state.get("_learn_at", 0) > 3600:
            st.session_state["_learn_n"] = core.learn()
            st.session_state["_learn_at"] = _t.time()
        n = st.session_state.get("_learn_n", 0)
        st.markdown(learned_card_html(core.learn_summary()), unsafe_allow_html=True)
        st.caption(core.learn_mod.blend_line())
        wf = core.learn_mod.LAST_WF
        if n < 150:
            st.caption(f"{n} graded picks so far. Book weights wait for 150. "
                       f"Probabilities are calibrated per sport and market as soon as a bucket has results, "
                       f"shrunk toward the market while the sample is small. "
                       f"Check weights: {wf.get('reason') or 'not run'}.")
        else:
            if core.LEARNED_WEIGHT:
                st.caption("Book weights from their accuracy on your graded picks (1.0 = unchanged):")
                st.dataframe(pd.DataFrame([{"book": b, "weight": round(w, 2)} for b, w in
                                           sorted(core.LEARNED_WEIGHT.items(), key=lambda x: -x[1])]),
                             hide_index=True, width="stretch")
    else:
        st.info("No graded picks yet - check back after games finish.")

    st.subheader("Needs a manual grade")
    past = df[df["result"].isna() & (pd.to_datetime(df["commence_time"], utc=True)
                                     < pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=4))]
    if past.empty:
        st.caption("Nothing waiting.")
        return
    st.caption("Auto-grading couldn't settle these (e.g. Total Bases, or a name mismatch).")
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
    return f'<div class="od">model <b style="color:{"#2BD47D" if good else "#FF5A5F"}">{m["prob"]:.0f}%</b></div>'


CHECK_WHY = {
    "proj": "Projects tonight's number from his last 20 games, counting recent games more, then works out "
            "the chance of clearing the line.",
    "env": "Uses tonight's betting lines (team total and spread) to estimate how much scoring the game should "
           "have, then scales his usual share of it.",
    "blowout": "If the spread is big, starters can sit late in a blowout and lose minutes. This lowers the "
               "projection for that risk.",
    "rest": "Back-to-backs, short rest and long travel tend to lower output. This adjusts for his schedule.",
    "return": "Players coming back from missing games often play fewer minutes or start slow. This adjusts for that.",
    "mateback": "A teammate coming back can take away shots, touches or minutes. This adjusts for that.",
    "luck": "Checks if he's been shooting unusually hot or cold lately. Streaks like that tend to even out.",
    "nhlrole": "His recent ice time and power-play role compared with usual. More ice time = more chances.",
    "targets": "His share of the team's targets or touches lately. A bigger share means more chances.",
    "defout": "Key defenders on the other team are out, which usually makes it easier for him.",
    "defense": "How tonight's opponent does against his position compared with the league average.",
    "volume": "Projects his attempts (shots, targets, carries) and how efficient he is with them.",
    "margin": "Team rating model: each team's scoring margin this season (recent games count more), adjusted for "
              "home court and schedule strength, plus rest and key players out. The projected margin is compared "
              "with the line on a normal curve.",
    "total": "Team rating model: each side's recent points scored and allowed give a projected total, compared "
             "with the line on a normal curve.",
}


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


def model_table(m, who=None):
    """The stats model's checks, PropEdge-style."""
    if not m:
        return ""
    scored = [c for c in m["checks"] if c["prob"] is not None and not c.get("trial")]
    rows = '<div class="gz">' + "".join(
        tap_gauge(ring(c["prob"] * 100, size=86), c["label"], check_why(c, m, who))
        for c in scored) + "</div>"
    rows += "".join(f'<div class="mc2"><b>{c["label"]}</b> {c["detail"]}</div>' for c in m["checks"])
    notes = "".join(f"<li>{n}</li>" for n in m.get("notes", []))
    return (f'<details class="bks"><summary>Stats model breakdown ({m["prob"]:.0f}%, {len(m["checks"])} checks)</summary>'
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
        st.markdown(f"Since **{acc['since']}** ({aft['nights']} night{'s' if aft['nights'] != 1 else ''}, "
                    f"{aft['bets']:,} bets): the app is "
                    f"**{word}** the books, {aft['app']:.4f} vs {aft['books']:.4f}."
                    + (f" Before that it scored {bef['app']:.4f} vs {bef['books']:.4f}." if bef else ""))
    elif acc.get("since"):
        st.caption(f"No graded nights since the {acc['since']} change yet. They show here after "
                   "the morning grading run.")
    mark = {"app": "✅ App", "books": "📚 Books", "tie": "➖ Tie"}
    st.dataframe(pd.DataFrame([{
        "Night": n["night"], "Bets": n["bets"], "Games": n["games"],
        "App": f"{n['app']:.4f}", "Books": f"{n['books']:.4f}", "Closer": mark[n["winner"]]}
        for n in acc["nights"]]), width="stretch", hide_index=True)


def side_cell(r):
    if not r:
        return '<div class="sd"><div class="od">—</div></div>'
    cls = {"PLAY": " play", "HIGH": " hi"}.get(r.get("verdict"), "")
    lab, col = VERDICT[r.get("verdict", "NO")]
    tag = f'<div class="tg" style="color:{col}">{lab if r.get("verdict") != "NO" else ""}</div>'
    icons = "".join(GATE_ICON[r["gates"][g][0]] for g in GATES) if r.get("gates") else ""
    b = ui_panels.books_pct(r)
    bks = f'<div class="od bkp">books {b:.0f}%</div>' if b is not None else ""
    return H(f"""<div class="sd{cls}"><div class="pc" style="color:{level_color(r['prob'])}">{r['prob']:.0f}%</div>{bks}
    <div class="od">{side_label(r)} · <b>{ui_panels.price_vs(r)}</b></div><div class="od">{'Kalshi' if ui_panels.kalshi_quote(r) else r['book']}</div>
    <div class="od">{dots_html(r.get('l10_marks'))}</div>{model_tag(r)}<div class="od gi">{icons}</div>{tag}</div>""")


def side_detail(r):
    if not r:
        return ""
    f = r.get("form") or {}
    extra = f" · season {f['season'][1]}/{f['season'][2]}" if f.get("season") and f["season"][2] else ""
    xl = "".join(f'<div class="xl">{x}</div>' for x in extra_lines(r))
    return H(f"""<div class="gw" style="margin-top:6px"><b>{r['pick']} —
    app {r['prob']:.0f}%{f" · books {ui_panels.books_pct(r):.0f}%" if ui_panels.books_pct(r) is not None else ""} · {r['ev']:+.1f}% EV at {ui_panels.price_vs(r)}</b>{extra}</div>{xl}{gates_html(r)}{model_table(r.get('model'), (r.get('selection', ''), r.get('market', '')))}""")


def market_rows(rows):
    """Each market: the line most books hang (over + under paired), plus every other line."""
    by = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        key = abs(r["point"]) if (core.base_market(r["market"]) == "Spread" and r["point"] is not None) else r["point"]
        mk_ = (f"{r['selection'].split()[-1]} {r['market']}" if core.base_market(r["market"]) == "Team Total" else r["market"])
        by[mk_][key][r["side"]] = r
    out = []
    for mk, lines in by.items():
        main = [kv for kv in lines.items() if not any(x.get("alt") for x in kv[1].values())] or list(lines.items())
        key, sides = max(main, key=lambda kv: sum(x["books"] for x in kv[1].values()))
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
                   for k, s in sorted(alts.items(), key=lambda kv: kv[0] or 0))
    return f'<details class="bks"><summary>Other lines ({len(alts)})</summary>{body}</details>'


def market_block(mk, line, sides, alts=None, team_names=None):
    if team_names:  # moneyline / spread: one column per team
        a, b = (next((s for k, s in sides.items() if tkey(k) == tkey(t)), None) for t in team_names)
    else:
        a, b = sides.get("Over") or sides.get("Yes"), sides.get("Under") or sides.get("No")
    lab = f"<b>{mk.replace('+', '+&#8203;')}</b>" + (f"<br>{fmt_line(line, mk)}" if line is not None and not mk.endswith("Spread") else "")
    return H(f"""<details class="pm"><summary><div class="mk">{lab}</div>{side_cell(a)}{side_cell(b)}</summary>
    <div class="pmb">{side_detail(a)}{side_detail(b)}{alt_table(mk, alts)}</div></details>""")


def best_verdict(rs):
    order = {"PLAY": 0, "HIGH": 1, "PENDING": 2, "NO": 3, "OUT": 4}
    return min((order.get(r.get("verdict"), 3) for r in rs), default=3)


def player_html(name, rs, open_):
    r0 = rs[0]
    _cards = core.combine_cards(rs)
    flags = sum(r.get("verdict") in ("PLAY", "HIGH") for r in _cards)
    plays = sum(r.get("verdict") == "PLAY" for r in _cards)
    pend_n = sum(r.get("verdict") == "PENDING" for r in _cards)
    pend = bool(pend_n)
    top = max(rs, key=lambda r: (r.get("verdict") in ("PLAY", "HIGH"), r["prob"]))
    chips = (f'<span class="ch c-play">✅ {plays}</span>' if plays else "") + \
            (f'<span class="ch c-hi">🔥 {flags - plays}</span>' if flags - plays else "") + \
            (f'<span class="ch c-pend">⏳ {pend_n}</span>' if pend else "")
    body = "".join(market_block(mk, line, sides, alts) for mk, line, sides, alts in market_rows(rs))
    return H(f"""<details class="pl"{" open" if open_ else ""}><summary>
      {img(r0.get('head'), 'hs')}<div class="pn"><b class="{fit(name, 16, 21)}">{name}</b><div>{img(r0.get('logo'), 'lg')}{r0.get('team', '')}
      · best: {top['market']} {top['side']} <span style="color:{level_color(top['prob'])}">{top['prob']:.0f}%</span></div></div>
      <div class="chs">{chips}</div></summary><div class="plb">{body}</div></details>""")


def game_header(gv, score=None):
    g, c = gv["game"], gv["ctx"].get(gv["id"], {})
    when = local_time(g["commence_time"])
    logo = lambda t: img((c.get("logo") or {}).get(tkey(t), ""), "tlogo")
    col = lambda t: (c.get("color") or {}).get(tkey(t), "334155")
    src = "auto-pull" if gv.get("credits") is None else "live"
    return H(f"""<div class="gh" style="background:linear-gradient(110deg, #{col(g['away_team'])}55, #131a26 45%, #131a26 55%, #{col(g['home_team'])}55)">
      <div class="ghm"><div class="tm">{logo(g['away_team'])}<span class="{fit(g['away_team'], 16, 21)}">{g['away_team']}</span></div><div class="at">@</div>
      <div class="tm">{logo(g['home_team'])}<span class="{fit(g['home_team'], 16, 21)}">{g['home_team']}</span></div></div>
      {score_strip_html(score)}
      <div>{c.get('listed') or when} · odds from {local_time(gv['pulled'])} ({src})</div>
      <div>{" · ".join(describe(c))}</div></div>""")


VIEW_OPTS = ["All", "🔥 + ✅", "✅ only"]


def openers_button(gv, min_prob):
    cfg = st.session_state.get("pull_cfg", {})
    markets, sharp, exchanges = cfg.get("markets", []), cfg.get("sharp", True), cfg.get("exchanges", False)
    if gv.get("openers"):
        st.caption(f"📜 Opening lines loaded (from {local_time(gv['openers'])}). Movement is measured from them.")
        return
    cost = core.opening_cost(markets, sharp, exchanges)
    if st.button(f"📜 Add opening lines (up to ~{cost} credits)", width="stretch", key=f"open_{gv['id']}",
                 help="Uses historical odds to see where every line opened, so line movement and "
                      "reverse-line-movement flags work right away."):
        with st.spinner("Pulling the opening market from historical odds…"):
            try:
                res = core.opening_lines(gv["sport"], gv["game"], markets, sharp, exchanges)
            except requests.HTTPError as e:
                st.error(f"Historical odds error: {e}. Your plan may not include historical data.")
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
    rows = gv["rows"]
    for r in rows:
        r["verdict"] = ui_panels.effective_verdict(r)
        if r.get("conviction") is not None:
            r["lean"] = core.lean_word(int(r["conviction"]), r["verdict"])
    # Card lists and counts use combined cards (one per bet, headline =
    # most likely to hit); Every player / Game lines below keep the full
    # alt-line ladders from the ungrouped rows.
    cards = core.combine_cards(rows)
    st.markdown(ui_panels.hero_html(cards, gv.get("game", {}).get("home_team") and
                                 f"{gv['game'].get('away_team', '')} @ {gv['game'].get('home_team', '')}"
                                 or "Tonight's plays"), unsafe_allow_html=True)
    st.markdown(game_header(gv, score=scores_for_games(
        gv.get("sport"), [{**gv["game"], "id": gv["id"]}]).get(gv["id"])),
        unsafe_allow_html=True)
    openers_button(gv, min_prob)
    count = lambda v: sum(r.get("verdict") == v for r in cards)
    tiles = [("Bets priced", len(cards), ""), ("✅ Pass every check", count("PLAY"), "#4ade80"),
             (f"🔥 {min_prob}%+ to hit", count("HIGH"), "#fbbf24"),
             ("⏳ Pending news", count("PENDING"), "#c4b5fd")]
    st.markdown(H('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="tl">{a}</div><div class="tv" style="color:{col or "#f8fafc"}">{b}</div></div>'
        for a, b, col in tiles) + "</div>"), unsafe_allow_html=True)
    if gv.get("sport") in ("NCAAB", "NCAAF") and not any(r.get("model") for r in rows):
        st.caption("🎓 College games have no stats model yet, so these chances match the books. "
                   "The schedule pulls a college game only when it's on your watchlist.")
    if not rows:
        st.markdown(ui_panels.empty_html(
            "No prices yet",
            "Books have not posted this game. Props usually show up the morning of."),
            unsafe_allow_html=True)
        return

    view = st.segmented_control("Show", VIEW_OPTS, default="All", key="view", label_visibility="collapsed")
    present = [m for m in MARKET_NAMES.values() if any(r["market"] == m for r in rows)]
    picked = st.pills("Markets", present, selection_mode="multi", key=f"pills_{gv['id']}",
                      label_visibility="collapsed")
    search = st.text_input("Find a player", placeholder="🔎 Find a player", label_visibility="collapsed")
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
    st.caption("✅ PLAY = every check passed. A failed check is not a play. "
               f"🔥 HIGH % = {min_prob}%+ to hit and clears the matchup and situation checks, but the "
               "price is short of +2.5% EV.")
    if hl:
        show(hl, "gate", "g")
    else:
        st.markdown(ui_panels.empty_html(
            "No plays in the highlights",
            "Nothing cleared every check. That is a result, not a miss. The prices below show what it would take."),
            unsafe_allow_html=True)
    missed = [r for r in cards if r.get("verdict") == "NO" and keep(r)]
    if missed:
        st.subheader("Didn't clear a check")
        st.caption("One of the checks failed, so this is not a play.")
        show(missed, "gate", "no", limit=4, compact=True)
    with st.expander("ℹ️ What the gates and numbers mean"):
        st.markdown(GATE_LEGEND + LEGEND)

    st.subheader("Every player")
    st.caption("Big % = the app's chance to hit; books % = the books' own no-vig chance. "
               "Dots = last 10 games (green = would have hit). "
               "Icons = the 5 gates. Tap a player, then a line, for the reasons.")
    players = defaultdict(list)
    for r in rows:
        if r["market"] not in TEAM_MARKETS and keep(r):
            players[r["selection"]].append(r)
    if view != "All":
        players = {k: [r for r in rows if r["selection"] == k and r["market"] not in TEAM_MARKETS
                       and (not picked or r["market"] in picked)] for k in players}
    items = sorted(players.items(), key=lambda kv: (
        not quickadd.is_favorite({"selection": kv[0]}, _favs),
        best_verdict(kv[1]), -max(r["prob"] for r in kv[1])))
    items = [kv for kv in items if not search or search.lower() in kv[0].lower()]
    if items:
        st.markdown("".join(player_html(("📌 " if quickadd.is_favorite(
            {"selection": n}, _favs) else "") + n, rs,
            i < 2 and best_verdict(rs) <= 1) for i, (n, rs) in enumerate(items)),
            unsafe_allow_html=True)
    else:
        st.caption("No players match." if (search or picked or view != "All") else "No player props posted yet.")

    team_rows = [r for r in rows if r["market"] in TEAM_MARKETS and keep(r)]
    if team_rows:
        st.subheader("Game lines")
        teams = (gv["game"]["away_team"], gv["game"]["home_team"])
        order = lambda t: (t[0].startswith(("1H", "1Q", "1P")), t[0].endswith("Team Total"), t[0])
        st.markdown("".join(market_block(mk, line, sides, alts, teams if core.base_market(mk) in ("Moneyline", "Spread") else None)
                            for mk, line, sides, alts in sorted(market_rows(team_rows), key=order)),
                    unsafe_allow_html=True)

    inj = [i for i in gv["inj"] if status_kind(i["status"]) != "ok"]
    if inj:
        with st.expander(f"🩹 Injury report ({len(inj)})"):
            st.dataframe(inj, hide_index=True, width="stretch")


@st.cache_data(ttl=90, show_spinner=False)
def _boards_fetch(sport):
    # strict: a failed read raises instead of returning {}, so the
    # wrapper below can tell "database unreachable" from "no boards
    # pulled yet" (the old code showed the second for both).
    return load_boards(sport, strict=True)


def boards_cached(sport):
    """Saved boards, with last-board resilience: if the database read
    fails, serve the last boards this session loaded (Tonight labels
    them) instead of an empty slate that reads as "not pulled yet".
    Session-memoized 90s (same TTL as the fetch cache): Tonight,
    best-bets, Sim and Parlay each asked for the boards on one rerun,
    and every cache_data return was a pickle copy of every row."""
    def fetch():
        fb = st.session_state.setdefault("board_fallback",
                                         appearance.BoardFallback())
        boards, _offline = fb.get(sport, lambda: _boards_fetch(sport))
        return boards
    return _session_memo(("boards", sport), 90, fetch)


def _boards_clear():
    _memo_clear("boards")
    _boards_fetch.clear()


boards_cached.clear = _boards_clear


def boards_offline(sport):
    fb = st.session_state.get("board_fallback")
    return bool(fb and fb.offline(sport))


@st.cache_data(ttl=1800, show_spinner=False)
def team_look(sport, games):
    """{team key: (logo, record, abbreviation)} from ESPN's scoreboard for these games' dates."""
    espn = SPORTS[sport][1]
    out = {}
    for day in sorted({ts(g["commence_time"]).astimezone(LOCAL_TZ).strftime("%Y%m%d") for g in games}):
        for e in core.espn_day(espn, day):
            for c in (e.get("competitions") or [{}])[0].get("competitors", []):
                t = c.get("team", {})
                out[tkey(t.get("displayName", ""))] = (t.get("logo", ""), (c.get("records") or [{}])[0].get("summary", ""),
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
    st.session_state.game = {**g, "sport": sport}
    st.session_state.pop("gv", None)


def close_game():
    st.session_state.pop("game", None)
    st.session_state.pop("gv", None)


def credits_per_game(markets, sharp, exchanges, alts):
    regions = 1 + int(sharp) + int(exchanges)
    n = 3 + len(with_alts(markets) if alts else markets)
    if st.session_state.get("team_props", True):
        n += len(core.TEAM_PROPS.get(st.session_state.get("sport", ""), []))
    return n * regions


def refresh_tonight_board(sport, due, markets, sharp, exchanges, stale_min, min_prob, alts):
    """🔄 Refresh tonight's board: re-pull only the stale games (moved
    markets only, via core.refresh_game) under the same credit floor and
    budget as auto-pull, then drop the board caches so PLAY checks
    re-evaluate on fresh prices. Returns a plain result line; failures
    degrade to that line, never crash Tonight. AUTO_FLOOR is defined with
    auto_pull below and resolved at call time."""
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
    done, failed, last_left, err = 0, 0, left, ""
    bar = st.progress(0.0, "Refreshing tonight's board…")
    for i, g in enumerate(due):
        bar.progress(i / len(due), f"Refreshing {g['away_team']} @ {g['home_team']}")
        try:
            core.get.clear()  # never stamp cached quotes as fresh
            gv = core.refresh_game(sport, g, markets, sharp, exchanges, stale_min,
                                   min_prob, alts=alts,
                                   team_props=st.session_state.get("team_props", True))
            done += 1
            c = core.parse_credits(gv.get("credits"))
            if c is not None:
                last_left = c
            if last_left < AUTO_FLOOR:
                limited = limited or f"stopped early at {last_left:,} credits"
                break
        except requests.HTTPError as e:
            failed += 1
            err = f"Odds API error: {e}"
            break
        except Exception as e:
            failed += 1
            core.log_fail(f"{sport} board refresh", e)
            err = f"{type(e).__name__}: {e}"
    bar.progress(1.0)
    boards_cached.clear()
    odds_key_status.clear()
    core.list_events.clear()
    st.session_state.pop("gv", None)
    # Manual refresh just did auto-pull's job; don't let it re-check (and
    # re-spend) on the rerun this triggers.
    st.session_state.setdefault("auto_at", {})[sport] = datetime.now(timezone.utc)
    parts = [f"Refreshed {done} of {total_due} stale game{'s' if total_due != 1 else ''}"]
    if failed:
        parts.append(f"{failed} failed" + (f" ({err})" if err else ""))
    if limited:
        parts.append(limited)
    parts.append(f"{last_left:,} credits left")
    if done:
        parts.append("PLAY checks re-ran on fresh prices")
    return " · ".join(parts) + "."


def best_tonight(sport, games, boards, min_prob, markets, sharp, exchanges, alts, stale_min):
    st.subheader("Tonight's best bets")
    scope = st.segmented_control("Scope", [f"{SPORT_LABEL.get(sport, sport)} only", "⭐ Every sport"],
                                 default=f"{SPORT_LABEL.get(sport, sport)} only", key="best_scope",
                                 label_visibility="collapsed")
    have = {g["id"]: boards[g["id"]] for g in games if g["id"] in boards}  # rejudged by tonight_tab
    missing = [g for g in games if g["id"] not in have]
    rows = [r for gv in have.values() for r in gv["rows"]]
    pool, pool_games = rows, games
    if scope and scope.startswith("⭐"):
        _now = datetime.now(timezone.utc)
        cutoff = _now + timedelta(hours=30)
        _boards = [gv for sp in SPORTS for gv in boards_cached(sp).values()
                   if _now < ts(gv["game"]["commence_time"]) < cutoff]
        pool = [r for gv in _boards for r in rejudge(gv, min_prob)["rows"]]
        # Next-game/exposure card must describe the same every-sport pool
        # as the picks below it, not just this sport's slate.
        pool_games = [gv["game"] for gv in _boards]
    pool = core.combine_cards(pool)
    best = core.rank_best(pool)
    _ten_detail = tonight_10s(pool, pool_games)
    books_seen = sorted({b.get("book") for r in pool for b in (r.get("book_lines") or [])
                         if b.get("book")})
    if have:
        # Oldest board behind the picks, not newest: one fresh game must
        # not make a slate of stale boards read "board 4 min old".
        age = max((board_age_min(gv) or 0) for gv in have.values())
        ok_, left_, _, _ = odds_key_status(core.odds_key())
        left_n = core.parse_credits(left_)
        credits = f" · {left_n:,} credits" if left_n is not None else ""
        mins_to_start = min((ts(g["commence_time"]) - datetime.now(timezone.utc)).total_seconds() / 60
                            for g in games) if games else None
        far = mins_to_start is not None and mins_to_start > 180
        st.caption(f"Oldest board {age_words(age)} old{credits}."
                   + (" Saved board only — it refreshes closer to game time." if far else ""))
        if age is not None and age > 60 and not far:
            st.warning("⏳ Board is over an hour old — prices are too old for PLAY checks. "
                       "Tap 🔄 Refresh tonight's board below.")
        due = core.refresh_due_games(games, have)
        est = credits_per_game(markets, sharp, exchanges, alts) * len(due)
        label = (f"🔄 Refresh tonight's board ({len(due)} stale "
                 f"game{'s' if len(due) != 1 else ''} · up to ~{est} credits)"
                 if due else
                 "🔄 Refresh tonight's board (already fresh — reload saved boards)")
        def _refresh_btn():
            if st.button(label, width="stretch", key=f"refresh_tonight_{sport}",
                         type="primary" if age is not None and age > 60 and not far else "secondary"):
                st.session_state["refresh_msg"] = (sport, refresh_tonight_board(
                    sport, due, markets, sharp, exchanges, stale_min, min_prob, alts))
                st.rerun()
        if age is not None and age > 60 and not far:
            _refresh_btn()  # stale: refreshing is the next action, keep visible
        else:
            # Fresh board: refresh is housekeeping, not something between
            # Justin and the first pick.
            with st.expander("🔄 Board is fresh — refresh options", expanded=False):
                _refresh_btn()
        rm = st.session_state.pop("refresh_msg", None)
        if rm and rm[0] == sport:
            st.caption("🔄 " + rm[1])
    if best:
        n_legs = int(ui_prefs().get("parlay_legs") or 4)
        c1, c2, c3 = st.columns([3, 3, 2], vertical_alignment="bottom")
        if c1.button(f"🎰 Best {n_legs} PLAYs → parlay", width="stretch", type="primary"):
            chosen, label = auto_parlay(pool, n_legs, "ev")
            st.toast(f"Built {len(chosen)}-leg slip: {label}")
            _open_parlay()
            st.rerun()
        if c2.button(f"🛡️ Safest {n_legs} → parlay", width="stretch"):
            chosen, label = auto_parlay(pool, n_legs, "prob")
            st.toast(f"Built {len(chosen)}-leg slip: {label}")
            _open_parlay()
            st.rerun()
        picked_n = c3.selectbox("Parlay legs", [2, 3, 4, 5, 6],
                                index=[2, 3, 4, 5, 6].index(n_legs)
                                if n_legs in (2, 3, 4, 5, 6) else 2,
                                format_func=lambda n: f"{n} legs",
                                key="parlay_legs_pick")
        if picked_n != n_legs:
            save_ui_prefs(parlay_legs=picked_n)
            st.rerun()
    if best:
        show(best, "gate", "b", limit=6, compact=True)
        st.caption("Open the game for the full breakdown: charts, every book's price, every line.")
        if _ten_detail:
            with st.expander("⚡ Tonight in 10 seconds — safest, biggest edge", expanded=False):
                st.markdown(H(_ten_detail), unsafe_allow_html=True)
    elif have:
        far_only = games and min((ts(g["commence_time"]) - datetime.now(timezone.utc)).total_seconds() / 60
                                 for g in games) > 180
        st.markdown(ui_panels.empty_html(
            "Preview board" if far_only else "Nothing passes yet",
            "PLAY checks run closer to game time when prices refresh." if far_only else
            "Nothing passes the checks in tonight's pulled games yet — no forced picks."),
            unsafe_allow_html=True)
    if books_seen:
        # Below the cards, collapsed: picking your book is a once-ever
        # setting, not something between Justin and the first pick. The
        # cards above already use the saved book for line-shop warnings;
        # changing it reruns and repaints them.
        cur = ui_prefs().get("your_book")
        label = f"🏦 Your book: {cur} (line-shop warnings)" if cur else \
            "🏦 Your book (for line-shop warnings)"
        with st.expander(label, expanded=False):
            opts = ["(pick your book)"] + books_seen
            picked_book = st.selectbox("Your book (for line-shop warnings)", opts,
                                       index=opts.index(cur) if cur in opts else 0,
                                       key="your_book_pick")
            if picked_book != "(pick your book)" and picked_book != cur:
                save_ui_prefs(your_book=picked_book)
                st.rerun()
    if missing:
        cost = credits_per_game(markets, sharp, exchanges, alts) * len(missing)
        if st.button(f"⚡ Pull {len(missing)} game{'s' if len(missing) > 1 else ''} without a board (~{cost} credits)",
                     width="stretch", type="primary" if not have else "secondary"):
            bar = st.progress(0.0, "Pulling…")
            for i, g in enumerate(missing):
                bar.progress((i + 1) / len(missing), f"{g['away_team']} @ {g['home_team']}")
                try:
                    load_game(sport, g, markets, sharp, exchanges, stale_min, min_prob, alts=alts,
                              team_props=st.session_state.get("team_props", True))
                except requests.HTTPError as e:
                    st.error(f"Odds API error: {e}")
                    break
            boards_cached.clear()
            st.rerun()
    return rows


@st.cache_data(ttl=600, show_spinner=False)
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
    for v, lab, col in (("PLAY", "✅ PLAY", "#2BD47D"), ("HIGH", "🔥 HIGH %", "#FFB020")):
        rs = [p for p in done if p.get("verdict") == v]
        if len(rs) < 3:
            continue
        w = sum(p["result"] == "win" for p in rs)
        roi = sum((decimal(p["price"]) - 1) if p["result"] == "win" else -1 for p in rs) / len(rs)
        cells.append(f'<div class="vr"><span>{lab}</span><b style="color:{col}">{w}-{len(rs) - w}</b>'
                     f'<em>{roi:+.0%} ROI</em></div>')
    if not cells:
        return ""
    return H(f'<div class="rstrip"><div class="rt">Last 30 days</div>{"".join(cells)}</div>')


def age_words(m):
    m = max(0, int(m))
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
    return (bankroll.normalize(cached_tickets(), "ticket")
            + bankroll.normalize(cached_bets(), "bet"))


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
    cols = st.columns(4)
    cols[0].metric("💰 Bankroll" + ("" if bankroll_saved() else " (default)"),
                   f"${cfg['bankroll']:,.0f}", f"1u = ${cfg['unit_dollars']:g}")
    if default_note:
        st.caption("Bankroll/unit are defaults — set yours below / in ⚙️ Settings.")
    cols[1].metric("Open exposure", f"${exp['total']:,.0f}",
                   f"{exp['count']} open · {100 * exp['total'] / cfg['bankroll']:.0f}% of bankroll")
    cols[2].metric("Max bet", f"${cfg['bankroll'] * cfg['max_bet_pct'] / 100:,.0f}",
                   f"{cfg['max_bet_pct']:g}% cap")
    cols[3].metric("Day cap left",
                   f"${max(0.0, cfg['bankroll'] * cfg['max_day_pct'] / 100 - exp['total']):,.0f}",
                   f"{cfg['max_day_pct']:g}% cap")
    for w in bankroll.overlap_warnings(items, cfg)[:8]:
        st.caption(w)
    if exp["total"]:
        for title, rows in (("By game", exp["by_game"]), ("By player", exp["by_player"]),
                            ("By market", exp["by_market"])):
            if rows:
                st.caption(title + ": " + " · ".join(
                    f"{r['name']} ${r['dollars']:,.0f}" for r in rows[:6]))
def bankroll_record_section():
    """Bankroll curve + drawdown/ROI from graded tickets and bets."""
    if not SB_ON:
        return
    cfg = bankroll_cfg()
    graded = [t for t in cached_tickets() if t.get("result")] + \
             [b for b in cached_bets() if b.get("result")]
    curve = bankroll.bankroll_curve(graded, cfg)
    st.subheader("💰 Bankroll")
    bankroll_panel()
    if not curve["n"]:
        st.caption("Set your bankroll in ⚙️ Settings. The curve starts once tickets/bets "
                   "with a stake are graded.")
        return
    cols = st.columns(4)
    cols[0].metric("Bankroll now", f"${curve['current']:,.0f}",
                   f"{curve['profit']:+,.0f} from ${curve['start']:,.0f} start")
    cols[1].metric("ROI on stakes", f"{curve['roi']:+.1%}" if curve["roi"] is not None else "—",
                   f"${curve['staked']:,.0f} staked · {curve['n']} graded")
    cols[2].metric("Max drawdown", f"${curve['max_drawdown']:,.0f}",
                   f"{curve['max_drawdown_pct']:.1f}% from peak")
    cols[3].metric("Open exposure",
                   f"${bankroll.exposure(open_exposure_items())['total']:,.0f}")
    st.markdown(profit_chart_html([(lab, val - curve["start"])
                                    for lab, val in curve["points"][1:]]),
                unsafe_allow_html=True)
    st.caption("Curve = starting bankroll (⚙️ Settings) + graded ticket/bet profit. "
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
            entries = cached_watchlist()
        except Exception as e:
            st.caption(plain_db_error(e))
            return
        rows = (gv or {}).get("rows") or []
        if rows:
            event_id = (gv or {}).get("id") or rows[0].get("event_id") or "game"
            # Star the combined card's headline option, not one line of
            # the same prop per book/line. Hit checks below still scan
            # every row, so an entry watched at a non-headline line
            # still matches its exact line.
            cards = core.combine_cards(rows)
            labels = [f"{r['player/team']} {r['pick']} ({r['market']}) {r['best odds']}"
                      for r in cards]
            # Widget keys carry the event/selection: a target typed for one
            # pick must never carry over to the next pick or game.
            pick_i = st.selectbox("Star a bet from this game", range(len(cards)),
                                  format_func=lambda i: labels[i],
                                  key=f"wl_pick_{event_id}")
            r = cards[pick_i]
            pick_key = f"{event_id}_{r.get('selection')}_{r.get('side')}_{r.get('point')}"
            c1, c2 = st.columns(2)
            label = c1.selectbox("Alert me when", ["Odds at least", "Kalshi cents at most"],
                                 key=f"wl_type_{pick_key}")
            ttype = "american" if label == "Odds at least" else "cents"
            kq = r.get("kalshi") or {}
            default = float(r["price"]) if ttype == "american" and r.get("price") is not None else \
                float(kq.get("ask_cents") or watchlist.implied_cents(r.get("price")) or 55)
            target = c2.number_input(label, value=default, step=1.0,
                                     key=f"wl_target_{pick_key}_{ttype}")
            if st.button("⭐ Add to watchlist", key=f"wl_add_{pick_key}"):
                try:
                    entry = watchlist.entry_from_row(r, target, ttype)
                    already = any(watchlist.entry_key(e) == watchlist.entry_key(entry)
                                  for e in entries)
                    watchlist.add_entry(core.sb, entry)
                    try:
                        watchlist.track_game(core.sb, r.get("sport"), gv["game"],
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
            if c2.button("Remove", key=f"wl_rm_{e['id']}"):
                try:
                    watchlist.remove_entry(core.sb, e["id"])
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
    if game_ids is not None:
        boards = {k: v for k, v in boards.items() if k in set(game_ids)}
    rows = [r for b in boards.values() for r in b.get("rows", [])]
    if not rows:
        if total_games:
            st.markdown(ui_panels.empty_html(
                "No games pulled yet",
                f"0 of {total_games} games pulled yet — pull below to see best bets."),
                unsafe_allow_html=True)
        return
    d = signals.digest_counts(core.combine_cards(rows))
    bits = [f"<span>✅ <b>{d['play']} PLAY</b></span>",
            f"<span>🔥 <b>{d['high']} HIGH %</b></span>"]
    if d["pending"]:
        bits.append(f"<span>⏳ {d['pending']} pending news</span>")
    if total_games:
        bits.append(f'<span class="ss-dim">{len(boards)} of {total_games} games pulled</span>')
    if d.get("steam"):
        bits.append(f"<span>💨 {d['steam']} prices moving fast</span>")
    if d.get("stale"):
        bits.append(f"<span>⚠️ {d['stale']} possible stale book — verify price</span>")
    st.markdown(H(f'<div class="status-strip">{"".join(bits)}</div>'),
                unsafe_allow_html=True)
    st.caption(experience.verdict_legend())
def tonight_tab(sport, markets, sharp, exchanges, stale_min, min_prob, alts):
    sel = st.session_state.get("game")
    if sel and sel["sport"] == sport:
        a, b = st.columns(2)
        a.button("← All games", on_click=close_game, width="stretch")
        refresh = b.button("🔄 Pull fresh odds", width="stretch")
        gv = st.session_state.get("gv")
        if gv and gv["id"] != sel["id"]:
            gv = None
        if not gv and not refresh:
            stored = boards_cached(sport).get(sel["id"])
            if stored and board_age_min(stored) <= core.reuse_min():
                gv = stored  # saved pull: costs no credits
        if refresh or not gv:
            if refresh:
                core.get.clear()
            _skel = skeleton("Pulling every book's odds, injuries, "
                             "game logs and matchups…")
            with st.spinner("Pulling every book's odds, injuries, game logs and matchups, then "
                            "running the 5 gates…"):
                try:
                    fn = core.refresh_game if refresh else load_game
                    gv = fn(sport, sel, markets, sharp, exchanges, stale_min, min_prob, alts=alts,
                            team_props=st.session_state.get("team_props", True))
                except requests.HTTPError as e:
                    _skel.empty()
                    st.error(f"Odds API error: {e}. Check your key or remaining credits.")
                    return []
            _skel.empty()
            boards_cached.clear()
            rf = gv.get("refresh")
            if rf and not rf["full"]:
                name = lambda k: MARKET_NAMES.get(k.removesuffix("_alternate"), k)
                if rf["changed"]:
                    st.toast(f"Re-pulled {len(rf['changed'])} market(s) that moved: "
                             + ", ".join(dict.fromkeys(name(k) for k in rf["changed"]))
                             + f". Kept {len(rf['kept'])} unchanged from your saved pull.")
                else:
                    st.toast("No prices moved since your last pull — used the saved odds (1 credit to check). "
                             "Injuries and stats were refreshed.")
        gv = st.session_state.gv = rejudge(gv, min_prob)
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
        game_view(gv, min_prob)
        watchlist_panel(gv)
        if gv.get("credits"):
            st.caption(f"API credits left: {gv['credits']}")
        return gv["rows"]

    offline_note = ""
    try:
        day, games = tonight_games(list_events(sport))
    except Exception as e:
        # Last-board resilience: the Odds API being unreachable must
        # not blank a slate we already pulled. Fall back to the saved
        # boards' games, clearly labeled; only error when there is
        # genuinely nothing saved to show.
        core.log_fail("odds api", e)
        saved = boards_cached(sport)
        games = sorted((gv["game"] for gv in saved.values()
                        if gv.get("game")),
                       key=lambda g: g["commence_time"])
        if not games:
            if isinstance(e, requests.HTTPError):
                st.error(f"Odds API error: {e}. Check your key.")
            else:
                st.error(f"Couldn't reach the Odds API just now "
                         f"({type(e).__name__}), and no saved board to "
                         "fall back on. Try again in a minute.")
            return []
        day = ts(games[0]["commence_time"]).astimezone(LOCAL_TZ).date()
        offline_note = ("📴 Couldn't reach the Odds API — showing your "
                        "last saved board. Prices may have moved; "
                        "pulls resume when it's back.")
    if not games:
        st.markdown(ui_panels.empty_html(
            f"No {sport} games up",
            "Nothing is on the board for this sport. Try another sport above, "
            "or check 🏁 Recap for last night's scores. The next slate usually "
            "posts the day before."),
            unsafe_allow_html=True)
        return []
    boards = boards_cached(sport)
    if offline_note:
        st.warning(offline_note)
    elif boards_offline(sport):
        st.warning("📴 Couldn't reach your saved boards — showing the "
                   "last ones loaded this session. Prices may have "
                   "moved since.")
    # Rejudge ONCE before digest/best/games so every count on screen
    # agrees (digest used to count raw stored PLAYs that freshness
    # rejudge then downgraded below it).
    for g in games:
        if g["id"] in boards:
            boards[g["id"]] = rejudge(boards[g["id"]], min_prob)
    tonight_digest(boards, total_games=len(games), game_ids=[g["id"] for g in games])
    rows = best_tonight(sport, games, boards, min_prob, markets, sharp, exchanges, alts, stale_min)
    today = datetime.now(LOCAL_TZ).date()
    st.subheader(("Tonight's games" if day == today else f"{day:%A, %b %-d}"))
    am = st.session_state.get("auto_msg")
    if am and am[0] == sport:
        st.caption("⚡ " + am[1])
    look = team_look(sport, [{"commence_time": g["commence_time"]} for g in games])
    scores = scores_for_games(sport, games)
    for g in games:
        b = boards.get(g["id"])
        if b:
            _cards = core.combine_cards(b["rows"])
            p = sum(signals.effective_verdict(r) == "PLAY" for r in _cards)
            h = sum(signals.effective_verdict(r) == "HIGH" for r in _cards)
            pend = sum(signals.effective_verdict(r) == "PENDING" for r in _cards)
            status = " ".join(x for x in (f"<b>✅ {p}</b>" if p else "", f"<em>🔥 {h}</em>" if h else "",
                                          f"⏳ {pend} pending" if pend else "") if x) \
                or "no plays yet"
        else:
            status = "not pulled yet"
        st.markdown(matchup_html(g, look, status, score=scores.get(g["id"])),
                    unsafe_allow_html=True)
        st.button("Open game", key=f"g_{g['id']}", on_click=open_game, args=(g, sport), width="stretch")
    bankroll_panel(compact=True)
    watchlist_panel()
    strip = record_strip()
    if strip:
        st.markdown(strip, unsafe_allow_html=True)
    return rows
def toggle_leg(k, r):
    legs = st.session_state.setdefault("parlay", {})
    if k in legs:
        del legs[k]
    else:
        # One leg per combined card: adding a different line of a prop
        # already on the slip replaces it instead of nesting both.
        for old in [x for x, leg in legs.items()
                    if core.card_key(leg) == core.card_key(r)]:
            del legs[old]
        legs[k] = r




def auto_parlay(rows, n, by):
    """Build a slip from PLAY legs first, HIGH only to fill, never NO/PENDING
    silently. Returns (chosen, tier_label)."""
    chosen, games = [], set()
    # Headline options only: Safest must not pick a deep alt line whose
    # card displays a different (most-likely main) line.
    pool = [r for r in core.combine_cards(rows)
            if not r.get("alerts") and (by == "prob" or (r.get("ev") or 0) > 0)
            and signals.effective_verdict(r) in ("PLAY", "HIGH")
            and not (r.get("sport") == "NHL" and r.get("market") == "Team Total")]
    for tier in ("PLAY", "HIGH"):
        for r in sorted([r for r in pool if signals.effective_verdict(r) == tier],
                        key=lambda r: r[by], reverse=True):
            if r["event_id"] in games or pk(r) in {pk(c) for c in chosen}:
                continue
            chosen.append(r)
            games.add(r["event_id"])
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




LEGEND = """
**The gauge** — the chance this pick wins. It's the *fair* probability: every sportsbook's odds
with their built-in cut removed, then averaged (sharp books like Pinnacle count extra). Source: The Odds API.

**Best odds** — the best price any sportsbook is offering at exactly this line, and which book.

**The bars**
- **Hit chance** — same number as the gauge.
- **Edge vs fair** — how much the best price pays above fair odds, compared against the *other* books.
  +5% means you'd win about $5 per $100 bet over the long run. Center of the bar = 0.
- **Book agreement** — how close the books are to each other. High = within 3 points, Medium = within 6, Low = further apart (less certain).
- **Market depth** — how many books price this bet. More books = more reliable fair odds.
- **Recent form** — how often this pick would have won in the last 10 games (ESPN box scores).
- **Line movement** — how the fair chance has moved since your first scan of this game. Center = no change.
- **Risk check** — full when nothing's flagged. Drops for injury (ESPN), bad weather (Open-Meteo),
  back-to-back games (ESPN schedule) or the market moving against the pick.

**The chart** — the real results of the last 10 games, oldest to newest. The dashed yellow line is the betting line;
green bars would have won, red would have lost.

**See every book's price** — each sportsbook's actual odds so you can check them against your sportsbook app.
"""




GATE_LEGEND = """
**The 5 gates** (✅ pass · ❌ fail · ⏳ waiting on news · ⚠️ caution · ➖ no data)
1. **Lineup** — player isn't questionable or out. Questionable = *NO BET – PENDING NEWS*. NHL goalies
   (and saves props) need a confirmed starter.
2. **Price** — at least **+2.5% EV** at the best sportsbook price, and the market isn't moving
   against it. When it fails, it tells you the odds you'd need (and the max Kalshi price after fees).
3. **Matchup** — last 10 games, home/away split and this season vs tonight's opponent all have to
   clear the break-even % of the price.
4. **Situation** — no back-to-back, no wind/rain/cold for outdoor games.
5. **Risk** — the devil's-advocate list (thin margin, small sample, books disagreeing, heavy juice,
   teammates out) and the bet size: ¼ Kelly, capped at 2 units.

"""




def _check_cards(cards, res, min_prob):
    """Run the checks on combined-card headline copies, then write the
    results back onto the board rows they came from, so the next rerun
    inherits the gates instead of re-checking the same cards."""
    todo = [r for r in cards if "gates" not in r]
    if not todo:
        return
    add_recent(todo, res["sport"], res["ctx"])
    apply_checks(todo, res["sport"], res["ctx"], res["inj"], min_prob)
    by_pk = {pk(r): r for r in res["rows"]}
    for r in todo:
        orig = by_pk.get(pk(r))
        if orig is not None:
            orig.update({k: v for k, v in r.items()
                         if k not in ("options", "best_value", "card_key")})


def scan_tab(sport, max_games, min_prob, min_ev, sharp, exchanges, stale_min, hide_flagged):
    st.caption("Scans several games at once and ranks the best value and most likely bets "
               "across all of them. Uses more API credits than opening one game.")
    st.caption("Games you've already pulled today are reused from your saved pulls (no credits); "
               "only games without one get pulled.")
    a_, b_ = st.columns(2)
    go = a_.button("🔍 Scan games", type="primary", width="stretch")
    force = b_.button("🔄 Re-pull all", width="stretch", help="Ignore saved pulls and spend credits on fresh odds")
    if go or force:
        _skel = skeleton("Scanning games — loading saved pulls, "
                         "pulling only what's missing…")
        with st.spinner("Loading saved pulls, pulling only what's missing…"):
            try:
                res = scan(sport, max_games, sharp, exchanges, stale_min, min_prob, force=force)
            except requests.HTTPError as e:
                _skel.empty()
                st.error(f"Odds API error: {e}. Check your key or remaining credits.")
                return []
            _skel.empty()
            boards_cached.clear()
            st.toast(f"{res['reused']} game(s) from saved pulls, {res['fresh']} pulled with credits")
            v, l = filtered(res["rows"], min_ev, min_prob, hide_flagged)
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
    if not res or res["sport"] != sport:
        return []
    games, ctx = res["games"], res["ctx"]
    if not games:
        st.warning("No upcoming games found.")
        return []

    value, likely = filtered(res["rows"], min_ev, min_prob, hide_flagged)
    _check_cards(value[:15] + likely[:15], res, min_prob)
    add_recent(value[:15] + likely[:15], res["sport"], ctx)

    _res_at = st.session_state.get("res_at")
    if _res_at:
        _age_min = (datetime.now(timezone.utc) - _res_at).total_seconds() / 60
        if _age_min > 120:
            st.warning(f"⏳ This scan is from {_res_at.astimezone(LOCAL_TZ):%-I:%M %p} "
                       f"({age_words(_age_min)} ago) — prices have moved. "
                       "Tap 🔍 Scan games for a fresh one.")
        elif _age_min > 20:
            st.caption(f"Scanned {age_words(_age_min)} ago.")
    tiles = [("Games scanned", len(games), ""), ("Value bets", len(value), "#4ade80"),
             ("Best edge", f"+{value[0]['ev']}%" if value else "—", "#4ade80"),
             ("API credits left", res["credits"] or "—", "")]
    st.markdown(H('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="tl">{a}</div><div class="tv" style="color:{c or "#f8fafc"}">{b}</div></div>'
        for a, b, c in tiles) + "</div>"), unsafe_allow_html=True)
    if res["stale"]:
        st.caption(f"Dropped {res['stale']} stale price(s) older than {stale_min} min.")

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
        st.caption("Gemini searches the web for the latest lineups, injury reports, line movement, "
                   "form and matchups for each pick.")
        if st.button("Run AI breakdown", disabled=not (value or likely)):
            ctx_text = {f"{g['away_team']} @ {g['home_team']}": describe(ctx.get(g["id"], {}))
                        for g in games}
            with st.spinner("Researching picks…"):
                try:
                    st.session_state.ai = ai_breakdown(res["sport"], value, likely, res["inj"],
                                                       ctx_text, res["news"])
                except Exception as e:
                    st.error(f"Gemini error: {e}")
        if "ai" in st.session_state:
            st.markdown(st.session_state.ai)
    with t4:
        for g in games:
            with st.expander(f"{g['away_team']} @ {g['home_team']} · "
                             f"{g['_start'].astimezone(LOCAL_TZ):%a %-I:%M %p}", expanded=True):
                bits = describe(ctx.get(g["id"], {}))
                st.markdown("\n\n".join(bits) if bits else "No extra info from ESPN for this game.")
    with t5:
        st.subheader("Injuries")
        if res["inj"]:
            st.dataframe(res["inj"], hide_index=True, width="stretch")
        else:
            st.info("No injuries listed for these teams (or ESPN didn't respond).")
        st.subheader("Latest news")
        if res["news"]:
            for h in res["news"]:
                link = f" [→]({h['link']})" if h["link"] else ""
                st.markdown(f"**{h['headline']}**{link}  \n{h['summary']}  \n"
                            f"<span style='opacity:.6;font-size:.8rem'>{h['published']}</span>",
                            unsafe_allow_html=True)
        else:
            st.info("No recent headlines about these teams or players.")
    return [r for r in res["rows"] if not (hide_flagged and r["alerts"])]




# ---------- check any prop (from PropEdge) ----------
def board_row_for(sport, name, market, nxt=None, team_name=None):
    """Tonight's board row for this player + market, pinned to the
    player's next game (core.board_rows_for): no doubleheader game 2 or
    tomorrow bleed."""
    return core.board_rows_for(boards_cached(sport).values(), name, market,
                               nxt=nxt, team_name=team_name)


def log_chart(log, line):
    """Bars for the player's recent games vs the line, oldest → newest."""
    if not log:
        return ""
    games = list(reversed(log[:12]))
    vals = [g["v"] for g in games]
    hi = max(vals + [line]) * 1.18 or 1
    W, H_, top, bot = 320, 120, 12, 24
    y = lambda v: top + (hi - v) / hi * (H_ - top - bot)
    bw = (W - 8) / len(games)
    bars = "".join(
        f'<rect x="{4 + i * bw + bw * .14:.1f}" y="{y(g["v"]):.1f}" width="{bw * .72:.1f}" '
        f'height="{max(y(0) - y(g["v"]), 1.5):.1f}" rx="2" fill="{"#2BD47D" if g["hit"] else "#FF5A5F"}"/>'
        f'<text x="{4 + i * bw + bw * .5:.1f}" y="{y(g["v"]) - 3:.1f}" font-size="8" text-anchor="middle" fill="#F2EFE6">{g["v"]:g}</text>'
        f'<text x="{4 + i * bw + bw * .5:.1f}" y="{H_ - 8}" font-size="6.5" text-anchor="middle" fill="#8A9BB0">{g["opp"]}</text>'
        for i, g in enumerate(games))
    hits = sum(g["hit"] for g in games)
    return H(f"""<div class="hist"><div class="hist-t">Last {len(games)} · <b style="color:{level_color(hits / len(games) * 100)}">
    {hits}/{len(games)} hit</b> · <span style="color:#FFB020">- - line {line:g}</span></div>
    <svg viewBox="0 0 {W} {H_}" width="100%" style="max-width:560px;display:block">{bars}
    <line x1="0" x2="{W}" y1="{y(line):.1f}" y2="{y(line):.1f}" stroke="#FFB020" stroke-width="1.3" stroke-dasharray="4 3"/>
    </svg></div>""")


def check_tab(sport):
    st.subheader("Check any prop")
    st.caption("Pick any player, stat and line. The stats model runs every check on his games and, "
               "if tonight's odds are pulled, puts the market's number next to it.")
    if sport not in model.CHECK_MARKETS:
        st.info(f"Not available for {sport} yet.")
        return
    q = st.text_input("Player", placeholder="🔎 Search a player", key=f"cq_{sport}", label_visibility="collapsed")
    if len(q.strip()) < 2:
        return
    found = model.search_players(sport, q.strip())
    if not found:
        st.caption("No players found.")
        return
    pick = st.selectbox("Player", found, format_func=lambda p: f"{p['name']}  ·  {p['team']}  {p['pos']}",
                        key=f"cp_{sport}", label_visibility="collapsed")
    prof = model.profile(sport, pick["id"]) or {**pick, "team_id": "", "status": None, "status_note": "", "logo": ""}
    games = model.season_log(SPORTS[sport][1], pick["id"])
    markets = [m for m in model.CHECK_MARKETS[sport] if sum(model.value(m, g["stats"]) is not None for g in games) >= 3]
    if not markets:
        st.warning("Not enough games on record for this player yet.")
        return
    nxt = model.next_game(sport, prof["team_id"]) if prof.get("team_id") else None
    status = f' · <b style="color:#FFB020">{prof["status"]}</b> {prof.get("status_note", "")}' if prof.get("status") else ""
    when = local_time(nxt["date"]) if nxt else ""
    game_line = (f"Next: {'vs' if nxt['home'] else '@'} {nxt['opp']} · {ts(nxt['date']).astimezone(LOCAL_TZ):%a} {when}"
                 if nxt else "No upcoming game found")
    st.markdown(H(f"""<div class="pl" style="padding:10px 12px;display:flex;gap:12px;align-items:center">
      {img(prof.get('head') or pick.get('head'), 'hs')}<div class="pn"><b>{prof['name'] or pick['name']}</b>
      <div>{img(prof.get('logo'), 'lg')}{prof.get('team_name') or pick.get('team_name', '')} · {prof.get('pos', '')}{status}</div>
      <div>{game_line}</div></div></div>"""), unsafe_allow_html=True)

    mk = st.pills("Stat", markets, default=markets[0], key=f"cm_{sport}_{pick['id']}", label_visibility="collapsed") \
        or markets[0]
    market_row = board_row_for(sport, prof["name"] or pick["name"], mk,
                               nxt=nxt, team_name=prof.get("team_name"))
    vals = [v for g in games if (v := model.value(mk, g["stats"])) is not None][:10]
    _mr_point = next((r.get("point") for r in (market_row or {}).values()
                      if r.get("point") is not None), None)
    default_line = _mr_point if _mr_point is not None else \
        (round(sum(vals) / len(vals) * 2) / 2 - 0.5 if vals else 0.5)
    c1, c2, c3 = st.columns([1, 1, 1])
    line = c1.number_input("Line", value=float(max(default_line, 0.5)), step=0.5, min_value=0.0,
                           key=f"cl_{sport}_{pick['id']}_{mk}")
    side = c2.segmented_control("Side", ["Over", "Under"], default="Over", key=f"cs_{sport}_{pick['id']}") or "Over"
    mr = (market_row or {}).get(side) if market_row and line == (market_row.get(side) or {}).get("point") else None
    odds_txt = c3.text_input("Odds", value=mr["best odds"] if mr else "-110", key=f"co_{sport}_{pick['id']}_{mk}_{side}")
    tl = model.teams(sport)
    opp_default = next((i for i, t in enumerate(tl) if nxt and t["id"] == nxt["opp_id"]), 0)
    with st.expander("Opponent and venue"):
        opp = st.selectbox("Opponent", tl, index=opp_default, format_func=lambda t: t["name"],
                           key=f"cop_{sport}_{pick['id']}") if tl else None
        home = st.segmented_control("Venue", ["Home", "Away"], default="Home" if (nxt or {}).get("home", True) else "Away",
                                    key=f"cv_{sport}_{pick['id']}") == "Home"
    kind_ = model.KIND.get(sport)
    with st.expander("⏱️ Minutes / role (what if)"):
        minutes = usage_pct = None
        if kind_ in ("nba", "nhl"):
            uk, lbl = model.USAGE_STAT[kind_]
            used = [g["nums"].get(uk) for g in games[:10] if g["nums"].get(uk)]
            avg_m = round(sum(used) / len(used), 1) if used else None
            st.caption(f"He's averaged {avg_m:g} {lbl} over his last {len(used)} games. Set what you expect "
                       "tonight (a late scratch, a minutes limit, a bigger role) and the model re-projects him."
                       if avg_m else "No minutes on record to compare against.")
            if avg_m and st.toggle("Use my minutes", key=f"cmo_{sport}_{pick['id']}"):
                minutes = st.number_input(f"Expected {lbl}", min_value=1.0, max_value=60.0, step=1.0,
                                          value=float(round(avg_m)), format="%.0f",
                                          key=f"cmn_{sport}_{pick['id']}")
        else:
            st.caption("Change his expected role tonight (targets, carries, at-bats) and the model re-projects him.")
            pct_ = st.slider("Role change (%)", -60, 60, 0, 5, key=f"cmu_{sport}_{pick['id']}")
            usage_pct = pct_ or None

    with st.spinner("Running every check…"):
        inj = injuries(SPORTS[sport][1], ())
        mine = tkey(prof.get("team_name", ""))
        opp_name = tkey(opp["name"]) if opp else ""
        mates_out = [i["player"] for i in inj if tkey(i["team"]) == mine and status_kind(i["status"]) == "out"
                     and pkey(i["player"]) != pkey(prof["name"])]
        opp_out = [i["player"] for i in inj if tkey(i["team"]) == opp_name and status_kind(i["status"]) == "out"]
        probables = {}
        if nxt:
            for tid, p in nxt.get("probables", {}).items():
                probables["me" if tid == prof["team_id"] else "opp"] = p
        res = model.evaluate(sport, pick["id"], prof["name"] or pick["name"], prof.get("pos", ""), mk, line, side,
                             games=games, home=home, opp_id=opp["id"] if opp else None,
                             opp_abbr=opp["abbr"] if opp else "", status=prof.get("status"), mates_out=mates_out,
                             opp_out=opp_out, starters=probables, team_key="me", opp_key="opp",
                             espn_event=(nxt or {}).get("event_id") if sport in ("NBA", "NCAAB") else None,
                             book_line_mu=line if mr else None, team_id=prof.get("team_id") or None,
                             game_time=(nxt or {}).get("date"), minutes=minutes, usage_pct=usage_pct)
    if not res:
        st.warning("Not enough games with this stat to run the model.")
        return
    price = parse_odds(odds_txt)
    if odds_txt.strip() and price is None:
        st.caption("⚠️ Odds look off — use American odds like -110 or "
                   "+150 to see the edge.")
    be = implied(price) * 100 if price else None
    # Headline = the shipped canonical number when tonight's board has
    # this exact line; the stats model is then a diagnostic only. The
    # board number already blends model + market + calibration, so
    # calling it "Market says" (the old label) was wrong on both counts.
    head = experience.check_headline(res["prob"], mr, price)
    prob_h, edge = head["prob_pct"], head["edge_pp"]
    market_bit = ""
    if head["source"] == "board":
        agree = (res["prob"] >= be) == (prob_h >= be) if be else True
        market_bit = (f'<div class="xl">🤖 Stats model says <b>{res["prob"]:.0f}%</b> — '
                      f'{"agrees" if agree else "disagrees"} with the shipped '
                      f'<b>{prob_h:.0f}%</b> ({mr["books"]} books, best {mr["best odds"]} '
                      f'at {mr["book"]})</div>')
    else:
        market_bit = ('<div class="xl">🤖 Model only — tonight\'s board has no row at '
                      'this line, so there is no shipped number to headline.</div>')
    edge_bit = (f'<span class="vd" style="background:{"#2BD47D" if edge >= 2.5 else "#FFB020" if edge >= 0 else "#FF5A5F"}">'
                f'{"no edge" if abs(edge) < 0.05 else f"{edge:+.1f}% edge"}</span>') if edge is not None else ""
    rd = {}
    if price:
        evu_ = head["ev_units"]
        cv = conviction(edge, confidence=res.get("confidence"), n_risks=len(res["notes"]),
                        model_pp=(res["prob"] - prob_h) if head["source"] == "board" else None,
                        ev_units=evu_,
                        move_pp=(mr or {}).get("move_pp") or 0,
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
      <div><div class="tk-name">{prof['name'] or pick['name']}</div><div class="tk-pick">{mk} {side} {line:g}</div>
      <div class="tk-odds"><b>{model.fair_odds(prob_h)}</b> fair odds · projects {res['proj']:g}</div>
      <div class="pc-sub">{res['confidence']} confidence · {res['n']} games</div></div></div>
      <div style="padding:0 12px">{read_strip(rd)}</div>{market_bit}{"".join(f'<div class="xl">⚠️ {n}</div>' for n in res['notes'])}
      {log_chart(res['log'], line)}</div>"""), unsafe_allow_html=True)
    box.markdown(H(model_table(res, (prof['name'] or pick['name'], mk)).replace("<details class=\"bks\">", "<details class=\"bks\" open>")),
                 unsafe_allow_html=True)
    pseudo = {"player/team": prof["name"] or pick["name"], "pick": f"{side} {line:g}", "market": mk,
              "prob": prob_h, "best odds": odds_txt, "book": (mr or {}).get("book", "your book"),
              "game": game_line.replace("Next: ", ""), "time": "", "team": prof.get("team", ""),
              "head": prof.get("head") or pick.get("head", ""),
              "l10_marks": [g["hit"] for g in reversed(res["log"][:10])], "model": res,
              **({"true_prob": prob_h} if head["source"] == "board"
                 else {"model_only": True})}
    with box:
        share_button(pseudo, f"chk_{pick['id']}_{mk}")
    line_history_block(sport, prof, pick, mk, games, line, side)

# ---------- analyze a bet (Vantic-style: paste a bet or upload a slip) ----------
import slip  # noqa: E402


def _team_hit(name, r):
    n = tkey(name or "")
    if not n:
        return False
    words = [w for w in n.split() if len(w) > 2]
    hay = tkey(f"{r.get('side', '')} {r.get('selection', '')}")
    return n in hay or any(w in hay.split() for w in words[-1:])


def find_board_row(leg, sports):
    """Best matching row from tonight's pulled boards (same line first, else the nearest line)."""
    best, best_d = None, None
    for sp in sports:
        for gv in boards_cached(sp).values():
            for r in gv["rows"]:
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
                d = abs((r["point"] or 0) - (leg["line"] or r["point"] or 0)) if leg["line"] is not None else 0
                if best is None or d < best_d:
                    best, best_d = {**r, "_sport": sp}, d
    return best, best_d


def model_leg(leg, sports):
    """No board row: run the stats model on the player's games, like Check a prop."""
    for sp in sports:
        if leg["market"] not in model.CHECK_MARKETS.get(sp, []):
            continue
        found = model.search_players(sp, leg["player"])
        hit = next((p for p in found if pkey(p["name"]) == pkey(leg["player"])), found[0] if found else None)
        if not hit:
            continue
        prof = model.profile(sp, hit["id"]) or {**hit, "team_id": "", "status": None}
        games = model.season_log(SPORTS[sp][1], hit["id"])
        nxt = model.next_game(sp, prof["team_id"]) if prof.get("team_id") else None
        tl = model.teams(sp)
        opp = next((t for t in tl if nxt and t["id"] == nxt["opp_id"]), None)
        inj = injuries(SPORTS[sp][1], ())
        mine = tkey(prof.get("team_name", ""))
        mates_out = [i["player"] for i in inj if tkey(i["team"]) == mine and status_kind(i["status"]) == "out"
                     and pkey(i["player"]) != pkey(hit["name"])]
        opp_out = [i["player"] for i in inj if opp and tkey(i["team"]) == tkey(opp["name"])
                   and status_kind(i["status"]) == "out"]
        line = leg["line"] if leg["line"] is not None else 0.5
        res = model.evaluate(sp, hit["id"], hit["name"], prof.get("pos", hit.get("pos", "")), leg["market"], line,
                             leg["side"] or "Over", games=games, home=(nxt or {}).get("home", True),
                             opp_id=opp["id"] if opp else None, opp_abbr=opp["abbr"] if opp else "",
                             status=prof.get("status"), mates_out=mates_out, opp_out=opp_out,
                             team_id=prof.get("team_id") or None, game_time=(nxt or {}).get("date"))
        if res:
            return res, sp, hit, prof, nxt, opp
    return None, None, None, None, None, None


def read_leg(leg, sports):
    """One leg -> a row with prob, price, conviction, lean, factors and risks."""
    price = leg["odds"] or -110
    r, d = find_board_row(leg, sports)
    if r:
        r = dict(r)
        note = ""
        if d:
            note = f"Tonight's board has {r['point']:g}, not {leg['line']:g} — read is for {r['point']:g}."
        if leg["odds"]:  # judge it at YOUR price
            r["price"], r["best odds"], r["book"] = price, fmt_odds(price), "your book"
            q_ = core.push_prob(r) or 0.0
            r["ev"] = round((1 - q_) * (r["prob"] / 100 * decimal(price) - 1) * 100, 1)
        score_bet(r)
        factors_ = [f"{GATE_ICON['pass']} {g}: {v[1]}" for g, v in (r.get("gates") or {}).items() if v[0] == "pass"]
        if r.get("move_pp", 0) >= 3:
            factors_.insert(0, f"📈 Line moving this way ({r.get('move') or 'sharp money'})")
        if r.get("rest_edge", 0) > 0:
            factors_.insert(0, "😴 Rest edge: the other team is on a back-to-back")
        risks = list(r.get("risks") or []) + [f"{g}: {v[1]}" for g, v in (r.get("gates") or {}).items()
                                              if v[0] in ("fail", "pending")]
        if r.get("move_pp", 0) <= -3:
            risks.insert(0, f"📉 Line moving against it ({r.get('move') or 'sharp money the other way'})")
        m = r.get("model")
        if m:
            imp = implied(r["price"])
            top = sorted([c for c in m["checks"] if c["prob"] is not None and not c.get("trial")], key=lambda c: -abs(c["prob"] - imp))[:3]
            factors_ += [f"📊 {c['label']}: {c['prob'] * 100:.0f}% — {c.get('detail', '')}".rstrip(" —") for c in top
                         if c["prob"] >= imp]
            risks += [f"📊 {c['label']}: only {c['prob'] * 100:.0f}%" for c in top if c["prob"] < imp]
        return {**r, "source": "board", "factors": factors_, "risk_list": risks, "note": note, "_leg": leg,
                "_line_diff": d}
    if leg["player"]:
        res, sp, hit, prof, nxt, opp = model_leg(leg, sports)
        if res:
            imp = implied(price)
            line_ = leg["line"] if leg["line"] is not None else 0.5
            edge = round(res["prob"] - imp * 100, 1)
            q_ = core.push_prob({"market": leg["market"], "point": leg["line"],
                                 "sport": sp, "model": res}) or 0.0
            evu_ = round((1 - q_) * (res["prob"] / 100 * decimal(price) - 1), 2)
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
                    "game": f"{prof.get('team', '')} {'vs' if (nxt or {}).get('home') else '@'} "
                            f"{(opp or {}).get('abbr', '')}".strip() if nxt else "",
                    "head": prof.get("head") or hit.get("head", ""),
                    "factors": [f"📊 {x['label']}: {x['prob'] * 100:.0f}% — {x.get('detail', '')}".rstrip(" —")
                                for x in top if x["prob"] >= imp],
                    "risk_list": res["notes"] + [f"📊 {x['label']}: only {x['prob'] * 100:.0f}%" for x in top
                                                 if x["prob"] < imp]
                                 + ([f"Listed {prof['status']}"] if prof.get("status") else [])
                                 + ["Stats model only — no market price to compare (pull the game in Tonight "
                                    "for the full 5-gate read)"],
                    "note": "", "_sport": sp, "_leg": leg, "sport": sp, "book_probs": {},
                    **({"event_id": f"espn-{nxt['event_id']}", "commence": nxt["date"],
                        "home": prof.get("team_name", "") if nxt.get("home") else nxt.get("opp_name", ""),
                        "away": nxt.get("opp_name", "") if nxt.get("home") else prof.get("team_name", "")}
                       if nxt and nxt.get("event_id") else {})}
    return None


def leg_label(leg):
    who = leg["player"] or leg["team"] or ""
    ln = f" {leg['line']:g}" if leg["line"] is not None else ""
    side = leg["side"] if core.base_market(leg["market"]) not in ("Moneyline", "Spread") else ""
    od = f" ({fmt_odds(leg['odds'])})" if leg["odds"] else ""
    return f"{who} {leg['market']} {side}{ln}{od}".replace("  ", " ")


def leg_card(r):
    lean, c = r["lean"], r["conviction"]
    col = LEAN_COL.get(lean, "#64748b")
    li = lambda xs: "".join(f"<li>{x}</li>" for x in xs)
    body = (f'<div class="gw"><b>🔑 Key factors</b><ul>{li(r["factors"]) or "<li>None stand out</li>"}</ul></div>'
            f'<div class="gw"><b>⚠️ Risks</b><ul>{li(r["risk_list"]) or "<li>No red flags found</li>"}</ul></div>')
    pick = r["pick"]
    return H(f"""<div class="tk v-{'play' if lean in ('Top play', 'Solid play') else 'no'}">
      <div class="tk-head"><span class="gm">{r.get('game', '')}</span>
        <span class="vd" style="background:{col}">{lean} · {c}/10</span></div>
      <div class="tk-body">
      <div class="sb rg">{ring(r.get('true_prob', r['prob']), sub="model only" if r.get('model_only') else "true %", size=104, big=True)}</div>
      <div><div class="tk-name">{r['player/team']}</div>
      <div class="tk-pick">{pick[len(r['player/team']):].strip() if pick.startswith(r['player/team']) else pick}</div>
      <div class="tk-odds"><b>{r['best odds']}</b> · {r['market']}</div>
      <div class="pc-sub">{"Full 5-gate read" if r["source"] == "board" else "Stats model read"}</div></div></div>
      <div class="tk-foot">{read_strip(r)}{f'<div class="xl">ℹ️ {r["note"]}</div>' if r.get("note") else ""}
      {body}</div></div>""")


def analyze_tab(sport):
    st.subheader("Analyze a bet")
    st.caption("Paste a bet or parlay, or upload a slip screenshot. You get a plain read: "
               "how likely it is to hit, whether the price is fair, and the main risks.")
    text = st.text_area("Bet", placeholder="LeBron James over 25.5 points -110\nCeltics -3.5 -110\n"
                        "Jokic 10+ rebounds -150", height=110, label_visibility="collapsed", key="ab_text")
    up = st.file_uploader("…or a slip screenshot", type=["png", "jpg", "jpeg", "webp"], key="ab_img")
    if up is not None and up.size > 12 * 1024 * 1024:
        st.error("That screenshot is over 12 MB — too big to read. "
                 "Crop it to the slip or take a smaller screenshot.")
        up = None
    if st.button("Analyze", type="primary", width="stretch", disabled=not (text.strip() or up)):
        _skel = skeleton("Reading the bet…")
        with st.spinner("Reading the bet…"):
            parsed, note = slip.parse(text.strip() or None, up.getvalue() if up else None,
                                      (up.type if up else "image/png"))
        _skel.empty()
        st.session_state.ab = {"parsed": parsed, "note": note,
                               "img_hash": hashlib.sha256(up.getvalue()).hexdigest()[:32] if up else None,
                               "text_hash": hashlib.sha256(text.encode()).hexdigest()[:12]}
    ab = st.session_state.get("ab")
    if not ab:
        return
    # Inputs edited since the analysis: the legs below no longer
    # match what's in the box/photo. Label them and don't let the
    # stale read save as a ticket.
    _cur_text = hashlib.sha256(text.encode()).hexdigest()[:12]
    _cur_img = (hashlib.sha256(up.getvalue()).hexdigest()[:32]
                if up else None)
    stale_inputs = (_cur_text != ab.get("text_hash")
                    or _cur_img != ab.get("img_hash"))
    if stale_inputs:
        st.warning("✏️ You changed the bet above — the read below is "
                   "for the old one. Tap Analyze to re-read it.")
    if ab["note"]:
        st.warning(ab["note"])
    legs = ab["parsed"]["legs"]
    if not legs:
        st.info("Couldn't find a bet in that. Try one per line, like “Tatum over 27.5 points -115”.")
        return
    order = [sport] + [s for s in SPORTS if s != sport]
    rows = []
    with st.spinner("Running the checks…"):
        for leg in legs:
            sports = [leg["sport"]] if leg.get("sport") else order
            try:
                r = read_leg(leg, sports)
            except Exception as e:
                r = None
                st.caption(f"⚠️ {leg_label(leg)}: {e}")
            if r:
                rows.append(r)
                st.markdown(leg_card(r), unsafe_allow_html=True)
            else:
                st.markdown(H(f'<div class="tk"><div class="tk-head"><span class="gm">{leg_label(leg)}</span>'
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
        detail = core.parlay_detail(rows, sims=20000, dec=dec)
        prob, indep = detail["prob"], detail["indep"]
        evu = detail["ev"] if detail["ev"] is not None else prob * dec - 1
        imp = 1 / dec
        c = conviction((prob - imp) * 100 * min(1.0, 3 / len(rows)),
                       n_risks=sum(len(r["risk_list"]) for r in rows) // 2)
        c = min(c, min(r["conviction"] for r in rows))  # a ticket is only as good as its weakest leg
        lean = lean_word(c)
        col = LEAN_COL.get(lean, "#64748b")
        st.markdown(H(f"""<div class="tk"><div class="tk-head"><span class="gm">{len(rows)}-leg parlay ·
          {american(dec)}</span><span class="vd" style="background:{col}">{lean} · {c}/10</span></div>
          <div class="tk-body"><div class="sb rg">{ring(prob * 100, sub="all hit", size=104, big=True)}</div>
          <div><div class="tk-name">Whole ticket</div>
          <div class="pc-sub">Implied {imp:.1%} · all hit outright {prob:.1%}{" (legs move together)" if abs(prob - indep) > .005 else ""}{f" · {detail['p_no_loss']:.1%} no loss (pushes refund that leg)" if detail["p_no_loss"] > prob + 0.0005 else ""}{f" · {detail['model_only']} model-only leg(s)" if detail["model_only"] else ""}</div>
          <div class="tk-odds">Value <b style="color:{"#2BD47D" if evu > 0 else "#FF5A5F"}">{evu:+.2f} units</b> expected profit per 1 unit staked{" (approx.)" if detail["approximate"] or detail["push_approx"] else ""}</div>
          <div class="pc-sub">Weakest leg: {min(rows, key=lambda r: r["conviction"])["player/team"]}</div></div></div></div>"""),
                    unsafe_allow_html=True)
    if not stale_inputs:
        save_ticket_ui(ab, rows, legs)
    st.caption("Analysis for information only, not a guarantee. Bet responsibly.")


def _ticket_rows(rows):
    """The legs as YOU bet them: your line and your price, even when the board had a different number."""
    out = []
    for r in rows:
        r = dict(r)
        leg = r.get("_leg") or {}
        if leg.get("line") is not None and r.get("point") is not None and abs(float(r["point"]) - leg["line"]) > 1e-9:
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
        r["seen_price"] = r.get("price")
        r["seen_book"] = r.get("book")
        if leg.get("odds"):
            r["execution_price"] = leg["odds"]
            r["price"] = leg["odds"]
        r["pick"] = f"{r['selection']} {r['side']} {'' if r.get('point') is None else format(float(r['point']), 'g')}".strip()
        out.append(r)
    return out


def save_ticket_ui(ab, rows, legs):
    if not SB_ON or not rows:
        return
    h = ab.get("img_hash")
    if ab.get("saved"):
        st.success(ab["saved"])
        return
    st.markdown("**💾 Save this ticket**: it's graded automatically after the games (next morning at the "
                "latest), and every leg feeds the learning for next week.")
    a, b, c = st.columns(3)
    stake = a.number_input("Stake $ (optional)", min_value=0.0, value=0.0, step=5.0,
                           key=f"tk_stake_{h or ab.get('text_hash')}")
    _slip_odds = ab["parsed"].get("parlay_odds")
    odds = b.text_input("Odds you got", value=f"{_slip_odds:+d}" if _slip_odds else "",
                        placeholder="+650", key=f"tk_odds_{h or ab.get('text_hash')}")
    book = c.text_input("Book (optional)", placeholder="FanDuel, Underdog…",
                        key=f"tk_book_{h or ab.get('text_hash')}")
    exposure_candidate_warnings(rows, stake)
    go = st.button("Save ticket", type="primary", width="stretch",
                   key=f"tk_go_{h or ab.get('text_hash')}")
    auto = h and st.session_state.get("auto_save_slips", True) and not ab.get("tried")
    if go or auto:
        ab["tried"] = True
        price = parse_odds(odds) if odds.strip() else ab["parsed"].get("parlay_odds")
        if odds.strip() and price is None:
            st.error("Odds look off. Use American odds like +650, or leave it empty.")
            return
        err = core.save_ticket(_ticket_rows(rows), price=price,
                               stake=stake or None, book=book or None, source="photo" if h else "text",
                               img_hash=h)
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
                ab["saved"] += f" ⚠️ {len(legs) - len(rows)} leg(s) couldn't be read, so they aren't in it."
        st.rerun()


def line_history_html(hist, side):
    """His closing line vs what he did in each game, oldest → newest."""
    rows = [h for h in reversed(hist) if h.get("line") is not None and h.get("actual") is not None]
    if not rows:
        return ""
    W, H_, top, bot = 330, 140, 16, 26
    hi = max([float(h["actual"]) for h in rows] + [float(h["line"]) for h in rows]) * 1.18 or 1
    y = lambda v: top + (hi - v) / hi * (H_ - top - bot)
    bw = (W - 8) / len(rows)
    parts = []
    beat = 0
    for i, h in enumerate(rows):
        a, ln = float(h["actual"]), float(h["line"])
        over = a > ln
        won = over if side == "Over" else a < ln
        beat += won
        col = "#2BD47D" if won else "#FF5A5F"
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
    avg_line = sum(float(h["line"]) for h in rows) / n
    avg_act = sum(float(h["actual"]) for h in rows) / n
    fo = [float(h["fair_over"]) for h in rows if h.get("fair_over") is not None]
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
    if mk not in core.NAME_TO_KEY:
        return
    st.markdown("##### 📜 Against the books' closing lines")
    key = f"lh_{sport}_{pick['id']}_{mk}"
    if key not in st.session_state:
        n = st.select_slider("Games", [4, 6, 8, 10], value=6, key=f"lhn_{key}", label_visibility="collapsed")
        cost = core.line_history_cost(n)
        if st.button(f"Load his last {n} closing lines (up to ~{cost} credits · saved games are free)",
                     key=f"lhb_{key}", width="stretch"):
            with st.spinner("Pulling closing lines from historical odds…"):
                try:
                    hist, used = core.line_history(sport, prof["name"] or pick["name"],
                                                   prof.get("team_name") or pick.get("team_name", ""), mk, games, n=n)
                except requests.HTTPError as e:
                    st.error(f"Historical odds error: {e}. Your plan may not include historical data.")
                    return
            st.session_state[key] = hist
            if used:
                st.toast(f"{used} credits used")
            st.rerun()
        return
    hist = st.session_state[key]
    html = line_history_html(hist, side)
    if html:
        st.markdown(html, unsafe_allow_html=True)
    else:
        st.caption("The books didn't have lines for him in those games.")


# ---------- settings ----------
def mask(k):
    return f"••••••••{k[-4:]}" if k and len(k) > 4 else "—"


def _save_key():
    k = (st.session_state.get("new_odds_key") or "").strip()
    ok, left, _, msg = core.check_odds_key(k)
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
        st.session_state.key_msg = ("error", f"Couldn't save the key: {e}")
        return
    core.get.clear()
    core.list_events.clear()
    st.cache_data.clear()
    _memo_clear()  # session memo must not outlive a full cache reset
    st.session_state.new_odds_key = ""
    st.session_state.key_msg = ("success", f"Saved. The app and the scheduled pulls now use the key ending {k[-4:]}"
                                + (f" ({int(float(left)):,} credits left)." if left else "."))


def _reset_key():
    try:
        core.clear_setting("odds_api_key")
    except Exception as e:
        st.session_state.key_msg = ("error", f"Couldn't remove it: {e}")
        return
    core.get.clear()
    st.cache_data.clear()
    _memo_clear()  # session memo must not outlive a full cache reset
    st.session_state.key_msg = ("success", "Removed. Back to the key in the server settings.")


def settings_tab():
    st.subheader("🎨 Appearance")
    st.caption("Look and text size for this app on your phone. Saved "
               "with your other settings, so it follows you.")
    _theme, _size = appearance.parse_appearance(ui_prefs())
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
    cfg = bankroll_cfg()
    if not bankroll_saved():
        st.caption("These are defaults (not saved yet) — set yours and tap Save.")
    a, b = st.columns(2)
    br = a.number_input("Bankroll $" + ("" if bankroll_saved() else " (default — set yours)"),
                        min_value=0.0, value=float(cfg["bankroll"]),
                        step=50.0, key="bk_bankroll")
    unit = b.number_input("Unit $ (1u)" + ("" if bankroll_saved() else " (default — set yours)"),
                          min_value=0.0, value=float(cfg["unit_dollars"]),
                          step=5.0, key="bk_unit")
    c, d, e = st.columns(3)
    max_bet = c.number_input("Max bet % of bankroll", min_value=0.0,
                             value=float(cfg["max_bet_pct"]), step=0.5, key="bk_max_bet")
    max_day = d.number_input("Max open/day %", min_value=0.0,
                             value=float(cfg["max_day_pct"]), step=1.0, key="bk_max_day")
    max_game = e.number_input("Warn over % on one game/player", min_value=0.0,
                              value=float(cfg["max_game_pct"]), step=1.0, key="bk_max_game")
    if st.button("Save bankroll settings", type="primary", disabled=not core.SB_ON):
        new_cfg = {"bankroll": br, "unit_dollars": unit, "max_bet_pct": max_bet,
                   "max_day_pct": max_day, "max_game_pct": max_game,
                   "max_player_pct": max_game}
        errs = bankroll.config_errors(new_cfg)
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
    prefs = ease.parse_alert_prefs(core.setting(ease.ALERT_SETTING_KEY) if SB_ON else None)
    modes = {"digest": "One summary per pull (recommended)",
             "each": "Separate push for each bet",
             "off": "Off — no bet alerts"}
    mode = st.radio("How alerts arrive", list(modes), index=list(modes).index(prefs["mode"]),
                    format_func=lambda m: modes[m], key="alert_mode")
    levels = {"high": "PLAY and HIGH % bets", "play": "PLAY bets only"}
    level = st.radio("Alert me about", list(levels),
                     index=list(levels).index(prefs["level"]),
                     format_func=lambda m: levels[m], key="alert_level")
    min_prob = st.slider("Only if the chance to hit is at least", 0, 90,
                         int(prefs["min_prob"]), step=5, format="%d%%",
                         key="alert_min_prob",
                         help="0% means every PLAY/HIGH bet alerts. Raise it if "
                              "you only want the surest ones. Watchlist hits "
                              "always alert — you picked those prices.")
    if st.button("Save alert settings", type="primary", disabled=not core.SB_ON):
        try:
            core.save_setting(ease.ALERT_SETTING_KEY, ease.alert_prefs_json(
                {"mode": mode, "level": level, "min_prob": min_prob}))
            st.success("Saved. Takes effect on the next scheduled pull.")
        except Exception as exc:
            st.error(plain_db_error(exc, "alert settings"))

    st.subheader("📌 Pinned players & teams")
    st.caption("Pinned players and teams show first in highlights, Scan "
               "and Every player. Pin from any card's ⋯ More menu, or "
               "add a name here.")
    _favs = favorites()
    for _kind, _label in (("players", "Players"), ("teams", "Teams")):
        if _favs[_kind]:
            st.markdown(f"**{_label}**")
            for _name in _favs[_kind]:
                _a, _b = st.columns([4, 1])
                _a.markdown(f"📌 {_name}")
                _b.button("Unpin", key=f"unpin_{_kind}_{_name}",
                          on_click=_toggle_pin, args=(_kind, _name),
                          width="stretch")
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

    st.subheader("Odds API key")
    st.caption("The key from the-odds-api.com that pulls every sportsbook's prices. A key saved here "
               "replaces the one in the server settings for the app and the scheduled pulls.")
    saved = core.setting("odds_api_key")
    current = core.odds_key()
    src = "saved in the app" if saved else "from the server settings" if current else "none set"
    ok, left, used, msg = odds_key_status(current) if current else (False, None, None, "No key yet")
    status = '<b style="color:#2BD47D">● Working</b>' if ok else f'<b style="color:#FF5A5F">● {msg}</b>'
    credits = f"{int(float(left)):,} credits left · {int(float(used)):,} used" if left not in (None, "") else ""
    st.markdown(H(f"""<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>{mask(current)}</b>
      <span style="color:#8A9BB0">({src})</span></div><div>{status}</div><div>{credits}</div></div>"""),
                unsafe_allow_html=True)
    kind, text = st.session_state.pop("key_msg", (None, None))
    if kind:
        (st.success if kind == "success" else st.error)(text)
    st.text_input("New key", type="password", placeholder="Paste your new Odds API key", key="new_odds_key")
    a, b = st.columns(2)
    a.button("Test and save", type="primary", width="stretch", on_click=_save_key)
    b.button("Use the server key", width="stretch", disabled=not saved, on_click=_reset_key,
             help="Remove the key saved here and go back to the one in the server settings")
    st.caption("Get or upgrade a key at the-odds-api.com. Testing a key doesn't use any credits.")

    st.subheader("⚡ Pull when I open the app")
    on = st.toggle("Pull tonight's games automatically", value=auto_pull_on(), key="auto_pull_t",
                   help="Opening the app (or switching league) pulls every game of that league's slate that has no "
                        "pull yet, and refreshes games starting within 90 minutes whose pull is over 20 minutes old. "
                        "Only odds that moved are re-pulled. Stops when the key is under 1,000 credits.")
    if on != auto_pull_on() and core.SB_ON:
        try:
            core.save_setting("auto_pull", "1" if on else "0")
            st.toast("Saved")
        except Exception as e:
            st.error(f"Couldn't save: {e}")

    st.subheader("💾 Saved pulls")
    st.caption("Every pull is saved. Until it's older than this, opening the game or scanning reuses it "
               "for free instead of spending credits. 🔄 always pulls fresh.")
    cur = core.reuse_min()
    names = list(core.REUSE_CHOICES)
    idx = next((i for i, n in enumerate(names) if core.REUSE_CHOICES[n] == cur), len(names) - 1)
    pick_ = st.selectbox("Reuse a saved pull for", names, index=idx, key="reuse_pick")
    if core.REUSE_CHOICES[pick_] != cur and core.SB_ON:
        try:
            core.save_setting("reuse_min", str(core.REUSE_CHOICES[pick_]))
            st.toast("Saved")
        except Exception as e:
            st.error(f"Couldn't save: {e}")
    ui_auth.account_section()

def weights_section():
    """Rithmm-style model builder: your own weight per check, tested on graded picks."""
    st.subheader("🎛️ Model weights")
    st.caption("How much each check counts in the stats model. 1× is the default, 0 ignores it, 2× doubles "
               "it. The learning still adjusts on top of these. The test below re-scores your graded picks "
               "with these weights, so you can see what would have happened before you save them.")
    core.load_user_weights()
    saved = dict(core.USER_W)
    keys = list(model.BASE_W) + ["sim"]
    groups = [("Form & splits", ["proj", "l5", "l10", "season", "venue", "h2h"]),
              ("Matchup & game", ["defense", "env", "sim", "blowout", "defout", "volume"]),
              ("Role & situation", ["role", "rest", "return", "mateback", "luck", "nhlrole", "targets",
                                    "weather", "starter"])]
    if st.session_state.pop("w_reset", False):
        saved = {}
        for k in keys:
            st.session_state.pop(f"w_{k}", None)
    new = {}
    for title, ks in groups:
        with st.expander(title, expanded=title == "Form & splits"):
            for k in ks:
                new[k] = st.slider(model.CHECK_NAMES.get(k, k), 0.0, 2.0, float(saved.get(k, 1.0)), 0.1,
                                   key=f"w_{k}", format="%.1f×")
    changed = {k: v for k, v in new.items() if abs(v - 1.0) > 1e-9}
    a, b = st.columns(2)
    if a.button("Save weights", type="primary", width="stretch", disabled=not core.SB_ON):
        try:
            core.save_setting("model_weights", json.dumps(changed))
            core.load_user_weights()
            st.success("Saved. New pulls use these weights.")
        except Exception as e:
            st.error(f"Couldn't save: {e}")
    if b.button("Reset to default", width="stretch"):
        st.session_state["w_reset"] = True
        if core.SB_ON:
            try:
                core.save_setting("model_weights", "{}")
            except Exception:
                pass
        st.rerun()

    st.markdown("**Backtest these weights**")
    edge = st.slider("Back a pick when the model beats break-even by at least (pts)", 0, 10, 2,
                     key="bt_edge") / 100
    rows, n = core.backtest(new, edge)
    if n < 30:
        st.info(f"Only {n} graded picks with stats-model numbers so far. Use **Train on past games** "
                "below to grade more, then come back.")
        if not rows:
            return
    df = pd.DataFrame(rows)
    pct = lambda v: "—" if v is None or pd.isna(v) else f"{v:.0%}"
    roi = lambda v: "—" if v is None or pd.isna(v) else f"{v:+.1%}"
    show = pd.DataFrame({
        "Market": df["market"], "Graded": df["picks"],
        "Backed (saved → yours)": [f"{a} → {b}" for a, b in zip(df["now_backed"], df["yours_backed"])],
        "Hit rate": [f"{pct(a)} → {pct(b)}" for a, b in zip(df["now_hit"], df["yours_hit"])],
        "ROI (1u flat)": [f"{roi(a)} → {roi(b)}" for a, b in zip(df["now_roi"], df["yours_roi"])],
        "Accuracy (Brier, lower is better)": [
            "—" if a is None else f"{a:.4f} → {b:.4f}" for a, b in zip(df["now_brier"], df["yours_brier"])],
    })
    st.dataframe(show, hide_index=True, width="stretch")
    allr = next((r for r in rows if r["market"] == "All markets"), None)
    if allr and allr["now_brier"] is not None:
        better = allr["yours_brier"] < allr["now_brier"] - 1e-5
        worse = allr["yours_brier"] > allr["now_brier"] + 1e-5
        st.caption(("✅ Your weights would have been more accurate on these picks."
                    if better else "⚠️ Your weights would have been less accurate on these picks."
                    if worse else "Same accuracy as the saved weights.")
                   + " Small samples swing a lot. Treat a few hundred picks per market as the minimum "
                   "before trusting an ROI difference.")


def train_section(sport):
    st.subheader("🧠 Train on past games")
    st.caption("Pulls the closing lines from recent finished games, grades them against box scores and "
               "feeds them to the learning: which books are most accurate, and how far the probabilities "
               "drift. These don't count toward your record.")
    c1, c2 = st.columns(2)
    days = c1.slider("Days back", 1, 14, 3, key="tr_days")
    per_day = c2.slider("Max games per day", 1, 20, 8, key="tr_per_day")
    opts = PROP_MARKETS.get(sport, [])
    tmk = st.multiselect("Markets", opts + ["h2h", "spreads", "totals"],
                         default=opts[:3], format_func=lambda k: MARKET_NAMES.get(k, k), key=f"tr_mk_{sport}")
    sharp = st.toggle("Include Pinnacle (sharpest — doubles the cost)", value=False, key="tr_sharp")
    if not tmk:
        return
    est = days * per_day * 10 * len(tmk) * (2 if sharp else 1) + days
    st.caption(f"Up to ≈ {est:,} credits for {sport}. Games already trained on are skipped.")
    if st.button(f"Train on the last {days} day{'s' if days > 1 else ''} of {sport}", type="primary", width="stretch"):
        done_ids = core.backfilled_events(sport)
        today = datetime.now(LOCAL_TZ).date()
        bar = st.progress(0.0, "Finding games…")
        saved = used = 0
        for d in range(1, days + 1):
            day = today - timedelta(days=d)
            try:
                evs = [e for e in core.past_games(sport, day) if e["id"] not in done_ids][:per_day]
            except requests.HTTPError as e:
                st.error(f"Historical odds error: {e}. Your plan may not include historical data.")
                return
            for i, ev in enumerate(evs):
                bar.progress(min(1.0, (d - 1 + (i + 1) / max(len(evs), 1)) / days),
                             f"{day:%b %-d}: {ev['away_team']} @ {ev['home_team']}")
                try:
                    n, u = core.backfill_game(sport, ev, tmk, sharp, False)
                except requests.HTTPError as e:
                    st.warning(f"Skipped a game: {e}")
                    continue
                saved += n
                used += u
        bar.progress(1.0, "Grading against box scores…")
        graded = core.grade_pending(5000, oldest_first=True)
        graded += core.grade_boards(200)[1]
        core._graded_picks.clear()
        n_all = core.learn(force=True)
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
            prefs = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except (ValueError, TypeError):
            prefs = {}
        st.session_state.ui_prefs = prefs if isinstance(prefs, dict) else {}
    return st.session_state.ui_prefs


def save_ui_prefs(**kw):
    # Write only keys this session actually changed, merged over a
    # fresh DB read: the main flow re-saves every pref on every tap,
    # and the old whole-JSON write let one open session (phone)
    # silently undo another's (desktop) changes to different keys.
    session = ui_prefs()
    if all(session.get(k) == v for k, v in kw.items()):
        return
    fresh = {}
    if SB_ON:
        try:
            raw = core.setting_fresh("ui_prefs")
            fresh = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except Exception:
            fresh = {}
    merged, new_session, changed = appearance.merge_changed(
        fresh if isinstance(fresh, dict) else {}, session, kw)
    if not changed:
        return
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
    name = r.get("selection") or r.get("player/team") or ""
    kind = "teams" if r.get("market") in TEAM_MARKETS else "players"
    return kind, name


def _toggle_pin(kind, name):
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
    if st.session_state.get("qa_done"):
        # Outside the expander: it collapses on rerun and would hide this.
        st.success(st.session_state.pop("qa_done"))
    with st.expander("📋 Quick-add — paste a slip"):
        st.caption("Paste a bet or parlay from your book (one leg per line). "
                   "Check the legs it found, then add them to this parlay "
                   "or save the whole thing as a ticket. Nothing is saved "
                   "until you tap.")
        text = st.text_area(
            "Slip", key="qa_text", height=110, label_visibility="collapsed",
            placeholder="LeBron James over 25.5 points -110\n"
                        "Celtics -3.5 -110\nJokic 10+ rebounds -150")
        if st.button("Read slip", type="primary", width="stretch",
                     disabled=not text.strip(), key="qa_read"):
            parsed = quickadd.parse_paste(text)
            note = ""
            if not parsed["legs"]:
                try:  # Gemini fallback for shapes the offline parser misses
                    ai, note = slip.parse(text.strip())
                    if ai.get("legs"):
                        parsed = {**ai, "stake": parsed["stake"],
                                  "unparsed": []}
                except Exception:
                    pass
            order = [st.session_state.get("sport")] + \
                [s for s in SPORTS if s != st.session_state.get("sport")]
            matched = []
            with st.spinner("Matching legs to tonight's boards…"):
                for leg in parsed["legs"]:
                    sports = [leg["sport"]] if leg.get("sport") else order
                    try:
                        matched.append(read_leg(leg, sports))
                    except Exception:
                        matched.append(None)
            st.session_state.qa = {"parsed": parsed, "matched": matched,
                                   "hash": hashlib.sha256(
                                       text.encode()).hexdigest()[:12]}
            st.session_state.pop("qa_done", None)
        qa = st.session_state.get("qa")
        if not qa:
            return
        parsed, matched = qa["parsed"], qa["matched"]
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
                note = f" — {row['prob']:.0f}% to hit"
                if row.get("note"):
                    note += f" · {row['note']}"
            else:
                note = (" — ⚠️ couldn't match to a pulled board (open that "
                        "game in Tonight first); it can still save on a "
                        "ticket, ungraded")
            checked.append(st.checkbox(
                quickadd.leg_label(leg) + note, value=True,
                key=f"qa_leg_{qa['hash']}_{i}"))
        a, b, c = st.columns(3)
        stake = a.number_input("Stake $ (optional)", min_value=0.0,
                               value=float(parsed.get("stake") or 0.0),
                               step=5.0, key=f"qa_stake_{qa['hash']}")
        odds = b.text_input("Odds you got (optional)",
                            value=(f"{parsed['parlay_odds']:+d}"
                                   if parsed.get("parlay_odds") else ""),
                            placeholder="+650", key=f"qa_odds_{qa['hash']}")
        qa_book = c.text_input("Book (optional)", placeholder="FanDuel…",
                               key=f"qa_book_{qa['hash']}")
        picked = [(leg, row) for leg, row, on in
                  zip(parsed["legs"], matched, checked) if on]
        c, d = st.columns(2)
        if c.button("➕ Add to parlay", type="primary", width="stretch",
                    key="qa_add", disabled=not picked):
            legs = st.session_state.setdefault("parlay", {})
            added = skipped = 0
            for leg, row in picked:
                if not row:
                    skipped += 1
                elif pk(row) in legs:
                    skipped += 1
                else:
                    legs[pk(row)] = row
                    added += 1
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
                    r2["_leg"] = {**(row.get("_leg") or {}),
                                  "odds": leg.get("odds")}
                    rows.extend(_ticket_rows([r2]))
                    if row.get("price"):
                        seen_dec *= execution.decimal(row["price"]) or 1.0
                    else:
                        seen_ok = False
                else:  # unmatched: keep it on the ticket, ungraded
                    seen_ok = False
                    who = leg.get("player") or leg.get("team") or leg["side"]
                    rows.append({
                        "market": leg["market"], "selection": who,
                        "side": leg["side"], "point": leg.get("line"),
                        "price": leg.get("odds"),
                        "execution_price": leg.get("odds"), "prob": None,
                        "pick": quickadd.leg_label(leg), "game": "",
                        "sport": st.session_state.get("sport")})
            price = parse_odds(odds) if odds.strip() else None
            if odds.strip() and price is None:
                st.error("Odds look off. Use American odds like "
                         "+650, or leave it empty.")
                return
            seen_price = _american_int(seen_dec) if seen_ok and seen_dec > 1 else None
            if price is None:
                price = seen_price
            err = core.save_ticket(rows, price=price, stake=stake or None,
                                   book=qa_book.strip() or None,
                                   source="text", seen_price=seen_price)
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


def auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts):
    """Pulls every game of tonight's slate that needs it: games with no pull yet, games starting within
    90 minutes whose pull is over 20 minutes old (re-pulls only the odds that moved; injuries, lineups
    and stats always refresh), and anything older than the 'Reuse a saved pull' setting."""
    if not auto_pull_on():
        return
    last = st.session_state.setdefault("auto_at", {})
    now_ = datetime.now(timezone.utc)
    if sport in last and (now_ - last[sport]).total_seconds() < AUTO_EVERY_MIN * 60:
        return
    try:
        _, games = tonight_games(list_events(sport))
    except Exception as e:
        # Say so and leave the throttle unarmed so the next open retries;
        # silently returning here left 11h-old boards with no explanation.
        core.log_fail(f"{sport} auto-pull", e)
        st.session_state["auto_msg"] = (sport, "⚠️ Automatic pull couldn't check "
                                               "tonight's games — tap 🔄 Refresh "
                                               "tonight's board for fresh prices.")
        return
    last[sport] = now_
    boards = load_boards(sport, [g["id"] for g in games]) if games else {}
    due = []
    for g in games:
        mins = (ts(g["commence_time"]) - now_).total_seconds() / 60
        b = boards.get(g["id"])
        age = board_age_min(b) if b else None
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
        far_stale = any((ts(g["commence_time"]) - now_).total_seconds() / 60 > AUTO_FAR_H * 60
                        and boards.get(g["id"]) and (board_age_min(boards[g["id"]]) or 0) > 60
                        for g in games)
        st.session_state["auto_msg"] = (sport,
            f"Saved {sport} board ready — fresh pull closer to game time." if far_stale
            else f"All {len(games)} {sport} games already pulled and up to date.")
        return
    ok, left, _, _ = odds_key_status(core.odds_key())
    left = core.parse_credits(left)
    if not ok or left is None:
        # Automatic pulls fail CLOSED on unknown balance: unknown used
        # to skip every floor/budget check and spend blind.
        st.session_state["auto_msg"] = (sport, "⚠️ Skipped the automatic pull: "
                                               "couldn't verify API credits left.")
        return
    if left < AUTO_FLOOR:
        st.session_state["auto_msg"] = (sport, f"⚠️ Skipped the automatic pull: only {left:,} API credits left "
                                               f"(it stops under {AUTO_FLOOR:,}).")
        return
    est_each = credits_per_game(markets, sharp, exchanges, alts)
    if due and left - est_each * len(due) < AUTO_FLOOR:
        # Budget: only pull what fits above the credit floor, nearest first.
        due.sort(key=lambda gd: gd[0]["commence_time"])
        fit = max(0, (left - AUTO_FLOOR) // max(est_each, 1))
        if fit < len(due):
            st.session_state["auto_msg"] = (sport, f"⚠️ Auto-pull limited to {fit} of {len(due)} games "
                                                   f"to stay above {AUTO_FLOOR:,} credits ({left:,} left).")
            due = due[:fit]
            if not due:
                return
    done, failed = 0, 0
    with st.status(f"Getting tonight's {sport} games ready: {len(due)} to pull…", expanded=False) as box:
        bar = st.progress(0.0)
        for i, (g, kind) in enumerate(due):
            bar.progress(i / len(due), f"{g['away_team']} @ {g['home_team']}: odds, injuries, lineups, matchups")
            try:
                if kind == "refresh":
                    core.get.clear()  # never stamp cached quotes as fresh
                fn = load_game if kind == "new" else core.refresh_game
                gv = fn(sport, g, markets, sharp, exchanges, stale_min, min_prob, alts=alts,
                        team_props=st.session_state.get("team_props", True))
                done += 1
                c = core.parse_credits(gv.get("credits"))
                if c is None:
                    box.write("Stopped early: credit balance unknown after pull.")
                    break
                if c < AUTO_FLOOR:
                    box.write(f"Stopped early: credits down to {c:,}.")
                    break
            except Exception as e:
                failed += 1
                if isinstance(e, requests.HTTPError):
                    box.write(f"Odds API error: {e}")
                    break
                # say why a game failed instead of failing quietly
                core.log_fail(f"{sport} game pull", e)
                if failed == 1:
                    box.write(f"{g['away_team']} @ {g['home_team']} failed: {type(e).__name__}: {e}")
        bar.progress(1.0)
        box.update(label=f"{sport}: pulled {done} game{'s' if done != 1 else ''}"
                         + (f", {failed} failed" if failed else "") + " · injuries, lineups and matchups updated",
                   state="complete" if not failed else "error")
    boards_cached.clear()
    odds_key_status.clear()
    st.session_state.pop("gv", None)
    spent = f" · ~{est_each * done} credits" if done else ""
    st.session_state["auto_msg"] = (sport, f"Pulled {done} of {len(due)} {sport} games when you opened the app "
                                           f"({datetime.now(LOCAL_TZ):%-I:%M %p}){spent}.")


# ---------- 🎲 Sim: Betting Sim's full-roster simulator, Flex picks, and totals & moneyline ----------
SIM_SPORTS = bsim.engine.SPORTS
NBA_COLS = [("min", "Min"), ("pts", "Pts"), ("reb", "Reb"), ("ast", "Ast"), ("fg3m", "3PM")]
NHL_COLS = [("toi", "TOI"), ("hsog", "SOG"), ("hpts", "Pts"), ("hg", "G"), ("ha", "A"), ("hhit", "Hits"), ("hblk", "Blk")]
NFL_COLS = [("pyds", "Pass yds"), ("cmp", "Cmp"), ("ryds", "Rush yds"), ("rec", "Rec"), ("recyds", "Rec yds"), ("td", "TD")]
SIM_COLS = {"NBA": NBA_COLS, "NHL": NHL_COLS, "NFL": NFL_COLS}


@st.cache_resource(ttl=1200, show_spinner=False)
def sim_data(sport):
    return bsim.data.load(sport)


@st.cache_data(ttl=600, show_spinner=False)
def ud_lines(sport):
    return bsim.flex.pull_underdog(sport)


@st.cache_data(ttl=600, show_spinner=False)
def kalshi_props(sport):
    return bsim.flex.pull_kalshi(sport)


def sim_lines(sport, D):
    """{sim game id: (lines, board rows)}: live lines pulled on this tab, else a saved board (free)."""
    out = {}
    for gv in boards_cached(sport).values():
        g = bsim.engine.game_for(D, sport, gv["game"]["home_team"], gv["game"]["away_team"])
        if g:
            out[g["id"]] = (bsim.engine.lines_from_rows(gv["rows"], gv["game"]["home_team"]), gv["rows"])
    live = st.session_state.get(f"sim_live_{sport}")
    if live:
        for gid, L in live["lines"].items():
            old = out.get(gid, ({}, []))
            out[gid] = ({**old[0], **L}, old[1])
    return out


def pull_live_lines(sport, D):
    data, left = core.get(f"{BASE}/{SPORTS[sport][0]}/odds", apiKey=core.odds_key(), regions="us",
                          markets="h2h,spreads,totals", oddsFormat="american")
    lines = {}
    for ev in data:
        g = bsim.engine.game_for(D, sport, ev["home_team"], ev["away_team"])
        if g:
            lines[g["id"]] = bsim.engine.lines_from_odds(ev)
    st.session_state[f"sim_live_{sport}"] = {"lines": lines, "at": datetime.now(LOCAL_TZ), "left": left}
    return len(lines)


def _game_label(g):
    try:
        when = bsim.engine.start_of(g).astimezone(LOCAL_TZ).strftime("%a %-I:%M %p")
    except Exception:
        when = g.get("day", "")
    return f"{g['away']} @ {g['home']} · {when}"


def pc_(p):
    return "—" if p is None else f"{p * 100:.0f}%"


def _am(p):
    a = bsim.common.prob_to_am(p)
    return "—" if a is None else (f"+{a}" if a > 0 else str(a))


def sim_sig(sport, D):
    """Changes whenever new stats, a new pull or new live lines come in, so cached results rerun."""
    live = st.session_state.get(f"sim_live_{sport}")
    pulls = tuple(sorted((k, str(v["pulled"])) for k, v in boards_cached(sport).items()))
    return (sport, D.get("loaded"), pulls, live["at"].isoformat() if live else None)


def sim_memo(name, sig, fn):
    k = f"memo_{name}"
    m = st.session_state.get(k)
    if m and m[0] == sig:
        return m[1]
    v = fn()
    st.session_state[k] = (sig, v)
    return v


def _fmt_moves(moves):
    return "; ".join(f"{n} " + ", ".join(f"{d:+.1f} {lab}" for lab, d in ch) for n, _, ch in moves)


def _real(x):
    rs = x.get("real")
    if not rs:
        return ""
    t = "; ".join(f'{r["name"]} {r["label"]} {r["without"]:.1f} without vs {r["with"]:.1f} with '
                  f'({r["n_without"]} game{"s" if r["n_without"] != 1 else ""} without)' for r in rs)
    return f'<br><span>📒 This season, real games: {t}</span>'


def sim_splits(sport, D):
    st.caption("From this season's real box scores. With / without: how each teammate did in games a player "
               "played vs games he missed (only games where both were on the team). Plays well together: whose "
               "numbers rise and fall with his, for combos and Flex entries.")
    L = D.get("logs")
    if not L:
        st.info("Game logs didn't load. Try again in a few minutes.")
        return
    games = bsim.engine.slate(sport, D) or D["games"]
    if not games:
        st.info("No upcoming games.")
        return
    gid = st.selectbox("Game", [g["id"] for g in games], key=f"sp_g_{sport}",
                       format_func=lambda i: _game_label(next(g for g in games if g["id"] == i)))
    g = next(x for x in games if x["id"] == gid)
    team = st.radio("Team", [g["away"], g["home"]], horizontal=True, key=f"sp_t_{sport}_{gid}")
    tonight = {}
    for p in D["players"].get(team, []):
        out_ = bsim.nfl.OUT(p.get("st")) if sport == "NFL" else p.get("out")
        q = p.get("st") == "Questionable" if sport == "NFL" else p.get("q")
        if out_ or q:
            tonight[bsim.common.norm(p["n"])] = "out tonight" if out_ else "questionable"
    keyp = bsim.splits.key_players(sport, L, team, 16)
    nm = lambda pid: L["names"][pid] + (f" ({tonight[bsim.common.norm(L['names'][pid])]})"
                                        if bsim.common.norm(L["names"][pid]) in tonight else "")
    keyp.sort(key=lambda pid: bsim.common.norm(L["names"][pid]) not in tonight)   # tonight's news first
    if not keyp:
        st.info("No game logs for this team yet.")
        return
    pid = st.selectbox("Player", keyp, format_func=nm, key=f"sp_p_{sport}_{gid}_{team}")
    who = L["names"][pid]
    st.markdown(f"**With / without {who}**")
    ww = bsim.splits.with_without(sport, L, team, pid)
    if not ww:
        st.caption(f"{who} hasn't missed enough games this season (or played enough) to compare.")
    else:
        df = pd.DataFrame([{"Teammate": r["name"], "Stat": r["label"], f"With him": round(r["with"], 1),
                            "Without him": round(r["without"], 1), "Change": round(r["diff"], 1),
                            "Games (with / without)": f'{r["n_with"]} / {r["n_without"]}'} for r in ww[:14]])
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption("A handful of games swings a lot: treat 2–4 games without him as a hint, 5+ as a pattern. "
                   "The sim's version (Injuries & matchups tab) accounts for tonight's matchup too.")
    mains = bsim.splits.main_stats(sport, L, pid, team)
    mains = [k for k in mains if k not in ("min", "toi")]
    lab = dict(bsim.splits.STATS[sport])
    k = st.radio(f"Plays well together: {who}'s", mains, format_func=lab.get, horizontal=True,
                 key=f"sp_k_{sport}_{gid}_{pid}")
    stat, tg = bsim.splits.together(sport, L, team, pid, k)
    if not tg:
        st.caption("Not enough games together yet.")
        return
    rows_ = []
    for r in tg[:12]:
        rows_.append({"Teammate": r["name"], "Stat": r["label"],
                      f"When {who.split(' ')[-1]} is above his avg": round(r["hi"], 1),
                      "When he's below": round(r["lo"], 1),
                      "Link": ("▲ " if r["r"] > 0 else "▼ ") + bsim.splits.strength(r["r"]),
                      "Games": r["n"]})
    st.dataframe(pd.DataFrame(rows_), hide_index=True, width="stretch")
    st.caption("▲ = they tend to hit together: pairing both Overs (or both Unders) in a combo or Flex entry is "
               "more likely than the separate chances suggest, and riskier if one misses. ▼ = when one is up the "
               "other tends to be down: don't stack both Overs. Strong ≥ 0.5 correlation, moderate ≥ 0.3.")


def sim_report(sport, D):
    st.caption("Built from the simulator for every game on the slate, no credits used. Injuries: each game is "
               "simulated with tonight's lineup and again with the missing player back, so you see who picks up "
               "his share. Questionable: what changes if he sits. Matchups: what each defense gives up.")
    lines = sim_lines(sport, D)

    def build():
        out = []
        for g in bsim.engine.slate(sport, D):
            L, rows = lines.get(g["id"], ({}, []))
            try:
                out.append(bsim.report.game_report(sport, D, g, L, rows))
            except Exception:
                continue
        return out
    with st.spinner("Simulating every game with and without the injured players…"):
        reps = sim_memo(f"rep_{sport}", sim_sig(sport, D), build)
    if not reps:
        st.info("No upcoming games to report on.")
        return
    unit = "goals" if sport == "NHL" else "pts"
    big = 1.0 if sport == "NBA" else 0.3 if sport == "NHL" else 0.8
    for r in reps:
        g = r["g"]
        parts = []
        tl = r["tl"]
        if tl:
            lean = (f' <span class="pill p-ev">Lean {tl["side"]} {tl["tot"]:g}</span>' if tl["lean"] else "")
            parts.append(f'<div class="leg"><div>Total <b>{tl["tot"]:g}</b> · sim {tl["proj"]:.1f} · Over '
                         f'{pc_(tl["pO"])} vs books {pc_(tl["fairO"])}{lean}</div></div>')
        for x in r["inj"]:
            tot = (f' · game total {x["total"]:+.1f} {unit}' if abs(x["total"]) >= big else "")
            mv = _fmt_moves(x["moves"]) or "his minutes spread thin across the lineup (no one moves much)"
            parts.append(f'<div class="leg"><div>🚑 <b>{x["name"]}</b> ({x["team"]}, {x["status"]}){tot}<br>'
                         f'<span>Picks up the slack: {mv}</span>{_real(x)}</div></div>')
        for x in r["q"]:
            tot = (f' · game total {x["total"]:+.1f} {unit}' if abs(x["total"]) >= big else "")
            mv = _fmt_moves(x["moves"]) or "small effect either way"
            parts.append(f'<div class="leg"><div>❓ <b>{x["name"]}</b> ({x["team"]}, {x["status"]}): if he sits{tot}<br>'
                         f'<span>{mv}</span>{_real(x)}</div></div>')
        if r["match"]:
            parts.append('<div class="leg"><div>🆚 <b>Matchups</b><br><span>' + "<br>".join(r["match"][:6])
                         + "</span></div></div>")
        if r["props"]:
            rows_ = "".join(
                f'<br><span>{"🔺" if p["diff"] > 0 else "🔻"} {p["name"]} {p["bet"]}: lean <b style="color:#F2EFE6">'
                f'{p["side"]}</b> · sim {pc_(p["sim"])} vs books {pc_(p["books"])}'
                f'{" · " + p["why"] if p["why"] else ""}</span>' for p in r["props"])
            parts.append(f'<div class="leg"><div>🎯 <b>Props where the sim and books disagree</b>{rows_}</div></div>')
        elif not r["has_board"]:
            parts.append('<div class="leg"><div><span>Props compare once the game is pulled.</span></div></div>')
        a_, h_ = r["proj"]
        st.markdown(H(f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>{g["away"]} {a_:.1f} @ {g["home"]} '
                      f'{h_:.1f}</b> <span style="color:#8A9BB0">{_game_label(g).split(" · ")[1]} · {g["home"]} '
                      f'{pc_(r["ph"])} to win</span></div>{"".join(parts)}</div>'), unsafe_allow_html=True)


def sim_flex(sport, D):
    st.caption("Every Underdog Higher/Lower line the simulator covers, called Higher or Lower. Each chance is the "
               "calibrated sim blended with the market (sportsbooks from your saved pulls, plus Kalshi). "
               "With no market to check against, a pick has to clear a higher bar.")
    c1, c2, c3 = st.columns(3)
    n_pick = c1.radio("Entry", [6, 5], format_func=lambda n: f"{n}-pick Flex", horizontal=True, key="fx_n")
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
            ud = ud_lines(sport)
            ks, kerr = kalshi_props(sport)
            if not ud["n"]:
                box.update(label=f"No Underdog lines: {ud.get('err') or 'none for these stats'}", state="error")
                st.session_state.pop(key, None)
                return
            bar = st.progress(0.0)
            prog = lambda i, n, g: bar.progress((i + 1) / max(n, 1), f"Simulating {g['away']} @ {g['home']}")
            found, ent, ev, n_g, cfg = bsim.flex.scan(sport, D, ud["byKey"], ks, sim_lines(sport, D), n_pick,
                                                      hl=hl, mw=mw, progress=prog)
            st.session_state[key] = {"found": found, "ent": ent, "ev": ev, "n_g": n_g, "n": n_pick, "ud": ud["n"],
                                     "ks": len(ks), "kerr": kerr, "at": datetime.now(LOCAL_TZ)}
            box.update(label=f"Underdog: {ud['n']} lines · Kalshi: {kerr or str(len(ks)) + ' prices'} · "
                             f"{n_g} games simulated", state="complete")
    res = st.session_state.get(key)
    if not res:
        return
    found, ent = res["found"], res["ent"]
    if not found:
        st.info("No Underdog line clears the bar right now. That's normal: lines are usually close to fair.")
        return

    def row(x, i=None):
        c, side = x["c"], "▲ Higher" if x["c"]["side"] == "higher" else "▼ Lower"
        mk = (f"market {pc_(c['k'])}" if c["k"] is not None else "sim only")
        warn = []
        if x["q"]:
            warn.append(f"{x['inj'] or 'Questionable'}: check before the game")
        if x["neg"]:
            warn.append("works against " + ", ".join(dict.fromkeys(x["neg"]))[:60])
        if x["pos"]:
            warn.append("tends to hit or miss with " + ", ".join(dict.fromkeys(x["pos"]))[:60])
        tier_col = {"Strong": "p-ev", "Lean": "p-pr", "Check news": "p-warn"}[c["tier"]]
        w = f'<div style="color:#FFB020;font-size:.8rem">⚠ {" · ".join(warn)}</div>' if warn else ""
        return (f'<div class="leg"><div><b>{"" if i is None else f"{i}. "}{x["p"]["n"]}</b> {side} {x["u"]["line"]:g} '
                f'{bsim.dfs.LABEL[x["k"]]}<br><span>{x["g"]["away"]} @ {x["g"]["home"]} · {pc_(c["p"])} to hit · '
                f'{mk} · sim median {x["med"]:g}</span>{w}</div><div><span class="pill {tier_col}">{c["tier"]}</span>'
                f'</div></div>')
    n = res["n"]

    def as_leg(x):
        """An Underdog Flex pick as a parlay leg."""
        name, line, lab = x["p"]["n"], float(x["u"]["line"]), bsim.dfs.LABEL[x["k"]]
        hi = x["c"]["side"] == "higher"
        return {"sport": sport, "event_id": f"ud-{x['g']['id']}", "game": f"{x['g']['away']} @ {x['g']['home']}",
                "time": "", "market": lab, "selection": name, "player/team": name, "side": "Over" if hi else "Under",
                "point": line, "pick": f"{'Higher' if hi else 'Lower'} {line:g}", "prob": round(x["c"]["p"] * 100, 1),
                "prices": {}, "best odds": "Underdog", "book": "Underdog", "src": "Underdog", "head": "",
                "alerts": (x["inj"] or "Questionable") if x["q"] else "", "lean": x["c"]["tier"],
                "sim": {"prob": round(x["c"]["p"] * 100, 1), "median": x["med"], "runs": bsim.common.GAME_RUNS}}

    def add_all(xs):
        legs = st.session_state.setdefault("parlay", {})
        for x in xs:
            l = as_leg(x)
            legs[pk(l)] = l
        st.toast(f"Sent {len(xs)} picks to the Parlay tab")
    if len(ent) == n and res["ev"]:
        ev = res["ev"]
        st.markdown(H(f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>Suggested {n}-pick entry</b></div>'
                      + "".join(row(x, i + 1) for i, x in enumerate(ent))
                      + f'<div style="margin-top:8px">Estimated return <b style="color:#F2EFE6">${ev["ev"]:.2f} per $1</b> '
                        f'(above $1.00 is a long-run profit if these chances are right) · all {n} hit {pc_(ev["all"])}. '
                        f'At most 2 per game; skips picks that work against each other.</div></div>'),
                    unsafe_allow_html=True)
        st.button(f"🎲 Send all {n} to Parlay", type="primary", width="stretch", key=f"fx_add_{sport}",
                  on_click=add_all, args=(ent,))
    else:
        st.markdown(H(f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>Best picks</b></div>'
                      + "".join(row(x, i + 1) for i, x in enumerate(ent))
                      + f'<div style="margin-top:8px">Only {len(ent)} pick{"" if len(ent) == 1 else "s"} clear the bar '
                        f'without conflicts, short of a {n}-pick entry. Waiting for more lines beats forcing weak picks in.'
                        f'</div></div>'), unsafe_allow_html=True)
    rest = [x for x in found if x not in ent][:15]
    if rest:
        st.markdown(H('<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>Other highlighted picks</b></div>'
                      + "".join(row(x) for x in rest) + "</div>"), unsafe_allow_html=True)
    st.caption(f"Scanned {res['at']:%-I:%M %p}. Strong = the market agrees; Check news = the market strongly "
               "disagrees, which usually means news the stats don't know yet.")


def sim_totals(sport, D):
    st.caption("Every game simulated. Backtested on 2022–25 closing lines: the sim showed no moneyline edge, so "
               "moneylines are information only. A total is a Lean (never Strong) when the sim gives one side "
               "4+ points more chance than the books.")
    live = st.session_state.get(f"sim_live_{sport}")
    a, b = st.columns(2)
    if a.button("Pull live lines (about 3 credits)", width="stretch", key=f"tl_pull_{sport}"):
        try:
            k = pull_live_lines(sport, D)
            st.toast(f"Lines for {k} games")
        except Exception as e:
            st.error(f"Couldn't pull lines: {e}")
    if b.button("🔄 Re-run every game", width="stretch", key=f"tl_run_{sport}"):
        st.session_state.pop(f"memo_tl_{sport}", None)
    if live:
        st.caption(f"Live lines from {live['at']:%-I:%M %p}" + (f" · {int(float(live['left'])):,} credits left"
                                                               if live.get("left") else ""))
    def build():
        lines = sim_lines(sport, D)
        res = []
        for g in bsim.engine.slate(sport, D):
            L = lines.get(g["id"], ({}, []))[0]
            R = bsim.engine.run(sport, D, g, L, n=bsim.common.GAME_RUNS)
            res.append({"g": g, "L": L, "ph": R["ph"], "pa": R["pa"], "tl": bsim.engine.total_lean(R),
                        "proj": float(np.mean(R["total"])), "hs": float(np.mean(R["sides"][0]["score"])),
                        "as": float(np.mean(R["sides"][1]["score"]))})
        return res
    with st.spinner("Simulating every game…"):
        res = sim_memo(f"tl_{sport}", sim_sig(sport, D), build)
    if not res:
        if not live and sport != "NFL":
            st.caption("Without lines the sim still projects every game; pull live lines (or open games on the "
                       "Tonight tab) to compare with the books.")
        return

    def card(r):
        g, L, tl = r["g"], r["L"], r["tl"]
        unit = "goals" if sport == "NHL" else "points"
        if tl:
            lean = (f'<span class="pill p-ev">Lean {tl["side"]} {tl["tot"]:g}</span> sim gives it '
                    f'{abs(tl["edge"]) * 100:.1f} points more chance' if tl["lean"] else '<span class="pill p-pr">Pass</span>')
            tot = (f'<div class="leg"><div>Total <b>{tl["tot"]:g}</b> · sim projects <b>{tl["proj"]:.1f}</b><br>'
                   f'<span>Over {pc_(tl["pO"])} · Under {pc_(1 - tl["pO"])} · books\' no-vig Over {pc_(tl["fairO"])}</span>'
                   f'</div><div style="text-align:right">{lean}</div></div>')
        else:
            tot = f'<div class="leg"><div>Sim projects <b>{r["proj"]:.1f}</b> total {unit}. No line to compare yet.</div></div>'
        bk = lambda am: "" if am is None else f" · book {fmt_odds(am)}"
        ml = (f'<div class="leg"><div><b>{g["away"]} {pc_(r["pa"])}</b><br><span>fair {_am(r["pa"])}{bk(L.get("aml"))}</span></div>'
              f'<div style="text-align:right"><b>{g["home"]} {pc_(r["ph"])}</b><br><span>fair {_am(r["ph"])}{bk(L.get("hml"))}'
              f'</span></div></div>')
        return (f'<div class="gh"><div style="font-size:1rem;color:#F2EFE6"><b>{g["away"]} {r["as"]:.1f} @ {g["home"]} '
                f'{r["hs"]:.1f}</b> <span style="color:#8A9BB0">{_game_label(g).split(" · ")[1]}</span></div>{tot}'
                f'<div style="margin-top:6px">Moneyline (info only)</div>{ml}</div>')
    leans = sorted([r for r in res if r["tl"] and r["tl"]["lean"]], key=lambda r: -abs(r["tl"]["edge"]))
    others = [r for r in res if r not in leans]
    if leans:
        st.markdown("**Totals with a lean**")
        st.markdown(H("".join(card(r) for r in leans)), unsafe_allow_html=True)
    else:
        st.caption("No total clears the 4-point lean right now.")
    st.markdown("**All other games**")
    st.markdown(H("".join(card(r) for r in others)), unsafe_allow_html=True)
    st.caption("Keep any total Lean small and track it: in the backtest totals swung from 44% to 64% by season.")


def sim_game(sport, D):
    from datetime import datetime as _dt, timezone as _tz
    games = [g for g in D["games"] if bsim.engine.start_of(g) > _dt.now(_tz.utc)]
    if not games:
        st.info("No upcoming games in the schedule yet.")
        return
    lines = sim_lines(sport, D)
    gid = st.selectbox("Game", [g["id"] for g in games], key=f"sg_{sport}",
                       format_func=lambda i: _game_label(next(g for g in games if g["id"] == i)))
    g = next(x for x in games if x["id"] == gid)
    L, rows = lines.get(gid, ({}, []))
    mkt = st.slider("Lean on Vegas (%)", 0, 100, 80, 10, key=f"sg_mkt_{sport}",
                    help="How far the game's score leans on the books' spread and total. 80% tested best.") / 100
    roster = {t: [p for p in D["players"].get(t, []) if (p.get("side", "O") == "O")] for t in (g["away"], g["home"])}
    is_out = (lambda p: bsim.nfl.OUT(p.get("st"))) if sport == "NFL" else (lambda p: bool(p.get("out")))
    with st.expander("Lineups and injuries"):
        st.caption(D.get("inj_msg", ""))
        out = {}
        for t in (g["away"], g["home"]):
            cand = [p for p in roster[t] if p.get("missed", 0) <= 6][:22]
            dflt = [p["id"] for p in cand if is_out(p)]
            names = {p["id"]: p["n"] + (f" ({p.get('inj') or p.get('st')})" if p.get("inj") or p.get("st") else "")
                     for p in cand}
            pick_ = st.multiselect(f"{t}: out tonight", list(names), default=dflt, format_func=names.get,
                                   key=f"sg_out_{sport}_{gid}_{t}")
            for p in cand:
                out[p["id"]] = p["id"] in pick_
        goalie = None
        if sport == "NHL":
            goalie = {}
            for t in (g["away"], g["home"]):
                gl = D["goalies"].get(t) or []
                if gl:
                    dflt = bsim.nhl.starter(D, t, g)
                    gid_ = st.selectbox(f"{t} starting goalie", [x["id"] for x in gl], key=f"sg_gk_{gid}_{t}",
                                        index=[x["id"] for x in gl].index(dflt["id"]),
                                        format_func=lambda i, gl=gl: next(f"{x['n']} (.{round(x['svp'] * 1000)} sv%)"
                                                                          for x in gl if x["id"] == i))
                    goalie[t] = gid_
    R = bsim.engine.run_adaptive(sport, D, g, L, mkt=mkt, out=out, goalie=goalie)
    hs, as_ = float(np.mean(R["sides"][0]["score"])), float(np.mean(R["sides"][1]["score"]))
    tl = bsim.engine.total_lean(R)
    tot_txt = (f"Total {tl['tot']:g}: Over {pc_(tl['pO'])} (books {pc_(tl['fairO'])})" if tl else
               f"Projected total {hs + as_:.1f}")
    wx = R.get("wx", {}).get("note") if sport == "NFL" else ""
    st.markdown(H(f'<div class="gh"><div class="ghm"><div class="tm">{g["away"]}<span style="font-size:2rem">{as_:.1f}'
                  f'</span><span style="font-size:.9rem;color:#8A9BB0">{pc_(R["pa"])} to win</span></div><div class="at">@</div>'
                  f'<div class="tm">{g["home"]}<span style="font-size:2rem">{hs:.1f}</span><span style="font-size:.9rem;'
                  f'color:#8A9BB0">{pc_(R["ph"])} to win</span></div></div><div>{tot_txt} · {R["runs"]:,} simulated games'
                  f'{" · " + wx if wx else ""}</div></div>'), unsafe_allow_html=True)
    mu = R.get("matchup") or {}
    if mu.get("notes"):
        pc = lambda v: f"{(v - 1) * 100:+.1f}%"
        with st.expander(f"⚔️ Matchup: {g['home']} scoring {pc(mu['h'])}, {g['away']} scoring {pc(mu['a'])}",
                         expanded=False):
            for x in mu["notes"]:
                st.markdown(f"- {x}")
            st.caption("On top of each team's season offense and defense ratings and the normal home edge. "
                       "Small samples are pulled toward no effect, and the total is capped at ±8% per team. "
                       "Defense \"allows +x%\" means it gives up more than usual there.")
    cols = SIM_COLS[sport]
    pl = bsim.engine.players(R)
    for i, t in ((1, g["away"]), (0, g["home"])):
        tab = []
        for side, team, p, stt in pl:
            if side != i or p.get("goalie"):
                continue
            r = {"Player": p["n"]}
            for k, lab in cols:
                a = stt.get(k)
                if a is None or not len(a):
                    r[lab] = None
                elif k == "td":
                    r[lab] = f"{np.mean(a > 0.5):.0%}"
                else:
                    r[lab] = round(float(np.mean(a)), 1)
            tab.append(r)
        if sport == "NFL":
            tab = [r for r in tab if any(isinstance(v, (int, float)) and v >= 5 for k, v in r.items()
                                         if k in ("Pass yds", "Rush yds", "Rec yds"))]
        st.markdown(f"**{t}** · average in the simulated games")
        st.dataframe(pd.DataFrame(tab), hide_index=True, width="stretch")
        s_ = R["sides"][i]
        if sport == "NHL" and s_.get("goalie"):
            st.caption(f"🥅 {s_['goalie']['n']} in goal: {np.mean(s_['gStats']['hsv']):.1f} saves on average "
                       f"(.{round(s_['goalie']['svp'] * 1000)} save % after shrinking toward league average)")
    # the board's props, if this game has been pulled
    keys = bsim.dfs.MARKET_KEY[sport]
    by = {}
    for _, _, p, stt in pl:
        by.setdefault(bsim.common.norm(p["n"]), stt)
    props = []
    for r in rows:
        k = keys.get(r["market"])
        if not k or r.get("alt") or r["side"] not in ("Over", "Yes"):
            continue
        stt = by.get(bsim.common.norm(r["selection"]))
        a = bsim.dfs.arr_for(stt, k) if stt else None
        if a is None or not len(a):
            continue
        line = 0.5 if r.get("point") is None else float(r["point"])
        p_ = bsim.dfs.calibrate(bsim.common.over_prob(a, line), k)
        bk = r.get("prob_market", r["prob"]) / 100
        props.append({"Player": r["selection"], "Bet": f"{r['market']} {'Over ' + format(line, 'g') if r['side'] == 'Over' else 'Yes'}",
                      "Sim": f"{p_:.0%}", "Books": f"{bk:.0%}", "Sim − books": round((p_ - bk) * 100, 1)})
    if props:
        st.markdown("**Props on your saved pull: sim vs books (Over side)**")
        df = pd.DataFrame(props).sort_values("Sim − books", key=abs, ascending=False)
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.caption("Open this game on the Tonight tab to pull its props, and they'll be compared with the sim here.")
    with st.expander("Check any line"):
        names = sorted({p["n"] for _, _, p, _ in pl})
        a, b, c = st.columns([2, 2, 1])
        who = a.selectbox("Player", names, key=f"sg_who_{gid}")
        kk = b.selectbox("Stat", bsim.dfs.KEYS_FOR[sport], format_func=bsim.dfs.LABEL.get, key=f"sg_k_{gid}")
        ln = c.number_input("Line", value=0.5, step=1.0, key=f"sg_ln_{gid}")
        stt = by.get(bsim.common.norm(who))
        arr = bsim.dfs.arr_for(stt, kk) if stt else None
        if arr is None or not len(arr):
            st.caption("The sim doesn't track that stat for this player.")
        else:
            p_ = bsim.dfs.calibrate(bsim.common.over_prob(arr, ln), kk)
            st.markdown(f"Over {ln:g}: **{p_:.0%}** · Under: **{1 - p_:.0%}** · sim median "
                        f"{bsim.common.median(arr):g} (calibrated on past seasons' stat lines)")


def sim_tab(sport):
    if sport not in SIM_SPORTS:
        st.info("The full-roster simulator covers the NFL, NBA and NHL. Pick one of those sports at the top.")
        return
    try:
        with st.spinner(f"Loading {sport} box scores and injuries…"):
            D = sim_data(sport)
    except Exception as e:
        st.error(f"Couldn't load the {sport} stats: {e}")
        return
    thru = f"stats through week {D['through_week']:g}" if sport == "NFL" else f"stats through {D['through']}"
    st.caption(f"{sport} simulator · {thru} · {D.get('inj_msg', '')}")
    labels = ["📰 Injuries & matchups", "👥 Teammate splits", "🏟️ Game sim", "📊 Totals & moneyline"]
    if st.session_state.get("show_flex"):
        labels.insert(2, "🎯 Flex picks")
    # One part at a time, like the main sections: st.tabs ran all four on
    # every tap, so opening Injuries also simulated every game's total
    # (~13 of the ~17 seconds the Sim took to open, Dec 16).
    key = f"sim_part_{sport}"
    if st.session_state.get(key) not in labels:
        st.session_state[key] = st.session_state.get(f"sim_last_{sport}") \
            if st.session_state.get(f"sim_last_{sport}") in labels else labels[0]
    part = st.segmented_control("Sim part", labels, key=key, label_visibility="collapsed")
    if part is None:  # tapping the open part again un-picks it; keep showing it
        part = st.session_state.get(f"sim_last_{sport}") or labels[0]
    st.session_state[f"sim_last_{sport}"] = part
    {"📰 Injuries & matchups": sim_report, "👥 Teammate splits": sim_splits, "🎯 Flex picks": sim_flex,
     "🏟️ Game sim": sim_game, "📊 Totals & moneyline": sim_totals}[part](sport, D)


# ---------- UI ----------
SPORT_LABEL = {"NBA": "🏀 NBA", "NHL": "🏒 NHL", "NFL": "🏈 NFL", "NCAAB": "🏀 College BB", "NCAAF": "🏈 College FB",
               "MLB": "⚾ MLB"}


@st.cache_data(ttl=300, show_spinner=False)
def games_tonight(sp):
    """How many games this sport has today (or on its next game day). Free call."""
    try:
        day, gs = tonight_games(list_events(sp))
    except Exception:
        return 0, None
    return len(gs), day


st.markdown(H(f"""<div class="mast"><div class="wm">Better Bets <i>AI</i></div>
<div class="dt"><b>{datetime.now(LOCAL_TZ):%A night}</b>{datetime.now(LOCAL_TZ):%b %-d}</div></div>"""),
            unsafe_allow_html=True)
ui_panels.health_banner()


def render_demo():
    """Real cards and charts, filled with sample picks. Off unless DEMO or ?demo=1."""
    if DEMO_MODE == "empty":
        st.markdown(ui_panels.empty_html(
            "No plays tonight",
            "Nothing cleared every check. That is a result, not a miss. Check back after the next pull."),
            unsafe_allow_html=True)
        return
    st.caption("Demo board. These picks are samples, not live odds. "
               "Leave DEMO unset and drop ?demo=1 to use the real board.")
    st.markdown(ui_panels.slate_html(demo_board.slate()), unsafe_allow_html=True)
    game_view(demo_board.game(), 60)
    st.subheader("Sport and market ROI")
    st.markdown(ui_panels.roi_bars(demo_board.roi_rows()), unsafe_allow_html=True)
    st.subheader("Calibration")
    st.caption("Bottom axis is the model's chance. Side axis is how often those picks hit. "
               "The green line is perfect calibration.")
    labels, predicted, actual = demo_board.calibration()
    st.markdown(ui_panels.calibration_svg(labels, predicted, actual), unsafe_allow_html=True)


if DEMO:
    render_demo()
    st.stop()

counts = {sp: games_tonight(sp) for sp in SPORTS}
st.markdown(ui_panels.slate_html(counts), unsafe_allow_html=True)
today = datetime.now(LOCAL_TZ).date()
_pending_view = st.session_state.pop("pending_view", None)
if _pending_view:
    _view = next((v for v in saved_views()
                  if v["name"].lower() == str(_pending_view).lower()), None)
    if _view:
        save_ui_prefs(**_view["settings"])
        if _view["settings"].get("sport") in SPORTS:
            if st.session_state.get("sport") != _view["settings"]["sport"]:
                st.session_state.pop("game", None)
                st.session_state.pop("gv", None)
            st.session_state.sport = _view["settings"]["sport"]
        for _k in [k for k in st.session_state
                   if k in ("sport_pills", "profile_name", "f_h2h",
                            "f_min_prob", "f_alts", "f_sharp",
                            "f_exchanges", "f_stale", "f_density")
                   or k.startswith("mk_")]:
            st.session_state.pop(_k, None)
        st.toast(f"▶️ View applied: {_view['name']}")
_prefs = ui_prefs()
if "sport" not in st.session_state:
    # Reopen on Justin's last sport; only fall back to most-games when unset.
    st.session_state.sport = _prefs.get("sport") if _prefs.get("sport") in SPORTS else \
        max(SPORTS, key=lambda sp: (counts[sp][1] == today, counts[sp][0]))


def sport_chip(sp):
    n, day = counts[sp]
    if not n:
        return f"{SPORT_LABEL[sp]} · off"
    return f"{SPORT_LABEL[sp]} · {n}" + ("" if day == today else f" {day:%a}")


picked = st.pills("Sport", list(SPORTS), format_func=sport_chip, key="sport_pills",
                  default=st.session_state.sport, label_visibility="collapsed")
if picked and picked != st.session_state.sport:
    st.session_state.sport = picked
    save_ui_prefs(sport=picked)
    st.session_state.pop("game", None)
    st.session_state.pop("gv", None)
sport = st.session_state.sport

with st.sidebar:
    st.header("Settings")
    profile_name = st.radio("Check profile", ["justin", "standard"],
                            index=0 if _prefs.get("profile") != "standard" else 1,
                            format_func=lambda k: "Justin (default)" if k == "justin" else "Standard 5 gates",
                            horizontal=True, key="profile_name")
    core.ACTIVE_PROFILE = profile_name
    if profile_name == "justin":
        core.H2H_MIN = st.slider("Head-to-head minimum", 0.40, 0.70, float(_prefs.get("h2h_min") or 0.55), 0.05, key="f_h2h",
                                 help="Hit rate vs this opponent, once there are 2+ games. "
                                      "55% means he has beaten them more often than not. "
                                      "The old bar was 34%, which a 1-for-3 clears.")
        st.caption("Justin: model must beat the Kalshi ask after fees, 70% floor on player props, "
                   "strong L5 and L10 vs the live line, no NBA threes, no 0.5 lines, "
                   "NHL player props off, NHL moneylines need starting goalies.")
    else:
        core.H2H_MIN = None
    min_prob = st.slider("Highlight bets that hit at least (%)", 50, 85, int(_prefs.get("min_prob") or 60), key="f_min_prob",
                         help="🔥 HIGH % on the Standard profile. Justin's profile uses hard checks instead, "
                              "including a 70% model floor on player props.")
    _prop_opts = PROP_MARKETS[sport]
    if profile_name == "justin" and sport == "NHL":
        _prop_default = []
    elif profile_name == "justin" and sport == "NBA":
        _prop_default = [m for m in _prop_opts[:DEFAULT_PROPS[sport]] if m != "player_threes"]
    else:
        _prop_default = _prop_opts[:DEFAULT_PROPS[sport]]
    _saved_mk = (_prefs.get("markets") or {}).get(f"{sport}:{profile_name}")
    if isinstance(_saved_mk, list):
        _prop_default = [m for m in _saved_mk if m in _prop_opts]
    markets = st.multiselect("Props to pull per game", _prop_opts,
                             default=_prop_default,
                             format_func=lambda k: MARKET_NAMES.get(k, k), key=f"mk_{sport}_{profile_name}",
                             help="Each prop type costs API credits per game opened. "
                                  "NHL player props start off in Justin's profile.")
    # Everyday filters stay visible above; odds-source/credit knobs
    # fold away — set once, rarely touched, and they were most of
    # the sidebar scroll on a phone.
    with st.expander("⚙️ Advanced — odds sources & credits", expanded=False):
        alts = st.toggle("Include alternate lines (every line, more credits)", value=bool(_prefs.get("alts")), key="f_alts",
                         help="Every line books hang (e.g. 19.5 → 34.5 points). Sharpens the % and finds "
                              "mispriced lines. Roughly doubles credits per game.")
        sharp = st.toggle("Include Pinnacle (sharpest odds)", value=_prefs.get("sharp", True) is not False, key="f_sharp",
                          help="Most accurate line in the market. +1x credits per pull.")
        exchanges = st.toggle("Include exchanges (Kalshi, Novig…)", value=bool(_prefs.get("exchanges")), key="f_exchanges",
                              help="Exchanges are sharp and add accuracy. +1x credits per pull.")
        tp_saved = core.team_props_on()
        team_props = st.toggle("Include team props", value=tp_saved, key="team_props",
                               help="Team totals plus 1st-half / 1st-quarter (NHL: 1st-period) lines, priced "
                                    "by the team model. Adds a few credits per game.")
        if team_props != tp_saved and core.SB_ON:
            try:
                core.save_setting("team_props", "1" if team_props else "0")
            except Exception:
                pass
        try:
            core._fit_market_blend([])
        except Exception:
            pass
        st.caption(core.learn_mod.blend_line())
        stale_min = st.slider("Drop prices older than (min)", 5, 120, int(_prefs.get("stale_min") or 30), key="f_stale",
                              help="A book that hasn't updated since news broke can show fake value")
        _dens_opts = ["auto", "compact", "full"]
        density = st.segmented_control(
            "Card density", _dens_opts, key="f_density",
            default=_prefs.get("density") if _prefs.get("density") in _dens_opts else "auto",
            format_func=lambda k: {"auto": "Auto (compact)", "compact": "Compact", "full": "Full"}[k],
            help="Auto is compact (phone-first): folds why/stats into one tap and "
                 "shrinks the ring. Full shows charts and every book on each card. "
                 "Failed checks and alerts stay visible either way.")
        st.toggle("Show Underdog Flex", value=False, key="show_flex",
                  help="Off by default. Justin doesn't use Underdog Flex.")
        st.caption(f"≈ {credits_per_game(markets, sharp, exchanges, alts)} credits per game pulled")
    st.divider()
    with st.expander("🔍 Scan settings", expanded=False):
        st.caption("Multi-game scan")
        max_games = st.slider("Games to scan", 1, 8, 3, help="Fewer games = fewer API credits used")
        min_ev = st.slider("Minimum value edge (%)", 0.0, 10.0, 2.5, 0.5,
                           help="Only show bets priced at least this much better than fair. Higher = fewer, stronger picks.")
        hide_flagged = st.toggle("Hide picks with alerts", value=False)
    st.divider()
    st.caption("💾 Saved views — your filters, one tap")
    _views = saved_views()
    if _views:
        _pick = st.selectbox("Saved view", [v["name"] for v in _views],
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
            "markets": {**(_prefs.get("markets") or {}),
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
              markets={**(_prefs.get("markets") or {}), f"{sport}:{profile_name}": markets})
# One section at a time. st.tabs runs the code of all 9 tabs on every tap, even the hidden ones,
# so each tap re-drew the whole app; a picker runs only the section that's open.
SECTIONS = ["🏟️ Tonight", "🎲 Sim", "🧾 Analyze a bet", "🧮 Check a prop",
            "🔍 Scan", "🎰 Parlay", "🏁 Recap", "📈 Record", "⚙️ Settings"]
# Apply a queued section jump (e.g. Tonight's Best 4 PLAYs -> parlay)
# BEFORE the nav widget exists; assigning its key afterwards crashes.
_pending_section = st.session_state.pop("pending_section", None)
if _pending_section in SECTIONS:
    st.session_state.section = _pending_section
if st.session_state.get("section") not in SECTIONS:
    st.session_state.section = st.session_state.get("last_section") or SECTIONS[0]
with st.container(key="section_nav"):
    section = st.segmented_control("Section", SECTIONS, key="section", label_visibility="collapsed")
if section is None:  # tapping the open section again un-picks it; keep showing it
    section = st.session_state.get("last_section") or SECTIONS[0]
st.session_state.last_section = section
_intro = experience.section_intro(section)
if _intro:
    st.caption(_intro)
if section == SECTIONS[0]:
    # Auto-load only on Tonight: opening Record/Settings/Sim must not
    # block on (or spend credits for) a board pull.
    auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts)
# The parlay builder uses the bets from Tonight's open game and the last scan, saved when those
# sections were shown, since the hidden sections no longer run.
pools = st.session_state.setdefault("parlay_pools", {})
if section == SECTIONS[0]:
    pools[(sport, "tonight")] = tonight_tab(sport, markets, sharp, exchanges, stale_min, min_prob, alts) or []
elif section == SECTIONS[1]:
    sim_tab(sport)
elif section == SECTIONS[2]:
    analyze_tab(sport)
elif section == SECTIONS[3]:
    check_tab(sport)
elif section == SECTIONS[4]:
    pools[(sport, "scan")] = scan_tab(sport, max_games, min_prob, min_ev, sharp, exchanges, stale_min,
                                      hide_flagged) or []
elif section == SECTIONS[5]:
    pool = {pk(r): r for r in pools.get((sport, "tonight"), []) + pools.get((sport, "scan"), [])}
    if not pool:  # direct entry in a new session: build from saved boards, free
        pool = {pk(r): r for gv in boards_cached(sport).values()
                for r in rejudge(gv, min_prob)["rows"]}
    n_games = len({r["event_id"] for r in pool.values()}) or 1
    parlay_tab(list(pool.values()), n_games)
elif section == SECTIONS[6]:
    recap_tab()
elif section == SECTIONS[7]:
    track_record()
else:
    settings_tab()
    st.divider()
    weights_section()
    st.divider()
    train_section(sport)

st.divider()
st.caption("Estimates only, not guarantees. Bet responsibly. 1-800-GAMBLER.")
slip_bar()
