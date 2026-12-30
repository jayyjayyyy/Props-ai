"""How far along a board pull is, from the work actually finished.

The old bar moved only when a whole game was done, so a pull sat at "0 of 9" for minutes.
core.py now says when each part of a game's pull starts (step), and the bar adds those parts up.
Nothing here guesses: the percent moves when work ends, never on a clock, and "about N min
left" waits until a game has finished and can be timed.

No Streamlit here; the page draws html(snapshot).
"""
import html as _html
import math
import threading
import time
from contextlib import contextmanager

# (key, what he reads, rough share of one game's pull). "learn" is the one-time catch-up after
# the server restarts (about two minutes); a game counts it only if it had to wait for it.
STEPS = (
    ("odds", "Downloading odds", 20),
    ("learn", "Loading past results", 60),
    ("news", "Checking injuries, lineups and line moves", 20),
    ("stats", "Loading player stats", 25),
    ("sim", "Simulating the game", 20),
    ("checks", "Running the bet checks", 10),
    ("save", "Saving the board", 5),
)
LABEL = {k: label for k, label, _ in STEPS}
_ORDER = [k for k, _, _ in STEPS]
_WEIGHT = {k: w for k, _, w in STEPS}

WAITING, RUNNING, DONE, FAILED, SKIPPED = "waiting", "running", "done", "failed", "skipped"
ENDED = (DONE, FAILED, SKIPPED)

# Kept across a reload (freshen.py), or a pull in flight would lose its bar.
_LOCAL = globals().get("_LOCAL") or threading.local()
_LEARN = globals().get("_LEARN") or {"on": 0, "pages": 0}
_LEARN_LOCK = globals().get("_LEARN_LOCK") or threading.Lock()


def step(key):
    """Called by core.py as each part of a pull starts. Does nothing outside a watched pull."""
    watch = getattr(_LOCAL, "watch", None)
    if watch is not None:
        try:
            watch[0].step(watch[1], key)
        except Exception:
            pass  # the bar must never break a pull


@contextmanager
def watching(tracker, gid):
    """Steps reported on this thread belong to game `gid` until the block ends."""
    before = getattr(_LOCAL, "watch", None)
    _LOCAL.watch = (tracker, str(gid))
    try:
        yield
    finally:
        _LOCAL.watch = before


@contextmanager
def learning():
    """Around the past-results catch-up, which every waiting game shares."""
    with _LEARN_LOCK:
        if not _LEARN["on"]:
            _LEARN["pages"] = 0
        _LEARN["on"] += 1
    try:
        yield
    finally:
        with _LEARN_LOCK:
            _LEARN["on"] -= 1


def is_learning():
    return _LEARN["on"] > 0


def page_read():
    """One more page of saved history arrived (core._read_page)."""
    if _LEARN["on"]:
        with _LEARN_LOCK:
            _LEARN["pages"] += 1


def _learn_part():
    # How many pages there will be isn't known up front (about 250 on Dec 29 2026), so each one
    # moves the bar a little less and it can't claim to be finished early.
    return 1 - math.exp(-_LEARN["pages"] / 120) if _LEARN["on"] else 0.0


