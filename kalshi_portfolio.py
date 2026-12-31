"""Read-only Kalshi portfolio client: fills, positions, settlements, candlesticks.

RSA-PSS (or Ed25519) request signing follows Kalshi Trade API v2. This module
never places, amends, or cancels orders. Credentials come only from environment
variables or Streamlit secrets and are never logged.
"""
from __future__ import annotations

import base64
import json
import math
import os
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

import pricing

API_HOST = "https://api.elections.kalshi.com"
API_PREFIX = "/trade-api/v2"
SETUP_HINT = (
    "Add read-only Kalshi keys to Streamlit secrets or the environment: "
    "KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PEM (or KALSHI_PRIVATE_KEY_PATH). "
    "Use a key with read scope only. This app never places orders."
)
ALLOWED_GET = (
    "/portfolio/fills",
    "/portfolio/positions",
    "/portfolio/settlements",
)
PAGE_LIMIT = 200
MAX_PAGES = 20
_STORE_LOCK = threading.Lock()
_DEFAULT_STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "kalshi_sync.json")


def _secret(name, default=""):
    v = os.environ.get(name)
    if v:
        return v
    try:
        import core
        return core.secret(name, default) or default
    except Exception:
        return default


def _pem_text(raw):
    text = str(raw or "").strip()
    if not text:
        return ""
    if "\\n" in text and "-----BEGIN" in text:
        text = text.replace("\\n", "\n")
    return text


def credentials():
    """(key_id, pem) from env/secrets, or (None, None) when unconfigured.

    Never returns a partial pair. The PEM is not logged.
    """
    key_id = str(_secret("KALSHI_API_KEY_ID") or "").strip()
    pem = _pem_text(_secret("KALSHI_PRIVATE_KEY_PEM"))
    path = str(_secret("KALSHI_PRIVATE_KEY_PATH") or "").strip()
    if not pem and path:
        try:
            with open(path, encoding="utf-8") as fh:
                pem = _pem_text(fh.read())
        except Exception:
            pem = ""
    if key_id and pem and "PRIVATE KEY" in pem:
        return key_id, pem
    return None, None


def configured():
    key_id, pem = credentials()
    return bool(key_id and pem)


def setup_status():
    if configured():
        return {"ok": True, "configured": True, "hint": ""}
    return {"ok": False, "configured": False, "hint": SETUP_HINT}


def _load_private_key(pem):
    from cryptography.hazmat.primitives import serialization
    return serialization.load_pem_private_key(pem.encode("utf-8"), password=None)


