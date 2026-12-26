"""Group orders. The owner shares a link to their cart. Friends open it, pick dishes and add them.

Rules that keep this safe:
- Friends can only ADD, from the one restaurant of the link. They cannot remove, preview or place anything.
- Every add goes through `cart.add_to_cart` for the OWNER, so the owner's diet, allergens and opening hours apply.
  A friend can state allergens of their own. They count for that one add and are not saved.
- The owner still sees the whole cart, gets the preview and says yes. A friend's add changes the cart version,
  so an older preview is refused by the server.
- A friend's name is plain text. It is shown on the web page only and never sent to a model.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CartItem, Dish, GroupLink, User
from app.services import cart as cart_service
from app.services import catalog
from app.services.errors import RuleError
from app.services.timeutil import now_utc, to_utc

LINK_HOURS = 2
MAX_ADDS_PER_LINK = 40
MAX_NAME = 30
MAX_FRIEND_ALLERGENS = 8
BAD_LINK = "This link is not valid any more. Ask your friend to share a new one."  # one text for unknown, expired, revoked


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _active_links(db: Session, user_id: int, now: datetime) -> list[GroupLink]:
    links = db.scalars(select(GroupLink).where(GroupLink.user_id == user_id, GroupLink.revoked_at.is_(None))).all()
    return [link for link in links if to_utc(link.expires_at) > now]


def create_link(db: Session, user: User, now: datetime | None = None) -> dict:
    """Make a new link for the cart as it is now. An older link of this user stops working. The token is shown once."""
    now = now_utc(now)
    cart = cart_service.get_cart(db, user)
    if not cart.items or cart.restaurant_id is None:
        raise RuleError("Add a dish to your cart first. Friends can add dishes from the same restaurant.")
    for old in _active_links(db, user.id, now):
        old.revoked_at = now
    token = "gl_" + secrets.token_urlsafe(16)
    link = GroupLink(user_id=user.id, token_hash=_hash(token), restaurant_id=cart.restaurant_id,
                     expires_at=now + timedelta(hours=LINK_HOURS))
    db.add(link)
    db.commit()
    return {"token": token, "path": f"/join/{token}", "expires_at": to_utc(link.expires_at).isoformat()}


def revoke(db: Session, user: User, now: datetime | None = None) -> None:
    now = now_utc(now)
    for link in _active_links(db, user.id, now):
        link.revoked_at = now
    db.commit()


def owner_view(db: Session, user: User, now: datetime | None = None) -> dict:
    """For the owner's web page: is a link on, and who added what."""
    now = now_utc(now)
    links = _active_links(db, user.id, now)
    cart = cart_service.get_cart(db, user)
    return {
        "active": bool(links),
        "expires_at": to_utc(links[0].expires_at).isoformat() if links else None,
        "items": [{"dish_id": i.dish_id, "name": i.dish.name, "quantity": i.quantity, "added_by": i.added_by}
                  for i in cart.items],
    }


def _link(db: Session, token: str, now: datetime) -> GroupLink:
    link = db.scalar(select(GroupLink).where(GroupLink.token_hash == _hash(token or "")))
    if link is None or link.revoked_at is not None or to_utc(link.expires_at) <= now:
        raise RuleError(BAD_LINK)
    return link


def friend_view(db: Session, token: str, now: datetime | None = None) -> dict:
    """What a friend may see: the restaurant, the dishes the owner may eat, and what is in the cart. Nothing personal."""
    now = now_utc(now)
    link = _link(db, token, now)
    owner = db.get(User, link.user_id)
    menu = catalog.menu_for_user(db, owner, link.restaurant_id, now)
    cart = cart_service.get_cart(db, owner)
    return {
        "restaurant_name": menu["name"], "restaurant_id": menu["restaurant_id"], "open_now": menu["open_now"],
        "expires_at": to_utc(link.expires_at).isoformat(),
        "dishes": [{k: d[k] for k in ("dish_id", "name", "price", "veg_type", "spice_level", "allergens", "jain_friendly")}
                   for d in menu["dishes"] if d["allowed"]],
        "items": [{"name": i.dish.name, "quantity": i.quantity, "added_by": i.added_by} for i in cart.items],
        "total": cart_service.cart_total(cart),
    }


def _clean_name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f<>]", " ", name or "")
    name = " ".join(name.split())
    if not 1 <= len(name) <= MAX_NAME:
        raise RuleError(f"Please give your name, 1 to {MAX_NAME} characters.")
    return name


def _clean_allergens(allergens: list[str] | None) -> list[str]:
    items = [a.strip() for a in (allergens or []) if isinstance(a, str) and a.strip()]
    if len(items) > MAX_FRIEND_ALLERGENS or any(len(a) > 30 for a in items):
        raise RuleError("Too many allergens, or a word that is too long.")
    return items


def friend_add(db: Session, token: str, dish_id: str, quantity: int, name: str,
               allergens: list[str] | None = None, now: datetime | None = None) -> dict:
    now = now_utc(now)
    link = _link(db, token, now)
    name = _clean_name(name)
    extra = _clean_allergens(allergens)
    if link.adds >= MAX_ADDS_PER_LINK:
        raise RuleError("This group order has reached its limit of additions. Ask the owner to share a new link.")
    dish = db.get(Dish, dish_id)
    if dish is None or dish.restaurant_id != link.restaurant_id:
        raise RuleError("That dish is not on this group order's menu. Pick a dish from the list.")
    owner = db.get(User, link.user_id)
    cart_service.add_to_cart(db, owner, dish_id, quantity, extra, now=now)  # all the owner's rules run here
    item = db.scalar(select(CartItem).where(CartItem.cart_id == cart_service.get_cart(db, owner).id,
                                            CartItem.dish_id == dish_id))
    names = [n for n in (item.added_by or "").split(", ") if n]
    if name not in names:
        names.append(name)
    item.added_by = ", ".join(names)[:200]
    link.adds += 1
    db.commit()
    return friend_view(db, token, now)
