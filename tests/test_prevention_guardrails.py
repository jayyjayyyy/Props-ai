"""Prevention bundle for the two Dec 16 evening incidents:

1. Streamlit Cloud OOM ("gone over its resource limits", with the
   generic "upgrade Streamlit" suggestion): RSS self-monitor with
   warn/evict thresholds, every core cache registered + byte-budgeted,
   board-load caps, startup import/memory regression.
2. Historical odds 401 raw-URL error: every historical caller gated
   by historical_preflight()/hist_get's remembered limitation, and a
   source scan so no raw exception/URL can reach the UI again.

Run: python tests/test_prevention_guardrails.py
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402


def test_memory_guard_evicts_before_oom():
    @core.cache(3600, max_entries=10, max_bytes=1024 * 1024)
    def filler(x):
        return [os.urandom(60000).hex(), x]

    for i in range(6):
        filler(i)
    assert filler._stored_bytes() > 0
    warn, evict = core.memory_thresholds()
    assert 0 < warn < evict
    # Below warn: nothing happens.
    st = core.memory_guard_check(force=True, rss=warn - 50)
    assert st["action"] == "none" and filler._stored_bytes() > 0
    # At/above evict: largest caches shed, status says so.
    st = core.memory_guard_check(force=True, rss=evict + 50)
    assert st["action"] == "evict" and st["cleared"] >= 1
    # Throttled when not forced (no RSS read on every cache insert).
    assert core.memory_guard_check()["checked"] is False
    # Never raises on garbage RSS.
    assert core.memory_guard_check(force=True, rss=None)["checked"]


def test_every_cache_registered_and_budgeted():
    import model  # noqa: F401  (registers its caches)
    import teams  # noqa: F401
    stats = core.cache_stats()
    assert stats["caches"] >= 30, stats
    # Total compressed-cache budget stays a bounded slice of the
    # platform limit; adding a cache means budgeting it consciously.
    assert stats["budget_mb"] <= 320, stats
    for w in core._CACHE_REGISTRY:
        assert w._budget <= 24 * 1024 * 1024, w.__name__
        assert w._max_entries <= 512, w.__name__
    # No cache decorator anywhere without explicit entry+byte caps.
    for name in os.listdir(ROOT):
        if not name.endswith(".py"):
            continue
        src = open(os.path.join(ROOT, name)).read()
        for m in re.finditer(r"@(?:core\.)?cache\(([^)]*)\)", src):
            assert "max_entries=" in m.group(1), (name, m.group(0))
            assert "max_bytes=" in m.group(1), (name, m.group(0))
        for m in re.finditer(r"@st\.cache_(?:data|resource)\(([^)]*)\)", src):
            assert "max_entries=" in m.group(1), (name, m.group(0))


def test_board_load_caps():
    src = open(os.path.join(ROOT, "core.py")).read()
    body = src.split("def load_boards(")[1].split("\ndef board_age_min")[0]
    assert "limit = 20" in body          # unscoped default cap
    assert "[:60]" in body               # explicit slate cap
    assert "memory_guard_check()" in body
    app = open(os.path.join(ROOT, "app.py")).read()
    assert "core.memory_guard_check()" in app  # per-rerun circuit breaker
    assert "len(memo) > 24" in app       # session memo total cap


def test_startup_import_memory_regression():
    """Fresh interpreter importing the engine: no pandas/numpy/bsim/
    streamlit dragged in, RSS stays a small slice of the limit."""
    code = (
        "import sys; sys.path.insert(0, %r); import core;"
        "heavy=[m for m in ('pandas','numpy','bsim','streamlit')"
        " if m in sys.modules];"
        "print('heavy', heavy); print('rss', core.rss_mb())" % ROOT)
    # The jobs run with their secrets in the environment. Without them,
    # core.secret() falls back to st.secrets and imports streamlit, which
    # is the app's normal path (app.py imports streamlit first anyway) but
    # not what this check measures.
    env = dict(os.environ)
    for name in ("ODDS_API_KEY", "GEMINI_API_KEY", "SUPABASE_URL",
                 "SUPABASE_KEY", "NTFY_TOPIC"):
        env.setdefault(name, "test-placeholder")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, timeout=120, env=env)
    assert out.returncode == 0, out.stderr
    assert "heavy []" in out.stdout, out.stdout
    rss = float(out.stdout.split("rss")[1].strip())
    assert rss < 250, rss  # measured ~30MB; headroom for CI variance


def test_historical_preflight_gates_all_callers():
    # Every historical-odds entry point funnels through hist_get, and
    # the UI gates on historical_preflight before offering buttons.
    core_src = open(os.path.join(ROOT, "core.py")).read()
    assert core_src.count("api.the-odds-api.com/v4/historical") == 1
    assert "def historical_preflight()" in core_src
    hist = core_src.split("def hist_get(")[1].split("\ndef n_regions")[0]
    assert "historical_unavailable()" in hist
    assert "HistoricalOddsUnavailable" in hist
    app = open(os.path.join(ROOT, "app.py")).read()
    assert app.count("historical_preflight()") >= 1  # train section
    assert app.count("historical_unavailable()") >= 2  # openers + closing
    assert app.count("HistoricalOddsUnavailable") >= 3
    # Remembered limitation: preflight reports it, hist_get refuses
    # without any network call.
    saved = {}
    orig = {k: getattr(core, k) for k in
            ("SB_ON", "odds_key", "save_setting", "setting",
             "clear_setting")}
    orig_get = core.requests.get
    calls = []
    try:
        core.SB_ON = True
        core.odds_key = lambda: "prevention-test-key"
        core.save_setting = lambda n, v: saved.__setitem__(n, v)
        core.setting = lambda n: saved.get(n)
        core.clear_setting = lambda n: saved.pop(n, None)
        core._HIST_UNAVAILABLE.clear()
        core.hist_get.clear()
        core._remember_historical_unavailable(401)
        assert core.historical_preflight()
        core.requests.get = lambda *a, **k: calls.append(1)
        try:
            core.hist_get("icehockey_nhl/events/x/odds", markets="h2h")
            raise AssertionError("should have raised")
        except core.HistoricalOddsUnavailable as e:
            assert "http" not in str(e) and "401" not in str(e)
        assert calls == []  # zero network, zero credits
    finally:
        core.requests.get = orig_get
        for k, v in orig.items():
            setattr(core, k, v)
        core._HIST_UNAVAILABLE.clear()
        core.hist_get.clear()


def test_no_raw_error_or_url_reaches_ui():
    """Source scan: UI errors go through redact()/plain helpers, never
    a bare exception string; no apiKey URL is ever formatted for
    display; the raw historical error text stays gone."""
    for name in ("app.py", "ui_panels.py", "ui_auth.py"):
        src = open(os.path.join(ROOT, name)).read()
        assert "Historical odds error" not in src, name
        assert "st.exception" not in src, name
        for m in re.finditer(r"st\.(?:error|warning|info)\(([^)]*)\)", src):
            arg = m.group(1)
            if re.search(r"\bstr\(e", arg) or arg.strip() in ("e", "_exc"):
                raise AssertionError((name, m.group(0)))
        # No key-bearing URL string is ever built for display
        # (apiKey= as a request kwarg name is fine).
        assert "?apiKey" not in src and "&apiKey" not in src, name
    core_src = open(os.path.join(ROOT, "core.py")).read()
    # hist_get converts request errors; it never re-raises the raw one
    # (whose message embeds the full URL + key).
    hist = core_src.split("def hist_get(")[1].split("\ndef n_regions")[0]
    assert "_safe_request_error(e)" in hist
    assert "raise\n" not in hist and "raise e" not in hist


def test_deploy_smoke_doc_exists():
    doc = open(os.path.join(ROOT, "docs", "DEPLOY_SMOKE.md")).read()
    for needle in ("Reboot app", "resource limits", "historical",
                   "Keep me signed in", "Refresh tonight"):
        assert needle in doc, needle


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
