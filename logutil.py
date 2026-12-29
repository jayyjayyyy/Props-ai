"""Logging for data calls that used to fail silently.

Failures are also kept in memory so the app can show a stale/failed badge.
The passcode and API keys must never be passed as the message.
"""
import logging
import re
import sys
import time

# requests exception strings embed the full URL, and The Odds API key
# travels as ?apiKey=... -- so an unhandled 401/connection error used to
# print the live key into the app error banner, Streamlit/Actions logs,
# and the ntfy failure push. redact() is the single scrubber every
# error-text sink goes through; it must never mangle ordinary messages.
_SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[^\s,'\")\]}]+"), r"\1 ***"),
    # GitHub tokens
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"), "***"),
        # apiKey=..., access_token: ..., "password": "...", pin=...
    # (?<![A-Za-z0-9]) not \b, so ODDS_API_KEY=... and GEMINI_API_KEY: ... match too
    (re.compile(r"(?i)(?<![A-Za-z0-9])(api[_-]?key|apikey|access[_-]?token|auth[_-]?token|"
                r"refresh[_-]?token|token|secret|password|passwd|passcode|pin|"
                r"authorization|session[_-]?secret|access[_-]?key)([\"']?\s*[:=]\s*[\"']?)"
                r"[^\s&;,'\")\]}]+"), r"\1\2***"),
    # bare ?key=... / &key=... (Google-style), but not PostgREST key=eq.x
    (re.compile(r"(?i)([?&]key=)(?!eq\.)[^\s&;,'\")\]}]+"), r"\1***"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"), "***"),
    (re.compile(r"\bsb_(?:secret|publishable)_[A-Za-z0-9_-]+"), "***"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "***"),
    (re.compile(r"(https?://)[^/@\s:]+:[^/@\s]+@"), r"\1***@"),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
                re.S), "***"),
)


def redact(text):
    """Error/log text with credential values scrubbed. Non-strings are
    stringified (exceptions included); None becomes ''."""
    if text is None:
        return ""
    out = str(text)
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out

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
    text = f"{where} failed: {redact(exc)}"
    getattr(log, level if level in ("debug", "info", "warning", "error") else "warning")(text)
    if level == "debug":
        return
    # Optional reads (saved tickets, watchlist-style extras) degrade in
    # place; they must not trip the global "Data stale or failed" banner.
    # Dedupe repeats: the same failing read on every Streamlit rerun used
    # to fill the badge with "40 data calls failed" for ONE broken table.
    status, code, _msg = db_error_info(exc)
    table = getattr(exc, "db_table", None)
    # Aggregate by root cause (table+class), not call site: one broken
    # table read via 3 helpers is ONE issue in the banner.
    key = (table or str(where), db_error_class(exc), bool(optional))
    detail = ""
    if status:
        detail = f"HTTP {status}" + (f" {code}" if code else "") + (f" · {table}" if table else "")
    for f in FAILURES:
        if f.get("key") == key and time.time() - f["at"] < 3600:
            f["at"] = time.time()
            f["count"] = f.get("count", 1) + 1
            if detail:
                f["detail"] = detail
            return
    FAILURES.append({"where": str(where), "error": redact(exc)[:240], "at": time.time(),
                     "count": 1, "optional": bool(optional), "detail": detail,
                     "key": key, "table": table})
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
    return status, (str(code) if code else None), (redact(message)[:240] if message else redact(exc)[:240])


