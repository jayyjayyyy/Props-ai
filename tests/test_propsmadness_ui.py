"""Explore board, research chart, and bet tracker presentation."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ui_propsmadness as pm  # noqa: E402


def _src(name):
    return open(os.path.join(os.path.dirname(__file__), "..", name), encoding="utf-8").read()


def test_hot_matchup_outranks_a_cold_one():
    rows = pm.sample_slate()
    cards = { (c["row"]["selection"], c["row"]["market"]): c for c in pm.filter_board(rows) }
    tatum = cards[("Jayson Tatum", "Points")]
    cold = cards[("RJ Barrett", "Points")]
    assert tatum["hit"]["hits"] >= 8
    assert tatum["score"] > cold["score"] + 30
    assert pm.GRADE_RANK[tatum["grade"]] < pm.GRADE_RANK[cold["grade"]]
    assert cold["grade"] == "F"
    assert tatum["grade"] in ("A+", "A", "A-")


def test_line_adjuster_changes_the_hit_count():
    row = next(r for r in pm.sample_slate() if r["selection"] == "Jayson Tatum" and r["market"] == "Points")
    games = pm.filter_games(pm.games_of(row), "L10")
    base = pm.hit_summary(games, row["point"], "Over")
    easier = pm.hit_summary(games, row["point"] - 5, "Over")
    harder = pm.hit_summary(games, row["point"] + 5, "Over")
    assert easier["hits"] >= base["hits"] >= harder["hits"]
    assert easier["hits"] > harder["hits"]
    home = pm.filter_games(pm.games_of(row), "L10", venue="Home")
    assert home and len(home) < len(games)
    assert all(g["home"] for g in home)
    h2h = pm.filter_games(pm.games_of(row), "H2H", opp="NYK")
    assert h2h and all(g["h2h"] or g["opp"] == "NYK" for g in h2h)


def test_board_filters_and_ten_game_strip():
    rows = pm.sample_slate()
    nba = pm.filter_board(rows, league="NBA")
    assert nba and all(c["row"]["sport"] == "NBA" for c in nba)
    favored = pm.filter_board(rows, odds="Favored")
    plus = pm.filter_board(rows, odds="Plus money")
    assert favored and plus
    assert all(c["bucket"] == "Favored" for c in favored)
    assert all(c["bucket"] == "Plus money" for c in plus)
    named = pm.filter_board(rows, query="mcdavid")
    assert len(named) == 1 and named[0]["row"]["selection"] == "Connor McDavid"
    stars = pm.filter_board(rows, favorites_only=True, names=["Jayson Tatum"])
    assert stars and all(c["row"]["selection"] == "Jayson Tatum" for c in stars)
    top = pm.filter_board(rows, sort="Hit rate")
    assert top[0]["hit"]["rate"] >= top[-1]["hit"]["rate"]
    marks = pm.ten_marks(rows[0])
    assert len(marks) == 10 and any(marks) and not all(marks)
    html = pm.card_html(pm.prepare(rows[0]))
    assert "pm-dots" in html and "pm-card" in html and "Jayson Tatum" in html


def test_chart_uses_green_red_and_a_dashed_line():
    row = next(r for r in pm.sample_slate() if r["market"] == "Points" and r["selection"].startswith("Jayson"))
    games = pm.filter_games(pm.games_of(row), "L10")
    chart = pm.chart_html(games, row["point"], "Over", "Points")
    assert "#10b981" in chart and "#ef4444" in chart
    assert 'stroke-dasharray="4 3"' in chart
    assert "hit" in chart and "avg" in chart
    assert pm.chart_html([], 10, "Over", "Points").startswith('<div class="pm-empty"')


def test_tracker_kpis_and_breakdowns():
    stats = pm.tracker_stats(pm.sample_bets())
    assert stats["record"].startswith("7-4")
    assert stats["profit"] > 0 and stats["roi"] > 0
    assert stats["streak"] == "W3"
    assert stats["clv"] is not None
    assert {r["name"] for r in stats["by_sport"]} >= {"NBA", "NHL", "NFL", "MLB"}
    assert stats["by_market"] and stats["by_side"]
    html = pm.tracker_html(stats)
    assert "Net profit" in html and "ROI" in html and "CLV" in html
    assert "By league" in html and "By market" in html and "By side" in html
    open_bet = pm.as_bet({"selection": "Jayson Tatum", "sport": "NBA", "market": "Points",
                          "side": "Over", "point": 27.5, "price": -115, "book": "FanDuel"})
    mixed = pm.tracker_stats([open_bet] + pm.sample_bets())
    assert mixed["open"] == 1
    assert mixed["record"] == stats["record"]


def test_explore_is_the_home_view_and_old_sections_stay():
    app = _src("app.py")
    pages = app[app.index("PAGES = {"):app.index("PAGE_LABEL")]
    games = pages.split("],", 1)[0]
    assert games.index("🧭 Explore") < games.index("🏟️ Tonight")
    assert "🎯 Close shots" in games
    for name in ("📺 Live", "🎰 Parlay", "🔍 Scan", "🧮 Check a prop",
                 "🧾 Analyze a bet", "🎲 Sim", "⚙️ Settings"):
        assert name in pages
    assert 'section == "🧭 Explore"' in app
    assert 'section == "📊 Tracker"' in app
    assert "_load_bsim()" in app[app.index("def _pm_run_sim"):app.index("def _pm_research")]
    # The sim engine files are not part of this UI change.
    assert "ui_propsmadness" in app
