"""REST routes for the cart and orders. Thin: every rule lives in the services, the same ones that MCP uses."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import current_user
from app.mcp_server import (CancelOutput, CartOutput, MenuOutput, PlaceOutput, PreviewOutput, SearchOutput,
                            TrackOutput)
from app.models import User
from app.services import cart, catalog, orders, tracking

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
    cutlery: StrictBool = True
    food_note: StrictStr = ""
    delivery_note: StrictStr = ""
    diet_for_this_order: StrictStr | None = None


class PlaceBody(BaseModel):
    confirmation_id: StrictStr  # from POST /api/orders/preview. There is no way to place without one.
    confirm_high_value: StrictBool = False


@router.get("/browse", response_model=SearchOutput)
def browse(
    query: str | None = None, cuisine: str | None = None, veg_only: bool = False, max_price: int | None = Query(None, ge=0, le=100000),
    min_rating: float | None = Query(None, ge=0, le=5), min_spice: int | None = Query(None, ge=0, le=5),
    max_eta_minutes: int | None = Query(None, ge=0, le=600), exclude_allergens: list[str] = Query(default=[]),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """The same search as the MCP tool: open dishes in the user's city that fit the user's diet and allergens."""
    dishes = catalog.search_for_user(db, user, exclude_allergens=exclude_allergens, query=query, cuisine=cuisine,
                                     veg_only=veg_only, max_price=max_price, min_rating=min_rating, min_spice=min_spice,
                                     max_eta_minutes=max_eta_minutes)
    return SearchOutput(count=len(dishes), dishes=dishes)


@router.get("/browse/menu/{restaurant_id}", response_model=MenuOutput)
def browse_menu(restaurant_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A full menu. Each dish says if it is allowed for this user, and why not."""
    menu = catalog.menu_for_user(db, user, restaurant_id)
    if menu is None:
        raise HTTPException(404, f"No restaurant {restaurant_id}. Use browse to find valid ids.")
    return menu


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
    return orders.preview_order(db, user, body.exclude_allergens, body.max_total, None, body.cutlery, body.food_note,
                                body.delivery_note, body.diet_for_this_order)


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
