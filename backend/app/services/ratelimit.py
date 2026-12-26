"""A small in-memory rate limiter. One server only: the counts are not shared between servers."""
import math
import time
from collections import deque


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self.hits: dict[str, deque[float]] = {}

    def check(self, key: str, now: float | None = None) -> int:
        """0 if the request is allowed (and counted). Otherwise the seconds to wait."""
        now = time.time() if now is None else now
        q = self.hits.setdefault(key, deque())
        while q and q[0] <= now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            return max(1, math.ceil(q[0] + self.window - now))
        q.append(now)
        if len(self.hits) > 10_000:  # forget clients that have been quiet for a whole window
            self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > now - self.window}
        return 0

    def reset(self) -> None:
        self.hits.clear()


eval_token_limiter = RateLimiter(limit=10, window_seconds=60)
auth_limiter = RateLimiter(limit=20, window_seconds=60)
chat_limiter = RateLimiter(limit=20, window_seconds=60)  # per user
group_limiter = RateLimiter(limit=60, window_seconds=60)  # per address, for the public friend routes
chat_ip_limiter = RateLimiter(limit=60, window_seconds=60)  # per client address: new eval users cannot dodge the limit
