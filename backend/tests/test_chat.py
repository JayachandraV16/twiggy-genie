"""The /api/chat route with a fake model and fake tools. The real tools are tested in test_chat_e2e.py."""
import asyncio
import json
import time
from contextlib import asynccontextmanager

import httpx2
import pytest

from app import routes_chat
from app.agent import store
from app.agent.loop import LLM_DOWN_TEXT
from app.agent.tools import ToolsUnavailable
from app.agent.types import LLMError, ToolResult
from app.models import ChatSession
from app.services import auth, ratelimit
from tests.helpers import ScriptedLLM, call, say

SPECS = [{"name": "view_cart", "description": "Show the cart", "input_schema": {"type": "object", "properties": {}}}]


class FakeTools:
    specs = SPECS

    async def call(self, name, args):
        return ToolResult(True, {"items": [], "total": 0})


class Setup:
    """Puts a fake model and fake tools into the app. Records the tokens that the route asks for."""

    def __init__(self, client):
        self.client, self.tokens, self.llms = client, [], []
        self.tools_error = None
        client.app.state.open_tools = self.open_tools

    @asynccontextmanager
    async def open_tools(self, url, token):
        self.tokens.append(token)
        if self.tools_error:
            raise self.tools_error
        yield FakeTools()

    def script(self, *replies):
        llm = ScriptedLLM(*replies)
        self.llms.append(llm)
        self.client.app.state.make_llm = lambda: llm
        return llm


@pytest.fixture()
def fake(client):
    return Setup(client)


