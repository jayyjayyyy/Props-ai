"""Streamlit panels for Batch 2: alt ladders, full-roster SGP, What-If, live re-sim.

Presentation and widget wiring only. Pricing stays in bsim_wire / bsim.
Widget keys are prefixed so Explore, Research, Parlay, and Live never collide.
"""
from __future__ import annotations

import html

import streamlit as st

import bsim_wire as wire


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _cents(value, digits=0):
    if value is None:
        return "—"
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "—"
    if digits == 0 and abs(n - round(n)) < 0.05:
        return f"{n:.0f}¢"
    return f"{n:.1f}¢"


def _pct(value):
    if value is None:
        return "—"
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "—"


def ladder_html(table):
    table = table if isinstance(table, dict) else {}
    if not table.get("ok"):
        reason = esc(table.get("reason") or "Alt ladder isn't available for this player yet.")
        return f'<div class="pm-note">{reason}</div>'
    rows = table.get("rows") or []
    if not rows:
        return '<div class="pm-note">No posted strikes or milestones for this player.</div>'
    best = table.get("best") or {}
    head = (
        '<div class="pm-b2-card">'
        '<div class="pm-b2-top"><b>Kalshi Alt Ladder &amp; Milestones</b>'
        f'<span>{esc(table.get("player") or "")}</span></div>'
        '<p class="pm-b2-lead">One best rung is highlighted. Other strikes on the same player '
        "are the same night, not extra bets.</p>"
        '<div class="pm-b2-table" role="table">'
        '<div class="pm-b2-row head" role="row"><span role="columnheader">Strike</span><span role="columnheader">Side</span>'
        '<span role="columnheader">Fair</span><span role="columnheader">All-in</span><span role="columnheader">Max buy</span></div>'
    )
    body = []
    for item in rows:
        cls = "pm-b2-row best" if item.get("best") else "pm-b2-row"
        mark = " · best" if item.get("best") else ""
        body.append(
            f'<div class="{cls}" role="row"><span role="cell">{esc(item.get("label"))}{mark}</span>'
            f'<span role="cell">{esc(item.get("side"))}</span>'
            f'<span role="cell">{_cents(item.get("side_fair_cents") or item.get("fair_cents"))}</span>'
            f'<span role="cell">{_cents(item.get("all_in_cents"))}</span>'
            f'<span role="cell">{_cents(item.get("max_buy_cents"))}</span></div>'
        )
    foot = ""
    if best:
        foot = (
            f'<p class="pm-b2-best">Best rung: <b>{esc(best.get("label"))}</b> '
            f'{esc(best.get("side"))} · pay at most {_cents(best.get("max_buy_cents"))}</p>'
        )
    src = table.get("source")
    note = ""
    if src == "demo":
        note = '<p class="pm-b2-note">Sample slate uses a demo full-roster draw, not tonight\'s live files.</p>'
    return head + "".join(body) + "</div>" + foot + note + "</div>"


def sgp_html(detail, rfq=None):
    detail = detail if isinstance(detail, dict) else {}
    if not detail:
        return ""
    joint = detail.get("joint_prob", detail.get("prob"))
    indep = detail.get("independent_prob", detail.get("indep"))
    mult = detail.get("corr_multiplier")
    if mult is None and joint is not None and indep:
        try:
            mult = float(joint) / float(indep)
        except (TypeError, ValueError, ZeroDivisionError):
            mult = None
    method = detail.get("method") or detail.get("sgp_source") or ""
    source = "full-roster trials" if method == "bsim" or detail.get("source") == "full-roster trials" \
        else ("light sim.joint" if method == "sim" else method or "independent")
    rfq = rfq if isinstance(rfq, dict) else wire.rfq_max_price(joint, detail.get("rfq_cents"))
    cap = rfq.get("pay_at_most")
    rfq_line = ""
    if rfq.get("rfq_cents") is not None:
        tone = "ok" if rfq.get("rfq_ok") else "wait"
        rfq_line = (
            f'<div class="pm-b2-rfq {tone}">Kalshi RFQ {_cents(rfq.get("rfq_cents"))} · '
            f'all-in {_cents(rfq.get("rfq_all_in"))}</div>'
        )
    return (
        '<div class="pm-b2-card">'
        '<div class="pm-b2-top"><b>Same-game parlay</b>'
        f'<span>{esc(source)}</span></div>'
        '<div class="pm-b2-kpis">'
        f'<div><small>Joint probability</small><b>{_pct(joint)}</b></div>'
        f'<div><small>Independent probability</small><b>{_pct(indep)}</b></div>'
        f'<div><small>Correlation multiplier</small><b>{"—" if mult is None else f"{mult:.2f}×"}</b></div>'
        f'<div><small>Pay at most</small><b>{_cents(cap)}</b></div>'
        "</div>"
        f"{rfq_line}</div>"
    )


