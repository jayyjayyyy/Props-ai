"""Glass everywhere: the look of the app and the pieces of the nightly board.

Pure strings, no Streamlit. SKIN_CSS goes in after app_style.BASE_CSS and
before the Settings theme, so True black and High contrast still win. The
--g-* values here are the ones ui_propsmadness.GLASS_CSS draws Explore and
Research with, so every page shares one set.

Shine is kept for cards and the one button to press. Color means one thing:
  mint   a PLAY, a chance above the price, the main button
  cyan   what is selected      gold  HIGH %, and what the price needs
  red    a miss, or a chance below the price
"""
import html

import ui_guard

_BOOKS = {
    "draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM",
    "williamhill_us": "Caesars", "betrivers": "BetRivers", "fanatics": "Fanatics",
    "espnbet": "ESPN BET", "pinnacle": "Pinnacle", "hardrockbet": "Hard Rock",
    "ballybet": "Bally Bet", "betonlineag": "BetOnline", "lowvig": "LowVig",
    "mybookieag": "MyBookie", "betus": "BetUS", "fliff": "Fliff",
    "kalshi": "Kalshi", "novig": "Novig", "prophetx": "ProphetX",
}


def _esc(x):
    return html.escape(str(x if x is not None else ""), quote=True)


def book_name(book):
    """'Williamhill_Us' -> 'Caesars'. Unknown books keep their own name."""
    raw = str(book or "").strip()
    return _BOOKS.get(raw.lower().replace(" ", ""), raw.replace("_", " "))


def rail_html(app, need, what="to hit"):
    """The app's chance drawn against the chance the price needs. Fixed 0 to 100
    scale on every card, so two bars can be compared by eye."""
    app = ui_guard.finite(app, None)
    need = ui_guard.finite(need, None)
    if app is None:
        return ""
    app = max(0.0, min(100.0, app))
    cls, mark, right = "", "", ""
    if need is not None and 0 < need < 100:
        gap = app - need
        # Within half a point the two print as the same number: call it even.
        cls = " over" if gap > .5 else " under" if gap < -.5 else ""
        mark = f'<i class="rail-need" style="left:{need:.1f}%"></i>'
        right = f'<span class="rail-r"><i>price </i>needs <b>{need:.0f}%</b></span>'
        label = f"{app:.0f}% {what}, the price needs {need:.0f}%"
    else:
        label = f"{app:.0f}% {what}"
    return (f'<div class="rail{cls}" role="img" aria-label="{_esc(label)}">'
            f'<div class="rail-n"><span><b>{app:.0f}%</b> {_esc(what)}</span>{right}</div>'
            f'<div class="rail-t"><i class="rail-f" style="width:{app:.1f}%"></i>{mark}</div></div>')


def price_html(price, book):
    return (f'<div class="bt-price"><b>{_esc(price or "—")}</b>'
            f'<span>{_esc(book_name(book))}</span></div>')


def ticket_html(name, pick, where, app, need, price, book, why=""):
    """The top play: the bet, its price, and the chance against what the price needs."""
    return (f'<div class="ticket"><div class="ticket-m"><div class="ticket-k"><b>Top play</b><span>{_esc(where)}</span></div>'
            f'<div class="ticket-name">{_esc(name)}</div><div class="ticket-pick">{_esc(pick)}</div></div>'
            f'<div class="ticket-s"><b>{_esc(price or "—")}</b><span>{_esc(book_name(book))}</span></div>'
            f'<div class="ticket-b">{rail_html(app, need)}{f"<p>{_esc(why)}</p>" if why else ""}</div></div>')


def more_html(rows, title):
    """The picks past the cards, one line each. A plain list: st.dataframe pulled
    in pandas (about a second on a cold server) and scrolled sideways on a phone."""
    out = []
    for r in ui_guard.dict_rows(rows):
        v = str(r.get("_v") or "").lower()
        prob = ui_guard.finite(r.get("prob"), None)
        out.append(
            f'<li class="v-{_esc(v or "no")}"><div><b>{_esc(r.get("_title"))}</b>'
            f'<span>{_esc(r.get("_sub"))}</span></div>'
            f'<em>{"—" if prob is None else f"{prob:.0f}%"}</em>'
            f'<strong>{_esc(r.get("best odds") or "—")}</strong></li>')
    if not out:
        return ""
    return (f'<details class="more-list"><summary>{_esc(title)}</summary>'
            f'<ul>{"".join(out)}</ul></details>')


def slate_head_html(title, sub):
    return (f'<section class="bb-slate-hero"><div class="bb-slate-title" role="heading" aria-level="1">{_esc(title)}</div>'
            f'<p>{_esc(sub)}</p></section>')


