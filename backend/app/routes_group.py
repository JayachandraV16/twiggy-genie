"""Group order routes. The owner's routes need a login. The friend's routes need only the secret link token."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, StrictInt, StrictStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import current_user, rate_limited
from app.models import User
from app.services import group
from app.services.ratelimit import group_limiter

router = APIRouter(prefix="/api/group")


class FriendAdd(BaseModel):
    dish_id: StrictStr
    quantity: StrictInt = 1
    name: StrictStr
    allergens: list[StrictStr] = []


@router.post("", status_code=201)
def create(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Share your cart. Returns the link path once. A new link switches the old one off."""
    return group.create_link(db, user)


@router.get("")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return group.owner_view(db, user)


@router.delete("", status_code=204)
def stop(user: User = Depends(current_user), db: Session = Depends(get_db)):
    group.revoke(db, user)


@router.get("/{token}", dependencies=[Depends(rate_limited(group_limiter))])
def friend_page(token: str, db: Session = Depends(get_db)):
    return group.friend_view(db, token)


@router.post("/{token}/items", dependencies=[Depends(rate_limited(group_limiter))])
def friend_add(token: str, body: FriendAdd, db: Session = Depends(get_db)):
    return group.friend_add(db, token, body.dish_id, body.quantity, body.name, body.allergens)