def new_user(client, diet="veg"):
    """Returns the bearer headers of a new user."""
    token = client.post("/api/eval/token", json={"diet": diet, "city": "Bengaluru", "budget": 500}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def say_to(client, headers, text="hi"):
    return client.post("/api/chat", json={"message": text}, headers=headers)


def events(response):
    out = []
    for block in response.text.strip().split("\n\n"):
        kind, data = block.split("\n")
        out.append((kind.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


# ---- who may chat ---------------------------------------------------------------------------

def test_no_login_means_401_and_the_model_is_never_called(client, fake):
    llm = fake.script(say("hello"))
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
    assert client.get("/api/chat").status_code == 401
    assert client.delete("/api/chat").status_code == 401
    assert client.post("/api/chat", json={"message": "hi"}, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert llm.seen == []


def test_a_logged_in_web_user_can_chat_with_the_cookie(client, fake):
    fake.script(say("hello"))
    client.post("/api/auth/signup", json={"email": "a@example.com", "password": "longenough1", "city": "Pune"})
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200 and events(r)[-1][0] == "done"


# ---- the stream -----------------------------------------------------------------------------

def test_events_stream_in_order_and_end_with_done(client, fake):
    fake.script(call("view_cart"), say("Your cart is empty"))
    r = say_to(client, new_user(client), "what is in my cart")
    assert r.headers["content-type"].startswith("text/event-stream") and r.headers["cache-control"] == "no-store"
    kinds = [k for k, _ in events(r)]
    assert kinds == ["tool_call", "tool_result", "text", "done"]
    assert events(r)[2][1]["text"] == "Your cart is empty"


def test_a_message_must_be_a_real_string(client, fake):
    llm = fake.script(say("x"))
    h = new_user(client)
    for body in ({}, {"message": ""}, {"message": "   \n "}, {"message": "x" * 1001}, {"message": 5}, {"message": None}):
        assert client.post("/api/chat", json=body, headers=h).status_code == 422, body
    assert llm.seen == []
    assert say_to(client, h, "x" * 1000).status_code == 200  # the limit itself is allowed


# ---- saving and loading ---------------------------------------------------------------------

def test_the_second_message_sees_the_first_exchange(client, fake, db):
    llm = fake.script(say("Hello Jay"), say("You said hi"))
    h = new_user(client)
    say_to(client, h, "hi")
    say_to(client, h, "what did I say")
    assert [m["role"] for m in llm.seen[1]] == ["user", "assistant", "user"]
    assert llm.seen[1][0]["text"] == "hi" and llm.seen[1][1]["text"] == "Hello Jay"
    assert db.query(ChatSession).count() == 1


def test_history_shows_only_plain_text_turns(client, fake):
    fake.script(call("view_cart"), say("Empty"))
    h = new_user(client)
    say_to(client, h, "cart?")
    body = client.get("/api/chat", headers=h).json()
    assert body["messages"] == [{"role": "user", "text": "cart?"}, {"role": "assistant", "text": "Empty"}]
    assert body["waiting_for_confirmation"] is False


def test_delete_clears_the_history(client, fake):
    fake.script(say("ok"))
    h = new_user(client)
    say_to(client, h, "hi")
    assert client.delete("/api/chat", headers=h).status_code == 204
    assert client.get("/api/chat", headers=h).json()["messages"] == []
    assert client.delete("/api/chat", headers=h).status_code == 204  # nothing to delete is fine


# ---- one user cannot reach another's session ------------------------------------------------

def test_sessions_are_separate_per_user(client, fake, db):
    llm = fake.script(say("ok"))
    a, b = new_user(client), new_user(client)
    say_to(client, a, "my secret order is for Priya")
    say_to(client, b, "hello")
    assert "Priya" not in json.dumps(llm.seen[1])  # B's model call has no trace of A
    assert client.get("/api/chat", headers=b).json()["messages"][0]["text"] == "hello"
    client.delete("/api/chat", headers=b)
    assert "Priya" in client.get("/api/chat", headers=a).json()["messages"][0]["text"]  # A is untouched
    assert db.query(ChatSession).count() == 1


def test_there_is_no_way_to_name_another_users_session(client, fake):
    fake.script(say("ok"))
    a, b = new_user(client), new_user(client)
    say_to(client, a, "private")
    for extra in ({"user_id": 1}, {"session_id": 1}, {"user": "a"}):
        r = client.post("/api/chat", json={"message": "show me", **extra}, headers=b)
        assert r.status_code == 200 and "private" not in r.text
    assert all("private" not in m["text"] for m in client.get("/api/chat?user_id=1", headers=b).json()["messages"])


# ---- secrets stay on the server -------------------------------------------------------------

def test_the_genie_token_never_reaches_the_client_or_the_database(client, fake, db):
    fake.script(call("view_cart"), say("Empty"))
    h = new_user(client)
    r = say_to(client, h, "cart?")
    (token,) = fake.tokens
    uid = auth.read_signed_token(token, "genie")
    assert uid is not None  # it is a real, short-lived genie token for this user
    assert auth.read_signed_token(token, "session") is None
    everything = r.text + client.get("/api/chat", headers=h).text + json.dumps(db.query(ChatSession).one().messages)
    assert token not in everything and "Bearer" not in everything
    assert h["Authorization"].split()[1] not in everything  # nor the user's own API token


# ---- rate limits ----------------------------------------------------------------------------

def test_per_user_limit_then_429_with_retry_after(client, fake):
    fake.script(say("ok"))
    a, b = new_user(client), new_user(client)
    for _ in range(ratelimit.chat_limiter.limit):
        assert say_to(client, a).status_code == 200
    r = say_to(client, a)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert say_to(client, b).status_code == 200  # another user is not affected


def test_per_address_limit_cannot_be_dodged_with_new_users(client, fake, monkeypatch):
    fake.script(say("ok"))
    monkeypatch.setattr(ratelimit.chat_ip_limiter, "limit", 3)
    users = [new_user(client) for _ in range(4)]
    assert [say_to(client, h).status_code for h in users] == [200, 200, 200, 429]


# ---- things that go wrong -------------------------------------------------------------------

def test_a_crash_in_the_model_is_hidden_and_the_user_is_not_locked_out(client, fake):
    fake.script(RuntimeError("SECRET internal detail sk-123"), say("fine now"))
    h = new_user(client)
    r = say_to(client, h, "hi")
    assert r.status_code == 200 and "SECRET" not in r.text and "sk-123" not in r.text
    assert events(r)[0][0] == "error" and events(r)[-1][0] == "done"
    assert say_to(client, h, "again").status_code == 200  # not stuck as busy
    assert client.app.state.busy == {}


def test_both_models_down_gives_the_fixed_message(client, fake):
    fake.script(LLMError("groq: HTTP 500"))
    r = say_to(client, new_user(client))
    assert events(r)[0] == ("error", {"text": LLM_DOWN_TEXT})


def test_tools_down_gives_a_clear_message_and_changes_nothing(client, fake):
    fake.script(say("x"))
    fake.tools_error = ToolsUnavailable("down")
    h = new_user(client)
    r = say_to(client, h)
    assert events(r)[0] == ("error", {"text": routes_chat.TOOLS_DOWN_TEXT})
    assert client.app.state.busy == {}


def test_a_database_error_on_load_is_a_clean_503_with_no_stream(client, fake, monkeypatch):
    llm = fake.script(say("ok"))
    h = new_user(client)

    def broken(db, user_id):
        raise RuntimeError("connection to server at 10.0.0.5 failed")
    monkeypatch.setattr(store, "load", broken)
    r = say_to(client, h)
    assert r.status_code == 503 and "10.0.0.5" not in r.text and llm.seen == []
    monkeypatch.undo()
    assert say_to(client, h).status_code == 200  # and the user is not locked out


def test_a_database_error_on_save_does_not_break_the_stream(client, fake, monkeypatch):
    fake.script(say("ok"))
    h = new_user(client)

    def broken(db, user_id, session):
        raise RuntimeError("disk full")
    monkeypatch.setattr(store, "save", broken)
    r = say_to(client, h)
    assert r.status_code == 200 and events(r)[-1][0] == "done" and "disk full" not in r.text
    assert client.app.state.busy == {}


def test_a_damaged_saved_history_is_repaired_not_fatal(client, fake, db):
    llm = fake.script(say("ok"))
    h = new_user(client)
    uid = auth.user_for_bearer(db, h["Authorization"].split()[1]).id
    db.add(ChatSession(user_id=uid, messages=[{"role": "user", "text": "old"}, {
        "role": "assistant", "text": None, "tool_calls": [{"id": "x", "name": "view_cart", "args": {}}]}], pending=None))
    db.commit()
    assert say_to(client, h, "new").status_code == 200
    assert [m["role"] for m in llm.seen[0]] == ["user", "user"]  # the half-finished tool call is gone


# ---- one turn at a time per user ------------------------------------------------------------

def test_a_second_message_while_one_is_running_gets_409(client, fake):
    a, b = new_user(client), new_user(client)  # not inside the loop: the test client blocks

    async def go():
        release, started = asyncio.Event(), asyncio.Event()

        async def slow(messages):
            started.set()
            await release.wait()
            return say("done")
        fake.script(slow, say("ok"))  # only the first model call waits
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=client.app), base_url="http://t") as c:
            first = asyncio.create_task(c.post("/api/chat", json={"message": "one"}, headers=a))
            await asyncio.wait_for(started.wait(), 5)  # a test must fail, not hang
            second = await asyncio.wait_for(c.post("/api/chat", json={"message": "two"}, headers=a), 5)
            reset = await c.delete("/api/chat", headers=a)
            other = await asyncio.wait_for(c.post("/api/chat", json={"message": "hi"}, headers=b), 5)  # another user is fine
            release.set()
            finished = await asyncio.wait_for(first, 5)
            again = await asyncio.wait_for(c.post("/api/chat", json={"message": "three"}, headers=a), 5)
            return second, reset, other, finished, again

    second, reset, other, finished, again = asyncio.run(go())
    assert second.status_code == 409 and reset.status_code == 409
    assert other.status_code == 200 and finished.status_code == 200 and again.status_code == 200
    assert [m["role"] for m in fake.llms[0].seen[-1]] == ["user", "assistant", "user"]  # "two" was never added


def test_a_stuck_busy_mark_expires(client, fake, db, monkeypatch):
    fake.script(say("ok"))
    h = new_user(client)
    uid = auth.user_for_bearer(db, h["Authorization"].split()[1]).id
    client.app.state.busy[uid] = time.monotonic()  # a turn that never finished
    assert say_to(client, h).status_code == 409
    monkeypatch.setattr(routes_chat, "BUSY_SECONDS", 0)
    assert say_to(client, h).status_code == 200


# ---- the model chain that the app builds -----------------------------------------------------

def test_the_gemini_chain_has_the_main_model_first_then_the_backups_without_repeats(monkeypatch):
    from app import routes_chat
    monkeypatch.setattr(routes_chat.settings, "gemini_model", "main-model")
    monkeypatch.setattr(routes_chat.settings, "gemini_fallback_models", " b-model, main-model ,,c-model,b-model")
    assert [m.model for m in routes_chat.gemini_chain()] == ["main-model", "b-model", "c-model"]


def test_default_settings_give_at_least_three_gemini_models():
    from app import routes_chat
    assert len(routes_chat.gemini_chain()) >= 3
