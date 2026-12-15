"""Logging for data calls that used to fail silently.

Failures are also kept in memory so the app can show a stale/failed badge.
The passcode and API keys must never be passed as the message.
"""
import logging
import sys
import time

log = logging.getLogger("propsai")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

FAILURES = []


def log_fail(where, exc, level="warning", optional=False):
    """Record a caught error. `where` is a short label, not a secret."""
    if where == "core":  # the generic label tells you nothing: name the function that failed
        try:
            where = f"core.{sys._getframe(1).f_code.co_name}"
        except Exception:
            pass
    text = f"{where} failed: {exc}"
    getattr(log, level if level in ("debug", "info", "warning", "error") else "warning")(text)
    if level == "debug":
        return
    # Optional reads (saved tickets, watchlist-style extras) degrade in
    # place; they must not trip the global "Data stale or failed" banner.
    # Dedupe repeats: the same failing read on every Streamlit rerun used
    # to fill the badge with "40 data calls failed" for ONE broken table.
    key = (str(where), str(exc)[:240], bool(optional))
    status, code, _msg = db_error_info(exc)
    detail = ""
    if status:
        table = getattr(exc, "db_table", None)
        detail = f"HTTP {status}" + (f" {code}" if code else "") + (f" · {table}" if table else "")
    for f in FAILURES:
        if (f["where"], f["error"], bool(f.get("optional"))) == key and time.time() - f["at"] < 3600:
            f["at"] = time.time()
            f["count"] = f.get("count", 1) + 1
            if detail:
                f["detail"] = detail
            return
    FAILURES.append({"where": str(where), "error": str(exc)[:240], "at": time.time(),
                     "count": 1, "optional": bool(optional), "detail": detail})
    del FAILURES[:-40]


def recent(seconds=3600, include_optional=False):
    cut = time.time() - seconds
    return [f for f in FAILURES if f["at"] >= cut
            and (include_optional or not f.get("optional"))]


def db_error_info(exc):
    """(status, code, message) from a Supabase/PostgREST error, no secrets.
    core.sb attaches these; fall back to response body parsing."""
    status = getattr(exc, "status_code", None)
    code = getattr(exc, "db_code", None)
    message = getattr(exc, "db_message", None)
    resp = getattr(exc, "response", None)
    if status is None:
        status = getattr(resp, "status_code", None)
    if message is None and resp is not None:
        try:
            body = resp.json()
            if isinstance(body, dict):
                code = code or body.get("code")
                message = body.get("message") or body.get("hint") or body.get("details")
        except Exception:
            pass
    return status, (str(code) if code else None), (str(message)[:240] if message else str(exc)[:240])


def classify_db_error(exc, what="watchlist", table=None):
    """Accurate phone-readable Supabase diagnosis.

    Key distinction: 401/invalid-api-key means the key itself is wrong.
    403 permission-denied / RLS on ONE table while other tables read fine
    means the key authenticated but lacks table access -- typically an
    anon/publishable key against a table with RLS on and no public policy
    (props_watchlist/props_outcomes are set up that way on purpose), or a
    missing GRANT. Telling the user to re-check an otherwise-working key
    sends them in circles.
    """
    status, code, message = db_error_info(exc)
    msg = (message or "").lower()
    diag = f" [HTTP {status}" + (f" {code}" if code else "") + (f" · {table}" if table else "") + "]" if status else ""
    if status == 400 or code in ("42703", "PGRST204") or "column" in msg and "does not exist" in msg:
        return (f"The {what} table is missing a column this version expects — "
                f"re-run its SQL setup in Supabase's SQL editor.{diag}")
    if status == 404 or code in ("42P01", "PGRST205") or "does not exist" in msg \
            or "could not find the table" in msg or "schema cache" in msg and "table" in msg:
        return (f"The {what} table isn't in Supabase yet — run its SQL setup once "
                f"in Supabase's SQL editor, then reopen the app.{diag}")
    if status == 403 or code in ("42501",) or "permission denied" in msg \
            or "row-level security" in msg or "rls" in msg:
        return (f"Supabase blocked the {what} table specifically (permission/RLS), "
                f"while other tables may still work. This table needs the secret/service-role "
                f"key server-side — if SUPABASE_KEY is the anon/publishable key, swap it for the "
                f"service_role secret in Streamlit secrets (and GitHub Actions secrets).{diag}")
    if status == 401 or "invalid api key" in msg or "invalid jwt" in msg \
            or "jwt expired" in msg or "no api key" in msg:
        return (f"Supabase rejected the key itself — check SUPABASE_URL / SUPABASE_KEY "
                f"in Settings / Streamlit secrets.{diag}")
    return f"Couldn't reach the {what} just now — try again in a minute.{diag}"
