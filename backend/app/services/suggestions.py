"""Suggestions: "your usual" from past orders, and picks that fit the time of day (IST).

Both lists only contain dishes that `search_for_user` returns, so they already respect the user's diet,
allergens and the opening hours. A suggestion is a hint. It never adds anything to a cart.
"""
from collections import Counter
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, OrderItem, User
from app.services import catalog
from app.services.timeutil import now_ist

# The data has no meal category, so this is a small heuristic on dish names (not on restaurant or dish ids).
MEAL_WORDS = {
    "breakfast": ("idli", "dosa", "medu vada", "upma", "paratha", "khichdi"),
    "lunch": ("thali", "biryani", "rice", "dal ", "paneer", "chicken", "mutton", "rogan", "fish", "chole", "bowl", "salad"),
    "snacks": ("chaat", "puri", "pav", "dabeli", "roll", "chikki", "manchurian", "fry"),
    "dinner": ("biryani", "dal ", "paneer", "chicken", "mutton", "rogan", "noodles", "fried rice", "crab", "prawn", "thali"),
    "late night": ("noodles", "fried rice", "roll", "gulab", "rasmalai", "brownie", "custard", "pav"),
}


def meal_period(now: datetime | None = None) -> str:
    hour = now_ist(now).hour
    if 5 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 15:
        return "lunch"
    if 15 <= hour < 19:
        return "snacks"
    if 19 <= hour < 23:
        return "dinner"
    return "late night"


def _base_name(name: str) -> str:
    """'Masala Dosa (Large)' and 'Masala Dosa (Combo)' are one idea. Keep the part before the first bracket."""
    return name.split("(")[0].strip().lower()


def usual_dishes(db: Session, user: User, now: datetime | None = None, limit: int = 5) -> list[dict]:
    """The dishes this user ordered most often, if they can still be ordered now. Cancelled orders do not count."""
    rows = db.execute(
        select(OrderItem.dish_id, Order.id, Order.placed_at)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.user_id == user.id, Order.cancelled_at.is_(None))
    ).all()
    times: Counter = Counter()
    last: dict[str, datetime] = {}
    for dish_id, order_id, placed_at in rows:
        times[dish_id] += 1
        last[dish_id] = max(last.get(dish_id, placed_at), placed_at)
    if not times:
        return []
    allowed = {d["dish_id"]: d for d in catalog.search_for_user(db, user, now=now, limit=100000)}
    ranked = sorted((d for d in times if d in allowed), key=lambda d: (-times[d], -last[d].timestamp()))  # most often, then latest
    return [{**allowed[d], "times_ordered": times[d]} for d in ranked[:limit]]


def time_picks(db: Session, user: User, now: datetime | None = None, limit: int = 5) -> list[dict]:
    """Well-rated dishes that suit the meal of the day. One dish per idea (no size variants)."""
    words = MEAL_WORDS[meal_period(now)]
    picks, seen = [], set()
    for d in catalog.search_for_user(db, user, now=now, limit=100000):  # already sorted: best restaurant first
        name = d["name"].lower() + " "
        base = _base_name(d["name"])
        if base in seen or not any(w in name for w in words):
            continue
        seen.add(base)
        picks.append(d)
        if len(picks) == limit:
            break
    return picks


def suggestions(db: Session, user: User, now: datetime | None = None) -> dict:
    return {"meal_period": meal_period(now), "usuals": usual_dishes(db, user, now), "time_picks": time_picks(db, user, now)}