def sign_request(pem, timestamp_ms, method, path):
    """Base64 signature of timestamp + METHOD + path (query stripped)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ed25519, padding

    path = str(path or "").split("?", 1)[0]
    method = str(method or "GET").upper()
    message = f"{timestamp_ms}{method}{path}".encode("utf-8")
    key = _load_private_key(pem)
    if isinstance(key, ed25519.Ed25519PrivateKey):
        sig = key.sign(message)
    else:
        sig = key.sign(
            message,
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                        salt_length=padding.PSS.DIGEST_LENGTH),
            hashes.SHA256(),
        )
    return base64.b64encode(sig).decode("ascii")


def auth_headers(method, path, key_id=None, pem=None, now_ms=None):
    if key_id is None or pem is None:
        key_id, pem = credentials()
    if not key_id or not pem:
        raise RuntimeError(SETUP_HINT)
    ts = str(int(now_ms if now_ms is not None else time.time() * 1000))
    path = str(path or "").split("?", 1)[0]
    return {
        "KALSHI-ACCESS-KEY": key_id,
        "KALSHI-ACCESS-TIMESTAMP": ts,
        "KALSHI-ACCESS-SIGNATURE": sign_request(pem, ts, method, path),
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (compatible; BetterBetsAI)",
    }


def _allowed_path(path):
    path = str(path or "").split("?", 1)[0]
    if path.startswith(API_PREFIX):
        rel = path[len(API_PREFIX):] or "/"
    else:
        rel = path
    if rel in ALLOWED_GET:
        return True
    parts = [p for p in rel.split("/") if p]
    # GET /series/{series}/markets/{ticker}/candlesticks
    return (len(parts) == 5 and parts[0] == "series" and parts[2] == "markets"
            and parts[4] == "candlesticks")


def _full_path(path):
    path = str(path or "")
    if path.startswith("http"):
        path = urlparse(path).path
    if not path.startswith("/"):
        path = "/" + path
    if not path.startswith(API_PREFIX):
        path = API_PREFIX + path
    return path.split("?", 1)[0]


class ReadOnlyKalshi:
    """Authenticated GET-only Kalshi portfolio client."""

    def __init__(self, session=None, key_id=None, pem=None, host=API_HOST):
        self.session = session
        self.key_id = key_id
        self.pem = pem
        self.host = host.rstrip("/")

    def _creds(self):
        if self.key_id and self.pem:
            return self.key_id, self.pem
        return credentials()

    def get(self, path, params=None):
        full = _full_path(path)
        if not _allowed_path(full):
            raise RuntimeError("Kalshi portfolio client is read-only and refuses that path.")
        key_id, pem = self._creds()
        if not key_id or not pem:
            raise RuntimeError(SETUP_HINT)
        headers = auth_headers("GET", full, key_id=key_id, pem=pem)
        getter = (self.session or requests).get
        resp = getter(self.host + full, params=params or {}, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def _pages(self, path, list_key, params=None):
        params = dict(params or {})
        params.setdefault("limit", PAGE_LIMIT)
        out, cursor, seen = [], "", set()
        for _ in range(MAX_PAGES):
            if cursor:
                params["cursor"] = cursor
            payload = self.get(path, params=params)
            rows = payload.get(list_key)
            if isinstance(rows, list):
                out.extend(r for r in rows if isinstance(r, dict))
            cursor = payload.get("cursor") if isinstance(payload.get("cursor"), str) else ""
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
        return out

    def fills(self, **params):
        return self._pages("/portfolio/fills", "fills", params)

    def positions(self, **params):
        params = dict(params)
        params.setdefault("count_filter", "position")
        payload_rows = []
        params.setdefault("limit", PAGE_LIMIT)
        cursor, seen = "", set()
        for _ in range(MAX_PAGES):
            q = dict(params)
            if cursor:
                q["cursor"] = cursor
            payload = self.get("/portfolio/positions", params=q)
            rows = payload.get("market_positions")
            if isinstance(rows, list):
                payload_rows.extend(r for r in rows if isinstance(r, dict))
            cursor = payload.get("cursor") if isinstance(payload.get("cursor"), str) else ""
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
        return payload_rows

    def settlements(self, **params):
        return self._pages("/portfolio/settlements", "settlements", params)

    def candlesticks(self, series, ticker, start_ts, end_ts, period_interval=60):
        series = str(series or "").strip()
        ticker = str(ticker or "").strip()
        if not series or not ticker:
            return []
        path = f"/series/{series}/markets/{ticker}/candlesticks"
        payload = self.get(path, params={
            "start_ts": int(start_ts),
            "end_ts": int(end_ts),
            "period_interval": int(period_interval),
        })
        rows = payload.get("candlesticks") or payload.get("candles") or []
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _dollars(v):
    x = _num(v)
    if x is None or x < 0:
        return None
    if x > 1.5:
        x = x / 100.0
    return x if x <= 1 else None


def parse_fill(raw):
    """Normalize one Kalshi fill. Missing ids are dropped."""
    raw = raw if isinstance(raw, dict) else {}
    fill_id = str(raw.get("fill_id") or raw.get("trade_id") or "").strip()
    order_id = str(raw.get("order_id") or "").strip()
    ticker = str(raw.get("ticker") or raw.get("market_ticker") or "").strip()
    if not fill_id or not ticker:
        return None
    side = str(raw.get("outcome_side") or raw.get("side") or "yes").strip().lower()
    action = str(raw.get("action") or "buy").strip().lower()
    yes_px = _dollars(raw.get("yes_price_dollars"))
    if yes_px is None:
        yes_px = _dollars(raw.get("yes_price"))
    no_px = _dollars(raw.get("no_price_dollars"))
    if no_px is None:
        no_px = _dollars(raw.get("no_price"))
    fill_px = yes_px if side != "no" else (no_px if no_px is not None else (
        None if yes_px is None else round(1.0 - yes_px, 4)))
    if fill_px is None or not 0 < fill_px < 1:
        return None
    count = _num(raw.get("count_fp") or raw.get("count") or raw.get("contracts"))
    if count is None or count <= 0:
        return None
    fee = _num(raw.get("fee_cost") or raw.get("fee_cost_dollars") or raw.get("fees"))
    if fee is None:
        fee = 0.0
    if fee > 5:  # cents slipped into a dollars field
        fee = fee / 100.0
    is_taker = raw.get("is_taker")
    if is_taker is None:
        is_taker = str(raw.get("liquidity") or "").lower() != "maker"
    created = raw.get("created_time") or raw.get("created_at")
    if not created and raw.get("ts") is not None:
        try:
            created = datetime.fromtimestamp(int(raw["ts"]), timezone.utc).isoformat()
        except Exception:
            created = None
    series = ticker.split("-")[0]
    return {
        "fill_id": fill_id,
        "order_id": order_id,
        "ticker": ticker,
        "series": series,
        "side": "NO" if side == "no" else "YES",
        "action": action,
        "fill_price": fill_px,
        "fill_cents": round(fill_px * 100.0, 2),
        "contracts": count,
        "fee": max(0.0, fee),
        "is_taker": bool(is_taker),
        "created_time": created,
    }


def parse_position(raw):
    raw = raw if isinstance(raw, dict) else {}
    ticker = str(raw.get("ticker") or "").strip()
    qty = _num(raw.get("position_fp") or raw.get("position"))
    if not ticker or qty is None or abs(qty) < 1e-9:
        return None
    exposure = _num(raw.get("market_exposure_dollars") or raw.get("market_exposure"))
    fees = _num(raw.get("fees_paid_dollars") or raw.get("fees_paid"))
    return {
        "ticker": ticker,
        "series": ticker.split("-")[0],
        "contracts": qty,
        "side": "YES" if qty > 0 else "NO",
        "cost_basis": exposure,
        "fees_paid": fees,
        "realized_pnl": _num(raw.get("realized_pnl_dollars") or raw.get("realized_pnl")),
    }


def parse_settlement(raw):
    raw = raw if isinstance(raw, dict) else {}
    ticker = str(raw.get("ticker") or "").strip()
    if not ticker:
        return None
    revenue = _num(raw.get("revenue_dollars"))
    if revenue is None:
        revenue = _num(raw.get("revenue"))
        if revenue is not None and abs(revenue) > 1.5:
            revenue = revenue / 100.0
    return {
        "ticker": ticker,
        "market_result": raw.get("market_result"),
        "revenue": revenue,
        "fee_cost": _num(raw.get("fee_cost")),
        "settled_time": raw.get("settled_time"),
        "yes_count": _num(raw.get("yes_count_fp") or raw.get("yes_count")),
        "no_count": _num(raw.get("no_count_fp") or raw.get("no_count")),
    }


def american_from_prob(p):
    p = _num(p)
    if p is None or not 0 < p < 1:
        return None
    dec = 1.0 / p
    if dec >= 2:
        return int(round((dec - 1) * 100))
    return int(round(-100 / (dec - 1)))


def fill_to_bet(fill):
    fill = fill if isinstance(fill, dict) else parse_fill(fill)
    if not fill:
        return None
    price = american_from_prob(fill["fill_price"])
    stake = round(fill["contracts"] * fill["fill_price"] + fill["fee"], 4)
    return {
        "pick_key": f"kalshi|{fill['fill_id']}",
        "kalshi_fill_id": fill["fill_id"],
        "kalshi_order_id": fill.get("order_id") or "",
        "kalshi_ticker": fill["ticker"],
        "sport": "",
        "event_id": fill["ticker"],
        "game": fill["ticker"],
        "market": fill["series"],
        "selection": fill["ticker"],
        "side": fill["side"],
        "point": None,
        "price": price,
        "book": "Kalshi",
        "stake": stake,
        "fill_cents": fill["fill_cents"],
        "fill_price": fill["fill_price"],
        "fill_fee": fill["fee"],
        "is_taker": fill["is_taker"],
        "contracts": fill["contracts"],
        "executed_at": fill.get("created_time"),
        "created_at": fill.get("created_time"),
        "result": None,
        "source": "kalshi_sync",
    }


def store_path(path=None):
    return path or os.environ.get("KALSHI_SYNC_PATH") or _DEFAULT_STORE


def load_store(path=None):
    path = store_path(path)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {"fills": [], "positions": [], "settlements": []}
    except Exception:
        return {"fills": [], "positions": [], "settlements": []}


def save_store(data, path=None):
    path = store_path(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with _STORE_LOCK:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)
    return path


def dedupe_fills(existing, incoming):
    """Keep first fill per fill_id, then per order_id+ticker+created_time."""
    out, seen_fill, seen_order = [], set(), set()
    for row in list(existing or []) + list(incoming or []):
        if not isinstance(row, dict):
            continue
        fid = str(row.get("fill_id") or row.get("kalshi_fill_id") or "").strip()
        oid = str(row.get("order_id") or row.get("kalshi_order_id") or "").strip()
        ticker = str(row.get("ticker") or row.get("kalshi_ticker") or "")
        stamp = str(row.get("created_time") or row.get("executed_at") or "")
        order_key = f"{oid}|{ticker}|{stamp}" if oid else ""
        if fid and fid in seen_fill:
            continue
        if order_key and order_key in seen_order:
            continue
        if fid:
            seen_fill.add(fid)
        if order_key:
            seen_order.add(order_key)
        out.append(row)
    return out


def candle_close_cents(candles, side="YES"):
    """Last usable close in cents from candlesticks, or None."""
    last = None
    for c in candles or []:
        if not isinstance(c, dict):
            continue
        block = None
        if str(side).upper() == "NO":
            block = c.get("no_ask") or c.get("price") or c.get("yes_bid")
        else:
            block = c.get("yes_ask") or c.get("price") or c.get("yes_bid")
        close = None
        if isinstance(block, dict):
            close = _dollars(block.get("close") or block.get("close_dollars"))
        else:
            close = _dollars(c.get("close") or c.get("yes_price") or c.get("price"))
        if close is not None and 0 < close < 1:
            last = close
    return None if last is None else round(last * 100.0, 2)


def true_fill_clv(fill_cents, close_cents):
    """Cents of CLV vs the close: close − actual fill. Positive = beat the close."""
    fill = _num(fill_cents)
    close = _num(close_cents)
    if fill is None or close is None:
        return None
    return round(close - fill, 2)


def close_from_snapshots_or_candles(bet, snapshots=None, candles=None):
    bet = bet if isinstance(bet, dict) else {}
    ticker = str(bet.get("kalshi_ticker") or bet.get("ticker") or "")
    for snap in reversed(list(snapshots or [])):
        if not isinstance(snap, dict):
            continue
        sel = str(snap.get("selection") or "")
        if ticker and ticker not in sel and snap.get("event_id") not in (ticker, bet.get("event_id")):
            if snap.get("best_book") != "Kalshi":
                continue
        cents = _num(snap.get("best_price") or snap.get("close_cents"))
        if cents is not None and 0 < cents < 100:
            return cents, "snapshot"
        px = _dollars(snap.get("best_price"))
        if px is not None:
            return round(px * 100.0, 2), "snapshot"
    cents = candle_close_cents(candles, side=bet.get("side") or "YES")
    if cents is not None:
        return cents, "candlestick"
    return None, None


def sell_or_hold(bid, fair_prob, in_game=False, contracts=1.0):
    """Compare live bid minus selling fee against fair value. Advisory only."""
    bid_p = _dollars(bid)
    if bid_p is None:
        cents = _num(bid)
        if cents is not None and 1 < cents < 100:
            bid_p = cents / 100.0
    fair = _num(fair_prob)
    if bid_p is None or fair is None or not 0 < bid_p < 1 or not 0 <= fair <= 1:
        return None
    fee = pricing.kalshi_fee(bid_p, 1.0)
    if fee != fee:
        return None
    sell_net = bid_p - fee
    action = "HOLD" if fair + 1e-12 >= sell_net else "SELL"
    return {
        "action": action,
        "bid": bid_p,
        "bid_cents": round(bid_p * 100.0, 2),
        "sell_fee": fee,
        "sell_fee_cents": round(fee * 100.0, 2),
        "sell_net": sell_net,
        "sell_net_cents": round(sell_net * 100.0, 2),
        "fair_prob": fair,
        "fair_cents": round(fair * 100.0, 2),
        "contracts": contracts,
        "advisory": True,
        "experimental": bool(in_game),
        "label": ("Advisory / experimental — in-game live re-sim"
                  if in_game else "Advisory — pregame board fair value"),
    }


def _board_fair_for_ticker(ticker, rows):
    ticker = str(ticker or "")
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        k = row.get("kalshi") if isinstance(row.get("kalshi"), dict) else {}
        if str(k.get("ticker") or "") == ticker or str(row.get("kalshi_ticker") or "") == ticker:
            p = _num(row.get("prob") or row.get("p_cal") or k.get("model_p") or k.get("fair"))
            if p is not None and p > 1:
                p = p / 100.0
            if p is not None and 0 < p < 1:
                return p, False
    return None, False


def _live_fair_for_ticker(ticker, sport=None):
    """Best-effort live re-sim fair prob. Never raises; experimental."""
    try:
        import bsim.live as live
        import bsim.engine as engine
        game = None
        if hasattr(engine, "game_for"):
            game = engine.game_for(sport or "NBA", ticker)
        if not game:
            return None
        # Live re-sim needs prepared trials; skip rather than invent a number.
        _ = live
        return None
    except Exception:
        return None


def advise_positions(positions, quotes=None, board_rows=None, live_fairs=None):
    quotes = {str(q.get("ticker")): q for q in (quotes or []) if isinstance(q, dict)}
    live_fairs = live_fairs if isinstance(live_fairs, dict) else {}
    out = []
    for pos in positions or []:
        parsed = pos if pos.get("ticker") and "contracts" in pos else parse_position(pos)
        if not parsed:
            continue
        ticker = parsed["ticker"]
        quote = quotes.get(ticker) or {}
        side = parsed["side"]
        bid = quote.get("yes_bid") if side == "YES" else quote.get("no_bid")
        if bid is None:
            bid = quote.get("bid")
        in_game = bool(quote.get("in_game") or live_fairs.get(ticker) is not None)
        fair = live_fairs.get(ticker)
        if fair is None:
            fair, _ = _board_fair_for_ticker(ticker, board_rows)
        if fair is None:
            fair = _live_fair_for_ticker(ticker)
            in_game = in_game or fair is not None
        advice = sell_or_hold(bid, fair, in_game=in_game, contracts=abs(parsed["contracts"]))
        item = dict(parsed)
        item["bid"] = bid
        item["advice"] = advice
        out.append(item)
    return out


def persist_bets_to_supabase(bets):
    """Save new synced fills, and the result of saved ones that have settled since. Returns how many were added."""
    try:
        import core
    except Exception:
        return 0
    if not getattr(core, "SB_ON", False):
        return 0
    try:
        # Every saved row, past Supabase's 1000-row pages. If this read fails, save nothing:
        # guessing "none saved yet" would add every bet a second time.
        saved_rows = core._paged("props_bets", {"select": "id,pick_key,result", "book": "eq.Kalshi",
                                                "order": "id.asc"}, strict=True)
    except Exception as exc:
        core.log_fail("kalshi sync save", exc)
        return 0
    results = {str(r["pick_key"]): r.get("result") for r in saved_rows if r.get("pick_key")}
    saved = 0
    for bet in bets or []:
        key = str(bet.get("pick_key") or "")
        if not key:
            continue
        # These bets have no pick to grade from, so Kalshi's own settlement is their result.
        graded = {"result": bet["result"], "graded_at": bet.get("graded_at")} if bet.get("result") else {}
        if key in results:
            if graded and not results[key]:
                try:
                    core.sb("PATCH", "props_bets", params={"pick_key": f"eq.{key}"}, json=graded)
                    results[key] = bet["result"]
                except Exception as exc:
                    core.log_fail("kalshi sync save", exc)
            continue
        row = {
            "pick_key": key,
            "sport": bet.get("sport") or "NBA",
            "event_id": bet.get("event_id"),
            "game": bet.get("game"),
            "market": bet.get("market"),
            "selection": bet.get("selection"),
            "side": bet.get("side"),
            "point": bet.get("point"),
            "price": bet.get("price"),
            "book": "Kalshi",
            "stake": bet.get("stake"),
            "executed_at": bet.get("executed_at"),
            "kalshi_fill_id": bet.get("kalshi_fill_id"),
            "kalshi_order_id": bet.get("kalshi_order_id"),
            "kalshi_ticker": bet.get("kalshi_ticker"),
            "fill_cents": bet.get("fill_cents"),
            "fill_fee": bet.get("fill_fee"),
            "is_taker": bet.get("is_taker"),
            **graded,
        }
        try:
            try:
                core.sb("POST", "props_bets", prefer="return=minimal", json=[row])
            except Exception as exc:
                if not getattr(core, "_missing_column", lambda e: False)(exc):
                    raise
                slim = {k: v for k, v in row.items() if k in (
                    "pick_key", "sport", "event_id", "game", "market", "selection",
                    "side", "point", "price", "book", "stake", "executed_at", "result", "graded_at")}
                core.sb("POST", "props_bets", prefer="return=minimal", json=[slim])
            saved += 1
            results[key] = bet.get("result")
        except Exception as exc:
            core.log_fail("kalshi sync save", exc)
    return saved


def sync(client=None, store=None, persist=True):
    """Pull fills/positions/settlements and merge into the local store.

    Unconfigured credentials return a setup hint and never raise.
    """
    status = setup_status()
    if not status["configured"] and client is None:
        return {
            "ok": False,
            "configured": False,
            "hint": SETUP_HINT,
            "added": 0,
            "fills": [],
            "positions": [],
            "settlements": [],
            "bets": [],
        }
    client = client or ReadOnlyKalshi()
    try:
        raw_fills = client.fills()
        raw_pos = client.positions()
        raw_set = client.settlements()
    except Exception as exc:
        from logutil import redact
        return {
            "ok": False,
            "configured": True,
            "hint": "Kalshi sync failed. " + redact(exc)[:180],
            "added": 0,
            "fills": [],
            "positions": [],
            "settlements": [],
            "bets": [],
        }
    fills = [f for f in (parse_fill(r) for r in raw_fills) if f]
    positions = [p for p in (parse_position(r) for r in raw_pos) if p]
    settlements = [s for s in (parse_settlement(r) for r in raw_set) if s]
    prev = load_store(store)
    merged = dedupe_fills(prev.get("fills") or [], fills)
    added = max(0, len(merged) - len(prev.get("fills") or []))
    bets = [b for b in (fill_to_bet(f) for f in merged) if b]
    settled_by = {s["ticker"]: s for s in settlements}
    for bet in bets:
        st = settled_by.get(bet.get("kalshi_ticker"))
        if not st:
            continue
        result = str(st.get("market_result") or "").lower()
        side = str(bet.get("side") or "YES").lower()
        if result in ("yes", "no"):
            bet["result"] = "win" if result == side else "loss"
            bet["settled_payout"] = st.get("revenue")
            bet["graded_at"] = st.get("settled_time") or datetime.now(timezone.utc).isoformat()
    data = {
        "fills": merged,
        "positions": positions,
        "settlements": settlements,
        "bets": bets,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    save_store(data, store)
    db_saved = persist_bets_to_supabase(bets) if persist else 0
    return {
        "ok": True,
        "configured": True,
        "hint": "",
        "added": added,
        "db_saved": db_saved,
        "fills": merged,
        "positions": positions,
        "settlements": settlements,
        "bets": bets,
    }


def clv_for_bets(bets, snapshots=None, client=None, commence_by_ticker=None):
    """True-fill CLV rows. Uses candlesticks when a snapshot close is missing."""
    commence_by_ticker = commence_by_ticker or {}
    client = client
    out = []
    for bet in bets or []:
        if not isinstance(bet, dict):
            continue
        fill_cents = bet.get("fill_cents")
        close, source = close_from_snapshots_or_candles(bet, snapshots=snapshots)
        if close is None and client is not None:
            ticker = str(bet.get("kalshi_ticker") or "")
            series = ticker.split("-")[0] if ticker else ""
            start = commence_by_ticker.get(ticker) or bet.get("commence_time")
            try:
                if start:
                    end_dt = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
                    end_ts = int(end_dt.timestamp())
                else:
                    end_ts = int(time.time())
                start_ts = end_ts - 6 * 3600
                candles = client.candlesticks(series, ticker, start_ts, end_ts, 60)
                close, source = close_from_snapshots_or_candles(bet, candles=candles)
            except Exception:
                close, source = None, None
        clv = true_fill_clv(fill_cents, close)
        out.append({
            "fill_id": bet.get("kalshi_fill_id"),
            "ticker": bet.get("kalshi_ticker"),
            "fill_cents": fill_cents,
            "close_cents": close,
            "clv_cents": clv,
            "close_source": source,
            "is_taker": bet.get("is_taker"),
            "fill_fee": bet.get("fill_fee"),
        })
    vals = [r["clv_cents"] for r in out if r.get("clv_cents") is not None]
    return {
        "rows": out,
        "n": len(vals),
        "avg": (sum(vals) / len(vals)) if vals else None,
        "beat": (sum(v > 0 for v in vals) / len(vals)) if vals else None,
    }
