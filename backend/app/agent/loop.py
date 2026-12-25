"""The agent loop: model -> tools -> model, with a call limit and the confirmation gate."""
import logging
from collections.abc import AsyncIterator
from datetime import datetime

from app.agent import gate
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.types import (LLM, Event, LLMError, Session, ToolCall, ToolResult, ToolRunner,
                             assistant_msg, tool_msg, user_msg)

log = logging.getLogger("twiggy.agent")

MAX_TOOL_CALLS = 8

LLM_DOWN_TEXT = "I can't reach my language model right now. Your cart is unchanged. Please try again in a moment."
LIMIT_TEXT = ("I used all my tool calls for this message. Nothing more was done. "
              "Tell me what you would like next and I will continue.")


async def run_turn(llm: LLM, tools: ToolRunner, session: Session, user_text: str, tool_specs: list,
                   now: datetime | None = None, max_calls: int = MAX_TOOL_CALLS) -> AsyncIterator[Event]:
    """Handle one user message. Changes `session` in place and yields events as they happen."""
    session.pending = gate.on_user_message(session.pending, user_text)
    session.messages.append(user_msg(user_text))
    known = {spec["name"] for spec in tool_specs}
    used = 0

    while True:
        # At the limit the model gets no tools, so it can only answer in text.
        try:
            reply = await llm.generate(session.messages, tool_specs if used < max_calls else [], SYSTEM_PROMPT)
        except LLMError as error:
            log.warning("no model could answer: %s", error)  # the text has a status and a short code, never a key
            session.messages.append(assistant_msg(LLM_DOWN_TEXT, []))
            yield Event("error", {"text": LLM_DOWN_TEXT})
            return

        session.messages.append(assistant_msg(reply.text, reply.tool_calls, reply.raw))
        if reply.usage:  # lets the eval script count tokens and cost from real numbers
            yield Event("usage", {"provider": reply.provider, "model": reply.model, **reply.usage})
        if reply.text:
            yield Event("text", {"text": reply.text, "provider": reply.provider})
        if not reply.tool_calls:
            return

        over_limit = False
        for call in reply.tool_calls:
            if used >= max_calls:  # a refused call still needs an answer, or the history is broken
                over_limit = True
                result = ToolResult(False, text="Blocked: the tool call limit for this message is used up.", blocked=True)
                session.messages.append(tool_msg(call, result))
                continue
            used += 1
            yield Event("tool_call", {"name": call.name, "args": call.args})
            result = await _run_one(tools, session, call, known, now)
            session.pending = gate.on_tool_result(session.pending, call.name, result.data, result.ok)
            session.messages.append(tool_msg(call, result))
            yield Event("tool_result", {"name": call.name, "ok": result.ok, "blocked": result.blocked,
                                        "data": result.data, "text": result.text})

        if over_limit:
            session.messages.append(assistant_msg(LIMIT_TEXT, []))
            yield Event("text", {"text": LIMIT_TEXT, "provider": "limit"})
            return


async def _run_one(tools: ToolRunner, session: Session, call: ToolCall, known: set, now) -> ToolResult:
    if call.name not in known:
        return ToolResult(False, text=f"Unknown tool '{call.name}'. Use one of: {', '.join(sorted(known))}.")
    args = call.args
    if call.name == "place_order":
        decision = gate.check_place_order(session.pending, now)
        if not decision.allowed:
            return ToolResult(False, text=decision.reason, blocked=True)
        args = decision.args  # the gate's arguments, never the model's
    try:
        return await tools.call(call.name, args)
    except Exception as error:  # a broken tool must not break the turn
        return ToolResult(False, text=f"The tool failed: {type(error).__name__}. Try again or tell the user.")