class Tracker:
    """The state of one pull: every game, the step it is on, and the time so far."""

    def __init__(self, games, workers=1):
        """games: [(id, name)] in the order they will be pulled."""
        self.names = {str(g): str(n or "") for g, n in games}
        self.workers = max(int(workers or 1), 1)
        self.status = {g: WAITING for g in self.names}
        self.at = {}            # game -> the step it is on
        self.passed = {}        # game -> steps it went through
        self.began, self.took, self.learn_from, self.learn_s = {}, {}, {}, {}
        self.started = time.time()
        self.best = 0.0
        self.lock = threading.Lock()

    def begin(self, gid):
        gid = str(gid)
        with self.lock:
            self.status[gid] = RUNNING
            self.at[gid], self.passed[gid] = "odds", {"odds"}
            self.began[gid] = time.time()

    def step(self, gid, key):
        with self.lock:
            now = self.at.get(gid)
            if key not in _WEIGHT or self.status.get(gid) != RUNNING \
                    or _ORDER.index(key) <= _ORDER.index(now):
                return
            if key == "learn":
                self.learn_from[gid] = time.time()
            elif gid in self.learn_from:
                self.learn_s[gid] = time.time() - self.learn_from.pop(gid)
            self.at[gid] = key
            self.passed[gid].add(key)

    def end(self, gid, status=DONE):
        gid = str(gid)
        with self.lock:
            self.status[gid] = status
            if status == DONE and gid in self.began:
                self.took[gid] = time.time() - self.began[gid] - self.learn_s.get(gid, 0.0)

    def _part(self, gid):
        """0 to 1: how much of this game is finished. Caller holds the lock."""
        if self.status[gid] in ENDED:
            return 1.0
        if self.status[gid] != RUNNING:
            return 0.0
        now = _ORDER.index(self.at[gid])
        plan = [k for k in _ORDER if k != "learn" or "learn" in self.passed[gid]]
        done = sum(_WEIGHT[k] for k in plan if _ORDER.index(k) < now)
        if self.at[gid] == "learn":
            done += _WEIGHT["learn"] * _learn_part()
        return done / sum(_WEIGHT[k] for k in plan)

    def snapshot(self):
        with self.lock:
            parts = {g: self._part(g) for g in self.names}
            n = len(parts)
            ended = sum(v in ENDED for v in self.status.values())
            # A game that turns out to need the catch-up has more left than it seemed; hold the
            # bar there instead of moving it backwards. Never 100% while a game is unfinished.
            self.best = max(self.best, sum(parts.values()) / n if n else 1.0)
            frac = 1.0 if ended == n else min(self.best, 0.99)
            left = None
            busy = [g for g, v in self.status.items() if v == RUNNING]
            if self.took and ended < n and not any(self.at[g] == "learn" for g in busy):
                each = sum(self.took.values()) / len(self.took)
                work = sum(1 - p for p in parts.values())
                left = each * max(work / self.workers, max((1 - parts[g] for g in busy), default=0))
            return {"frac": frac, "total": n, "ended": ended,
                    "done": sum(v == DONE for v in self.status.values()),
                    "failed": sum(v == FAILED for v in self.status.values()),
                    "waiting": sum(v == WAITING for v in self.status.values()),
                    "elapsed": time.time() - self.started, "left_s": left,
                    "now": [{"name": self.names[g], "step": self.at[g], "part": parts[g]}
                            for g in busy]}


def clock(seconds):
    s = max(int(seconds), 0)
    return f"{s // 60}:{s % 60:02d}"


def left_words(seconds):
    if seconds is None:
        return ""
    if seconds < 45:
        return "less than a minute left"
    return f"about {max(1, round(seconds / 60))} min left"


def short_name(game):
    """'Boston Celtics @ New York Knicks' -> 'Celtics @ Knicks', so it fits a phone."""
    def nick(team):
        words = str(team or "").split()
        two = ("Blazers", "Sox", "Jays", "Jackets", "Knights", "Leafs", "Wings")
        return " ".join(words[-2:] if words and words[-1] in two else words[-1:])
    a, h = nick(game.get("away_team")), nick(game.get("home_team"))
    return f"{a} @ {h}" if a and h else "Game"


LEARN_NOTE = "Past results load once after the app restarts, so this pull takes longer."


def html(snap, title):
    """Percent, bar, games ready and time. Small, because it stays on screen while he scrolls."""
    esc = lambda x: _html.escape(str(x))
    pct = int(snap["frac"] * 100)
    one = snap["total"] == 1
    bits = [] if one else [f"<b>{snap['done']} of {snap['total']}</b> games ready"]
    if snap["failed"] and not one:
        bits.append(f"{snap['failed']} failed")
    bits.append(left_words(snap["left_s"]) or f"{clock(snap['elapsed'])} so far")
    return (f'<div class="bb-pull"><div class="bb-pull-top"><span class="bb-pull-title">{esc(title)}</span>'
            f'<span class="bb-pull-pct">{pct}%</span></div>'
            f'<div class="bb-pull-bar" role="progressbar" aria-label="{esc(title)}" aria-valuemin="0" '
            f'aria-valuemax="100" aria-valuenow="{pct}"><i style="width:{max(pct, 2)}%"></i></div>'
            f'<div class="bb-pull-sum">{" · ".join(bits)}</div></div>')


def rows_html(snap, note=""):
    """What each game is doing right now; scrolls away with the page."""
    esc = lambda x: _html.escape(str(x))
    rows = "".join(
        f'<div class="bb-pull-row"><span class="bb-pull-game">{esc(r["name"])}</span>'
        f'<span class="bb-pull-step">{esc(LABEL[r["step"]])}</span></div>' for r in snap["now"])
    if snap["waiting"]:
        rows += f'<div class="bb-pull-row bb-pull-wait">{snap["waiting"]} more waiting</div>'
    if any(r["step"] == "learn" for r in snap["now"]):
        note = LEARN_NOTE
    return (f'<div class="bb-pull-rows">{rows}'
            + (f'<div class="bb-pull-note">{esc(note)}</div>' if note else "") + "</div>")
