"""Plain REST endpoints for search and menus. MCP tools will reuse the same services."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import catalog

router = APIRouter(prefix="/api")


@router.get("/search")
def search(
    city: str | None = None, query: str | None = None, cuisine: str | None = None,
    veg_only: bool = False, max_price: int | None = None, min_rating: float | None = None,
    min_spice: int | None = None, max_eta_minutes: int | None = None,
    exclude_allergens: list[str] = Query(default=[]), limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return catalog.search_dishes(
        db, city=city, query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
        min_rating=min_rating, min_spice=min_spice, max_eta_minutes=max_eta_minutes,
        exclude_allergens=exclude_allergens, limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, city: str | None = None, db: Session = Depends(get_db)):
    result = catalog.get_menu(db, restaurant_id, city=city)
    if result is None:
        raise HTTPException(404, f"No restaurant {restaurant_id}. Use search to find valid ids.")
    return result
