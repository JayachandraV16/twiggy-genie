"""The REST cart and order routes. The rules are tested in test_cart.py and test_orders.py; here we test the doors."""
import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def hours_not_enforced(monkeypatch):
    monkeypatch.setattr(settings, "enforce_opening_hours", False)


def user(client, diet="veg", allergens=(), budget=1000):
    token = client.post("/api/eval/token", json={"diet": diet, "allergens": list(allergens), "city": "Bengaluru",
                                                  "budget": budget}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def add(client, h, dish="D1", quantity=1, **extra):
    return client.post("/api/cart/items", json={"dish_id": dish, "quantity": quantity, **extra}, headers=h)


def preview(client, h, **body):
    return client.post("/api/orders/preview", json=body, headers=h)


# ---- every route needs a login -------------------------------------------------------------

@pytest.mark.parametrize("method, path, body", [
    ("get", "/api/cart", None), ("post", "/api/cart/items", {"dish_id": "D1"}),
    ("patch", "/api/cart/items/D1", {"quantity": 2}), ("delete", "/api/cart/items/D1", None),
    ("post", "/api/orders/preview", {}), ("post", "/api/orders", {"confirmation_id": "cf_x"}),
    ("get", "/api/orders/latest", None), ("get", "/api/orders/ORD-1", None), ("post", "/api/orders/ORD-1/cancel", None),
])
def test_no_login_means_401(client, method, path, body):
    r = getattr(client, method)(path, **({"json": body} if body is not None else {}))
    assert r.status_code == 401
    r = getattr(client, method)(path, headers={"Authorization": "Bearer nope"}, **({"json": body} if body is not None else {}))
    assert r.status_code == 401


# ---- cart -----------------------------------------------------------------------------------

def test_cart_add_change_remove_and_view(client):
    h = user(client)
    assert client.get("/api/cart", headers=h).json()["items"] == []
    r = add(client, h, quantity=2)
    assert r.status_code == 200 and r.json()["total"] == 300
    assert client.patch("/api/cart/items/D1", json={"quantity": 3}, headers=h).json()["total"] == 450
    assert client.get("/api/cart", headers=h).json()["items"][0]["quantity"] == 3
    assert client.delete("/api/cart/items/D1", headers=h).json()["items"] == []


def test_a_cart_belongs_to_one_user(client):
    a, b = user(client), user(client)
    add(client, a, quantity=2)
    assert client.get("/api/cart", headers=b).json()["items"] == []
    assert client.patch("/api/cart/items/D1", json={"quantity": 9}, headers=b).status_code == 400  # nothing of B's to change
    assert client.get("/api/cart", headers=a).json()["total"] == 300


@pytest.mark.parametrize("body", [
    {}, {"dish_id": 5}, {"dish_id": None}, {"dish_id": "D1", "quantity": "2"}, {"dish_id": "D1", "quantity": 1.5},
    {"dish_id": "D1", "quantity": True}, {"dish_id": "D1", "exclude_allergens": "peanut"}, {"dish_id": "D1", "max_total": "5"},
])
def test_wrong_types_are_422_not_a_crash(client, body):
    assert client.post("/api/cart/items", json=body, headers=user(client)).status_code == 422


def test_the_rules_come_through_as_400_with_a_message(client):
    h = user(client, diet="veg", allergens=["gluten"])
    r = add(client, h, "D1")  # a dosa with gluten
    assert r.status_code == 400 and "gluten" in r.json()["detail"].lower()
    assert add(client, user(client, diet="veg"), "D3").status_code == 400  # a non-veg dish for a veg user
    assert add(client, user(client), "D1", quantity=21).status_code == 400  # too many
    assert add(client, user(client), "D_NOPE").status_code == 400


# ---- preview and place ----------------------------------------------------------------------

def test_a_full_order_by_rest(client):
    h = user(client)
    add(client, h, quantity=2)
    pv = preview(client, h).json()
    assert pv["total"] == 300 and pv["confirmation_id"].startswith("cf_") and not pv["requires_high_value_confirmation"]
    r = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "PLACED"
    order_id = r.json()["order_id"]
    assert client.get("/api/cart", headers=h).json()["items"] == []
    assert client.get("/api/orders/latest", headers=h).json()["order_id"] == order_id
    assert client.get(f"/api/orders/{order_id}", headers=h).json()["status"] == "PLACED"
    assert client.post(f"/api/orders/{order_id}/cancel", headers=h).json()["status"] == "CANCELLED"
    assert client.get(f"/api/orders/{order_id}", headers=h).json()["status"] == "CANCELLED"


@pytest.mark.parametrize("body", [{}, {"confirmation_id": ""}, {"confirmation_id": "cf_made_up"}, {"confirmation_id": "D1"},
                                  {"confirmation_id": "1 OR 1=1"}, {"confirmation_id": 5}, {"confirmation_id": None}])
def test_there_is_no_order_without_a_real_confirmation(client, body):
    h = user(client)
    add(client, h)
    assert client.post("/api/orders", json=body, headers=h).status_code in (400, 422)
    assert client.get("/api/orders/latest", headers=h).status_code == 400  # no order was made


def test_a_confirmation_works_once_only(client):
    h = user(client)
    add(client, h)
    cid = preview(client, h).json()["confirmation_id"]
    assert client.post("/api/orders", json={"confirmation_id": cid}, headers=h).status_code == 201
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=h)
    assert r.status_code == 400 and "already used" in r.json()["detail"]


