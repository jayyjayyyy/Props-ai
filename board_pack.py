"""Board payload compaction (stored rows v2), moved out of core.py.

core.py re-exports everything here, so core.pack_board_rows and
core.unpack_board_rows keep working for every caller.
"""
import base64
import copy
import json
import zlib

from pricing import fmt_odds


def _exchanges():
    """Exchange books (no fixed price list), read from core so there is one list."""
    import core
    return core.EXCHANGES


# A saved NBA board is ~1-1.6 MB of row JSON: every row repeats the
# game's identity fields, every book_lines entry repeats its six keys,
# and prices/book_probs repeat book names as dict keys. save_board now
# stores a compact v2 envelope in the same jsonb column:
#   {"v": 2, "c": {per-board constants}, "r": [compact rows]}
# Constants are hoisted only when EVERY row carries the identical
# value; book_lines/prices/book_probs/profile+model checks become
# positional arrays; fields that exactly duplicate a derivable value
# (player/team == selection, best odds == fmt(price), prob mirrors,
# prices/book_probs fully derivable from book_lines) are dropped and
# recorded in a one-char-per-field "_d" code so rehydration is exact,
# never guessed. unpack_board_rows() restores the exact row dicts
# every consumer (cards, grading, alerts, learning) already expects,
# and passes old-format list boards through untouched, so boards saved
# before this change load and grade exactly as before. The live gv
# rows are never mutated: packing works on the JSON round-tripped copy.
_BOARD_CONST_KEYS = ("game", "time", "sport", "event_id", "home", "away",
                     "commence", "_board_pulled_at", "_injury_at")
_BOOK_LINE_KEYS = ("book", "line", "price", "fair", "converted", "sharp")
_PROFILE_CHECK_KEYS = ("status", "label", "detail")
_MODEL_CHECK_KEYS = ("key", "label", "prob", "n", "detail")


def _derived_prices(book_lines, point):
    """prices dict exactly as analyze() built it, from exact book_lines."""
    out = {}
    for b in book_lines or []:
        if not isinstance(b, dict) or b.get("converted"):
            continue
        if b.get("line") != point:
            continue
        book = b.get("book")
        if not isinstance(book, str) or book.lower() in _exchanges():
            continue
        out[book] = b.get("price")
    return out


def _derived_book_probs(book_lines):
    out = {}
    for b in book_lines or []:
        if isinstance(b, dict) and isinstance(b.get("book"), str) \
                and isinstance(b.get("fair"), (int, float)):
            out[b["book"].lower()] = round(b["fair"] / 100, 4)
    return out


