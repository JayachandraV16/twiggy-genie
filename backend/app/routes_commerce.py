"""REST routes for the cart and orders. Thin: every rule lives in the services, the same ones that MCP uses."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import current_user
from app.mcp_server import CancelOutput, CartOutput, PlaceOutput, PreviewOutput, TrackOutput
from app.models import User
from app.services import cart, orders, tracking

router = APIRouter(prefix="/api")


class AddBody(BaseModel):
    dish_id: StrictStr
    quantity: StrictInt = 1
    exclude_allergens: list[StrictStr] | None = None
    max_total: StrictInt | None = None


class QuantityBody(BaseModel):
    quantity: StrictInt  # 0 removes the dish


class PreviewBody(BaseModel):
    exclude_allergens: list[StrictStr] | None = None
    max_total: StrictInt | None = None


class PlaceBody(BaseModel):
    confirmation_id: StrictStr  # from POST /api/orders/preview. There is no way to place without one.
    confirm_high_value: StrictBool = False


@router.get("/cart", response_model=CartOutput)
def get_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return cart.view_cart(db, user)


@router.post("/cart/items", response_model=CartOutput)
def add_item(body: AddBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return cart.add_to_cart(db, user, body.dish_id, body.quantity, body.exclude_allergens, body.max_total)


@router.patch("/cart/items/{dish_id}", response_model=CartOutput)
def change_item(dish_id: str, body: QuantityBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return cart.update_cart_item(db, user, dish_id, body.quantity)


@router.delete("/cart/items/{dish_id}", response_model=CartOutput)
def remove_item(dish_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return cart.update_cart_item(db, user, dish_id, 0)


@router.post("/orders/preview", response_model=PreviewOutput)
def preview(body: PreviewBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return orders.preview_order(db, user, body.exclude_allergens, body.max_total)


@router.post("/orders", response_model=PlaceOutput, status_code=201)
def place(body: PlaceBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return orders.place_order(db, user, body.confirmation_id, body.confirm_high_value)


@router.get("/orders/latest", response_model=TrackOutput)  # before /orders/{order_id}, or "latest" would be an id
def latest_order(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return tracking.track_order(db, user, None)


@router.get("/orders/{order_id}", response_model=TrackOutput)
def get_order(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return tracking.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel", response_model=CancelOutput)
def cancel(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return tracking.cancel_order(db, user, order_id)
