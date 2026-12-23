"""Save and load one user's conversation. Every function takes the user id: there is no way to ask for
another user's session."""
import json
from datetime import datetime

from sqlalchemy.orm import Session as DbSession

from app.agent.gate import Pending
from app.agent.types import Session
from app.models import ChatSession
from app.services.timeutil import to_utc

MAX_MESSAGES = 60  # about 10 to 15 exchanges. Older messages are dropped.


def pending_to_json(p: Pending | None) -> dict | None:
    if p is None:
        return None
    return {"confirmation_id": p.confirmation_id, "expires_at": p.expires_at.isoformat(),
            "high_value": p.high_value, "yes_count": p.yes_count}


def pending_from_json(d: dict | None) -> Pending | None:
    if not d:
        return None
    try:
        return Pending(d["confirmation_id"], to_utc(datetime.fromisoformat(d["expires_at"])),
                       bool(d["high_value"]), int(d["yes_count"]))
    except (KeyError, TypeError, ValueError):
        return None  # a damaged preview is the same as no preview: the user must see a new one


def repair(messages: list) -> list:
    """Cut the history back to its last complete exchange.

    A turn that was cut off (browser closed) can leave an assistant tool call with no result.
    The model would refuse such a history, so we drop that message and everything after it.
    """
    for i, m in enumerate(messages):
        if m.get("role") == "assistant" and m.get("tool_calls"):
            wanted = {c["id"] for c in m["tool_calls"]}
            answered = set()
            for later in messages[i + 1:]:
                if later.get("role") != "tool":
                    break
                answered.add(later.get("call_id"))
            if not wanted <= answered:
                return messages[:i]
    return messages


def trim(messages: list, keep: int = MAX_MESSAGES) -> list:
    """Keep the last `keep` messages, starting at a user message (never in the middle of a tool exchange)."""
    if len(messages) <= keep:
        return messages
    tail = messages[-keep:]
    for i, m in enumerate(tail):
        if m.get("role") == "user":
            return tail[i:]
    return []


def load(db: DbSession, user_id: int) -> Session:
    row = db.get(ChatSession, user_id)
    if row is None:
        return Session()
    return Session(messages=repair(list(row.messages or [])), pending=pending_from_json(row.pending))


def save(db: DbSession, user_id: int, session: Session) -> None:
    messages = json.loads(json.dumps(trim(repair(session.messages))))  # a fresh copy: JSON columns do not see in-place changes
    pending = pending_to_json(session.pending)
    row = db.get(ChatSession, user_id)
    if row is None:
        db.add(ChatSession(user_id=user_id, messages=messages, pending=pending))
    else:
        row.messages, row.pending = messages, pending
    db.commit()


def clear(db: DbSession, user_id: int) -> None:
    row = db.get(ChatSession, user_id)
    if row is not None:
        db.delete(row)
        db.commit()
