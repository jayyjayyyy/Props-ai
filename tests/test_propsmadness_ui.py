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


def test_quick_filters_follow_gate_goalie_lineup_and_kalshi_signals():
    rows = pm.sample_slate()
    gates = pm.filter_board(rows, five_gate=True)
    assert gates
    assert all(pm.passes_five_gates(c["row"]) for c in gates)
    blocked = {"RJ Barrett", "Auston Matthews", "Joonas Korpisalo", "Giannis Antetokounmpo"}
    assert blocked.isdisjoint({c["row"]["selection"] for c in gates})
    # A missing gate, or any gate that is not pass, is not a 5-gate play.
    assert pm.passes_five_gates({}) is False
    assert pm.passes_five_gates({"gates": {"Lineup": ("pass", ""), "Price": ("fail", "")}}) is False

    confirmed = pm.filter_board(rows, confirmed=True)
    names = {c["row"]["selection"] for c in confirmed}
    assert names == {"Connor McDavid", "Jayson Tatum", "Nikola Jokic"}
    assert all(pm.confirmed_listing(c["row"]) for c in confirmed)
    probable = next(r for r in rows if r["selection"] == "Auston Matthews")
    scratched = next(r for r in rows if r["selection"] == "Giannis Antetokounmpo")
    assert pm.confirmed_listing(probable) is False
    assert pm.confirmed_listing(scratched) is False

    plus = pm.filter_board(rows, kalshi_ev=True)
    assert plus
    assert all(pm.kalshi_plus(c["row"], c["sim"]) for c in plus)
    short = {"selection": "A", "market": "Points", "side": "Over", "point": 10,
             "price": -110, "sport": "NBA", "sim": {"prob": 40},
             "kalshi": {"ask_cents": 70, "action": "YES"}}
    rich = dict(short, sim={"prob": 80})
    assert pm.filter_board([short], kalshi_ev=True) == []
    assert pm.kalshi_plus(rich)
    assert pm.filter_board([rich], kalshi_ev=True)
    # Chips stack with the league filter.
    nba = pm.filter_board(rows, league="NBA", confirmed=True)
    assert nba and all(c["row"]["sport"] == "NBA" for c in nba)
    assert all(c["row"]["selection"] != "Connor McDavid" for c in nba)
    labels = [label for _, label in pm.QUICK_FILTERS]
    assert labels == ["5-Gate plays", "Confirmed goalies / lineups", "+EV Kalshi"]


def test_active_filter_count_ignores_defaults_and_search():
    assert pm.active_filter_count() == 0
    assert pm.active_filter_count(league="All", window="L10", min_hit=0, grade="Any",
                                  odds="Any", sort="Hit rate", favorites_only=False,
                                  query="tatum") == 0
    assert pm.active_filter_count(league="NBA", grade="A or better") == 2
    assert pm.active_filter_count(window="L5", odds="Plus money", favorites_only=True) == 3
    assert pm.active_filter_count(min_hit=60, sort="Sim edge") == 2
    assert pm.active_filter_count(query="mcdavid") == 0


def test_profit_svg_has_axes_fill_baseline_and_callouts():
    stats = pm.tracker_stats(pm.sample_bets())
    curve = stats["curve"]
    svg = pm.profit_svg(curve)
    assert svg.startswith('<div class="pm-profit">')
    height = int(svg.split('viewBox="0 0 360 ')[1].split('"')[0])
    assert height > 92
    assert "#131B2E" in svg and "#0B1020" in svg and "#F5B731" in svg
    assert 'class="zero"' in svg
    assert "$0" in svg
    assert pm._money(max(curve)) in svg
    assert pm._money(min(curve)) in svg
    assert "$+" not in svg and "$-" not in svg
    assert svg.count('class="bet"') == len(curve)
    assert "Bet 1 ·" in svg and f"Bet {len(curve)} ·" in svg
    assert 'class="xlab"' in svg and ">1</text>" in svg and f">{len(curve)}</text>" in svg
    assert 'class="fill"' in svg
    assert 'class="call"' in svg
    mixed = pm.profit_svg([12.5, -4.0, 3.0, -8.25])
    assert mixed.count('class="fill"') >= 2
    assert "#10E8A0" in mixed and "#FF5C7C" in mixed
    assert pm.profit_svg([1]) == ""
    assert pm.profit_svg([]) == ""
    title = pm.research_bar_title(
        {"selection": "Jayson Tatum", "side": "Over", "point": 27.5, "market": "Points"}, 28)
    assert title == "Jayson Tatum · Over 28 Points"


def test_explore_mobile_flow_is_wired_in_the_handlers():
    app = _src("app.py")
    css = pm.CSS
    opened = app[app.index("def _pm_open_row"):app.index("def _pm_close_row")]
    closed = app[app.index("def _pm_close_row"):app.index("def _pm_track_row")]
    assert "pm_scroll_top" in opened and "pm_scroll_top" in closed
    assert "scrollTop" in app and "stMain" in app
    research = app[app.index("def _pm_research"):app.index("def _pm_tracker")]
    assert "pm_backbar" in research and "← Board" in research
    assert "research_bar_title" in research
    filters = app[app.index("def _pm_filters"):app.index("def _pm_quick")]
    assert "st.popover" in filters and "Filters ({active})" in filters
    assert "active_filter_count" in filters and "_pm_filter_fields" in filters
    board = app[app.index("def _pm_board"):app.index("def _pm_nudge_line")]
    assert "_pm_quick()" in board and "QUICK_FILTERS" in app
    assert "five_gate" in board and "confirmed" in board and "kalshi_ev" in board
    assert "max-content" in css and "pm_backbar" in css and "pm-profit" in css
    assert "flex: 1 1 0" not in css