def pack_board_rows(rows):
    """Compact JSON-safe board rows for storage. Input must already be
    JSON round-tripped (save_board does that); returns the v2 envelope,
    or the rows unchanged when they are not a list of dicts."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return rows
    const = {}
    if rows:
        for k in _BOARD_CONST_KEYS:
            if all(k in r for r in rows) \
                    and all(r[k] == rows[0][k] for r in rows):
                const[k] = rows[0][k]
    packed = []
    pc_table, pc_index = [], {}
    for r in rows:
        out = {k: v for k, v in r.items() if k not in const}
        dropped = ""
        bl = out.get("book_lines")
        if isinstance(bl, list) and bl and all(
                isinstance(b, dict) and set(b) == set(_BOOK_LINE_KEYS)
                for b in bl):
            # prices/book_probs are dropped only when they are EXACTLY
            # what book_lines re-derives; otherwise they ride as arrays.
            if isinstance(out.get("prices"), dict) \
                    and out["prices"] == _derived_prices(bl, out.get("point")):
                del out["prices"]
                dropped += "P"
            if isinstance(out.get("book_probs"), dict) and out["book_probs"] \
                    and out["book_probs"] == _derived_book_probs(bl):
                del out["book_probs"]
                dropped += "B"
            out["book_lines"] = [[b["book"], b["line"], b["price"], b["fair"],
                                  (1 if b["converted"] else 0)
                                  + (2 if b["sharp"] else 0)] for b in bl]
        if isinstance(out.get("prices"), dict):
            out["prices"] = [[k, v] for k, v in out["prices"].items()]
        if isinstance(out.get("book_probs"), dict):
            out["book_probs"] = [[k, v] for k, v in out["book_probs"].items()]
        pc = out.get("profile_checks")
        if isinstance(pc, list) and pc and all(isinstance(c, dict) for c in pc):
            # The same check (Kalshi ask, data freshness, ...) repeats on
            # most rows of a board: keep each distinct one once in the
            # board's table and point to it.
            idx = []
            for c in pc:
                key = json.dumps(c, sort_keys=True)
                if key not in pc_index:
                    pc_index[key] = len(pc_table)
                    pc_table.append(c)
                idx.append(pc_index[key])
            del out["profile_checks"]
            out["_pc"] = idx
        model = out.get("model")
        if isinstance(model, dict):
            checks = model.get("checks")
            if isinstance(checks, list) and checks and all(
                    isinstance(c, dict) and set(c) == set(_MODEL_CHECK_KEYS)
                    for c in checks):
                out["model"] = {**model, "checks": [
                    [c[k] for k in _MODEL_CHECK_KEYS] for c in checks]}
        if out.get("player/team") is not None \
                and out.get("player/team") == out.get("selection"):
            del out["player/team"]
            dropped += "p"
        if isinstance(out.get("price"), (int, float)) \
                and out.get("best odds") == fmt_odds(out["price"]):
            del out["best odds"]
            dropped += "b"
        if "prob_market" in out and out.get("prob_market") == out.get("market_prob") \
                and "market_prob" in out:
            del out["prob_market"]
            dropped += "m"
        if "true_prob" in out and out.get("true_prob") == out.get("prob") \
                and "prob" in out:
            del out["true_prob"]
            dropped += "t"
        if "prob_canonical" in out \
                and out.get("prob_canonical") == out.get("prob") \
                and "prob" in out:
            del out["prob_canonical"]
            dropped += "c"
        if dropped:
            out["_d"] = dropped
        packed.append(out)
    env = {"v": 2, "c": const, "r": packed}
    if pc_table:
        env["pc"] = pc_table
    return env


# v3: the v2 envelope, zlib-compressed and base64'd into one string:
#   {"v": 3, "z": "<base64 zlib of the v2 JSON>"}
# A real NBA board (Dec 20) was 4.3 MB of v2 JSON and 0.5 MB as v3, so
# the database has ~8x less to send and Tonight opens that much faster
# (and reading several boards no longer brushes the 8 s statement
# limit). Decompressing + parsing is faster than parsing the plain
# JSON. Every reader goes through unpack_board_rows, and v2 / list
# boards saved before this still load exactly as before.
BOARD_ZLIB_LEVEL = 6


def compress_board_rows(env):
    """v2 envelope -> v3 compressed envelope. Anything that isn't a v2
    envelope (a plain list from pack_board_rows' passthrough) is left
    as is, so nothing un-packable is ever hidden inside a blob."""
    if not isinstance(env, dict) or env.get("v") != 2:
        return env
    raw = json.dumps(env, separators=(",", ":"), ensure_ascii=False)
    z = zlib.compress(raw.encode("utf-8"), BOARD_ZLIB_LEVEL)
    return {"v": 3, "z": base64.b64encode(z).decode("ascii")}


def _decompress(stored):
    try:
        out = json.loads(zlib.decompress(base64.b64decode(stored["z"])).decode("utf-8"))
    except Exception:
        return None
    return out if isinstance(out, (dict, list)) else None


def _copier(c):
    """How to give a row its own copy of a shared check. Checks are flat dicts,
    where a plain copy is just as separate as a deep one and about 15x faster
    (deep copies were most of the time it took to open a saved board)."""
    if isinstance(c, dict) and not any(isinstance(v, (dict, list)) for v in c.values()):
        return dict
    return copy.deepcopy


def unpack_board_rows(stored):
    """Exact inverse of pack_board_rows (and compress_board_rows).
    Old-format boards (a plain list of row dicts) pass through
    untouched; malformed payloads degrade to an empty board instead of
    crashing a load or a grade."""
    if isinstance(stored, dict) and stored.get("v") == 3 \
            and isinstance(stored.get("z"), str):
        stored = _decompress(stored)
        if isinstance(stored, dict) and stored.get("v") == 3:
            return []  # never nest
    if isinstance(stored, list):
        return stored
    if not isinstance(stored, dict) or stored.get("v") != 2 \
            or not isinstance(stored.get("r"), list):
        return []
    const = stored.get("c") if isinstance(stored.get("c"), dict) else {}
    pc_table = stored.get("pc") if isinstance(stored.get("pc"), list) else []
    own = [_copier(c) for c in pc_table]
    rows = []
    for packed in stored["r"]:
        if not isinstance(packed, dict):
            continue
        r = {**const, **packed}
        dropped = r.pop("_d", "") or ""
        if "_pc" in r:
            ix = r.pop("_pc")
            if isinstance(ix, list) and all(isinstance(i, int) and 0 <= i < len(pc_table)
                                            for i in ix):
                r["profile_checks"] = [own[i](pc_table[i]) for i in ix]
        bl = r.get("book_lines")
        if isinstance(bl, list) and bl and all(
                isinstance(b, list) and len(b) == 5 for b in bl):
            r["book_lines"] = [
                {"book": b[0], "line": b[1], "price": b[2], "fair": b[3],
                 "converted": bool(b[4] & 1) if isinstance(b[4], int) else False,
                 "sharp": bool(b[4] & 2) if isinstance(b[4], int) else False}
                for b in bl]
        if isinstance(r.get("prices"), list):
            r["prices"] = {k: v for k, v in r["prices"]
                           if isinstance(k, str)} \
                if all(isinstance(p, list) and len(p) == 2
                       for p in r["prices"]) else {}
        if isinstance(r.get("book_probs"), list):
            r["book_probs"] = {k: v for k, v in r["book_probs"]
                               if isinstance(k, str)} \
                if all(isinstance(p, list) and len(p) == 2
                       for p in r["book_probs"]) else {}
        pc = r.get("profile_checks")
        if isinstance(pc, list) and pc and all(
                isinstance(c, list) and len(c) == len(_PROFILE_CHECK_KEYS)
                for c in pc):
            r["profile_checks"] = [dict(zip(_PROFILE_CHECK_KEYS, c))
                                   for c in pc]
        model = r.get("model")
        if isinstance(model, dict):
            checks = model.get("checks")
            if isinstance(checks, list) and checks and all(
                    isinstance(c, list) and len(c) == len(_MODEL_CHECK_KEYS)
                    for c in checks):
                r["model"] = {**model, "checks": [
                    dict(zip(_MODEL_CHECK_KEYS, c)) for c in checks]}
        if "P" in dropped:
            r["prices"] = _derived_prices(r.get("book_lines"), r.get("point"))
        if "B" in dropped:
            r["book_probs"] = _derived_book_probs(r.get("book_lines"))
        if "p" in dropped:
            r["player/team"] = r.get("selection")
        if "b" in dropped:
            r["best odds"] = fmt_odds(r.get("price"))
        if "m" in dropped:
            r["prob_market"] = r.get("market_prob")
        if "t" in dropped:
            r["true_prob"] = r.get("prob")
        if "c" in dropped:
            r["prob_canonical"] = r.get("prob")
        rows.append(r)
    return rows
