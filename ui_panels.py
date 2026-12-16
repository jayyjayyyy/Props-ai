"""Pick-card checks, the stale-data banner, the CSV import, and the ROI panel."""
import re

try:
    import streamlit as st
except ImportError:  # pure helpers stay importable/testable without Streamlit;
    st = None       # render functions are only called inside the app

ICON = {"pass": "✅", "fail": "❌", "pending": "⏳", "na": "➖", "caution": "⚠️"}
MARK = {"pass": "✓", "fail": "✕", "pending": "…", "na": "–", "caution": "!"}


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def empty_html(title, detail):
    """A quiet board: no games, no prices, or nothing cleared a check."""
    return (f'<div class="empty"><b>{_esc(title)}</b><span>{_esc(detail)}</span></div>')


def checks_html(r):
    """Compact pass/fail chips, then one line of detail per check."""
    checks = r.get("profile_checks") or []
    if not checks:
        return ""
    chips = "".join(
        f'<span class="ck {c.get("status")}">{MARK.get(c.get("status"), "•")} {_esc(check_label(c.get("label")))}</span>'
        for c in checks)
    rows = "".join(
        f'<div class="gw"><b>{ICON.get(c.get("status"), "•")} {_esc(check_label(c.get("label")))}</b> {_esc(c.get("detail"))}</div>'
        for c in checks)
    return (f'<div class="ckrow">{chips}</div>'
            f'<details class="ckmore"><summary>Check details</summary>'
            f'<div class="profile-checks">{rows}</div></details>')


_CHECK_LABELS = {"L5": "Last 5", "L10": "Last 10", "SZN": "Season",
                 "H2H": "Head to head"}


def check_label(label):
    """Plain-English check name for the card (stored label untouched)."""
    return _CHECK_LABELS.get(str(label or "").strip(), label)


def recent_label(recent):
    """'L20: 14/20' -> 'Last 20 games: hit 14 of 20' (display only).

    core stores the compact form; the count is graded games at this line
    (pushes excluded), pooled across both teams for a game total. Anything
    that doesn't match the pattern passes through unchanged."""
    m = re.match(r"^L(\d+): (\d+)/(\d+)(?: · avg ([\d.]+))?$", str(recent or "").strip())
    if not m:
        return recent or ""
    n, hits, graded, avg = m.groups()
    out = f"Last {n} games: hit {hits} of {graded}"
    return out + (f" · averaged {avg} per game" if avg else "")


def kalshi_quote(r):
    """The Kalshi contract on this row, or None when the price is a sportsbook."""
    k = r.get("kalshi")
    if not isinstance(k, dict) or k.get("ask_cents") is None:
        return None
    return k


def books_pct(r):
    """The books' no-vig chance for this side, 0-100, or None. Board rows keep
    it as prob_market (older rows: market_prob); either may be a 0-1 share."""
    for k in ("prob_market", "market_prob"):
        v = r.get(k)
        if isinstance(v, (int, float)) and v == v:
            return float(v) * 100 if 0 < v <= 1 else float(v)
    return None


def vs_books_html(r):
    """One line naming the books' chance beside the app's, so the gap the
    pick rests on is always in view. Empty when the books' number is missing."""
    b = books_pct(r)
    if b is None:
        return ""
    p = r.get("prob")
    gap = ""
    if isinstance(p, (int, float)):
        d = p - b
        gap = (" · same as the app" if abs(d) < 0.5
               else f' · app <b style="color:{"#2BD47D" if d > 0 else "#FF5A5F"}">{d:+.0f} pts</b>')
    return f'<div class="vb">Books say <b>{b:.0f}%</b>{gap}</div>'


def price_line(r):
    """Headline price for a sportsbook. Kalshi returns "" — the .kx box
    right below already shows the ask big, so repeating the implied %
    here was the same number twice on one card."""
    if kalshi_quote(r):
        return ""
    odds, book = r.get("best odds") or "", r.get("book") or ""
    return f"<b>{_esc(odds)}</b> at {_esc(book)}" if book else f"<b>{_esc(odds)}</b>"


def _option_label(r, o):
    """Plain-English name of one option: 'Over 3.5 assists', 'Boston
    Celtics -3.5 (spread)', 'Over 224.5 (game total)'."""
    pick = str(o.get("pick") or "").strip()
    market = str(o.get("market") or r.get("market") or "").strip()
    if not pick:
        side, pt = o.get("side") or "", o.get("point")
        pick = f"{side} {pt:g}".strip() if isinstance(pt, (int, float)) else str(side)
    if market in ("Moneyline", "Spread", "Game Total", "Team Total") \
            or market.endswith((" Spread", " Total", " Moneyline")):
        return f"{pick} ({market.lower()})" if pick else market
    return f"{pick} {market.lower()}".strip() if market else pick


