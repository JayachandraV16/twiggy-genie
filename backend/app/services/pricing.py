"""What the user pays. The rates are settings and all default to 0, so payable equals the item sum until we set them.

The budget limit and the Rs 2,000 rule are checked against `payable`, the final amount.
Money is whole rupees. A percentage is rounded half up.
"""
from decimal import ROUND_HALF_UP, Decimal

from app.config import settings


def _percent_of(amount: int, percent: float) -> int:
    return int((Decimal(amount) * Decimal(str(percent)) / Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def breakdown(subtotal: int) -> dict:
    """The full price of an order whose dishes cost `subtotal` rupees."""
    tax = _percent_of(subtotal, settings.gst_percent)
    discount = min(_percent_of(subtotal, settings.discount_percent), subtotal)  # never more than the food costs
    delivery_fee, platform_fee = settings.delivery_fee, settings.platform_fee
    return {"subtotal": subtotal, "tax": tax, "delivery_fee": delivery_fee, "platform_fee": platform_fee,
            "discount": discount, "payable": subtotal + tax + delivery_fee + platform_fee - discount}


def payable(subtotal: int) -> int:
    return breakdown(subtotal)["payable"]
