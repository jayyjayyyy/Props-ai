"""One season of MLB per-game sim lines from ESPN, saved as a compressed file.

    python scripts/mlb_espn_season.py 2026 bsim/mlb_history_2026.json.gz

The daily backfill keeps about five weeks of player rows in Supabase, so on opening day
the MLB sim would have no history. This walks every regular-season date of a season,
reads each finished game's summary, keeps only what the sim is built from (the x_ fields
bsim/mlb_espn.py counts from the play-by-play) and writes rows in the props_player_game_logs
shape, so bsim.mlb_espn.logs_from_rows reads them the same way as stored rows. No odds
credits; nothing is written to Supabase. Needs network (run it from GitHub Actions).
"""
import gzip
import json
import os
import sys
import time
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backfill_5wk as B  # noqa: E402

ESPN = "https://site.api.espn.com/apis/site/v2/sports/baseball/mlb"
# Regular season windows (opening day to the last day); games outside type 2 are skipped.
SEASON = {2025: (date(2025, 3, 18), date(2025, 9, 29)), 2026: (date(2026, 3, 25), date(2026, 9, 28))}


def compact(row):
    st = {k: v for k, v in (row.get("stats") or {}).items() if k.startswith("x_")}
    if not st:
        return None
    return {"espn_event_id": row["espn_event_id"], "game_date": str(row["game_date"])[:10],
            "player_id": row["player_id"], "player_name": row["player_name"],
            "team_abbr": row["team_abbr"], "home_away": row["home_away"], "stats": st}


def main(season, out):
    a, b = SEASON[int(season)]
    rows, games, fails, d = [], 0, 0, a
    while d <= b:
        try:
            sb = B.http_get_json(f"{ESPN}/scoreboard", {"dates": d.strftime("%Y%m%d"), "limit": 50})
        except Exception as e:
            print(d, "scoreboard failed:", e)
            fails += 1
            d += timedelta(days=1)
            continue
        for ev in sb.get("events") or []:
            if (ev.get("season") or {}).get("type") not in (2, None):
                continue
            st = ((ev.get("status") or {}).get("type") or {})
            if not st.get("completed"):
                continue
            g = B.game_row("MLB", ev)
            if not g:
                continue
            try:
                s = B.http_get_json(f"{ESPN}/summary", {"event": ev["id"]})
            except Exception as e:
                print(d, ev["id"], "summary failed:", e)
                fails += 1
                continue
            rows += [c for c in (compact(r) for r in B.player_rows("MLB", g, s)) if c]
            games += 1
            time.sleep(0.05)
        print(d, games, "games", len(rows), "rows", fails, "failures", flush=True)
        d += timedelta(days=1)
    with gzip.open(out, "wt") as f:
        json.dump({"season": int(season), "games": games, "failures": fails, "rows": rows}, f,
                  separators=(",", ":"))
    print("wrote", out, games, "games", len(rows), "rows")
    return 0 if games else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
