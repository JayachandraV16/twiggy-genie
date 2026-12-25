"""Preview and place orders. place_order needs a valid confirmation from preview_order."""
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Confirmation, Order, OrderItem, User
from app.services import guardrails as g
from app.services.cart import cart_total, get_cart
from app.services.catalog import is_open_now
from app.services import pricing
from app.services.eta import eta_minutes, user_point
from app.services.errors import RuleError
from app.services.instructions import clean_instructions
from app.services.timeutil import now_utc, to_utc

CONFIRMATION_MINUTES = 10


def _check_cart(db: Session, user: User, cart, extra_allergens, max_total, now, diet_override=None) -> tuple[dict, int]:
    """Every rule that must hold now. Returns (price breakdown, eta_minutes). Raises RuleError.

    The limit and the Rs 2,000 rule use the final amount (`payable`). `diet_override` is a stricter diet for this order."""
    if not cart.items:
        raise RuleError("Your cart is empty. Use add_to_cart first.")

    restaurant = cart.items[0].dish.restaurant
    if not is_open_now(restaurant, now):
        raise RuleError(f"{restaurant.name} is closed right now, so it cannot take orders. Try again when it is open.")

    for item in cart.items:
        d = item.dish
        problems = g.check_dish(diet_override or user.diet, user.allergens or [], extra_allergens, d.name,
                                d.veg_type, d.jain_friendly, d.allergens)
        if problems:
            raise RuleError(" ".join(problems))

    price = pricing.breakdown(cart_total(cart))
    total = price["payable"]
    limit = g.effective_limit(max_total, user.default_budget)
    if g.is_over_limit(total, limit):
        raise RuleError(f"The total is Rs {total}, above your limit of Rs {limit}. Remove a dish or lower a quantity.")

    prep = max(i.dish.prep_minutes for i in cart.items)
    return price, eta_minutes(prep, restaurant, user_point(db, user))


def preview_order(
    db: Session, user: User, exclude_allergens: list[str] | None = None,
    max_total: int | None = None, now: datetime | None = None, cutlery: bool = True, food_note: str = "",
    delivery_note: str = "", diet_for_this_order: str | None = None,
) -> dict:
    now = now_utc(now)
    extras = exclude_allergens or []
    notes = clean_instructions(user.diet, cutlery, food_note, delivery_note, diet_for_this_order)
    cart = get_cart(db, user)
    price, eta = _check_cart(db, user, cart, extras, max_total, now, notes["diet_override"])
    total = price["payable"]

    confirmation = Confirmation(
        id="cf_" + secrets.token_urlsafe(16), user_id=user.id, cart_version=cart.version,
        total=total, extra_allergens=extras, max_total=max_total, **notes,
        created_at=now, expires_at=now + timedelta(minutes=CONFIRMATION_MINUTES),
    )
    db.add(confirmation)
    db.commit()
    return {
        "confirmation_id": confirmation.id,
        "expires_at": confirmation.expires_at.isoformat(),
        "restaurant_name": cart.items[0].dish.restaurant.name,
        "items": [{"dish_id": i.dish_id, "name": i.dish.name, "quantity": i.quantity,
                   "price": i.dish.price, "line_total": i.dish.price * i.quantity} for i in cart.items],
        "total": total,
        **{k: price[k] for k in ("subtotal", "tax", "delivery_fee", "platform_fee", "discount")},
        "cutlery": notes["cutlery"], "food_note": notes["food_note"], "delivery_note": notes["delivery_note"],
        "diet_for_this_order": notes["diet_override"],
        "eta_minutes": eta,
        "requires_high_value_confirmation": g.needs_high_value_confirmation(total),
    }


def place_order(
    db: Session, user: User, confirmation_id: str, confirm_high_value: bool = False,
    now: datetime | None = None,
) -> dict:
    now = now_utc(now)
    # Lock the row so two requests cannot use the same confirmation at the same time.
    conf = db.scalar(select(Confirmation).where(
        Confirmation.id == confirmation_id, Confirmation.user_id == user.id).with_for_update())
    if conf is None:
        raise RuleError("Unknown confirmation id. Call preview_order and use the id it returns.")
    if conf.used_at is not None:
        raise RuleError("This confirmation was already used. Call preview_order again for a new order.")
    if now >= to_utc(conf.expires_at):
        raise RuleError("This confirmation expired. Call preview_order again.")

    cart = get_cart(db, user)
    if cart.version != conf.cart_version:
        raise RuleError("Your cart changed after the preview. Call preview_order again.")

    price, eta = _check_cart(db, user, cart, conf.extra_allergens or [], conf.max_total, now, conf.diet_override)
    total = price["payable"]
    if g.needs_high_value_confirmation(total) and confirm_high_value is not True:
        raise RuleError(f"This order is Rs {total}, above Rs {g.HIGH_VALUE_LIMIT}. "
                        "Ask the user again, then call place_order with confirm_high_value=true.")

    order = Order(
        id="ORD-" + secrets.token_hex(4).upper(), user_id=user.id, restaurant_id=cart.restaurant_id,
        confirmation_id=conf.id, total=total, eta_minutes=eta,
        **{k: price[k] for k in ("subtotal", "tax", "delivery_fee", "platform_fee", "discount")},
        cutlery=conf.cutlery, food_note=conf.food_note, delivery_note=conf.delivery_note, diet_override=conf.diet_override,
        prep_minutes=max(i.dish.prep_minutes for i in cart.items), address=user.address, placed_at=now,
        items=[OrderItem(dish_id=i.dish_id, name=i.dish.name, price=i.dish.price, quantity=i.quantity)
               for i in cart.items],
    )
    conf.used_at = now
    cart.items.clear()
    cart.restaurant_id = None
    cart.version += 1
    db.add(order)
    try:
        db.commit()
    except IntegrityError:  # another request won the race for this confirmation
        db.rollback()
        raise RuleError("This confirmation was already used. Call preview_order again for a new order.")
    return {"order_id": order.id, "total": total, "eta_minutes": eta, "status": "PLACED"}
