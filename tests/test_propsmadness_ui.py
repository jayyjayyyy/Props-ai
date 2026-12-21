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
    assert len(marks) == 10
    assert any(m == "hit" for m in marks) and any(m == "miss" for m in marks)
    html = pm.card_html(pm.prepare(rows[0]))
    assert "pm-dots" in html and "pm-card" in html and "Jayson Tatum" in html


def test_chart_uses_green_red_and_a_dashed_line():
    row = next(r for r in pm.sample_slate() if r["market"] == "Points" and r["selection"].startswith("Jayson"))
    games = pm.filter_games(pm.games_of(row), "L10")
    chart = pm.chart_html(games, row["point"], "Over", "Points")
    assert "#10E8A0" in chart and "#FF4D6A" in chart
    assert 'stroke-dasharray="4 3"' in chart
    assert chart.index('class="prop"') < chart.index("<rect")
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
    assert "ui_propsmadness" in app
    page = app[app.index("def _pm_page"):app.index("def _pm_demo_go")]
    assert page.index('which == "tracker"') < page.index("_pm_live_rows")
    assert page.index("_pm_research") < page.index("fav_only=True")
    live = app[app.index("def _pm_live_rows"):app.index("_PM_LABELS")]
    assert live.count("return pm_ui.dedupe_rows") == 1
    assert "LEAGUE_CAP" in live
    sim = app[app.index("def _pm_run_sim"):app.index("def _pm_research")]
    assert 'sport == "MLB"' in sim and "mlb_props" in sim
    assert '"sim": None' in sim
    star = app[app.index("def _pm_star_on"):app.index("def _pm_open_row")]
    assert "persist" in star and "DEMO" in star


def test_each_league_keeps_its_own_cap():
    rows = ([{"sport": "NBA", "selection": f"N{i}", "market": "Points", "side": "Over", "ev": 1}
             for i in range(300)]
            + [{"sport": "NHL", "selection": "McDavid", "market": "Points", "side": "Over", "ev": 3}]
            + [{"sport": "MLB", "selection": "Ohtani", "market": "Hits", "side": "Over", "ev": 2}])
    kept = pm.cap_by_league(rows, cap=80)
    assert sum(r["sport"] == "NBA" for r in kept) == 80
    assert any(r["selection"] == "McDavid" for r in kept)
    assert any(r["selection"] == "Ohtani" for r in kept)


def test_season_and_h2h_use_the_saved_form_summary():
    row = {
        "point": 20.5, "side": "Over", "sport": "NBA", "selection": "A",
        "recent_games": [("Points", [("BOS", 10)] * 10)],
        "form": {"season": (0.62, 28, 45), "h2h": (0.8, 4, 5)},
    }
    season = pm.board_hit(row, "Season")
    h2h = pm.board_hit(row, "H2H")
    assert (season["hits"], season["n"], season.get("source")) == (28, 45, "form")
    assert (h2h["hits"], h2h["n"]) == (4, 5)
    moved = pm.board_hit(row, "Season", line=15)
    assert moved.get("source") != "form"
    assert moved["n"] <= 10


def test_sim_percent_stays_a_percent_below_one():
    assert pm.as_percent(0.5) == 0.5
    assert pm.as_percent(1) == 1
    assert pm._sim_view({"prob": 0.5})[0] == 0.5
    card = pm.prepare({
        "selection": "A", "market": "Points", "side": "Over", "point": 10,
        "price": -110, "sim": {"prob": 0.5, "runs": 100000},
    })
    assert card["sim"] == 0.5


def test_pushes_leave_the_hit_rate_and_show_as_their_own_mark():
    games = [
        {"opp": "A", "value": 12, "home": True, "rest": 1},
        {"opp": "B", "value": 10, "home": False, "rest": 1},
        {"opp": "C", "value": 8, "home": True, "rest": 2},
    ]
    summary = pm.hit_summary(games, 10, "Over")
    assert summary["pushes"] == 1
    assert summary["hits"] == 1 and summary["n"] == 2
    assert summary["rate"] == 0.5
    row = {"point": 10, "side": "Over", "pm_games": games}
    marks = pm.ten_marks(row)
    assert marks == ["hit", "push", "miss"]
    chart = pm.chart_html(games, 10, "Over", "Points")
    assert "#64748B" in chart and "#10E8A0" in chart and "#FF4D6A" in chart
    assert chart.index('class="prop"') < chart.index("<rect")
    assert "1/2" in chart


