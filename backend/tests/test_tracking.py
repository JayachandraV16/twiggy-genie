from datetime import timedelta

import pytest

from app.services import cart as c
from app.services import orders as o
from app.services import tracking as t
from app.services.errors import RuleError
from tests.conftest import NOON


def place(db, u, at=NOON, prep=10, eta=25):
    """Place a real order, then set prep and ETA so the time boundaries are exact."""
    c.add_to_cart(db, u, "D1", 1, now=at)
    p = o.preview_order(db, u, now=at)
    placed = o.place_order(db, u, p["confirmation_id"], now=at)
    order = db.get(o.Order, placed["order_id"])
    order.prep_minutes, order.eta_minutes = prep, eta
    db.commit()
    return order.id


def status_at(db, u, oid, **delta):
    return t.track_order(db, u, oid, now=NOON + timedelta(**delta))["status"]


# ---- status timeline, with a set clock ----
@pytest.mark.parametrize("delta,expected", [
    (dict(seconds=0), "PLACED"),
    (dict(seconds=59), "PLACED"),
    (dict(minutes=1), "ACCEPTED"),
    (dict(minutes=2, seconds=59), "ACCEPTED"),
    (dict(minutes=3), "PREPARING"),
    (dict(minutes=9, seconds=59), "PREPARING"),
    (dict(minutes=10), "OUT_FOR_DELIVERY"),
    (dict(minutes=24, seconds=59), "OUT_FOR_DELIVERY"),
    (dict(minutes=25), "DELIVERED"),
    (dict(hours=5), "DELIVERED"),
])
def test_status_timeline(db, make_user, delta, expected):
    u = make_user()
    oid = place(db, u, prep=10, eta=25)
    assert status_at(db, u, oid, **delta) == expected


def test_very_short_prep_skips_preparing(db, make_user):
    u = make_user()
    oid = place(db, u, prep=2, eta=15)
    assert status_at(db, u, oid, minutes=2) == "ACCEPTED"
    assert status_at(db, u, oid, minutes=3) == "OUT_FOR_DELIVERY"


def test_no_travel_goes_straight_to_delivered(db, make_user):
    u = make_user()
    oid = place(db, u, prep=10, eta=10)
    assert status_at(db, u, oid, minutes=9) == "PREPARING"
    assert status_at(db, u, oid, minutes=10) == "DELIVERED"


def test_status_works_with_a_clock_in_another_time_zone(db, make_user):
    from datetime import timezone
    u = make_user()
    oid = place(db, u, prep=10, eta=25)
    now_utc = (NOON + timedelta(minutes=4)).astimezone(timezone.utc)
    assert t.track_order(db, u, oid, now=now_utc)["status"] == "PREPARING"


def test_minutes_remaining(db, make_user):
    u = make_user()
    oid = place(db, u, eta=25)
    assert t.track_order(db, u, oid, now=NOON + timedelta(minutes=5))["minutes_remaining"] == 20
    assert t.track_order(db, u, oid, now=NOON + timedelta(minutes=30))["minutes_remaining"] == 0


# ---- tracking ----
def test_track_default_is_latest_order(db, make_user):
    u = make_user()
    first = place(db, u, at=NOON)
    second = place(db, u, at=NOON + timedelta(minutes=2))
    assert t.track_order(db, u, now=NOON + timedelta(minutes=3))["order_id"] == second
    assert t.track_order(db, u, first, now=NOON + timedelta(minutes=3))["order_id"] == first


def test_track_with_no_orders(db, make_user):
    with pytest.raises(RuleError, match="no orders"):
        t.track_order(db, make_user(), now=NOON)


def test_track_unknown_order(db, make_user):
    with pytest.raises(RuleError, match="No order"):
        t.track_order(db, make_user(), "ORD-NOPE", now=NOON)


def test_cannot_track_another_users_order(db, make_user):
    a, b = make_user(), make_user()
    oid = place(db, a)
    with pytest.raises(RuleError, match="No order"):
        t.track_order(db, b, oid, now=NOON)


def test_track_shows_items_and_total(db, make_user):
    u = make_user()
    oid = place(db, u)
    info = t.track_order(db, u, oid, now=NOON)
    assert info["total"] == 150 and info["items"] == [{"name": "Masala Dosa", "quantity": 1, "price": 150}]


# ---- cancel ----
@pytest.mark.parametrize("delta", [dict(seconds=0), dict(seconds=59), dict(minutes=1), dict(minutes=2, seconds=59)])
def test_cancel_allowed_while_placed_or_accepted(db, make_user, delta):
    u = make_user()
    oid = place(db, u)
    assert t.cancel_order(db, u, oid, now=NOON + timedelta(**delta))["status"] == "CANCELLED"
    assert status_at(db, u, oid, minutes=1) == "CANCELLED"


@pytest.mark.parametrize("delta,word", [
    (dict(minutes=3), "PREPARING"), (dict(minutes=12), "OUT_FOR_DELIVERY"), (dict(hours=1), "DELIVERED"),
])
def test_cancel_refused_after_preparing_starts(db, make_user, delta, word):
    u = make_user()
    oid = place(db, u)
    with pytest.raises(RuleError, match=word):
        t.cancel_order(db, u, oid, now=NOON + timedelta(**delta))
    assert status_at(db, u, oid, **delta) == word  # nothing changed


def test_cancel_twice_refused(db, make_user):
    u = make_user()
    oid = place(db, u)
    t.cancel_order(db, u, oid, now=NOON)
    with pytest.raises(RuleError, match="already cancelled"):
        t.cancel_order(db, u, oid, now=NOON)


def test_cancelled_order_stays_cancelled_and_cannot_be_cancelled_again_later(db, make_user):
    u = make_user()
    oid = place(db, u)
    t.cancel_order(db, u, oid, now=NOON)
    info = t.track_order(db, u, oid, now=NOON + timedelta(hours=3))
    assert info["status"] == "CANCELLED" and info["can_cancel"] is False and info["minutes_remaining"] == 0


def test_cannot_cancel_another_users_order(db, make_user):
    a, b = make_user(), make_user()
    oid = place(db, a)
    with pytest.raises(RuleError, match="No order"):
        t.cancel_order(db, b, oid, now=NOON)
    assert status_at(db, a, oid, seconds=0) == "PLACED"


def test_can_cancel_flag_matches_status(db, make_user):
    u = make_user()
    oid = place(db, u)
    assert t.track_order(db, u, oid, now=NOON)["can_cancel"] is True
    assert t.track_order(db, u, oid, now=NOON + timedelta(minutes=3))["can_cancel"] is False
