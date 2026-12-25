"""Order status, tracking and cancel. Status is calculated from placed_at: no worker, no column."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, User
from app.services.errors import RuleError
from app.services.timeutil import now_utc, to_utc

ACCEPTED_AFTER = 1  # minutes
PREPARING_AFTER = 3
CANCELLABLE = {"PLACED", "ACCEPTED"}


def order_status(placed_at: datetime, prep_minutes: int, eta_minutes: int,
                 cancelled: bool = False, now: datetime | None = None) -> str:
    if cancelled:
        return "CANCELLED"
    elapsed = (now_utc(now) - to_utc(placed_at)).total_seconds() / 60
    out_for_delivery_after = max(prep_minutes, PREPARING_AFTER)  # a very short prep skips PREPARING
    if elapsed >= eta_minutes:
        return "DELIVERED"
    if elapsed >= out_for_delivery_after:
        return "OUT_FOR_DELIVERY"
    if elapsed >= PREPARING_AFTER:
        return "PREPARING"
    if elapsed >= ACCEPTED_AFTER:
        return "ACCEPTED"
    return "PLACED"


def _find_order(db: Session, user: User, order_id: str | None) -> Order:
    """The user's own order. With no id, the latest one. Another user's order looks like a missing one."""
    if order_id is None:
        order = db.scalar(select(Order).where(Order.user_id == user.id)
                          .order_by(Order.placed_at.desc(), Order.id.desc()))
        if order is None:
            raise RuleError("You have no orders yet. Use preview_order and place_order first.")
        return order
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:
        raise RuleError(f"No order {order_id} found for you. Use track_order with no id to see your latest order.")
    return order


def _status_of(order: Order, now: datetime | None) -> str:
    return order_status(order.placed_at, order.prep_minutes, order.eta_minutes,
                        order.cancelled_at is not None, now)


def track_order(db: Session, user: User, order_id: str | None = None, now: datetime | None = None) -> dict:
    order = _find_order(db, user, order_id)
    status = _status_of(order, now)
    elapsed = (now_utc(now) - to_utc(order.placed_at)).total_seconds() / 60
    return {
        "order_id": order.id,
        "status": status,
        "eta_minutes": order.eta_minutes,
        "minutes_remaining": 0 if status in ("DELIVERED", "CANCELLED") else max(0, round(order.eta_minutes - elapsed)),
        "total": order.total,
        "subtotal": order.subtotal or sum(i.price * i.quantity for i in order.items),  # old rows have 0
        "tax": order.tax, "delivery_fee": order.delivery_fee, "platform_fee": order.platform_fee, "discount": order.discount,
        "cutlery": order.cutlery, "food_note": order.food_note, "delivery_note": order.delivery_note,
        "diet_for_this_order": order.diet_override,
        "restaurant_id": order.restaurant_id,
        "items": [{"name": i.name, "quantity": i.quantity, "price": i.price} for i in order.items],
        "can_cancel": status in CANCELLABLE,
    }


def cancel_order(db: Session, user: User, order_id: str, now: datetime | None = None) -> dict:
    order = _find_order(db, user, order_id)
    status = _status_of(order, now)
    if status == "CANCELLED":
        raise RuleError(f"Order {order.id} is already cancelled.")
    if status not in CANCELLABLE:
        raise RuleError(f"Order {order.id} is {status} and can no longer be cancelled. "
                        "Only PLACED or ACCEPTED orders can be cancelled.")
    order.cancelled_at = now_utc(now)
    db.commit()
    return {"order_id": order.id, "status": "CANCELLED"}
