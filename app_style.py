"""The app's base stylesheet, moved out of app.py so the page code is easier to read.

app.py injects "<style>" + FONTS + BASE_CSS once per run, exactly as before.
Theme and text-size CSS still comes from appearance.py.
"""

FONTS = "".join(
    f"@font-face {{font-family: '{fam}'; font-weight: {w}; font-style: normal; font-display: swap; "
    f"src: url('/app/static/fonts/{file}-latin-{w}-normal.woff2') format('woff2');}}\n"
    for fam, file, ws in (("Big Shoulders Display", "big-shoulders-display", (700, 800, 900)),
                          ("Barlow", "barlow", (400, 500, 600, 700)),
                          ("Barlow Condensed", "barlow-condensed", (600, 700, 800)),
                          ("DM Sans", "dm-sans", (400, 500, 600, 700))) for w in ws)

BASE_CSS = """
  :root {
    --night: #0A0F1A; --rink: #111A29; --rink2: #182437; --line: rgba(148,163,184,.16);
    --chalk: #F8FAFC; --fog: #94A3B8; --hit: #22C58B; --miss: #F87171; --heat: #F4B860;
    --gold: #F4B860; --wait: #A78BFA; --display: 'Big Shoulders Display', 'Arial Narrow', sans-serif;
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
  /* slimmer header strip on phones: only the sidebar toggle lives there */
  @media (max-width: 640px) {
    [data-testid="stHeader"] {height: 2.6rem; min-height: 0;}
    [data-testid="stHeader"] [data-testid="stToolbar"] {top: .2rem;}
    .block-container {padding-top: 1.2rem !important;}
  }
  html, body, [data-testid="stAppViewContainer"] {overflow-x: hidden;}
  /* pinned slip + Open Parlay button, clear of the phone home bar */
  .slip {bottom: calc(64px + env(safe-area-inset-bottom, 0px)) !important;}
  .st-key-slip_open_parlay {position: fixed !important; left: 50%; transform: translateX(-50%);
      bottom: calc(10px + env(safe-area-inset-bottom, 0px)); z-index: 999991;
      width: min(560px, calc(100% - 24px));}
  .st-key-slip_open_parlay button {box-shadow: 0 12px 30px rgba(0,0,0,.5);}
  .block-container {padding-bottom: calc(11rem + env(safe-area-inset-bottom, 0px)) !important;}
  /* card action row (Parlay / Placed / More): Streamlit stacks columns under
     640px, which made three full-width rows under every card on a phone.
     Inside a card the three stay side by side; nothing else is affected. */
  @media (max-width: 640px) {
    div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) > div[data-testid="stLayoutWrapper"] > div[data-testid="stHorizontalBlock"],
    div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div[data-testid="stElementContainer"] .tk) div[data-testid="stHorizontalBlock"] {
      flex-direction: row !important; flex-wrap: nowrap !important; gap: 8px !important; align-items: stretch;}
    div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) > div[data-testid="stLayoutWrapper"] > div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"],
    div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) > div[data-testid="stLayoutWrapper"] > div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
      min-width: 0 !important; flex-basis: 0 !important; flex-shrink: 1 !important; width: auto !important; max-width: none !important;}
    div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) div[data-testid="stHorizontalBlock"] button p {
      font-size: .9rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  }
  /* button rows (app.button_row): two or three buttons stay on one line on a phone */
  @media (max-width: 640px) {
    [class*="st-key-row_"] div[data-testid="stHorizontalBlock"] {
      flex-direction: row !important; flex-wrap: nowrap !important; gap: 8px !important;}
    [class*="st-key-row_"] div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"],
    [class*="st-key-row_"] div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
      min-width: 0 !important; flex: 1 1 0 !important; width: auto !important; max-width: none !important;}
    [class*="st-key-row_"] div[data-testid="stHorizontalBlock"] button p {
      font-size: .9rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  }
  /* the "?" help icon inside a pills/segmented label is a <button>: keep the
     pill styling (border, 44px tap height) off it */
  [data-testid="stTooltipIcon"] button, [data-testid="stTooltipHoverTarget"] button {
    min-height: 0 !important; height: auto !important; border: 0 !important; background: transparent !important;
    padding: 0 2px !important; box-shadow: none !important; border-radius: 0 !important;}
  /* truly compact cards: smaller ring column, tighter foot */
  .tk-compact .tk-body {grid-template-columns: 76px minmax(0, 1fr) !important; gap: 10px !important;}
  .tk-compact .sb.rg, .tk-compact .sb.rg .ring {width: 72px !important; height: 72px !important;}
  .tk-compact .tk-foot {margin-top: 4px;}
  @media (max-width: 640px) {
    .block-container {padding-left: .7rem; padding-right: .7rem;}
    .stButton button, [data-testid="stPopover"] button, [data-baseweb="tab"] {min-height: 44px;}
    .tk-body {grid-template-columns: 108px minmax(0, 1fr) !important; align-items: start;}
    .hero-stats {grid-template-columns: repeat(2, 1fr) !important;}
    /* board counts: one row of four on a phone, not a 2x2 block */
    .tiles {grid-template-columns: repeat(4, 1fr) !important;}
    .tiles .tile {padding: 6px 3px 7px;}
    .tiles .tv {font-size: 1.35rem;}
    .tiles .tl {font-size: .6rem; min-height: 2.4em; display: flex; align-items: center; justify-content: center;}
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
  .learned {border: 1px solid rgba(47,209,124,.35); border-radius: 14px; padding: 12px 14px; margin: 6px 0 12px;
      background: linear-gradient(180deg, rgba(47,209,124,.10), rgba(9,19,32,.6)); box-shadow: 0 0 18px rgba(47,209,124,.15);}
  .learned .lt {font-family: var(--display); font-weight: 800; font-size: 1.1rem; margin-bottom: 6px;}
  .learned .lr {display: flex; flex-direction: column; padding: 6px 0; border-top: 1px solid rgba(255,255,255,.07);}
  .learned .lr b {font-size: .92rem;} .learned .lr span {font-size: .9rem; opacity: .85;}
  /* side menu: every section as a full-width row in the sidebar */
  .st-key-side_menu [role="radiogroup"] {gap: 4px; align-items: stretch; width: 100%;}
  .st-key-side_menu label[data-testid="stRadioOption"] {
    width: 100%; max-width: none; box-sizing: border-box; margin: 0; padding: 11px 12px; min-height: 44px; border-radius: 12px;
    border: 1px solid rgba(255,255,255,.07); background: rgba(255,255,255,.03); cursor: pointer;}
  .st-key-side_menu label[data-testid="stRadioOption"] > div > div:not([data-testid="stMarkdownContainer"]) {display: none;}
  .st-key-side_menu label[data-testid="stRadioOption"] p {font-family: var(--display) !important; font-weight: 800; font-size: 1.02rem;}
  .st-key-side_menu label[data-testid="stRadioOption"][data-selected="true"] {
    background: rgba(47,209,124,.16); border-color: rgba(47,209,124,.55);}
  /* main page: Menu button + where you are */
  .bb-topbar {display: flex; align-items: center; gap: 10px; margin: 2px 0 4px;}
  .bb-menu-open {font-family: var(--display); font-weight: 800; font-size: 1.02rem; min-height: 44px;
    padding: 0 16px; border-radius: 12px; border: 1px solid rgba(47,209,124,.55);
    background: rgba(47,209,124,.14); color: inherit; cursor: pointer;}
  .bb-where {font-family: var(--display); font-weight: 800; font-size: 1.1rem;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  @media (max-width: 640px) {
    .st-key-sport_nav div[data-testid="stButtonGroup"] > div,
    [class*="st-key-nav_"] div[data-testid="stButtonGroup"] > div {
      display: flex; flex-wrap: nowrap !important; overflow-x: auto; overflow-y: hidden; gap: 6px;
      padding: 2px 2px 6px; scrollbar-width: none; -webkit-overflow-scrolling: touch;
      scroll-snap-type: x proximity; mask-image: linear-gradient(90deg, #000 93%, transparent);
      -webkit-mask-image: linear-gradient(90deg, #000 93%, transparent);}
    .st-key-sport_nav div[data-testid="stButtonGroup"] > div::-webkit-scrollbar,
    [class*="st-key-nav_"] div[data-testid="stButtonGroup"] > div::-webkit-scrollbar {display: none;}
    .st-key-sport_nav div[data-testid="stButtonGroup"] button,
    [class*="st-key-nav_"] div[data-testid="stButtonGroup"] button {flex: 0 0 auto; scroll-snap-align: start;}
  }

  /* buttons */
  .stButton button, [data-testid="stPopover"] button {border-radius: 10px; font-weight: 600;
      border: 1px solid var(--line); background: var(--rink2); color: var(--chalk);}
  .stButton button[kind="primary"] {background: var(--hit); color: var(--night); border-color: var(--hit);
      font-weight: 700;}
  .stButton button:focus-visible {outline: 2px solid var(--heat); outline-offset: 2px;}

  /* scoreboard strip */
  .tiles {display: grid; grid-template-columns: repeat(4, 1fr); margin: 4px 0 12px;
      background: #11151B; border: 1px solid var(--line); border-radius: 12px; overflow: hidden;}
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
  .lv-postponed {background: rgba(255,184,48,.14); color: var(--heat); border: 1px solid rgba(255,184,48,.4);}
  .mu .mid .sc {font-family: var(--display); font-weight: 900; font-size: 1.45rem; color: var(--chalk);
      font-variant-numeric: tabular-nums; line-height: 1.05;}
  .mu .mid .lvp {font-size: .72rem; font-weight: 700; color: #FFB3BA; white-space: nowrap;}
  .mu .mid .lvp.fin {color: var(--fog);}
  .tk-body {display: grid; grid-template-columns: 104px 1fr; gap: 14px; align-items: center;}
  .sb {text-align: center; padding: 6px 4px 8px; border-radius: 10px; background: #11151B;
      border: 1px solid var(--line);}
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
  .pc-sub {font-size: .8rem; color: var(--fog); margin-top: 4px;
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
  .tk-foot {margin-top: 10px;}

  .pill {display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: .74rem;
      font-weight: 700; margin: 6px 6px 0 0; white-space: nowrap;}
  .p-ev {background: rgba(47,209,124,.15); color: var(--hit);}
  .p-pr {background: rgba(138,155,176,.16); color: var(--chalk);}
  .p-warn {background: rgba(255,176,32,.14); color: var(--heat);}
  .p-good {background: rgba(47,209,124,.15); color: var(--hit);}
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
  .gt.g-prof {border: 1px solid rgba(255,92,108,.35);}
  .gt.g-prof.g-pending {border-color: rgba(196,181,253,.4);}
  .tk-more .hist {margin-bottom: 14px;}
  .gt {font-size: .74rem; padding: 3px 8px; border-radius: 6px; font-weight: 700;
      background: rgba(138,155,176,.12); color: var(--fog);}
  .g-pass {background: rgba(47,209,124,.14); color: var(--hit);}
  .g-fail {background: rgba(255,90,95,.12); color: var(--miss);}
  .g-pending {background: rgba(185,166,255,.14); color: var(--wait);}
  .g-caution {background: rgba(255,176,32,.14); color: var(--heat);}
  .gw {font-size: .82rem; color: var(--chalk); padding: 3px 0; opacity: .92;}
  .gw b {color: var(--chalk);} .gw ul {margin: 2px 0 0 18px; padding: 0;}
  .gt.g-more {background: rgba(255,255,255,.06); color: #C5D0DC; border-color: rgba(255,255,255,.14);}
  .aut {margin: 6px 0; padding: 8px 10px; border-radius: 10px; background: rgba(255,90,95,.07);
        border-left: 3px solid #FF5A5F;}
  .aut-h {font-weight: 700; font-size: .86rem; color: var(--chalk);}
  .aut-w {font-size: .82rem; color: #C5D0DC; margin-top: 2px;}
  .aut-n {font-size: .8rem; color: var(--chalk); opacity: .85; margin-top: 3px; overflow-wrap: anywhere;}
  /* Close shots: what each near-miss still needs, under its card */
  .cs {margin: 6px 0 2px; padding: 8px 10px; border-radius: 10px; border-left: 3px solid #F5A524;
       background: rgba(245,165,36,.08);}
  .csh {font-size: .78rem; font-weight: 700; letter-spacing: .02em; color: #F5A524; margin-bottom: 3px;}
  .csm {font-size: .82rem; color: var(--chalk); padding: 2px 0; line-height: 1.3; overflow-wrap: anywhere;}
  .csm b {color: var(--chalk);}
  .xl {font-size: .84rem; color: var(--chalk); padding: 3px 0; opacity: .9;}
  .xl b {font-family: var(--display); font-size: 1rem;}

  .hist {margin-top: 12px; padding: 8px 10px 4px; border-radius: 10px; background: #11151B;}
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
    background: rgba(255,184,48,.06); letter-spacing: .02em;}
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
  /* Headshot with initials underneath: the photo covers them when it loads. */
  .im.hs.ini {position: relative; display: inline-flex; align-items: center; justify-content: center;
              overflow: hidden; background: linear-gradient(160deg, #1B2A40, #0E1828);}
  .im.hs.ini b {font-family: var(--display); font-weight: 900; font-size: 1.05rem; color: #A9BCCF;
                letter-spacing: .03em; line-height: 1;}
  .im.hs.sm.ini b {font-size: .62rem;}
  .im.hs.ini .pic {position: absolute; inset: 0; background-size: cover; background-position: center top;
                   background-repeat: no-repeat;}


  /* recap cards: even outline on all sides */
  .rcap {background: linear-gradient(145deg, rgba(31,52,79,.72), rgba(16,30,48,.62));
      border: 1px solid rgba(160,195,240,.35); border-radius: 14px;
      padding: 10px 14px 12px; margin: 0 0 10px; box-sizing: border-box;}
  .rcap-head {display: flex; justify-content: flex-end; margin-bottom: 4px;}
  .rcap-pill {font-family: var(--display); font-weight: 800; font-size: .85rem;
      padding: 2px 10px; border-radius: 999px; border: 1px solid var(--line);
      color: var(--chalk); white-space: nowrap;}
  .rcap-live {background: rgba(255,92,108,.16); color: #FFB3BA; border-color: rgba(255,92,108,.45);}
  .rcap-final {background: rgba(47,209,124,.14); color: var(--hit); border-color: rgba(47,209,124,.4);}
  .rcap-off {background: rgba(255,184,48,.14); color: var(--heat); border-color: rgba(255,184,48,.4);}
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
  /* The per-player line control is visually joined to its player card. */
  details.pl:has(+ [class*="st-key-gvprop_action_"]) {
      margin-bottom: 0; border-radius: 14px 14px 0 0;}
  [class*="st-key-gvprop_action_"] {
      margin: 0 0 10px; padding: 0 10px 10px;
      background: var(--rink); border: 1px solid var(--line);
      border-top: 0; border-radius: 0 0 14px 14px;}
  [class*="st-key-gvprop_action_"] [data-testid="stPopover"] {width: 100%;}
  [class*="st-key-gvprop_action_"] [data-testid="stPopover"] > button {
      width: 100%; min-height: 44px; justify-content: center;
      color: var(--heat); background: rgba(244,184,96,.10);
      border: 1px solid rgba(244,184,96,.36); font-weight: 800;}
  [data-testid="stPopoverBody"] {border: 1px solid var(--line); border-radius: 14px;}
  .pm {border-top: 1px solid var(--line);}
  .pm summary {display: grid; grid-template-columns: 1.05fr 1fr 1fr; gap: 6px; padding: 8px 2px;
      cursor: pointer; list-style: none; align-items: center;}
  .pm summary::-webkit-details-marker {display: none;}
  .pm .mk {font-size: .82rem; color: var(--fog);}
  .pm .mk b {font-family: var(--display); font-weight: 800; font-size: 1.05rem; color: var(--chalk);}
  .sd {border-radius: 10px; padding: 5px 8px; background: #11151B; line-height: 1.25;
      border: 1px solid transparent;}
  .sd .pc {font-family: var(--display); font-size: 1.6rem; font-weight: 900; line-height: 1;}
  .sd .od {font-size: .72rem; color: var(--fog);} .sd .od b {color: var(--chalk);}
  .sd.hi {border-color: var(--heat); background: rgba(255,176,32,.08);}
  .sd.play {border-color: var(--hit); background: rgba(47,209,124,.1);}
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
  ul.mn {margin: 6px 0 0 18px; padding: 0; font-size: .78rem; color: var(--heat);}

  /* ================= v3: glass, glow, light ================= */
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(60% 40% at 12% -4%, rgba(47,209,124,.16), transparent 70%),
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
      box-shadow: 0 0 14px rgba(47,209,124,.55);}
  .mast .wm {background: linear-gradient(180deg, #ffffff 0%, #dfe7f1 42%, #8fa2b8 52%, #f6f3ea 100%);
      -webkit-background-clip: text; background-clip: text; color: transparent;
      filter: drop-shadow(0 2px 10px rgba(120,170,255,.18));}
  .mast .wm i {-webkit-text-fill-color: var(--hit); color: var(--hit);
      text-shadow: 0 0 18px rgba(47,209,124,.65), 0 0 2px rgba(47,209,124,.9);}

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
  .tv, .sd .pc, .slip b, .mc b {text-shadow: 0 0 16px currentColor, 0 0 2px currentColor;}
  .sb {box-shadow: inset 0 0 24px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,255,255,.06) !important;}

  /* tickets: glass + lit edge + verdict glow + one holographic sweep on the best ones */
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) {
      position: relative; overflow: hidden;
      background: linear-gradient(160deg, rgba(36,60,92,.92), rgba(18,33,53,.94) 55%, rgba(14,26,42,.96)) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.12), inset 0 0 0 1px rgba(160,195,240,.14);}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play) {
      box-shadow: inset 0 1px 0 rgba(255,255,255,.14), inset 0 0 0 1px rgba(47,209,124,.55),
                  inset 0 0 38px rgba(47,209,124,.16);}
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
  .tk.v-play .vd {box-shadow: 0 0 20px rgba(47,209,124,.6);}
  .tk.v-high .vd {box-shadow: 0 0 20px rgba(255,176,32,.55);}
  .p-hot {background: linear-gradient(90deg, rgba(255,90,95,.22), rgba(255,176,32,.22)); color: #FFD27A;
      box-shadow: 0 0 12px rgba(255,140,60,.25);}

  /* chips, segmented controls, buttons */
  [data-testid="stButtonGroup"] button:not(:where([data-testid="stTooltipIcon"] button)) {background: rgba(27,47,72,.6); backdrop-filter: blur(8px);
      border: 1px solid rgba(160,195,240,.18); transition: box-shadow .2s, border-color .2s;}
  [data-testid="stButtonGroup"] button[kind*="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"],
  [data-testid="stButtonGroup"] button[aria-pressed="true"] {
      border-color: var(--hit) !important; background: rgba(47,209,124,.14) !important;
      box-shadow: 0 0 0 1px rgba(47,209,124,.5), 0 0 18px rgba(47,209,124,.35);}
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
      background: linear-gradient(180deg, rgba(40,66,99,.75), rgba(24,42,66,.75)); backdrop-filter: blur(8px);
      border: 1px solid rgba(160,195,240,.2); box-shadow: inset 0 1px 0 rgba(255,255,255,.08);}
  .stButton button[kind="primary"] {background: linear-gradient(180deg, #4BE89A, #22B868); color: #062014;
      border-color: #4BE89A; box-shadow: 0 0 22px rgba(47,209,124,.45), inset 0 1px 0 rgba(255,255,255,.4);}
  [data-baseweb="tab-highlight"] {box-shadow: 0 0 12px rgba(47,209,124,.8);}
  [data-baseweb="tab"][aria-selected="true"] p {text-shadow: 0 0 12px rgba(47,209,124,.55);}

  /* every-player rows */
  .sd {background: rgba(9,19,32,.7); box-shadow: inset 0 1px 0 rgba(255,255,255,.04);}
  .sd.play {box-shadow: 0 0 0 1px var(--hit), 0 0 18px rgba(47,209,124,.25); border-color: transparent;}
  .sd.hi {box-shadow: 0 0 0 1px var(--heat), 0 0 18px rgba(255,176,32,.22); border-color: transparent;}
  .c-play {box-shadow: 0 0 14px rgba(47,209,124,.55);} .c-hi {box-shadow: 0 0 14px rgba(255,176,32,.5);}
  .hs {box-shadow: 0 0 0 2px rgba(160,195,240,.25), 0 0 16px rgba(64,170,255,.25);}

  /* record strip */
  .ten {border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px; margin: 2px 0 12px;
      background: linear-gradient(135deg, rgba(255,184,48,.10), rgba(47,209,124,.06));}
  .ten-g {display: grid; grid-template-columns: 1fr 1fr; gap: 8px;}
  .ten-c {background: rgba(255,255,255,.04); border-radius: 10px; padding: 8px 10px; min-width: 0;}
  .ten-c small {display: block; color: var(--fog); font-size: .72rem; text-transform: uppercase; letter-spacing: .04em;}
  .ten-c b {display: block; overflow-wrap: anywhere;}
  .why {margin-top: 8px; font-size: .92rem;}
  .why li {margin: 2px 0;}
  .rstrip {display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-radius: 14px; margin: 2px 0 12px;}
  .rstrip .rt {font-size: .72rem; color: var(--fog); flex: 0 0 auto;}
  /* Each record cell: the label, the win-loss record big, the ROI under it. */
  .rstrip .vr {display: flex; flex-direction: column; gap: 1px; margin: 0; flex: 1 1 0; min-width: 0;}
  .rstrip .vr span {font-size: .74rem; color: var(--fog); white-space: nowrap;}
  .rstrip .vr b {font-family: var(--display); font-weight: 900; font-size: 1.35rem; line-height: 1.05;
                 white-space: nowrap; font-variant-numeric: tabular-nums;}
  .rstrip .vr em {font-style: normal; font-size: .78rem; color: var(--chalk); white-space: nowrap;}
  .rs {flex: 1; display: flex; flex-direction: column; align-items: center; line-height: 1.15;}
  .rs span {font-size: .72rem; color: var(--fog);}
  .rs b {font-family: var(--display); font-size: 1.5rem; font-weight: 900; text-shadow: 0 0 14px currentColor;}
  .rs em {font-style: normal; font-size: .72rem; color: var(--chalk);}

  /* bet slip: glass with a neon edge */
  .slip {background: rgba(242,239,230,.94); box-shadow: 0 0 0 1px rgba(47,209,124,.7), 0 0 26px rgba(47,209,124,.35),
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
      box-shadow: 0 0 22px rgba(47,209,124,.45), inset 0 1px 0 rgba(255,255,255,.55) !important;}
  .vd {background-image: linear-gradient(180deg, rgba(255,255,255,.45), rgba(255,255,255,.05) 50%, rgba(0,0,0,.05) 52%) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 18px rgba(255,255,255,.12);}
  .ch, .c-play, .c-hi {background-image: linear-gradient(180deg, rgba(255,255,255,.4), rgba(255,255,255,0) 55%);}
  .gt {box-shadow: inset 0 1px 0 rgba(255,255,255,.1);}
  .tk-head {position: relative;}

  /* sharper type */
  .tk-pick, .mu .tm .nm, .ghm .tm, .pn b, .tv, .sd .pc, .mast .wm {letter-spacing: -.005em;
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
  @media (max-width: 380px) {.tk-body {grid-template-columns: 84px minmax(0, 1fr) !important;}}

  .pm summary {grid-template-columns: minmax(0, .78fr) minmax(0, 1fr) minmax(0, 1fr) !important;}
  .pm .mk b {overflow-wrap: anywhere; font-size: .98rem;}
  .sd {min-width: 0; overflow: hidden;}
  .sd .dots {display: flex; width: 100%; gap: 2px;}
  /* One side priced: the cell spans both columns and lays its lines out in two columns. */
  .sd.solo {grid-column: span 2; display: grid; grid-template-columns: auto minmax(0, 1fr);
            column-gap: 12px; align-items: center;}
  .sd.solo .pc {grid-row: 1 / span 7; font-size: 2rem;}
  .sd.solo > :not(.pc) {grid-column: 2; min-width: 0;}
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
  .lk-g {border-color: rgba(47,209,124,.55);} .lk-b {border-color: rgba(255,90,95,.55);}
  .lk-h {font-size: .78rem; font-weight: 700; color: var(--chalk);} .lk-h span {font-weight: 500; color: var(--fog);}
  .lk-p {font-size: .9rem; color: var(--chalk); margin: 2px 0;}
  .lk-w {font-size: .8rem; color: var(--fog); line-height: 1.4;}
  .mc2 {font-size: .78rem; color: var(--fog); padding: 4px 0; border-bottom: 1px solid var(--line);}
  .mc2 b {color: var(--chalk); font-weight: 600; margin-right: 4px;}
  /* Compact model breakdown (Every player, Game lines): one row per check, no rings. */
  .mcx {margin: 6px 0 2px;}
  .mcr {display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 8px; padding: 5px 0;
        border-bottom: 1px solid var(--line); font-size: .8rem; align-items: baseline;}
  .mcr b {color: var(--chalk); font-weight: 600;}
  .mcr .mcp {font-family: var(--display); font-weight: 800; font-size: .95rem; text-align: right;}
  .mcr .mcd {grid-column: 1 / -1; color: var(--fog); font-size: .76rem; line-height: 1.3;}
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
                  conic-gradient(from var(--spin), #2FD17C, #40AAFF, #B9A6FF, #8CFFC4, #2FD17C) border-box !important;
      animation: spin 5s linear infinite;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high) {
      border: 2px solid transparent !important;
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(40,66,100,.96), rgba(18,33,53,.97) 55%, rgba(12,23,38,.98)) padding-box,
                  linear-gradient(120deg, #FFB020, #FF6A3D, #FFD27A) border-box !important;}
  @keyframes spin {to {--spin: 360deg;}}
  .tk.v-play .vd {animation: pulse 2.2s ease-in-out infinite;}
  @keyframes pulse {0%, 100% {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 10px rgba(47,209,124,.45);}
                    50% {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 26px rgba(47,209,124,.95), 0 0 2px #fff;}}

  /* game rows glow in each team's color, with a colored edge on each side */
  .mu {background: radial-gradient(50% 150% at 0% 50%, var(--ga, transparent), transparent 72%),
                   radial-gradient(50% 150% at 100% 50%, var(--gb, transparent), transparent 72%),
                   var(--gloss), linear-gradient(145deg, rgba(33,56,86,.78), rgba(15,28,46,.7)) !important;
       box-shadow: inset 0 1px 0 rgba(255,255,255,.22), 0 12px 28px rgba(0,0,0,.32) !important;}

  /* wordmark: the AI shimmers */
  .mast .wm i {background: linear-gradient(90deg, #2FD17C, #8CFFC4, #40AAFF, #2FD17C); background-size: 300% 100%;
      -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; text-shadow: none;
      filter: drop-shadow(0 0 12px rgba(47,209,124,.55)); animation: shimmer 6s linear infinite;}
  @keyframes shimmer {to {background-position: 300% 0;}}

  /* section headings get a neon underline */
  [data-testid="stHeading"] h3 {position: relative; padding-bottom: 6px;}
  [data-testid="stHeading"] h3::after {content: ""; position: absolute; left: 0; bottom: 0; width: 56px; height: 3px;
      border-radius: 3px; background: linear-gradient(90deg, #2FD17C, #40AAFF); box-shadow: 0 0 12px rgba(47,209,124,.6);}

  /* ================= sportsbook board ================= */
  :root {
    --night: #0B0D11; --rink: #151920; --rink2: #1E232C; --line: rgba(255,184,48,.18);
    --chalk: #F3F5F8; --fog: #8B94A5; --hit: #2FD17C; --miss: #FF5C61; --heat: #FFB830;
    --gold: #FFB830; --wait: #C4B5FD; --fuchsia: #FFB830; --violet: #2FD17C;
    --edge: rgba(255,184,48,.22);
    --gloss: linear-gradient(180deg, rgba(255,255,255,.05) 0%, rgba(255,255,255,0) 40%);
  }
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(70% 40% at 100% 0%, rgba(255,184,48,.16), transparent 68%),
      radial-gradient(55% 40% at 0% 20%, rgba(47,209,124,.10), transparent 70%),
      linear-gradient(180deg, #0B0D11 0%, #0C1622 60%, #151920 100%) !important;
    background-attachment: fixed !important;
  }
  [data-testid="stHeader"] {background: rgba(11,13,17,.9) !important;}
  [data-testid="stSidebar"] {background: #0B1520 !important;}

  /* dark plum rows */
  .mu, details.pl, .tiles, .gh, .rstrip, .hist, .gzc, .lk {
      background: var(--gloss), rgba(21,25,32,.92) !important;
      border: 1px solid var(--edge) !important;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.06), 0 10px 26px rgba(8,0,20,.45) !important;}
  .mu {background: radial-gradient(50% 150% at 0% 50%, var(--ga, transparent), transparent 72%),
                   radial-gradient(50% 150% at 100% 50%, var(--gb, transparent), transparent 72%),
                   rgba(21,25,32,.92) !important;
       box-shadow: 0 10px 26px rgba(8,0,20,.45) !important;}
  .sb, .sd {background: rgba(11,13,17,.72) !important; border-color: var(--edge) !important;}
  details.pl[open] {border-color: rgba(255,184,48,.55) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk) {
      background: var(--gloss), linear-gradient(160deg, rgba(23,40,58,.96), rgba(12,22,34,.98) 60%, rgba(11,13,17,.99)) !important;
      box-shadow: inset 0 0 0 1px var(--edge), 0 12px 30px rgba(8,0,20,.5) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play) {
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(40,16,66,.97), rgba(24,9,42,.98)) padding-box,
                  conic-gradient(from var(--spin), #2FD17C, #FFB830, #2FD17C) border-box !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high) {
      background: var(--gloss) padding-box, linear-gradient(160deg, rgba(23,40,58,.97), rgba(12,22,34,.98)) padding-box,
                  linear-gradient(120deg, #FFB830, #2FD17C) border-box !important;}

  /* pill buttons, outlined dropdowns */
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
      background: rgba(21,25,32,.9) !important; border: 1.5px solid rgba(255,184,48,.7) !important;
      border-radius: 999px !important; color: var(--chalk) !important; box-shadow: none !important;
      min-height: 44px;}
  .stButton button:hover, [data-testid="stPopover"] button:hover {border-color: var(--gold) !important;}
  .stButton button[kind="primary"] {background: linear-gradient(90deg, #FFB830, #B8E62A) !important;
      border-color: transparent !important; color: #0B0D11 !important;
      box-shadow: 0 0 18px rgba(255,184,48,.35) !important;}
  [data-baseweb="select"] > div, [data-baseweb="input"], .stTextInput input, .stNumberInput input {
      background: rgba(11,13,17,.85) !important; border: 1.5px solid rgba(255,184,48,.45) !important;
      border-radius: 12px !important; min-height: 44px;}
  [data-testid="stButtonGroup"] button:not(:where([data-testid="stTooltipIcon"] button)) {background: rgba(21,25,32,.85) !important;
      border: 1.5px solid rgba(255,184,48,.4) !important; border-radius: 999px !important; min-height: 44px;}
  [data-testid="stButtonGroup"] button[kind*="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"],
  [data-testid="stButtonGroup"] button[aria-pressed="true"] {
      background: linear-gradient(90deg, #FFB830, #B8E62A) !important; border-color: transparent !important;
      color: #0B0D11 !important; box-shadow: 0 0 14px rgba(255,184,48,.4) !important;}
  [data-baseweb="tab-highlight"] {background: var(--gold) !important; box-shadow: 0 0 12px rgba(255,184,48,.7);}
  [data-baseweb="tab"][aria-selected="true"] p {text-shadow: 0 0 12px rgba(255,184,48,.45);}
  .mast::after {background: linear-gradient(90deg, transparent, var(--gold) 20%, var(--hit) 70%, transparent);
      box-shadow: 0 0 14px rgba(255,184,48,.4);}
  .mast .wm i {background: linear-gradient(90deg, #FFB830, #F0FFC2, #2FD17C, #FFB830); background-size: 300% 100%;
      -webkit-background-clip: text; background-clip: text; filter: drop-shadow(0 0 10px rgba(255,184,48,.45));}
  [data-testid="stHeading"] h3::after {background: linear-gradient(90deg, #FFB830, #2FD17C);
      box-shadow: 0 0 12px rgba(255,184,48,.45);}
  .hs {box-shadow: 0 0 0 2px rgba(255,184,48,.4), 0 0 12px rgba(255,184,48,.2);}
  .slip {box-shadow: 0 0 0 1px rgba(255,184,48,.65), 0 0 22px rgba(255,184,48,.22), 0 12px 30px rgba(0,0,0,.5);}
  .gt {background: rgba(255,184,48,.12);}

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
  @media (max-width: 380px) {.pt b {font-size: 1rem;} .hc {font-size: .68rem;}}
  @media (prefers-reduced-motion: reduce) {* {transition: none !important; animation: none !important;}}
  /* board: hero, kalshi ticket, checks, tags */
  .hero {margin: 4px 0 14px; padding: 16px 16px 14px; border-radius: 16px;
      background: linear-gradient(145deg, #1A2C22 0%, #151920 55%, #1A2433 100%);
      border: 1px solid rgba(255,184,48,.35);
      box-shadow: 0 0 0 1px rgba(47,209,124,.08), 0 16px 40px rgba(0,0,0,.35);}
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
      border-radius: 12px; background: #0B0D11; border: 1px solid rgba(255,184,48,.4);}
  .kx-top {display: flex; align-items: center; gap: 10px; width: 100%;}
  .kx-badge {flex: 0 0 auto; font-family: var(--display); font-weight: 900; font-size: 1.05rem;
      letter-spacing: .06em; padding: 6px 10px; border-radius: 8px; color: #0B0D11;}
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
  .ck.pass {background: rgba(47,209,124,.16); color: var(--hit);}
  .ck.fail {background: rgba(255,92,108,.16); color: var(--miss);}
  .ck.pending {background: rgba(196,181,253,.18); color: var(--wait);}
  .tag {display: inline-block; margin: 6px 6px 0 0; padding: 3px 8px; border-radius: 999px;
      font-size: .7rem; font-weight: 800; letter-spacing: .03em;}
  .tag.thin {background: rgba(255,92,108,.18); color: #FFB3BA;}
  .tag.corr {background: rgba(255,184,48,.16); color: var(--gold);}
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
  /* the zero line: without it a short bar read as "small" rather than "which side" */
  .roi-track::after {content: ""; position: absolute; left: 50%; top: -3px; bottom: -3px; width: 2px;
      margin-left: -1px; border-radius: 1px; background: rgba(242,239,230,.45);}
  .leg ul.sl {margin: 2px 0 4px; padding-left: 1.1em; color: var(--fog);}
  .leg ul.sl li {margin: 1px 0; line-height: 1.35;}
  .lean-row {grid-template-columns: minmax(0,1.6fr) minmax(0,1fr) 84px; align-items: start;}
  .lean-row .nm {white-space: normal; line-height: 1.25;}
  .lean-row .roi-track {margin-top: 6px;}
  .lean-n {display: block; color: var(--fog); font-size: .72rem;}
  .cal-panel {background: #151920; border: 1px solid rgba(255,184,48,.35); border-radius: 14px;
      padding: 8px 10px 4px; max-width: 520px;}
  .cal-svg {width: 100%; height: auto; max-height: 240px; display: block;}
  .empty {margin: 8px 0 16px; padding: 22px 16px 18px; border-radius: 16px; text-align: center;
      background: linear-gradient(160deg, rgba(255,184,48,.12), #151920 42%);
      border: 1px solid rgba(255,184,48,.4);}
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
  .pt {background: #11151B !important; color: #F3F5F8 !important; border: 1px solid rgba(255,184,48,.28);
      box-shadow: none !important;}
  .pt span {color: #C5D0DC !important;}
  .pt b {color: #F3F5F8 !important;}
  .pt b.up {color: #2FD17C !important;}
  .pt b.dn {color: #FF8A93 !important;}
  html, body, .stApp {
      background: #0B0D11 !important;
      color: #F3F5F8;
  }
  .tk.v-play {box-shadow: none;}
  .kx {box-shadow: 0 0 18px rgba(255,184,48,.18);}
  .kx-badge {box-shadow: 0 0 12px rgba(47,209,124,.35);}
  .hero {animation: heroIn .45s ease both;}
  @keyframes heroIn {from {opacity: 0; transform: translateY(6px);} to {opacity: 1; transform: none;}}
  /* team color on each pick card: a glow behind the gauge and a lit line under the header */
  .tk.tc .tk-head {box-shadow: none;}
  .tk.tc .tk-body {background: radial-gradient(55% 85% at 10% 50%, var(--tcg), transparent 72%);}
  .tk.tc .sb.rg {box-shadow: 0 0 0 1px var(--tcg), 0 0 26px var(--tcg), inset 0 0 24px rgba(0,0,0,.35) !important;}
  .tk.tc .lg {filter: drop-shadow(0 0 6px var(--tc));}

  /* PLAY badge: gold-green shimmer with a glow; HIGH %: fire orange that flickers */
  .tk.v-play .vd {background-image: linear-gradient(100deg, #FFB830, #B6F7CF 35%, #2FD17C 55%, #FFB830 80%) !important;
      background-size: 260% 100% !important; color: #061209 !important;
      animation: pulse 2.2s ease-in-out infinite, shimmer 3.4s linear infinite !important;}
  .tk.v-high .vd {background-image: linear-gradient(100deg, #FF4E1F, #FFB020 38%, #FFE08A 52%, #FF6A3D 75%, #FF4E1F) !important;
      background-size: 260% 100% !important; color: #1A0800 !important;
      animation: flame 1.5s ease-in-out infinite, shimmer 2.6s linear infinite !important;}
  @keyframes flame {0%, 100% {box-shadow: 0 0 10px rgba(255,106,61,.5), 0 0 2px #FFD27A;}
                    45% {box-shadow: 0 0 22px rgba(255,140,40,.95), 0 -3px 12px rgba(255,210,120,.65);}
                    70% {box-shadow: 0 0 14px rgba(255,90,40,.7);}}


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
      color: #FFB830; text-shadow: 0 0 24px rgba(255,184,48,.85), 0 0 4px #fff; animation: pop .6s both;}
  .bw span {display: block; font-size: 1.4rem; color: #2FD17C; text-shadow: 0 0 18px rgba(47,209,124,.9);}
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
    .hero-stats {grid-template-columns: repeat(2, minmax(0, 1fr)) !important;}
    .tiles {grid-template-columns: repeat(4, minmax(0, 1fr)) !important;}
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
      background: var(--gloss), linear-gradient(160deg, rgba(23,40,58,.96), rgba(12,22,34,.98) 60%, rgba(11,13,17,.99)) !important;
      box-shadow: 0 10px 26px rgba(8,0,20,.45) !important; animation: none !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-play),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-play) {
      border-color: rgba(47,209,124,.8) !important;}
  div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .tk.v-high),
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk.v-high) {
      border-color: rgba(255,184,48,.85) !important;}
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
  .edge.neg i {background: linear-gradient(90deg, #FF5C61, #FF8A93);}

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
  .tk .vd-pick {background: #0ea5e9 !important; color: #06111c !important;}
  .tk-kind {color: var(--fog); font-size: .8rem;}
  .st-key-js_center_pills {display: none !important;}
  .kx-mean {font-size: .82rem; color: #FFB830; font-weight: 600; margin: 4px 0 2px;}
  /* the card's bottom line: what to do, in one sentence */
  .tk-bl {font-weight: 600; padding: 7px 10px; border-radius: 9px; margin: 8px 0 2px; line-height: 1.35;
          border-left: 3px solid var(--fog); background: rgba(255,255,255,.04);}
  .tk-bl.bl-play {border-left-color: var(--hit); color: #CFF7E3; background: rgba(47,209,124,.09);}
  .tk-bl.bl-high {border-left-color: var(--heat); color: #FBE7B4; background: rgba(255,184,48,.08);}
  .tk-bl.bl-wait {border-left-color: var(--wait); color: #E2DBFF; background: rgba(196,181,253,.08);}
  .tk-bl.bl-skip {border-left-color: var(--miss); color: #F3C9CE; background: rgba(255,92,108,.06);}
  /* best 5-leg parlay of the night */
  .night {border: 1px solid rgba(250,204,21,.45); border-radius: 14px; padding: 10px 12px; margin: 6px 0 8px;
          background: linear-gradient(180deg, rgba(250,204,21,.07), rgba(0,0,0,0));}
  .night-h {display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-size: .82rem;
            color: var(--fog); margin-bottom: 6px;}
  .night-h b {color: var(--chalk); font-family: var(--display); font-size: 1rem;}
  .nl {display: grid; grid-template-columns: auto 1fr auto auto; gap: 8px; align-items: center;
       padding: 5px 0; border-top: 1px solid rgba(255,255,255,.06); font-size: .88rem;}
  .nl-s {font-size: .72rem; color: var(--fog); white-space: nowrap;}
  .nl-w {min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;}
  .nl-w i {color: var(--fog); font-style: normal; font-size: .78rem;}
  /* Phones: the pick goes under the name instead of being cut off with "...". */
  @media screen and (max-width: 640px) {
    .nl {align-items: start;}
    .nl-w {white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.3;}
    .nl-w b {display: block; overflow-wrap: anywhere;}
  }
  .nl-p {font-variant-numeric: tabular-nums; color: var(--chalk);}
  .nl-c {font-variant-numeric: tabular-nums; color: var(--hit); font-weight: 700;}
  .night-f {margin-top: 6px; font-size: .82rem; color: var(--fog);} .night-f b {color: var(--chalk);}
  .vr-l.lean-pass {color: #A9BCCF !important;}
  .kx-badge.no {background: #C92A3A;}
  .slip .pay b {color: #067A3F;}

  /* 4. motion: PLAY/HIGH badges hold a static glow instead of pulsing,
     shimmering and flickering forever (and escaping reduced-motion) */
  .tk.v-play .vd, .tk.v-high .vd {animation: none !important; background-position: 50% 0 !important;}
  .tk.v-play .vd {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 18px rgba(47,209,124,.55);}
  .tk.v-high .vd {box-shadow: inset 0 1px 0 rgba(255,255,255,.6), 0 0 18px rgba(255,184,48,.55);}
  .ring .ga {animation: sweep .45s cubic-bezier(.2, .85, .25, 1) both;}
  .ring .rv {animation: none;}
  .ring .gk {animation: pop .3s .35s both;}

  /* 5. live pill: CSS dot with a soft pulse, no emoji in the text */
  .lv-live::before, .mu .mid .lvp:not(.fin)::before {
      content: ""; display: inline-block; width: 8px; height: 8px; border-radius: 50%;
      background: #FF5C61; margin-right: 7px; vertical-align: 1px;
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
      border-color: rgba(255,184,48,.35) !important;
      transition: border-color .15s, background .15s;}

  /* 11. spinner in gold to match the board */
  [data-testid="stSpinner"] {color: var(--gold);}


  /* 12. phone polish (Dec 18 2026) */
  /* Team glow sits behind the ring only: anchored at 10% 50% of the
     card body it stretched into a tall colored column on long cards. */
  .tk.tc .tk-body {background: radial-gradient(150px 150px at 58px 50%, var(--tcg), transparent 72%) !important;}
  @media (max-width: 639.98px) {
    .tk.tc .tk-body {background: radial-gradient(130px 130px at 40px 40px, var(--tcg), transparent 72%) !important;}}
  /* Rows of 2-3 buttons only (card Parlay / Placed / More, Recap
     prev/next, stake ladder) stay on one row on a phone instead of
     stacking full-width. Opt-in: the row is wrapped in
     st.container(key="btnrow_...") (nested :has() is invalid CSS). */
  @media (max-width: 639.98px) {
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] {
        flex-wrap: nowrap !important; gap: 6px !important;}
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        min-width: 0 !important; width: auto !important; flex: 1 1 0 !important;}
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] button {
        padding-left: 6px !important; padding-right: 6px !important; min-height: 44px;}
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] button p {
        font-size: .82rem !important; white-space: nowrap;}
    /* Parlay legs: text and the ✕ stay on one line. */
    [class*="st-key-legrow"] [data-testid="stHorizontalBlock"] {flex-wrap: nowrap !important; gap: 6px !important;}
    [class*="st-key-legrow"] [data-testid="stColumn"]:first-child {min-width: 0 !important; flex: 1 1 auto !important; width: auto !important;}
    [class*="st-key-legrow"] [data-testid="stColumn"]:last-child {min-width: 44px !important; flex: 0 0 44px !important; width: 44px !important;}
    /* Pill rows (league, section, market filters) scroll sideways as
       one row instead of wrapping into 3-4 rows above the content. */
    [data-testid="stButtonGroup"] > div {flex-wrap: nowrap !important; overflow-x: auto;
        scrollbar-width: none; -webkit-overflow-scrolling: touch; padding-bottom: 2px;
        mask-image: linear-gradient(90deg, #000 88%, transparent);}
    [data-testid="stButtonGroup"] > div::-webkit-scrollbar {display: none;}
    [data-testid="stButtonGroup"] button {flex: 0 0 auto !important; white-space: nowrap;}
    /* Rows of numbers (st.container(key="metricrow_...")) go two per row
       instead of one tall stack of full-width tiles. */
    [class*="st-key-metricrow"] [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important; gap: 8px 12px !important;}
    [class*="st-key-metricrow"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        min-width: calc(50% - 6px) !important; width: calc(50% - 6px) !important; flex: 1 1 calc(50% - 6px) !important;}
    [data-testid="stMetricValue"] {font-size: 1.6rem !important;}
  }

  /* reduced motion, re-asserted last so no layer above escapes it */
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {animation: none !important; transition: none !important;}
  }

  /* ===== Midnight Pop shell. Last in the sheet on purpose: deep navy surfaces,
     emerald selected states, gold accents. Overrides the older lime skins above. ===== */
  :root {
    --night: #070B14; --rink: #0C1425; --rink2: #142038; --line: rgba(148, 178, 224, .22); --edge: rgba(148, 178, 224, .28);
    --chalk: #F4F8FF; --fog: #9BAAC2; --hit: #10E8A0; --miss: #FF4D6A; --heat: #FFD166;
    --gold: #FFB830; --brand: #10E8A0; --onpace: #38BDF8; --live: #FF4D6A; --wait: #9BAAC2;
    --display: 'Barlow Condensed', 'Arial Narrow', sans-serif; --body: 'DM Sans', system-ui, sans-serif;
  }
  [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
    background:
      radial-gradient(75% 28% at 50% -6%, rgba(16, 232, 160, .11), transparent 65%),
      radial-gradient(45% 22% at 85% 4%, rgba(56, 189, 248, .07), transparent 60%),
      var(--night) !important;}
  [data-testid="stSidebar"] {background: var(--night) !important; border-right: 1px solid var(--line);}
  h1, h2, h3, [data-testid="stHeading"] * {font-family: var(--display) !important; font-weight: 700 !important; letter-spacing: 0 !important;}
  [data-testid="stHeading"] h3::after {background: var(--gold) !important; box-shadow: none !important;}
  /* "AI" in the wordmark: emerald into gold, never the old acid lime */
  .mast .wm i {background: linear-gradient(100deg, #10E8A0 10%, #FFD166 95%) !important;
      -webkit-background-clip: text !important; background-clip: text !important;
      -webkit-text-fill-color: transparent !important; color: #10E8A0 !important;
      filter: none !important; animation: none !important;}
  /* buttons: emerald primary, navy secondary, gold focus */
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {border-radius: 12px !important;
      background: var(--rink2) !important; border: 1px solid var(--line) !important; color: var(--chalk) !important;
      box-shadow: none !important;}
  .stButton button[kind="primary"] {background: linear-gradient(90deg, #10E8A0, #00D4B8) !important;
      border-color: transparent !important; color: #031A12 !important;
      box-shadow: 0 0 14px rgba(16, 232, 160, .28) !important;}
  .stButton button[kind="primary"] p {color: #031A12 !important; font-weight: 700;}
  .stButton button:focus-visible {outline: 2px solid var(--gold) !important; outline-offset: 2px;}
  [data-baseweb="tab-highlight"] {background: var(--brand) !important; box-shadow: none !important;}
  [data-baseweb="tab"][aria-selected="true"] {color: var(--chalk) !important;}
  [data-baseweb="tab"][aria-selected="true"] p {text-shadow: none !important; color: var(--chalk) !important;}
  /* cards: deep navy, emerald when it's a play, gold left on a high-% lean */
  .tk, .gh, details.pl, .cal-panel, .rcap {border-radius: 18px !important; border-color: var(--line) !important;
      background: linear-gradient(180deg, var(--rink2), var(--rink)) !important; box-shadow: none !important;}
  .tk.v-play {border-color: rgba(16, 232, 160, .55) !important;}
  .c-play, .tk.v-play .vd {background: linear-gradient(90deg, #10E8A0, #00D4B8) !important; background-image: none !important;
      color: #031A12 !important; -webkit-text-fill-color: #031A12 !important; animation: none !important;}
  .sd.play {border-color: var(--brand) !important; background: rgba(16, 232, 160, .10) !important; box-shadow: none !important;}
  .gt {background: var(--rink2) !important;} .g-pass {background: rgba(16, 232, 160, .16) !important; color: var(--hit) !important;}
  .hs, .kx {box-shadow: none !important;}

  /* top bar */
  .bb-topbar {gap: 12px; margin: 0 0 6px;}
  .bb-menu-open {background: var(--rink2) !important; border: 1px solid var(--line) !important; border-radius: 12px !important;
      color: var(--chalk) !important; font-family: var(--body) !important; font-weight: 600 !important; font-size: .9rem !important;
      padding: 0 14px !important; min-height: 40px !important;}
  .bb-where {font-family: var(--display) !important; font-weight: 700 !important; font-size: 1.85rem !important;
      line-height: 1.05 !important; color: var(--chalk) !important; letter-spacing: 0;
      white-space: nowrap; overflow: visible; text-overflow: clip;}
  @media (max-width: 639.98px) {
    .bb-where {font-size: 1.28rem !important;}
    .mast .wm {font-size: 1.85rem !important;}
  }

  /* page navigation: a bottom tab bar on every screen size */
  .st-key-nav_pages {position: fixed !important; left: 0; right: 0; bottom: 0; z-index: 999992; margin: 0 !important;
      background: var(--rink); border-top: 1px solid var(--line);
      padding: 6px max(10px, calc((100% - 760px) / 2)) calc(12px + max(env(safe-area-inset-bottom, 0px), var(--bb-vv-bottom, 0px)));}
  .st-key-nav_pages [data-testid="stButtonGroup"], .st-key-nav_pages [data-testid="stButtonGroup"] > div {width: 100%; gap: 0 !important;}
  .st-key-nav_pages button {flex: 1 1 0 !important; min-height: 52px !important; background: transparent !important;
      border: 0 !important; border-radius: 0 !important; box-shadow: none !important; position: relative;}
  .st-key-nav_pages button p {color: var(--fog) !important; font-family: var(--body) !important; font-weight: 500 !important;
      font-size: .86rem !important;}
  .st-key-nav_pages button p {white-space: nowrap !important; overflow: visible !important; text-overflow: clip !important;}
  .st-key-nav_pages button[aria-checked="true"],
  .st-key-nav_pages button[data-selected],
  .st-key-nav_pages button[kind$="Active"] {background: transparent !important;}
  .st-key-nav_pages button[aria-checked="true"] p,
  .st-key-nav_pages button[data-selected] p,
  .st-key-nav_pages button[kind$="Active"] p {color: var(--chalk) !important; font-weight: 700 !important;}
  .st-key-nav_pages button[aria-checked="true"]::before,
  .st-key-nav_pages button[data-selected]::before,
  .st-key-nav_pages button[data-selected="true"]::before,
  .st-key-nav_pages button[kind$="Active"]::before {content: ""; position: absolute; top: 2px;
      left: 50%; width: 26px; height: 3px; margin-left: -13px; border-radius: 2px; background: #10E8A0;
      box-shadow: 0 0 10px rgba(16, 232, 160, .75);}
  /* every other pill (legacy views, sim parts, settings, stat chips): navy at rest, emerald when picked.
     Streamlit 1.68 marks the picked one with data-selected and kind ending in Active, not only aria-checked. */
  [data-testid="stButtonGroup"] button:not(:where([data-testid="stTooltipIcon"] button)) {
      background: var(--rink) !important; border: 1px solid var(--line) !important; color: var(--chalk) !important;
      box-shadow: none !important;}
  [data-testid="stButtonGroup"] button[aria-checked="true"],
  [data-testid="stButtonGroup"] button[aria-pressed="true"],
  [data-testid="stButtonGroup"] button[data-selected],
  [data-testid="stButtonGroup"] button[kind$="Active"] {
      background: linear-gradient(90deg, #10E8A0, #00D4B8) !important; border-color: transparent !important;
      color: #031A12 !important; box-shadow: 0 0 14px rgba(16, 232, 160, .28) !important;}
  [data-testid="stButtonGroup"] button[aria-checked="true"] p,
  [data-testid="stButtonGroup"] button[aria-pressed="true"] p,
  [data-testid="stButtonGroup"] button[data-selected] p,
  [data-testid="stButtonGroup"] button[kind$="Active"] p {color: #031A12 !important; font-weight: 700 !important;}
  /* views: one even row of 44px pills so a phone can reach every label, emerald when picked */
  .st-key-nav_views {margin: 2px 0 8px;}
  .st-key-nav_views [data-testid="stButtonGroup"],
  .st-key-nav_views [data-testid="stButtonGroup"] > div {width: 100%; gap: 6px !important; flex-wrap: nowrap !important;
      overflow: visible !important; mask-image: none !important; -webkit-mask-image: none !important;}
  .st-key-nav_views button {border-radius: 999px !important; background: transparent !important; border: 1px solid var(--line) !important;
      min-height: 44px !important; padding: 6px 8px !important; box-shadow: none !important;
      flex: 1 1 0 !important; min-width: 0 !important;}
  .st-key-nav_views button p {color: var(--fog) !important; font-weight: 500 !important; font-size: .86rem !important;
      text-align: center; white-space: nowrap !important; overflow: visible !important; text-overflow: clip !important;}
  .st-key-nav_views button[aria-checked="true"],
  .st-key-nav_views button[data-selected],
  .st-key-nav_views button[kind$="Active"] {
      background: linear-gradient(90deg, #10E8A0, #00D4B8) !important; border-color: transparent !important;
      box-shadow: 0 0 14px rgba(16, 232, 160, .35) !important;}
  .st-key-nav_views button[aria-checked="true"] p,
  .st-key-nav_views button[data-selected] p,
  .st-key-nav_views button[kind$="Active"] p {color: #031A12 !important; font-weight: 700 !important;}
  /* sport chips: rounded squares on navy, the picked one emerald instead of acid lime */
  .st-key-sport_nav button {border-radius: 12px !important; background: var(--rink) !important; border: 1px solid var(--line) !important;
      box-shadow: none !important;}
  .st-key-sport_nav button p {color: var(--fog) !important; white-space: nowrap !important; overflow: visible !important;}
  .st-key-sport_nav button[aria-checked="true"],
  .st-key-sport_nav button[aria-pressed="true"],
  .st-key-sport_nav button[data-selected],
  .st-key-sport_nav button[kind$="Active"] {
      background: rgba(16, 232, 160, .16) !important; border-color: #10E8A0 !important;
      box-shadow: 0 0 12px rgba(16, 232, 160, .28) !important;}
  .st-key-sport_nav button[aria-checked="true"] p,
  .st-key-sport_nav button[aria-pressed="true"] p,
  .st-key-sport_nav button[data-selected] p,
  .st-key-sport_nav button[kind$="Active"] p {color: var(--chalk) !important; font-weight: 700 !important;}
  /* phone-only one-tap jumps. Off the bottom bar, and off the desktop layout. */
  .st-key-phone_jumps {display: none !important;}
  @media (max-width: 639.98px) {
    .st-key-phone_jumps {display: block !important; margin: 2px 0 8px !important;}
    .st-key-phone_jumps [data-testid="stHorizontalBlock"] {flex-direction: row !important; flex-wrap: nowrap !important; gap: 8px !important;}
    .st-key-phone_jumps [data-testid="stColumn"],
    .st-key-phone_jumps [data-testid="column"] {min-width: 0 !important; flex: 1 1 0 !important; width: auto !important;}
    .st-key-phone_jumps button {border-radius: 999px !important; min-height: 40px !important;
        background: rgba(16, 232, 160, .12) !important; border: 1px solid #10E8A0 !important; box-shadow: none !important;}
    .st-key-phone_jumps button p {color: #F4F8FF !important; font-weight: 700 !important; font-size: .92rem !important;
        white-space: nowrap !important; overflow: visible !important; text-overflow: clip !important;}
    .st-key-nav_pages button p {font-size: .78rem !important;}
    /* Long chips wrap. The bottom bar and the even view row stay one line. */
    [data-testid="stButtonGroup"] > div,
    .st-key-sport_nav div[data-testid="stButtonGroup"] > div {
        flex-wrap: wrap !important; overflow: visible !important;
        mask-image: none !important; -webkit-mask-image: none !important;}
    .st-key-nav_pages div[data-testid="stButtonGroup"] > div,
    .st-key-nav_views div[data-testid="stButtonGroup"] > div,
    .st-key-board_show div[data-testid="stButtonGroup"] > div {
        flex-wrap: nowrap !important; overflow: hidden !important;
        mask-image: none !important; -webkit-mask-image: none !important;}
  }
  [data-testid="stMain"]:has(.bb-hide-sports) .st-key-sport_nav {display: none !important;}
  /* The shared selected-pill rule is just as specific as these. Restate the
     bottom bar so a picked page stays a light label plus an emerald tick. */
  .st-key-nav_pages button,
  .st-key-nav_pages button[aria-checked="true"],
  .st-key-nav_pages button[data-selected],
  .st-key-nav_pages button[kind$="Active"] {
      background: transparent !important; border: 0 !important; border-radius: 0 !important;
      box-shadow: none !important;}
  .st-key-nav_pages button p {color: var(--fog) !important; font-weight: 500 !important;}
  .st-key-nav_pages button[aria-checked="true"] p,
  .st-key-nav_pages button[data-selected] p,
  .st-key-nav_pages button[kind$="Active"] p {color: var(--chalk) !important; font-weight: 700 !important;}
  /* the slip sits above the tab bar, its two buttons side by side */
  .slip {bottom: calc(136px + env(safe-area-inset-bottom, 0px)) !important; background: var(--rink2) !important;
      color: var(--chalk) !important; border: 1px solid var(--line) !important; border-radius: 16px !important;
      box-shadow: 0 10px 28px rgba(0,0,0,.55) !important; animation: none !important;}
  .slip * {color: var(--chalk) !important;} .slip .pay b, .slip b {color: var(--chalk) !important;}
  .slip .chips i {background: var(--rink) !important; border: 1px solid var(--line) !important;}
  .st-key-slip_open_parlay, .st-key-slip_place_bet {position: fixed !important; z-index: 999991;
      bottom: calc(80px + env(safe-area-inset-bottom, 0px)); width: min(274px, calc(50% - 16px)) !important; transform: none !important;}
  .st-key-slip_open_parlay {left: auto !important; right: calc(50% + 4px);}
  .st-key-slip_place_bet {left: calc(50% + 4px);}
  .block-container {padding-bottom: calc(15rem + env(safe-area-inset-bottom, 0px)) !important;}
  /* the wordmark and its rule: flat, no glow */
  .mast {box-shadow: none !important; border-image: none !important;}
  .mast::after, .mast::before {background: var(--line) !important; box-shadow: none !important; filter: none !important;}
  .mast .wm {background: none !important; -webkit-text-fill-color: var(--chalk) !important; color: var(--chalk) !important;
      text-shadow: none !important; filter: none !important; font-family: var(--display) !important; font-weight: 800 !important;}
  .mast .wm i {background: linear-gradient(100deg, #10E8A0 10%, #FFD166 95%) !important;
      -webkit-background-clip: text !important; background-clip: text !important;
      -webkit-text-fill-color: transparent !important; color: #10E8A0 !important;}
  .mast .dt b {font-family: var(--display) !important;}
  .tk-bp {font-size: .8rem; color: var(--fog); margin: 4px 0 2px;}
  /* Long chips wrap so a label is never cut by a scrolling mask.
     The bottom bar, the even view row, and the board switch stay one line. */
  [data-testid="stButtonGroup"] > div,
  .st-key-sport_nav div[data-testid="stButtonGroup"] > div {
      flex-wrap: wrap !important; overflow: visible !important;
      mask-image: none !important; -webkit-mask-image: none !important;}
  .st-key-nav_pages div[data-testid="stButtonGroup"] > div,
  .st-key-nav_views div[data-testid="stButtonGroup"] > div,
  .st-key-board_show div[data-testid="stButtonGroup"] > div {
      flex-wrap: nowrap !important; overflow: hidden !important;
      mask-image: none !important; -webkit-mask-image: none !important;}

  /* phone usability: even touch targets, thumb-sized line slider, sample banner */
  .st-key-nav_views [data-testid="stButtonGroup"] button,
  .st-key-board_show [data-testid="stButtonGroup"] button {
      flex: 1 1 0 !important; min-width: 0 !important; min-height: 44px !important;}
  .st-key-board_show [data-testid="stButtonGroup"],
  .st-key-board_show [data-testid="stButtonGroup"] > div {width: 100%; gap: 6px !important; flex-wrap: nowrap !important;}
  .st-key-board_show button {flex: 1 1 0 !important; min-width: 0 !important; min-height: 44px !important;
      padding: 6px 8px !important; border-radius: 999px !important;}
  .st-key-nav_views button p, .st-key-board_show button p {
      text-align: center; white-space: nowrap !important;
      font-size: clamp(.72rem, 2.7vw, .86rem) !important;}
  .sample-banner {position: sticky; top: 0; z-index: 30; background: #F5B53D; color: #0B0D11;
      font-weight: 800; letter-spacing: .03em; text-transform: uppercase; text-align: center;
      padding: 12px 14px; border-radius: 12px; margin: 0 0 10px; font-size: .95rem; line-height: 1.35;}
  .sample-badge {display: inline-flex; align-items: center; background: #F5B53D; color: #0B0D11;
      font-weight: 800; letter-spacing: .08em; font-size: .72rem; line-height: 1; padding: 4px 8px;
      border-radius: 6px; margin-right: 6px; vertical-align: middle;}
  .tk.tk-sample {box-shadow: inset 0 0 0 2px #F5B53D;}
  .line-now {display: flex; align-items: baseline; justify-content: center; gap: 10px;
      font-size: 1rem; color: var(--fog); margin: 0;}
  .line-now b {font-family: var(--display); font-size: 2.6rem; font-weight: 800; color: var(--chalk);
      letter-spacing: .02em; font-variant-numeric: tabular-nums; line-height: 1;}
  .st-key-line_slider [data-testid="stSlider"],
  .st-key-pm_line_slider [data-testid="stSlider"],
  [class*="_simslide"] [data-testid="stSlider"] {padding: 18px 18px 12px !important;}
  /* Streamlit 1.68 draws the thumb as the div around the value label. */
  :is(.st-key-line_slider, .st-key-pm_line_slider, [class*="_simslide"])
      div:has(> [data-testid="stSliderThumbValue"]) {
      width: 36px !important; height: 36px !important;}
  @media (max-width: 639.98px) {
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] {gap: 8px !important;}
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        flex: 1 1 0 !important; min-width: 0 !important;}
    [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] button,
    [class*="st-key-btnrow"] [data-testid="stPopover"] > button {
        min-height: 44px !important; width: 100% !important; padding: 8px 6px !important;}
    [class*="st-key-btnrow"] [data-testid="stPopover"] {width: 100% !important;}
    .mast {padding: 0 2px 6px !important; margin-bottom: 4px !important;}
    .status-strip {margin: 2px 0 6px; padding: 5px 8px;}
    .tiles {margin: 2px 0 6px;}
    .gh {padding: 8px 10px !important;}
    /* Phone system nav (Android 3-button bar) paints over the tab labels
       when safe-area-inset-bottom is 0. Keep the labels above that bar. */
    .st-key-nav_pages {padding-bottom: calc(32px + max(env(safe-area-inset-bottom, 0px), var(--bb-vv-bottom, 0px))) !important;}
    .slip {bottom: calc(168px + max(env(safe-area-inset-bottom, 0px), var(--bb-vv-bottom, 0px))) !important;}
    .st-key-slip_open_parlay, .st-key-slip_place_bet {
        bottom: calc(112px + max(env(safe-area-inset-bottom, 0px), var(--bb-vv-bottom, 0px))) !important;}
  }
  /* 5-gate verdict: one tap selects a tile and opens its reason under the grid */
  .g5 {margin: 8px 0 4px; padding: 10px; border: 1px solid var(--line); border-radius: 16px; background: #10151c;}
  .g5-h {font-family: var(--display); font-weight: 800; letter-spacing: .06em; font-size: .78rem;
      color: var(--fog); margin-bottom: 8px;}
  .g5-grid {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; position: relative;}
  .g5-in {position: absolute; opacity: 0; width: 0; height: 0; pointer-events: none;}
  .g5-tile {min-height: 64px; border-radius: 12px; background: #1a2030; border: 1px solid #2a3344;
      display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
      cursor: pointer; text-align: center; padding: 8px 4px; -webkit-tap-highlight-color: transparent;}
  .g5-tile b {font-size: .92rem; font-weight: 700; line-height: 1.1; color: inherit;}
  .g5-tile span {font-size: .68rem; letter-spacing: .06em; font-weight: 700; color: var(--fog);}
  .g5-pass {color: #2FD17C;} .g5-fail {color: #FF7A93;}
  .g5-pending, .g5-caution {color: #E6C15A;} .g5-na {color: var(--fog);}
  .g5-pick-lineup:checked ~ .g5-lab-lineup,
  .g5-pick-price:checked ~ .g5-lab-price,
  .g5-pick-matchup:checked ~ .g5-lab-matchup,
  .g5-pick-situation:checked ~ .g5-lab-situation,
  .g5-pick-risk:checked ~ .g5-lab-risk {box-shadow: inset 0 0 0 2px currentColor; background: #222a38;}
  .g5-why {display: none; grid-column: 1 / -1; background: #0d1218; border-radius: 12px;
      padding: 12px 14px; border: 1px solid #2a3344;}
  .g5-why p {margin: 0 0 8px; font-size: .92rem; line-height: 1.4; color: var(--chalk);}
  .g5-why p:last-child {margin-bottom: 0;}
  .g5-why-h {font-weight: 800; margin-bottom: 6px; font-size: .95rem;}
  .g5-why-h span {letter-spacing: .04em; font-size: .78rem;}
  .g5-pick-lineup:checked ~ .g5-panel-lineup,
  .g5-pick-price:checked ~ .g5-panel-price,
  .g5-pick-matchup:checked ~ .g5-panel-matchup,
  .g5-pick-situation:checked ~ .g5-panel-situation,
  .g5-pick-risk:checked ~ .g5-panel-risk {display: block;}
  .g5-foot {margin-top: 8px; font-size: .8rem; color: var(--fog); line-height: 1.35;}

  /* ================= Better Bets visual refresh =================
     A calmer sportsbook look: slate surfaces, emerald signal, warm amber
     actions. Keep all stateful widgets and the five-gate semantics intact. */
  :root {
    --night: #070B14;
    --rink: #0C1425;
    --rink2: #142135;
    --brand: #10E8A0;
    --line: rgba(164,184,208,.18);
    --chalk: #F5F8FC;
    --fog: #9AA9BC;
    --hit: #10E8A0;
    --miss: #F27782;
    --heat: #FFB830;
    --gold: #FFB830;
    --wait: #B8A7F5;
  }
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(65% 28% at 50% 0%, rgba(50,211,154,.075), transparent 75%),
      var(--night) !important;
  }
  .block-container {max-width: 820px !important; padding-top: 1.25rem !important;}
  .mast {border-bottom: 1px solid var(--line) !important; padding: 8px 2px 13px !important;}
  .mast .wm {font-size: clamp(2rem, 7vw, 2.65rem) !important; letter-spacing: -.035em !important;}
  .mast .wm i {
    background: linear-gradient(100deg, #10E8A0 10%, #FFD166 95%) !important;
    -webkit-background-clip: text !important; background-clip: text !important;
    -webkit-text-fill-color: transparent !important;
  }
  /* Sport and page navigation: selected states read as active, not neon. */
  .st-key-sport_nav [data-testid="stButtonGroup"] button,
  .st-key-nav_views [data-testid="stButtonGroup"] button {
    border: 1px solid var(--line) !important; border-radius: 999px !important;
    background: rgba(255,255,255,.035) !important; min-height: 42px !important;
  }
  .st-key-sport_nav [data-testid="stButtonGroup"] button[aria-checked="true"],
  .st-key-sport_nav [data-testid="stButtonGroup"] button[data-selected="true"],
  .st-key-nav_views [data-testid="stButtonGroup"] button[aria-checked="true"],
  .st-key-nav_views [data-testid="stButtonGroup"] button[data-selected="true"] {
    background: rgba(50,211,154,.14) !important;
    border-color: rgba(50,211,154,.52) !important;
  }
  .st-key-sport_nav button p, .st-key-nav_views button p {
    font-weight: 700 !important; letter-spacing: .005em;
  }
  .st-key-nav_pages {
    background: rgba(13,21,34,.96) !important;
    border-top: 1px solid var(--line) !important;
    backdrop-filter: blur(18px);
  }
  .st-key-nav_pages button {min-height: 56px !important;}
  .st-key-nav_pages button[aria-checked="true"] p,
  .st-key-nav_pages button[data-selected="true"] p {color: var(--hit) !important;}
  /* Game header and board summary. */
  .gh {
    border: 1px solid var(--line) !important; border-radius: 18px !important;
    background-color: #131F30 !important; padding: 16px !important;
    box-shadow: 0 12px 28px rgba(0,0,0,.16);
  }
  .ghm .tm {font-size: 1.15rem !important;}
  .ghm .at {color: var(--fog) !important;}
  .tiles {gap: 8px !important; margin: 10px 0 14px !important;}
  .tiles .tile {
    background: linear-gradient(180deg, rgba(255,255,255,.055), rgba(255,255,255,.018)) !important;
    border: 1px solid var(--line) !important; border-radius: 14px !important;
    padding: 10px 8px !important;
  }
  .tiles .tl {color: var(--fog) !important; font-weight: 700 !important; letter-spacing: .025em;}
  .tiles .tv {font-size: 1.55rem !important; font-weight: 800 !important;}
  /* Player accordions are the main discovery surface. */
  details.pl {
    background: linear-gradient(180deg, #142135, #111B2A) !important;
    border: 1px solid var(--line) !important; border-radius: 16px !important;
    margin: 0 0 10px !important; box-shadow: 0 8px 22px rgba(0,0,0,.12);
  }
  details.pl[open] {
    border-color: rgba(50,211,154,.42) !important;
    box-shadow: 0 10px 26px rgba(0,0,0,.2);
  }
  .pl > summary {min-height: 68px; padding: 12px 14px !important; gap: 12px !important;}
  .pl > summary::after {
    content: "⌄"; color: var(--fog); font-size: 1.2rem; font-weight: 800;
    margin-left: 2px; transition: transform .15s ease;
  }
  details.pl[open] > summary::after {transform: rotate(180deg); color: var(--hit);}
  .pn b {font-family: var(--display) !important; font-size: 1.28rem !important; letter-spacing: .005em;}
  .pn div {font-size: .82rem !important; margin-top: 3px;}
  .chs {flex-wrap: wrap; justify-content: flex-end;}
  .ch {border-radius: 999px !important; padding: 3px 8px !important; font-size: .8rem !important;}
  .plb {padding: 0 14px 12px !important;}
  .pm {border-top: 1px solid var(--line) !important;}
  .pm summary {padding: 10px 4px !important;}
  .sd {background: #17253A !important; border-radius: 12px !important;}
  .sd.play {border-color: rgba(50,211,154,.6) !important; background: rgba(50,211,154,.09) !important;}
  .sd.hi {border-color: rgba(242,185,101,.55) !important; background: rgba(242,185,101,.08) !important;}
  /* Best-bet cards use the same surface and spacing as player cards. */
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {
    border: 1px solid var(--line) !important; border-radius: 16px !important;
    background: linear-gradient(180deg, #142135, #111B2A) !important;
    box-shadow: 0 8px 22px rgba(0,0,0,.14) !important;
    padding: 12px !important; margin-bottom: 12px !important;
  }
  .tk {background: transparent !important; border-radius: 12px !important;}
  .tk .tk-pick {letter-spacing: -.015em;}
  /* Prominent per-card line adjustment controls, including Best Bets. */
  [class*="st-key-gvprop_action_"] {
    background: rgba(255,255,255,.025) !important;
    border-color: rgba(50,211,154,.2) !important;
    border-radius: 0 0 14px 14px !important;
  }
  [class*="st-key-gvprop_action_"] [data-testid="stPopover"] > button,
  [data-testid="stVerticalBlockBorderWrapper"]:has(.tk) [data-testid="stPopover"] > button {
    width: 100% !important; min-height: 46px !important;
    border-radius: 12px !important; font-weight: 800 !important;
    color: #F5F8FC !important;
    background: linear-gradient(100deg, rgba(50,211,154,.16), rgba(242,185,101,.12)) !important;
    border: 1px solid rgba(50,211,154,.38) !important;
  }
  [data-testid="stPopoverBody"] {
    background: #142135 !important; border: 1px solid var(--line) !important;
    border-radius: 16px !important; box-shadow: 0 18px 45px rgba(0,0,0,.42) !important;
  }
  [data-testid="stPopoverBody"] [data-testid="stSlider"] {padding: 18px 12px 12px !important;}
  [data-testid="stPopoverBody"] [data-testid="stButton"] button {
    min-height: 44px !important; border-radius: 11px !important;
  }
  [data-testid="stPopoverBody"] [data-testid="stButtonGroup"] button {
    min-height: 42px !important; border-radius: 10px !important;
  }
  /* Stat selector inside an Adjust Lines popover: keep every supported market
     reachable without shrinking the labels to unreadable pills. */
  [data-testid="stPopoverBody"] [class*="_simstat"] [data-testid="stButtonGroup"] > div {
    display: flex !important; flex-wrap: wrap !important; gap: 6px !important;
    overflow: visible !important; mask-image: none !important;
  }
  [data-testid="stPopoverBody"] [class*="_simstat"] [data-testid="stButtonGroup"] button {
    flex: 1 1 auto !important; min-width: max-content !important;
    min-height: 40px !important; border-radius: 10px !important;
    background: rgba(255,255,255,.045) !important; border: 1px solid var(--line) !important;
  }
  [data-testid="stPopoverBody"] [class*="_simstat"] [data-testid="stButtonGroup"] button[aria-checked="true"],
  [data-testid="stPopoverBody"] [class*="_simstat"] [data-testid="stButtonGroup"] button[data-selected="true"] {
    background: rgba(50,211,154,.16) !important;
    border-color: rgba(50,211,154,.55) !important;
  }
  [data-testid="stPopoverBody"] [class*="_simslide"] [data-testid="stSlider"] {
    padding: 22px 18px 14px !important;
  }
  [data-testid="stPopoverBody"] .line-now {margin: 8px 0 0;}
  [data-testid="stPopoverBody"] .line-now b {color: var(--hit) !important;}

  /* Better tap spacing on narrow phones. */
  @media (max-width: 640px) {
    .block-container {padding-left: .72rem !important; padding-right: .72rem !important;}
    .pl > summary {min-height: 72px; padding: 11px 10px !important; gap: 8px !important;}
    .pn b {font-size: 1.12rem !important;}
    .pn div {font-size: .73rem !important;}
    .chs {max-width: 94px;}
    .ch {font-size: .72rem !important; padding: 3px 6px !important;}
    .tiles .tile {padding: 8px 3px !important;}
    .tiles .tl {font-size: .62rem !important;}
    .tiles .tv {font-size: 1.28rem !important;}
    .gh {padding: 12px 10px !important;}
    .tlogo {width: 46px !important; height: 46px !important;}
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {padding: 9px !important;}
    .tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring {
      width: 72px !important; height: 72px !important;
    }
  }


  /* Desktop deserves a real dashboard canvas. The previous 820px cap
     made the wide layout feel like a phone column with empty gutters.
     Keep the compact single-column reading flow on tablets and phones. */
  @media (min-width: 1100px) {
    .block-container {
      max-width: 1180px !important;
      padding-left: 2rem !important;
      padding-right: 2rem !important;
    }
    .mast {margin-bottom: 16px !important;}
    .st-key-nav_top, .st-key-sport_nav {max-width: 1180px; margin-left: auto; margin-right: auto;}
  }
  @media (min-width: 1500px) {
    .block-container {max-width: 1260px !important;}
  }

  /* Final UI polish: consistent focus, feedback, and dense-data readability. */
  :where(button, a, input, textarea, select, [role="button"], [tabindex]):focus-visible {
    outline: 2px solid var(--heat, #F4B860) !important;
    outline-offset: 3px !important;
    box-shadow: 0 0 0 4px rgba(244,184,96,.12) !important;
  }
  :where(button, [role="button"]):disabled,
  :where(button, [role="button"]):where([aria-disabled="true"], [data-disabled="true"]) {
    cursor: not-allowed !important;
    opacity: .48 !important;
    filter: saturate(.55);
  }
  :where(input, textarea, [data-baseweb="select"] > div):focus-within {
    border-color: rgba(34,197,139,.72) !important;
  }
  /* Streamlit tables and wide research outputs scroll inside their own frame. */
  [data-testid="stDataFrame"], [data-testid="stTable"] {
    max-width: 100%;
    border: 1px solid var(--line, rgba(148,163,184,.16));
    border-radius: 12px;
    overflow: hidden;
  }
  [data-testid="stDataFrame"] > div {max-width: 100%;}
  [data-testid="stAlert"] {
    border-radius: 12px !important;
    border-width: 1px !important;
    line-height: 1.45;
  }
  [data-testid="stCaptionContainer"] {line-height: 1.4;}
  /* Avoid hover-only affordances and preserve readable tap targets on touch. */
  @media (hover: hover) and (pointer: fine) {
    .stButton button:not(:disabled), [data-testid="stPopover"] button:not(:disabled) {
      transition: border-color .15s ease, background-color .15s ease,
                  transform .15s ease, box-shadow .15s ease;
    }
    .stButton button:not(:disabled):hover,
    [data-testid="stPopover"] button:not(:disabled):hover {
      transform: translateY(-1px);
    }
  }
  @media (max-width: 640px) {
    /* The colored box inside gets the padding, so its edges line up with the cards. */
    [data-testid="stAlert"] {padding: 0 !important;}
    [data-testid="stAlertContainer"] {padding: 10px 12px !important; border-radius: 12px !important;}
    [data-testid="stDataFrame"], [data-testid="stTable"] {font-size: .86rem;}
    /* Let the best-prop context use two readable lines instead of truncating
       almost all of it on narrow phones. Keep status chips from shrinking. */
    .pn div {
      white-space: normal !important; display: -webkit-box !important;
      -webkit-box-orient: vertical !important; -webkit-line-clamp: 2 !important;
      overflow: hidden !important; text-overflow: clip !important;
      line-height: 1.25 !important;
    }
    .chs {flex: 0 0 auto; align-content: center;}
    /* Keep compact player cards compact in the final phone override block. */
    .tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring {width: 72px !important; height: 72px !important;}
    .stTextInput input, .stNumberInput input, .stTextArea textarea,
    [data-baseweb="select"] > div {min-height: 44px !important;}
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      scroll-behavior: auto !important;
      animation-duration: .01ms !important;
      animation-iteration-count: 1 !important;
      transition-duration: .01ms !important;
    }
  }

  /* Better Bets visual refresh: stronger hierarchy without adding heavy assets. */
  :root {
    --bb-accent: #36E3A3;
    --bb-accent-soft: rgba(54,227,163,.13);
    --bb-panel: #111D2D;
    --bb-panel-raised: #17263A;
  }
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(55rem 24rem at 12% -8%, rgba(54,227,163,.105), transparent 68%),
      radial-gradient(42rem 22rem at 95% 5%, rgba(107,139,255,.075), transparent 72%),
      var(--night) !important;
  }
  .mast {
    position: relative;
    border-bottom: 1px solid rgba(54,227,163,.32) !important;
  }
  .mast:after {
    content: "";
    position: absolute; left: 0; bottom: -2px; width: 92px; height: 3px;
    border-radius: 3px; background: linear-gradient(90deg,var(--bb-accent),#FFD166);
    box-shadow: 0 0 18px rgba(54,227,163,.28);
  }
  .mast .wm {text-shadow: 0 8px 28px rgba(0,0,0,.22);}
  [data-testid="stVerticalBlockBorderWrapper"] {
    transition: border-color .16s ease, box-shadow .16s ease;
  }
  [data-testid="stVerticalBlockBorderWrapper"]:has(.tk),
  details.pl {
    background-image: linear-gradient(145deg,rgba(255,255,255,.035),transparent 48%) !important;
  }
  [data-testid="stVerticalBlockBorderWrapper"]:has(.tk):hover,
  details.pl:hover {
    border-color: rgba(54,227,163,.34) !important;
    box-shadow: 0 12px 30px rgba(0,0,0,.22), 0 0 0 1px rgba(54,227,163,.045) !important;
  }
  .tk-pick, .pn b {text-wrap: balance;}
  .p-good, .g-pass {box-shadow: inset 0 0 0 1px rgba(54,227,163,.08);}
  [data-testid="stProgress"] > div > div {background: linear-gradient(90deg,#27C98B,#B8F5D8) !important;}
  [data-testid="stTabs"] [data-baseweb="tab-list"] {
    padding: 5px; border: 1px solid var(--line); border-radius: 14px;
    background: rgba(7,13,22,.42);
  }
  [data-testid="stTabs"] [data-baseweb="tab"] {
    border-radius: 10px; transition: background .15s ease;
  }
  [data-testid="stTabs"] [aria-selected="true"] {
    background: rgba(54,227,163,.105) !important;
  }
  [data-testid="stExpander"] {
    border: 1px solid var(--line) !important; border-radius: 13px !important;
    background: rgba(255,255,255,.018) !important;
  }
  [data-testid="stExpander"] summary {font-weight: 700;}
  [data-testid="stMetric"] {
    padding: 12px 14px; border: 1px solid var(--line);
    border-radius: 13px; background: linear-gradient(150deg,rgba(255,255,255,.045),rgba(255,255,255,.012));
  }
  [data-testid="stMetricValue"] {font-variant-numeric: tabular-nums; letter-spacing: -.035em;}
  .stButton button[kind="primary"] {
    background: linear-gradient(105deg,#25C98D,#55E7B0) !important;
    box-shadow: 0 6px 18px rgba(37,201,141,.16);
  }
  @media (max-width: 640px) {
    /* Keep the compact rating ring sized correctly in the final phone cascade. */
    .tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring {
      width: 72px !important; height: 72px !important;
    }
    .mast {padding-bottom: 15px !important;}
    [data-testid="stTabs"] [data-baseweb="tab-list"] {gap: 2px; overflow-x: auto;}
    [data-testid="stTabs"] [data-baseweb="tab"] {padding-left: 10px; padding-right: 10px;}
    [data-testid="stMetric"] {padding: 9px 10px;}
  }
  @media (prefers-reduced-motion: reduce) {
    [data-testid="stVerticalBlockBorderWrapper"], details.pl, [data-baseweb="tab"] {transition: none !important;}
  }


  /* Slate UX v2: clearer hierarchy, calmer surfaces, better touch/readability. */
  .bb-slate-hero {
    display:flex; align-items:center; justify-content:space-between; gap:18px;
    position:relative; overflow:hidden; margin:8px 0 12px; padding:20px 22px;
    border:1px solid rgba(16,232,160,.22); border-radius:20px;
    background:
      radial-gradient(85% 150% at 100% 0%, rgba(16,232,160,.13), transparent 58%),
      linear-gradient(135deg, #111E32 0%, #0D1728 58%, #102238 100%);
    box-shadow: inset 0 1px 0 rgba(255,255,255,.035);
  }
  .bb-slate-copy {min-width:0; flex:1;}
  .bb-slate-kicker {font-size:.68rem; line-height:1.3; font-weight:800; letter-spacing:.14em;
    color:#10E8A0; margin-bottom:6px;}
  .bb-slate-title {font-family:var(--display); font-size:2.15rem; line-height:.98;
    font-weight:800; letter-spacing:-.015em; color:var(--chalk);}
  .bb-slate-title span {color:#9BAAC2; font-weight:600;}
  .bb-slate-copy p {max-width:560px; margin:8px 0 0; color:#AAB8CD;
    font-size:.88rem; line-height:1.5;}
  .bb-slate-stats {display:flex; flex:0 0 auto; gap:8px;}
  .bb-slate-stats > div {min-width:92px; padding:10px 12px; border-radius:13px;
    border:1px solid rgba(148,178,224,.16); background:rgba(4,12,24,.35); text-align:center;}
  .bb-slate-stats b {display:block; color:#F4F8FF; font-family:var(--display);
    font-size:1.65rem; line-height:1.05; font-weight:800; font-variant-numeric:tabular-nums;}
  .bb-slate-stats b i {font-style:normal; color:#7E91AC; font-size:1rem;}
  .bb-slate-stats small {display:block; margin-top:4px; color:#9BAAC2; font-size:.58rem;
    font-weight:800; letter-spacing:.09em; white-space:nowrap;}
  /* Improve scanning without turning every panel into a bright card. */
  [data-testid="stSubheader"] {margin-top:1.15rem !important; margin-bottom:.5rem !important;}
  [data-testid="stCaptionContainer"] {line-height:1.45;}
  [data-testid="stExpander"] {border:1px solid rgba(148,178,224,.18) !important;
    border-radius:14px !important; background:rgba(12,20,37,.58) !important;}
  [data-testid="stExpander"] summary {padding:10px 13px !important; font-weight:650;}
  [data-testid="stDataFrame"], [data-testid="stTable"] {border:1px solid var(--line);
    border-radius:14px; overflow:hidden;}
  [data-testid="stTextInput"] input, [data-testid="stNumberInput"] input,
  [data-testid="stSelectbox"] [data-baseweb="select"] > div,
  [data-testid="stMultiSelect"] [data-baseweb="select"] > div {
    border-radius:11px !important; border-color:rgba(148,178,224,.25) !important;}
  .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {
    transition:transform .14s ease, border-color .14s ease, filter .14s ease;}
  .stButton button:hover, [data-testid="stPopover"] button:hover,
  .stDownloadButton button:hover {border-color:rgba(16,232,160,.5) !important; filter:brightness(1.06);}
  .stButton button:active {transform:translateY(1px);}
  [data-testid="stMetric"] {background:rgba(20,32,56,.52); border:1px solid var(--line);
    border-radius:14px; padding:12px 14px;}
  [data-testid="stMetricLabel"] {color:var(--fog) !important; font-size:.78rem !important;}
  [data-testid="stMetricValue"] {font-family:var(--display) !important; font-weight:800;
    font-variant-numeric:tabular-nums;}
  @media (max-width: 639.98px) {
    .bb-slate-hero {align-items:stretch; flex-direction:column; gap:13px; margin:6px 0 10px;
      padding:15px 15px 13px; border-radius:16px;}
    .bb-slate-title {font-size:1.85rem;}
    .bb-slate-copy p {font-size:.8rem; line-height:1.42; margin-top:6px;}
    .bb-slate-stats {display:grid; grid-template-columns:1fr 1fr; gap:7px;}
    .bb-slate-stats > div {min-width:0; padding:8px 9px; text-align:left;}
    .bb-slate-stats b {font-size:1.35rem;}
    .bb-slate-stats small {font-size:.56rem;}
    [data-testid="stExpander"] summary {padding:9px 10px !important;}
    [data-testid="stMetric"] {padding:9px 10px;}
  }

  /* Branded identity and discovery controls, layered onto the Tonight-first shell. */
  .bb-brand {display:flex;align-items:center;gap:9px;flex:0 0 auto;min-width:0;}
  .bb-brand-mark {display:grid;place-items:center;flex:0 0 36px;width:36px;height:36px;
    border-radius:11px;color:#04170F;font:900 .9rem/1 var(--body);letter-spacing:-.06em;
    background:linear-gradient(145deg,#48F0B2,#10B98C);box-shadow:0 4px 14px rgba(16,232,160,.18);}
  .bb-brand-copy {display:flex;flex-direction:column;gap:2px;min-width:0;}
  .bb-brand-copy b {font:800 .9rem/1 var(--display);letter-spacing:.035em;color:var(--chalk);white-space:nowrap;}
  .bb-brand-copy i {font-style:normal;color:var(--hit);}
  .bb-brand-copy small {font:700 .53rem/1.2 var(--body);color:var(--fog);letter-spacing:.11em;white-space:nowrap;}
  [class*="st-key-best_prop_search_"] [data-baseweb="input"] {
    min-height:46px !important;border-radius:13px !important;
    background:rgba(20,32,56,.72) !important;border-color:rgba(148,178,224,.25) !important;
  }
  [class*="st-key-best_prop_tier_"] [data-testid="stSegmentedControl"] {
    width:100%;padding:3px;border:1px solid rgba(148,178,224,.2);
    border-radius:13px;background:rgba(12,20,37,.78);
  }
  [class*="st-key-best_prop_tier_"] button {
    min-height:40px !important;border-radius:10px !important;
    font-size:.78rem !important;font-weight:800 !important;
  }
  [class*="st-key-best_prop_tier_"] button[aria-checked="true"],
  [class*="st-key-best_prop_tier_"] button[data-selected="true"] {
    background:linear-gradient(90deg,#10E8A0,#00D4B8) !important;
    color:#031A12 !important;border-color:transparent !important;
  }
  @media (max-width:640px) {
    .bb-brand-copy {display:none;}
    .bb-brand-mark {width:32px;height:32px;flex-basis:32px;border-radius:10px;}
    .bb-topbar {gap:8px !important;}
    .bb-menu-open {padding-left:9px !important;padding-right:9px !important;}
    .bb-location {flex:1 1 auto;}
    .bb-where {font-size:1.1rem !important;}
    [class*="st-key-tonight_game_search_"] input,
    [class*="st-key-best_prop_search_"] [data-baseweb="input"] {
      min-height:46px !important;border-radius:13px !important;
      background:rgba(20,32,56,.72) !important;border-color:rgba(148,178,224,.28) !important;
    }
    [class*="st-key-best_prop_tier_"] button {padding-left:7px !important;padding-right:7px !important;}
  }

  @media (prefers-reduced-motion: reduce) {
    .stButton button, [data-testid="stPopover"] button, .stDownloadButton button {transition:none;}
    .stButton button:active {transform:none;}
  }


  /* 2026 dashboard pass: clear navigation context, calmer controls,
     and better density on desktop without sacrificing phone ergonomics. */
  .bb-topbar {display:flex !important;align-items:center !important;gap:12px !important;margin:5px 0 13px !important;min-height:48px;}
  .bb-menu-open {display:inline-flex !important;align-items:center !important;justify-content:center !important;gap:8px !important;min-height:42px !important;padding:0 14px !important;border:1px solid rgba(54,227,163,.32) !important;border-radius:12px !important;background:linear-gradient(145deg,rgba(54,227,163,.13),rgba(54,227,163,.045)) !important;color:var(--chalk) !important;box-shadow:inset 0 1px rgba(255,255,255,.045);}
  .bb-menu-icon {color:var(--bb-accent);font-size:1.05rem;}
  .bb-location {display:flex;flex-direction:column;min-width:0;gap:1px;line-height:1.15;}
  .bb-context {color:var(--fog);font-size:.64rem;font-weight:800;letter-spacing:.13em;text-transform:uppercase;}
  .bb-where {color:var(--chalk) !important;font-family:var(--display) !important;font-size:1.28rem !important;font-weight:900 !important;letter-spacing:.015em;line-height:1.05;}
  .bb-live-indicator {width:7px;height:7px;flex:0 0 7px;margin-left:auto;border-radius:50%;background:var(--bb-accent);box-shadow:0 0 0 4px rgba(54,227,163,.09),0 0 14px rgba(54,227,163,.45);opacity:.75;}
  .st-key-sport_nav {margin:0 0 10px !important;}
  .st-key-sport_nav [data-testid="stButtonGroup"] {display:flex !important;flex-wrap:nowrap !important;gap:7px !important;padding:2px 1px 6px !important;overflow-x:auto !important;scrollbar-width:none;}
  .st-key-sport_nav [data-testid="stButtonGroup"]::-webkit-scrollbar,.st-key-nav_views [data-testid="stButtonGroup"]::-webkit-scrollbar {display:none;}
  .st-key-sport_nav [data-testid="stButtonGroup"] button {min-height:40px !important;flex:0 0 auto !important;padding:0 13px !important;border-radius:11px !important;font-size:.82rem !important;}
  .st-key-sport_nav [data-testid="stButtonGroup"] button[aria-checked="true"],.st-key-sport_nav [data-testid="stButtonGroup"] button[data-selected="true"] {box-shadow:inset 0 -2px var(--bb-accent),0 5px 16px rgba(0,0,0,.12) !important;}
  .st-key-nav_pages {padding:7px 9px !important;border:1px solid rgba(164,184,208,.13) !important;border-radius:16px !important;background:rgba(10,17,29,.94) !important;box-shadow:0 10px 28px rgba(0,0,0,.18);}
  .st-key-nav_pages [data-testid="stButtonGroup"] {gap:5px !important;}
  .st-key-nav_pages [data-testid="stButtonGroup"] button {min-height:46px !important;border-radius:11px !important;font-size:.9rem !important;font-weight:800 !important;}
  .st-key-nav_pages [data-testid="stButtonGroup"] button[aria-checked="true"],.st-key-nav_pages [data-testid="stButtonGroup"] button[data-selected="true"] {background:rgba(54,227,163,.11) !important;box-shadow:inset 0 0 0 1px rgba(54,227,163,.23) !important;}
  .st-key-nav_views {margin:0 0 10px !important;}
  .st-key-nav_views [data-testid="stButtonGroup"] {display:flex !important;flex-wrap:nowrap !important;gap:6px !important;overflow-x:auto !important;padding:2px 1px 7px !important;scrollbar-width:none;}
  .st-key-nav_views [data-testid="stButtonGroup"] button {min-height:38px !important;flex:0 0 auto !important;padding:0 12px !important;border-radius:10px !important;font-size:.82rem !important;}
  .st-key-nav_views [data-testid="stButtonGroup"] button[aria-checked="true"],.st-key-nav_views [data-testid="stButtonGroup"] button[data-selected="true"] {background:rgba(54,227,163,.12) !important;border-color:rgba(54,227,163,.48) !important;color:#EFFFF8 !important;}
  .st-key-phone_jumps {margin:0 0 10px !important;}
  .st-key-phone_jumps button {min-height:40px !important;border-radius:10px !important;border:1px solid var(--line) !important;background:rgba(255,255,255,.025) !important;font-size:.82rem !important;font-weight:800 !important;}
  .block-container > div[data-testid="stVerticalBlock"] {gap:.8rem;}
  [data-testid="stSubheader"] {margin-top:.55rem !important;}
  [data-testid="stMarkdownContainer"] h2 {margin-top:.85rem !important;}
  [data-testid="stCaptionContainer"] {max-width:78ch;}
  [data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {border-radius:17px !important;padding:13px !important;}
  details.pl {border-radius:17px !important;}
  [data-testid="stExpander"] summary {min-height:44px;align-items:center;}
  [data-baseweb="select"] > div,[data-testid="stTextInput"] input,[data-testid="stNumberInput"] input,[data-testid="stDateInput"] input,[data-testid="stTextArea"] textarea {border-radius:11px !important;background:rgba(255,255,255,.035) !important;}
  @media (min-width:1100px) {
    .bb-topbar {margin-bottom:15px !important;}
    .st-key-nav_pages {max-width:720px;margin:0 auto 9px !important;}
    .st-key-nav_views [data-testid="stButtonGroup"],.st-key-sport_nav [data-testid="stButtonGroup"] {justify-content:center;}
    .st-key-nav_top {margin-bottom:8px !important;}
  }
  @media (max-width:640px) {
    .bb-topbar {gap:9px !important;margin:2px 0 9px !important;min-height:44px;}
    .bb-menu-open {min-height:40px !important;padding:0 11px !important;font-size:.88rem !important;}
    .bb-context {font-size:.58rem !important;letter-spacing:.11em;}
    .bb-where {font-size:1.18rem !important;}
    .bb-live-indicator {width:6px;height:6px;flex-basis:6px;}
    .st-key-nav_pages {padding:5px !important;border-radius:13px !important;}
    .st-key-nav_pages [data-testid="stButtonGroup"] {gap:3px !important;}
    .st-key-nav_pages [data-testid="stButtonGroup"] button {min-height:43px !important;padding:0 5px !important;font-size:.8rem !important;}
    .st-key-nav_views [data-testid="stButtonGroup"] button {min-height:40px !important;padding:0 11px !important;}
    [data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {padding:9px !important;}
  }
  @media (prefers-reduced-motion:reduce) {.bb-menu-open,.st-key-nav_pages button,.st-key-nav_views button {transition:none !important;}}

  /* ===== Aurora product refresh · December 2026 =====
     Visual-only layer: preserve Streamlit widget keys, navigation state,
     prediction logic, and the existing responsive card markup. */
  :root {
    --bb-bg: #080D17;
    --bb-surface: #101A2A;
    --bb-surface-2: #152338;
    --bb-border: rgba(151,174,207,.17);
    --bb-border-strong: rgba(151,174,207,.28);
    --bb-mint: #45E5AC;
    --bb-blue: #79A9FF;
    --bb-amber: #FFC66D;
  }
  [data-testid="stAppViewContainer"] {
    background:
      radial-gradient(54rem 28rem at 8% -12%, rgba(69,229,172,.105), transparent 68%),
      radial-gradient(42rem 26rem at 100% 8%, rgba(91,137,255,.075), transparent 70%),
      var(--bb-bg) !important;
  }
  [data-testid="stHeader"] {
    background: rgba(8,13,23,.84) !important;
    border-bottom: 1px solid rgba(151,174,207,.08);
    backdrop-filter: blur(18px);
  }
  .block-container {
    padding-top: 1.1rem !important;
    padding-bottom: max(15rem, calc(12rem + env(safe-area-inset-bottom, 0px))) !important;
  }
  /* Compact masthead and a clearer current-page title. */
  .mast {
    align-items: center !important;
    margin-bottom: 15px !important;
    padding: 8px 2px 14px !important;
    border-bottom: 1px solid var(--bb-border-strong) !important;
  }
  .mast .wm {font-size: clamp(2rem, 5vw, 2.7rem) !important; line-height: .96 !important;}
  .mast .dt {font-size: .76rem !important; letter-spacing: .045em; text-transform: uppercase;}
  .mast .dt b {font-size: 1.05rem !important; letter-spacing: .015em;}
  .bb-topbar {
    align-items: center !important;
    gap: 12px !important;
    margin: 2px 0 10px !important;
    min-height: 46px;
  }
  .bb-menu-open {
    min-height: 42px !important;
    padding: 0 15px !important;
    border-radius: 13px !important;
    background: linear-gradient(145deg,rgba(69,229,172,.13),rgba(121,169,255,.07)) !important;
    border: 1px solid rgba(69,229,172,.34) !important;
    font-size: .88rem !important;
    letter-spacing: .01em;
  }
  .bb-menu-open:hover {border-color: rgba(69,229,172,.7) !important;}
  .bb-where {
    font-size: clamp(1.45rem,3.3vw,2rem) !important;
    font-weight: 800 !important;
    letter-spacing: -.025em !important;
    line-height: 1 !important;
  }
  /* Navigation reads as three distinct levels: destination, view, league. */
  .st-key-nav_views {
    margin: 2px 0 8px !important;
    padding: 5px !important;
    border: 1px solid var(--bb-border) !important;
    border-radius: 15px !important;
    background: rgba(16,26,42,.72) !important;
  }
  .st-key-nav_views [data-testid="stButtonGroup"] > div {
    gap: 5px !important;
  }
  .st-key-nav_views [data-testid="stButtonGroup"] button {
    min-height: 40px !important;
    border-radius: 10px !important;
    border: 1px solid transparent !important;
    background: transparent !important;
    transition: background .16s ease,border-color .16s ease;
  }
  .st-key-nav_views [data-testid="stButtonGroup"] button[aria-checked="true"],
  .st-key-nav_views [data-testid="stButtonGroup"] button[data-selected="true"],
  .st-key-nav_views [data-testid="stButtonGroup"] button[kind$="Active"] {
    background: linear-gradient(120deg,rgba(69,229,172,.17),rgba(69,229,172,.07)) !important;
    border-color: rgba(69,229,172,.34) !important;
  }
  .st-key-nav_views button p {font-size: .88rem !important; font-weight: 700 !important;}
  .st-key-sport_nav {margin: 0 0 12px !important;}
  .st-key-sport_nav [data-testid="stButtonGroup"] > div {
    display: flex !important;
    flex-wrap: nowrap !important;
    gap: 7px !important;
    overflow-x: auto !important;
    overflow-y: hidden !important;
    padding: 3px 2px 7px !important;
    scrollbar-width: none !important;
    -webkit-overflow-scrolling: touch;
    mask-image: none !important;
  }
  .st-key-sport_nav [data-testid="stButtonGroup"] > div::-webkit-scrollbar {display:none;}
  .st-key-sport_nav [data-testid="stButtonGroup"] button {
    flex: 0 0 auto !important;
    min-height: 37px !important;
    border-radius: 10px !important;
    padding: 0 12px !important;
    background: rgba(255,255,255,.025) !important;
    border: 1px solid var(--bb-border) !important;
  }
  .st-key-sport_nav [data-testid="stButtonGroup"] button[aria-checked="true"],
  .st-key-sport_nav [data-testid="stButtonGroup"] button[data-selected="true"] {
    background: rgba(69,229,172,.13) !important;
    border-color: rgba(69,229,172,.5) !important;
  }
  .st-key-sport_nav button p {font-size: .82rem !important; font-weight: 700 !important;}
  /* Fixed destination bar: a calm floating dock rather than a full-width slab. */
  .st-key-nav_pages {
    left: 50% !important;
    right: auto !important;
    transform: translateX(-50%) !important;
    width: min(760px,calc(100% - 20px)) !important;
    bottom: calc(8px + max(env(safe-area-inset-bottom,0px),var(--bb-vv-bottom,0px))) !important;
    padding: 5px 9px !important;
    border: 1px solid rgba(151,174,207,.22) !important;
    border-radius: 19px !important;
    background: rgba(14,23,38,.94) !important;
    box-shadow: 0 14px 44px rgba(0,0,0,.42), inset 0 1px rgba(255,255,255,.045) !important;
    backdrop-filter: blur(22px) saturate(145%) !important;
  }
  .st-key-nav_pages button {min-height: 50px !important; border-radius: 13px !important;}
  .st-key-nav_pages button[aria-checked="true"]::before,
  .st-key-nav_pages button[data-selected]::before,
  .st-key-nav_pages button[kind$="Active"]::before {
    top: 3px !important;
    width: 20px !important;
    height: 3px !important;
    margin-left: -10px !important;
    border-radius: 5px !important;
    background: var(--bb-mint) !important;
    box-shadow: 0 0 12px rgba(69,229,172,.55) !important;
  }
  .st-key-nav_pages button p {font-size: .82rem !important; letter-spacing: .005em;}
  /* Research surfaces and prop cards: layered, restrained, and easier to scan. */
  details.pl {
    border: 1px solid var(--bb-border) !important;
    border-radius: 17px !important;
    background: linear-gradient(145deg,rgba(255,255,255,.035),transparent 46%),var(--bb-surface) !important;
    box-shadow: 0 8px 24px rgba(0,0,0,.16) !important;
    margin-bottom: 11px !important;
  }
  details.pl[open] {
    border-color: rgba(69,229,172,.4) !important;
    box-shadow: 0 12px 30px rgba(0,0,0,.22) !important;
  }
  .pl > summary {min-height: 72px !important; padding: 13px 15px !important;}
  .pn b {font-size: 1.32rem !important; letter-spacing: -.015em !important;}
  .plb {padding: 0 15px 15px !important;}
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {
    border: 1px solid var(--bb-border) !important;
    border-radius: 17px !important;
    background: linear-gradient(145deg,rgba(255,255,255,.035),transparent 48%),var(--bb-surface) !important;
    box-shadow: 0 9px 26px rgba(0,0,0,.17) !important;
    padding: 13px !important;
    margin-bottom: 13px !important;
  }
  .tk {border-radius: 14px !important;}
  .tk .tk-pick {font-size: 1.06rem; line-height: 1.25;}
  .gh {
    border-radius: 17px !important;
    border: 1px solid var(--bb-border) !important;
    background: linear-gradient(145deg,rgba(255,255,255,.035),transparent 50%),var(--bb-surface) !important;
    box-shadow: 0 10px 26px rgba(0,0,0,.15) !important;
  }
  .tiles {gap: 9px !important; background: transparent !important; border: 0 !important;}
  .tiles .tile {
    border: 1px solid var(--bb-border) !important;
    border-radius: 13px !important;
    background: linear-gradient(155deg,rgba(255,255,255,.05),rgba(255,255,255,.012)) !important;
  }
  .tiles .tv {font-variant-numeric: tabular-nums; letter-spacing: -.035em;}
  /* Filters and research controls feel like a deliberate control panel. */
  [data-testid="stSidebar"] {
    background: linear-gradient(180deg,#0D1727,#080D17) !important;
    border-right: 1px solid var(--bb-border) !important;
  }
  [data-testid="stSidebar"] [data-testid="stHeading"] h2 {font-size: 1.45rem !important;}
  [data-testid="stSidebar"] [data-testid="stExpander"],
  [data-testid="stSidebar"] [data-testid="stVerticalBlockBorderWrapper"] {
    border-color: var(--bb-border) !important;
    border-radius: 13px !important;
  }
  [data-testid="stSidebar"] [data-testid="stSlider"],
  [data-testid="stSidebar"] [data-testid="stMultiSelect"],
  [data-testid="stSidebar"] [data-testid="stSelectbox"] {margin-bottom: 5px;}
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"] {color: #A9B7CB !important;}
  .stTextInput input, .stNumberInput input, .stTextArea textarea,
  [data-baseweb="select"] > div {
    border-radius: 11px !important;
    background: rgba(7,13,23,.58) !important;
    border-color: var(--bb-border-strong) !important;
  }
  [data-testid="stSlider"] [role="slider"] {box-shadow: 0 0 0 4px rgba(69,229,172,.12);}
  [data-testid="stExpander"] {
    border: 1px solid var(--bb-border) !important;
    border-radius: 14px !important;
    background: rgba(255,255,255,.018) !important;
  }
  [data-testid="stMetric"] {
    border: 1px solid var(--bb-border) !important;
    border-radius: 14px !important;
    background: linear-gradient(150deg,rgba(255,255,255,.05),rgba(255,255,255,.012)) !important;
    padding: 12px 14px !important;
  }
  [data-testid="stMetricValue"] {font-variant-numeric: tabular-nums; letter-spacing: -.04em;}
  [data-testid="stDataFrame"],[data-testid="stTable"] {
    border: 1px solid var(--bb-border) !important;
    border-radius: 13px !important;
    overflow: hidden !important;
  }
  /* Hover is deliberately subtle and disabled for touch/reduced-motion users. */
  @media (hover:hover) and (pointer:fine) and (prefers-reduced-motion:no-preference) {
    details.pl, div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {
      transition: border-color .16s ease,box-shadow .16s ease,transform .16s ease;
    }
    details.pl:hover, div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk):hover {
      transform: translateY(-1px);
      border-color: rgba(121,169,255,.32) !important;
    }
  }
  @media (min-width:1100px) {
    .block-container {max-width: 1320px !important; padding-left: 2.25rem !important; padding-right: 2.25rem !important;}
    .st-key-nav_pages {width: min(820px,calc(100% - 36px)) !important;}
  }
  @media (max-width:639.98px) {
    .block-container {padding-top: .8rem !important; padding-left: .68rem !important; padding-right: .68rem !important;
      padding-bottom: calc(16rem + env(safe-area-inset-bottom,0px)) !important;}
    .mast {margin-bottom: 11px !important; padding-bottom: 11px !important;}
    .mast .wm {font-size: 1.92rem !important;}
    .mast .dt {font-size: .65rem !important;}
    .mast .dt b {font-size: .95rem !important;}
    .bb-topbar {gap: 9px !important; margin-bottom: 8px !important;}
    .bb-menu-open {min-height: 40px !important; padding: 0 12px !important; font-size: .82rem !important;}
    .bb-where {font-size: 1.38rem !important;}
    .st-key-nav_views {padding: 4px !important; margin-bottom: 6px !important;}
    .st-key-nav_views [data-testid="stButtonGroup"] > div {overflow-x:auto !important; flex-wrap:nowrap !important;}
    .st-key-nav_views [data-testid="stButtonGroup"] button {flex:0 0 auto !important; min-height:38px !important; padding:0 10px !important;}
    .st-key-nav_views button p {font-size:.8rem !important; white-space:nowrap !important;}
    .st-key-nav_pages {width:calc(100% - 14px) !important; bottom:calc(5px + max(env(safe-area-inset-bottom,0px),var(--bb-vv-bottom,0px))) !important;
      padding:4px !important; border-radius:16px !important;}
    .st-key-nav_pages button {min-height:47px !important; padding:0 2px !important;}
    .st-key-nav_pages button p {font-size:.72rem !important;}
    .st-key-sport_nav [data-testid="stButtonGroup"] button {min-height:35px !important; padding:0 10px !important;}
    .st-key-sport_nav button p {font-size:.76rem !important;}
    .pl > summary {min-height:68px !important; padding:11px 10px !important;}
    .pn b {font-size:1.13rem !important;}
    .plb {padding:0 10px 12px !important;}
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {padding:9px !important; border-radius:15px !important;}
    .tiles {gap:5px !important;}
    .tiles .tile {padding:8px 3px !important; border-radius:11px !important;}
    .tiles .tv {font-size:1.2rem !important;}
    .tiles .tl {font-size:.6rem !important;}
    [data-testid="stMetric"] {padding:9px 10px !important;}
  }
  @media (prefers-reduced-motion:reduce) {
    .st-key-nav_views button,details.pl,div[data-testid="stVerticalBlockBorderWrapper"]:has(.tk) {transition:none !important;}
  }


/* Tonight verdict filters: grouped, compact and thumb-friendly. */
  .st-key-slate_controls {
    margin:8px 0 10px; padding:10px 12px;
    border:1px solid var(--bb-border); border-radius:15px;
    background:linear-gradient(145deg,rgba(18,31,51,.86),rgba(9,17,30,.84));
  }
  .st-key-slate_controls [data-testid="stSelectbox"] > div > div {
    min-height:42px; border-radius:10px !important;
    background:rgba(4,10,18,.58) !important;
    border-color:var(--bb-border-strong) !important;
  }
  .st-key-slate_controls [data-testid="stButtonGroup"] button {
    min-height:40px !important; border-radius:10px !important;
    padding-left:8px !important; padding-right:8px !important;
    font-size:.8rem !important;
  }
  .slate-resultbar {
    display:flex; align-items:center; justify-content:space-between; gap:9px;
    flex-wrap:wrap; margin:0 1px 11px; padding:8px 11px;
    border:1px solid var(--bb-border); border-radius:11px;
    background:rgba(255,255,255,.025); color:var(--fog); font-size:.76rem;
    font-variant-numeric:tabular-nums;
  }
  .slate-resultbar b {color:var(--chalk); font-size:.9rem;}
  .slate-resultbar i {font-style:normal; font-weight:800; margin-left:4px;}
  .slate-resultbar i.play {color:var(--hit);}
  .slate-resultbar i.high {color:var(--gold);}
  @media (max-width:639.98px) {
    .st-key-slate_controls {padding:8px; border-radius:13px;}
    .st-key-slate_controls [data-testid="stButtonGroup"] {gap:3px !important;}
    .st-key-slate_controls [data-testid="stButtonGroup"] button {
      min-width:0 !important; padding-left:4px !important; padding-right:4px !important;
      font-size:.74rem !important;
    }
    .slate-resultbar {font-size:.7rem; padding:7px 9px;}
  }

/* Slate pulse: group the live board counts into one scannable summary. */
  .bb-board-pulse {
    margin: 7px 0 18px; padding: 12px 14px 10px;
    border: 1px solid rgba(148,178,224,.18); border-radius: 16px;
    background: linear-gradient(120deg,rgba(16,232,160,.055),rgba(20,32,56,.72) 42%,rgba(12,20,37,.8));
    box-shadow: inset 0 1px 0 rgba(255,255,255,.035);
  }
  .bb-pulse-head {display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:6px;}
  .bb-pulse-head > div {display:flex;align-items:baseline;gap:9px;min-width:0;}
  .bb-pulse-head span {font:800 .62rem/1 var(--body);letter-spacing:.16em;color:var(--hit);}
  .bb-pulse-head b {font:800 1.08rem/1 var(--display);color:var(--chalk);}
  .bb-pulse-head small {font:500 .7rem/1.2 var(--body);color:var(--fog);text-align:right;}
  .bb-board-pulse .status-strip {
    border:0;background:transparent;padding:5px 0 1px;margin:0;
    gap:7px 15px;font-size:.84rem;
  }
  .bb-board-pulse .status-strip > span {
    display:inline-flex;align-items:center;gap:4px;
    padding:5px 9px;border:1px solid rgba(148,178,224,.13);
    border-radius:999px;background:rgba(255,255,255,.025);
  }
  .bb-board-pulse .status-strip > span:first-child {
    border-color:rgba(16,232,160,.25);background:rgba(16,232,160,.07);
  }
  .bb-board-pulse .status-strip > span:nth-child(2) {
    border-color:rgba(255,177,48,.2);background:rgba(255,177,48,.055);
  }
  @media (max-width:639.98px) {
    .bb-board-pulse {padding:10px 11px 8px;margin:5px 0 15px;}
    .bb-pulse-head b {font-size:1rem;}
    .bb-pulse-head small {font-size:.62rem;}
    .bb-board-pulse .status-strip {gap:6px;font-size:.76rem;}
    .bb-board-pulse .status-strip > span {padding:5px 7px;}
  }

  /* Live Center status switcher: match the Tonight filter surface and keep
     each status easy to hit without letting long labels wrap on phones. */
  [class*="st-key-live_status_"] {
    margin: 8px 0 12px !important;
    padding: 8px 10px !important;
    border: 1px solid var(--bb-border) !important;
    border-radius: 14px !important;
    background: linear-gradient(145deg,rgba(18,31,51,.82),rgba(9,17,30,.8)) !important;
  }
  [class*="st-key-live_status_"] [data-testid="stButtonGroup"] > div {
    display:flex !important;
    flex-wrap:nowrap !important;
    gap:5px !important;
  }
  [class*="st-key-live_status_"] [data-testid="stButtonGroup"] button {
    min-height:40px !important;
    min-width:0 !important;
    border-radius:10px !important;
    padding:0 9px !important;
    white-space:nowrap !important;
    font-size:.8rem !important;
  }
  @media (max-width:639.98px) {
    [class*="st-key-live_status_"] {padding:7px !important;}
    [class*="st-key-live_status_"] [data-testid="stButtonGroup"] {overflow-x:auto !important;}
    [class*="st-key-live_status_"] [data-testid="stButtonGroup"] button {
      flex:0 0 auto !important;
      min-height:38px !important;
      padding:0 7px !important;
      font-size:.74rem !important;
    }
  }

  /* Pull meter: how far along a board download is (pull_progress.html). */
  .bb-pull {padding:12px 14px;border:1px solid var(--bb-border-strong);border-radius:14px;
    background:var(--bb-surface);box-shadow:0 10px 24px rgba(0,0,0,.4);font-variant-numeric:tabular-nums;}
  .bb-pull-top {display:flex;align-items:baseline;justify-content:space-between;gap:12px;}
  .bb-pull-title {font-weight:700;font-size:.95rem;}
  .bb-pull-pct {font-weight:800;font-size:1.35rem;line-height:1;color:var(--bb-mint);}
  .bb-pull-bar {height:10px;margin:9px 0 8px;border-radius:6px;overflow:hidden;background:rgba(151,174,207,.18);}
  .bb-pull-bar i {display:block;height:100%;border-radius:6px;background:var(--bb-mint);transition:width .6s ease-out;}
  .bb-pull-sum {font-size:.84rem;}
  .bb-pull-rows {padding:0 14px 4px;}
  .bb-pull-rows .bb-pull-row:first-child {border-top:0;}
  /* On Streamlit's wrapper: the keyed box fills it exactly, so it has no room to stick in. */
  [data-testid="stLayoutWrapper"]:has(> .st-key-bg_refresh .bb-pull) {position:sticky !important;top:6px;z-index:90;}
  [data-testid="stLayoutWrapper"]:has(> .st-key-pull_auto .bb-pull) {position:sticky !important;top:6px;z-index:90;}
  .st-key-pull_auto:not(:has(.bb-pull)) {display:none;}
  .bb-pull-row {display:flex;justify-content:space-between;gap:12px;padding:5px 0;font-size:.8rem;
    border-top:1px solid var(--bb-border);}
  .bb-pull-game {font-weight:600;white-space:nowrap;}
  .bb-pull-step {text-align:right;opacity:.8;}
  .bb-pull-wait,.bb-pull-note {opacity:.7;}
  .bb-pull-note {font-size:.76rem;padding-top:4px;}
  @media (prefers-reduced-motion:reduce) {.bb-pull-bar i {transition:none;}}

</style>
"""
