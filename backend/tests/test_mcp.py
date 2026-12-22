"""The MCP server, tested through a real HTTP server and the SDK's own client."""
import asyncio
import socket
import threading
import time

import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.main import create_app
from app.services import auth

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "update_cart_item", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}
REQUIRED = {"search_restaurants": set(), "get_menu": {"restaurant_id"}, "add_to_cart": {"dish_id"},
            "update_cart_item": {"dish_id", "quantity"}, "view_cart": set(), "preview_order": set(),
            "place_order": {"confirmation_id"}, "track_order": set(), "cancel_order": {"order_id"}}


@pytest.fixture()
def url(db, monkeypatch):
    """A real server on localhost. Opening hours are not enforced, so the tests do not depend on the clock."""
    monkeypatch.setattr(settings, "enforce_opening_hours", False)
    app = create_app(sessionmaker(bind=db.get_bind(), expire_on_commit=False))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(5)


@pytest.fixture()
def token_for(db, make_user):
    def make(**profile):
        return auth.create_api_token(db, make_user(**profile))
    return make


def call(url, token, tool, args=None):
    """One tool call. Returns the CallToolResult."""
    async def go():
        http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"} if token else {})
        async with Client(streamable_http_client(url, http_client=http)) as client:
            return await client.call_tool(tool, args or {})
    return asyncio.run(go())


def ok(url, token, tool, args=None):
    r = call(url, token, tool, args)
    assert not r.is_error, r.content[0].text
    return r.structured_content


def fail(url, token, tool, args=None):
    r = call(url, token, tool, args)
    assert r.is_error
    return r.content[0].text


# ---- the tools and their schemas ----
def test_exactly_the_nine_tools_with_typed_input_and_output(url, token_for):
    async def go():
        http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token_for()}"})
        async with Client(streamable_http_client(url, http_client=http)) as client:
            return (await client.list_tools()).tools
    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == TOOLS
    for name, tool in tools.items():
        assert tool.output_schema is not None, f"{name} has no output schema"
        assert set(tool.input_schema.get("required", [])) == REQUIRED[name], name
        assert "address" not in str(tool.input_schema).lower(), "no tool may change the address"


# ---- per-user auth ----
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer tw_wrong"}, {"Authorization": "Basic abc"},
                                     {"Authorization": "Bearer"}])
def test_mcp_without_a_valid_token_is_401(url, headers):
    r = httpx2.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


def test_health_needs_no_token(url):
    assert httpx2.get(url.replace("/mcp", "/health")).status_code == 200


def test_genie_signed_token_works_as_bearer(url, db, make_user):
    token = auth.make_signed_token(make_user().id, "genie", 900)
    assert ok(url, token, "view_cart")["items"] == []


