"""Fixed page text for app.py: small browser scripts, the live-score styles and the explainers.

Moved out of app.py, which imports every name back.
"""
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

_PM_SCROLL_JS = """<script>
(function () {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  const win = doc.defaultView || window;
  function toTop() {
    const seen = new Set();
    ["[data-testid='stMain']", "[data-testid='stAppViewContainer']", "section.main", ".main"].forEach(function (sel) {
      doc.querySelectorAll(sel).forEach(function (el) { seen.add(el); });
    });
    doc.querySelectorAll("section, div").forEach(function (el) {
      if (el.clientHeight > 280 && el.scrollHeight > el.clientHeight + 80) seen.add(el);
    });
    seen.forEach(function (el) { el.scrollTop = 0; });
    if (doc.scrollingElement) doc.scrollingElement.scrollTop = 0;
    try { win.scrollTo(0, 0); } catch (e) {}
  }
  toTop();
  let n = 0;
  const timer = win.setInterval(function () {
    toTop();
    if (++n > 16) win.clearInterval(timer);
  }, 50);
})();
</script>"""

_PM_NARROW_JS = """<script>
(function () {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  const win = doc.defaultView || window;
  if (win.__pmNarrowWatch) return;
  win.__pmNarrowWatch = true;
  const BREAK = 800;
  function sync() {
    const marker = doc.querySelector(".pm-narrow-flag");
    if (!marker) return;
    const want = win.innerWidth < BREAK ? "1" : "0";
    if (marker.getAttribute("data-narrow") === want) return;
    const key = want === "1" ? "pm_narrow_yes" : "pm_narrow_no";
    const btn = doc.querySelector(".st-key-" + key + " button");
    if (!btn || btn.dataset.pmSent === want) return;
    btn.dataset.pmSent = want;
    btn.click();
  }
  sync();
  win.addEventListener("resize", function () {
    win.clearTimeout(win.__pmNarrowTimer);
    win.__pmNarrowTimer = win.setTimeout(sync, 180);
  });
  const obs = new win.MutationObserver(sync);
  obs.observe(doc.body, {childList: true, subtree: true});
  win.setTimeout(function () { obs.disconnect(); }, 4000);
})();
</script>"""

# One section at a time. st.tabs runs the code of all 9 tabs on every tap, even the hidden ones,
# so each tap re-drew the whole app; a picker runs only the section that's open.
_CENTER_PILLS_JS = """<script>
(function () {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  const win = doc.defaultView || window;
  if (win.__bbPillCenter) { win.__bbPillCenter(); return; }
  function scroller(el) {
    for (let p = el.parentElement; p && p !== doc.body; p = p.parentElement) {
      const ox = win.getComputedStyle(p).overflowX;
      if ((ox === "auto" || ox === "scroll") && p.scrollWidth > p.clientWidth + 2) return p;
    }
    return null;
  }
  // Center a row only when its picked pill changes, so a swipe isn't undone.
  const seen = new WeakMap();
  function center() {
    doc.querySelectorAll('[data-testid="stButtonGroup"] button[aria-checked="true"]').forEach(function (b) {
      const sc = scroller(b);
      if (!sc) return;
      const label = b.textContent;
      if (seen.get(sc) === label) return;
      seen.set(sc, label);
      const bl = b.getBoundingClientRect(), sl = sc.getBoundingClientRect();
      if (bl.left >= sl.left && bl.right <= sl.right) return;  // already in view
      sc.scrollLeft += (bl.left - sl.left) - (sl.width - bl.width) / 2;
    });
  }
  win.__bbPillCenter = center;
  let queued = false;
  new win.MutationObserver(function () {
    if (queued) return;
    queued = true;
    win.requestAnimationFrame(function () { queued = false; center(); });
  }).observe(doc.body, {subtree: true, childList: true, attributes: true, attributeFilter: ["aria-checked"]});
  center();
})();
</script>"""

# Phones that draw the page edge to edge (Android Chrome since Android 15,
# iPhone home-screen apps) put their own navigation bar over anything fixed
# to the bottom, and report its height through env(safe-area-inset-bottom)
# only when the page opts in with viewport-fit=cover. Streamlit's page does
# not, so the tab bar sat under the phone's bar. Installs once per page.
_VIEWPORT_JS = """<script>
(function () {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  const win = doc.defaultView || window;
  if (win.__bbViewport) return;
  win.__bbViewport = true;
  let m = doc.querySelector('meta[name="viewport"]');
  if (!m) {
    m = doc.createElement("meta");
    m.name = "viewport";
    m.content = "width=device-width, initial-scale=1";
    doc.head.appendChild(m);
  }
  if (!/viewport-fit/.test(m.content)) m.content = m.content + ", viewport-fit=cover";
  // Android 3-button nav often reports no safe-area inset and paints over
  // the fixed tab bar. The leftover overlap becomes --bb-vv-bottom.
  function inset() {
    const vv = win.visualViewport;
    if (!vv) return 0;
    return Math.max(0, Math.round(win.innerHeight - vv.offsetTop - vv.height));
  }
  function apply() {
    doc.documentElement.style.setProperty("--bb-vv-bottom", inset() + "px");
  }
  apply();
  if (win.visualViewport) {
    win.visualViewport.addEventListener("resize", apply);
    win.visualViewport.addEventListener("scroll", apply);
  }
  win.addEventListener("resize", apply);
})();
</script>"""

