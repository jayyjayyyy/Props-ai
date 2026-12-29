"""Dec 18 2026 phone UI polish: team names on team-market cards, short
matchup in the card header, capped book lists, clearer credit banner."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ui_panels  # noqa: E402
from logutil import pull_health_lines  # noqa: E402


def _src(name):
    return open(os.path.join(os.path.dirname(__file__), "..", name), encoding="utf-8").read()


def test_team_cards_lead_with_team():
    app = _src("app.py")
    body = app[app.index("def card(r, highlight"):app.index("SHOW_COLS")]
    # Team markets lead with the team (card_title; see test_card_title.py).
    assert "name, pick = card_title(r)" in body
    assert "{_esc(gm)} · {_esc(when)}" in body and "{r['game']} · {when}" not in body


def test_short_game_uses_abbreviations():
    app = _src("app.py")
    assert "def short_game(r):" in app and 'f"{ab[away]} @ {ab[home]}"' in app


def test_card_face_caps_books_list():
    books = [{"book": f"Book{i}", "price": 100 + i} for i in range(10)]
    r = {"market": "Moneyline", "player/team": "A", "options": [
        {"label": "A", "price": 101, "hit_pct": 51, "books": books},
        {"label": "B", "price": 100, "hit_pct": 49, "books": books[:2]}]}
    face = ui_panels.options_html(r, limit=3)
    full = ui_panels.options_html(r, limit=None)
    assert "+6 more" in face and "Book9" not in face
    assert "Book9" in full and "more</span>" not in full.split("</div>")[0]


def test_credit_banner_is_actionable():
    now = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)
    cov = {"at": now.isoformat(), "due": 19, "skipped_credit": 19, "credits_left": 2}
    _, warns = pull_health_lines(cov, None, now)
    w = next(w for w in warns if "skipped" in w)
    assert "only 2 odds credits left" in w and "Settings" in w


def test_phone_rows_css():
    css = _src("app_style.py")
    block = css[css.index("/* 12. phone polish"):]
    assert "flex-wrap: nowrap" in block and "st-key-btnrow" in block and "st-key-metricrow" in block
    assert "radial-gradient(130px 130px at 40px 40px" in block


if __name__ == "__main__":
    for _name, _fn in list(globals().items()):
        if _name.startswith("test_") and callable(_fn):
            _fn()
    print("ui polish tests passed")


def test_rows_opt_in_and_no_nested_has():
    css = _src("app_style.py")
    block = css[css.index("/* 12. phone polish"):]
    # Nested :has() is invalid CSS: a browser drops the whole rule.
    for rule in block.split("}"):
        sel = rule.split("{")[0]
        if ":has(" in sel:
            inner = sel[sel.index(":has(") + 5:]
            assert ":has(" not in inner, sel
    app = _src("app.py")
    for key in ('key=f"btnrow_{tab}_', 'key="btnrow_recap"', 'key="btnrow_scan"',
                'key=f"btnrow_ladder_', 'key="metricrow_bankroll"', 'key="metricrow_picks"'):
        assert key in app, key


def test_no_play_said_once():
    app = _src("app.py")
    assert "No PLAY yet</b> on the pulled board" not in app
    assert "_has_leg_links(legs)" in app
