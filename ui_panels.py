"""Pick-card checks, the stale-data banner, the CSV import, and the ROI panel."""
import re

import ui_guard

try:
    import streamlit as st
except ImportError:  # pure helpers stay importable/testable without Streamlit;
    st = None       # render functions are only called inside the app

ICON = {"pass": "✅", "fail": "❌", "pending": "⏳", "na": "➖", "caution": "⚠️"}
MARK = {"pass": "✓", "fail": "✕", "pending": "…", "na": "–", "caution": "!"}


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def fails_short(r):
    """How many checks stand between this bet and a play: failed or pending
    gates plus failed blocking profile checks (deduplicated by label)."""
    if not isinstance(r, dict):
        return 99
    bad = set()
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    for g, v in gates.items():
        st = v[0] if isinstance(v, (list, tuple)) and v else v
        if st in ("fail", "pending"):
            bad.add(str(g).lower())
    for c in r.get("profile_checks") or []:
        if isinstance(c, dict) and c.get("status") in ("fail", "pending") and c.get("blocks", True):
            bad.add(str(c.get("label") or c.get("key") or "").lower())
    return len(bad) if bad else 99


def empty_html(title, detail):
    """A quiet board: no games, no prices, or nothing cleared a check."""
    return (f'<div class="empty"><b>{_esc(title)}</b><span>{_esc(detail)}</span></div>')


def checks_html(r):
    """Compact pass/fail chips, then one line of detail per check."""
    checks = [c for c in (r.get("profile_checks") or [])
              if isinstance(c, dict)] if isinstance(r, dict) else []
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


GATE_STATUS = {
    "pass": "PASS", "fail": "FAIL", "pending": "PENDING",
    "caution": "CAUTION", "na": "NO DATA",
}
# Words that tie a saved profile check to one of the five gates. A check
# is shown under a gate only when its label actually contains one of these.
_GATE_HINTS = {
    "Lineup": ("lineup", "injury", "goalie", "starter", "questionable"),
    "Price": ("price", "ev", "odds", "kalshi"),
    "Matchup": ("matchup", "defense", "last 5", "last 10", "season", "head to head", "h2h", "opponent"),
    "Situation": ("situation", "rest", "weather", "back-to-back", "b2b"),
    "Risk": ("risk", "sample", "juice", "books disagree"),
}


def gate_status(pair):
    """(status, reason) from a stored gate tuple. Missing gates are 'na'."""
    if isinstance(pair, (list, tuple)) and pair:
        status = str(pair[0] or "na").strip().lower()
        reason = str(pair[1]).strip() if len(pair) > 1 and pair[1] else ""
        if status not in GATE_STATUS:
            status = "na"
        return status, reason
    return "na", ""


