"""Search and menus. Restaurant descriptions are never returned: they may hold injections."""
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models import Dish, Restaurant, User
from app.services import guardrails as g
from app.services.eta import city_center, eta_minutes, user_point
from app.services.timeutil import is_within_hours


def is_open_now(r: Restaurant, now: datetime | None = None) -> bool:
    """Closed if is_open is false; also outside opening hours when that setting is on."""
    if not r.is_open:
        return False
    return is_within_hours(r.open_hours, now) if settings.enforce_opening_hours else True


def _dish_view(d: Dish, point, now) -> dict:
    r = d.restaurant
    return {
        "dish_id": d.id, "name": d.name, "price": d.price,
        "veg_type": d.veg_type, "jain_friendly": d.jain_friendly,
        "spice_level": d.spice_level, "allergens": d.allergens, "rating": d.rating,
        "eta_minutes": eta_minutes(d.prep_minutes, r, point),
        "restaurant_id": r.id, "restaurant_name": r.name, "cuisine": r.cuisine,
        "restaurant_rating": r.rating, "open_now": is_open_now(r, now),
    }


def search_dishes(
    db: Session, *, city: str | None = None, point: tuple[float, float] | None = None,
    query: str | None = None, cuisine: str | None = None, veg_only: bool = False,
    max_price: int | None = None, min_rating: float | None = None,
    min_spice: int | None = None, max_eta_minutes: int | None = None,
    exclude_allergens: list[str] | None = None, diet: str | None = None, include_closed: bool = False,
    limit: int = 20, now: datetime | None = None,
) -> list[dict]:
    """Matching dishes with price and ETA. min_rating applies to the restaurant."""
    if point is None and city:
        point = city_center(db, city)
    stmt = select(Dish).join(Dish.restaurant).options(joinedload(Dish.restaurant))
    if city:
        stmt = stmt.where(func.lower(Restaurant.city) == city.lower())
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(cuisine))
    if veg_only:
        stmt = stmt.where(Dish.veg_type == "veg")
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= min_spice)
    if query:
        like = f"%{query}%"
        stmt = stmt.where(or_(Dish.name.ilike(like), Restaurant.name.ilike(like), Restaurant.cuisine.ilike(like)))

    banned = g.banned_allergens([], exclude_allergens or [])  # one rule for every caller: aliases and "nuts" included
    out = []
    for d in db.scalars(stmt).unique():
        if g.allergen_conflicts(d.allergens, banned):
            continue
        if diet is not None and not g.dish_fits_diet(diet, d.veg_type, d.jain_friendly):
            continue
        view = _dish_view(d, point, now)
        if not include_closed and not view["open_now"]:
            continue
        if max_eta_minutes is not None and view["eta_minutes"] > max_eta_minutes:
            continue
        out.append(view)
    out.sort(key=lambda v: (-v["restaurant_rating"], v["price"], v["dish_id"]))
    return out[:limit]


def get_menu(
    db: Session, restaurant_id: str, *, city: str | None = None,
    point: tuple[float, float] | None = None, now: datetime | None = None,
) -> dict | None:
    """Whole menu of one restaurant, or None if it does not exist."""
    r = db.get(Restaurant, restaurant_id)
    if r is None:
        return None
    if point is None:
        point = city_center(db, city or r.city)
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)).all()
    return {
        "restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine, "city": r.city,
        "rating": r.rating, "open_hours": r.open_hours, "open_now": is_open_now(r, now),
        "dishes": [_dish_view(d, point, now) for d in dishes],
    }


def search_for_user(db: Session, user: User, *, exclude_allergens: list[str] | None = None,
                    now: datetime | None = None, **filters) -> list[dict]:
    """Search that already respects the user's diet and allergens (and this order's extras).

    A dish the user must not eat is never returned, so a client cannot pick it by mistake.
    """
    banned = sorted(g.banned_allergens(user.allergens or [], exclude_allergens or []))
    return search_dishes(db, city=user.city or None, point=user_point(db, user), diet=user.diet,
                         exclude_allergens=banned, now=now, **filters)


def menu_for_user(db: Session, user: User, restaurant_id: str, now: datetime | None = None) -> dict | None:
    """The whole menu, with each dish marked allowed or blocked for this user, and why."""
    menu = get_menu(db, restaurant_id, point=user_point(db, user), city=user.city or None, now=now)
    if menu is None:
        return None
    for d in menu["dishes"]:
        problems = g.check_dish(user.diet, user.allergens or [], [], d["name"], d["veg_type"],
                                d["jain_friendly"], d["allergens"])
        d["allowed"] = not problems
        d["blocked_reason"] = " ".join(problems) or None
    return menu
