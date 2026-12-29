"""FastAPI server for the Better Bets PWA.

Run from the repo root:

    uvicorn api.server:app --host 0.0.0.0 --port 8000

Then open http://127.0.0.1:8000
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from api import data
import wave1

ROOT = Path(__file__).resolve().parent.parent
PWA = ROOT / "pwa"

app = FastAPI(title="Better Bets AI", version="wave1")


@app.get("/api/health")
def health():
    return data.health()


@app.get("/api/explore")
def explore(
    sport: str = Query("All"),
    min_bet_score: float | None = None,
    min_hit_rate: float | None = None,
    discrepancy: bool = False,
    sort: str = "bet_score",
    q: str = "",
):
    sport_key = None if sport in ("", "All", "ALL") else sport
    return data.explore_payload(
        sport=sport_key,
        min_bet_score=min_bet_score,
        min_hit_rate=min_hit_rate,
        discrepancy=discrepancy,
        sort=sort,
        query=q,
    )


@app.get("/api/board")
def board(sport: str = Query("All")):
    sport_key = None if sport in ("", "All", "ALL") else sport
    return data.board_payload(sport=sport_key)


@app.get("/api/live")
def live(sport: str = "NBA", slip: str = "", demo: bool = False):
    names = [p.strip() for p in slip.split(",") if p.strip()]
    return data.live_payload(sport=sport, slip_names=names, demo=demo)


@app.get("/api/live/stream")
async def live_stream(sport: str = "NBA", slip: str = "", demo: bool = False):
    names = [p.strip() for p in slip.split(",") if p.strip()]

    async def gen():
        while True:
            payload = data.live_payload(sport=sport, slip_names=names, demo=demo)
            yield f"data: {json.dumps(payload, default=str)}\n\n"
            await asyncio.sleep(data.LIVE_SNAPSHOT_TTL_S)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/tracker")
def tracker():
    return data.tracker_payload()


@app.get("/api/snapshots")
def snapshots(
    sport: str | None = None,
    event_id: str | None = None,
    selection: str | None = None,
    market: str | None = None,
    side: str | None = None,
):
    return data.snapshots_payload(sport=sport, event_id=event_id, selection=selection,
                                  market=market, side=side)


@app.get("/api/parlay")
def parlay(n: int = 3, mode: str = "Standard", stake: float = 10):
    return data.parlay_payload(n=n, mode=mode, stake=stake)


@app.post("/api/tools/bonus")
def tools_bonus(payload: dict):
    quotes = payload.get("hedge_quotes") or []
    if payload.get("hedge_odds") is not None and not quotes:
        quotes = [{"price": payload.get("hedge_odds"), "book": payload.get("hedge_book") or ""}]
    result = wave1.optimal_hedge_pairing(
        payload.get("bonus_amount"), payload.get("bonus_odds"), quotes)
    if not result.get("best") and payload.get("hedge_odds") is not None:
        result["best"] = wave1.bonus_conversion(
            payload.get("bonus_amount"), payload.get("bonus_odds"), payload.get("hedge_odds"))
    return result


@app.post("/api/tools/boost")
def tools_boost(payload: dict):
    fair = payload.get("fair_prob")
    if fair is None and payload.get("price_a") is not None:
        nv = wave1.no_vig_fair(payload.get("price_a"), payload.get("price_b"))
        fair = None if not nv else nv["prob_a"]
        result = wave1.profit_boost_ev(
            fair, payload.get("base_odds") or payload.get("price_a"),
            payload.get("boost_pct"), payload.get("bankroll"),
            payload.get("kelly_mult", 0.25))
        return {"no_vig": nv, "boost": result}
    return wave1.profit_boost_ev(
        fair, payload.get("base_odds"), payload.get("boost_pct"),
        payload.get("bankroll"), payload.get("kelly_mult", 0.25))


@app.post("/api/tools/novig")
def tools_novig(payload: dict):
    return wave1.no_vig_fair(payload.get("price_a"), payload.get("price_b")) or {
        "error": "Need two valid American prices."
    }


@app.get("/")
def index():
    index_path = PWA / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return JSONResponse({"ok": True, "pwa": False})


@app.get("/manifest.json")
def manifest():
    return FileResponse(PWA / "manifest.json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(PWA / "sw.js", media_type="application/javascript")


if PWA.exists():
    app.mount("/pwa", StaticFiles(directory=str(PWA)), name="pwa")
    static_dir = ROOT / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


def main():
    import uvicorn
    uvicorn.run(
        "api.server:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        reload=False,
    )


if __name__ == "__main__":
    main()
