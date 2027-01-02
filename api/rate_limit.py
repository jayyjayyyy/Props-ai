"""Small, bounded per-process sliding-window limiter for the PWA API.

The PWA currently runs as a single FastAPI process. Keep this dependency-free;
if the API is later deployed across multiple workers/instances, replace the
store with a shared Redis limiter rather than assuming these local counters
are global.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque


class SlidingWindowLimiter:
    def __init__(self, window_seconds=60, max_clients=10000):
        self.window_seconds = max(1.0, float(window_seconds))
        self.max_clients = max(100, int(max_clients))
        self._hits = {}
        self._lock = threading.Lock()

    def allow(self, key, limit, now=None):
        """Return (allowed, retry_after_seconds, remaining) for a client bucket."""
        now = time.monotonic() if now is None else float(now)
        limit = max(1, int(limit))
        cutoff = now - self.window_seconds
        with self._lock:
            # Bound memory even if a public endpoint sees many one-off clients.
            if len(self._hits) >= self.max_clients and key not in self._hits:
                for old_key, old_hits in list(self._hits.items()):
                    while old_hits and old_hits[0] <= cutoff:
                        old_hits.popleft()
                    if not old_hits:
                        self._hits.pop(old_key, None)
                    if len(self._hits) < self.max_clients:
                        break
                if len(self._hits) >= self.max_clients:
                    # Fail closed for a new bucket rather than grow without bound.
                    return False, int(math.ceil(self.window_seconds)), 0

            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
            else:
                while hits and hits[0] <= cutoff:
                    hits.popleft()
            if len(hits) >= limit:
                retry = max(1, int(math.ceil(self.window_seconds - (now - hits[0]))))
                self._hits[key] = hits
                return False, retry, 0
            hits.append(now)
            self._hits[key] = hits
            return True, 0, max(0, limit - len(hits))