def test_a_changed_cart_voids_the_confirmation(client):
    h = user(client)
    add(client, h)
    cid = preview(client, h).json()["confirmation_id"]
    add(client, h)
    assert client.post("/api/orders", json={"confirmation_id": cid}, headers=h).status_code == 400


def test_another_users_confirmation_is_refused(client):
    a, b = user(client), user(client)
    add(client, a)
    cid = preview(client, a).json()["confirmation_id"]
    add(client, b)
    assert client.post("/api/orders", json={"confirmation_id": cid}, headers=b).status_code == 400
    assert client.get("/api/orders/latest", headers=b).status_code == 400


def test_a_total_above_2000_needs_the_extra_confirmation(client):
    h = user(client, diet="nonveg", budget=5000)
    add(client, h, "D3", quantity=7)
    pv = preview(client, h, max_total=5000).json()
    assert pv["total"] == 2100 and pv["requires_high_value_confirmation"] is True
    assert client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=h).status_code == 400
    ok = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"], "confirm_high_value": True}, headers=h)
    assert ok.status_code == 201


def test_a_stated_limit_beats_the_cart(client):
    h = user(client)
    add(client, h, quantity=2)
    assert preview(client, h, max_total=100).status_code == 400


def test_an_empty_cart_cannot_be_previewed(client):
    assert preview(client, user(client)).status_code == 400


# ---- orders belong to one user --------------------------------------------------------------

def test_users_cannot_see_or_cancel_each_others_orders(client):
    a, b = user(client), user(client)
    add(client, a)
    order_id = client.post("/api/orders", json={"confirmation_id": preview(client, a).json()["confirmation_id"]}, headers=a).json()["order_id"]
    assert client.get(f"/api/orders/{order_id}", headers=b).status_code == 400
    assert client.post(f"/api/orders/{order_id}/cancel", headers=b).status_code == 400
    assert client.get(f"/api/orders/{order_id}", headers=a).json()["status"] == "PLACED"  # still there and not cancelled


def test_no_order_yet_is_a_clear_400_not_a_crash(client):
    r = client.get("/api/orders/latest", headers=user(client))
    assert r.status_code == 400 and r.json()["detail"]


def test_the_web_cookie_works_too(client):
    client.post("/api/auth/signup", json={"email": "c@example.com", "password": "longenough1", "city": "Bengaluru", "diet": "veg"})
    assert client.get("/api/cart").status_code == 200
    assert add(client, {}).status_code == 200


