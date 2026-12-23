"""Small fakes shared by the agent tests."""
import inspect
import json

from app.agent.types import LLMReply, ToolCall


class ScriptedLLM:
    """Plays replies in order (the last one repeats). A reply may be a function of the messages so far."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []

    async def generate(self, messages, tools, system):
        self.seen.append(json.loads(json.dumps(messages)))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(messages)
            if inspect.isawaitable(reply):  # a reply function may wait, for tests that need two requests at once
                reply = await reply
        return reply


def call(name, args=None, id="c"):
    return LLMReply(tool_calls=[ToolCall(id, name, args or {})])


def say(text):
    return LLMReply(text=text)


def place_with_real_id(messages):
    """A model that knows the real confirmation id (it read the preview) and calls place_order at once.
    Only our gate stands between this call and a real order: the server would accept the id."""
    for m in reversed(messages):
        if m["role"] == "tool" and m["name"] == "preview_order" and not m["is_error"]:
            return call("place_order", {"confirmation_id": json.loads(m["content"])["confirmation_id"]}, "p")
    return call("place_order", {"confirmation_id": "cf_unknown"}, "p")
