"""Live order status for the chat. Status is calculated from placed_at (no worker), so this only looks at the clock.

`status_events` yields ("status", data) when the status changes, then ("end", data) when the order is over.
The first event is the status at the time of connecting. The web page shows later changes only.
"""
import asyncio
from datetime import datetime
from typing import AsyncIterator, Callable

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.models import User
from app.services import tracking
from app.services.errors import RuleError

FINAL = {"DELIVERED", "CANCELLED"}
INTERVAL_SECONDS = 5.0
MAX_SECONDS = 90 * 60  # a stream never stays open longer than this
MAX_STREAMS_PER_USER = 3


async def status_events(
    session_factory: Callable[[], Session], user_id: int, order_id: str | None, *,
    interval: float = INTERVAL_SECONDS, max_seconds: float = MAX_SECONDS,
    now_fn: Callable[[], datetime | None] = lambda: None, sleep=asyncio.sleep,
) -> AsyncIterator[tuple[str, dict]]:
    def read() -> dict:
        with session_factory() as db:
            user = db.get(User, user_id)
            if user is None:
                raise RuleError("Your account was not found. Log in again.")
            return tracking.track_order(db, user, order_id, now_fn())

    last, waited = None, 0.0
    while True:
        try:
            info = await run_in_threadpool(read)
        except RuleError as error:  # another user's order looks like a missing one, so this is the same answer
            yield "error", {"text": str(error)}
            return
        if info["status"] != last:
            last = info["status"]
            yield "status", {"order_id": info["order_id"], "status": info["status"],
                             "minutes_remaining": info["minutes_remaining"], "can_cancel": info["can_cancel"]}
        if last in FINAL:
            yield "end", {"status": last}
            return
        if waited >= max_seconds:
            yield "end", {"status": last}
            return
        await sleep(interval)
        waited += interval
