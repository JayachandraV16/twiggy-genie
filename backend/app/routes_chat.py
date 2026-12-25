"""The chat route: one user message in, a stream of agent events out (Server-Sent Events)."""
import json
import logging
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, field_validator

from app.agent import store
from app.agent.fallback_llm import FallbackLLM
from app.agent.gemini_llm import GeminiLLM
from app.agent.groq_llm import GroqLLM
from app.agent.limits import UsageTracker, parse_limits
from app.agent.loop import run_turn
from app.agent.tools import ToolsUnavailable, open_tools
from app.config import settings
from app.deps import GENIE_SECONDS, current_user, rate_limited
from app.models import User
from app.services import auth
from app.services.ratelimit import chat_ip_limiter, chat_limiter

log = logging.getLogger("twiggy.chat")
router = APIRouter(prefix="/api/chat")

MAX_MESSAGE_CHARS = 1000
BUSY_SECONDS = 120  # a turn that never finished cannot lock a user out for longer than this
TOOLS_DOWN_TEXT = "I can't reach my tools right now. Nothing was changed. Please try again in a moment."
BROKEN_TEXT = "Something went wrong on my side. Nothing was ordered. Please try again."


class ChatBody(BaseModel):
    message: str

    @field_validator("message")
    @classmethod
    def check(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The message is empty.")
        if len(value) > MAX_MESSAGE_CHARS:
            raise ValueError(f"The message is longer than {MAX_MESSAGE_CHARS} characters.")
        return value


_llm = None


def default_make_llm():
    """Gemini models in order, then Groq. Built once, so the "skip a failed model" memory lasts across requests."""
    global _llm
    if _llm is None:
        _llm = FallbackLLM(*gemini_chain(), GroqLLM(settings.groq_api_key, settings.groq_model),
                           tracker=UsageTracker(parse_limits(settings.gemini_limits)))
    return _llm


def gemini_chain() -> list:
    """The main Gemini model, then the backups from GEMINI_FALLBACK_MODELS. Blanks and repeats are dropped."""
    names = [settings.gemini_model] + settings.gemini_fallback_models.split(",")
    unique = list(dict.fromkeys(n.strip() for n in names if n.strip()))
    return [GeminiLLM(settings.gemini_api_key, name) for name in unique]


def default_mcp_url() -> str:
    return settings.mcp_url or f"http://127.0.0.1:{os.environ.get('PORT', '8000')}/mcp"


def is_busy(state, user_id: int) -> bool:
    started = state.busy.get(user_id)
    return started is not None and time.monotonic() - started < BUSY_SECONDS


def sse(kind: str, data: dict) -> str:
    return f"event: {kind}\ndata: {json.dumps(data)}\n\n"


@router.get("")
def history(request: Request, user: User = Depends(current_user)):
    """The user's own conversation, as plain text turns."""
    with request.app.state.session_factory() as db:
        session = store.load(db, user.id)
    return {"messages": [{"role": m["role"], "text": m["text"]} for m in session.messages
                         if m["role"] in ("user", "assistant") and m.get("text")],
            "waiting_for_confirmation": session.pending is not None}


@router.delete("", status_code=204)
def reset(request: Request, user: User = Depends(current_user)):
    if is_busy(request.app.state, user.id):
        raise HTTPException(409, "Genie is still answering. Wait for it to finish.")
    with request.app.state.session_factory() as db:
        store.clear(db, user.id)


@router.post("", dependencies=[Depends(rate_limited(chat_ip_limiter))])
async def chat(body: ChatBody, request: Request, user: User = Depends(current_user)):
    wait = chat_limiter.check(f"user:{user.id}")
    if wait:
        raise HTTPException(429, f"You are sending messages too fast. Try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})
    state = request.app.state
    if is_busy(state, user.id):  # two turns at once would both load the old history
        raise HTTPException(409, "Genie is still answering your last message. Wait for it to finish.")
    try:
        with state.session_factory() as db:
            session = store.load(db, user.id)
    except Exception:
        log.exception("could not load the chat session")
        raise HTTPException(503, "The conversation could not be loaded. Please try again.") from None

    user_id, message = user.id, body.message
    state.busy[user_id] = time.monotonic()

    async def events():
        try:
            llm = state.make_llm()
            token = auth.make_signed_token(user_id, "genie", GENIE_SECONDS)  # stays on the server
            try:
                async with state.open_tools(state.mcp_url, token) as tools:
                    async for event in run_turn(llm, tools, session, message, tools.specs):
                        yield sse(event.kind, event.data)
            except ToolsUnavailable:
                yield sse("error", {"text": TOOLS_DOWN_TEXT})
            except Exception:  # never show the client what broke
                log.exception("chat turn failed")
                yield sse("error", {"text": BROKEN_TEXT})
            yield sse("done", {})
        finally:  # also runs when the browser disconnects: keep what was said and what is waiting
            try:
                with state.session_factory() as db:
                    store.save(db, user_id, session)
            except Exception:
                log.exception("could not save the chat session")
            state.busy.pop(user_id, None)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
