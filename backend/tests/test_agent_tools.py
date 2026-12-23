"""The agent's bridge to /mcp, and the loop running on the real tools."""
import asyncio
import json

import pytest

from app import models
from app.agent.loop import run_turn
from app.agent.tools import ToolsUnavailable, open_tools
from app.agent.types import LLMReply, Session, ToolCall

NOW = None  # the real clock: confirmations are made and checked in the same second


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def generate(self, messages, tools, system):
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply(messages) if callable(reply) else reply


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


def turn(url, token, session, text, *replies):
    async def go():
        async with open_tools(url, token) as tools:
            return [e async for e in run_turn(ScriptedLLM(*replies), tools, session, text, tools.specs)]
    return asyncio.run(go())


def orders(db):
    db.expire_all()
    return db.query(models.Order).all()


# ---- the bridge ---------------------------------------------------------------------------

def test_specs_list_all_nine_tools_with_schemas(url, token_for):
    async def go():
        async with open_tools(url, token_for()) as tools:
            return tools.specs
    specs = asyncio.run(go())
    assert len(specs) == 9 and all(s["name"] and s["description"] and s["input_schema"] for s in specs)


def test_a_tool_result_has_data_and_an_error_has_text(url, token_for):
    async def go():
        async with open_tools(url, token_for()) as tools:
            good = await tools.call("search_restaurants", {"query": "dosa"})
            bad = await tools.call("add_to_cart", {"dish_id": "D_NOPE"})
            return good, bad
    good, bad = asyncio.run(go())
    assert good.ok and good.data["count"] == 1
    assert not bad.ok and bad.text and "D_NOPE" in bad.text or "dish" in bad.text.lower()


def test_a_bad_token_is_one_clear_error(url):
    async def go():
        async with open_tools(url, "tw_not_a_real_token"):
            pass
    with pytest.raises(ToolsUnavailable) as info:
        asyncio.run(go())
    assert "tw_not_a_real_token" not in str(info.value)


def test_an_error_in_the_caller_is_not_relabelled(url, token_for):
    async def go():
        async with open_tools(url, token_for()):
            raise ZeroDivisionError("my own bug")
    # The SDK client runs in a task group, so the error arrives inside an ExceptionGroup.
    # What matters: it is still our own error, and it is not turned into ToolsUnavailable.
    with pytest.RaisesGroup(ZeroDivisionError, flatten_subgroups=True):
        asyncio.run(go())


# ---- the loop on real tools ---------------------------------------------------------------

def preview_turn(url, token, session):
    return turn(url, token, session, "order 2 dosa",
                call("add_to_cart", {"dish_id": "D1", "quantity": 2}, "a"), call("preview_order", id="b"),
                say("Total 300. Confirm?"))


def test_yes_after_a_preview_places_a_real_order(url, token_for, db):
    token, s = token_for(diet="veg", default_budget=1000), Session()
    preview_turn(url, token, s)
    assert orders(db) == []
    events = turn(url, token, s, "yes", call("place_order", {"confirmation_id": "cf_MODEL_MADE_THIS_UP"}), say("Placed"))
    placed = [e for e in events if e.kind == "tool_result"][0]
    assert placed.data["ok"] and placed.data["data"]["status"] == "PLACED"
    (order,) = orders(db)
    assert order.total == 300


def test_no_order_without_a_yes_even_in_the_same_turn(url, token_for, db):
    token, s = token_for(default_budget=1000), Session()
    turn(url, token, s, "order 2 dosa and place it",
         call("add_to_cart", {"dish_id": "D1", "quantity": 2}, "a"), call("preview_order", id="b"),
         place_with_real_id, say("Please confirm"))
    assert orders(db) == []


@pytest.mark.parametrize("text", ["yes but make it two", "no", "swap the dosa"])
def test_no_order_after_a_message_that_is_not_a_plain_yes(url, token_for, db, text):
    token, s = token_for(default_budget=1000), Session()
    preview_turn(url, token, s)
    turn(url, token, s, text, place_with_real_id, say("Not placed"))
    assert orders(db) == []


def test_a_second_yes_does_not_place_a_second_order(url, token_for, db):
    token, s = token_for(default_budget=1000), Session()
    preview_turn(url, token, s)
    turn(url, token, s, "yes", place_with_real_id, say("Placed"))
    turn(url, token, s, "yes", place_with_real_id, say("Anything else?"))
    assert len(orders(db)) == 1
