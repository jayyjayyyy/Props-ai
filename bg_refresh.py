"""Refresh boards in the background, so tapping around the app can't stop it.

Streamlit stops a page's script as soon as you tap something else. The old refresh ran
inside that script: opening a game halfway through froze the tap until the games already
queued were done, and the page never learned what had been refreshed. Here the games are
pulled on their own thread, kept by this module, which outlives any one page run.

One job per sport at a time, shared by every open session: a second tap, or a second
phone, joins the job that is running instead of paying for the same games twice.

No Streamlit here; the page reads snapshots.
"""
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pull_progress

WAITING, RUNNING, DONE, FAILED, SKIPPED = "waiting", "running", "done", "failed", "skipped"
ENDED = (DONE, FAILED, SKIPPED)

# app.py reloads its helpers after an update (freshen). A reload keeps the old names, so
# reusing them means a running job isn't forgotten and its games paid for again.
_LOCK = globals().get("_LOCK") or threading.Lock()
_JOBS = globals().get("_JOBS") or {}          # sport -> its newest Job


class Job:
    def __init__(self, sport, games, total_due, left, floor, limited, cost, workers=2):
        self.id = uuid.uuid4().hex
        self.sport = sport
        self.status = {str(g["id"]): WAITING for g in games}
        self.track = pull_progress.Tracker([(g["id"], pull_progress.short_name(g)) for g in games], workers)
        self.total_due, self.floor, self.limited = total_due, floor, limited
        self.left, self.cost = left, max(int(cost or 0), 0)
        self.error = ""
        self.finished_at = None
        self.lock = threading.Lock()

    def snapshot(self):
        with self.lock:
            status = dict(self.status)
            return {"progress": self.track.snapshot(),
                    "id": self.id, "sport": self.sport, "status": status, "total": len(status),
                    "ended": sum(v in ENDED for v in status.values()),
                    "done": sum(v == DONE for v in status.values()),
                    "failed": sum(v == FAILED for v in status.values()),
                    "skipped": sum(v == SKIPPED for v in status.values()),
                    "left": self.left, "limited": self.limited, "error": self.error,
                    "total_due": self.total_due, "finished": self.finished_at is not None,
                    "finished_at": self.finished_at}

    def _begin(self, gid):
        """Claim a game, unless the credits it needs would go through the floor."""
        with self.lock:
            running = sum(v == RUNNING for v in self.status.values())
            if self.left - self.cost * (running + 1) < self.floor:
                self.status[gid] = SKIPPED
                self.track.end(gid, SKIPPED)
                self.limited = self.limited or f"stopped to stay above {self.floor:,} credits"
                return False
            self.status[gid] = RUNNING
            self.track.begin(gid)
            return True

    def _end(self, gid, left=None, error=None):
        with self.lock:
            self.status[gid] = FAILED if error else DONE
            self.track.end(gid, self.status[gid])
            if error:
                self.error = error
            if left is not None:
                self.left = min(self.left, left)


def start(sport, games, pull, *, left, floor=0, cost=0, total_due=None, limited="",
          credits_of=None, describe=None, workers=2):
    """Start pulling `games`. Returns (job, started); started is False when a job for this
    sport was already running, and that job is the one returned.

    pull(game) saves one game's board and returns it. credits_of(board) reads the balance it
    reported. describe(exception) logs a failure and returns a line that is safe to show."""
    games = list({str(g["id"]): g for g in games}.values())
    with _LOCK:
        cur = _JOBS.get(sport)
        if cur is not None and cur.finished_at is None:
            return cur, False
        job = _JOBS[sport] = Job(sport, games, total_due if total_due is not None else len(games),
                                 left, floor, limited, cost, workers)

    def one(g):
        gid = str(g["id"])
        if not job._begin(gid):
            return
        try:
            with pull_progress.watching(job.track, gid):
                gv = pull(g)
            job._end(gid, left=credits_of(gv) if credits_of else None)
        except Exception as e:
            try:
                text = describe(e) if describe else type(e).__name__
            except Exception:
                text = type(e).__name__
            job._end(gid, error=text or type(e).__name__)

    def work():
        try:
            with ThreadPoolExecutor(max(1, min(workers, len(games) or 1))) as ex:
                list(ex.map(one, games))
        finally:
            with job.lock:
                for gid, v in job.status.items():
                    if v not in ENDED:
                        job.status[gid] = FAILED
                job.finished_at = time.time()
    try:
        threading.Thread(target=work, name=f"board-refresh-{sport}", daemon=True).start()
    except Exception:
        with job.lock:
            job.finished_at = time.time()
        raise
    return job, True


def snapshot(sport):
    """The newest job for a sport, running or finished, or None."""
    with _LOCK:
        job = _JOBS.get(sport)
    return job.snapshot() if job is not None else None


def active(sport):
    s = snapshot(sport)
    return bool(s and not s["finished"])


def pending(sport, game_id):
    """True while a running job still has this game to finish."""
    s = snapshot(sport)
    return bool(s and not s["finished"] and s["status"].get(str(game_id)) in (WAITING, RUNNING))


def newly_ended(snap, seen):
    """Game ids that finished since `seen`, an earlier {"id", "ended": [ids]} or None."""
    before = set((seen or {}).get("ended") or ()) if (seen or {}).get("id") == snap["id"] else set()
    return {g for g, v in snap["status"].items() if v in ENDED} - before


def mark(snap):
    """What a session has now shown; pass it back to newly_ended / unseen."""
    return {"id": snap["id"], "finished": snap["finished"],
            "ended": sorted(g for g, v in snap["status"].items() if v in ENDED)}


def unseen(snap, seen):
    """True when the job has moved on since this session last looked."""
    return mark(snap) != (seen or {})


def result_line(snap):
    n = snap["total_due"]
    parts = [f"Refreshed {snap['done']} of {n} stale game{'s' if n != 1 else ''}"]
    if snap["failed"]:
        parts.append(f"{snap['failed']} failed" + (f" ({snap['error']})" if snap["error"] else ""))
    if snap["limited"]:
        parts.append(snap["limited"])
    parts.append(f"{snap['left']:,} credits left")
    if snap["done"]:
        parts.append("PLAY checks re-ran on fresh prices")
    return " · ".join(parts) + "."
