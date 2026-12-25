"""The final amount: tax, fees and discount. All rates default to 0; the limits use the final amount."""
import pytest
from sqlalchemy import select

from app.config import settings
from app.models import Order
from app.services import cart as c
from app.services import orders as o
from app.services import pricing, tracking
from app.services.errors import RuleError
from tests.conftest import NOON


def rates(monkeypatch, gst=0, delivery=0, platform=0, discount=0):
    monkeypatch.setattr(settings, "gst_percent", gst)
    monkeypatch.setattr(settings, "delivery_fee", delivery)
    monkeypatch.setattr(settings, "platform_fee", platform)
    monkeypatch.setattr(settings, "discount_percent", discount)


def add(db, u, dish, q=1, **kw):
    return c.add_to_cart(db, u, dish, q, now=NOON, **kw)


# ---- the function ------------------------------------------------------------------------------

def test_by_default_everything_is_zero_and_payable_is_the_item_sum():
    assert pricing.breakdown(300) == {"subtotal": 300, "tax": 0, "delivery_fee": 0, "platform_fee": 0, "discount": 0, "payable": 300}


def test_payable_adds_tax_and_fees_and_takes_off_the_discount(monkeypatch):
    rates(monkeypatch, gst=5, delivery=40, platform=6, discount=10)
    b = pricing.breakdown(400)
    assert b == {"subtotal": 400, "tax": 20, "delivery_fee": 40, "platform_fee": 6, "discount": 40, "payable": 426}


@pytest.mark.parametrize("subtotal,tax", [(10, 1), (270, 14), (269, 13), (1, 0), (30, 2), (0, 0)])
def test_a_percentage_rounds_half_up(monkeypatch, subtotal, tax):
    rates(monkeypatch, gst=5)
    assert pricing.breakdown(subtotal)["tax"] == tax


def test_the_discount_is_never_more_than_the_food_costs(monkeypatch):
    rates(monkeypatch, discount=150)
    b = pricing.breakdown(100)
    assert b["discount"] == 100 and b["payable"] == 0


# ---- the limits use the final amount -----------------------------------------------------------

def test_a_stated_limit_is_checked_against_the_final_amount_at_preview(db, make_user, monkeypatch):
    rates(monkeypatch, delivery=40)
    u = make_user()
    add(db, u, "D1", 2)  # dishes 300, payable 340
    with pytest.raises(RuleError, match="Rs 340.*limit of Rs 320"):
        o.preview_order(db, u, max_total=320, now=NOON)
    assert o.preview_order(db, u, max_total=340, now=NOON)["total"] == 340


def test_add_to_cart_checks_the_stated_limit_against_the_final_amount(db, make_user, monkeypatch):
    rates(monkeypatch, delivery=40)
    u = make_user()
    with pytest.raises(RuleError, match="above your limit"):
        add(db, u, "D1", 2, max_total=320)  # dishes alone are 300, but 340 is payable
    assert c.view_cart(db, u)["items"] == []


def test_the_profile_budget_uses_the_final_amount(db, make_user, monkeypatch):
    rates(monkeypatch, gst=10)
    u = make_user(default_budget=320)
    add(db, u, "D1", 2)  # 300 + 30 tax = 330
    with pytest.raises(RuleError, match="Rs 330"):
        o.preview_order(db, u, now=NOON)


def test_the_2000_rule_uses_the_final_amount(db, make_user, monkeypatch):
    rates(monkeypatch, platform=20)
    u = make_user()
    add(db, u, "D3", 6)  # 1800 dishes; 1820 payable: not above 2000
    assert o.preview_order(db, u, now=NOON)["requires_high_value_confirmation"] is False
    add(db, u, "D3", 1)  # 2100 dishes + 20 = 2120
    p = o.preview_order(db, u, now=NOON)
    assert p["total"] == 2120 and p["requires_high_value_confirmation"] is True
    with pytest.raises(RuleError, match="2000"):
        o.place_order(db, u, p["confirmation_id"], now=NOON)


def test_fees_that_only_push_the_total_over_2000_need_the_second_confirmation(db, make_user, monkeypatch):
    rates(monkeypatch, delivery=50)
    u = make_user()
    add(db, u, "D3", 6)
    add(db, u, "D1", 1)  # 1800 + 150 = 1950 dishes, 2000 payable: exactly 2000 is not above 2000
    assert o.preview_order(db, u, now=NOON)["total"] == 2000
    assert o.preview_order(db, u, now=NOON)["requires_high_value_confirmation"] is False
    add(db, u, "D1", 1)  # 2100 dishes, 2150 payable
    assert o.preview_order(db, u, now=NOON)["requires_high_value_confirmation"] is True


# ---- the order keeps the breakdown -------------------------------------------------------------

def test_preview_place_and_track_show_the_same_breakdown(db, make_user, monkeypatch):
    rates(monkeypatch, gst=5, delivery=40, platform=6, discount=10)
    u = make_user()
    add(db, u, "D1", 2)  # 300
    p = o.preview_order(db, u, now=NOON)
    assert (p["subtotal"], p["tax"], p["delivery_fee"], p["platform_fee"], p["discount"], p["total"]) == (300, 15, 40, 6, 30, 331)
    assert p["items"][0]["price"] == 150 and p["items"][0]["line_total"] == 300
    placed = o.place_order(db, u, p["confirmation_id"], now=NOON)
    assert placed["total"] == 331
    t = tracking.track_order(db, u, now=NOON)
    assert (t["subtotal"], t["tax"], t["delivery_fee"], t["platform_fee"], t["discount"], t["total"]) == (300, 15, 40, 6, 30, 331)
    row = db.scalar(select(Order))
    assert row.total == 331 and row.subtotal == 300


def test_the_cart_view_still_shows_the_dishes_only(db, make_user, monkeypatch):
    rates(monkeypatch, delivery=40)
    u = make_user()
    add(db, u, "D1", 2)
    assert c.view_cart(db, u)["total"] == 300
