import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import logutil

class E(Exception):
    def __init__(self, status, code=None, msg=None):
        super().__init__(msg or "err"); self.status_code=status; self.db_code=code; self.db_message=msg

# 403 RLS on one table != wrong key
m=logutil.classify_db_error(E(403,"42501","permission denied for table props_watchlist"),table="props_watchlist")
assert "service_role" in m and "403" in m and "rejected the key" not in m, m
# 401 = key
assert "rejected the key" in logutil.classify_db_error(E(401,None,"Invalid API key"))
# 404 missing table
assert "isn't in Supabase yet" in logutil.classify_db_error(E(404,"42P01","relation does not exist"))
# 400 missing column
assert "missing a column" in logutil.classify_db_error(E(400,"42703","column ev does not exist"))
# dedupe failures
logutil.FAILURES.clear()
for _ in range(40): logutil.log_fail("read props_outcomes", Exception("HTTP 403"))
assert len(logutil.recent(3600))==1 and logutil.FAILURES[0]["count"]==40
print("screenshot fixes ok")

# optional tickets failure: recorded with detail, excluded from banner recent()
logutil.FAILURES.clear()
e=E(403,"42501","permission denied for table props_tickets"); e.db_table="props_tickets"
logutil.log_fail("core.my_tickets", e, optional=True)
assert logutil.recent(3600)==[]
assert logutil.recent(3600, include_optional=True)[0]["detail"]=="HTTP 403 42501 · props_tickets"
# non-optional carries detail for banner
logutil.log_fail("read props_picks", e)
assert logutil.recent(3600)[-1]["detail"].startswith("HTTP 403")
print("tickets optional ok")

# --- Dec 15 card outline + cryptic labels (Panthers @ Bruins screenshot) ---
# Even outline: no ticket-stub notches, dashed stub line, or inset accent.
# The base stylesheet moved to app_style.py; it comes first, as it did in app.py.
_app = open(os.path.join(os.path.dirname(__file__), "..", "app_style.py")).read() \
    + open(os.path.join(os.path.dirname(__file__), "..", "app.py")).read()
assert "circle 11px" not in _app, "perforation notch mask is back"
assert 'class="perf"' not in _app and ".perf {" not in _app, "dashed stub line is back"
assert "inset 3px 0 0" not in _app, "inset left accent is back"
assert "inset 4px 0 0 var(--ca" not in _app, "game-card side edges are back"
assert "even card outline" in _app and "border: 1.5px solid var(--edge) !important" in _app
assert 'selectbox("Parlay legs"' in _app and 'label_visibility="collapsed")' not in _app.split('selectbox("Parlay legs"')[1][:400]

# Human labels: stub streamlit so ui_panels imports offline.
import types
sys.modules.setdefault("streamlit", types.ModuleType("streamlit"))
import ui_panels
_row = {"sport": "NHL", "market": "Game Total", "side": "Over", "point": 5.5,
        "selection": "Over", "kalshi": {"ticker": "KXNHLTOTAL-26DEC15FLABOS-6",
        "action": "YES", "ask_cents": 58, "depth": 60010}}
_kx = ui_panels.kalshi_line(_row)
assert "KXNHLTOTAL" not in _kx, _kx  # raw ticker not in the price box
assert "Kalshi · Over 5.5 goals" in _kx, _kx
assert "60,010 contracts available at this price" in _kx, _kx
assert "58¢" in _kx and "per contract" in _kx, _kx
# ticker still reachable for finding the market (More -> copy control)
assert "KXNHLTOTAL-26DEC15FLABOS-6" in ui_panels.copy_text(_row)
# price line no longer repeats the price shown in the box below it
_pl = ui_panels.price_line(_row)
assert _pl == "", _pl
assert ui_panels.recent_label("L20: 14/20") == "Last 20 games: hit 14 of 20"
assert ui_panels.recent_label("L10: 7/10 · avg 28.4") == \
    "Last 10 games: hit 7 of 10 · averaged 28.4 per game"
assert ui_panels.recent_label("W, W, L") == "W, W, L"
assert ui_panels.check_label("L10") == "Last 10"
assert ui_panels.kalshi_label({"market": "Moneyline", "selection": "Boston Bruins"}) == \
    "Kalshi · Boston Bruins to win"
_gates = open(os.path.join(os.path.dirname(__file__), "..", "gates.py")).read()
assert "kq['ticker']" not in _gates, "raw ticker back in check details"
print("card outline + labels ok")

# --- Dec 15 6:53pm screenshot: Best 4 PLAYs -> parlay crashed ---
# _open_parlay assigned st.session_state.section inline from Tonight's
# buttons, after the nav segmented_control (key="section") had already
# instantiated -> StreamlitWidgetAlreadyInstantiatedError. It must queue
# pending_section, applied before the nav widget is created.
_open = _app.split("def _open_parlay():")[1].split("def slip_bar")[0]
assert "st.session_state.section" not in _open, \
    "_open_parlay assigns the nav widget key inline again (crash)"
assert 'st.session_state.pending_section = "🎰 Parlay"' in _open
_nav = _app.split("SECTIONS = [")[1].split("pools = st.session_state")[0]
assert _nav.index('pop("pending_section"') < _nav.index('key="section"'), \
    "pending_section must be applied before the nav widget is created"