def test_doubleheaders_stay_separate_games():
    first = {"sport": "MLB", "event_id": "g1", "selection": "Shohei Ohtani",
             "market": "Hits", "side": "Over", "point": 1.5, "ev": 1, "price": -110}
    second = dict(first, event_id="g2", ev=4)
    other = dict(first, market="Total Bases", point=2.5, ev=2)
    kept = pm.dedupe_rows([first, second, other])
    assert len(kept) == 3
    assert pm.siblings([first, second, other], first) == [first, other]
    assert pm.sim_cache_key(pm.row_id(first), 1.5) != pm.sim_cache_key(pm.row_id(first), 1.0)


def test_money_sign_sits_before_the_dollar():
    assert pm._money(49.19) == "+$49.19"
    assert pm._money(-9.25) == "-$9.25"
    assert pm._money(120) == "+$120"
    assert pm._money(-250) == "-$250"
    assert "$+" not in pm.tracker_html(pm.tracker_stats(pm.sample_bets()))
    assert "$-" not in pm.tracker_html(pm.tracker_stats(pm.sample_bets()))


def test_adjusted_line_does_not_borrow_the_posted_quote():
    row = {"price": -110, "book": "FanDuel", "ev": 8.4,
           "kalshi": {"ask_cents": 54, "action": "YES"},
           "underdog": {"line": 27.5, "side": "Higher", "price": -115}}
    quiet = pm.prices_html(row, sim_prob=60, compare=False)
    loud = pm.prices_html(row, sim_prob=60, compare=True)
    assert "posted line" in quiet and "pts" not in quiet and "EV" not in quiet
    assert "pts" in loud and "EV" in loud


def test_nhl_goalie_badges_confirmed_probable_and_ir():
    rows = pm.sample_slate()
    mcdavid = next(r for r in rows if r["selection"] == "Connor McDavid")
    matthews = next(r for r in rows if r["selection"] == "Auston Matthews")
    korpisalo = next(r for r in rows if r["selection"] == "Joonas Korpisalo")
    confirmed = pm.goalie_badge(mcdavid)
    probable = pm.goalie_badge(matthews)
    ir = pm.goalie_badge(korpisalo)
    assert confirmed["label"] == "Opp Wolf · Confirmed" and confirmed["tone"] == "go"
    assert probable["label"] == "Opp Swayman · Probable" and probable["tone"] == "cy"
    assert ir["label"] == "IR / Out" and ir["tone"] == "no"
    # A confirmed listing does not hide an IR flag. The sim will not start him.
    still_out = pm.goalie_badge({
        "sport": "NHL", "market": "Saves", "selection": "Joonas Korpisalo",
        "team": "Boston Bruins",
        "ctx": {"goalies": [{
            "name": "Joonas Korpisalo", "team": "Boston Bruins",
            "status": "confirmed", "out": True, "inj": "Injured Reserve",
        }]},
    })
    assert still_out["tone"] == "no" and "IR / Out" in still_out["label"]
    for status, kind in (("Suspension", "Suspended"), ("Out For Season", "Out"), ("Doubtful", "Doubtful")):
        badge = pm.goalie_badge({
            "sport": "NHL", "market": "Saves", "selection": "Backup",
            "alerts": status,
            "gates": {"Lineup": ("fail", f"Listed {status}")},
        })
        assert badge["tone"] == "no" and badge["label"] == "IR / Out", status
        assert kind in badge["title"]
    # No goalie context: no pill, including on a skater and on other leagues.
    assert pm.goalie_badge({"sport": "NHL", "selection": "Connor McDavid", "market": "Points",
                            "team": "Edmonton Oilers"}) is None
    assert pm.goalie_badge({"sport": "NBA", "selection": "Jayson Tatum", "market": "Points"}) is None
    card = pm.card_html(pm.prepare(mcdavid))
    head = pm.research_head(mcdavid, mcdavid["point"], {"hits": 7, "n": 10, "rate": 0.7})
    assert "pm-pill go" in card and "Opp Wolf · Confirmed" in card
    assert "Opp Wolf · Confirmed" in head and "pm-pills" in head


