"""In-process rate limiter: at most ``per_minute`` requests in any 60 s and ``per_hour`` in any 3600 s.

The dashboard is one process, so memory is enough; limits reset on restart. Sliding windows rather than refilling
buckets so the Retry-After value is exact.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable


class RateLimiter:
    def __init__(self, per_minute: int = 10, per_hour: int = 100, clock: Callable[[], float] = time.monotonic):
        self._windows = ((60.0, per_minute), (3600.0, per_hour))
        self._hits: deque[float] = deque()
        self._clock = clock
        self._lock = threading.Lock()

    def check(self) -> int:
        """0 and the request is counted, or the Retry-After seconds (>= 1) and nothing is counted."""
        with self._lock:
            now = self._clock()
            while self._hits and now - self._hits[0] >= 3600.0:
                self._hits.popleft()
            wait = 0.0
            for span, limit in self._windows:
                recent = [t for t in self._hits if now - t < span]
                if len(recent) >= limit:
                    wait = max(wait, span - (now - recent[len(recent) - limit]))
            if wait > 0:
                return max(1, math.ceil(wait))
            self._hits.append(now)
            return 0