def classify_db_error(exc, what=None, table=None, key_kind=None):
    """Accurate phone-readable Supabase diagnosis, code-first.

    401 = key itself wrong. 403/42501 = this table blocked (RLS/grant);
    remedy depends on key kind: publishable/anon -> swap to service_role
    secret; already secret -> grant/policy, swapping keys loops the user.
    No default table/what: a network error must not be labeled watchlist.
    """
    status, code, message = db_error_info(exc)
    klass = db_error_class(exc)
    table = table or getattr(exc, "db_table", None)
    label = what or table or "data"
    diag = (f" [HTTP {status}" + (f" {code}" if code else "")
            + (f" \u00b7 {table}" if table else "") + "]") if status else ""
    if klass == "missing_column":
        return (f"The {label} table is missing a column this version expects \u2014 "
                f"re-run its SQL setup in Supabase's SQL editor.{diag}")
    if klass == "missing_table":
        return (f"The {label} table isn't in Supabase yet \u2014 run its SQL setup once "
                f"in Supabase's SQL editor, then reopen the app.{diag}")
    if klass == "rls":
        if key_kind in ("secret", "service_role"):
            return (f"Supabase blocked the {label} table (permission/RLS) even with "
                    f"the secret key \u2014 check the table's GRANTs/policies in "
                    f"Supabase; swapping keys won't fix this.{diag}")
        return (f"Supabase blocked the {label} table specifically (permission/RLS), "
                f"while other tables may still work. This table needs the secret/service-role "
                f"key server-side \u2014 if SUPABASE_KEY is the anon/publishable key, swap it for the "
                f"service_role secret in Streamlit secrets (and GitHub Actions secrets).{diag}")
    if klass == "bad_key":
        return (f"Supabase rejected the key itself \u2014 check SUPABASE_URL / SUPABASE_KEY "
                f"in Settings / Streamlit secrets.{diag}")
    if klass == "constraint":
        return f"Supabase rejected a {label} value (constraint): {message}{diag}"
    if klass == "duplicate":
        return f"That {label} row already exists.{diag}"
    if klass == "transient":
        return f"Supabase is rate-limiting or unavailable for {label} \u2014 try again in a minute.{diag}"
    return f"Couldn't reach the {label} just now \u2014 try again in a minute.{diag}"


def note_success(table):
    """A table that just answered clears its failure entries."""
    if table:
        FAILURES[:] = [f for f in FAILURES if f.get("table") != table]


def clear_where(*labels):
    """Drop failure entries for these call sites (a retry just succeeded,
    so the banner must not keep warning over recovered data)."""
    FAILURES[:] = [f for f in FAILURES if f.get("where") not in labels]


def db_error_class(exc):
    """Root-cause class from PostgREST/PG code first, then status."""
    status, code, message = db_error_info(exc)
    msg = (message or "").lower()
    if code in ("42501",) or status == 403:
        return "rls"
    if code in ("42P01", "PGRST205"):
        return "missing_table"
    if code in ("42703", "PGRST204"):
        return "missing_column"
    if code in ("23514", "23503", "22P02"):
        return "constraint"
    if code in ("23505",) or status == 409:
        return "duplicate"
    if status == 401 or "invalid api key" in msg or "invalid jwt" in msg:
        return "bad_key"
    if status == 404:
        return "missing_table"
    if status == 429 or (status and status >= 500):
        return "transient"
    return "unknown"


def _as_dict(v):
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            import json
            d = json.loads(v)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def _age_min(iso, now):
    try:
        from datetime import datetime, timezone
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return (now - t).total_seconds() / 60
    except Exception:
        return None


