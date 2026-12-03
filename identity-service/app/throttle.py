"""
Failed-attempt throttling for login and MFA.

Without this, /auth/login accepts unlimited password guesses and unlimited
6-digit TOTP guesses. This is a sliding-window counter: once a key (an email,
an IP, a user id) racks up `max_failures` failures inside `window_seconds`,
further attempts are refused until the oldest failure ages out.

Known limits, on purpose, for a single-process demo:
- State lives in memory, so it resets on restart and is not shared between
  replicas. A multi-replica deployment needs Redis (or similar) behind this
  same interface.
- Locking by email lets someone deliberately lock a victim out for the window.
  That trade-off is accepted here; the lock is temporary and is logged.
"""
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict


class FailureThrottle:
    def __init__(self, max_failures: int, window_seconds: int,
                 clock: Callable[[], float] = time.monotonic):
        self.max_failures = max_failures
        self.window = window_seconds
        self._clock = clock
        self._failures: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> Deque[float]:
        q = self._failures.get(key)
        if q is None:
            return deque()
        while q and now - q[0] >= self.window:
            q.popleft()
        if not q:
            del self._failures[key]
            return deque()
        return q

    def retry_after(self, key: str) -> int:
        """Seconds until `key` may try again; 0 means it is allowed now."""
        with self._lock:
            now = self._clock()
            q = self._prune(key, now)
            if len(q) < self.max_failures:
                return 0
            return max(1, int(q[0] + self.window - now) + 1)

    def record_failure(self, key: str) -> int:
        """Record a failure and return how many are now inside the window."""
        with self._lock:
            now = self._clock()
            self._prune(key, now)
            q = self._failures.setdefault(key, deque())
            q.append(now)
            return len(q)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
