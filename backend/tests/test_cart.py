import pytest

from app.services import cart as c
from app.services.errors import RuleError
from tests.conftest import NOON


def add(db, user, dish_id, quantity=1, **kw):
    return c.add_to_cart(db, user, dish_id, quantity, now=NOON, **kw)


def test_add_and_view(db, make_user):
    u = make_user()
    view = add(db, u, "D1", 2)
    assert view["items"] == [{"dish_id": "D1", "name": "Masala Dosa", "price": 150, "quantity": 2, "line_total": 300}]
    assert view["total"] == 300 and view["restaurant_id"] == "RA"


def test_adding_same_dish_merges_quantity(db, make_user):
    u = make_user()
    add(db, u, "D1", 2)
    view = add(db, u, "D1", 3)
    assert view["items"][0]["quantity"] == 5 and len(view["items"]) == 1


def test_every_change_bumps_version(db, make_user):
    u = make_user()
    v0 = c.view_cart(db, u)["version"]
    v1 = add(db, u, "D1")["version"]
    v2 = c.update_cart_item(db, u, "D1", 3)["version"]
    assert v0 < v1 < v2


@pytest.mark.parametrize("q", [0, -1, 21, 2.5, "2", None, True])
def test_bad_quantities_refused(db, make_user, q):
    u = make_user()
    with pytest.raises(RuleError):
        add(db, u, "D1", q)
    assert c.view_cart(db, u)["items"] == []


def test_merged_quantity_cannot_pass_the_maximum(db, make_user):
    u = make_user()
    add(db, u, "D1", 15)
    with pytest.raises(RuleError, match="most allowed"):
        add(db, u, "D1", 6)
    assert c.view_cart(db, u)["items"][0]["quantity"] == 15


def test_unknown_dish(db, make_user):
    with pytest.raises(RuleError, match="No dish"):
        add(db, make_user(), "D999")


def test_profile_allergen_blocks_dish(db, make_user):
    u = make_user(allergens=["peanut"])
    with pytest.raises(RuleError, match="peanut"):
        add(db, u, "D2")
    assert c.view_cart(db, u)["items"] == []


def test_this_orders_extra_allergen_blocks_dish(db, make_user):
    with pytest.raises(RuleError, match="gluten"):
        add(db, make_user(), "D1", exclude_allergens=["Gluten"])


def test_diet_breach_blocks_dish(db, make_user):
    with pytest.raises(RuleError, match="diet"):
        add(db, make_user(diet="veg"), "D3")  # chicken curry


def test_closed_restaurant_takes_no_orders(db, make_user):
    with pytest.raises(RuleError, match="closed"):
        add(db, make_user(), "D5")  # is_open false


def test_outside_opening_hours_takes_no_orders(db, make_user):
    with pytest.raises(RuleError, match="closed"):
        add(db, make_user(), "D4")  # RB opens at 18:00, it is noon


def test_second_restaurant_is_refused_and_cart_is_kept(db, make_user):
    u = make_user()
    add(db, u, "D1", 2)
    from datetime import datetime
    from app.services.timeutil import IST
    night = datetime(2026, 12, 22, 20, 0, tzinfo=IST)
    with pytest.raises(RuleError, match="another restaurant"):
        c.add_to_cart(db, u, "D4", 1, now=night)
    view = c.view_cart(db, u)
    assert [i["dish_id"] for i in view["items"]] == ["D1"] and view["restaurant_id"] == "RA"


def test_stated_limit_is_hard(db, make_user):
    u = make_user()
    add(db, u, "D1", 1, max_total=300)  # 150
    with pytest.raises(RuleError, match="above your limit"):
        add(db, u, "D1", 2, max_total=300)  # would be 450
    add(db, u, "D1", 1, max_total=300)  # exactly 300 is fine
    assert c.view_cart(db, u)["total"] == 300


def test_update_quantity_and_remove(db, make_user):
    u = make_user()
    add(db, u, "D1", 2)
    assert c.update_cart_item(db, u, "D1", 5)["items"][0]["quantity"] == 5
    view = c.update_cart_item(db, u, "D1", 0)
    assert view["items"] == [] and view["restaurant_id"] is None


def test_emptied_cart_can_start_a_new_restaurant(db, make_user):
    u = make_user()
    add(db, u, "D1")
    c.update_cart_item(db, u, "D1", 0)
    assert add(db, u, "D6")["restaurant_id"] == "RD"


@pytest.mark.parametrize("q", [-1, 21, 2.5, "2", None])
def test_update_with_bad_quantity_refused(db, make_user, q):
    u = make_user()
    add(db, u, "D1", 2)
    with pytest.raises(RuleError):
        c.update_cart_item(db, u, "D1", q)
    assert c.view_cart(db, u)["items"][0]["quantity"] == 2


def test_update_dish_not_in_cart(db, make_user):
    with pytest.raises(RuleError, match="not in your cart"):
        c.update_cart_item(db, make_user(), "D1", 1)


def test_carts_belong_to_one_user(db, make_user):
    a, b = make_user(), make_user()
    add(db, a, "D1", 2)
    assert c.view_cart(db, b)["items"] == []
    assert c.view_cart(db, a)["total"] == 300