def _when(v):
    """ISO text or datetime -> aware UTC datetime, or None."""
    from datetime import datetime, timezone
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _int(v):
    if v in (None, "", "—") or isinstance(v, bool):
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def credit_line(coverage, credits_left=None, floor=1500, credits_at=None, now=None):
    """One Tonight line on odds credits: what's left, today's paced budget
    and whether the scheduled pull is paused under its floor. Pure; ""
    when there is nothing to say. coverage is the pull_coverage setting
    (dict or JSON text, stamped "at" when saved); credits_left is the live
    board's count, read at credits_at. The newer of the two balances wins.
    The budget figures are shown only when the pull saved them today
    (Eastern), and "used" is only shown next to the balance it came from."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    cov = _as_dict(coverage)
    try:  # the scheduled pull saves its own floor (MIN_CREDITS)
        floor = int(cov.get("min_credits", floor))
    except (TypeError, ValueError):
        pass
    cov_at, live_at = _when(cov.get("at")), _when(credits_at)
    live, saved = _int(credits_left), _int(cov.get("credits_left"))
    if live is not None and not (saved is not None and cov_at and live_at and cov_at > live_at):
        left, from_pull = live, False
    else:
        left, from_pull = saved, saved is not None
    et = ZoneInfo("America/New_York")
    now = _when(now) or datetime.now(timezone.utc)
    today_ok = cov_at is None or cov_at.astimezone(et).date() == now.astimezone(et).date()
    bits = []
    if left is not None:
        bits.append(f"{left:,} left")
    pace = _as_dict(cov.get("pace"))
    budget, spent = pace.get("budget"), pace.get("spent")
    has_budget = today_ok and isinstance(budget, (int, float)) and not isinstance(budget, bool)
    if has_budget:
        used = ""
        if isinstance(spent, (int, float)) and not isinstance(spent, bool):
            used = (f", {int(spent):,} used" if from_pull
                    else f", {int(spent):,} used by the last scheduled pull")
        bits.append(f"today's budget {int(budget):,}{used}")
    if not bits:
        return ""
    line = "🎟️ Odds credits: " + " · ".join(bits)
    if left is not None and floor and left < floor:
        line += (f". Scheduled pulls are paused under {int(floor):,} until "
                 "your plan refills")
        if pace.get("resets"):
            line += f" ({_fmt_day(pace['resets'])}"
            line += ")" if pace.get("reset_day_known") else ", assumed)"
        line += "."
    elif has_budget:
        line += (". Games starting within 90 minutes skip the daily budget but still "
                 f"need credits above the {int(floor):,} reserve.")
    return line


def pull_health_lines(coverage, feeds, now, clv=None):
    """(info, warnings) plain-English lines from the scheduled pull's
    pull_coverage / feeds_snapshot settings. These were write-only: the
    pull saved them every run and nothing ever showed Justin whether
    boards were pulled, skipped for credits, or failing. Pure: `now` is
    an aware datetime; ages are minutes. Overnight silence (cron window
    13-05 UTC) is by design and never warns."""
    cov, fd = _as_dict(coverage), _as_dict(feeds)
    info, warns = [], []
    if cov:
        age = _age_min(cov.get("at"), now)
        bits = []
        if age is not None:
            bits.append(f"last auto-pull {age:.0f}m ago" if age < 120
                        else f"last auto-pull {age / 60:.1f}h ago")
        pulled, closing = cov.get("pulled"), cov.get("closing_pulled")
        if pulled is not None:
            bits.append(f"{pulled} board{'s' if pulled != 1 else ''} pulled"
                        + (f" ({closing} closing)" if closing else ""))
        if cov.get("not_due"):
            bits.append(f"{cov['not_due']} not due yet")
        if cov.get("main_lines_skipped"):
            bits.append(f"main lines skipped x{cov['main_lines_skipped']} (cadence/credits)")
        left = cov.get("credits_left")
        if left is not None:
            try:
                bits.append(f"{int(left):,} credits left")
            except (TypeError, ValueError):
                pass
        if bits:
            info.append("Auto-pull: " + " · ".join(bits))
        pace = _as_dict(cov.get("pace"))
        if isinstance(pace.get("budget"), (int, float)):
            line = f"Today's odds credit budget: {int(pace['budget']):,}"
            if isinstance(pace.get("spent"), (int, float)):
                line += f", {int(pace['spent']):,} used"
            if isinstance(pace.get("closing_reserve"), (int, float)) and pace["closing_reserve"] > 0:
                line += f", {int(pace['closing_reserve']):,} kept for tonight's closing lines"
            if pace.get("resets"):
                line += f" · plan resets {_fmt_day(pace['resets'])}"
                if not pace.get("reset_day_known"):
                    line += " (assumed)"
            info.append(line + " · last-minute lines always pull")
        if cov.get("skipped_paced"):
            info.append(f"{cov['skipped_paced']} board(s) held for tomorrow's "
                        "credit budget")
        in_window = now.hour >= 13 or now.hour <= 5
        if age is not None and age > 75 and in_window:
            warns.append(f"scheduled pull coverage is {age:.0f} min old")
        if cov.get("skipped_credit"):
            left = cov.get("credits_left")
            why = (f"only {int(left):,} odds credits left" if isinstance(left, (int, float))
                   else "odds credits couldn't be read")
            warns.append(f"{cov['skipped_credit']} game(s) skipped last pull: {why}. "
                         "Add credits or a new key in ⚙️ Settings")
        if cov.get("failed"):
            warns.append(f"{cov['failed']} board pull(s) failed last run")
        if cov.get("closing_due") and not cov.get("closing_pulled") \
                and (cov.get("skipped_credit") or cov.get("failed")):
            warns.append("a closing board (<=90m to start) was not captured last pull")
    # Opening/closing capture + CLV coverage, saved by the pull itself:
    # every game in the 36h window gets main-line snapshots, boards add
    # props snapshots, and CLV is computed after grading each run.
    line_bits = []
    if cov.get("games_seen") is not None:
        line_bits.append(f"{cov['games_seen']} game(s) in the next 36h")
    if cov.get("main_line_games"):
        line_bits.append(f"opening/closing main lines saved for "
                         f"{cov['main_line_games']} game(s) last pull")
    if cov.get("snapshot_rows_saved"):
        line_bits.append(f"{cov['snapshot_rows_saved']:,} line snapshots saved")
    clv_d = _as_dict(clv)
    if clv_d.get("n"):
        avg = clv_d.get("avg")
        cov_pct = clv_d.get("coverage")
        line_bits.append(
            f"CLV {avg:+.1f} pts over {clv_d['n']} graded pick(s)"
            + (f" ({cov_pct:.0%} had a closing line)"
               if isinstance(cov_pct, (int, float)) else "")
            if isinstance(avg, (int, float)) else
            f"CLV tracked on {clv_d['n']} graded pick(s)")
    elif clv_d.get("eligible"):
        line_bits.append("CLV: no graded pick had a closing line yet "
                         f"({clv_d['eligible']} eligible)")
    if line_bits:
        info.append("Lines & CLV: " + " · ".join(line_bits))
    if fd and fd.get("failures"):
        warns.append(f"last pull run recorded {fd['failures']} failure(s) "
                     "(grading/feeds/odds — see push alert)")
    return info, warns


def _fmt_day(iso):
    try:
        from datetime import date
        return date.fromisoformat(str(iso)[:10]).strftime("%b %-d")
    except Exception:
        return str(iso)[:10]


def finals_memory_lines(status, now):
    """(info, warnings) plain-English game-memory line from the
    finals_memory setting auto_backfill saves each pull: stored finals
    and player stat lines per league, how current each league is, and
    tonight's captures. Pure; `now` is an aware datetime."""
    st = _as_dict(status)
    if not st:
        return [], []
    info, warns = [], []
    counts = st.get("counts") if isinstance(st.get("counts"), dict) else {}
    through = st.get("through") if isinstance(st.get("through"), dict) else {}
    leagues = ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]
    bits = []
    total_games = sum(c.get("games") or 0 for c in counts.values()
                      if isinstance(c, dict))
    total_players = sum(c.get("player_rows") or 0 for c in counts.values()
                        if isinstance(c, dict))
    if total_games or total_players:
        bits.append(f"{total_games:,} finals · {total_players:,} player stat lines stored")
    per_league = []
    for lg in leagues:
        c = counts.get(lg) if isinstance(counts.get(lg), dict) else {}
        label = lg
        if c.get("player_rows") is not None:
            label += f" {c['player_rows']:,}"
        if through.get(lg):
            label += f" thru {_fmt_day(through[lg])}"
        elif c.get("latest"):
            label += f" thru {_fmt_day(c['latest'])}"
        if c.get("player_rows") is not None or through.get(lg):
            per_league.append(label)
    if per_league:
        bits.append("player lines: " + " · ".join(per_league))
    done, total = st.get("backfill_done"), st.get("backfill_total")
    if isinstance(done, int) and isinstance(total, int) and done < total:
        bits.append(f"5-week backfill {done}/{total} chunks")
    today = st.get("today_finals") if isinstance(st.get("today_finals"), dict) else {}
    tonight = sum(v for v in today.values() if isinstance(v, int))
    if tonight:
        bits.append(f"{tonight} final{'s' if tonight != 1 else ''} saved tonight")
    if bits:
        info.append("Game memory: " + " · ".join(bits))
    # Stale warning: backfill done but a league's through date lags
    # yesterday by 4+ days means finals capture is stuck, not quiet.
    if isinstance(done, int) and isinstance(total, int) and done >= total:
        from datetime import timedelta
        yesterday = (now - timedelta(days=1)).date().isoformat()
        lagging = [lg for lg in leagues
                   if through.get(lg) and str(through[lg]) < (
                       now - timedelta(days=5)).date().isoformat()]
        if lagging:
            warns.append("game memory lagging for " + ", ".join(lagging)
                         + f" (not current through {_fmt_day(yesterday)})")
    return info, warns


