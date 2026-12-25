"""Dec 24 2026: faster board loading and glass on every page.

The speed work must never show an older board, share state between two pages,
or change a verdict; the layout must say the same thing the engine says.
"""
import copy
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import appearance  # noqa: E402
import board_pack  # noqa: E402
import core  # noqa: E402
import ui_board  # noqa: E402

START = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat()


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class _DB:
    """Two leagues' boards, counting what gets downloaded."""

    def __init__(self):
        self.boards, self.downloads, self.fail = {}, [], False

    def put(self, eid, sport, pulled, who):
        self.boards[eid] = {
            "event_id": eid, "sport": sport, "home_team": "H", "away_team": "A",
            "commence_time": START, "pulled_at": pulled,
            "rows": core.compress_board_rows(core.pack_board_rows([{"selection": who, "market": "Points"}])),
            "ctx": {"ctx": {"notes": ["x"]}, "inj": [], "markets": ["Points"]}}

    def __call__(self, method, table, params=None, json=None, prefer=None):
        assert method == "GET" and table == "props_board"
        if params["select"] == "event_id,pulled_at":
            want = params["sport"].split(".", 1)[1]
            return [{"event_id": k, "pulled_at": b["pulled_at"]}
                    for k, b in self.boards.items() if b["sport"] == want]
        ids = params["event_id"][4:-1].split(",")
        if self.fail:
            raise RuntimeError("Supabase GET props_board HTTP 500")
        self.downloads += ids
        return [copy.deepcopy(self.boards[i]) for i in ids]


def _with_db(fn):
    db, old = _DB(), (core.sb, core.SB_ON)
    core.sb, core.SB_ON = db, True
    core._board_store_clear()
    core._BOARD_LISTS.clear()
    try:
        return fn(db)
    finally:
        core.sb, core.SB_ON = old
        core._board_store_clear()
        core._BOARD_LISTS.clear()


def test_a_held_board_is_not_downloaded_again_until_it_is_pulled_again():
    def run(db):
        db.put("e1", "NBA", "t1", "Old")
        db.put("e2", "NBA", "t1", "Same")
        first = core.load_boards("NBA")
        again = core.load_boards("NBA")
        assert sorted(db.downloads) == ["e1", "e2"]
        assert [b["rows"] for b in first.values()] == [b["rows"] for b in again.values()]
        db.put("e1", "NBA", "t2", "New")          # a fresh pull saved this one
        out = core.load_boards("NBA")
        assert db.downloads.count("e1") == 2 and db.downloads.count("e2") == 1
        assert out["e1"]["rows"][0]["selection"] == "New"
        assert list(out) == ["e1", "e2"]           # still in game-time order
    _with_db(run)


def test_editing_a_loaded_board_does_not_touch_the_held_copy():
    def run(db):
        db.put("e1", "NBA", "t1", "Al")
        out = core.load_boards("NBA")
        out["e1"]["rows"][0]["selection"] = "changed"
        out["e1"]["ctx"]["notes"].append("changed")
        clean = core.load_boards("NBA")["e1"]
        assert clean["rows"][0]["selection"] == "Al" and clean["ctx"]["notes"] == ["x"]
    _with_db(run)


def test_held_boards_stay_under_their_memory_cap():
    def run(db):
        old, core.BOARD_STORE_BYTES = core.BOARD_STORE_BYTES, 2500
        try:
            for i in range(30):
                db.put(f"e{i}", "NBA", "t1", f"P{i}")
            assert len(core.load_boards("NBA", limit=30)) == 30
            assert 0 < sum(v[2] for v in core._BOARD_STORE.values()) <= 2500
        finally:
            core.BOARD_STORE_BYTES = old
    _with_db(run)
    assert '("_BOARD_STORE", "_BOARD_STORE_LOCK")' in _src("core.py")   # memory guard empties it


def test_prefetch_fills_every_league_and_never_raises():
    def run(db):
        db.put("a", "NBA", "t1", "Al")
        db.put("b", "NHL", "t1", "Bo")
        core.prefetch_boards([("NBA", None, 16), ("NHL", None, 16)])
        assert sorted(db.downloads) == ["a", "b"]
        assert list(core.load_boards("NBA")) == ["a"] and list(core.load_boards("NHL")) == ["b"]
        assert sorted(db.downloads) == ["a", "b"]
        core._board_store_clear()
        db.fail = True
        core.prefetch_boards([("NBA", None, 16)])  # quiet; load_boards reports it
    _with_db(run)


def test_shared_checks_are_separate_on_every_row():
    flat, deep = {"key": "price", "status": "pass"}, {"key": "x", "why": ["a"]}
    assert board_pack._copier(flat) is dict and board_pack._copier(deep) is copy.deepcopy
    rows = [{"selection": n, "profile_checks": [dict(flat), copy.deepcopy(deep)]} for n in ("Al", "Bo")]
    out = core.unpack_board_rows(core.compress_board_rows(core.pack_board_rows(copy.deepcopy(rows))))
    assert out == rows
    out[0]["profile_checks"][0]["status"] = "fail"
    out[0]["profile_checks"][1]["why"].append("b")
    assert out[1] == rows[1]