# Both inline Tonight buttons and the slip-bar callback route through it.
assert _app.count("_open_parlay()") == 5  # def + Best + Safest + slip Place bet + Explore parlay bar
assert "on_click=_open_parlay" in _app
print("parlay nav jump ok")

# --- Pass 50 slice C: eye-catching phone UI ---
# Edge number on the card, red at negative EV; bar-only where the read
# strip already prints it (full density).
_e = ui_panels.edge_html({"edge_pp": 4.2, "ev_units": 0.08, "ev": 8.0})
assert "Edge vs price <b>+4.2 pts</b> · EV <b>+0.08u</b>" in _e and "neg" not in _e, _e
_e = ui_panels.edge_html({"edge_pp": -1.3, "ev_units": -0.05, "ev": -5.0})
assert 'class="edge-l neg"' in _e and 'class="edge neg"' in _e, _e
_e = ui_panels.edge_html({"edge_pp": 4.2, "ev_units": 0.08}, label=False)
assert "edge-l" not in _e and 'class="edge"' in _e, _e
assert ui_panels.edge_html({}) == ""
assert "EV <b>+3.1%</b>" in ui_panels.edge_html({"ev": 3.1})  # no edge_pp/ev_units fallback
# Kalshi ask printed once: empty price line, cents only in the .kx box.
assert ui_panels.price_line(_row) == "" and "58¢" in ui_panels.kalshi_line(_row)
assert "-110" in ui_panels.price_line({"best odds": "-110", "book": "FanDuel"})

# CSS layer sits after the PR #45 even-outline block (earlier layers lose),
# verdict borders cover NO/PENDING/OUT, badges are static, and the
# reduced-motion kill switch is the last word in the style block.
_css = _app.split("</style>")[0]
assert _css.index("pass 50 slice C") > _css.index("even card outline")
for _sel in (".tk.v-no)", ".tk.v-pending)", ".tk.v-out)",
             ".tk.v-no .tk-pick, .tk.v-out .tk-pick",
             ".tk.v-no .vd-no", ".vr-l.lean-pass", ".kx-badge.no {background: #C92A3A;}",
             ".slip .pay b {color: #067A3F;}",
             ".tk.v-play .vd, .tk.v-high .vd {animation: none !important;",
             ".ring .ga {animation: sweep .45s", ".ring .rv {animation: none;}",
             ".ring .gk {animation: pop .3s .35s both;}",
             ".lv-live::before", "@keyframes lvPulse",
             ".tk-name.fit-m {font-size: 1.22rem !important;}",
             ".tk-name.fit-s {font-size: 1.05rem !important;}",
             ".bks summary {min-height: 40px;",
             ".pill {white-space: normal; overflow-wrap: anywhere; max-width: 100%;}",
             ".hc {white-space: normal; line-height: 1.15;}",
             ".ck {overflow-wrap: anywhere;}",
             ".kx {padding: 8px 10px; margin-top: 6px;}", ".kx-ask {font-size: 1.35rem;}",
             ".status-strip .ss-best", ".status-strip .ss-best {color: var(--gold); font-weight: 700;}",
             '[data-testid="stSpinner"] {color: var(--gold);}'):
    assert _sel in _css, _sel
assert _css.rstrip().endswith("}") and \
    _css.rindex("prefers-reduced-motion") > _css.rindex("stSpinner"), \
    "reduced-motion re-assert must close the style block"
assert "border: 1.5px solid var(--edge) !important" in _css  # #45 outline kept

# Builders: card border verdict = pill verdict, name fit both densities,
# live emoji stripped at render (feeds.py still bakes it into the text),
# tonight Best PLAY gold class, empty states through empty_html.
assert _app.count('class="tk-name {fit(name, 16, 21)}"') == 2
assert "vcls = (ui_panels.effective_verdict(r) or \"no\").lower()" in _app
assert 'class="vd vd-{cls}"' in _app and '" lean-pass" if lean == "Pass"' in _app
# The Recap tab's live pill ("rcap-live") draws its own 🔴 on purpose; any
# other 🔴 in app.py would be a card baking the live emoji back in.
_recap_pill = "f\"🔴 {game.get('label') or 'Live'}\""
assert 'replace("🔴 ", "", 1)' in _app and _app.replace(_recap_pill, "").count("🔴") == 1
assert "ui_board.ticket_html(" in _app  # the best PLAY is the ticket now
assert '"Nothing passes yet"' in _app and '"No games pulled yet"' in _app
print("pass 50 slice C ok")

# A board row's edge_pp is app-vs-books; the label "Edge vs price" must use the price.
_e = ui_panels.edge_html({"edge_kind": "model", "edge_pp": -10.5, "prob": 71.2, "price": -180, "ev": 10.8})
assert "Edge vs price <b>+6.9 pts</b>" in _e and "-10.5" not in _e, _e
_e = ui_panels.edge_html({"edge_kind": "model", "edge_pp": 17.0, "prob": 71.0, "price": 100,
                          "kalshi": {"ask_cents": 42}, "ev_units": 0.12})
assert "Edge vs price" in _e and "+17.0" not in _e, _e
_e = ui_panels.edge_html({"edge_kind": "model", "edge_pp": 3.0, "ev": 2.0})   # no price: EV only
assert "Edge vs price" not in _e and "EV <b>+2.0%</b>" in _e, _e