def db_size_lines(status):
    """(info, warnings) for the database size the scheduled pull saves
    (db_size setting): a quiet size line, and a warning once the pull has
    paused stat loading because the free database is nearly full. Pure."""
    st = _as_dict(status)
    if not st:
        return [], []
    if st.get("mb") is None:
        return [], ["database size unknown: the size guard is off until "
                    "supabase/db_size.sql is run once in Supabase"]
    try:
        mb = float(st.get("mb"))
        limit = float(st.get("limit_mb") or 500)
    except (TypeError, ValueError):
        return [], []
    info = [f"Database: {mb:.0f} of {limit:.0f} MB used"]
    warns = []
    if st.get("paused"):
        warns.append(f"database nearly full ({mb:.0f} of {limit:.0f} MB): "
                     "new stat loading paused")
    return info, warns


def history_lines(status):
    """Plain-English historical-warehouse coverage line from the
    history_warehouse setting the scheduled pull saves: seasons loaded
    per league and any season flagged not training-grade by the
    accuracy gate. Pure; returns [] until the first pull saves it."""
    st = _as_dict(status)
    if not st:
        return []
    per = st.get("per_league") if isinstance(st.get("per_league"), dict) else {}
    bits = []
    for lg in ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]:
        c = per.get(lg) if isinstance(per.get(lg), dict) else {}
        if c.get("seasons_total"):
            bits.append(f"{lg} {c.get('seasons_done', 0)}/{c['seasons_total']} seasons")
    if not bits:
        return []
    line = "History warehouse: " + " \u00b7 ".join(bits)
    if st.get("complete"):
        line += " \u00b7 complete"
    else:
        line += " \u00b7 loading a piece each auto-pull"
    flagged = []
    for lg, c in per.items():
        if isinstance(c, dict):
            flagged += c.get("not_training_grade") or []
    if flagged:
        line += (" \u00b7 accuracy check flagged "
                 + ", ".join(sorted(flagged)[:4])
                 + " (stored, not used for training)")
    return [line]


def shadow_lines(status):
    """Plain-English shadow-trainer line from the shadow_trainer setting
    the scheduled pull saves: seasons each challenger is learning from,
    graded shadow picks, and whether the promotion gate has passed.
    Pure; returns [] until the first shadow pass saves it. Shadow picks
    never affect live probabilities -- the line says so."""
    st = _as_dict(status)
    if not st:
        return []
    per = st.get("per_league") if isinstance(st.get("per_league"), dict) else {}
    bits = []
    for lg in ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]:
        c = per.get(lg) if isinstance(per.get(lg), dict) else {}
        if c.get("seasons"):
            bit = f"{lg} learning from {c['seasons']} season" \
                  + ("s" if c["seasons"] != 1 else "")
            if c.get("graded_shadow"):
                bit += f", {c['graded_shadow']} shadow picks graded"
            if c.get("gate_passed"):
                bit += ", BEATING current model and market (gate passed)"
            bits.append(bit)
    if not bits:
        return ["Shadow trainer: waiting for the first history season "
                "to land (shadow only, live picks unchanged)"]
    return ["Shadow trainer: " + " · ".join(bits)
            + " · shadow only, live picks unchanged until a challenger "
              "beats the current model and the market over 200+ graded "
              "shadow picks"]
