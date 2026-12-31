const $ = (id) => document.getElementById(id);
const slipNames = new Set(JSON.parse(localStorage.getItem("bb_slip") || "[]"));
const PAGE_SIZE = 30;

function saveSlip() {
  localStorage.setItem("bb_slip", JSON.stringify([...slipNames]));
}

function show(view) {
  document.querySelectorAll(".view").forEach((el) => el.classList.toggle("on", el.id === "view-" + view));
  document.querySelectorAll(".tabs button").forEach((btn) => btn.classList.toggle("on", btn.dataset.view === view));
  if (view === "explore") loadExplore();
  if (view === "live") loadLive();
  else stopLive();
  if (view === "slip") { $("status-line").textContent = "Parlay slip"; buildSlip(); }
  if (view === "tracker") loadTracker();
  if (view === "tools") { $("status-line").textContent = "Promo tools and line movement"; loadMoves(); }
}

function fmtSavedAt(iso) {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function setOfflineBanner(savedAt) {
  const el = $("offline-banner");
  if (!el) return;
  if (!savedAt) {
    el.hidden = true;
    el.textContent = "";
    return;
  }
  const hhmm = fmtSavedAt(savedAt);
  el.hidden = false;
  el.textContent = hhmm ? `Offline — showing saved board from ${hhmm}` : "Offline — showing saved board";
}

async function getJSON(url, opts) {
  const resp = await fetch(url, opts);
  if (resp.status === 401) location.replace("/"); // signed out: the server shows the passcode page there
  const savedAt = resp.headers.get("X-Saved-At");
  if (savedAt && (resp.headers.get("X-Offline-Cache") || !navigator.onLine)) {
    setOfflineBanner(savedAt);
  } else if (navigator.onLine) {
    setOfflineBanner("");
  }
  if (!resp.ok) throw new Error("request failed");
  const data = await resp.json();
  if (data && data.offline && savedAt) data._saved_at = savedAt;
  if (savedAt) data._saved_at = savedAt;
  return data;
}

function fmtOdds(n) {
  if (n === null || n === undefined || n === "") return "—";
  const v = Number(n);
  if (!Number.isFinite(v)) return "—";
  return v > 0 ? "+" + Math.round(v) : String(Math.round(v));
}

function fmtRowPrice(row) {
  const k = row && row.kalshi;
  if (k && typeof k === "object") {
    let cents = k.ask_cents;
    if (cents === null || cents === undefined || cents === "") {
      const ask = Number(k.ask);
      if (Number.isFinite(ask) && ask > 0 && ask < 1) cents = Math.round(ask * 100);
    }
    cents = Number(cents);
    if (Number.isFinite(cents) && cents > 0 && cents < 100) {
      const side = k.action ? String(k.action).toUpperCase() + " " : "";
      return side + Math.round(cents) + "¢ Kalshi";
    }
  }
  return fmtOdds(row && row.price) + (row && row.book ? " " + row.book : "");
}

function filterExplore(rows, sport, minBetScore, discrepancy, sort, query) {
  const q = String(query || "").trim().toLowerCase();
  const want = String(sport || "").trim().toUpperCase();
  const minScore = minBetScore === "" || minBetScore == null ? null : Number(minBetScore);
  const out = [];
  for (const row of rows || []) {
    if (want && want !== "ALL" && String(row.sport || "").toUpperCase() !== want) continue;
    if (minScore != null && Number.isFinite(minScore) && (row.bet_score == null || Number(row.bet_score) < minScore)) continue;
    if (discrepancy && !row.discrepancy) continue;
    const blob = [row.player, row.market, row.game, row.sport].map((v) => String(v || "")).join(" ").toLowerCase();
    if (q && !blob.includes(q)) continue;
    out.push(row);
  }
  const key = String(sort || "bet_score");
  if (key === "player") {
    out.sort((a, b) => String(a.player || "").toLowerCase().localeCompare(String(b.player || "").toLowerCase()));
  } else if (key === "ev") {
    out.sort((a, b) => (a.ev == null) - (b.ev == null) || (Number(b.ev) || 0) - (Number(a.ev) || 0));
  } else if (key === "hit_rate") {
    out.sort((a, b) => (a.hit_rate == null) - (b.hit_rate == null) || (Number(b.hit_rate) || 0) - (Number(a.hit_rate) || 0));
  } else {
    out.sort((a, b) => (a.bet_score == null) - (b.bet_score == null) || (Number(b.bet_score) || 0) - (Number(a.bet_score) || 0));
  }
  return out;
}

let boardCache = { sport: null, data: null };
let exploreShown = PAGE_SIZE;
let exploreSeq = 0;

function currentFilters() {
  return {
    sport: $("ex-sport").value,
    sort: $("ex-sort").value,
    discrepancy: $("ex-gap").checked,
    q: $("ex-q").value || "",
    min_bet_score: $("ex-score").value,
  };
}

function renderExploreRows(rows, sample) {
  const slice = rows.slice(0, exploreShown);
  $("explore-list").innerHTML = slice.map((row) => `
      <article class="prop">
        <div>
          <b>${row.player || "Prop"}</b>
          <div class="muted">${row.sport} · ${row.market} · ${row.side} ${row.point ?? ""} · ${row.game || ""}</div>
          <div>${fmtRowPrice(row)} · EV ${row.ev ?? "—"}% ${row.gap_label ? "· " + row.gap_label : ""}</div>
        </div>
        <div>
          <div class="score">${row.bet_score ?? "—"}</div>
          <button data-add="${row.player}">+</button>
        </div>
      </article>`).join("") || `<div class="card muted">No props match these filters.</div>`;
  $("explore-list").querySelectorAll("button[data-add]").forEach((btn) => {
    btn.onclick = () => { slipNames.add(btn.dataset.add); saveSlip(); };
  });
  const more = $("explore-more");
  if (more) {
    more.hidden = rows.length <= exploreShown;
    more.textContent = `Show more (${Math.min(PAGE_SIZE, rows.length - exploreShown)} of ${rows.length - exploreShown} left)`;
  }
  $("status-line").textContent = (sample ? "Sample board · " : "Saved boards · ") + rows.length + " props";
}

function applyExploreFilters() {
  const data = boardCache.data;
  if (!data) return;
  const f = currentFilters();
  const rows = filterExplore(data.rows || [], f.sport, f.min_bet_score, f.discrepancy, f.sort, f.q);
  renderExploreRows(rows, data.sample);
}

async function loadExplore(force) {
  const seq = ++exploreSeq;
  const sport = $("ex-sport").value || "All";
  $("status-line").textContent = "Loading board…";
  try {
    if (force || !boardCache.data || boardCache.sport !== sport) {
      const data = await getJSON("/api/board?sport=" + encodeURIComponent(sport));
      if (seq !== exploreSeq) return;
      boardCache = { sport, data };
      exploreShown = PAGE_SIZE;
      try {
        localStorage.setItem("bb_board", JSON.stringify({ saved_at: data.updated_at || new Date().toISOString(), payload: data }));
        if (window.BBA && typeof window.BBA.saveSnapshot === "function") {
          window.BBA.saveSnapshot(JSON.stringify({ saved_at: data.updated_at, n: data.n, sample: data.sample }));
        }
      } catch (e) {}
      if (data._saved_at && (!navigator.onLine || data.offline)) setOfflineBanner(data._saved_at);
    }
    if (seq !== exploreSeq) return;
    applyExploreFilters();
  } catch (err) {
    try {
      const saved = JSON.parse(localStorage.getItem("bb_board") || "null");
      if (saved && saved.payload) {
        boardCache = { sport, data: saved.payload };
        setOfflineBanner(saved.saved_at);
        applyExploreFilters();
        return;
      }
    } catch (e) {}
    $("explore-list").innerHTML = `<div class="card muted">Board unavailable.</div>`;
  }
}

function renderLive(data) {
  $("live-source").textContent = data.sample ? "Sample" : (data.source || "Live");
  $("status-line").textContent = data.note || (data.sample ? "Sample live board" : "Live ESPN feed");
  $("live-list").innerHTML = (data.games || []).map((game) => {
    const kalshi = game.kalshi ? `Kalshi home ${Math.round((game.kalshi.home || 0) * 100)}¢` : "Kalshi price unavailable";
    const plays = (game.plays || []).slice().reverse().map((p) => `
      <div class="ticker ${p.on_slip ? "slip" : ""}">
        <b>${p.player || p.team || "Play"}</b> ${p.on_slip ? "· on your slip" : ""}
        <div class="muted">${p.text || ""} · +${p.points ?? "?"} · ${p.clock || ""} · ${p.score || ""}</div>
      </div>`).join("") || `<div class="muted">No scoring plays yet.</div>`;
    const props = (game.props || []).map((pr) => {
      const pct = pr.progress && pr.progress.pct != null ? pr.progress.pct : 0;
      return `<div>
        <div>${pr.player} ${pr.market} ${pr.side} ${pr.line ?? ""} · ${pr.now ?? "—"}</div>
        <div class="bar"><span style="width:${Math.max(0, Math.min(100, pct))}%"></span></div>
      </div>`;
    }).join("");
    return `<article class="game">
      <div class="muted">${game.sport} · ${game.detail || game.state}</div>
      <h2>${(game.away && game.away.abbr) || "AWAY"} ${game.away && game.away.score || ""}
          @ ${(game.home && game.home.abbr) || "HOME"} ${game.home && game.home.score || ""}</h2>
      <div class="gold">${kalshi}</div>
      ${plays}${props}
    </article>`;
  }).join("") || `<div class="card muted">${data.note || "No live games."}</div>`;
}

let liveTimer = null;
let liveSource = null;
let liveWanted = false;

function stopLive() {
  liveWanted = false;
  if (liveSource) { liveSource.close(); liveSource = null; }
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
}

async function pollLive() {
  if (document.hidden || !liveWanted) return;
  const sport = $("live-sport").value;
  const slip = [...slipNames].join(",");
  try { renderLive(await getJSON(`/api/live?sport=${sport}&slip=${encodeURIComponent(slip)}`)); } catch (e) {}
}

async function loadLive() {
  liveWanted = true;
  if (document.hidden) return;
  const sport = $("live-sport").value;
  const slip = [...slipNames].join(",");
  if (liveSource) { liveSource.close(); liveSource = null; }
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
  try {
    liveSource = new EventSource(`/api/live/stream?sport=${encodeURIComponent(sport)}&slip=${encodeURIComponent(slip)}`);
    liveSource.onmessage = (ev) => {
      if (document.hidden || !liveWanted) return;
      try { renderLive(JSON.parse(ev.data)); } catch (e) {}
    };
    liveSource.onerror = () => {
      if (liveSource) liveSource.close();
      liveSource = null;
      if (document.hidden || !liveWanted) return;
      pollLive();
      liveTimer = setInterval(pollLive, 11000);
    };
  } catch (err) {
    renderLive({ games: [], note: "Live feed unavailable." });
  }
}

document.addEventListener("visibilitychange", () => {
  const liveOn = $("view-live") && $("view-live").classList.contains("on");
  if (document.hidden) {
    if (liveSource) { liveSource.close(); liveSource = null; }
    if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
    return;
  }
  if (liveOn) loadLive();
});

async function buildSlip() {
  const n = $("slip-n").value;
  const mode = $("slip-mode").value;
  const stake = $("slip-stake").value || 10;
  try {
    const data = await getJSON(`/api/parlay?n=${n}&mode=${encodeURIComponent(mode)}&stake=${stake}`);
    (data.legs || []).forEach((leg) => { if (leg.player) slipNames.add(leg.player); });
    saveSlip();
    const pay = data.payout || {};
    $("slip-payout").textContent = pay.ok
      ? `Stake $${stake} · ${pay.american} · break-even ${pay.breakeven.toFixed(1)}% · payout $${pay.payout.toFixed(2)}`
      : (pay.reason || "Payout unavailable");
    $("slip-legs").innerHTML = (data.legs || []).map((leg) => `
      <article class="prop"><div><b>${leg.player}</b><div class="muted">${leg.market} ${leg.side} ${leg.point ?? ""} · BetScore ${leg.bet_score ?? "—"}</div></div><div>${fmtOdds(leg.price)}</div></article>`
    ).join("");
    const combo = data.combo || {};
    $("slip-combo").textContent = combo.message || combo.mode || "";
  } catch (err) {
    $("slip-payout").textContent = "Parlay builder unavailable.";
  }
}

function table(title, rows) {
  const body = (rows || []).map((r) => `<tr><td>${r.name}</td><td>${r.record}</td><td>${r.win_pct == null ? "—" : (r.win_pct * 100).toFixed(1) + "%"}</td><td>${r.roi == null ? "—" : (r.roi * 100).toFixed(1) + "%"}</td><td>${(r.profit || 0).toFixed(2)}</td></tr>`).join("");
  return `<div class="card"><h2>${title}</h2><table><thead><tr><th>Group</th><th>W-L-P</th><th>Win %</th><th>ROI</th><th>Profit</th></tr></thead><tbody>${body}</tbody></table></div>`;
}

async function loadTracker() {
  try {
    const data = await getJSON("/api/tracker");
    const d = data.diagnostics || {};
    const o = d.overall || {};
    $("status-line").textContent = data.sample ? "Sample tracker" : "Graded bets";
    $("tracker-head").innerHTML = `
      <div class="metric"><small>Record</small><b>${o.record || "0-0"}</b></div>
      <div class="metric"><small>Win %</small><b>${o.win_pct == null ? "—" : (o.win_pct * 100).toFixed(1) + "%"}</b></div>
      <div class="metric"><small>ROI</small><b>${o.roi == null ? "—" : (o.roi * 100).toFixed(1) + "%"}</b></div>
      <div class="metric"><small>Profit</small><b>${(o.profit || 0).toFixed(2)}</b></div>`;
    const curve = d.curve || [];
    $("tracker-curve").innerHTML = `<h2>Profit curve</h2><div class="muted">${curve.length ? curve.map((v) => v.toFixed(1)).join(" → ") : "No graded bets yet."}</div>`;
    $("tracker-diag").innerHTML = [
      table("By league", d.by_league),
      table("By sportsbook", d.by_book),
      table("By odds band", d.by_odds_band),
      table("By time before start", d.by_time_before_start),
      table("By stake size", d.by_stake),
    ].join("");
  } catch (err) {
    $("tracker-diag").innerHTML = `<div class="card muted">Tracker unavailable.</div>`;
  }
}

async function loadMoves() {
  try {
    const data = await getJSON("/api/snapshots");
    $("move-list").innerHTML = (data.series || []).map((s) => {
      const pts = (s.points || []).map((p) => `${p.point ?? "—"} / ${fmtOdds(p.best_price)}`).join(" → ");
      const steam = (s.steam_marks || []).map((m) => m.reason).join("; ");
      return `<article class="card"><b>${s.selection} ${s.side} ${s.market}</b><div class="muted">${pts}</div><div>${s.steam ? "Steam: " + steam : "No steam marked"}</div></article>`;
    }).join("") || `<div class="muted">${data.note || "No snapshots."}</div>`;
  } catch (err) {
    $("move-list").innerHTML = `<div class="muted">Snapshots unavailable.</div>`;
  }
}

async function postJSON(url, body) {
  return getJSON(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

document.querySelectorAll(".tabs button").forEach((btn) => btn.onclick = () => show(btn.dataset.view));
$("ex-sport").addEventListener("change", () => { exploreShown = PAGE_SIZE; loadExplore(true); });
["ex-sort", "ex-gap", "ex-q", "ex-score"].forEach((id) => $(id).addEventListener("input", () => {
  exploreShown = PAGE_SIZE;
  applyExploreFilters();
}));
$("explore-more").onclick = () => { exploreShown += PAGE_SIZE; applyExploreFilters(); };
$("live-sport").onchange = loadLive;
$("slip-build").onclick = buildSlip;
$("bn-go").onclick = async () => {
  const data = await postJSON("/api/tools/bonus", { bonus_amount: +$("bn-amt").value, bonus_odds: +$("bn-odds").value, hedge_odds: +$("bn-hedge").value });
  const best = data.best || data;
  $("bn-out").textContent = best && best.conversion_pct != null
    ? `Hedge $${best.hedge_stake.toFixed(2)} · locked $${best.locked_profit.toFixed(2)} · conversion ${best.conversion_pct.toFixed(1)}%`
    : "Need valid bonus and hedge odds.";
};
$("pb-go").onclick = async () => {
  const data = await postJSON("/api/tools/boost", { fair_prob: +$("pb-fair").value, base_odds: +$("pb-odds").value, boost_pct: +$("pb-boost").value, bankroll: +$("pb-bank").value });
  const boost = data.boost || data;
  $("pb-out").textContent = boost && boost.ev_pct != null
    ? `Boosted ${fmtOdds(boost.boosted_odds)} · EV ${boost.ev_pct.toFixed(1)}% · Kelly stake ${boost.kelly_stake == null ? "—" : "$" + boost.kelly_stake.toFixed(2)}`
    : "Need a fair chance and base odds.";
};
$("nv-go").onclick = async () => {
  const data = await postJSON("/api/tools/novig", { price_a: +$("nv-a").value, price_b: +$("nv-b").value });
  $("nv-out").textContent = data.odds_a ? `Fair ${fmtOdds(data.odds_a)} / ${fmtOdds(data.odds_b)}` : (data.error || "Need two prices.");
};

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
let deferredPrompt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredPrompt = e;
  $("install-btn").hidden = false;
});
$("install-btn").onclick = async () => {
  if (!deferredPrompt) return;
  deferredPrompt.prompt();
  deferredPrompt = null;
  $("install-btn").hidden = true;
};

show("explore");
