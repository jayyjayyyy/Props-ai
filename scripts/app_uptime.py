"""Check the deployed Streamlit health endpoint and keep one GitHub outage issue in sync.

Runs from GitHub Actions; it never needs Streamlit Cloud credentials and does not
attempt to restart the app (Streamlit Cloud does not expose a safe restart API).
"""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ISSUE_TITLE = "Better Bets app is down"
DEFAULT_APP_URL = "https://props-ai-justin.streamlit.app"


def health_check(app_url, opener=urlopen):
    url = app_url.rstrip("/") + "/_stcore/health"
    req = Request(url, headers={"User-Agent": "BetterBets-Uptime-Monitor/1.0"})
    with opener(req, timeout=15) as response:
        status = getattr(response, "status", response.getcode())
        body = response.read(256).decode("utf-8", "replace").strip().lower()
    if status != 200 or body not in ("ok", "healthy"):
        raise RuntimeError(f"health endpoint returned HTTP {status}: {body[:120]}")
    return {"url": url, "status": status, "body": body}


def _github(method, path, token, payload=None, opener=urlopen):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(
        "https://api.github.com/repos/" + path.lstrip("/"),
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "BetterBets-Uptime-Monitor/1.0",
            "Content-Type": "application/json",
        },
    )
    with opener(req, timeout=15) as response:
        raw = response.read().decode("utf-8", "replace")
    return json.loads(raw) if raw else {}


def sync_issue(repo, token, app_url, failure=None, opener=urlopen):
    if not token or not repo:
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY are required")
    issues = _github("GET", f"{repo}/issues?state=open&per_page=100", token,
                     opener=opener)
    matches = [i for i in issues if i.get("title") == ISSUE_TITLE
               and "pull_request" not in i]
    if failure is None:
        for issue in matches:
            _github("PATCH", f"{repo}/issues/{issue['number']}", token,
                    {"state": "closed"}, opener=opener)
        return "closed" if matches else "healthy"
    body = (
        f"The deployed app failed its Streamlit health check.\n\n"
        f"- App: {app_url}\n- Check: `/_stcore/health`\n"
        f"- Failure: {failure}\n\n"
        "If the app remains unavailable, open share.streamlit.io, find the app, "
        "and use the app menu to reboot it. This monitor will close the issue "
        "after a successful health check."
    )
    if matches:
        issue = matches[0]
        _github("PATCH", f"{repo}/issues/{issue['number']}", token,
                {"body": body}, opener=opener)
        return "updated"
    _github("POST", f"{repo}/issues", token,
            {"title": ISSUE_TITLE, "body": body}, opener=opener)
    return "created"


def main():
    app_url = os.environ.get("APP_URL", DEFAULT_APP_URL)
    try:
        result = health_check(app_url)
    except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
        failure = str(exc)
        action = sync_issue(os.environ.get("GITHUB_REPOSITORY", ""),
                            os.environ.get("GITHUB_TOKEN", ""),
                            app_url, failure=failure)
        print(f"APP DOWN: {failure}; outage issue {action}")
        return 1
    action = sync_issue(os.environ.get("GITHUB_REPOSITORY", ""),
                        os.environ.get("GITHUB_TOKEN", ""), app_url)
    print(f"APP HEALTHY: {result}; outage issue {action}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
