"""Per-contact rate limit for inbound texts (sliding window, in memory).

One small instance serves the whole sandbox (at most 100 contacts), so in-process state is enough.
A restart forgets the windows, which only ever errs on the side of answering.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable

WINDOW_SECONDS = 600


class RateLimiter:
    def __init__(self, limit: int, window: float = WINDOW_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._warned: dict[str, float] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> str:
        """Record one text. Returns "ok", "warn" (first text over the limit) or "drop"."""
        if self.limit <= 0:
            return "ok"
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) < self.limit:
                hits.append(now)
                return "ok"
            warned = self._warned.get(key)
            if warned is not None and now - warned < self.window:
                return "drop"
            self._warned[key] = now
            return "warn"
