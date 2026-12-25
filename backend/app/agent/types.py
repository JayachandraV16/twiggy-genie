"""Small shared types for the agent. Messages are plain dicts so that they can be saved as JSON.

Message shapes (the only three):
  {"role": "user", "text": str}
  {"role": "assistant", "text": str | None, "tool_calls": [{"id", "name", "args"}], "raw": {...} (optional)}
  {"role": "tool", "call_id": str, "name": str, "content": str, "is_error": bool}
"""
import json
from dataclasses import dataclass, field
from typing import Protocol

from app.agent.gate import Pending


class LLMError(Exception):
    """A model call failed. The message is for the logs, not for the user.

    `retryable` is True for a passing problem (timeout, network, 5xx, an empty or broken reply) and
    False when trying again cannot help (quota, a bad key, a bad request, a blocked prompt).
    """

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMReply:
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    provider: str = ""
    model: str = ""  # the exact model that answered (the cost differs by model)
    raw: dict | None = None  # the provider's own reply parts (Gemini thought signatures), replayed unchanged
    usage: dict | None = None  # {"input_tokens": int, "output_tokens": int} as the provider counted them


def clean_usage(input_tokens: object, output_tokens: object) -> dict | None:
    """Token counts from a provider. Only whole numbers of 0 or more are accepted; anything else gives None."""
    counts = (input_tokens, output_tokens)
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in counts):
        return None
    return {"input_tokens": input_tokens, "output_tokens": output_tokens}


@dataclass
class ToolResult:
    ok: bool
    data: dict | None = None  # the tool's structured output
    text: str = ""  # the error text when ok is False
    blocked: bool = False  # True when our gate refused the call


@dataclass
class Event:
    kind: str  # "tool_call" | "tool_result" | "text" | "error" | "usage"
    data: dict


@dataclass
class Session:
    messages: list = field(default_factory=list)
    pending: Pending | None = None


class LLM(Protocol):
    async def generate(self, messages: list, tools: list, system: str) -> LLMReply: ...


class ToolRunner(Protocol):
    async def call(self, name: str, args: dict) -> ToolResult: ...


def user_msg(text: str) -> dict:
    return {"role": "user", "text": text}


def assistant_msg(text: str | None, calls: list[ToolCall], raw: dict | None = None) -> dict:
    msg = {"role": "assistant", "text": text,
           "tool_calls": [{"id": c.id, "name": c.name, "args": c.args} for c in calls]}
    if raw is not None:
        msg["raw"] = raw
    return msg


def tool_msg(call: ToolCall, result: ToolResult) -> dict:
    content = json.dumps(result.data) if result.ok and result.data is not None else result.text
    return {"role": "tool", "call_id": call.id, "name": call.name, "content": content, "is_error": not result.ok}