def gate_explain(r, name):
    """Plain-language lines for one gate, from data the engine already stored.

    The first line is the gate's own reason. Later lines are numbers that
    gate reads (EV, line move, rest, the risk list) when those fields are
    present. Nothing is filled in when the row doesn't have it."""
    r = r if isinstance(r, dict) else {}
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    status, reason = gate_status(gates.get(name))
    lines = [reason] if reason else []
    if name == "Price":
        move = ui_guard.finite(r.get("move_pp"), None)
        if move is not None:
            lines.append(
                f"Line move is {move:+.0f} pts."
                + (" The price gate fails when the line moves 3 pts or more against this side."
                   if move <= -3 else ""))
        edge = ui_guard.finite(r.get("edge_pp"), None)
        if edge is not None:
            vs = "vs the books" if r.get("edge_kind") == "model" else "vs the price"
            lines.append(f"Edge {vs}: {edge:+.1f} pts.")
        k = kalshi_quote(r)
        if k:
            action = str(k.get("action") or "YES").upper()
            lines.append(f"Kalshi ask is {action} {int(k['ask_cents'])}¢.")
    elif name == "Matchup":
        form = r.get("form") if isinstance(r.get("form"), dict) else {}
        defense = form.get("defense")
        if isinstance(defense, str) and defense.strip() and defense.strip() not in reason:
            lines.append(defense.strip())
        model = r.get("model") if isinstance(r.get("model"), dict) else {}
        proj = ui_guard.finite(model.get("proj"), None)
        point = ui_guard.finite(r.get("point"), None)
        if proj is not None and point is not None and f"{proj:g}" not in reason:
            lines.append(f"Stats model projects {proj:g} against a {point:g} line.")
    elif name == "Situation":
        days = ui_guard.finite(r.get("rest_days"), None)
        if days is not None:
            lines.append(f"Rest days before this game: {days:g}.")
        edge = ui_guard.finite(r.get("rest_edge"), None)
        if edge is not None and edge != 0:
            lines.append("Opponent is on a back-to-back, this side is rested."
                         if edge > 0 else
                         "This side is on a back-to-back.")
    elif name == "Risk":
        for item in r.get("risks") or []:
            text = str(item).strip() if isinstance(item, str) else ""
            if text and text not in reason and text not in lines:
                lines.append(text)
    hints = _GATE_HINTS.get(name, ())
    for check in r.get("profile_checks") or []:
        if not isinstance(check, dict):
            continue
        if check.get("status") not in ("fail", "pending", "caution"):
            continue
        label = str(check.get("label") or "").strip()
        detail = str(check.get("detail") or "").strip()
        if not label or not detail:
            continue
        low = label.lower()
        if not any(h in low for h in hints):
            continue
        bit = f"{label}: {detail}"
        if bit not in lines and detail not in reason:
            lines.append(bit)
    if not lines:
        lines = ["No detail was saved for this gate."]
    return status, lines[:8]


def kalshi_quote(r):
    """The Kalshi contract on this row, or None when the price is a sportsbook."""
    k = r.get("kalshi") if isinstance(r, dict) else None
    if not isinstance(k, dict):
        return None
    cents = ui_guard.finite(k.get("ask_cents"), None)
    if cents is None or not 0 < cents < 100:
        return None
    return {**k, "ask_cents": int(round(cents))}


def books_pct(r):
    """The books' no-vig chance for this side, 0-100, or None. Board rows keep
    it as prob_market (older rows: market_prob), both in percent."""
    # Board rows store these in PERCENT. Guessing the unit by size read a
    # long shot under 1% (0.7% at +9900) as a 70% chance.
    for k in ("prob_market", "market_prob"):
        v = ui_guard.finite(r.get(k), None)
        if v is not None and 0 <= v <= 100:
            return v
    return None


def vs_books_html(r):
    """One line naming the books' chance beside the app's, so the gap the
    pick rests on is always in view. Empty when the books' number is missing."""
    b = books_pct(r)
    if b is None:
        return ""
    p = ui_guard.finite(r.get("prob"), None) if isinstance(r, dict) else None
    gap = ""
    if p is not None:
        d = p - b
        gap = (" · same as the app" if abs(d) < 0.5
               else f' · app <b style="color:{"#2FD17C" if d > 0 else "#FF5A5F"}">{d:+.0f} pts</b> over the books')
        if d <= -0.5:
            gap = gap.replace(" over the books", " under the books")
    return f'<div class="vb">Books say <b>{b:.0f}%</b>{sharp_note(r, b)}{gap}</div>'


HIT_READ_GAP = 2.0   # points the combined chance must sit off the books to make a call