# ---- price breakdown and instructions over REST ----------------------------------------------

def test_preview_has_the_breakdown_the_prices_and_default_instructions(client):
    h = user(client)
    add(client, h, "D1", 2)
    p = preview(client, h).json()
    assert (p["subtotal"], p["tax"], p["delivery_fee"], p["platform_fee"], p["discount"], p["total"]) == (300, 0, 0, 0, 0, 300)
    assert p["items"][0]["price"] == 150 and p["cutlery"] is True and p["food_note"] == "" and p["diet_for_this_order"] is None


def test_instructions_travel_from_preview_to_the_order(client):
    h = user(client)
    add(client, h, "D1")
    p = preview(client, h, cutlery=False, food_note="less spicy", delivery_note="leave at the door").json()
    assert p["cutlery"] is False and p["delivery_note"] == "leave at the door"
    placed = client.post("/api/orders", json={"confirmation_id": p["confirmation_id"]}, headers=h)
    assert placed.status_code == 201
    t = client.get("/api/orders/latest", headers=h).json()
    assert (t["cutlery"], t["food_note"], t["delivery_note"]) == (False, "less spicy", "leave at the door")
    assert t["subtotal"] == 150 and t["total"] == 150


@pytest.mark.parametrize("body", [
    {"cutlery": "no"}, {"cutlery": 0}, {"food_note": 5}, {"delivery_note": ["a"]}, {"diet_for_this_order": 3},
])
def test_wrong_types_in_instructions_are_422(client, body):
    h = user(client)
    add(client, h)
    assert preview(client, h, **body).status_code == 422


@pytest.mark.parametrize("body,text", [
    ({"food_note": "x" * 201}, "too long"), ({"diet_for_this_order": "carnivore"}, "one of"),
])
def test_bad_instruction_values_are_400_with_a_reason(client, body, text):
    h = user(client)
    add(client, h)
    r = preview(client, h, **body)
    assert r.status_code == 400 and text in r.json()["detail"]


def test_a_looser_diet_for_one_order_is_refused(client):
    h = user(client, diet="veg")
    add(client, h)
    r = preview(client, h, diet_for_this_order="nonveg")
    assert r.status_code == 400 and "as strict" in r.json()["detail"]


# ---- browse: the logged-in search and menu (for the manual ordering screen) -------------------

def test_browse_needs_a_login(client):
    assert client.get("/api/browse").status_code == 401
    assert client.get("/api/browse/menu/RA").status_code == 401


def test_browse_hides_dishes_that_break_the_users_diet_and_allergens(client):
    h = user(client, diet="veg", allergens=["peanut"])
    ids = {d["dish_id"] for d in client.get("/api/browse", headers=h).json()["dishes"]}
    assert "D1" in ids and "D2" not in ids and "D3" not in ids  # D2 has peanut, D3 is chicken


def test_browse_filters_work_and_bad_values_are_422(client):
    h = user(client, diet="nonveg")
    r = client.get("/api/browse", params={"max_price": 150}, headers=h).json()
    assert r["count"] == len(r["dishes"]) and all(d["price"] <= 150 for d in r["dishes"])
    assert client.get("/api/browse", params={"max_price": "cheap"}, headers=h).status_code == 422
    assert client.get("/api/browse", params={"min_rating": 9}, headers=h).status_code == 422


def test_the_menu_marks_blocked_dishes_with_a_reason(client):
    h = user(client, diet="veg", allergens=["peanut"])
    menu = client.get("/api/browse/menu/RA", headers=h).json()
    by_id = {d["dish_id"]: d for d in menu["dishes"]}
    assert by_id["D1"]["allowed"] is True
    assert by_id["D2"]["allowed"] is False and "peanut" in by_id["D2"]["blocked_reason"]
    assert by_id["D3"]["allowed"] is False and "veg" in by_id["D3"]["blocked_reason"]


def test_an_unknown_restaurant_is_404(client):
    h = user(client)
    assert client.get("/api/browse/menu/NOPE", headers=h).status_code == 404