def whatif_html(result):
    result = result if isinstance(result, dict) else {}
    if not result.get("ok"):
        return f'<div class="pm-note">{esc(result.get("reason") or "What-if is unavailable.")}</div>'
    before, after = result.get("before") or {}, result.get("after") or {}
    def cell(item, edge):
        fair = _cents((item or {}).get("fair_cents"))
        extra = "" if edge is None else f" · edge {edge:+.1f}¢"
        return f"{fair}{extra}"
    rows = [
        ("This player", cell(before, result.get("before_edge")), cell(after, result.get("after_edge"))),
    ]
    for mate in result.get("teammates") or []:
        b, a = mate.get("before") or {}, mate.get("after") or {}
        rows.append((mate.get("name") or "Teammate", _cents(b.get("fair_cents")), _cents(a.get("fair_cents"))))
    for leg in result.get("slip") or []:
        b, a = leg.get("before") or {}, leg.get("after") or {}
        label = f"Slip · {leg.get('name') or ''} {leg.get('market') or ''}".strip()
        rows.append((label, _cents(b.get("fair_cents")), _cents(a.get("fair_cents"))))
    body = "".join(
        f'<div class="pm-b2-row"><span>{esc(name)}</span><span>{esc(b)}</span><span>{esc(a)}</span></div>'
        for name, b, a in rows
    )
    blend = result.get("blend")
    blend_s = "80%" if blend is None else f"{float(blend) * 100:.0f}%"
    return (
        '<div class="pm-b2-card">'
        '<div class="pm-b2-top"><b>What-If fair cents</b>'
        f'<span>market blend {esc(blend_s)}</span></div>'
        '<div class="pm-b2-table">'
        '<div class="pm-b2-row head three"><span>Player</span><span>Before</span><span>After</span></div>'
        f"{body}</div>"
        '<p class="pm-b2-note">Cached board rows stay unchanged. This is a cloned re-sim.</p>'
        "</div>"
    )


def live_html(result):
    result = result if isinstance(result, dict) else {}
    if not result.get("ok"):
        return (
            '<div class="pm-b2-card">'
            '<div class="pm-b2-top"><b>Live re-sim</b><span class="pm-b2-exp">Experimental</span></div>'
            f'<p class="pm-b2-note">{esc(result.get("reason") or "Live re-sim is waiting on game state.")}</p>'
            "</div>"
        )
    rows = []
    for item in result.get("props") or []:
        hold = item.get("sell_hold") or {}
        hold_s = "—"
        if hold:
            hold_s = f'{hold.get("action")} · sell {hold.get("sell_net_cents"):.1f}¢ vs fair {hold.get("fair_cents"):.1f}¢'
        rows.append(
            f'<div class="pm-b2-row live"><span>{esc(item.get("player"))} {esc(item.get("market") or "")}</span>'
            f'<span>{_cents(item.get("fair_cents"))}</span>'
            f'<span>{esc(hold_s)}</span></div>'
        )
    body = "".join(rows) or '<div class="pm-note">No live props matched this box yet.</div>'
    ml = result.get("moneyline_home") or {}
    ml_s = ""
    if ml.get("prob") is not None:
        ml_s = f'<p class="pm-b2-lead">Home win {_pct(ml.get("prob"))} · fair {_cents((ml.get("fair") or {}).get("kalshi_cents") or ml.get("fair_cents"))}</p>'
    return (
        '<div class="pm-b2-card">'
        '<div class="pm-b2-top"><b>Live / halftime re-sim</b>'
        '<span class="pm-b2-exp">Experimental</span></div>'
        f'<p class="pm-b2-note">{esc(result.get("note") or "")}</p>'
        f"{ml_s}"
        '<div class="pm-b2-table">'
        '<div class="pm-b2-row head live"><span>Prop</span><span>Live fair</span><span>Sell vs Hold</span></div>'
        f"{body}</div></div>"
    )


def _demo_flag():
    try:
        import demo_board
        import os
        mode = demo_board.board_mode(os.environ, getattr(st, "query_params", {}))
        return bool(mode)
    except Exception:
        return False


@st.fragment
def research_ladder_fragment(row, rows, sample=False):
    with st.spinner("Pricing alt strikes from full-roster trials…"):
        table = wire.ladder_table(row, rows=rows, demo=bool(sample or _demo_flag()))
    st.markdown(ladder_html(table), unsafe_allow_html=True)