SKIN_CSS = """
:root {
  --night:#050912; --rink:#101D32; --rink2:#1A2C47; --line:rgba(120,160,215,.28);
  --chalk:#F4F8FF; --fog:#B1C3D9; --hit:#5CEDB9; --miss:#FF9AA2; --heat:#FFCB5C; --gold:#FFCB5C;
  --deep:#070D18; --ink:#04130D;
  --display:'Barlow Condensed','Arial Narrow',sans-serif; --body:'DM Sans',system-ui,sans-serif;
  --g-page:radial-gradient(520px 340px at 85% -40px,rgba(56,213,240,.18),rgba(56,213,240,0) 70%),radial-gradient(460px 420px at -10% 420px,rgba(69,229,172,.11),rgba(69,229,172,0) 70%);
  --g-hero:radial-gradient(130% 60% at 25% 0%,rgba(170,248,255,.24),rgba(170,248,255,0) 65%),linear-gradient(180deg,#0F3A48,#071C27);
  --g-card:radial-gradient(120% 60% at 25% 0%,rgba(160,200,255,.13),rgba(160,200,255,0) 65%),linear-gradient(180deg,#13233B,#0A1322);
  --g-well:linear-gradient(180deg,rgba(2,10,18,.62),rgba(2,10,18,.36));
  --g-key:linear-gradient(180deg,rgba(150,190,235,.24) 0%,rgba(110,150,200,.11) 50%,rgba(110,150,200,.05) 51%,rgba(110,150,200,.12) 100%);
  --g-btn:rgba(130,170,220,.13); --g-on:linear-gradient(180deg,#2F86A0,#14485F 52%,#1A5A73);
  --g-go:linear-gradient(180deg,#B4FCE0 0%,#5CEDB9 46%,#2FD49B 54%,#45E5AC 100%);
  --g-seg:linear-gradient(180deg,#A9FBDA 0%,#4BE7B0 45%,#25BD89 100%);
  --g-edge:#2B4163; --g-dim:var(--fog); --g-mint:var(--hit); --g-red:var(--miss); --g-gold:var(--gold);
  --bb-bg:var(--night); --bb-surface:var(--rink); --bb-surface-2:var(--rink2);
  --bb-border:var(--line); --bb-border-strong:#48658A;
  --bb-mint:var(--hit); --bb-amber:var(--gold);
}
html body [data-testid="stAppViewContainer"] {background:var(--g-page),var(--night) !important;}
html body [data-testid="stHeader"] {background:transparent !important; border:0 !important; backdrop-filter:none !important; pointer-events:none;}
html body [data-testid="stHeader"] button {pointer-events:auto;}
/* A rerun keeps the page readable instead of fading it to a third. */
html body [data-stale="true"] {opacity:.82 !important; transition:opacity .2s ease .5s !important;}
html body :is(button,a,summary,input,[role="radio"],[tabindex]):focus-visible {outline:3px solid var(--gold) !important; outline-offset:2px !important;}

/* ---- header: name, date, menu ---- */
html body .mast {display:flex !important; align-items:center !important; gap:10px; margin:0 !important; padding:0 !important; border:0 !important;}
html body .mast::after, html body .mast::before {display:none !important;}
html body .mast .wm, html body .mast .wm i {font:800 1.75rem/1 var(--display) !important; letter-spacing:0 !important;
  color:var(--chalk) !important; background:none !important; -webkit-text-fill-color:var(--chalk) !important; text-shadow:none !important;}
html body .mast .dt {margin-left:auto; font:500 .84rem/1 var(--body) !important; letter-spacing:0 !important; text-transform:none !important; color:var(--fog) !important;}
html body .mast .bb-menu-open {display:inline-flex; align-items:center; gap:7px; min-height:44px !important; padding:0 16px !important; border-radius:22px !important;
  border:0 !important; background:var(--rink2) !important; color:var(--chalk) !important; box-shadow:none !important; font:600 .92rem/1 var(--body) !important; cursor:pointer;}
html body .mast .bb-menu-icon {color:var(--chalk) !important;}
html body .mast .bb-menu-open:hover {background:rgba(130,170,220,.24) !important;}
/* The page name is in the tabs right below; this copy is for screen readers. */
html body .bb-topbar {position:absolute !important; width:1px !important; height:1px !important; min-height:0 !important; margin:0 !important; overflow:hidden !important; clip-path:inset(50%);}
/* Stylesheets, scripts and markers hold no space in the page's column. */
html body [data-testid="stElementContainer"]:is(:has(.bb-topbar),:has(.bb-hide-sports),:has([data-testid="stMarkdownContainer"] > style)), html body [data-testid="stLayoutWrapper"]:has(> :is(.st-key-js_side_menu,.st-key-pm_scroll,.st-key-pm_narrow_sync)) {position:absolute !important; width:0 !important; height:0 !important; overflow:hidden !important;}

/* ---- navigation: tabs, leagues, pages ---- */
html body .st-key-nav_top {gap:10px !important;}
html body .st-key-nav_views {margin:0 !important; padding:0 !important; border:0 !important; border-radius:0 !important; background:none !important; box-shadow:none !important;}

/* every other chip row: quiet until picked, then cyan glass */
html body [data-testid="stButtonGroup"]:not(.st-key-nav_views *) button {border-radius:22px !important; border:1px solid var(--line) !important; background:transparent !important; box-shadow:none !important;}
html body [data-testid="stButtonGroup"]:not(.st-key-nav_views *) button p {font-family:var(--body) !important; font-weight:600 !important; color:var(--chalk) !important; text-shadow:none !important;}
html body [data-testid="stButtonGroup"]:not(.st-key-nav_views *) button:hover {border-color:var(--fog) !important;}
/* :not(#_) outranks the quiet look above, in menus too (they open outside the page) */
html body:not(#_) [data-testid="stButtonGroup"] button:is([aria-checked="true"],[aria-pressed="true"],[data-selected="true"],[kind$="Active"]) {background:var(--g-on) !important; border-color:#5FDDF0 !important; box-shadow:none !important;}
html body:not(#_) [data-testid="stButtonGroup"] button:is([aria-checked="true"],[aria-pressed="true"],[data-selected="true"],[kind$="Active"]) p {color:#FFF !important; -webkit-text-fill-color:#FFF !important;}
html body [data-testid="stButtonGroup"] button::before, html body [data-testid="stButtonGroup"] button::after {display:none !important;}
/* Markdown pulls the next block up by a line; these pieces carry their own spacing. */
html body [data-testid="stMarkdownContainer"]:has(> :is(section,.tk,.mu,.status-strip)) {margin-bottom:0 !important;}
html body [data-testid="stMain"] [data-testid="stButtonGroup"]:not(.st-key-nav_views *):not(.st-key-nav_pages *) button {flex:0 0 auto !important; width:auto !important; max-width:none !important;}
html body .st-key-sport_nav {margin:0 !important;}
/* Page and league: two equal drop-downs on one line; either fills the line alone. */
html body .st-key-nav_pick {display:flex !important; flex-flow:row nowrap !important; gap:8px !important; width:100% !important;}
html body .st-key-nav_pick > * {flex:1 1 0 !important; min-width:0 !important; width:auto !important;}
html body .st-key-nav_pick > *:not(:has([data-testid="stSelectbox"])), html body [data-testid="stMain"]:has(.bb-hide-sports) .st-key-nav_pick > *:has(.st-key-sport_nav) {display:none !important;}
/* Drop-downs: the arrow is part of the field, not a button of its own, and the whole field is a thumb tall. */
html body [data-testid="stSelectbox"] .react-aria-ComboBox > [role="group"] {min-height:44px !important; border-radius:14px !important;}
html body [data-testid="stSelectbox"] .react-aria-ComboBox button {flex:0 0 36px !important; width:36px !important; min-width:0 !important; min-height:0 !important; padding:0 !important; border:0 !important; border-radius:0 !important; background:none !important; box-shadow:none !important; outline:0 !important;}
html body [data-testid="stSelectbox"] .react-aria-ComboBox button svg {flex:none !important; width:20px !important;}
html body [data-testid="stSelectbox"] .react-aria-ComboBox input {outline:0 !important; box-shadow:none !important; text-overflow:ellipsis; min-width:0;}
html body .st-key-nav_pick input {font-weight:600 !important; padding-right:0 !important;}
html body .st-key-nav_pick .react-aria-ComboBox button {flex-basis:28px !important;}
html body [data-testid="stSelectboxVirtualDropdown"], html body [data-testid="stSelectboxVirtualDropdown"] > div {max-height:min(460px,60vh) !important;}
/* A narrow phone keeps "needs 53%" and the EV whole. */
html body .need :is(.nd,.ev) {white-space:nowrap !important;}
@media (max-width:380px) {html body .need {font-size:.84rem !important;} html body .need b {font-size:1.05rem !important;}}
/* Chips and tabs wrap onto another line instead of running off the screen. */
html body [data-testid="stMain"] [data-testid="stButtonGroup"]:not(.st-key-nav_pages *) > div, html body [data-testid="stMain"] [data-testid="stTabs"] [role="tablist"] {flex-wrap:wrap !important; overflow:visible !important; mask-image:none !important; -webkit-mask-image:none !important;}

html body .st-key-nav_pages {border:0 !important; border-top:1px solid var(--line) !important; border-radius:0 !important; background:var(--deep) !important; box-shadow:none !important; backdrop-filter:none !important;
  left:0 !important; right:0 !important; bottom:0 !important; transform:none !important; width:100% !important; max-width:none !important;
  padding:6px max(10px,calc(50% - 330px)) calc(6px + max(env(safe-area-inset-bottom,0px),var(--bb-vv-bottom,0px))) !important;}
html body .st-key-nav_pages [data-testid="stButtonGroup"] button {min-height:48px !important; border:0 !important; border-radius:14px !important; background:none !important;}
html body .st-key-nav_pages [data-testid="stButtonGroup"] button::before {display:none !important;}
html body .st-key-nav_pages [data-testid="stButtonGroup"] button p {font-size:.9rem !important; color:var(--fog) !important; -webkit-text-fill-color:currentColor !important;}
html body .st-key-phone_jumps button {min-height:40px !important;}
html body .st-key-phone_jumps button p {font-size:.88rem !important; color:var(--fog) !important;}

/* ---- buttons, fields, folds ---- */
html body :is(.stButton,.stDownloadButton,.stFormSubmitButton,[data-testid="stPopover"]) button {border-radius:14px !important; min-height:44px !important; border:1px solid var(--g-edge) !important; background:var(--g-btn) !important; color:var(--chalk) !important; box-shadow:none !important; text-shadow:none !important; backdrop-filter:none !important; -webkit-backdrop-filter:none !important;}
html body :is(.stButton,.stDownloadButton,.stFormSubmitButton,[data-testid="stPopover"]) button p {font-family:var(--body) !important; font-weight:600 !important; letter-spacing:0 !important; text-transform:none !important;}
html body :is(.stButton,.stDownloadButton,.stFormSubmitButton,[data-testid="stPopover"]) button:hover {border-color:var(--fog) !important;}
html body :is(.stButton,.stDownloadButton,.stFormSubmitButton) button:is([kind="primary"],[kind="primaryFormSubmit"]) {background:var(--g-go) !important; border-color:transparent !important;}
html body :is(.stButton,.stDownloadButton,.stFormSubmitButton) button:is([kind="primary"],[kind="primaryFormSubmit"]) p {color:var(--ink) !important; -webkit-text-fill-color:var(--ink) !important;}
html body [data-testid="stApp"] [data-testid="stMain"] .stButton button[kind="primary"] {box-shadow:inset 0 1px 0 rgba(255,255,255,.6) !important; filter:none !important;}
html body :is(.stButton,.stDownloadButton,.stFormSubmitButton) button:disabled {opacity:.45;}
html body [data-testid="stPopover"] {background:none !important; border:0 !important; box-shadow:none !important;}
html body :is(.stTextInput,.stNumberInput,.stTextArea) :is(input,textarea), html body [data-baseweb="select"] > div {background:var(--deep) !important; border-radius:12px !important;}
html body [data-testid="stExpander"], html body [data-testid="stExpander"] details {border-radius:14px !important; background:var(--rink) !important; border-color:var(--line) !important; box-shadow:none !important;}
html body [data-testid="stSidebar"] {background:var(--deep) !important;}
html body [data-testid="stMetric"], html body .tiles .tile {background:var(--rink) !important; box-shadow:none !important;}
html body :is([data-testid="stHeading"]) :is(h2,h3) {font-family:var(--display) !important; font-weight:900 !important; letter-spacing:0 !important; border:0 !important;}
html body :is(h2,h3,h4) {font-family:var(--display) !important;}
html body :is(.pm-more,.pm-block,.pm-chart) h3 {font-family:var(--body) !important; font-weight:700 !important; letter-spacing:0 !important;}
html body :is(h2,h3,h4) > span:not([data-testid]) {font-family:inherit !important;}
html body [data-testid="stHeading"] :is(h2,h3)::after {display:none !important;}
html body [data-testid="stHeading"] h3 {font-size:1.6rem !important;}

/* ---- tonight ---- */
html body .bb-slate-hero {display:block !important; margin:6px 0 0 !important; padding:0 !important; border:0 !important; border-radius:0 !important; background:none !important; box-shadow:none !important; min-height:0 !important;}
html body .bb-slate-hero::before, html body .bb-slate-hero::after {display:none !important;}
html body .bb-slate-hero .bb-slate-title {margin:0 !important; padding:0 !important; font:800 clamp(2.5rem,11.5vw,4rem)/.92 var(--display) !important; letter-spacing:-.01em !important; color:var(--chalk) !important; text-wrap:balance;}
html body .bb-slate-hero p {margin:8px 0 0 !important; font:500 1rem/1.4 var(--body) !important; color:var(--fog) !important;}
html body .bb-board-pulse {margin:0 !important; padding:0 !important; border:0 !important; background:none !important; box-shadow:none !important;}
html body .bb-board-pulse .status-strip {display:flex !important; flex-wrap:wrap; gap:6px 18px !important; padding:0 !important; margin:0 !important; border:0 !important; background:none !important; font:500 .95rem/1.4 var(--body) !important; color:var(--fog) !important;}
html body .bb-board-pulse .status-strip > span {display:inline-flex !important; align-items:center; gap:7px !important; padding:0 !important; border:0 !important; background:none !important; color:var(--fog) !important;}
html body .bb-board-pulse .status-strip > span::before {content:""; width:9px; height:9px; border-radius:50%; background:var(--fog);}
html body .bb-board-pulse .status-strip > span.play::before {background:var(--hit);}
html body .bb-board-pulse .status-strip > span.high::before {background:var(--gold);}
html body .bb-board-pulse .status-strip > span.warn::before {background:var(--miss);}
html body .bb-board-pulse .status-strip b {font:700 1rem/1 var(--body) !important; color:var(--chalk) !important;}
html body .st-key-best_filters, html body .st-key-slate_controls {margin:0 !important; padding:0 !important; border:0 !important; background:none !important; box-shadow:none !important;}
html body .st-key-best_filters [data-testid="stButtonGroup"] button, html body .st-key-slate_controls [data-testid="stButtonGroup"] button {min-height:42px !important; padding:0 13px !important;}
html body .st-key-slate_controls [data-testid="stButtonGroup"] > div, html body .st-key-best_filters [data-testid="stButtonGroup"] > div {gap:6px !important; flex-wrap:nowrap !important; overflow-x:auto !important; scrollbar-width:none; mask-image:none !important;}

/* ---- the top play ---- */
.ticket {display:grid; grid-template-columns:minmax(0,1fr) auto; gap:12px; align-items:center; padding:16px; border:1px solid #2A97A0; border-radius:22px; background:var(--g-hero); color:var(--chalk);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.38),0 14px 30px rgba(0,0,0,.42);}
.ticket-m {min-width:0;} .ticket-b {grid-column:1 / -1;}
.ticket-s {display:flex; flex-direction:column; justify-content:center; gap:3px; min-width:92px; padding:11px 12px; text-align:center; border:1px solid #3A8593; border-radius:16px; background:var(--g-key);}
html body .ticket-s b {font:800 2.1rem/1 var(--display) !important; font-variant-numeric:tabular-nums; color:var(--gold);}
html body .ticket-s span {font:500 .84rem/1.2 var(--body) !important; color:var(--fog);}
html body .ticket-k {display:flex; flex-wrap:wrap; gap:2px 10px; font:500 .87rem/1.3 var(--body); color:var(--fog);}
html body .ticket-k b {font-weight:700; color:#7BEBF6;}
html body .ticket-name {margin-top:7px; font:800 clamp(2rem,9vw,3rem)/.98 var(--display) !important; overflow-wrap:anywhere;}
html body .ticket-pick {margin-top:4px; font:600 1.08rem/1.25 var(--body) !important;}
html body .ticket p {margin:10px 0 0 !important; font:500 .94rem/1.42 var(--body) !important; color:var(--chalk);}

/* ---- chance against price ---- */
.rail {min-width:0;}
html body .rail-n {display:flex; align-items:baseline; justify-content:space-between; gap:10px; font:500 .88rem/1.2 var(--body);}
html body .rail-n span {font:inherit;}
html body .rail-n > span:first-child b {font:800 1.7rem/1 var(--display); font-variant-numeric:tabular-nums; margin-right:2px;}
html body .rail-r {white-space:nowrap;}
.rail-r b {font-weight:700;} .rail-r i {font-style:normal;}
.rail-t {position:relative; height:14px; margin-top:6px; border-radius:7px; background:var(--g-well); box-shadow:inset 0 1px 4px rgba(0,0,0,.6),inset 0 -1px 0 rgba(255,255,255,.08);}
.rail-f {position:absolute; inset:0 auto 0 0; border-radius:7px; background:linear-gradient(180deg,#C3D0E2,#7F92AE 50%,#64779A);}
.rail.over .rail-f {background:var(--g-seg);}
.rail.under .rail-f {background:linear-gradient(180deg,#FFC2C7,#F27782 50%,#D65965);}
.rail-need {position:absolute; top:-3px; bottom:-3px; width:2px; margin-left:-1px; background:var(--gold);}
html body .rail-r, html body .rail-r b {color:var(--gold);}

/* ---- cards ---- */
html body [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .tk) {gap:12px !important;}
html body [data-testid="stMain"] [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .tk.bt) {border:1px solid var(--g-edge) !important; border-radius:18px !important; background:var(--g-card) !important; box-shadow:inset 0 1px 0 rgba(255,255,255,.2) !important; padding:14px !important; margin:0 !important; transform:none !important;}
html body [data-testid="stMain"] [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .tk.bt.bt-ticket) {background:none !important; padding:0 !important; border:0 !important; box-shadow:none !important; border-radius:0 !important; overflow:visible !important;}
html body .tk.bt {margin:0 !important; padding:0 !important; border:0 !important; border-radius:0 !important; background:none !important; box-shadow:none !important; outline:0 !important; overflow:visible !important; animation:none !important;}
html body .tk.bt::before, html body .tk.bt::after {display:none !important;}
html body .tk.bt .bt-top {display:flex; align-items:center; gap:10px; min-height:24px;}
html body .tk.bt .bt-top .gm {flex:1 1 auto; min-width:0; font:500 .87rem/1.3 var(--body) !important; letter-spacing:0 !important; text-transform:none !important; color:var(--fog) !important; white-space:normal;}
html body .tk.bt .vd {flex:0 0 auto; padding:4px 11px !important; border:0 !important; border-radius:13px !important; box-shadow:none !important; transform:none !important; font:700 .82rem/1.2 var(--body) !important; letter-spacing:0 !important; text-transform:none !important; color:var(--ink) !important; -webkit-text-fill-color:var(--ink) !important; background:var(--fog) !important;}
html body .tk.bt .vd.vd-play {background:var(--g-seg) !important;}
html body .tk.bt .vd.vd-high {background:var(--gold) !important;}
html body .tk.bt .bt-main {display:grid; grid-template-columns:minmax(0,1fr) auto; gap:12px; align-items:center; margin:10px 0 13px;}
html body .tk.bt .tk-who {display:flex; align-items:center; gap:11px; min-width:0; margin:0 !important;}
html body .tk.bt .tk-who .im.hs {width:46px !important; height:46px !important; flex:0 0 46px; border:0 !important; box-shadow:none !important; background-color:var(--rink2);}
html body .tk.bt .tk-name {overflow:visible !important; font:800 1.55rem/1.08 var(--display) !important; letter-spacing:0 !important; color:var(--chalk) !important; white-space:normal !important; overflow-wrap:anywhere;}
html body .tk.bt .tk-pick {margin-top:4px; font:600 1rem/1.25 var(--body) !important; color:var(--chalk) !important; white-space:normal !important;}
html body .bt-price {text-align:right;}
html body .bt-price b {display:block; font:800 1.75rem/1 var(--display); font-variant-numeric:tabular-nums; color:var(--gold);}
html body .bt-price span {display:block; margin-top:3px; font:500 .82rem/1.2 var(--body); color:var(--fog);}
html body .tk.bt .vb {margin:9px 0 0 !important; font:500 .87rem/1.4 var(--body) !important; color:var(--fog) !important;}
html body .tk.bt .tk-foot {margin:11px 0 0 !important; padding:0 !important; border:0 !important;}
html body .tk.bt .tk-why {margin:0 0 8px !important; padding:0 !important; border:0 !important; border-radius:0 !important; background:none !important; font:500 .95rem/1.45 var(--body) !important; color:var(--chalk) !important;}
html body .tk.bt .tk-why.tk-kind {color:var(--fog) !important; font-size:.87rem !important;}
html body .tk.bt details.tk-more {margin:4px 0 0 !important; border:0 !important; background:none !important;}
html body .tk.bt details.tk-more > summary {display:flex !important; justify-content:space-between; align-items:center; width:100% !important; max-width:none !important; min-height:44px; margin:0 !important; padding:0 2px !important; border:0 !important; border-top:1px solid var(--line) !important; border-radius:0 !important; background:none !important; box-shadow:none !important; font:600 .92rem/1 var(--body) !important; color:var(--chalk) !important; text-align:left; cursor:pointer;}
html body .st-key-best_cards {display:grid !important; grid-template-columns:minmax(0,1fr); gap:12px !important;}
html body .st-key-best_cards > * {min-width:0; width:100% !important;}
html body [class*="st-key-btnrow_"] button {min-height:44px !important; padding:0 6px !important;}
html body [class*="st-key-btnrow_"] button p {font-size:.92rem !important; white-space:nowrap;}
html body [class*="st-key-btnrow_"] [data-testid="stPopover"] button > div > [aria-hidden="true"] {display:none !important;}
html body [class*="st-key-btnrow_"] [data-testid="stPopover"] button, html body [class*="st-key-btnrow_"] [data-testid="stPopover"] button > div {justify-content:center !important;}
html body :is(.st-key-best_head,.st-key-games_head) [data-testid="stPopover"] button {min-height:40px !important; border:0 !important; background:none !important; padding:0 !important;}
html body :is(.st-key-best_head,.st-key-games_head) [data-testid="stPopover"] button p {color:var(--fog) !important; font-size:.92rem !important;}
html body :is(.st-key-best_head,.st-key-games_head) {margin-top:14px; gap:6px !important; flex-wrap:nowrap !important;}
html body :is(.st-key-best_head,.st-key-games_head) > :last-child {flex:0 0 auto !important; width:auto !important;}

html body .tk.bt :is(.ps > *,.hr .hc) {background:var(--rink2) !important; background-image:none !important; border-color:transparent !important; box-shadow:none !important;}
html body .tk.bt .more-h {font:700 .95rem/1.3 var(--body) !important; letter-spacing:0 !important; text-transform:none !important; color:var(--chalk) !important;}
/* The Menu button opens the side menu, so Streamlit's own arrow (which sat on
   top of the app's name on a computer) is hidden while Menu is there. */
html body:has(.bb-menu-open) [data-testid="stExpandSidebarButton"] {visibility:hidden !important;}
html body :is(.tile .tv,.rs b,.pch-h b,.sd .pc,.mc b) {text-shadow:none !important;}
html body [data-testid="stPopoverBody"] {background:var(--rink) !important; border:1px solid var(--line) !important; border-radius:16px !important;}

/* the five checks, when they are on the card face */
html body .tk.bt .g5 {margin:10px 0 6px !important; padding:0 !important; border:0 !important; background:none !important;}
html body .tk.bt .g5-h {display:none !important;}
html body .tk.bt .g5-tile {min-height:56px !important; border:0 !important; background:var(--rink2) !important;}
html body .tk.bt .g5-tile span {letter-spacing:0 !important;}
html body .tk.bt .g5-foot {color:var(--fog) !important;}

/* ---- Explore, Favorites, Tracker ---- */
html body .pm-head h2 {margin:0 !important; padding:0 !important; font:800 2.5rem/.95 var(--display) !important; letter-spacing:0 !important;}
html body .pm-head h2 * {font:inherit !important;}
html body .pm-head .sub {font-size:.95rem !important; margin-top:6px !important;}
/* one sideways row each, so the first prop starts higher on a phone */
html body [data-testid="stMain"] .st-key-pm_leaguebar [data-testid="stButtonGroup"] > div {display:flex !important; flex-wrap:nowrap !important; gap:6px !important; overflow-x:auto !important; scrollbar-width:none;}
html body [data-testid="stMain"] .st-key-pm_chips [data-testid="stButtonGroup"] > div {display:flex !important; flex-wrap:wrap !important; gap:6px !important; overflow:visible !important;}
html body .st-key-pm_leaguebar [data-testid="stWidgetLabel"] {position:absolute !important; width:1px; height:1px; overflow:hidden; clip-path:inset(50%);}

/* ---- the rest of the list ---- */
.more-list {background:var(--g-card); border:1px solid var(--g-edge); border-radius:18px; overflow:hidden;}
html body .more-list summary {padding:15px; min-height:48px; font:600 .96rem/1.2 var(--body); color:var(--chalk); cursor:pointer;}
.more-list ul {list-style:none; margin:0; padding:0 15px 8px; max-height:26rem; overflow-y:auto;}
.more-list li {display:grid; grid-template-columns:minmax(0,1fr) 3rem 3.6rem; gap:8px; align-items:center; margin:0; padding:10px 0; border-top:1px solid var(--line); font-variant-numeric:tabular-nums;}
html body .more-list li b, html body .more-list li span {display:block; font:600 .93rem/1.3 var(--body); color:var(--chalk);}
html body .more-list li span {font-weight:500; font-size:.84rem; color:var(--fog);}
html body .more-list li em {font:700 1rem/1 var(--body); text-align:right; color:var(--fog);}
html body .more-list li strong {font:600 .95rem/1 var(--body); text-align:right; color:var(--chalk);}
html body .more-list li.v-play em {color:var(--hit);}
html body .more-list li.v-high em {color:var(--gold);}

/* ---- games: the whole tile opens the game ---- */
html body .st-key-games_grid {display:grid !important; grid-template-columns:minmax(0,1fr); gap:10px !important;}
html body .st-key-games_grid > * {min-width:0; width:100% !important;}
html body [class*="st-key-gametile_"] {position:relative; gap:0 !important;}
html body [class*="st-key-gametile_"] .mu {margin:0 !important; padding:15px 14px !important; border:1px solid var(--g-edge) !important; border-radius:18px !important; box-shadow:inset 0 1px 0 rgba(255,255,255,.2) !important;
  background:linear-gradient(var(--ca),var(--ca)) 0 0/5px 100% no-repeat,linear-gradient(var(--cb),var(--cb)) 100% 0/5px 100% no-repeat,var(--g-card) !important; transition:border-color .15s ease;}
html body [class*="st-key-gametile_"] .mu::before, html body [class*="st-key-gametile_"] .mu::after {display:none !important;}
html body [class*="st-key-gametile_"]:hover .mu {border-color:#5FDDF0 !important;}
html body [class*="st-key-gametile_"] .mu .nm {font:800 1.45rem/1 var(--display) !important; letter-spacing:0 !important; text-transform:none !important; color:var(--chalk) !important;}
html body [class*="st-key-gametile_"] .mu .t {font:700 1.08rem/1.2 var(--body) !important; color:var(--chalk) !important;}
html body [class*="st-key-gametile_"] .mu .cd {font:600 .8rem/1.3 var(--body) !important; letter-spacing:0 !important; text-transform:none !important; text-shadow:none !important; color:var(--fog) !important; animation:none !important;}
html body [class*="st-key-gametile_"] .mu .s {font:500 .86rem/1.3 var(--body) !important; color:var(--fog) !important; letter-spacing:0 !important; text-transform:none !important;}
html body [class*="st-key-gametile_"] .mu .s b {color:var(--hit) !important; font-weight:700;}
html body [class*="st-key-gametile_"] .mu .s em {color:var(--gold) !important; font-style:normal; font-weight:700;}
html body [class*="st-key-gametile_"] [data-testid="stElementContainer"]:has(.stButton) {position:absolute !important; inset:0; width:100% !important; height:100% !important; margin:0 !important;}
html body [class*="st-key-gametile_"] .stButton, html body [class*="st-key-gametile_"] .stButton button {width:100% !important; height:100% !important; min-height:0 !important; padding:0 !important;}
html body [class*="st-key-gametile_"] .stButton button {border:0 !important; border-radius:18px !important; background:transparent !important;}
html body [class*="st-key-gametile_"] .stButton button p {position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%);}

@media (min-width:900px) {
  html body .bb-slate-hero .bb-slate-title {font-size:4rem !important;}
  html body .st-key-best_cards, html body .st-key-games_grid {grid-template-columns:repeat(2,minmax(0,1fr)) !important; align-items:start;}
  .ticket {padding:22px 24px; gap:16px 24px;} .ticket-s {min-width:170px; padding:16px 20px;}
  html body .ticket-s b {font-size:3rem !important;}
}
@media (max-width:767.98px) {
  html body :is(.st-key-best_head,.st-key-games_head) h3 {font-size:1.45rem !important;}
  html body :is(.st-key-best_head,.st-key-games_head) [data-testid="stPopover"] button p {font-size:.86rem !important;}
  html body [data-testid="stHeader"] {height:0 !important; min-height:0 !important;}
  html body:has(.bb-menu-open) [data-testid="stHeader"] {visibility:hidden;}
  html body [data-testid="stMain"] .block-container {padding:14px 14px calc(7.5rem + env(safe-area-inset-bottom,0px)) !important;}
}
@media (prefers-reduced-motion:reduce) {html body * {animation-duration:.01ms !important; transition-duration:.01ms !important;}}
/* Player insight micro-cards: rounded, colorful, glanceable, and thumb-friendly. */
.bb-prop-insights {margin:12px 0 4px;padding:12px;border:1px solid rgba(104,174,219,.24);border-radius:20px;
  background:radial-gradient(140% 110% at 0 0,rgba(63,196,226,.12),transparent 58%),linear-gradient(180deg,rgba(20,39,64,.88),rgba(8,18,33,.92));}
.bb-insights-heading {display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px;}
.bb-insights-heading span {font:800 .72rem/1 var(--body);letter-spacing:.12em;color:#8DEBD2;}
.bb-insights-heading small {font:600 .72rem/1.2 var(--body);color:var(--fog);text-align:right;}
.bb-form-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;}
.bb-form-window {min-width:0;padding:9px 10px;border-radius:16px;background:rgba(123,166,216,.09);border:1px solid rgba(146,188,228,.14);}
.bb-form-head {display:flex;align-items:baseline;gap:6px;flex-wrap:wrap;}
.bb-form-head b {font:800 .72rem/1 var(--body);color:var(--chalk);letter-spacing:.04em;}
.bb-form-head strong {font:800 1rem/1 var(--display);color:#8DEBD2;margin-left:auto;}
.bb-form-head span {font:600 .68rem/1 var(--body);color:var(--fog);}
.bb-dots {display:flex;gap:4px;margin-top:9px;align-items:center;}
.bb-dot {display:block;flex:1 1 0;min-width:5px;height:9px;border-radius:99px;background:#64748b;box-shadow:inset 0 1px 1px rgba(255,255,255,.18);}
.bb-dot.hit {background:linear-gradient(180deg,#9BFFE0,#31D49B);box-shadow:0 0 9px rgba(49,212,155,.25);}
.bb-dot.miss {background:linear-gradient(180deg,#FFB1B8,#E65B73);}
.bb-dot.push {background:linear-gradient(180deg,#CBD5E1,#64748B);}
.bb-mate-split {margin-top:9px;padding:10px;border-radius:16px;background:rgba(8,15,28,.58);border:1px solid rgba(146,188,228,.12);}
.bb-mate-title {font:700 .78rem/1.25 var(--body);color:var(--chalk);margin-bottom:8px;}
.bb-mate-title span {font:500 .68rem/1.2 var(--body);color:var(--fog);margin-left:4px;}
.bb-split-row {display:grid;grid-template-columns:58px minmax(32px,1fr) auto auto;align-items:center;gap:7px;margin-top:6px;}
.bb-split-label {font:800 .64rem/1 var(--body);letter-spacing:.06em;color:var(--fog);}
.bb-split-meter {height:7px;border-radius:99px;overflow:hidden;background:rgba(148,163,184,.18);}
.bb-split-meter i {display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,#52B8F2,#75F0C1);}
.bb-split-row b {font:800 .78rem/1 var(--body);color:var(--chalk);white-space:nowrap;}
.bb-split-row small {font:600 .68rem/1 var(--body);color:var(--fog);white-space:nowrap;}
@media(max-width:380px){.bb-form-grid{grid-template-columns:1fr}.bb-split-row{grid-template-columns:52px minmax(24px,1fr) auto auto;gap:5px}}
/* Rounder, tactile filter/action pills without changing their state or behavior. */
html body [data-testid="stMain"] .stButton button, html body [data-testid="stMain"] [data-testid="stPopover"] button {
  border-radius:999px !important; transition:transform .14s ease,border-color .14s ease,filter .14s ease !important;
}
html body [data-testid="stMain"] .stButton button:active {transform:scale(.97);}
"""
