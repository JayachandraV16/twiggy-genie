"""Suggestions: the time of day, and "your usual" from past orders. A suggestion is only a hint, never a cart change."""
from datetime import datetime

import pytest

from app.models import Dish
from app.services import cart as c
from app.services import orders as o
from app.services import suggestions as s
from app.services import tracking
from app.services.timeutil import IST
from tests.conftest import NOON

BREAKFAST = datetime(2026, 12, 22, 10, 30, tzinfo=IST)  # RA opens at 10:00
DINNER = datetime(2026, 12, 22, 20, 0, tzinfo=IST)  # RB (18:00-02:00) is open now


def order(db, user, dish, quantity=1, now=NOON):
    c.add_to_cart(db, user, dish, quantity, now=now)
    preview = o.preview_order(db, user, now=now)
    return o.place_order(db, user, preview["confirmation_id"], now=now)


@pytest.mark.parametrize("hour, period", [(4, "late night"), (5, "breakfast"), (10, "breakfast"), (11, "lunch"),
                                          (14, "lunch"), (15, "snacks"), (18, "snacks"), (19, "dinner"),
                                          (22, "dinner"), (23, "late night"), (0, "late night")])
def test_meal_period_boundaries(hour, period):
    assert s.meal_period(datetime(2026, 12, 22, hour, 30, tzinfo=IST)) == period


def test_meal_period_uses_india_time_not_utc():
    utc_morning = datetime(2026, 12, 22, 3, 0, tzinfo=IST).astimezone(tz=None)  # 03:00 IST: still late night
    assert s.meal_period(utc_morning) == "late night"


# ---- usual dishes ----
def test_a_new_user_has_no_usuals(db, make_user):
    assert s.usual_dishes(db, make_user(), NOON) == []


def test_usuals_rank_by_how_often_then_latest(db, make_user):
    u = make_user()
    order(db, u, "D1")
    order(db, u, "D3")
    order(db, u, "D1")
    got = s.usual_dishes(db, u, NOON)
    assert [d["dish_id"] for d in got] == ["D1", "D3"]
    assert got[0]["times_ordered"] == 2 and got[1]["times_ordered"] == 1


def test_a_cancelled_order_is_not_a_usual(db, make_user):
    u = make_user()
    placed = order(db, u, "D1")
    tracking.cancel_order(db, u, placed["order_id"], now=NOON)
    assert s.usual_dishes(db, u, NOON) == []


def test_other_users_orders_never_count(db, make_user):
    a, b = make_user(), make_user()
    order(db, a, "D1")
    assert s.usual_dishes(db, b, NOON) == []


def test_a_usual_that_now_breaks_the_profile_is_not_suggested(db, make_user):
    u = make_user()
    order(db, u, "D1")  # contains gluten
    u.allergens = ["gluten"]
    db.commit()
    assert s.usual_dishes(db, u, NOON) == []


def test_a_usual_from_a_closed_restaurant_is_not_suggested(db, make_user):
    u = make_user()
    order(db, u, "D4", now=DINNER)  # RB is open at 20:00
    assert [d["dish_id"] for d in s.usual_dishes(db, u, DINNER)] == ["D4"]
    assert s.usual_dishes(db, u, NOON) == []  # at noon RB is closed


def test_a_usual_that_breaks_the_diet_is_not_suggested(db, make_user):
    u = make_user()  # nonveg at first
    order(db, u, "D3")
    u.diet = "veg"
    db.commit()
    assert s.usual_dishes(db, u, NOON) == []


# ---- time of day ----
def test_breakfast_picks_fit_breakfast(db, make_user):
    names = [d["name"] for d in s.time_picks(db, make_user(), BREAKFAST)]
    assert names == ["Masala Dosa"]


def test_dinner_picks_follow_the_diet(db, make_user):
    nonveg = {d["name"] for d in s.time_picks(db, make_user("nonveg"), DINNER)}
    veg = {d["name"] for d in s.time_picks(db, make_user("veg"), DINNER)}
    assert "Chicken Curry" in nonveg and "Paneer Tikka" in nonveg
    assert veg == {"Paneer Tikka"}


def test_picks_never_include_an_allergen_of_the_user(db, make_user):
    got = s.time_picks(db, make_user(allergens=["gluten"]), BREAKFAST)
    assert got == []  # the only breakfast dish has gluten


def test_picks_show_one_dish_per_idea_not_every_size(db, make_user):
    db.add_all([Dish(id=f"V{i}", restaurant_id="RA", name=f"Masala Dosa ({size})", veg_type="veg", jain_friendly=False,
                     spice_level=1, allergens=[], price=100 + i, prep_minutes=5, rating=4.0)
                for i, size in enumerate(["Large", "Combo", "Special"])])
    db.commit()
    names = [d["name"] for d in s.time_picks(db, make_user(), BREAKFAST)]
    assert len(names) == 1 and names[0].startswith("Masala Dosa")


def test_picks_respect_the_limit(db, make_user):
    assert len(s.time_picks(db, make_user(), DINNER, limit=1)) == 1


def test_a_suggestion_does_not_change_the_cart(db, make_user):
    u = make_user()
    s.suggestions(db, u, NOON)
    assert c.view_cart(db, u)["items"] == []


def test_suggestions_has_the_period_and_both_lists(db, make_user):
    got = s.suggestions(db, make_user(), NOON)
    assert set(got) == {"meal_period", "usuals", "time_picks"} and got["meal_period"] == "lunch"