def _option_price(o):
    """Best price at this line, plainly: 'Pinnacle −160', or the Kalshi
    ask when no sportsbook price survived."""
    if o.get("price") is not None and o.get("book"):
        p = int(o["price"])
        return f"{o['book']} {'+' if p > 0 else ''}{p}"
    kq = o.get("kalshi") or {}
    if kq.get("ask_cents") is not None:
        return f"Kalshi {int(kq['ask_cents'])}¢"
    return ""


def options_html(r, limit=3):
    """The combined card's options: most likely to hit first (the
    headline, whose numbers the card face shows), then every other
    line/book sorted by hit chance, plus a labeled best-value line when
    a different option's EV materially beats the headline's. limit=None
    shows every option (the card's More area); the face shows the top
    few and says how many more are inside. Nothing is hidden silently:
    same-line books, Kalshi asks/depth, push chance and steam/stale
    flags all ride along."""
    opts = [o for o in (r.get("options") or []) if isinstance(o, dict)]
    if len(opts) <= 1 and not (opts and len(opts[0].get("books") or []) > 1):
        return ""
    shown = opts if limit is None else opts[:limit]
    lines = []
    for i, o in enumerate(shown):
        chance = (f"{o['hit_pct']:.0f}% chance" if o.get("hit_pct") is not None
                  else "")
        push = (f" · {o['push_pct']:.0f}% push (refunds)"
                if (o.get("push_pct") or 0) >= 1 else "")
        price = _option_price(o)
        head = (f"Most likely to hit: <b>{_esc(_option_label(r, o))}</b>"
                if i == 0 else f"<b>{_esc(_option_label(r, o))}</b>")
        bits = " · ".join(x for x in (price, chance) if x)
        line = f'<div class="opt{" opt-head" if i == 0 else ""}">{head}' \
               + (f" — {_esc(bits)}" if bits else "") + _esc(push)
        others = [b for b in (o.get("books") or [])[1:]]
        if others:
            line += ('<span class="opt-books"> · also '
                     + " · ".join(f"{_esc(b['book'])} "
                                  f"{'+' if int(b['price']) > 0 else ''}{int(b['price'])}"
                                  for b in others) + "</span>")
        kq = o.get("kalshi") or {}
        if kq.get("ask_cents") is not None and o.get("price") is not None:
            depth = (f", {int(kq['depth']):,} contracts"
                     if isinstance(kq.get("depth"), (int, float)) else "")
            line += (f'<span class="opt-books"> · Kalshi '
                     f"{int(kq['ask_cents'])}¢{_esc(depth)}</span>")
        if o.get("alt_only"):
            line += '<span class="opt-books"> · alt line</span>'
        if o.get("stale"):
            line += '<span class="opt-flag"> ⚠️ possible stale book</span>'
        elif o.get("steam"):
            line += '<span class="opt-flag"> 💨 steam</span>'
        lines.append(line + "</div>")
    bv = r.get("best_value") or {}
    if bv:
        chance = (f"{bv['hit_pct']:.0f}% chance" if bv.get("hit_pct") is not None
                  else "")
        bits = " · ".join(x for x in (_option_price(bv), chance,
                                      f"EV {bv['ev_best']:+.1f}%"
                                      if bv.get("ev_best") is not None else "")
                          if x)
        lines.append(f'<div class="opt opt-val">Best value: '
                     f"<b>{_esc(_option_label(r, bv))}</b>"
                     + (f" — {_esc(bits)}" if bits else "") + "</div>")
    if limit is not None and len(opts) > limit:
        lines.append(f'<div class="opt opt-more">and {len(opts) - limit} more '
                     f"line{'s' if len(opts) - limit != 1 else ''} in More below</div>")
    return f'<div class="opts">{"".join(lines)}</div>'


def price_vs(r):
    k = kalshi_quote(r)
    if not k:
        return r.get("best odds") or ""
    return f"{(k.get('action') or 'YES').upper()} {int(k['ask_cents'])}¢"


from signals import effective_verdict  # noqa: F401  (leaf home; cards/digest/rank agree)


def tags_html(r):
    bits = []
    kq = r.get("kalshi") or {}
    if kq.get("thin"):
        bits.append('<span class="tag thin">Thin book</span>')
    goalie = next((c for c in (r.get("profile_checks") or []) if c.get("key") == "goalies"
                   and c.get("status") == "pending"), None)
    if goalie:
        bits.append('<span class="tag goalie">Goalies pending</span>')
    if r.get("_corr"):
        bits.append('<span class="tag corr">Correlated</span>')
    return "".join(bits)


