from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models import Order
from app.services import cart as c
from app.services import orders as o
from app.services.errors import RuleError
from tests.conftest import NOON


def add(db, u, dish, q=1, **kw):
    return c.add_to_cart(db, u, dish, q, now=NOON, **kw)


def order_count(db):
    return db.scalar(select(func.count()).select_from(Order))


def ready(db, make_user, dish="D1", q=2, **user_kw):
    """A user whose cart holds the dish and who has a fresh preview."""
    u = make_user(**user_kw)
    add(db, u, dish, q)
    return u, o.preview_order(db, u, now=NOON)


# ---- preview ----
def test_preview_shows_cart_total_eta_and_confirmation(db, make_user):
    u, p = ready(db, make_user)
    assert p["total"] == 300 and p["items"][0]["quantity"] == 2
    assert p["confirmation_id"].startswith("cf_") and p["eta_minutes"] >= 10
    assert p["requires_high_value_confirmation"] is False
    assert p["expires_at"].startswith("2026-12-22T06:40")  # 12:00 IST + 10 min = 06:40 UTC


def test_preview_does_not_change_the_cart(db, make_user):
    u, _ = ready(db, make_user)
    assert c.view_cart(db, u)["total"] == 300


def test_preview_of_empty_cart_refused(db, make_user):
    with pytest.raises(RuleError, match="empty"):
        o.preview_order(db, make_user(), now=NOON)


def test_stated_limit_is_hard_in_preview(db, make_user):
    u = make_user()
    add(db, u, "D1", 2)
    with pytest.raises(RuleError, match="above your limit"):
        o.preview_order(db, u, max_total=299, now=NOON)
    assert o.preview_order(db, u, max_total=300, now=NOON)["total"] == 300


def test_profile_budget_is_the_default_limit(db, make_user):
    u = make_user(default_budget=200)
    add(db, u, "D1", 2)
    with pytest.raises(RuleError, match="above your limit"):
        o.preview_order(db, u, now=NOON)


def test_stated_limit_beats_profile_budget(db, make_user):
    u = make_user(default_budget=200)
    add(db, u, "D1", 2)
    assert o.preview_order(db, u, max_total=500, now=NOON)["total"] == 300


def test_extra_allergen_for_this_order_blocks_preview(db, make_user):
    u = make_user()
    add(db, u, "D1")  # contains gluten
    with pytest.raises(RuleError, match="gluten"):
        o.preview_order(db, u, exclude_allergens=["gluten"], now=NOON)


# ---- place: success ----
def test_place_makes_order_copies_items_and_empties_cart(db, make_user):
    u, p = ready(db, make_user)
    placed = o.place_order(db, u, p["confirmation_id"], now=NOON)
    order = db.get(Order, placed["order_id"])
    assert order.user_id == u.id and order.total == 300 and placed["status"] == "PLACED"
    assert [(i.name, i.price, i.quantity) for i in order.items] == [("Masala Dosa", 150, 2)]
    view = c.view_cart(db, u)
    assert view["items"] == [] and view["restaurant_id"] is None


# ---- place: the confirmation rules ----
def test_placing_twice_makes_one_order(db, make_user):
    u, p = ready(db, make_user)
    o.place_order(db, u, p["confirmation_id"], now=NOON)
    with pytest.raises(RuleError, match="already used"):
        o.place_order(db, u, p["confirmation_id"], now=NOON)
    assert order_count(db) == 1


def test_reused_confirmation_fails_even_if_cart_is_refilled(db, make_user):
    u, p = ready(db, make_user)
    o.place_order(db, u, p["confirmation_id"], now=NOON)
    add(db, u, "D1", 2)
    with pytest.raises(RuleError):
        o.place_order(db, u, p["confirmation_id"], now=NOON)
    assert order_count(db) == 1


def test_expired_confirmation_fails(db, make_user):
    u, p = ready(db, make_user)
    with pytest.raises(RuleError, match="expired"):
        o.place_order(db, u, p["confirmation_id"], now=NOON + timedelta(minutes=10))
    assert order_count(db) == 0


