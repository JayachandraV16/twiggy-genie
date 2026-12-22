"""Delivery ETA = prep time + straight-line travel at 20 km/h."""
import math

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Restaurant, User

SPEED_KMH = 20


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Haversine: shortest distance over the earth's surface."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> int:
    return math.ceil(km / SPEED_KMH * 60)


def city_center(db: Session, city: str) -> tuple[float, float] | None:
    """Middle of a city's restaurants, used when a user gave only a city."""
    row = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(func.lower(Restaurant.city) == city.lower())
    ).one()
    return (row[0], row[1]) if row[0] is not None else None


def user_point(db: Session, user: User) -> tuple[float, float] | None:
    """Where the user is: their saved position, else the middle of their city, else unknown."""
    if user.lat is not None and user.lng is not None:
        return (user.lat, user.lng)
    return city_center(db, user.city) if user.city else None


def eta_minutes(prep_minutes: int, restaurant: Restaurant, point: tuple[float, float] | None) -> int:
    """point is the user's (lat, lng). With no point, only prep time is counted."""
    if point is None:
        return prep_minutes
    return prep_minutes + travel_minutes(distance_km(restaurant.lat, restaurant.lng, *point))
