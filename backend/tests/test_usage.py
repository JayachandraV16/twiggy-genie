"""Token counts: each provider's numbers reach the loop's `usage` event, and bad numbers are dropped."""
import asyncio

import httpx2
import pytest

from app.agent.gemini_llm import from_gemini_response
from app.agent.groq_llm import from_groq_response
from app.agent.loop import run_turn
from app.agent.types import LLMReply, Session, clean_usage

GEMINI_TEXT = {"candidates": [{"content": {"parts": [{"text": "hi"}]}}]}
GROQ_TEXT = {"choices": [{"message": {"content": "hi"}}]}


def gemini(meta):
    return from_gemini_response(httpx2.Response(200, json={**GEMINI_TEXT, **({"usageMetadata": meta} if meta is not None else {})}))


def groq(usage):
    return from_groq_response(httpx2.Response(200, json={**GROQ_TEXT, **({"usage": usage} if usage is not None else {})}))


def test_gemini_counts_thinking_tokens_as_output():
    reply = gemini({"promptTokenCount": 1000, "candidatesTokenCount": 40, "thoughtsTokenCount": 60})
    assert reply.usage == {"input_tokens": 1000, "output_tokens": 100}


def test_gemini_without_thinking_tokens():
    assert gemini({"promptTokenCount": 10, "candidatesTokenCount": 5}).usage == {"input_tokens": 10, "output_tokens": 5}


@pytest.mark.parametrize("meta", [None, {}, {"promptTokenCount": "9"}, {"promptTokenCount": -1, "candidatesTokenCount": 3},
                                  {"promptTokenCount": 9, "candidatesTokenCount": True}, {"promptTokenCount": 9, "candidatesTokenCount": 1.5},
                                  {"promptTokenCount": 9, "candidatesTokenCount": "x", "thoughtsTokenCount": 1}, "text", [1]])
def test_gemini_bad_or_missing_usage_gives_none_and_the_reply_still_works(meta):
    reply = gemini(meta)
    assert reply.usage is None and reply.text == "hi"


def test_groq_usage():
    assert groq({"prompt_tokens": 800, "completion_tokens": 25}).usage == {"input_tokens": 800, "output_tokens": 25}


@pytest.mark.parametrize("usage", [None, {}, {"prompt_tokens": 5}, {"prompt_tokens": "5", "completion_tokens": 1}, "x", 7])
def test_groq_bad_or_missing_usage_gives_none_and_the_reply_still_works(usage):
    reply = groq(usage)
    assert reply.usage is None and reply.text == "hi"


def test_clean_usage_rules():
    assert clean_usage(0, 0) == {"input_tokens": 0, "output_tokens": 0}
    assert clean_usage(True, 1) is None and clean_usage(1, None) is None and clean_usage(-1, 1) is None


class OneReply:
    def __init__(self, reply):
        self.reply = reply

    async def generate(self, messages, tools, system):
        return self.reply


def events_for(reply):
    async def go():
        return [e async for e in run_turn(OneReply(reply), None, Session(), "hello", [])]
    return asyncio.run(go())


def test_the_loop_emits_a_usage_event_before_the_text():
    events = events_for(LLMReply(text="hi", provider="gemini", model="gemini-3.1-flash-lite", usage={"input_tokens": 7, "output_tokens": 3}))
    assert [e.kind for e in events] == ["usage", "text"]
    assert events[0].data == {"provider": "gemini", "model": "gemini-3.1-flash-lite", "input_tokens": 7, "output_tokens": 3}


def test_no_usage_means_no_usage_event():
    assert [e.kind for e in events_for(LLMReply(text="hi", provider="x"))] == ["text"]
