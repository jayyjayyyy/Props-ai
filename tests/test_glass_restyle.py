"""Glass restyle of Explore and Research: honest featured pick, checks that
don't rely on color, and chance bars that never mix lines."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ui_propsmadness as pm  # noqa: E402


def _cards(rows=None):
    return pm.filter_board(rows if rows is not None else pm.sample_slate())


def _row(who):
    return next(r for r in pm.sample_slate() if r["selection"] == who)


def test_top_pick_passes_all_checks_and_is_never_a_scratch():
    cards = _cards()
    top = pm.top_card(cards)
    assert pm.passes_five_gates(top["row"]) and top["ev"] >= 0
    assert not pm._row_flagged(top["row"])
    flagged = [c for c in cards if pm._row_flagged(c["row"])]
    assert flagged and pm.top_card(flagged) is None
    assert pm.top_card([]) is None


def test_no_top_pick_when_every_price_loses():
    rows = [dict(r, ev=-1.0) for r in pm.sample_slate()]
    assert pm.top_card(_cards(rows)) is None


def test_top_pick_label_only_claims_all_five_when_true():
    top = pm.top_card(_cards())
    assert "all 5 checks pass" in pm.hero_html(top)
    row = dict(top["row"], gates=dict(top["row"]["gates"], Price=("fail", "short")))
    html = pm.hero_html(pm.prepare(row))
    assert "all 5 checks pass" not in html and "Top graded pick" in html and "4 / 5" in html


def test_checks_are_named_not_only_colored():
    row = _row("Shohei Ohtani")
    assert pm.gate_note(row) == ("Price check failed", "no")
    segs = pm.gate_segs_html(row)
    assert "Price fail" in segs and 'role="img"' in segs
    assert pm.gate_note({}) == ("Checks not run", "na") and pm.gate_segs_html({}) == ""
    waiting = {"gates": {"Lineup": ("pending", "")}}
    assert pm.gate_note(waiting)[0] == "Lineup check pending"


def test_missing_numbers_leave_their_spot_out():
    bare = {"selection": "A B", "market": "Points", "side": "Over", "point": 10, "sport": "NBA"}
    card = pm.prepare(bare)
    for html in (pm.card_html(card), pm.hero_html(card),
                 pm.research_head(bare, 10, {}, grade=card["grade"])):
        assert "None" not in html and "nan" not in html
    assert "pm-ring" not in pm.card_html(card)
    assert pm.chance_html(bare) == ""
    assert pm.board_summary_html([]) == ""


def test_moved_line_shows_only_the_sim():
    row = _row("Jayson Tatum")
    full = pm.chance_html(row, 63.0, posted=True)
    assert "Final" in full and "Model" in full and "Needs" in full
    moved = pm.chance_html(row, 40.0, line=30.5, posted=False)
    assert "Sim" in moved and "30.5" in moved
    assert "Final" not in moved and "Model" not in moved and "Needs" not in moved
    head = pm.research_head(row, 30.5, {"hits": 5, "n": 10, "rate": .5, "avg": 31.4}, grade="B")
    assert "EV" not in head and "-115" not in head


def test_break_even_uses_the_price_on_the_card():
    need, why = pm.breakeven({"price": -115, "book": "FanDuel"})
    assert round(need, 1) == 53.5 and "FanDuel" in why
    kx = {"price": -115, "book": "Kalshi", "kalshi": {"ask_cents": 52, "action": "YES"}}
    need, why = pm.breakeven(kx)
    assert need > 52 and "fee" in why
    assert pm.breakeven({}) == (None, "")


def test_final_chance_prefers_the_calibrated_number():
    assert round(pm.final_chance({"p_cal": 0.58, "prob": 61}), 6) == 58
    assert pm.final_chance({"prob": 61}) == 61


def test_best_ev_skips_players_flagged_out():
    cards = _cards()
    raw = max(c["ev"] for c in cards)
    clean = max(c["ev"] for c in cards if not pm._row_flagged(c["row"]))
    assert raw > clean
    html = pm.board_summary_html(cards)
    assert f"+{clean:.1f}%" in html and f"+{raw:.1f}%" not in html


def test_live_shaped_row_names_each_team_correctly():
    # Live rows keep an abbreviation in team and full names in home / away.
    row = {"sport": "NBA", "selection": "Jayson Tatum", "market": "Points", "side": "Over",
           "point": 27.5, "price": -115, "book": "Kalshi", "team": "BOS", "p_cal": 0.58, "prob": 58,
           "home": "Boston Celtics", "away": "New York Knicks", "ev": 8.4,
           "game": "New York Knicks @ Boston Celtics", "form": {"opp": "NYK"},
           "ctx": {"abbr": {"celtics": "BOS", "knicks": "NYK"}}}
    away, ab_away, home, ab_home = pm._team_abbrs(row)
    assert "Knicks" in away and "Celtics" in home
    assert ab_away != "BOS" and ab_home != "NYK"
    html = pm.hero_html(pm.prepare(row))
    assert "58%" in html and "chance" in html  # no sim saved, so the ring says so


def test_a_player_ruled_out_gets_no_chance_bars():
    row = dict(_row("Jayson Tatum"), sim={"prob": 0.0, "void": True, "sat": True})
    html = pm.chance_html(row, 0.0)
    assert "Listed out" in html and "Final" not in html and "%" not in html


def test_live_board_wording_and_opponents():
    row = dict(_row("Jayson Tatum"), agreement="Medium")
    assert "Medium" not in pm.chance_html(row, 60)
    assert "5 of 6 books agree" in pm.chance_html(dict(row, agreement="5 of 6"), 60)
    chart = pm.chart_html([{"opp": "vs SEA", "value": 70}, {"opp": "@ ARI", "value": 40}], 55.5, "Over", "Rec Yds")
    assert ">SEA</text>" in chart and ">ARI</text>" in chart


def test_user_text_is_escaped():
    row = dict(_row("Jayson Tatum"), selection='<img src=x onerror=1>', agreement="<b>5</b>")
    card = pm.prepare(row)
    for html in (pm.card_html(card), pm.hero_html(card), pm.chance_html(row, 60)):
        assert "<img src=x" not in html and "<b>5</b>" not in html


def test_only_disabled_buttons_are_faded():
    with open(os.path.join(os.path.dirname(__file__), "..", "app_style.py"), encoding="utf-8") as f:
        css = f.read()
    rule = css[:css.index("opacity: .48")].rsplit("}", 1)[1]
    assert ":where(button, [aria-disabled" not in rule and ":disabled" in rule


def test_rows_are_real_buttons_with_a_visible_focus():
    css = pm.CSS
    assert '[class*="st-key-pmrow_"] .stButton button:focus-visible' in css
    assert "backdrop-filter: blur" not in pm.GLASS_CSS and "@keyframes" not in pm.GLASS_CSS


def test_board_groups_keep_playable_props_above_scratches():
    cards = _cards()
    passing, missed, out = pm.board_groups(cards)
    assert len(passing) + len(missed) + len(out) == len(cards)
    assert all(pm.passes_five_gates(c["row"]) for c in passing)
    assert not any(pm._row_flagged(c["row"]) for c in passing + missed)
    assert {"Giannis Antetokounmpo", "Joonas Korpisalo"} <= {c["row"]["selection"] for c in out}


def test_card_chance_is_the_one_its_ev_comes_from():
    card = pm.prepare(_row("Jayson Tatum"))
    html = pm.card_html(card)
    assert f"{pm.final_chance(card['row']):.0f}%</b> chance to hit" in html
    assert "needs 53%" in html and ">O</small>" in html


def test_hit_strip_matches_its_window():
    row = _row("Jayson Tatum")
    assert pm.hit_strip_html(pm.prepare(row, "L10")).count("<i class=") == 10
    assert pm.hit_strip_html(pm.prepare(row, "L5")).count("<i class=") == 5
    season = pm.hit_strip_html(pm.prepare(row, "Season"))
    assert "Season Hit" in season and "strip10 bar" in season
    assert "No game log" in pm.hit_strip_html(pm.prepare({"selection": "A B", "market": "Points", "point": 10}))


def test_team_circle_uses_the_players_own_team():
    import team_colors
    assert ">BOS<" in pm._face_html(_row("Jayson Tatum"))
    assert team_colors.color("NBA", "BOS") != team_colors.DEFAULT
    assert team_colors.color("NBA", "ZZZ") == team_colors.DEFAULT
    assert all(len(c) == 6 for t in team_colors.COLORS.values() for c in t.values())


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