def spark_html(marks):
    """Hit/miss bars for the last games, oldest on the left."""
    if not marks:
        return ""
    bars = "".join(f'<i class="{"h" if m else "m"}" style="height:{14 if m else 7}px"></i>' for m in marks)
    return f'<span class="spark" title="Recent hits">{bars}</span>'


def edge_html(r, label=True):
    """Edge bar with its number on it: 'Edge +4.2 pts · EV +0.08u'.

    The bar alone was an unlabeled 8px strip, green even at negative EV.
    label=False keeps just the bar for full-density cards, where the
    read strip below already prints edge + EV (no number twice)."""
    def num(key):
        try:
            return float(r[key]) if r.get(key) is not None else None
        except (TypeError, ValueError):
            return None
    edge, evu, ev = num("edge_pp"), num("ev_units"), num("ev")
    if edge is None and evu is None and ev is None:
        return ""
    # Sign that decides red vs green: EV per unit when we have it.
    sign = evu if evu is not None else ev if ev is not None else edge
    neg = sign is not None and sign < 0
    width_src = ev if ev is not None else edge if edge is not None else evu * 100
    width = max(4, min(100, 50 + width_src * 4))
    bar = (f'<div class="edge{" neg" if neg else ""}" title="Edge">'
           f'<i style="width:{width:.0f}%"></i></div>')
    if not label:
        return bar
    bits = []
    if edge is not None:
        bits.append(f"Edge <b>{edge:+.1f} pts</b>")
    if evu is not None:
        bits.append(f"EV <b>{evu:+.2f}u</b>")
    elif ev is not None:
        bits.append(f"EV <b>{ev:+.1f}%</b>")
    return f'<div class="edge-l{" neg" if neg else ""}">{" · ".join(bits)}</div>' + bar


_TOTAL_UNIT = {"NHL": "goals", "MLB": "runs", "NBA": "points",
               "NCAAB": "points", "NFL": "points", "NCAAF": "points"}


def kalshi_label(r):
    """What the Kalshi contract is, in plain English — never the raw ticker.

    The ticker stays available under the card's More → copy control for
    finding the exact market on Kalshi."""
    market = str(r.get("market") or "")
    side = str(r.get("side") or "")
    sel = str(r.get("selection") or r.get("player/team") or "")
    point = r.get("point")
    line = f"{float(point):g}" if isinstance(point, (int, float)) else ""
    unit = _TOTAL_UNIT.get(str(r.get("sport") or "").upper(), "")
    if market == "Game Total" and side and line:
        what = f"{side} {line} {unit}".strip()
    elif market == "Team Total" and sel and side and line:
        what = f"{sel} {side.lower()} {line} {unit}".strip()
    elif market == "Moneyline" and sel:
        what = f"{sel} to win"
    elif market == "Spread" and sel and line:
        what = f"{sel} {float(point):+g}"
    elif sel and market and side and line:
        what = f"{sel} {market.lower()} {side.lower()} {line}"
    elif sel and market:
        what = f"{sel} {market.lower()}"
    else:
        what = market
    return f"Kalshi · {what}" if what else "Kalshi"


def kalshi_line(r):
    kq = r.get("kalshi") or None
    if not kq:
        return ""
    action = (kq.get("action") or "YES").upper()
    cls = "yes" if action == "YES" else "no"
    depth = ("contracts available unknown" if kq.get("depth") is None
             else f"{int(kq['depth']):,} contracts available at this price")
    return (f'<div class="kx"><div class="kx-top"><span class="kx-badge {cls}">{_esc(action)}</span>'
            f'<div class="kx-ask">{kq.get("ask_cents")}¢<small>per contract</small></div></div>'
            f'<div class="kx-label">{_esc(kalshi_label(r))} · {depth}</div></div>')


def copy_text(r):
    """Ticker, side, and ask, for the one-tap copy control."""
    kq = r.get("kalshi") or None
    if not kq:
        return ""
    return f"{kq.get('ticker')} {kq.get('action')} @ {kq.get('ask_cents')}c"


def slate_html(counts):
    """Games on the board, before a matchup is opened: one slim strip.

    Was a full hero block repeating the per-sport counts the sport pills
    right below it already show; on a phone that pushed the first card
    off screen. Same numbers, one line."""
    cells = " · ".join(
        f"{_esc(sp)} {n}" for sp, (n, _day) in (counts or {}).items() if n)
    total = sum(n for n, _d in (counts or {}).values())
    dim = f' <span class="ss-dim">{cells}</span>' if cells else ""
    return (f'<div class="status-strip"><span>🏟️ <b>{total} games</b> '
            f'on the board</span>{dim}</div>')


