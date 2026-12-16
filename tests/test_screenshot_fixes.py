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
_app = open(os.path.join(os.path.dirname(__file__), "..", "app.py")).read()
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
# price line no longer repeats the cents shown in the box below it
_pl = ui_panels.price_line(_row)
assert "58¢" not in _pl and "58% implied chance" in _pl, _pl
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
assert _app.count("_open_parlay()") == 3  # def + Best + Safest
assert "on_click=_open_parlay" in _app
print("parlay nav jump ok")
