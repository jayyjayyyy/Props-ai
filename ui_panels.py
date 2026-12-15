"""Pick-card checks, the stale-data banner, the CSV import, and the ROI panel."""
import streamlit as st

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
        f'<span class="ck {c.get("status")}">{MARK.get(c.get("status"), "•")} {_esc(c.get("label"))}</span>'
        for c in checks)
    rows = "".join(
        f'<div class="gw"><b>{ICON.get(c.get("status"), "•")} {_esc(c.get("label"))}</b> {_esc(c.get("detail"))}</div>'
        for c in checks)
    return (f'<div class="ckrow">{chips}</div>'
            f'<details class="ckmore"><summary>Check details</summary>'
            f'<div class="profile-checks">{rows}</div></details>')


def kalshi_quote(r):
    """The Kalshi contract on this row, or None when the price is a sportsbook."""
    k = r.get("kalshi")
    if not isinstance(k, dict) or k.get("ask_cents") is None:
        return None
    return k


def price_line(r):
    """Headline price. Cents and implied % on Kalshi. American odds only for a sportsbook."""
    k = kalshi_quote(r)
    if not k:
        odds, book = r.get("best odds") or "", r.get("book") or ""
        return f"<b>{_esc(odds)}</b> at {_esc(book)}" if book else f"<b>{_esc(odds)}</b>"
    action = (k.get("action") or "YES").upper()
    cents = int(k["ask_cents"])
    return f"<b>{_esc(action)} {cents}¢</b> · {cents}% implied"


def price_vs(r):
    k = kalshi_quote(r)
    if not k:
        return r.get("best odds") or ""
    return f"{(k.get('action') or 'YES').upper()} {int(k['ask_cents'])}¢"


def effective_verdict(r):
    """A failed or pending blocking check overrides a PLAY stamp.

    Justin's checks and the five gates both count. A row cannot read as a play
    that cleared every check when one of them failed.
    """
    v = r.get("verdict") or "NO"
    if v == "OUT":
        return "OUT"
    checks = r.get("profile_checks") or []
    if checks:
        def blocks(c):
            return c.get("blocks", True)
        if any(c.get("status") == "fail" and blocks(c) for c in checks):
            return "NO"
        if any(c.get("status") == "pending" and blocks(c) for c in checks):
            return "PENDING"
        return v
    for pair in (r.get("gates") or {}).values():
        status = pair[0] if isinstance(pair, (list, tuple)) and pair else None
        if status == "fail" and v == "PLAY":
            return "NO"
        if status == "pending" and v == "PLAY":
            return "PENDING"
    return v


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


def edge_html(r):
    ev = r.get("ev")
    if ev is None:
        edge = r.get("edge_pp")
        if edge is None:
            return ""
        ev = edge
    width = max(4, min(100, 50 + float(ev) * 4))
    return f'<div class="edge" title="Edge"><i style="width:{width:.0f}%"></i></div>'


def kalshi_line(r):
    kq = r.get("kalshi") or None
    if not kq:
        return ""
    action = (kq.get("action") or "YES").upper()
    cls = "yes" if action == "YES" else "no"
    depth = "depth ?" if kq.get("depth") is None else f"depth {kq['depth']}"
    return (f'<div class="kx"><div class="kx-top"><span class="kx-badge {cls}">{_esc(action)}</span>'
            f'<div class="kx-ask">{kq.get("ask_cents")}¢<small>ask · {depth}</small></div></div>'
            f'<div class="kx-tick">{_esc(kq.get("ticker"))}</div></div>')


def copy_text(r):
    """Ticker, side, and ask, for the one-tap copy control."""
    kq = r.get("kalshi") or None
    if not kq:
        return ""
    return f"{kq.get('ticker')} {kq.get('action')} @ {kq.get('ask_cents')}c"


def slate_html(counts):
    """Games on the board, before a matchup is opened."""
    cells = "".join(
        f'<div><b>{n}</b><span>{_esc(sp)}</span></div>'
        for sp, (n, _day) in (counts or {}).items() if n)
    total = sum(n for n, _d in (counts or {}).values())
    if not cells:
        cells = '<div><b>0</b><span>Games up</span></div>'
    return (f'<section class="hero"><div class="hero-k">Today\'s plays</div>'
            f'<div class="hero-t">{total} games on the board</div>'
            f'<div class="hero-stats">{cells}</div></section>')


def hero_html(rows, title="Tonight's plays"):
    """Counts and the best edge from the rows already on screen."""
    plays = [r for r in rows or [] if r.get("verdict") == "PLAY"]
    pending = sum(1 for r in rows or [] if r.get("verdict") == "PENDING")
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
        last = fails[-1]
        detail = f" — {last['detail']}" if last.get("detail") else ""
        bits.append(f"{n} data issue{'s' if n != 1 else ''} in the last hour "
                    f"(last: {last['where']}{detail})")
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
            age = (datetime.now(timezone.utc) - core.ts(hb)).total_seconds() / 60
            if age > 75:
                bits.append(f"scheduled pull last succeeded {age:.0f} min ago")
        except Exception:
            pass
    if bits:
        st.warning("Data stale or failed — " + " · ".join(bits))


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
