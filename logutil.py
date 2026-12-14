"""Logging for data calls that used to fail silently.

Failures are also kept in memory so the app can show a stale/failed badge.
The passcode and API keys must never be passed as the message.
"""
import logging
import time

log = logging.getLogger("propsai")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

FAILURES = []


def log_fail(where, exc, level="warning"):
    """Record a caught error. `where` is a short label, not a secret."""
    text = f"{where} failed: {exc}"
    getattr(log, level if level in ("debug", "info", "warning", "error") else "warning")(text)
    if level == "debug":
        return
    FAILURES.append({"where": str(where), "error": str(exc)[:240], "at": time.time()})
    del FAILURES[:-40]


def recent(seconds=3600):
    cut = time.time() - seconds
    return [f for f in FAILURES if f["at"] >= cut]