def hero_html(rows, title="Tonight's plays"):
    """Counts and the best edge from the rows already on screen."""
    plays = [r for r in rows or [] if effective_verdict(r) == "PLAY"]
    pending = sum(1 for r in rows or [] if effective_verdict(r) == "PENDING")
    best = max((r.get("ev") or r.get("edge_pp") or 0) for r in plays) if plays else None
    thin = sum(1 for r in plays if (r.get("kalshi") or {}).get("thin"))
    best_s = "—" if best is None else f"{best:+.1f}%"
    return (f'<section class="hero"><div class="hero-k">Board</div>'
            f'<div class="hero-t">{_esc(title)}</div><div class="hero-stats">'
            f'<div><b>{len(plays)}</b><span>Plays</span></div>'
            f'<div><b>{best_s}</b><span>Best edge</span></div>'
            f'<div><b>{pending}</b><span>Pending</span></div>'
            f'<div><b>{thin}</b><span>Thin books</span></div></div></section>')


def health_banner():
    """Visible when a data call failed recently or the scheduled pull has gone quiet."""
    import core
    from logutil import recent
    bits = []
    fails = recent(3600)
    if fails:
        n = len(fails)
        last = max(fails, key=lambda f: f["at"])
        detail = f" — {last['detail']}" if last.get("detail") else ""
        cnt = f" ×{last['count']}" if last.get("count", 1) > 1 else ""
        bits.append(f"{n} data issue{'s' if n != 1 else ''} in the last hour "
                    f"(last: {last['where']}{detail}{cnt})")
    warns = list(getattr(core, "KALSHI_WARNINGS", []) or [])
    if warns:
        bits.append(str(warns[-1]))
    try:
        hb = core.setting("pull_ok_at") if core.SB_ON else None
    except Exception:
        hb = None
    if hb:
        from datetime import datetime, timezone
        try:
            now_utc = datetime.now(timezone.utc)
            age = (now_utc - core.ts(hb)).total_seconds() / 60
            # Cron runs */30 13-23,0-5 UTC: overnight silence is by
            # design, not a failure -- don't false-alarm every morning.
            in_window = now_utc.hour >= 13 or now_utc.hour <= 5
            if age > 75 and in_window:
                bits.append(f"scheduled pull last succeeded {age:.0f} min ago")
        except Exception:
            pass
    # Pull health (pull_coverage/feeds_snapshot were write-only): one
    # quiet line so Justin can see the scheduled pull is alive, boards
    # pulled/skipped, and credits left; problems join the warning.
    try:
        from datetime import datetime, timezone
        from logutil import pull_health_lines
        cov = core.setting("pull_coverage") if core.SB_ON else None
        fd = core.setting("feeds_snapshot") if core.SB_ON else None
        clv = core.setting("clv_status") if core.SB_ON else None
        info, warns2 = pull_health_lines(cov, fd, datetime.now(timezone.utc),
                                         clv=clv)
        bits.extend(warns2)
        # Game memory: stored finals + player stat lines per league and
        # how current capture is (auto_backfill saves this each pull).
        from logutil import finals_memory_lines, history_lines, shadow_lines
        mem = core.setting("finals_memory") if core.SB_ON else None
        mem_info, mem_warns = finals_memory_lines(
            mem, datetime.now(timezone.utc))
        info.extend(mem_info)
        bits.extend(mem_warns)
        # Historical warehouse coverage (history_warehouse.py saves it
        # each pull): seasons loaded per league, accuracy flags.
        hist = core.setting("history_warehouse") if core.SB_ON else None
        info.extend(history_lines(hist))
        # Shadow trainer (shadow_trainer.py saves it each pull):
        # challengers learning from landed history chunks, graded in
        # shadow only -- live picks never read it.
        shadow = core.setting("shadow_trainer") if core.SB_ON else None
        info.extend(shadow_lines(shadow))
    except Exception:
        info = []
    if bits:
        st.warning("Data stale or failed — " + " · ".join(bits))
    if info:
        # Quiet status (pull health + game memory) collapsed: two long
        # lines atop every section pushed Tonight's cards down the phone.
        # Warnings above stay visible; this is tap-to-check detail.
        with st.expander("🩺 Pull & game-memory status"):
            for line in info:
                st.caption(line)