def test_the_page_does_not_wait_for_the_blend_refit():
    release, ran = threading.Event(), []
    old, memo = core.learn, dict(core._BLEND_MEMO)
    core.learn = lambda: (release.wait(5), ran.append(1))      # the whole relearn runs there since Dec 25
    core._BLEND_MEMO["t"] = 0.0
    try:
        t0 = time.time()
        assert core.fit_market_blend_soon(wait_s=0) is True
        assert time.time() - t0 < 1 and not ran
        assert core.fit_market_blend_soon(wait_s=0) is False       # one at a time
        release.set()
        for _ in range(100):
            if not core._BLEND_BG["running"]:
                break
            time.sleep(.02)
        assert ran == [1] and core._BLEND_BG["running"] is False
    finally:
        release.set()
        core.learn = old
        core._BLEND_MEMO.update(memo)


# ---------- layout ----------
def test_the_bar_agrees_with_the_price():
    assert 'class="rail over"' in ui_board.rail_html(62, 59)
    assert 'class="rail under"' in ui_board.rail_html(55, 57)
    # 62.8 against 63.1 prints as 63% and 63%: not a red bar.
    assert 'class="rail"' in ui_board.rail_html(62.8, 63.1)
    assert 'left:59.0%' in ui_board.rail_html(62, 59) and "width:62.0%" in ui_board.rail_html(62, 59)
    assert "needs" not in ui_board.rail_html(62, None)
    assert ui_board.rail_html(None, 50) == "" and ui_board.rail_html("junk", 50) == ""


def test_ticket_and_list_escape_what_the_feeds_send():
    bad = '<img src=x onerror=1>'
    html = ui_board.ticket_html(bad, bad, bad, 62, 59, bad, bad, bad)
    html += ui_board.more_html([{"_title": bad, "_sub": bad, "best odds": bad, "prob": 61, "_v": "PLAY"}], bad)
    html += ui_board.slate_head_html(bad, bad) + ui_board.price_html(bad, bad)
    assert "<img" not in html
    assert ui_board.more_html([], "0 more") == ""


def test_book_names_read_like_the_books():
    assert ui_board.book_name("Williamhill_Us") == "Caesars"
    assert ui_board.book_name("Draftkings") == "DraftKings"
    assert ui_board.book_name("Some_Book") == "Some Book" and ui_board.book_name(None) == ""


def test_only_a_play_is_printed_as_the_ticket():
    app = _src("app.py")
    best = app[app.index("def best_tonight("):app.index("def record_strip")]
    assert 'top = best[0] if signals.effective_verdict(best[0]) == "PLAY" else None' in best
    assert best.index("ticket=True") < best.index('show(visible_best, "gate", "b"')


def test_a_disabled_look_is_only_for_disabled_buttons():
    # `:where(button, [aria-disabled])` matched every button in the app and
    # drew all of them at 48% strength.
    css = _src("app_style.py")
    assert ':where(button, [role="button"]):where([aria-disabled="true"], [data-disabled="true"])' in css
    assert ":where(button, [aria-disabled" not in css


def test_skin_is_balanced_and_settings_themes_come_after_it():
    css = ui_board.SKIN_CSS
    assert css.count("{") == css.count("}") and "</" not in css
    assert "prefers-reduced-motion:reduce" in css and ":focus-visible" in css
    app = _src("app.py")
    assert app.index("app_style.BASE_CSS") < app.index("ui_board.SKIN_CSS") < app.index("appearance.appearance_css(")
    assert "--deep: #000000" in appearance.appearance_css("oled", "standard")
    assert '"ui_board"' in app[app.index("freshen.freshen(("):app.index("from core import *")]


def test_every_page_shares_one_set_of_glass_values():
    import ui_propsmadness as pm
    used = set(re.findall(r"var\((--g-[a-z]+)\)", pm.CSS + ui_board.SKIN_CSS))
    made = set(re.findall(r"(--g-[a-z]+):", ui_board.SKIN_CSS))
    assert used and used <= made, used - made
    assert not re.search(r"--g-[a-z]+:", pm.CSS)      # Settings themes reach Explore too


def test_selected_chips_and_tabs_are_white_on_glass_not_dark_on_dark():
    css = ui_board.SKIN_CSS
    rule = next(x for x in css.splitlines() if '[aria-checked="true"]' in x and x.rstrip().endswith("}") and ") p {" in x)
    assert "stApp" not in rule and "stMain" not in rule     # menus open outside both
    assert "color:#FFF !important" in rule and "-webkit-text-fill-color:#FFF" in rule


def test_a_featured_pick_that_is_not_a_play_says_so():
    import ui_propsmadness as pm
    row = {"selection": "A B", "market": "Points", "side": "Over", "point": 10, "sport": "NBA",
           "price": 144, "book": "Williamhill_Us", "ev": 13.0, "prob": 46,
           "gates": {"Lineup": ("pending", ""), "Price": ("pass", "")}}
    html = pm.hero_html(pm.prepare(row))
    assert "Top graded pick, not a play" in html and "Caesars" in html
    assert "not a play" not in pm.hero_html(pm.prepare(dict(row, verdict="PLAY", gates={"Price": ("pass", "")})))
    app = _src("app.py")
    research = app[app.index('key="pm_parlay_research"'):][:200]
    assert 'signals.effective_verdict(row) == "PLAY"' in research


def test_every_game_tile_button_names_its_game():
    app = _src("app.py")
    assert "f\"View props for {g['away_team']} at {g['home_team']}\"" in app
    assert re.search(r'st-key-gametile_"\] \.stButton button p \{[^}]*clip-path', ui_board.SKIN_CSS)


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