# Menu button opens the side menu; picking a section on a phone closes it
# again so the section shows. Installs once per page.
_SIDE_MENU_JS = """<script>
(function () {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  const win = doc.defaultView || window;
  if (win.__bbSideMenu) return;
  win.__bbSideMenu = true;
  function open() {
    const b = doc.querySelector('[data-testid="stExpandSidebarButton"]');
    if (b) b.click();
  }
  function close() {
    const b = doc.querySelector('[data-testid="stSidebarCollapseButton"] button')
           || doc.querySelector('[data-testid="stSidebarCollapseButton"]');
    if (b) b.click();
  }
  doc.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest(".bb-menu-open")) { open(); return; }
    const row = e.target.closest && e.target.closest('.st-key-side_menu [data-testid="stRadioOption"]');
    if (row && win.innerWidth <= 768) win.setTimeout(close, 250);
  }, true);
})();
</script>"""

_LIVE_CSS = """<style>
.bb-live{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,260px),1fr));gap:10px;margin:4px 0 10px}
.bb-lg{background:#151920;border:1px solid #262C37;border-radius:18px;padding:14px 16px}
.bb-lg.in{border-color:rgba(255,75,62,.5)}
.bb-lt{display:flex;align-items:center;gap:10px;padding:3px 0}
.bb-lt img{width:28px;height:28px;object-fit:contain}
.bb-lt .a{font-weight:600;color:#F3F5F8}.bb-lt .r{color:#8B94A5;font-size:12px}
.bb-lt b{margin-left:auto;font-family:'Barlow Condensed',sans-serif;font-size:24px;font-weight:700;color:#F3F5F8;font-variant-numeric:tabular-nums}
.bb-lt.lose{opacity:.5}
.bb-ls{font-size:12px;color:#8B94A5;margin-top:8px;padding-top:9px;border-top:1px solid #262C37;display:flex;justify-content:space-between;gap:6px}
.bb-ls .live{color:#FF4B3E;font-weight:600}
.bb-sit{font-size:12px;color:#F5B53D;margin-top:2px}
.bb-hero{background:#151920;border:1px solid #262C37;border-radius:22px;padding:16px 18px 14px;margin:6px 0 10px}
.bb-hero.in{border-color:rgba(255,75,62,.45)}
.bb-pill{display:inline-flex;align-items:center;gap:7px;font-family:'Barlow Condensed',sans-serif;font-weight:600;font-size:15px;
 letter-spacing:.04em;text-transform:uppercase;color:#8B94A5}
.bb-pill.in{color:#FF4B3E}.bb-pill.in::before{content:"";width:8px;height:8px;border-radius:50%;background:#FF4B3E}
.bb-teams{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:8px;margin-top:12px}
.bb-side{display:flex;flex-direction:column;gap:4px;align-items:flex-start;min-width:0}.bb-side.r{align-items:flex-end;text-align:right}
.bb-side img{width:44px;height:44px;object-fit:contain}
.bb-side .n{font-weight:600;font-size:15px;color:#F3F5F8}.bb-side .rec{font-size:12px;color:#8B94A5}
.bb-sc{font-family:'Barlow Condensed',sans-serif;font-weight:700;font-size:52px;line-height:1;color:#F3F5F8;
 font-variant-numeric:tabular-nums;white-space:nowrap}
.bb-sc .lo{color:#8B94A5}.bb-sc .d{color:#8B94A5;font-size:30px;margin:0 6px;vertical-align:middle}
.bb-ln{width:100%;border-collapse:collapse;margin-top:14px;font-variant-numeric:tabular-nums}
.bb-ln td,.bb-ln th{padding:4px 0;text-align:right;font-size:14px;color:#F3F5F8;font-weight:600;border:0}
.bb-ln th{font-size:12px;color:#8B94A5;font-weight:500}.bb-ln td:first-child,.bb-ln th:first-child{text-align:left;width:22%}
.bb-ln tr:first-child th{border-top:1px solid #262C37;padding-top:10px}.bb-ln .w{color:#D2FF3C}
.bb-sit2{margin-top:8px;font-size:13px;color:#F5B53D}
.bb-proj{display:grid;grid-template-columns:auto auto minmax(0,1fr);gap:6px 18px;align-items:center;background:#151920;border:1px solid #262C37;border-radius:18px;padding:12px 16px;margin:0 0 10px;color:#F4F8FF}
.bb-proj b{display:block;font-size:22px;line-height:1.15;font-variant-numeric:tabular-nums}.bb-proj small{font-size:12px;color:#9BAAC2}
.bb-proj p{margin:0;font-size:13px;line-height:1.4;color:#C5D2E6}
@media (max-width:640px){.bb-proj p{grid-column:1/-1}}
.bb-tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:4px 0 6px}
.bb-tile{background:#151920;border-radius:14px;padding:10px 4px;text-align:center}
.bb-tile b{display:block;font-family:'Barlow Condensed',sans-serif;font-size:26px;font-weight:700;line-height:1.05}
.bb-tile span{font-size:12px;color:#8B94A5}
.bb-tile.hit b{color:#2FD17C}.bb-tile.on b{color:#4D8DFF}.bb-tile.off b{color:#F5B53D}.bb-tile.dead b{color:#FF5C61}
.bb-pr{background:#151920;border-radius:16px;padding:14px 16px;margin:0 0 10px;display:grid;
 grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;align-items:center}
.bb-pr .p{font-weight:600;font-size:15px;color:#F3F5F8;display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.bb-pr .p small{font-weight:700;font-size:10px;letter-spacing:.04em;padding:3px 7px;border-radius:6px;
 background:rgba(210,255,60,.14);color:#D2FF3C}
.bb-pr .p small.me{background:rgba(77,141,255,.18);color:#8FB6FF}
.bb-pr .m{font-size:12px;color:#8B94A5;grid-column:1}
.bb-pr .n{grid-row:1/3;grid-column:2;text-align:right;font-family:'Barlow Condensed',sans-serif;font-size:26px;font-weight:700;
 color:#F3F5F8;line-height:1;font-variant-numeric:tabular-nums}
.bb-pr .n span{display:block;font-family:'DM Sans',sans-serif;font-size:12px;font-weight:500;color:#8B94A5;margin-top:3px}
.bb-pr .bar{grid-column:1/3;height:6px;border-radius:3px;background:#1E232C;overflow:hidden;margin-top:8px}
.bb-pr .bar i{display:block;height:100%;border-radius:3px;background:#8B94A5}
.bb-pr .f{grid-column:1/3;display:flex;justify-content:space-between;gap:10px;margin-top:4px;font-size:12px}
.bb-pr .f .s{font-weight:600;color:#8B94A5}.bb-pr .f .x{color:#8B94A5;text-align:right}
.t-hit .bar i{background:#2FD17C}.t-hit .f .s{color:#2FD17C}
.t-on .bar i{background:#4D8DFF}.t-on .f .s{color:#4D8DFF}
.t-off .bar i{background:#F5B53D}.t-off .f .s{color:#F5B53D}
.t-dead{opacity:.6}.t-dead .bar i{background:#FF5C61}.t-dead .f .s{color:#FF5C61}
.bb-gh{display:flex;align-items:center;gap:8px;margin:14px 0 8px;font-family:'Barlow Condensed',sans-serif;font-weight:600;
 font-size:15px;letter-spacing:.04em;text-transform:uppercase;color:#8B94A5}
.bb-gh.in{color:#F3F5F8}.bb-gh.in::before{content:"";width:8px;height:8px;border-radius:50%;background:#FF4B3E}
.bb-sum{background:#151920;border-radius:20px;padding:16px 18px;margin:4px 0 6px}
.bb-sum .top{display:flex;justify-content:space-between;align-items:flex-end;gap:10px}
.bb-sum .lab{font-family:'Barlow Condensed',sans-serif;font-weight:600;font-size:15px;letter-spacing:.04em;color:#8B94A5}
.bb-sum .cnt{font-weight:600;color:#F3F5F8}
.bb-sum .rec{font-family:'Barlow Condensed',sans-serif;font-weight:700;font-size:44px;line-height:1;color:#F3F5F8;text-align:right}
.bb-sum .rec span{display:block;font-family:'DM Sans',sans-serif;font-size:12px;font-weight:500;color:#8B94A5}
.bb-split{display:flex;gap:3px;height:8px;margin:14px 0 10px}.bb-split i{border-radius:4px}
.bb-leg{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:#8B94A5}
.bb-leg span::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:5px;background:var(--c)}
</style>"""
