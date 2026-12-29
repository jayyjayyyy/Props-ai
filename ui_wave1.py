"""Streamlit surfaces for Wave 1: promo converter, line movement, diagnostics."""
from __future__ import annotations

import streamlit as st

import wave1


def diagnostics_block(bets, title="Performance diagnostics"):
    """Graded-bet breakdowns. Empty books stay empty rather than guessed."""
    diag = wave1.performance_diagnostics(bets)
    st.subheader(title)
    if not diag["n"]:
        st.caption("No graded bets yet. Breakdowns appear after results land.")
        return diag
    st.caption("W-L-P, win %, ROI, profit, and units from graded bets only. "
               "Missing book, tip time, or stake land in Unknown.")
    tabs = st.tabs(["Sportsbook", "Odds band", "Time before start", "Stake size", "League"])
    groups = (
        diag["by_book"], diag["by_odds_band"], diag["by_time_before_start"],
        diag["by_stake"], diag["by_league"],
    )
    for tab, rows in zip(tabs, groups):
        with tab:
            st.dataframe(wave1.diagnostics_table_rows(rows), hide_index=True, width="stretch")
    return diag


def promo_tab():
    st.subheader("Promo / bonus / profit boost")
    st.caption("Conversion math uses the prices you type. Nothing is pulled from a sportsbook.")
    c1, c2, c3 = st.columns(3)
    bonus_amt = c1.number_input("Bonus amount ($)", min_value=1.0, value=50.0, key="w1_bonus_amt")
    bonus_odds = c2.number_input("Bonus odds (American)", value=150, key="w1_bonus_odds")
    hedge_odds = c3.number_input("Hedge odds (American)", value=-140, key="w1_hedge_odds")
    converted = wave1.bonus_conversion(bonus_amt, bonus_odds, hedge_odds)
    if not converted:
        st.warning("Need a bonus amount and two valid American prices.")
    else:
        m1, m2, m3 = st.columns(3)
        m1.metric("Hedge stake", f"${converted['hedge_stake']:.2f}")
        m2.metric("Locked profit", f"${converted['locked_profit']:.2f}")
        m3.metric("Conversion", f"{converted['conversion_pct']:.1f}%")
        st.caption("A bonus bet returns profit only. The hedge is sized so both results match.")

    st.divider()
    b1, b2, b3, b4 = st.columns(4)
    fair_pct = b1.number_input("Fair chance %", min_value=1.0, max_value=99.0, value=55.0, key="w1_fair")
    base_odds = b2.number_input("Base odds", value=-110, key="w1_base")
    boost_pct = b3.number_input("Profit boost %", min_value=0.0, value=50.0, key="w1_boost")
    bankroll = b4.number_input("Bankroll ($)", min_value=1.0, value=1000.0, key="w1_bank")
    boost = wave1.profit_boost_ev(fair_pct, base_odds, boost_pct, bankroll, 0.25)
    if not boost:
        st.warning("Need a fair chance and a valid base price.")
    else:
        k1, k2, k3 = st.columns(3)
        k1.metric("Boosted odds", wave1.fmt_odds(boost["boosted_odds"]) or "—")
        k2.metric("True EV", f"{boost['ev_pct']:+.1f}%")
        stake = boost.get("kelly_stake")
        k3.metric("¼ Kelly stake", "—" if stake is None else f"${stake:.2f}")

    st.divider()
    n1, n2 = st.columns(2)
    price_a = n1.number_input("Side A odds", value=-110, key="w1_nv_a")
    price_b = n2.number_input("Side B odds", value=-110, key="w1_nv_b")
    fair = wave1.no_vig_fair(price_a, price_b)
    if not fair:
        st.caption("No-vig fair odds need two valid American prices.")
    else:
        st.write(
            f"No-vig fair: **{wave1.fmt_odds(fair['odds_a'])}** / "
            f"**{wave1.fmt_odds(fair['odds_b'])}** "
            f"({fair['prob_a']:.1%} / {fair['prob_b']:.1%})."
        )


def line_movement_tab(sport):
    st.subheader("Line movement")
    st.caption("Opening-to-current line and odds from saved board snapshots. "
               "Public ticket percentages are not stored, so they are not shown.")
    rows = []
    try:
        import core
        if core.SB_ON:
            params = {
                "select": "sport,event_id,market,selection,side,point,fair_prob,best_price,best_book,n_books,taken_at",
                "sport": f"eq.{sport}",
            }
            rows = core._paged_snapshots(params, cap=4000) or []
    except Exception:
        rows = []
    if not rows:
        st.info("No saved snapshots for this league yet. Movement appears after the scheduled pull stores boards.")
        return
    series = wave1.build_line_movement(rows)
    names = sorted({s["selection"] for s in series if s.get("selection")})
    pick = st.selectbox("Player / side", names[:200] or ["—"], key="w1_move_player")
    shown = [s for s in series if s.get("selection") == pick][:12]
    if not shown:
        st.caption("No series for that selection.")
        return
    for item in shown:
        opening, current = item["opening"], item["current"]
        st.markdown(
            f"**{item['selection']} {item['side']} {item['market']}** · "
            f"{opening.get('point')} ({wave1.fmt_odds(opening.get('best_price')) or '—'}) → "
            f"{current.get('point')} ({wave1.fmt_odds(current.get('best_price')) or '—'}) · "
            f"{item['n']} snapshots"
        )
        chart_rows = []
        for pt in item["points"]:
            chart_rows.append({
                "taken_at": pt.get("taken_at"),
                "line": pt.get("point"),
                "price": pt.get("best_price"),
                "fair_prob": pt.get("fair_prob"),
            })
        try:
            import pandas as pd
            frame = pd.DataFrame(chart_rows)
            if not frame.empty:
                st.line_chart(frame.set_index("taken_at")[["line", "price"]])
        except Exception:
            st.dataframe(chart_rows, hide_index=True, width="stretch")
        if item.get("steam_marks"):
            for mark in item["steam_marks"]:
                st.caption(f"Steam · {mark.get('taken_at')}: {mark.get('reason')}")
        else:
            st.caption("No steam marked on this series.")
