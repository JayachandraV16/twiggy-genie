"""Small shared types for the agent. Messages are plain dicts so that they can be saved as JSON.

Message shapes (the only three):
  {"role": "user", "text": str}
  {"role": "assistant", "text": str | None, "tool_calls": [{"id", "name", "args"}]}
  {"role": "tool", "call_id": str, "name": str, "content": str, "is_error": bool}
"""
import json
from dataclasses import dataclass, field
from typing import Protocol

from app.agent.gate import Pending


class LLMError(Exception):
    """Every provider failed. The message is for the logs, not for the user."""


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


@dataclass
class ToolResult:
    ok: bool
    data: dict | None = None  # the tool's structured output
    text: str = ""  # the error text when ok is False
    blocked: bool = False  # True when our gate refused the call


@dataclass
class Event:
    kind: str  # "tool_call" | "tool_result" | "text" | "error"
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


def assistant_msg(text: str | None, calls: list[ToolCall]) -> dict:
    return {"role": "assistant", "text": text,
            "tool_calls": [{"id": c.id, "name": c.name, "args": c.args} for c in calls]}


def tool_msg(call: ToolCall, result: ToolResult) -> dict:
    content = json.dumps(result.data) if result.ok and result.data is not None else result.text
    return {"role": "tool", "call_id": call.id, "name": call.name, "content": content, "is_error": not result.ok}
