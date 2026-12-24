import asyncio

import pytest

from app.agent.fallback_llm import FallbackLLM
from app.agent.types import LLMError, LLMReply


class Model:
    def __init__(self, name, *results):
        self.name, self.results, self.calls = name, list(results), 0

    async def generate(self, messages, tools, system):
        self.calls += 1
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return LLMReply(text=result, provider=self.name)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def run(llm):
    return asyncio.run(llm.generate([], [], ""))


def test_the_main_model_answers_when_it_works():
    main, backup = Model("gemini", "from gemini"), Model("groq", "from groq")
    assert run(FallbackLLM(main, backup)).provider == "gemini" and backup.calls == 0


@pytest.mark.parametrize("error", ["gemini: HTTP 429 (RESOURCE_EXHAUSTED)", "gemini: timeout", "gemini: HTTP 500"])
def test_the_backup_answers_when_the_main_model_fails(error):
    llm = FallbackLLM(Model("gemini", LLMError(error)), Model("groq", "from groq"))
    assert run(llm).provider == "groq"


def test_both_down_gives_one_error_naming_both_without_secrets():
    llm = FallbackLLM(Model("gemini", LLMError("gemini: HTTP 429")), Model("groq", LLMError("groq: timeout")))
    with pytest.raises(LLMError) as info:
        run(llm)
    assert str(info.value) == "gemini: HTTP 429; groq: timeout"


def test_a_failed_main_model_is_skipped_for_the_cooldown_then_tried_again():
    clock, main, backup = Clock(), Model("gemini", LLMError("down"), "back again"), Model("groq", "from groq")
    llm = FallbackLLM(main, backup, cooldown_seconds=60, clock=clock)
    assert run(llm).provider == "groq" and main.calls == 1
    clock.now += 30
    assert run(llm).provider == "groq" and main.calls == 1  # not even tried: no waiting for a timeout
    clock.now += 31
    assert run(llm).provider == "gemini" and main.calls == 2


def test_during_the_cooldown_a_failing_backup_still_reports_its_own_error():
    clock = Clock()
    llm = FallbackLLM(Model("gemini", LLMError("gemini: timeout")), Model("groq", LLMError("groq: HTTP 500")), clock=clock)
    with pytest.raises(LLMError):
        run(llm)
    with pytest.raises(LLMError) as info:
        run(llm)
    assert str(info.value) == "groq: HTTP 500"


def test_a_bug_in_the_main_model_is_not_hidden():
    llm = FallbackLLM(Model("gemini", TypeError("a bug")), Model("groq", "from groq"))
    with pytest.raises(TypeError):
        run(llm)


# ---- a passing problem gets one retry; quota and config errors do not -------------------------

def passing(text="gemini: HTTP 503 (UNAVAILABLE)"):
    return LLMError(text, retryable=True)


def test_a_passing_problem_is_retried_once_and_the_backup_is_not_needed():
    main, backup = Model("gemini", passing(), "second try works"), Model("groq", "from groq")
    assert run(FallbackLLM(main, backup)).provider == "gemini" and main.calls == 2 and backup.calls == 0


def test_a_problem_that_stays_goes_to_the_backup_after_two_tries_with_the_short_cooldown():
    clock, main, backup = Clock(), Model("gemini", passing()), Model("groq", "from groq")
    llm = FallbackLLM(main, backup, cooldown_seconds=60, short_cooldown_seconds=30, clock=clock)
    assert run(llm).provider == "groq" and main.calls == 2
    clock.now += 29
    run(llm)
    assert main.calls == 2  # still benched
    clock.now += 2
    run(llm)
    assert main.calls == 4  # tried again after 30 seconds, not 60


@pytest.mark.parametrize("error", ["gemini: HTTP 429 (RESOURCE_EXHAUSTED)", "gemini: HTTP 400", "gemini: HTTP 403"])
def test_quota_and_config_errors_are_not_retried_and_use_the_long_cooldown(error):
    clock, main, backup = Clock(), Model("gemini", LLMError(error)), Model("groq", "from groq")
    llm = FallbackLLM(main, backup, cooldown_seconds=60, short_cooldown_seconds=30, clock=clock)
    assert run(llm).provider == "groq" and main.calls == 1
    clock.now += 45
    run(llm)
    assert main.calls == 1  # 45 s is past the short cooldown but inside the long one


def test_all_the_problems_are_named_when_everything_fails():
    llm = FallbackLLM(Model("gemini", passing("gemini: timeout (ReadTimeout)")), Model("groq", LLMError("groq: HTTP 429")))
    with pytest.raises(LLMError) as info:
        run(llm)
    assert str(info.value) == "gemini: timeout (ReadTimeout); gemini: timeout (ReadTimeout); groq: HTTP 429"
