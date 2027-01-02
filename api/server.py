"""FastAPI server for the Better Bets PWA.

Run from the repo root:

    uvicorn api.server:app --host 0.0.0.0 --port 8000

Then open http://127.0.0.1:8000
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from urllib.parse import parse_qs

from fastapi import FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from api import data
from api.rate_limit import SlidingWindowLimiter
import ui_auth
import wave1

ROOT = Path(__file__).resolve().parent.parent
PWA = ROOT / "pwa"

# The app is currently a single-process FastAPI service. Keep read traffic
# generous for normal polling, but bound expensive/API-driven bursts.
_API_LIMITER = SlidingWindowLimiter(window_seconds=60, max_clients=10000)
_API_GET_LIMIT = 120
_API_WRITE_LIMIT = 30

app = FastAPI(title="Better Bets AI", version="wave1")

LOGIN = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Better Bets AI</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<body style="font-family:system-ui;background:#070B14;color:#F4F8FF;padding:48px 24px;max-width:360px;margin:auto">
<h1 style="font-size:24px">Better Bets AI</h1><p role="alert">%s</p>
<form method="post" action="/login"><label>Passcode<br><input name="code" type="password" required autofocus
 autocomplete="current-password" style="font-size:18px;padding:12px;width:100%%;box-sizing:border-box;margin:8px 0 16px"></label>
<button style="font-size:18px;padding:12px 24px">Unlock</button></form></body></html>"""


def _locked(cookie):
    """True when this is real data and the visitor hasn't entered the app's passcode (ui_auth, same as Streamlit).
    With no APP_PIN set nobody gets in; sample data and APP_LOCK = "off" stay open."""
    if not data.supabase_on() or data.demo_forced() or ui_auth.lock_off():
        return False
    return not ui_auth.token_ok(cookie or "", ui_auth._remember_key())


@app.middleware("http")
async def passcode(request: Request, call_next):
    path = request.url.path
    # Health is used by uptime monitoring and remains cheap/public. Login has
    # its own stricter failed-passcode lockout in ui_auth._wait().
    if path.startswith("/api/") and path != "/api/health" and request.method != "OPTIONS":
        client_ip = request.client.host if request.client else "unknown"
        limit = _API_GET_LIMIT if request.method in ("GET", "HEAD") else _API_WRITE_LIMIT
        allowed, retry_after, remaining = _API_LIMITER.allow(
            (client_ip, "read" if limit == _API_GET_LIMIT else "write"), limit)
        if not allowed:
            return JSONResponse(
                {"error": "Rate limit exceeded. Please slow down.",
                 "retry_after": retry_after},
                status_code=429,
                headers={"Retry-After": str(retry_after),
                         "Cache-Control": "no-store"},
            )
    # The page's look and icons hold no bets, and the phone needs them to open the app.
    if path in ("/login", "/manifest.json", "/sw.js") or path.startswith(("/pwa/", "/static/")) \
            or not await run_in_threadpool(_locked, request.cookies.get(ui_auth.COOKIE)):
        return await call_next(request)
    if path == "/":
        return HTMLResponse(LOGIN % "Enter your passcode.", status_code=401, headers={"Cache-Control": "no-store"})
    return JSONResponse({"error": "Locked. Enter the passcode."}, status_code=401)


@app.post("/login")
async def login(request: Request):
    who = request.client.host if request.client else "unknown"
    code = parse_qs((await request.body())[:1000].decode("utf-8", "replace")).get("code", [""])[0]
    key = await run_in_threadpool(ui_auth._remember_key)
    # No await from here to the count below: guesses sent together must each see the ones before them.
    if ui_auth._wait(who):
        return HTMLResponse(LOGIN % "Too many tries. Wait 15 minutes.", status_code=429)
    if not key:
        return HTMLResponse(LOGIN % "Can't unlock: APP_PIN isn't set, or the database can't be reached.", status_code=503)
    if not ui_auth.pin_ok(code):
        ui_auth._FAILS.setdefault(who, []).append(time.time())
        return HTMLResponse(LOGIN % "That passcode didn't work.", status_code=401)
    ui_auth._FAILS.pop(who, None)
    reply = RedirectResponse("/", status_code=303)
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    reply.set_cookie(ui_auth.COOKIE, ui_auth.make_token(key), max_age=ui_auth.REMEMBER_DAYS * 86400,
                     httponly=True, samesite="lax", secure=https)
    return reply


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
            payload = await run_in_threadpool(data.live_payload, sport, names, demo)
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
        return FileResponse(index_path, headers={"Cache-Control": "no-cache"})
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
