"""Try the main model; if it fails, use the backup. A failed main model is skipped for a short time.

A passing problem (timeout, 5xx) gets one retry of the main model first. Quota or config errors do not:
trying again cannot help, and the backup is much weaker (Groq's free tier is about 8,000 tokens a minute).
"""
import logging
import time

from app.agent.types import LLMError, LLMReply

log = logging.getLogger("twiggy.llm")


class FallbackLLM:
    def __init__(self, primary, secondary, cooldown_seconds: float = 60.0, short_cooldown_seconds: float = 30.0,
                 clock=time.monotonic):
        self.primary, self.secondary = primary, secondary
        self.cooldown, self.short_cooldown, self.clock = cooldown_seconds, short_cooldown_seconds, clock
        self._skip_until = 0.0

    async def generate(self, messages: list, tools: list, system: str) -> LLMReply:
        problems = []
        if self.clock() >= self._skip_until:
            for attempt in (1, 2):
                started = self.clock()
                try:
                    reply = await self.primary.generate(messages, tools, system)
                    log.info("answered by %s in %.1fs", reply.provider, self.clock() - started)
                    return reply
                except LLMError as error:
                    problems.append(str(error))
                    log.warning("main model failed (try %d): %s", attempt, error)
                    if not error.retryable:
                        self._skip_until = self.clock() + self.cooldown
                        break
                    if attempt == 2:
                        self._skip_until = self.clock() + self.short_cooldown
        started = self.clock()
        try:
            reply = await self.secondary.generate(messages, tools, system)
            log.info("answered by %s in %.1fs", reply.provider, self.clock() - started)
            return reply
        except LLMError as error:
            problems.append(str(error))
            raise LLMError("; ".join(problems), retryable=error.retryable) from None
