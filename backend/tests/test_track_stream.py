"""Live order status. The clock is ours: a fake sleep moves it, so no test waits."""
import asyncio
from datetime import timedelta

import pytest

from app.models import Order
from app.services import cart as c
from app.services import orders as o
from app.services import track_stream as ts
from app.services import tracking
from tests.conftest import NOON


def place(db, user, dish="D1", quantity=1):
    c.add_to_cart(db, user, dish, quantity, now=NOON)
    return o.place_order(db, user, o.preview_order(db, user, now=NOON)["confirmation_id"], now=NOON)


class Clock:
    def __init__(self):
        self.now = NOON

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


def run(db, user, order_id, clock=None, on_sleep=None, **kw):
    clock = clock or Clock()

    async def sleep(seconds):
        await clock.sleep(seconds)
        if on_sleep:
            on_sleep(clock)

    async def go():
        out = []
        async for event in ts.status_events(lambda: _Session(db), user.id, order_id, now_fn=clock, sleep=sleep, **kw):
            out.append(event)
        return out
    return asyncio.run(go())


class _Session:
    """Lets the stream use the test session as a context manager without closing it."""
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *exc):
        return False


def test_every_status_arrives_once_in_order_and_the_stream_ends(db, make_user):
    u = make_user()
    placed = place(db, u)
    events = run(db, u, placed["order_id"], interval=30)
    statuses = [d["status"] for k, d in events if k == "status"]
    assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert events[-1] == ("end", {"status": "DELIVERED"})


def test_a_connection_after_a_while_starts_at_the_current_status(db, make_user):
    u = make_user()
    placed = place(db, u)
    clock = Clock()
    clock.now = NOON + timedelta(minutes=4)  # prep is 10 minutes: PREPARING
    first = run(db, u, placed["order_id"], clock=clock, interval=60)[0]
    assert first[0] == "status" and first[1]["status"] == "PREPARING"


def test_a_cancel_ends_the_stream(db, make_user):
    u = make_user()
    placed = place(db, u)

    def cancel_after_first_wait(clock):
        if not cancel_after_first_wait.done:
            cancel_after_first_wait.done = True
            tracking.cancel_order(db, u, placed["order_id"], now=clock.now)
    cancel_after_first_wait.done = False
    events = run(db, u, placed["order_id"], on_sleep=cancel_after_first_wait, interval=10)
    assert [d["status"] for k, d in events if k == "status"] == ["PLACED", "CANCELLED"]
    assert events[-1] == ("end", {"status": "CANCELLED"})


def test_the_stream_stops_at_the_time_limit(db, make_user):
    u = make_user()
    placed = place(db, u)
    events = run(db, u, placed["order_id"], interval=10, max_seconds=30)  # never reaches DELIVERED in 30 s
    assert events[-1][0] == "end" and events[-1][1]["status"] == "PLACED"


def test_another_users_order_gives_an_error_and_no_status(db, make_user):
    a, b = make_user(), make_user()
    placed = place(db, a)
    events = run(db, b, placed["order_id"])
    assert [k for k, _ in events] == ["error"] and "No order" in events[0][1]["text"]
    assert "status" not in events[0][1] and "items" not in events[0][1]  # only a message, no order data


def test_a_user_without_orders_gets_an_error(db, make_user):
    assert run(db, make_user(), None)[0][0] == "error"


def test_the_latest_order_is_used_when_there_is_no_id(db, make_user):
    u = make_user()
    placed = place(db, u)
    assert run(db, u, None, interval=60)[0][1]["order_id"] == placed["order_id"]


# ---- the route ----
def sse_lines(text):
    return [line for line in text.splitlines() if line.startswith("event:")]


def test_the_route_needs_a_login(client):
    assert client.get("/api/orders/ORD-1/events").status_code == 401


def test_the_route_streams_the_current_status(client, db, make_user):
    from app.services import auth
    u = make_user()
    token = auth.create_api_token(db, u)
    placed = place(db, u)
    # The order was placed at a past test time, so the real clock says DELIVERED and the stream ends at once.
    r = client.get(f"/api/orders/{placed['order_id']}/events", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert sse_lines(r.text) == ["event: status", "event: end"]


def test_the_route_refuses_too_many_open_streams(client, db, make_user):
    from app.routes_commerce import _streams_open
    from app.services import auth
    u = make_user()
    token = auth.create_api_token(db, u)
    _streams_open[u.id] = ts.MAX_STREAMS_PER_USER
    try:
        r = client.get("/api/orders/latest/events", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 429
    finally:
        _streams_open.pop(u.id, None)


def test_the_open_stream_count_goes_back_to_zero(client, db, make_user):
    from app.routes_commerce import _streams_open
    from app.services import auth
    u = make_user()
    token = auth.create_api_token(db, u)
    placed = place(db, u)
    client.get(f"/api/orders/{placed['order_id']}/events", headers={"Authorization": f"Bearer {token}"})
    assert _streams_open.get(u.id, 0) == 0