def hit_read(r):
    """The sim checked against the books for this bet, and the call.

    sim = the game simulation's chance (after its learned Over/Under lean),
    books = the books' no-vig chance, combined = the card's one shipped
    chance (already the learned mix of the two). The call compares the
    combined number with the books: 'more' / 'less' only when the sim
    leans the same way, 'same' inside HIT_READ_GAP points, else 'split'.
    None when the sim or the books' number is missing, so nothing is
    invented for a row the sim never ran on."""
    if not isinstance(r, dict):
        return None
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    sim = ui_guard.finite(sm.get("prob_adj"), None)
    if sim is None:
        sim = ui_guard.finite(sm.get("prob"), None)
    books = books_pct(r)
    comb = ui_guard.finite(r.get("prob"), None)
    if sim is None or books is None or comb is None \
            or not 0 < sim < 100 or not 0 < books < 100 or not 0 < comb < 100:
        return None
    d_comb, d_sim = comb - books, sim - books
    if abs(d_comb) < HIT_READ_GAP:
        call = "same"
    elif d_comb > 0 and d_sim > 0:
        call = "more"
    elif d_comb < 0 and d_sim < 0:
        call = "less"
    else:
        call = "split"
    return {"sim": sim, "books": books, "combined": comb,
            "gap": round(d_comb, 1), "call": call}


_HIT_READ_TEXT = {
    "more": ("#2FD17C", "More likely to hit than the books say"),
    "less": ("#FF5A5F", "Less likely to hit than the books say"),
    "same": ("#F2EFE6", "About as likely as the books say"),
    "split": ("#F5B841", "Sim and books disagree, no clear call"),
}


def hit_read_html(r):
    """One card line: sim vs books, the combined chance, and the call."""
    h = hit_read(r)
    if not h:
        return ""
    color, text = _HIT_READ_TEXT[h["call"]]
    gap = f" ({h['gap']:+.0f} pts)" if h["call"] in ("more", "less") else ""
    return (f'<div class="vb">Sim <b>{h["sim"]:.0f}%</b> vs books <b>{h["books"]:.0f}%</b>'
            f' · combined <b>{h["combined"]:.0f}%</b> · '
            f'<b style="color:{color}">{text}{gap}</b></div>')


def sharp_note(r, books=None):
    """' · Pinnacle/exchanges 58%' when a sharp book priced the line and its number
    differs from the books' blended chance; '' otherwise. Lets a card show what the
    sharp side of the market says without a second line."""
    if not isinstance(r, dict):
        return ""
    sp = ui_guard.finite(r.get("prob_sharp"), None)
    n = ui_guard.finite(r.get("sharp_books"), 0) or 0
    if sp is None or n < 1:
        return ""
    if not 0 <= sp <= 100:  # stored in percent (core rounds prob_sharp * 100)
        return ""
    if books is not None and abs(sp - books) < 0.5:
        return ""
    who = "sharp books" if n > 1 else "Pinnacle/exchange"
    return f' · {who} <b>{sp:.0f}%</b>'