def test_confirmation_still_valid_just_before_expiry(db, make_user):
    u, p = ready(db, make_user)
    o.place_order(db, u, p["confirmation_id"], now=NOON + timedelta(minutes=9, seconds=59))
    assert order_count(db) == 1


@pytest.mark.parametrize("change", ["add", "update", "remove"])
def test_changed_cart_invalidates_confirmation(db, make_user, change):
    u, p = ready(db, make_user)
    if change == "add":
        add(db, u, "D2")
    elif change == "update":
        c.update_cart_item(db, u, "D1", 3)
    else:
        c.update_cart_item(db, u, "D1", 0)
    with pytest.raises(RuleError, match="cart changed"):
        o.place_order(db, u, p["confirmation_id"], now=NOON)
    assert order_count(db) == 0


def test_new_preview_after_change_works(db, make_user):
    u, p = ready(db, make_user)
    c.update_cart_item(db, u, "D1", 3)
    p2 = o.preview_order(db, u, now=NOON)
    o.place_order(db, u, p2["confirmation_id"], now=NOON)
    assert order_count(db) == 1


def test_unknown_confirmation_id(db, make_user):
    with pytest.raises(RuleError, match="Unknown"):
        o.place_order(db, make_user(), "cf_made_up", now=NOON)


def test_confirmation_of_another_user_is_refused(db, make_user):
    _, p = ready(db, make_user)
    thief = make_user()
    add(db, thief, "D1", 2)
    with pytest.raises(RuleError, match="Unknown"):
        o.place_order(db, thief, p["confirmation_id"], now=NOON)
    assert order_count(db) == 0


# ---- place: rules are checked again ----
def test_restaurant_closing_between_preview_and_place(db, make_user):
    from datetime import datetime
    from app.services.timeutil import IST
    u = make_user()
    c.add_to_cart(db, u, "D1", 2, now=datetime(2026, 12, 22, 22, 55, tzinfo=IST))
    p = o.preview_order(db, u, now=datetime(2026, 12, 22, 22, 55, tzinfo=IST))  # RA closes at 23:00
    with pytest.raises(RuleError, match="closed"):
        o.place_order(db, u, p["confirmation_id"], now=datetime(2026, 12, 22, 23, 1, tzinfo=IST))
    assert order_count(db) == 0


def test_profile_change_after_preview_is_caught(db, make_user):
    u, p = ready(db, make_user)
    u.allergens = ["gluten"]
    db.commit()
    with pytest.raises(RuleError, match="gluten"):
        o.place_order(db, u, p["confirmation_id"], now=NOON)


def test_extra_allergens_from_preview_still_apply_at_place(db, make_user):
    u = make_user()
    add(db, u, "D1")
    add(db, u, "D2")
    p = o.preview_order(db, u, exclude_allergens=["soy"], now=NOON)  # nothing here has soy
    assert o.place_order(db, u, p["confirmation_id"], now=NOON)["status"] == "PLACED"


# ---- high value ----
def test_exactly_2000_needs_no_extra_confirmation(db, make_user):
    u, p = ready(db, make_user, dish="D2", q=20)  # 20 x Rs 100
    assert p["total"] == 2000 and p["requires_high_value_confirmation"] is False
    assert o.place_order(db, u, p["confirmation_id"], now=NOON)["total"] == 2000


@pytest.mark.parametrize("flag", [False, "yes", 1, None])
def test_above_2000_needs_a_real_true(db, make_user, flag):
    u, p = ready(db, make_user, dish="D3", q=7)  # 7 x Rs 300 = 2100
    assert p["requires_high_value_confirmation"] is True
    with pytest.raises(RuleError, match="2000"):
        o.place_order(db, u, p["confirmation_id"], confirm_high_value=flag, now=NOON)
    assert order_count(db) == 0


def test_failed_high_value_attempt_keeps_confirmation_usable(db, make_user):
    u, p = ready(db, make_user, dish="D3", q=7)
    with pytest.raises(RuleError):
        o.place_order(db, u, p["confirmation_id"], now=NOON)
    assert o.place_order(db, u, p["confirmation_id"], confirm_high_value=True, now=NOON)["total"] == 2100
    assert order_count(db) == 1
