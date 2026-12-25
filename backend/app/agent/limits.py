"""Counts our own requests per model and says when a model is close to its free limit.

Gemini has two limits per model: requests per minute (RPM) and requests per day (RPD). The daily count
resets at midnight Pacific time. Before each call, FallbackLLM asks `state(model)`:
  "ok"    under the soft line (80% of a limit by default)
  "soft"  at or over the soft line, but under the limit: use only if no "ok" model is left
  "hard"  at the limit: do not call
A model with no limit set is always "ok". All attempts count, also the ones that failed, to stay on the safe side.

What this cannot see: requests that other programs make with the same API key. The reactive skip in
FallbackLLM (after a 429) stays as the backstop. The counts live in memory, so a restart sets them to zero.
"""
import logging
import time
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

log = logging.getLogger("twiggy.llm")

PACIFIC = ZoneInfo("America/Los_Angeles")  # Google resets the daily quota at midnight Pacific time
MINUTE = 60.0


def parse_limits(text: str) -> dict[str, tuple[int, int]]:
    """'model-a=15/500, model-b=10/250' -> {'model-a': (15, 500), ...}. A bad entry is skipped and logged."""
    limits = {}
    for entry in (text or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            name, _, pair = entry.partition("=")
            rpm, _, rpd = pair.partition("/")
            name, rpm, rpd = name.strip(), int(rpm), int(rpd)
            if not name or rpm < 1 or rpd < 1:
                raise ValueError
            limits[name] = (rpm, rpd)
        except ValueError:
            log.warning("ignored a bad model limit entry: %r (use name=RPM/RPD)", entry[:60])
    return limits


class UsageTracker:
    def __init__(self, limits: dict[str, tuple[int, int]], soft: float = 0.8, clock=time.time):
        self.limits, self.soft, self.clock = limits, soft, clock
        self._recent: dict[str, deque] = {}
        self._day: dict[str, tuple[object, int]] = {}  # model -> (pacific date, count)

    def _today(self, now: float):
        return datetime.fromtimestamp(now, PACIFIC).date()

    def counts(self, model: str) -> tuple[int, int]:
        """(requests in the last 60 seconds, requests today)."""
        now = self.clock()
        recent = self._recent.get(model)
        if recent is not None:
            while recent and recent[0] <= now - MINUTE:
                recent.popleft()
        day, count = self._day.get(model, (None, 0))
        return (len(recent) if recent is not None else 0), (count if day == self._today(now) else 0)

    def record(self, model: str) -> None:
        now = self.clock()
        self._recent.setdefault(model, deque()).append(now)
        today = self._today(now)
        day, count = self._day.get(model, (today, 0))
        self._day[model] = (today, (count if day == today else 0) + 1)

    def state(self, model: str) -> str:
        if model not in self.limits:
            return "ok"
        rpm, rpd = self.limits[model]
        used_minute, used_day = self.counts(model)
        if used_minute >= rpm or used_day >= rpd:
            return "hard"
        if used_minute >= max(1, int(rpm * self.soft)) or used_day >= max(1, int(rpd * self.soft)):
            return "soft"
        return "ok"

    def describe(self, model: str) -> str:
        """A short text for the logs, such as '12/15 per minute, 40/500 today'."""
        rpm, rpd = self.limits.get(model, (0, 0))
        used_minute, used_day = self.counts(model)
        return f"{used_minute}/{rpm or '-'} per minute, {used_day}/{rpd or '-'} today"