def roi_bars(table):
    """Horizontal bars for ROI. The zero line sits in the middle of the track."""
    shown = [r for r in table if r.get("roi") is not None and r.get("sport") != "All"][:12]
    if not shown:
        return ""
    span = max(0.05, max(abs(r["roi"]) for r in shown))
    bits = []
    for r in shown:
        roi = r["roi"]
        half = 50 * abs(roi) / span
        if roi >= 0:
            style = f"left:50%;width:{half:.1f}%;background:#3DDC97"
        else:
            style = f"right:50%;width:{half:.1f}%;background:#FF5C6C"
        bits.append(f'<div class="roi-row"><div class="nm">{_esc(r["sport"])} {_esc(r["market"])}</div>'
                    f'<div class="roi-track"><i style="{style}"></i></div>'
                    f'<div>{"+" if roi >= 0 else ""}{roi:.0%}</div></div>')
    return f'<div class="roi-bars">{"".join(bits)}</div>'


def calibration_svg(labels, predicted, actual):
    """Calibration curve in a fixed panel. Predicted is the x-axis, actual hits the y-axis."""
    if not labels:
        return ""
    w, h, pad_l, pad_r, pad_t, pad_b = 480, 220, 36, 16, 16, 32
    def xy(px, py):
        return pad_l + px * (w - pad_l - pad_r), h - pad_b - py * (h - pad_t - pad_b)
    grid = []
    for t in (0, 0.25, 0.5, 0.75, 1):
        x, y = xy(t, t)
        grid.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" stroke="rgba(154,171,188,.25)"/>')
        grid.append(f'<text x="{pad_l - 6}" y="{y + 3:.1f}" text-anchor="end" font-size="11" fill="#C5D0DC">{t:.0%}</text>')
        grid.append(f'<text x="{x:.1f}" y="{h - 8}" text-anchor="middle" font-size="11" fill="#C5D0DC">{t:.0%}</text>')
    d = " ".join(f"{xy(p, a)[0]:.1f},{xy(p, a)[1]:.1f}" for p, a in zip(predicted, actual))
    x0, y0 = xy(0, 0)
    x1, y1 = xy(1, 1)
    dots = "".join(
        f'<circle cx="{xy(p, a)[0]:.1f}" cy="{xy(p, a)[1]:.1f}" r="5" fill="#F5C14A" stroke="#070D14" stroke-width="1"/>'
        for p, a in zip(predicted, actual))
    return (f'<div class="cal-panel"><svg class="cal-svg" viewBox="0 0 {w} {h}" role="img" aria-label="Calibration">'
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#101C2C"/>'
            f'{"".join(grid)}'
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="#3DDC97" stroke-width="2" stroke-dasharray="5 4"/>'
            f'<polyline fill="none" stroke="#F4F1E8" stroke-width="2.5" points="{d}"/>{dots}</svg></div>')


def roi_block(rows, title="Sport and market ROI"):
    import pandas as pd
    import learn
    table = learn.roi_table(rows)
    if not table:
        st.caption("No settled bets to score.")
        return
    st.subheader(title)
    st.caption("One unit staked at the logged American odds. Voids are left out. "
               "Hit and win both count as a win.")
    st.markdown(roi_bars(table), unsafe_allow_html=True)
    df = pd.DataFrame(table)
    df["hit"] = df["hit"].map(lambda x: None if x is None else round(100 * x, 1))
    df["roi"] = df["roi"].map(lambda x: None if x is None else round(100 * x, 1))
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "hit": st.column_config.NumberColumn("Hit %", format="%.1f%%"),
        "roi": st.column_config.NumberColumn("ROI %", format="%+.1f%%"),
        "profit": st.column_config.NumberColumn("Profit (u)", format="%+.2f"),
    })


def import_picks(sb_insert):
    """Upload a historical picks CSV. Always shows ROI; saves to Supabase when that's on."""
    import learn
    st.subheader("Import a picks log")
    st.caption("CSV columns: date, league, game, player, prop, side, line, odds, book, result, actual_stat. "
               "Parlay labels like 'Parlay15: Points' keep the stat after the colon. "
               "result is win, hit, loss, or void.")
    up = st.file_uploader("picks-log.csv", type=["csv"], key="picks_csv")
    if not up:
        return
    text = up.getvalue().decode("utf-8", errors="replace")
    rows = learn.parse_picks_csv(text)
    st.session_state["imported_picks"] = rows
    roi_block(rows, title="Imported picks")
    if sb_insert and st.button("Save these into the track record"):
        err = sb_insert(rows)
        st.error(err) if err else st.success(f"Saved {len(rows)} rows.")


def slip_warning(legs):
    import gates
    flags = gates.slip_flags(legs)
    for f in flags:
        st.warning(f["detail"])
    return flags
