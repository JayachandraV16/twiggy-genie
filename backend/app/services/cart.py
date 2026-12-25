"""Cart rules. One cart per user, one restaurant per cart."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Cart, CartItem, Dish, User
from app.services import guardrails as g
from app.services import pricing
from app.services.catalog import is_open_now
from app.services.errors import RuleError


def get_cart(db: Session, user: User) -> Cart:
    """The user's cart, created empty the first time."""
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None:
        cart = Cart(user_id=user.id, version=0)
        db.add(cart)
        db.flush()
    return cart


def cart_total(cart: Cart) -> int:
    return sum(i.dish.price * i.quantity for i in cart.items)


def add_to_cart(
    db: Session, user: User, dish_id: str, quantity: int = 1,
    exclude_allergens: list[str] | None = None, max_total: int | None = None,
    now: datetime | None = None,
) -> dict:
    if not g.is_valid_quantity(quantity):
        raise RuleError(f"Quantity must be a whole number from 1 to {g.MAX_QUANTITY}. Try again with a valid quantity.")

    dish = db.get(Dish, dish_id)
    if dish is None:
        raise RuleError(f"No dish {dish_id}. Use search_restaurants or get_menu to find valid dish ids.")

    restaurant = dish.restaurant
    if not is_open_now(restaurant, now):
        raise RuleError(f"{restaurant.name} is closed right now, so it cannot take orders. Try a restaurant that is open.")

    cart = get_cart(db, user)
    if not g.same_restaurant(cart.restaurant_id, restaurant.id):
        raise RuleError(
            f"Your cart already has dishes from another restaurant. {dish.name} is from {restaurant.name}. "
            "Finish or empty the current cart first (use update_cart_item with quantity 0)."
        )

    problems = g.check_dish(
        user.diet, user.allergens or [], exclude_allergens or [], dish.name,
        dish.veg_type, dish.jain_friendly, dish.allergens,
    )
    if problems:
        raise RuleError(" ".join(problems))

    existing = next((i for i in cart.items if i.dish_id == dish.id), None)
    new_quantity = quantity + (existing.quantity if existing else 0)
    if not g.is_valid_quantity(new_quantity):
        raise RuleError(f"That would make {new_quantity} of {dish.name}; the most allowed is {g.MAX_QUANTITY}.")

    new_total = pricing.payable(cart_total(cart) + dish.price * quantity)  # the final amount, as the order will be checked
    if g.is_over_limit(new_total, max_total):
        raise RuleError(
            f"Adding {dish.name} makes the total Rs {new_total}, above your limit of Rs {max_total}. "
            "Try a cheaper dish or a smaller quantity."
        )

    if existing:
        existing.quantity = new_quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, quantity=quantity))
    cart.restaurant_id = restaurant.id
    cart.version += 1
    db.commit()
    return view_cart(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    """Set a dish's quantity. 0 removes it."""
    cart = get_cart(db, user)
    item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if item is None:
        raise RuleError(f"{dish_id} is not in your cart. Use view_cart to see what is in it.")

    if quantity == 0 and not isinstance(quantity, bool):
        cart.items.remove(item)
        if not cart.items:
            cart.restaurant_id = None  # an empty cart belongs to no restaurant
    elif g.is_valid_quantity(quantity):
        item.quantity = quantity
    else:
        raise RuleError(f"Quantity must be a whole number from 1 to {g.MAX_QUANTITY}, or 0 to remove the dish.")

    cart.version += 1
    db.commit()
    return view_cart(db, user)


def view_cart(db: Session, user: User) -> dict:
    cart = get_cart(db, user)
    return {
        "restaurant_id": cart.restaurant_id,
        "restaurant_name": cart.items[0].dish.restaurant.name if cart.items else None,
        "items": [
            {"dish_id": i.dish_id, "name": i.dish.name, "price": i.dish.price,
             "quantity": i.quantity, "line_total": i.dish.price * i.quantity}
            for i in cart.items
        ],
        "total": cart_total(cart),
        "version": cart.version,
    }
