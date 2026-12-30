"""Tell Justin when the app is down.

Runs as the last step of the odds pull, every 30 minutes while games are on. It asks Streamlit
for the app's status. Two "down" answers in a row, after the app has been seen up, open a GitHub
issue (GitHub emails him) and send a phone push when NTFY_TOPIC is set. When the app answers
"up" again the issue is closed. An answer this can't read changes nothing, so a blip at
Streamlit or a blocked request never raises an alarm.

On Dec 29 2026 the app died at 6:50 PM ET and nothing noticed until he opened it.
"""
import json
import os
import sys
from datetime import datetime, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

KEY = "app_watch_v1"
UP = 5                    # Streamlit's status number for a running app
DOWN_CHECKS = 2           # in a row, before alerting
ISSUE_TITLE = "Better Bets app is down"
APP_URL = (os.environ.get("APP_URL") or "https://props-ai-justin.streamlit.app").rstrip("/")


def check(url=None, get=None):
    """"up", "down" or "unknown" (couldn't tell)."""
    try:
        s = requests.Session()
        r = (get or s.get)((url or APP_URL) + "/api/v2/app/status", timeout=20,
                           headers={"Accept": "application/json", "User-Agent": "better-bets-watch"})
        status = r.json().get("status")
    except Exception:
        return "unknown"
    if isinstance(status, bool) or not isinstance(status, int):
        return "unknown"
    return "up" if status == UP else "down"


def step(state, seen, now):
    """Next saved state and what to do: "alert", "clear" or None.

    state: {"seen_up", "down", "alerted", "since"}. An unknown answer leaves everything as it
    was. The app has to have been seen up once, so a status number that never reads as up can't
    raise a false alarm every half hour."""
    st = {"seen_up": False, "down": 0, "alerted": False, "since": None}
    st.update({k: v for k, v in (state or {}).items() if k in st})
    if seen == "up":
        act = "clear" if st["alerted"] else None
        return {"seen_up": True, "down": 0, "alerted": False, "since": None}, act
    if seen != "down":
        return st, None
    st["down"] = int(st["down"] or 0) + 1
    st["since"] = st["since"] or now
    if st["seen_up"] and not st["alerted"] and st["down"] >= DOWN_CHECKS:
        st["alerted"] = True
        return st, "alert"
    return st, None


def _gh(method, path, **kw):
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        return None
    r = requests.request(method, f"https://api.github.com/repos/{repo}{path}", timeout=20,
                         headers={"Authorization": f"Bearer {token}",
                                  "Accept": "application/vnd.github+json"}, **kw)
    return r.json() if r.ok else None


def _open_issue():
    got = _gh("GET", "/issues", params={"state": "open", "per_page": 50})
    return next((i for i in got or [] if i.get("title") == ISSUE_TITLE and "pull_request" not in i),
                None)


def tell(act, since):
    import core
    if act == "alert":
        body = (f"The app stopped answering around {since} (UTC) and was still down on the next "
                f"check.\n\nTo bring it back: open share.streamlit.io, find the app, tap the three "
                f"dots, then **Reboot app**.\n\n{APP_URL}\n\nThis closes by itself when the app "
                f"is back.")
        if not _open_issue():
            _gh("POST", "/issues", json={"title": ISSUE_TITLE, "body": body})
        core.notify("Better Bets is down", "Reboot it from share.streamlit.io.",
                    tags="rotating_light", click="https://share.streamlit.io")
    elif act == "clear":
        issue = _open_issue()
        if issue:
            _gh("POST", f"/issues/{issue['number']}/comments", json={"body": "The app is back up."})
            _gh("PATCH", f"/issues/{issue['number']}", json={"state": "closed"})
        core.notify("Better Bets is back up", "", tags="white_check_mark", click=APP_URL)


def main():
    import core
    seen = check()
    raw = core.setting_fresh(KEY) if hasattr(core, "setting_fresh") else core.setting(KEY)
    try:
        state = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except ValueError:
        state = {}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    new, act = step(state, seen, now)
    print(f"app check: {seen}; {new}", flush=True)
    if new != state:
        core.save_setting(KEY, json.dumps(new))
    if act:
        tell(act, new.get("since") or now)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:      # the watch must never fail the pull
        print(f"app watch skipped: {type(exc).__name__}", flush=True)
