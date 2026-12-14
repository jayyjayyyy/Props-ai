"""Pick-card checks, the stale-data banner, the CSV import, and the ROI panel."""
import streamlit as st

ICON = {"pass": "✅", "fail": "❌", "pending": "⏳", "na": "➖", "caution": "⚠️"}


def checks_html(r):
    """Every profile check, visible on the card (not tucked behind a disclosure)."""
    checks = r.get("profile_checks") or []
    if not checks:
        return ""
    rows = "".join(
        f'<div class="gw"><b>{ICON.get(c.get("status"), "•")} {c.get("label")}</b> {c.get("detail")}</div>'
        for c in checks)
    return f'<div class="profile-checks">{rows}</div>'


def kalshi_line(r):
    kq = r.get("kalshi") or None
    if not kq:
        return ""
    depth = "depth unknown" if kq.get("depth") is None else f"depth {kq['depth']}"
    thin = " · thin book" if kq.get("thin") else ""
    return (f'<div class="pc-sub">Kalshi <b>{kq["ticker"]}</b> · buy {kq["action"]} · '
            f'{kq["ask_cents"]}¢ ask · {depth}{thin}</div>')


def health_banner():
    """Visible when a data call failed recently or the scheduled pull has gone quiet."""
    import core
    from logutil import recent
    bits = []
    fails = recent(3600)
    if fails:
        bits.append(f"{fails[-1]['where']} failed")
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
