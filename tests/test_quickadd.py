"""Quick-add paste, saved views, favorites pin.

- quickadd.parse_paste: book/app slip shapes parse offline; stake and
  total odds picked up; unreadable lines returned, never dropped.
- quickadd favorites: toggle/parse/is_favorite/favorites_first.
- quickadd saved views: upsert/delete/parse validation, view snapshot
  keeps only filter keys.
- app.py wiring: quick-add expander in Parlay, pin in card More menu,
  saved views in sidebar, favorites in Settings.
Run: python tests/test_quickadd.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import quickadd as q  # noqa: E402

# --- paste parsing: the shapes Justin actually copies ---
p = q.parse_paste("LeBron James over 25.5 points -110\n"
                  "Celtics -3.5 -110\n"
                  "Jokic 10+ rebounds -150")
assert [(l["player"] or l["team"], l["market"], l["side"], l["line"], l["odds"])
        for l in p["legs"]] == [
    ("LeBron James", "Points", "Over", 25.5, -110),
    ("Celtics", "Spread", "Celtics", -3.5, -110),
    ("Jokic", "Rebounds", "Over", 9.5, -150)], p
assert p["unparsed"] == []

# The app's own Copy slip round-trips.
p = q.parse_paste(
    "3-leg parlay\n"
    "1. LeBron James Points Over 25.5 — -110 · FanDuel · LAL @ BOS\n"
    "2. Boston Celtics Moneyline — -150 · DraftKings · LAL @ BOS\n"
    "3. Jayson Tatum Rebounds Over 8.5 — +105 · BetMGM\n"
    "Total odds: +650\nStake: $10.00 · pays $75.00\n"
    "App chance all hit: 22.0%")
assert len(p["legs"]) == 3 and p["unparsed"] == [], p
assert p["parlay_odds"] == 650 and p["stake"] == 10.0
assert p["legs"][1]["market"] == "Moneyline" and p["legs"][1]["odds"] == -150

p = q.parse_paste("Celtics ML -150; Lakers/Celtics over 224.5 -110; "
                  "Mahomes anytime TD +120")
assert [l["market"] for l in p["legs"]] == ["Moneyline", "Game Total",
                                            "Anytime TD"], p

p = q.parse_paste("• Tatum o27.5 pts (-115)\n"
                  "• Jokic under 9.5 assists +100\n$25 to win $140")
assert [(l["market"], l["side"], l["odds"]) for l in p["legs"]] == [
    ("Points", "Over", -115), ("Assists", "Under", 100)], p
assert p["stake"] == 25.0

p = q.parse_paste("Chiefs +3.5 (-105)\nCeltics -150\n"
                  "Patrick Mahomes over 265.5 passing yards -115\n"
                  "some gibberish")
assert [(l["market"], l["line"]) for l in p["legs"]] == [
    ("Spread", 3.5), ("Moneyline", None), ("Pass Yds", 265.5)], p
assert p["unparsed"] == ["some gibberish"]  # surfaced, not dropped

assert q.parse_paste("")["legs"] == []
assert q.parse_paste(None)["unparsed"] == []
assert q.leg_label({"player": "Tatum", "market": "Points", "side": "Over",
                    "line": 27.5, "odds": -115}) == "Tatum Points Over 27.5 (-115)"
assert q.leg_label({"team": "Celtics", "market": "Spread", "side": "Celtics",
                    "line": -3.5, "odds": None}) == "Celtics Spread -3.5"

# --- favorites ---
favs = q.parse_favorites('{"players": ["Jayson Tatum", "jayson tatum"],'
                         ' "teams": ["Celtics"], "junk": 1}')
assert favs == {"players": ["Jayson Tatum"], "teams": ["Celtics"]}
assert q.parse_favorites("not json") == {"players": [], "teams": []}
assert q.parse_favorites(None) == {"players": [], "teams": []}

favs, pinned = q.toggle_favorite(favs, "players", "LeBron James")
assert pinned and "LeBron James" in favs["players"]
favs, pinned = q.toggle_favorite(favs, "players", "lebron james")
assert not pinned and "LeBron James" not in favs["players"]

assert q.is_favorite({"selection": "Jayson Tatum"}, favs)
assert q.is_favorite({"selection": "Boston Celtics", "side": "Boston Celtics"},
                     favs)  # "Celtics" pin matches full team name
assert q.is_favorite({"selection": "Jayson Tatum", "away": "Boston Celtics"},
                     {"players": [], "teams": ["Boston Celtics"]})
assert not q.is_favorite({"selection": "LeBron James", "away": "Lakers"}, favs)
assert not q.is_favorite({}, favs)

rows = [{"selection": "A"}, {"selection": "Jayson Tatum"}, {"selection": "B"}]
assert [r["selection"] for r in q.favorites_first(rows, favs)] == [
    "Jayson Tatum", "A", "B"]  # stable inside each group
assert q.favorites_first(rows, {"players": [], "teams": []}) == rows
assert q.favorites_json(favs) and q.parse_favorites(q.favorites_json(favs)) == favs

# --- saved views ---
views = q.upsert_view([], "NBA plays", {
    "sport": "NBA", "profile": "justin", "min_prob": 70, "alts": True,
    "markets": {"NBA:justin": ["player_points"]}, "evil": "x",
    "stale_min": "30"})
assert views == [{"name": "NBA plays", "settings": {
    "sport": "NBA", "profile": "justin", "min_prob": 70.0, "alts": True,
    "markets": {"NBA:justin": ["player_points"]}, "stale_min": 30.0}}], views
views = q.upsert_view(views, "nba plays", {"sport": "NHL"})  # overwrite
assert len(views) == 1 and views[0]["settings"] == {"sport": "NHL"}
views = q.upsert_view(views, "  ", {"sport": "NBA"})  # no name: no-op
assert len(views) == 1
assert q.delete_view(views, "NBA Plays") == []
assert q.parse_views("garbage") == []
assert q.parse_views([{"name": "x", "settings": {"nope": 1}}]) == []
assert q.parse_views(q.views_json(views)) == views
snap = q.view_settings({"sport": "NFL", "your_book": "FanDuel",
                        "density": "compact", "min_prob": float("nan")})
assert snap == {"sport": "NFL", "density": "compact"}, snap

# --- app wiring ---
app = open(os.path.join(ROOT, "app.py")).read()
assert "quickadd_ui()" in app.split("def parlay_tab")[1].split("def _american_int")[0]
assert "📋 Quick-add — paste a slip" in app
assert "Confirm the legs" in app and "➕ Add to parlay" in app
assert "💾 Save as ticket" in app
assert "_toggle_pin" in app and "📌 Pin" in app
assert "💾 Saved views" in app and "pending_view" in app
assert "📌 Pinned players & teams" in app
# View-controlled filter widgets are keyed so applying a view moves them.
for k in ("f_min_prob", "f_h2h", "f_alts", "f_sharp", "f_exchanges",
          "f_stale", "f_density"):
    assert f'key="{k}"' in app, k
ci = open(os.path.join(ROOT, "docs", "CI_PASTE_IN.md")).read()
assert "tests/run_all.py" in ci and "quickadd.py" in ci   # run_all picks up this file by itself

print("test_quickadd: all passed")
