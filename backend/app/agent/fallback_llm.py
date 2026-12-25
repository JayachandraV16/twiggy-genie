"""Try the models in order. A model that fails is skipped for a short time, so the next request goes straight on.

The first model gets one retry for a passing problem (timeout, 5xx, a broken reply). Quota and config errors
are not retried: trying again cannot help. The last model (Groq) is never skipped, so there is always one try.
Each Gemini model has its own free limit, so a chain of them gives several separate buckets.

With a `tracker` (see limits.py) the chain also switches BEFORE a limit is hit: models under their soft line go
first, models over it but under the limit come next, models at the limit are not called. The last model is
still tried last and always.
"""
import logging
import time

from app.agent.types import LLMError, LLMReply

log = logging.getLogger("twiggy.llm")


class FallbackLLM:
    def __init__(self, *models, cooldown_seconds: float = 60.0, short_cooldown_seconds: float = 30.0,
                 clock=time.monotonic, tracker=None):
        if not models:
            raise ValueError("FallbackLLM needs at least one model")
        self.models = models
        self.cooldown, self.short_cooldown, self.clock = cooldown_seconds, short_cooldown_seconds, clock
        self._skip_until = [0.0] * len(models)
        self.tracker = tracker

    def _order(self) -> list[int]:
        """Indexes to try, in order. Without a tracker this is the chain order."""
        last = len(self.models) - 1
        if self.tracker is None:
            return list(range(len(self.models)))
        states = {i: self.tracker.state(getattr(self.models[i], "model", "")) for i in range(last)}
        for i, st in states.items():
            if st != "ok":
                log.info("%s is at %s of its limit (%s)", getattr(self.models[i], "model", i), st,
                         self.tracker.describe(getattr(self.models[i], "model", "")))
        ok = [i for i in range(last) if states[i] == "ok"]
        soft = [i for i in range(last) if states[i] == "soft"]
        return ok + soft + [last]

    async def generate(self, messages: list, tools: list, system: str) -> LLMReply:
        problems, last_error = [], None
        for i in self._order():
            model = self.models[i]
            is_last = i == len(self.models) - 1
            if not is_last and self.clock() < self._skip_until[i]:
                continue
            attempts = 2 if i == 0 else 1
            for attempt in range(1, attempts + 1):
                started = self.clock()
                if self.tracker is not None:
                    self.tracker.record(getattr(model, "model", ""))  # every attempt counts, also a failed one
                try:
                    reply = await model.generate(messages, tools, system)
                    log.info("answered by %s (%s) in %.1fs", reply.provider, reply.model or "?", self.clock() - started)
                    return reply
                except LLMError as error:
                    last_error = error
                    problems.append(str(error))
                    log.warning("model %d failed (try %d): %s", i + 1, attempt, error)
                    if not error.retryable:
                        self._skip_until[i] = self.clock() + self.cooldown
                        break
                    if attempt == attempts:
                        self._skip_until[i] = self.clock() + self.short_cooldown
        raise LLMError("; ".join(problems), retryable=last_error.retryable if last_error else False)