def test_nba_posted_lineup_and_scratch_badges():
    rows = pm.sample_slate()
    tatum = next(r for r in rows if r["selection"] == "Jayson Tatum" and r["market"] == "Points")
    jokic = next(r for r in rows if r["selection"] == "Nikola Jokic")
    giannis = next(r for r in rows if r["selection"] == "Giannis Antetokounmpo")
    shai = next(r for r in rows if r["selection"] == "Shai Gilgeous-Alexander")
    assert pm.lineup_badge(tatum)["label"] == "Starter lift"
    assert pm.lineup_badge(tatum)["tone"] == "go"
    assert pm.lineup_badge(jokic)["label"] == "Lineup confirmed"
    assert pm.lineup_badge(jokic)["tone"] == "cy"
    assert pm.lineup_badge(giannis)["label"] == "Late scratch"
    assert pm.lineup_badge(giannis)["tone"] == "no"
    assert pm.lineup_badge(shai) is None
    # Live rows only have the lineup gate, not the ESPN dict.
    scratch = pm.lineup_badge({
        "sport": "NBA", "selection": "Jrue Holiday",
        "gates": {"Lineup": ("fail", "Inactive in confirmed lineup")},
    })
    assert scratch["label"] == "Late scratch"
    assert pm.lineup_badge({"sport": "NHL", "selection": "Connor McDavid",
                            "lineup_posted": True}) is None
    html = pm.card_html(pm.prepare(tatum))
    assert "Starter lift" in html and "pm-pill go" in html
    assert "Late scratch" in pm.card_html(pm.prepare(giannis))
    assert "Lineup confirmed" in pm.research_head(jokic, jokic["point"], {})


def test_kalshi_ask_fee_and_net_edge():
    import pricing
    ask = 0.54
    fee = pricing.kalshi_fee(ask)
    sim = 63.4
    row = {"kalshi": {"ask_cents": 54, "action": "YES"}, "price": -110, "book": "FanDuel", "ev": 4.2}
    view = pm.kalshi_view(row, sim_prob=sim)
    assert view["cents"] == 54 and view["implied"] == 54
    assert view["fee_cents"] == fee * 100
    assert abs(view["net"] - (sim - 54 - fee * 100)) < 1e-9
    label = pm.kalshi_label(view)
    assert label == f"Kalshi 54¢ · {view['net']:+.1f}% net"
    no = pm.kalshi_view({"kalshi": {"ask_cents": 46, "action": "NO"}}, sim_prob=55)
    assert pm.kalshi_label(no).startswith("Kalshi NO 46¢") and "net" in pm.kalshi_label(no)
    # Ask on the 0-1 scale, no ask_cents.
    from_ask = pm.kalshi_view({"kalshi": {"ask": ask, "action": "YES"}}, sim_prob=sim)
    assert from_ask["fee_cents"] == view["fee_cents"]
    panel = pm.prices_html(row, sim_prob=sim, compare=True)
    assert "Kalshi YES" in panel and "Implied" in panel and "Taker fee" in panel
    assert "54¢" in panel and "54%" in panel and f"{fee * 100:.0f}¢" in panel
    assert "Net vs sim" in panel and f"{view['net']:+.1f}%" in panel
    moved = pm.prices_html(row, sim_prob=sim, compare=False)
    assert "Taker fee" in moved and "Net vs sim" not in moved and "net" not in moved.lower()
    # No Kalshi price: the book still renders, and the card grows no pill.
    bare = {"selection": "A", "market": "Points", "side": "Over", "point": 10,
            "price": -110, "book": "FanDuel"}
    assert pm.kalshi_view(bare) is None
    assert pm.kalshi_view({"kalshi": {}}) is None
    assert pm.kalshi_view({"kalshi": {"ask_cents": 0}}) is None
    assert pm.kalshi_view({"kalshi": {"ask_cents": 100}}) is None
    assert "Kalshi" not in pm.prices_html(bare, sim_prob=60, compare=True)
    assert "FanDuel" in pm.prices_html(bare, sim_prob=60, compare=True)
    assert "Kalshi" not in pm.card_html(pm.prepare(bare))
    demo = next(r for r in pm.sample_slate() if r["selection"] == "Jayson Tatum" and r["market"] == "Points")
    demo_view = pm.kalshi_view(demo, pm.prepare(demo)["sim"])
    demo_card = pm.card_html(pm.prepare(demo))
    assert f"{demo_view['net']:+.1f}% net" in demo_card
    blob = "\n".join(pm.card_html(pm.prepare(r)) for r in pm.sample_slate())
    assert "Opp Wolf · Confirmed" in blob
    assert "Opp Swayman · Probable" in blob
    assert "IR / Out" in blob
    assert "Starter lift" in blob and "Lineup confirmed" in blob and "Late scratch" in blob