@st.fragment
def research_whatif_fragment(row, rows, sample=False):
    st.markdown("#### What-If")
    st.caption("Toggle teammates in or out, slide minutes, and keep the validated 80% market blend unless you move it.")
    demo = bool(sample or _demo_flag())
    packed = wire.ensure_trials(row, rows=rows, demo=demo)
    roster = []
    if packed.get("ok"):
        roster = wire._teammates(packed.get("D"), packed.get("g"), wire.player_of(row))
    rid = ""
    try:
        import ui_propsmadness as pm
        rid = pm.row_id(row)
    except Exception:
        rid = wire.game_id_of(row)
    avail = {}
    if roster:
        cols = st.columns(min(3, len(roster)))
        for i, mate in enumerate(roster[:6]):
            key = f"b2_wi_av_{rid}_{mate.get('id') or i}"
            with cols[i % len(cols)]:
                choice = st.selectbox(
                    mate.get("name") or "Teammate",
                    ["IN", "OUT"],
                    key=key,
                )
                avail[mate.get("id") or mate.get("name")] = choice
    default_min = 32
    try:
        default_min = int(float(row.get("exp_min") or 32))
    except (TypeError, ValueError):
        default_min = 32
    default_min = max(8, min(42, default_min))
    minutes = st.slider("Player minutes", 8, 42, default_min, 1, key=f"b2_wi_min_{rid}")
    blend_pct = st.slider("Market blend %", 0, 100, 80, 5, key=f"b2_wi_blend_{rid}",
                          help="80% is the validated prior. Move it only to see the what-if.")
    slip = []
    try:
        slip = list((st.session_state.get("parlay") or {}).values())
    except Exception:
        slip = []
    result = wire.whatif_compare(
        row, rows=rows, demo=demo, availability=avail, minutes=minutes,
        blend=blend_pct / 100.0, slip_legs=slip,
    )
    st.markdown(whatif_html(result), unsafe_allow_html=True)


def render_research_panels(row, rows, sample=False):
    sport = str((row or {}).get("sport") or "").upper()
    if sport not in ("NBA", "NHL", "NFL"):
        st.caption("Alt ladders and What-If use the NBA, NHL, and NFL full-roster sims.")
        return
    research_ladder_fragment(row, rows, sample=sample)
    research_whatif_fragment(row, rows, sample=sample)


@st.fragment
def sgp_fragment(legs, key_prefix="b2_sgp"):
    legs = [lg for lg in (legs or []) if isinstance(lg, dict)]
    if len(legs) < 2:
        return
    same = len(legs) != len({lg.get("event_id") for lg in legs})
    if not same:
        return
    rfq = st.number_input(
        "Kalshi RFQ combo quote (¢)",
        min_value=0.0, max_value=99.0, value=0.0, step=1.0,
        key=f"{key_prefix}_rfq",
        help="Optional. Leave at 0 if you don't have a combo quote yet.",
    )
    detail = None
    try:
        import core
        detail = core.parlay_detail(legs)
    except Exception:
        detail = None
    packed = None
    groups = {}
    for leg in legs:
        groups.setdefault(leg.get("event_id"), []).append(leg)
    try:
        packed = wire.price_parlay_groups(groups, rows=legs, demo=_demo_flag())
    except Exception:
        packed = None
    view = {}
    if packed and packed.get("ok"):
        view = {
            "joint_prob": packed.get("joint_prob"),
            "independent_prob": packed.get("independent_prob"),
            "corr_multiplier": packed.get("corr_multiplier"),
            "method": "bsim",
            "source": packed.get("source"),
        }
        fair = packed.get("joint_prob")
    elif isinstance(detail, dict):
        view = {
            "joint_prob": detail.get("prob"),
            "independent_prob": detail.get("indep"),
            "corr_multiplier": (detail.get("prob") / detail.get("indep"))
            if detail.get("indep") else None,
            "method": detail.get("method"),
        }
        fair = detail.get("prob")
    else:
        st.caption("Same-game pricing isn't available for these legs yet.")
        return
    rfq_view = wire.rfq_max_price(fair, None if not rfq else rfq)
    st.markdown(sgp_html(view, rfq_view), unsafe_allow_html=True)
    if rfq_view.get("pay_at_most") is not None:
        st.caption(f"Pay at most {rfq_view['pay_at_most']}¢ after the fee.")


def render_live_panel(sport, box, raw=None, rows=None, demo=False, key_prefix="b2_live"):
    sport = str(sport or "").upper()
    if sport not in ("NBA", "NHL", "NFL", "MLB"):
        return
    if not isinstance(box, dict) or box.get("state") != "in":
        return
    st.markdown("#### Live re-sim")
    st.caption("Experimental: sanity-tested, not a historical halftime walk-forward.")
    result = wire.live_resim_board(sport, box, raw=raw, rows=rows, demo=demo)
    st.markdown(live_html(result), unsafe_allow_html=True)


def demo_live_page():
    st.markdown("### Live & final")
    st.caption("Sample in-progress game for demo mode. Live simulated probabilities are Experimental.")
    sport = st.segmented_control("League", ["NBA", "NHL"], key="b2_demo_live_sport",
                                 default="NBA", required=True) or "NBA"
    box = wire.demo_live_box(sport)
    try:
        import ui_propsmadness as pm
        rows = [r for r in pm.sample_slate() if r.get("sport") == sport][:6]
    except Exception:
        rows = []
    home, away = box["home"], box["away"]
    st.markdown(
        f'<div class="pm-b2-card"><div class="pm-b2-top"><b>{esc(away.get("abbr"))} @ {esc(home.get("abbr"))}</b>'
        f'<span>Live · {esc(box.get("short"))}</span></div>'
        f'<p class="pm-b2-lead">{esc(away.get("score"))} – {esc(home.get("score"))}</p></div>',
        unsafe_allow_html=True,
    )
    render_live_panel(sport, box, rows=rows, demo=True, key_prefix="b2_demo_live")
