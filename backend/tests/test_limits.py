"""Switching models BEFORE a free limit is reached."""
import asyncio
from datetime import datetime, timezone

import pytest

from app.agent.fallback_llm import FallbackLLM
from app.agent.limits import PACIFIC, UsageTracker, parse_limits
from app.agent.types import LLMError, LLMReply


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def tracker(limits="a=10/100", **kw):
    clock = Clock()
    return UsageTracker(parse_limits(limits), clock=clock, **kw), clock


def use(t, model, times):
    for _ in range(times):
        t.record(model)


# ---- the numbers ------------------------------------------------------------------------------

def test_a_model_with_no_limit_is_always_ok():
    t, _ = tracker("a=10/100")
    use(t, "other", 5000)
    assert t.state("other") == "ok"


def test_ok_soft_hard_by_the_minute():
    t, _ = tracker("a=10/1000")  # soft line = 8
    use(t, "a", 7)
    assert t.state("a") == "ok"
    use(t, "a", 1)
    assert t.state("a") == "soft"
    use(t, "a", 2)
    assert t.state("a") == "hard"


def test_ok_soft_hard_by_the_day():
    t, clock = tracker("a=1000/10")
    for _ in range(7):
        use(t, "a", 1)
        clock.now += 61  # a new minute each time, so only the day count grows
    assert t.state("a") == "ok"
    use(t, "a", 1)
    assert t.state("a") == "soft"
    use(t, "a", 2)
    assert t.state("a") == "hard"


def test_the_minute_window_slides():
    t, clock = tracker("a=10/1000")
    use(t, "a", 10)
    assert t.state("a") == "hard"
    clock.now += 59
    assert t.state("a") == "hard"
    clock.now += 2  # now more than 60 s after the requests
    assert t.state("a") == "ok" and t.counts("a")[0] == 0


def test_the_daily_count_resets_at_midnight_pacific_not_utc():
    start = datetime(2026, 12, 25, 23, 59, 0, tzinfo=PACIFIC).timestamp()
    t = UsageTracker(parse_limits("a=1000/10"), clock=(clock := Clock(start)))
    use(t, "a", 10)
    assert t.state("a") == "hard"
    clock.now += 30  # still 25 Dec in Pacific time
    assert t.state("a") == "hard"
    clock.now += 60  # 00:00:30 on 26 Dec in Pacific time
    assert t.counts("a")[1] == 0 and t.state("a") == "ok"
    # the same moments in UTC would have crossed midnight 8 hours earlier: prove that we do not use UTC
    assert datetime.fromtimestamp(start, timezone.utc).date() == datetime(2026, 12, 26).date()


def test_each_model_is_counted_on_its_own():
    t, _ = tracker("a=10/100,b=10/100")
    use(t, "a", 10)
    assert t.state("a") == "hard" and t.state("b") == "ok"


def test_a_limit_of_one_still_has_a_soft_line():
    t, _ = tracker("a=1/1")
    assert t.state("a") == "ok"
    use(t, "a", 1)
    assert t.state("a") == "hard"


def test_describe_is_readable():
    t, _ = tracker("a=15/500")
    use(t, "a", 3)
    assert t.describe("a") == "3/15 per minute, 3/500 today"


@pytest.mark.parametrize("text,expected", [
    ("a=15/500", {"a": (15, 500)}),
    (" a = 15 / 500 , b=1/2 ", {"a": (15, 500), "b": (1, 2)}),
    ("", {}), (None, {}),
    ("a=15", {}), ("a=x/5", {}), ("a=0/5", {}), ("=5/5", {}), ("a=-1/5", {}), ("junk", {}),
    ("a=15/500,broken,b=2/3", {"a": (15, 500), "b": (2, 3)}),  # one bad entry does not drop the others
])
def test_parse_limits(text, expected):
    assert parse_limits(text) == expected


# ---- the chain uses the numbers ---------------------------------------------------------------

class Model:
    def __init__(self, name, *results):
        self.model, self.results, self.calls = name, list(results), 0

    async def generate(self, messages, tools, system):
        self.calls += 1
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return LLMReply(text=result, provider="x", model=self.model)


def run(llm):
    return asyncio.run(llm.generate([], [], ""))


def chain(limits, *models):
    t, clock = tracker(limits)
    return FallbackLLM(*models, tracker=t), t, clock


def test_a_model_near_its_limit_is_passed_over_before_it_fails():
    a, b, last = Model("a", "from a"), Model("b", "from b"), Model("last", "from last")
    llm, t, _ = chain("a=10/1000,b=10/1000", a, b, last)
    use(t, "a", 8)  # a is at its soft line
    assert run(llm).text == "from b" and a.calls == 0


def test_when_every_model_is_over_the_soft_line_the_one_still_under_its_limit_beats_the_last_model():
    a, b, last = Model("a", "from a"), Model("b", "from b"), Model("last", "from last")
    llm, t, _ = chain("a=10/1000,b=10/1000", a, b, last)
    use(t, "a", 9)
    use(t, "b", 8)
    assert run(llm).text == "from a" and last.calls == 0  # soft models keep the chain order


def test_a_model_at_its_limit_is_never_called_but_the_last_model_still_is():
    a, last = Model("a", "from a"), Model("last", "from last")
    llm, t, _ = chain("a=10/1000", a, last)
    use(t, "a", 10)
    assert run(llm).text == "from last" and a.calls == 0


def test_the_ok_models_come_before_the_soft_ones_whatever_the_chain_order():
    a, b, c, last = Model("a", "A"), Model("b", "B"), Model("c", "C"), Model("last", "L")
    llm, t, _ = chain("a=10/1000,b=10/1000,c=10/1000", a, b, c, last)
    use(t, "a", 8)
    use(t, "b", 8)
    assert run(llm).text == "C"


def test_every_attempt_is_counted_also_a_failed_one():
    a, last = Model("a", LLMError("a: HTTP 429")), Model("last", "L")
    llm, t, _ = chain("a=10/1000", a, last)
    run(llm)
    assert t.counts("a")[0] == 1


def test_calls_are_counted_so_the_switch_happens_by_itself_after_enough_requests():
    a, b, last = Model("a", "A"), Model("b", "B"), Model("last", "L")
    llm, t, _ = chain("a=10/1000,b=10/1000", a, b, last)
    answers = [run(llm).text for _ in range(12)]
    assert answers[:8] == ["A"] * 8 and answers[8:] == ["B"] * 4  # a was left at its soft line (8 of 10)


def test_after_the_minute_passes_the_first_model_is_used_again():
    a, b, last = Model("a", "A"), Model("b", "B"), Model("last", "L")
    llm, t, clock = chain("a=10/1000", a, b, last)
    use(t, "a", 8)
    assert run(llm).text == "B"
    clock.now += 61
    assert run(llm).text == "A"


def test_without_a_tracker_the_chain_is_unchanged():
    a, last = Model("a", "A"), Model("last", "L")
    assert run(FallbackLLM(a, last)).text == "A"


def test_the_app_builds_its_tracker_from_the_settings(monkeypatch):
    from app import routes_chat
    monkeypatch.setattr(routes_chat, "_llm", None)
    monkeypatch.setattr(routes_chat.settings, "gemini_limits", "gemini-3.5-flash-lite=3/9")
    llm = routes_chat.default_make_llm()
    assert llm.tracker.limits == {"gemini-3.5-flash-lite": (3, 9)}
    monkeypatch.setattr(routes_chat, "_llm", None)
