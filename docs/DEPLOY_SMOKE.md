# Deploy smoke checklist (phone, ~2 minutes)

Run after any merge that touches `app.py`, `core.py`, `ui_auth.py`,
`requirements.txt`, or caching. Written after the Dec 16 evening
incidents: Streamlit Cloud resource limits (OOM) and the historical
odds 401 raw error.

## 1. Reboot, don't just reload

A crashed/OOM'd process keeps serving the old code and its memory
high-water mark. After a deploy:

1. Open the app → **Manage app** (bottom right; **⋮** menu first if hidden)
2. **Reboot app** → confirm → wait for relaunch (1–2 min)
3. Open **Tonight**

The "This app has gone over its resource limits / upgrade the
Streamlit version" page is Streamlit's generic out-of-memory page —
the upgrade line shows for every app regardless of version. The app
pins the current Streamlit in `requirements.txt`; that page means
memory, not version. The app now self-monitors RSS and evicts caches
before the limit (warn 650MB / evict 800MB, env-tunable via
`PROPS_MEMORY_WARN_MB` / `PROPS_MEMORY_EVICT_MB`); a
"🧹 Memory was running high…" caption means the guard worked.

## 2. Smoke checks

- [ ] Tonight loads the slate; no red error box, no stale-data banner
      over a loaded board
- [ ] **🔄 Refresh tonight's board** pulls (credits decrease, boards freshen)
- [ ] Open a game: cards render, combined card per prop, best price shown
- [ ] Opening-lines area: either the button works or it explains in
      plain English that historical odds aren't in the Odds API plan
      and movement uses the earliest saved snapshot — never a raw
      URL/status error, and it must not retry on the next game
- [ ] Settings → Train on past games shows the same plain plan
      message instead of sliders that can only fail
- [ ] Sign out / reopen: PIN asked once with **Keep me signed in**
      checked, then reopening skips it (per device/browser;
      private/incognito can't persist)
- [ ] Record and Sim tabs open without the resource-limits page
      (note which tab/action preceded it if it recurs — that
      pinpoints the remaining memory peak)

## 3. If something fails

Screenshot the exact error/banner and note the tab + last tap.
Raw URLs, status codes, or `core.<something>` labels in the UI are
bugs by definition — errors must be plain English with secrets
redacted (guarded by `tests/test_prevention_guardrails.py` and
`tests/test_secret_redaction.py`, both in CI via `tests/run_all.py`).