def price_line(r):
    """Headline price for a sportsbook. Kalshi returns "" — the .kx box
    right below already shows the ask big, so repeating the implied %
    here was the same number twice on one card."""
    if kalshi_quote(r):
        return ""
    odds, book = r.get("best odds") or "", r.get("book") or ""
    return f"<b>{_esc(odds)}</b> at {_esc(book_name(book))}" if book else f"<b>{_esc(odds)}</b>"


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
    price = ui_guard.finite(o.get("price"), None)
    if price is not None and abs(price) >= 100 and o.get("book"):
        p = int(price)
        return f"{book_name(o['book'])} {'+' if p > 0 else ''}{p}"
    kq = kalshi_quote(o)
    if kq:
        return f"Kalshi {kq['ask_cents']}¢"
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
        hit = ui_guard.finite(o.get("hit_pct"), None)
        push_pct = ui_guard.finite(o.get("push_pct"), 0)
        chance = f"{hit:.0f}% chance" if hit is not None else ""
        push = (f" · {push_pct:.0f}% push (refunds)"
                if push_pct >= 1 else "")
        price = _option_price(o)
        head = (f"Most likely to hit: <b>{_esc(_option_label(r, o))}</b>"
                if i == 0 else f"<b>{_esc(_option_label(r, o))}</b>")
        bits = " · ".join(x for x in (price, chance) if x)
        line = f'<div class="opt{" opt-head" if i == 0 else ""}">{head}' \
               + (f" — {_esc(bits)}" if bits else "") + _esc(push)
        others = [b for b in (o.get("books") or [])[1:]
                  if isinstance(b, dict) and b.get("book")
                  and ui_guard.finite(b.get("price"), None) is not None
                  and abs(ui_guard.finite(b.get("price"))) >= 100][:12]
        # Card face: 3 books then "+N more" (13 books ran 6 lines on a
        # phone); the More area (limit=None) keeps the full list.
        more_books = 0
        if limit is not None and len(others) > 3:
            more_books, others = len(others) - 3, others[:3]
        if others:
            line += ('<span class="opt-books"> · also '
                     + " · ".join(f"{_esc(book_name(b['book']))} "
                                  f"{'+' if int(float(b['price'])) > 0 else ''}"
                                  f"{int(float(b['price']))}"
                                  for b in others)
                     + (f" · +{more_books} more" if more_books else "") + "</span>")
        kq = kalshi_quote(o)
        if kq and o.get("price") is not None:
            depth_n = ui_guard.finite(kq.get("depth"), None)
            depth = (f", {int(depth_n):,} contracts"
                     if depth_n is not None else "")
            line += (f'<span class="opt-books"> · Kalshi '
                     f"{kq['ask_cents']}¢{_esc(depth)}</span>")
        if o.get("alt_only"):
            line += '<span class="opt-books"> · alt line</span>'
        if o.get("stale"):
            line += '<span class="opt-flag"> ⚠️ possible stale book</span>'
        elif o.get("steam"):
            line += '<span class="opt-flag"> 💨 steam</span>'
        lines.append(line + "</div>")
    bv = r.get("best_value") if isinstance(r.get("best_value"), dict) else {}
    if bv:
        hit = ui_guard.finite(bv.get("hit_pct"), None)
        ev_best = ui_guard.finite(bv.get("ev_best"), None)
        chance = f"{hit:.0f}% chance" if hit is not None else ""
        bits = " · ".join(x for x in (_option_price(bv), chance,
                                      f"EV {ev_best:+.1f}%"
                                      if ev_best is not None else "")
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
    return f"{str(k.get('action') or 'YES').upper()} {k['ask_cents']}¢"


from ui_board import book_name
from signals import effective_verdict  # noqa: F401  (leaf home; cards/digest/rank agree)


def tags_html(r):
    bits = []
    kq = kalshi_quote(r) or {}
    if kq.get("thin"):
        bits.append('<span class="tag thin">Thin book</span>')
    goalie = next((c for c in (r.get("profile_checks") or [])
                   if isinstance(c, dict) and c.get("key") == "goalies"
                   and c.get("status") == "pending"), None)
    if goalie:
        bits.append('<span class="tag goalie">Goalies pending</span>')
    if r.get("_corr"):
        bits.append('<span class="tag corr">Correlated</span>')
    return "".join(bits)


def spark_html(marks):
    """Hit/miss bars for the last games, oldest on the left."""
    if not isinstance(marks, (list, tuple)) or not marks:
        return ""
    bars = "".join(f'<i class="{"h" if m else "m"}" style="height:{14 if m else 7}px"></i>'
                   for m in marks[-30:])
    return f'<span class="spark" title="Recent hits">{bars}</span>'


def edge_html(r, label=True):
    """Edge bar with its number on it: 'Edge +4.2 pts · EV +0.08u'.

    The bar alone was an unlabeled 8px strip, green even at negative EV.
    label=False keeps just the bar for full-density cards, where the
    read strip below already prints edge + EV (no number twice)."""
    def num(key):
        return ui_guard.finite(r.get(key), None)
    edge, evu, ev = num("edge_pp"), num("ev_units"), num("ev")
    if r.get("edge_kind") == "model":
        # A board row's edge_pp is the app against the books (the card's
        # "app +X pts over the books" line already says that), not against
        # the price: Ryan Conwell's Under showed "Edge vs price -10.5" with
        # EV +10.8%. Against the price means the chance minus what the bet
        # you'd place needs to hit (the book price, or the Kalshi ask).
        edge = None
        p = num("prob")
        try:
            import experience
            be = experience._needs_pct(r)
        except Exception:
            be = None
        if p is not None and be is not None and ui_guard.finite(be, None) is not None:
            edge = p - be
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
        bits.append(f"Edge vs price <b>{edge:+.1f} pts</b>")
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
    point_n = ui_guard.finite(point, None)
    line = f"{point_n:g}" if point_n is not None else ""
    unit = _TOTAL_UNIT.get(str(r.get("sport") or "").upper(), "")
    if market == "Game Total" and side and line:
        what = f"{side} {line} {unit}".strip()
    elif market == "Team Total" and sel and side and line:
        what = f"{sel} {side.lower()} {line} {unit}".strip()
    elif market == "Moneyline" and sel:
        what = f"{sel} to win"
    elif market == "Spread" and sel and line:
        what = f"{sel} {point_n:+g}"
    elif sel and market and side and line:
        what = f"{sel} {market.lower()} {side.lower()} {line}"
    elif sel and market:
        what = f"{sel} {market.lower()}"
    else:
        what = market
    return f"Kalshi · {what}" if what else "Kalshi"


def kalshi_line(r):
    kq = kalshi_quote(r)
    if not kq:
        return ""
    action = str(kq.get("action") or "YES").upper()
    cls = "yes" if action == "YES" else "no"
    depth_n = ui_guard.finite(kq.get("depth"), None)
    depth = ("contracts available unknown" if depth_n is None
             else f"{int(depth_n):,} contracts available at this price")
    fair = ui_guard.finite(kq.get("fair"), None)
    fair_txt = (f" · Kalshi's own line {fair * 100:.0f}¢ with the spread out"
                if fair is not None and 0 < fair < 1 else "")
    label = kalshi_label(r)
    meaning = ""
    if action == "NO":
        label, meaning = kalshi_no_label(r, kq)
    meaning_html = f'<div class="kx-mean">{_esc(meaning)}</div>' if meaning else ""
    return (f'<div class="kx"><div class="kx-top"><span class="kx-badge {cls}">{_esc(action)}</span>'
            f'<div class="kx-ask">{kq.get("ask_cents")}¢<small>per contract</small></div></div>'
            f'{meaning_html}'
            f'<div class="kx-label">{_esc(label)} · {depth}{fair_txt}</div></div>')


def kalshi_no_label(r, kq):
    """A NO buy is on the other side's contract. Name that contract, and say
    in plain words why NO is your bet, so a red NO next to your team never
    reads as betting against it. Returns (label, meaning)."""
    market = str(r.get("market") or "")
    sel = str(r.get("selection") or r.get("player/team") or "")
    side = str(r.get("side") or "")
    other = str(kq.get("team") or "")
    # Kalshi abbreviates ("New York R"); use the game's own name for the
    # other team when the board knows it.
    home, away = str(r.get("home") or ""), str(r.get("away") or "")
    if sel and home and away and (sel == home or sel == away):
        other = away if sel == home else home
    if market in ("Moneyline", "Spread") and sel:
        if other and other.lower() not in sel.lower():
            return (f"Kalshi · {other} to win",
                    f"NO on {other} wins if {sel} wins. That's your bet.")
        return (f"Kalshi · {sel} to win", "NO is the other side of this contract.")
    if side.lower() == "under":
        point = ui_guard.finite(r.get("point"), None)
        line = f" {point:g}" if point is not None else ""
        who = sel if sel and sel.lower() not in ("over", "under") else "the game"
        mk = market.lower() if market and market != "Game Total" else "total"
        return (f"Kalshi · {who} {mk} over{line}",
                f"NO on the over wins if it stays under{line}. That's your bet.")
    return kalshi_label(r), "NO is the other side of this contract."


def copy_text(r):
    """Ticker, side, and ask, for the one-tap copy control."""
    kq = kalshi_quote(r)
    if not kq or not kq.get("ticker"):
        return ""
    return f"{kq.get('ticker')} {kq.get('action') or 'YES'} @ {kq['ask_cents']}c"


def slate_html(counts, unknown=()):
    """Games on the board, before a matchup is opened: one slim strip.

    Was a full hero block repeating the per-sport counts the sport pills
    right below it already show; on a phone that pushed the first card
    off screen. Same numbers, one line."""
    clean = {}
    if isinstance(counts, dict):
        for sp, v in counts.items():
            n = ui_guard.finite(v[0] if isinstance(v, (list, tuple)) and v
                                else v, None)
            if n is not None and n > 0:
                clean[sp] = int(n)
    cells = " · ".join(f"{_esc(sp)} {n}" for sp, n in clean.items())
    total = sum(clean.values())
    dim = f' <span class="ss-dim">{cells}</span>' if cells else ""
    try:
        unknown = {u for u in unknown if isinstance(u, str)}
    except TypeError:
        unknown = set()
    if not clean and unknown and isinstance(counts, dict) and unknown >= set(counts):
        # every schedule feed failed: say so rather than claiming an empty slate
        return ('<div class="status-strip"><span>🏟️ <b>Schedule unavailable</b> '
                '— the odds feed did not answer</span></div>')
    return (f'<div class="status-strip"><span>🏟️ <b>{total} games</b> '
            f'on the board</span>{dim}</div>')


def hero_html(rows, title="Tonight's plays"):
    """Counts and the best edge from the rows already on screen."""
    rows = ui_guard.dict_rows(rows)
    plays = [r for r in rows if effective_verdict(r) == "PLAY"]
    pending = sum(1 for r in rows if effective_verdict(r) == "PENDING")
    vals = [v for r in plays
            if (v := ui_guard.finite(r.get("ev", r.get("edge_pp")), None))
            is not None]
    best = max(vals) if vals else None
    thin = sum(1 for r in plays if (kalshi_quote(r) or {}).get("thin"))
    best_s = "—" if best is None else f"{best:+.1f}%"
    return (f'<section class="hero"><div class="hero-k">Board</div>'
            f'<div class="hero-t">{_esc(title)}</div><div class="hero-stats">'
            f'<div><b>{len(plays)}</b><span>Plays</span></div>'
            f'<div><b>{best_s}</b><span>Best edge</span></div>'
            f'<div><b>{pending}</b><span>Pending</span></div>'
            f'<div><b>{thin}</b><span>Thin books</span></div></div></section>')


# Plain names for the data calls the warning can name (function names otherwise read as jargon:
# "espn day fetch ×32").
FEED_NAMES = {"core.read_chunk": "saved boards", "core.load_boards": "saved boards",
              "core._espn_day_fetch": "ESPN scores", "core.espn_day": "ESPN scores",
              "core.news": "ESPN news", "core.roster_info": "ESPN rosters",
              "core.gamelog": "ESPN game logs", "core.team_games": "ESPN schedules",
              "core.box_stats": "ESPN box scores", "core.injuries": "injury report",
              "core.weather": "weather", "core.kalshi_board": "Kalshi prices",
              "polymarket_combos.fetch": "Polymarket prices", "live_scores.fetch": "live scores",
              "lineup_check.fetch": "lineups", "lineup_check.injuries": "injury report"}


def health_banner():
    """Visible when a data call failed recently or the scheduled pull has gone quiet."""
    import core
    from logutil import recent
    bits = []
    fails = [f for f in (recent(3600) or []) if isinstance(f, dict)]
    if fails:
        n = len(fails)
        last = max(fails, key=lambda f: str(f.get("at") or ""))
        detail = f" — {last['detail']}" if last.get("detail") else ""
        cnt = f" ×{last['count']}" if last.get("count", 1) > 1 else ""
        where = str(last.get('where') or 'data call')
        where = FEED_NAMES.get(where, where.removeprefix("core.").lstrip("_").replace("_", " "))
        bits.append(f"{n} data issue{'s' if n != 1 else ''} in the last hour "
                    f"(last: {where}{detail}{cnt})")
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
        # Database size (the pull's full-database guard saves it).
        from logutil import db_size_lines
        dbs = core.setting("db_size") if core.SB_ON else None
        db_info, db_warns = db_size_lines(dbs)
        info.extend(db_info)
        bits.extend(db_warns)
        # Shadow trainer (shadow_trainer.py saves it each pull):
        # challengers learning from landed history chunks, graded in
        # shadow only -- live picks never read it.
        shadow = core.setting("shadow_trainer") if core.SB_ON else None
        info.extend(shadow_lines(shadow))
    except Exception:
        info = []
    if bits:
        st.warning("⚠️ Some data didn't update, so prices may be out of date: " + " · ".join(bits))
    if info:
        # Quiet status (pull health + game memory) collapsed: two long
        # lines atop every section pushed Tonight's cards down the phone.
        # Warnings above stay visible; this is tap-to-check detail.
        with st.expander("🩺 Pull & game-memory status"):
            for line in info:
                st.caption(line)


def roi_bars(table):
    """Horizontal bars for ROI. The zero line sits in the middle of the track."""
    shown = [r for r in ui_guard.dict_rows(table)
             if ui_guard.finite(r.get("roi"), None) is not None
             and r.get("sport") != "All"][:12]
    if not shown:
        return ""
    span = max(0.05, max(abs(float(r["roi"])) for r in shown))
    bits = []
    for r in shown:
        roi = float(r["roi"])
        half = 50 * abs(roi) / span
        if roi >= 0:
            style = f"left:50%;width:{half:.1f}%;background:#2FD17C"
        else:
            style = f"right:50%;width:{half:.1f}%;background:#FF5C61"
        bits.append(f'<div class="roi-row"><div class="nm">{_esc(r.get("sport"))} {_esc(r.get("market"))}</div>'
                    f'<div class="roi-track"><i style="{style}"></i></div>'
                    f'<div>{"+" if roi >= 0 else ""}{roi:.0%}</div></div>')
    return f'<div class="roi-bars">{"".join(bits)}</div>'


def lean_bars(lines, who="sim"):
    """One row per sport and market: how many points the Over chance sat above or below how
    often the Over hit. Bar to the right (amber) = leaned Over, to the left (blue) = leaned Under."""
    rows = [ln for ln in ui_guard.dict_rows(lines)
            if ui_guard.finite(ln.get(who), None) is not None and ui_guard.finite(ln.get(who + "_went"), None) is not None]
    if not rows:
        return ""
    gaps = [100 * (float(ln[who]) - float(ln[who + "_went"])) for ln in rows]
    span = max(5.0, max(abs(g) for g in gaps))
    bits = []
    for ln, gap in zip(rows, gaps):
        half = 50 * abs(gap) / span
        style = (f"left:50%;width:{half:.1f}%;background:#FFB020" if gap >= 0
                 else f"right:50%;width:{half:.1f}%;background:#5AB0FF")
        word = "even" if abs(gap) < 0.5 else f"{abs(gap):.0f} pt{'s' if round(abs(gap)) != 1 else ''} {'over' if gap > 0 else 'under'}"
        bits.append(f'<div class="roi-row lean-row"><div class="nm">{_esc(ln.get("sport"))} {_esc(ln.get("market"))}'
                    f'<span class="lean-n">said {100 * float(ln[who]):.0f}%, went {100 * float(ln[who + "_went"]):.0f}%'
                    f' · {int(ln.get("props") or 0)} props</span></div>'
                    f'<div class="roi-track"><i style="{style}"></i></div><div>{word}</div></div>')
    return f'<div class="roi-bars">{"".join(bits)}</div>'


def _et():
    """US Eastern (game days are ET days; a 7:30 PM ET tip is 00:30Z next day)."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:
        from datetime import timezone, timedelta
        return timezone(timedelta(hours=-5))


def profit_by_day(rows, days=60):
    """Running 1-unit flat profit per sport by game day, for the Record
    chart. Pure. rows: graded picks with result, price (American),
    sport and commence_time. Returns (days_sorted, {sport: [cum units]})
    with every sport carried across every day, so lines stay flat on
    days a sport had no graded pick. Wins pay at the logged price,
    losses cost 1u; pushes, voids and picks with no usable price (a
    Kalshi-only quote, say) are left out on both outcomes, so a win is
    never dropped while its matching loss counts. The window is the last
    `days` Eastern dates, today included."""
    from datetime import datetime, timedelta
    import pricing
    per = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss"):
            continue
        t = pricing.instant(r.get("commence_time"))
        if t is None:
            continue
        day = t.astimezone(_et()).date().isoformat()
        sport = str(r.get("sport") or "Other")
        try:
            d = pricing.decimal(r.get("price"))
        except Exception:
            continue
        if not (isinstance(d, float) and d > 1 and d < 1e6):
            continue
        u = -1.0 if r["result"] == "loss" else d - 1.0
        per.setdefault(day, {}).setdefault(sport, 0.0)
        per[day][sport] += u
    if not per:
        return [], {}
    all_days = sorted(per)
    if days:
        cutoff = (datetime.now(_et()).date() - timedelta(days=int(days) - 1)).isoformat()
        all_days = [d for d in all_days if d >= cutoff]
        if not all_days:
            return [], {}
    sports = sorted({s for d in all_days for s in per[d]})
    series = {s: [] for s in sports}
    for s in sports:
        run = 0.0
        for d in all_days:
            run += per[d].get(s, 0.0)
            series[s].append(round(run, 2))
    return all_days, series


def calibration_svg(labels, predicted, actual):
    """Calibration curve in a fixed panel. Predicted is the x-axis, actual hits the y-axis."""
    pairs = []
    for p, a in zip(predicted or [], actual or []):
        pn, an = ui_guard.finite(p, None), ui_guard.finite(a, None)
        if pn is not None and an is not None:
            pairs.append((max(0.0, min(1.0, pn)), max(0.0, min(1.0, an))))
    if not labels or not pairs:
        return ""
    predicted = [p for p, _a in pairs]
    actual = [a for _p, a in pairs]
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
        f'<circle cx="{xy(p, a)[0]:.1f}" cy="{xy(p, a)[1]:.1f}" r="5" fill="#D2FF3C" stroke="#0B0D11" stroke-width="1"/>'
        for p, a in zip(predicted, actual))
    return (f'<div class="cal-panel"><svg class="cal-svg" viewBox="0 0 {w} {h}" role="img" aria-label="Calibration">'
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#151920"/>'
            f'{"".join(grid)}'
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="#2FD17C" stroke-width="2" stroke-dasharray="5 4"/>'
            f'<polyline fill="none" stroke="#F3F5F8" stroke-width="2.5" points="{d}"/>{dots}</svg></div>')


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
    df = pd.DataFrame(ui_guard.dict_rows(table, cap=ui_guard.MAX_TABLE_ROWS))
    for col in ("hit", "roi"):
        if col not in df:
            df[col] = None
        df[col] = df[col].map(
            lambda x: None if ui_guard.finite(x, None) is None
            else round(100 * float(x), 1))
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
    flags = [f for f in (gates.slip_flags(ui_guard.dict_rows(legs)) or [])
             if isinstance(f, dict) and f.get("detail")]
    for f in flags:
        st.warning(str(f["detail"]))
    return flags
