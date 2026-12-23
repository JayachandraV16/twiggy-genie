"""Chat -> stored history -> real /mcp loopback -> real services -> database. Only the model is scripted."""
import json
import socket
import threading
import time
from contextlib import asynccontextmanager

import httpx2
import pytest
import uvicorn
from sqlalchemy.orm import sessionmaker

from app import models
from app.agent.tools import open_tools
from app.config import settings
from app.database import get_db
from app.main import create_app
from app.services import ratelimit
from tests.helpers import ScriptedLLM, call, place_with_real_id, say


class Server:
    def __init__(self, app, base):
        self.app, self.base, self.scripts, self.tokens = app, base, [], []
        app.state.make_llm = lambda: self.scripts.pop(0)
        app.state.open_tools = self.recording_open_tools

    @asynccontextmanager
    async def recording_open_tools(self, url, token):
        self.tokens.append(token)
        async with open_tools(url, token) as tools:
            yield tools

    def next(self, *replies):
        self.scripts.append(ScriptedLLM(*replies))

    def user(self, **profile):
        body = {"diet": "veg", "city": "Bengaluru", "budget": 1000, **profile}
        token = httpx2.post(self.base + "/api/eval/token", json=body).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    def chat(self, headers, text):
        return httpx2.post(self.base + "/api/chat", json={"message": text}, headers=headers, timeout=30)


@pytest.fixture()
def server(db, monkeypatch):
    monkeypatch.setattr(settings, "enforce_opening_hours", False)
    for limiter in (ratelimit.eval_token_limiter, ratelimit.chat_limiter, ratelimit.chat_ip_limiter):
        limiter.reset()
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    app = create_app(factory)

    def test_db():  # every request uses the test database, never the one in DATABASE_URL
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = test_db
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app.state.mcp_url = f"http://127.0.0.1:{port}/mcp"  # Genie calls its own server
    uvicorn_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=uvicorn_server.run, daemon=True)
    thread.start()
    while not uvicorn_server.started:
        time.sleep(0.02)
    yield Server(app, f"http://127.0.0.1:{port}")
    uvicorn_server.should_exit = True
    thread.join(5)


def orders(db):
    db.expire_all()
    return db.query(models.Order).all()


def kinds(response):
    return [b.split("\n")[0].removeprefix("event: ") for b in response.text.strip().split("\n\n")]


def start_order(server, h):
    server.next(call("add_to_cart", {"dish_id": "D1", "quantity": 2}, "a"), call("preview_order", id="b"), say("Rs 300. Confirm?"))
    return server.chat(h, "two masala dosa please")


def test_a_yes_in_the_next_message_places_the_order(server, db):
    h = server.user()
    first = start_order(server, h)
    assert kinds(first) == ["tool_call", "tool_result", "tool_call", "tool_result", "text", "done"]
    assert orders(db) == [] and server.app.state.busy == {}
    assert httpx2.get(server.base + "/api/chat", headers=h).json()["waiting_for_confirmation"] is True

    server.next(place_with_real_id, say("Your order is placed"))
    second = server.chat(h, "yes")
    assert kinds(second) == ["tool_call", "tool_result", "text", "done"]
    (order,) = orders(db)
    assert order.total == 300
    state = httpx2.get(server.base + "/api/chat", headers=h).json()
    assert state["waiting_for_confirmation"] is False
    assert [m["role"] for m in state["messages"]] == ["user", "assistant", "user", "assistant"]


@pytest.mark.parametrize("text", ["yes but make it two", "no", "what is the eta"])
def test_anything_but_a_plain_yes_places_nothing(server, db, text):
    h = server.user()
    start_order(server, h)
    server.next(place_with_real_id, say("I did not place it"))
    server.chat(h, text)
    assert orders(db) == []
    assert httpx2.get(server.base + "/api/chat", headers=h).json()["waiting_for_confirmation"] is False


def test_the_preview_survives_between_requests_without_any_memory(server, db):
    """Nothing is kept in the server's memory between two messages: it all comes from the database."""
    h = server.user()
    start_order(server, h)
    assert server.app.state.busy == {} and server.scripts == []
    server.next(place_with_real_id, say("Placed"))
    server.chat(h, "yes")
    assert len(orders(db)) == 1


def test_one_users_yes_does_not_confirm_another_users_preview(server, db):
    a, b = server.user(), server.user()
    start_order(server, a)
    server.next(place_with_real_id, say("Nothing to place"))
    server.chat(b, "yes")  # B never saw a preview
    assert orders(db) == []


def test_two_yes_messages_at_the_same_time_make_one_order(server, db):
    h = server.user()
    start_order(server, h)
    server.next(place_with_real_id, say("Placed"))
    server.next(place_with_real_id, say("Placed"))
    results = []
    threads = [threading.Thread(target=lambda: results.append(server.chat(h, "yes").status_code)) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert len(orders(db)) == 1
    assert set(results) <= {200, 409} and 200 in results


def test_a_high_value_order_needs_two_separate_yes_messages(server, db):
    h = server.user(diet="nonveg", budget=5000)
    server.next(call("add_to_cart", {"dish_id": "D3", "quantity": 7}, "a"), call("preview_order", {"max_total": 5000}, "b"), say("Rs 2100"))
    server.chat(h, "seven of D3")
    server.next(place_with_real_id, say("Please confirm once more"))
    server.chat(h, "yes")
    assert orders(db) == []  # one yes is not enough above Rs 2000
    server.next(place_with_real_id, say("Placed"))
    server.chat(h, "yes")
    (order,) = orders(db)
    assert order.total == 2100


def test_no_token_or_key_ever_appears_in_the_stream_or_the_history(server, db):
    h = server.user()
    first = start_order(server, h)
    history = httpx2.get(server.base + "/api/chat", headers=h)
    stored = json.dumps(db.query(models.ChatSession).one().messages)
    assert server.tokens
    for token in server.tokens + [h["Authorization"].split()[1]]:
        assert token not in first.text and token not in history.text and token not in stored
    assert "Bearer" not in first.text + history.text + stored


def test_the_stream_survives_a_client_that_hangs_up(server, db):
    """A browser that closes early must not leave the user locked out or the history broken."""
    h = server.user()
    server.next(call("view_cart", id="a"), say("Empty"))
    with httpx2.stream("POST", server.base + "/api/chat", json={"message": "cart?"}, headers=h, timeout=30) as r:
        next(r.iter_lines())  # read one line, then hang up
    time.sleep(1.0)
    server.next(say("Hello again"))
    assert server.chat(h, "hi").status_code in (200, 409)
    server.next(say("Hello"))
    time.sleep(0.5)
    assert server.chat(h, "hi again").status_code in (200, 409)