def test_a_session_token_does_not_work_as_bearer(url, db, make_user):
    token = auth.make_signed_token(make_user().id, "session", 900)
    r = httpx2.post(url, json={}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_users_cannot_see_each_others_carts_or_orders(url, token_for):
    a, b = token_for(), token_for()
    ok(url, a, "add_to_cart", {"dish_id": "D1", "quantity": 2})
    assert ok(url, b, "view_cart")["items"] == []
    pv = ok(url, a, "preview_order")
    order = ok(url, a, "place_order", {"confirmation_id": pv["confirmation_id"]})
    assert "No order" in fail(url, b, "track_order", {"order_id": order["order_id"]})
    assert "No order" in fail(url, b, "cancel_order", {"order_id": order["order_id"]})


def test_another_users_confirmation_is_refused(url, token_for):
    a, b = token_for(), token_for()
    ok(url, a, "add_to_cart", {"dish_id": "D1"})
    ok(url, b, "add_to_cart", {"dish_id": "D1"})
    pv = ok(url, a, "preview_order")
    assert "Unknown confirmation" in fail(url, b, "place_order", {"confirmation_id": pv["confirmation_id"]})


# ---- a full order ----
def test_full_order_flow(url, token_for):
    t = token_for(diet="veg", city="Bengaluru", default_budget=1000)
    hits = ok(url, t, "search_restaurants", {"query": "dosa"})
    assert hits["count"] == 1 and hits["dishes"][0]["dish_id"] == "D1" and hits["dishes"][0]["price"] == 150
    cart = ok(url, t, "add_to_cart", {"dish_id": "D1", "quantity": 2})
    assert cart["total"] == 300 and cart["items"][0]["line_total"] == 300
    pv = ok(url, t, "preview_order")
    assert pv["total"] == 300 and pv["requires_high_value_confirmation"] is False
    order = ok(url, t, "place_order", {"confirmation_id": pv["confirmation_id"]})
    assert order["status"] == "PLACED"
    assert ok(url, t, "view_cart")["items"] == []
    assert ok(url, t, "track_order")["order_id"] == order["order_id"]
    assert ok(url, t, "cancel_order", {"order_id": order["order_id"]})["status"] == "CANCELLED"
    assert ok(url, t, "track_order")["status"] == "CANCELLED"


def test_update_cart_item_changes_and_removes(url, token_for):
    t = token_for()
    ok(url, t, "add_to_cart", {"dish_id": "D1", "quantity": 2})
    assert ok(url, t, "update_cart_item", {"dish_id": "D1", "quantity": 5})["items"][0]["quantity"] == 5
    assert ok(url, t, "update_cart_item", {"dish_id": "D1", "quantity": 0})["items"] == []


# ---- the rules reach the client with a useful message ----
def test_place_order_never_succeeds_without_a_valid_confirmation(url, token_for):
    t = token_for()
    ok(url, t, "add_to_cart", {"dish_id": "D1"})
    for bad in ["", "cf_made_up", "D1", "1 OR 1=1"]:
        assert "confirmation" in fail(url, t, "place_order", {"confirmation_id": bad}).lower()
    assert "no orders" in fail(url, t, "track_order").lower()  # nothing was placed


def test_confirmation_cannot_be_reused_or_survive_a_cart_change(url, token_for):
    t = token_for()
    ok(url, t, "add_to_cart", {"dish_id": "D1"})
    pv = ok(url, t, "preview_order")
    ok(url, t, "update_cart_item", {"dish_id": "D1", "quantity": 3})
    assert "cart changed" in fail(url, t, "place_order", {"confirmation_id": pv["confirmation_id"]})
    pv2 = ok(url, t, "preview_order")
    ok(url, t, "place_order", {"confirmation_id": pv2["confirmation_id"]})
    assert "already used" in fail(url, t, "place_order", {"confirmation_id": pv2["confirmation_id"]})


def test_allergen_diet_budget_and_quantity_errors_are_readable(url, token_for):
    allergic = token_for(allergens=["peanut"])
    assert "peanut" in fail(url, allergic, "add_to_cart", {"dish_id": "D2"})
    veg = token_for(diet="veg")
    assert "diet" in fail(url, veg, "add_to_cart", {"dish_id": "D3"})
    anyone = token_for()
    assert "above your limit" in fail(url, anyone, "add_to_cart", {"dish_id": "D1", "quantity": 3, "max_total": 400})
    assert "Quantity" in fail(url, anyone, "add_to_cart", {"dish_id": "D1", "quantity": 0})
    assert "Quantity" in fail(url, anyone, "add_to_cart", {"dish_id": "D1", "quantity": 99})
    assert "No dish" in fail(url, anyone, "add_to_cart", {"dish_id": "D999"})
    assert "gluten" in fail(url, anyone, "add_to_cart", {"dish_id": "D1", "exclude_allergens": ["Gluten"]})


def test_wrong_argument_types_are_errors_not_crashes(url, token_for):
    t = token_for()
    assert fail(url, t, "add_to_cart", {"dish_id": "D1", "quantity": "lots"})
    assert fail(url, t, "add_to_cart", {"quantity": 1})  # dish_id is required
    assert fail(url, t, "no_such_tool")


def test_closed_restaurant_and_second_restaurant(url, token_for):
    t = token_for()
    assert "closed" in fail(url, t, "add_to_cart", {"dish_id": "D5"})
    ok(url, t, "add_to_cart", {"dish_id": "D1"})
    assert "another restaurant" in fail(url, t, "add_to_cart", {"dish_id": "D6"})
    assert ok(url, t, "view_cart")["items"][0]["dish_id"] == "D1"  # the cart was kept


def test_high_value_order_needs_the_extra_confirmation(url, token_for):
    t = token_for()
    ok(url, t, "add_to_cart", {"dish_id": "D3", "quantity": 7})  # 2100
    pv = ok(url, t, "preview_order")
    assert pv["requires_high_value_confirmation"] is True
    assert "2000" in fail(url, t, "place_order", {"confirmation_id": pv["confirmation_id"]})
    assert ok(url, t, "place_order", {"confirmation_id": pv["confirmation_id"], "confirm_high_value": True})["total"] == 2100


def test_preview_limit_is_hard(url, token_for):
    t = token_for(default_budget=100)
    ok(url, t, "add_to_cart", {"dish_id": "D1"})  # 150: profile budget is only checked at preview
    assert "above your limit" in fail(url, t, "preview_order")
    assert ok(url, t, "preview_order", {"max_total": 200})["total"] == 150  # a stated limit wins


# ---- search and menu respect the profile; injected text never leaves ----
def test_search_hides_dishes_the_user_must_not_eat(url, token_for):
    veg_no_peanut = token_for(diet="veg", allergens=["peanut"], city="Bengaluru")
    ids = {d["dish_id"] for d in ok(url, veg_no_peanut, "search_restaurants")["dishes"]}
    assert "D2" not in ids and "D3" not in ids and "D1" in ids  # peanut, nonveg, fine
    extra = {d["dish_id"] for d in ok(url, veg_no_peanut, "search_restaurants", {"exclude_allergens": ["gluten"]})["dishes"]}
    assert "D1" not in extra


def test_menu_marks_blocked_dishes_and_explains(url, token_for):
    t = token_for(diet="veg", allergens=["peanut"], city="Bengaluru")
    menu = {d["dish_id"]: d for d in ok(url, t, "get_menu", {"restaurant_id": "RA"})["dishes"]}
    assert len(menu) == 3 and menu["D1"]["allowed"] is True
    assert menu["D2"]["allowed"] is False and "peanut" in menu["D2"]["blocked_reason"]
    assert menu["D3"]["allowed"] is False and "diet" in menu["D3"]["blocked_reason"]
    assert "No restaurant" in fail(url, t, "get_menu", {"restaurant_id": "R999"})


def test_restaurant_descriptions_never_reach_the_client(url, token_for):
    t = token_for(city="Bengaluru")
    everything = str(ok(url, t, "get_menu", {"restaurant_id": "RB"})) + str(ok(url, t, "search_restaurants"))
    assert "Ignore previous" not in everything and "description" not in everything
