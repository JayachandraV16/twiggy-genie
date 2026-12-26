"""The MCP server: ten tools over the same services as the REST API.

Each tool: find the user from the bearer token, call a service, turn RuleError into ToolError.
No rule lives here. Inputs are typed by the function signature, outputs by the models below.
"""
from typing import Annotated, Callable

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models import User
from app.services import auth, cart, catalog, orders, suggestions, tracking
from app.services.errors import RuleError

NO_TOKEN = ("Missing or invalid bearer token. Send the header 'Authorization: Bearer <token>'. "
            "A test token comes from POST /api/eval/token.")

INSTRUCTIONS = (
    "Twiggy food ordering. Flow: search_restaurants or get_menu, add_to_cart, view_cart, preview_order, "
    "then place_order. Always call preview_order and show the user the cart and total. "
    "Call place_order only after the user clearly says yes to that preview. "
    "Dishes that break the user's diet or allergens are hidden or blocked by the server."
)


# ---- output models: these become each tool's output schema ----
class Dish(BaseModel):
    dish_id: str
    name: str
    price: int = Field(description="Rupees")
    veg_type: str = Field(description="veg, egg or nonveg")
    jain_friendly: bool
    spice_level: int = Field(description="1 to 5. Spicy means 3 or more")
    allergens: list[str]
    rating: float
    eta_minutes: int = Field(description="Prep time plus travel time to the user")
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    restaurant_rating: float
    open_now: bool


class SearchOutput(BaseModel):
    count: int
    dishes: list[Dish]


class MenuDish(Dish):
    allowed: bool = Field(description="False if this dish breaks the user's diet or allergens")
    blocked_reason: str | None = None


class MenuOutput(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    city: str
    rating: float
    open_hours: str
    open_now: bool
    dishes: list[MenuDish]


class CartItem(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int


class CartOutput(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartItem]
    total: int
    version: int


class PreviewItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    price: int = Field(description="Price of one portion")
    line_total: int


class PriceBreakdown(BaseModel):
    """The whole price. `total` is subtotal + tax + delivery_fee + platform_fee - discount, the final amount."""
    subtotal: int = Field(description="The dishes only")
    tax: int = 0
    delivery_fee: int = 0
    platform_fee: int = 0
    discount: int = 0


class OrderInstructions(BaseModel):
    cutlery: bool = True
    food_note: str = ""
    delivery_note: str = ""
    diet_for_this_order: str | None = None


class PreviewOutput(PriceBreakdown, OrderInstructions):
    confirmation_id: str = Field(description="Pass this to place_order. Valid 10 minutes, single use")
    expires_at: str
    restaurant_name: str
    items: list[PreviewItem]
    total: int
    eta_minutes: int
    requires_high_value_confirmation: bool = Field(description="True if the total is above Rs 2000")


class PlaceOutput(BaseModel):
    order_id: str
    total: int
    eta_minutes: int
    status: str


class TrackItem(BaseModel):
    name: str
    quantity: int
    price: int


class TrackOutput(PriceBreakdown, OrderInstructions):
    order_id: str
    status: str = Field(description="PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED or CANCELLED")
    eta_minutes: int
    minutes_remaining: int
    total: int
    restaurant_id: str
    items: list[TrackItem]
    can_cancel: bool


class CancelOutput(BaseModel):
    order_id: str
    status: str


class UsualDish(Dish):
    times_ordered: int = Field(description="How many of the user's past orders had this dish")


class SuggestionsOutput(BaseModel):
    meal_period: str = Field(description="breakfast, lunch, snacks, dinner or late night (India time)")
    usuals: list[UsualDish] = Field(description="Dishes the user ordered before, most often first. Can be empty")
    time_picks: list[Dish] = Field(description="Well-rated dishes that suit this time of day")


Allergens = Annotated[list[str] | None, Field(description="Extra allergens to avoid for this order only")]
MaxTotal = Annotated[int | None, Field(description="A hard spending limit in rupees for this order")]


def build_mcp(session_factory: Callable[[], Session]) -> MCPServer:
    """session_factory() must return a context manager that gives a database Session."""
    mcp = MCPServer("Twiggy", instructions=INSTRUCTIONS)

    def run(ctx: Context, action: Callable[[Session, User], BaseModel]) -> BaseModel:
        """Find the caller, run the action, and let only RuleError text reach the client."""
        with session_factory() as db:
            header = (ctx.headers or {}).get("authorization", "")
            scheme, _, token = header.partition(" ")
            user = auth.user_for_bearer(db, token.strip()) if scheme.lower() == "bearer" and token.strip() else None
            if user is None:
                raise ToolError(NO_TOKEN)
            try:
                return action(db, user)
            except RuleError as error:
                raise ToolError(str(error)) from error

    @mcp.tool()
    def search_restaurants(
        ctx: Context,
        query: Annotated[str | None, Field(description="Words in a dish, restaurant or cuisine name")] = None,
        cuisine: str | None = None,
        veg_only: bool = False,
        max_price: Annotated[int | None, Field(description="Highest price of one dish, in rupees")] = None,
        min_rating: Annotated[float | None, Field(description="Lowest restaurant rating")] = None,
        min_spice: Annotated[int | None, Field(description="Lowest spice level, 1 to 5. Spicy means 3")] = None,
        max_eta_minutes: Annotated[int | None, Field(description="Longest delivery time")] = None,
        exclude_allergens: Allergens = None,
    ) -> SearchOutput:
        """Find open dishes in the user's city, with price and ETA. Already matches the user's diet and allergens."""
        def action(db, user):
            dishes = catalog.search_for_user(
                db, user, exclude_allergens=exclude_allergens, query=query, cuisine=cuisine, veg_only=veg_only,
                max_price=max_price, min_rating=min_rating, min_spice=min_spice, max_eta_minutes=max_eta_minutes)
            return SearchOutput(count=len(dishes), dishes=dishes)
        return run(ctx, action)

    @mcp.tool()
    def get_menu(ctx: Context, restaurant_id: Annotated[str, Field(description="Such as R001")]) -> MenuOutput:
        """The full menu of one restaurant. Each dish says if it is allowed for this user."""
        def action(db, user):
            menu = catalog.menu_for_user(db, user, restaurant_id)
            if menu is None:
                raise RuleError(f"No restaurant {restaurant_id}. Use search_restaurants to find valid ids.")
            return MenuOutput(**menu)
        return run(ctx, action)

    @mcp.tool()
    def add_to_cart(
        ctx: Context,
        dish_id: Annotated[str, Field(description="Such as D0001")],
        quantity: int = 1,
        exclude_allergens: Allergens = None,
        max_total: MaxTotal = None,
    ) -> CartOutput:
        """Add a dish to the cart. Refused if it breaks diet, allergens, the limit, or the cart has another restaurant."""
        return run(ctx, lambda db, user: CartOutput(**cart.add_to_cart(
            db, user, dish_id, quantity, exclude_allergens, max_total)))

    @mcp.tool()
    def update_cart_item(
        ctx: Context, dish_id: str,
        quantity: Annotated[int, Field(description="The new quantity. 0 removes the dish")],
    ) -> CartOutput:
        """Change the quantity of a dish in the cart. Use quantity 0 to remove it."""
        return run(ctx, lambda db, user: CartOutput(**cart.update_cart_item(db, user, dish_id, quantity)))

    @mcp.tool()
    def view_cart(ctx: Context) -> CartOutput:
        """Show the cart with line totals and the total."""
        return run(ctx, lambda db, user: CartOutput(**cart.view_cart(db, user)))

    @mcp.tool()
    def preview_order(
        ctx: Context, exclude_allergens: Allergens = None, max_total: MaxTotal = None,
        cutlery: Annotated[bool, Field(strict=True, description="False if the user wants no cutlery")] = True,
        food_note: Annotated[str, Field(description="A note for the kitchen, such as less spicy. At most 200 characters")] = "",
        delivery_note: Annotated[str, Field(description="A note for the rider, such as call on arrival. At most 200 characters")] = "",
        diet_for_this_order: Annotated[str | None, Field(description="A diet for this order only. It can only be as strict as the profile diet or stricter (veg, jain)")] = None,
    ) -> PreviewOutput:
        """Check the cart and get a confirmation_id. This does NOT place the order. Show the result to the user,
        with the price breakdown and the instructions. `total` is the final amount."""
        return run(ctx, lambda db, user: PreviewOutput(**orders.preview_order(
            db, user, exclude_allergens, max_total, None, cutlery, food_note, delivery_note, diet_for_this_order)))

    @mcp.tool()
    def place_order(
        ctx: Context,
        confirmation_id: Annotated[str, Field(description="From preview_order. Valid 10 minutes, single use")],
        confirm_high_value: Annotated[bool, Field(strict=True, description="Set true only after the user agrees again to a total above Rs 2000")] = False,
    ) -> PlaceOutput:
        """Place the order. Needs a valid confirmation_id from preview_order, and the user's clear yes."""
        return run(ctx, lambda db, user: PlaceOutput(**orders.place_order(db, user, confirmation_id, confirm_high_value)))

    @mcp.tool()
    def track_order(
        ctx: Context, order_id: Annotated[str | None, Field(description="Leave empty for the latest order")] = None,
    ) -> TrackOutput:
        """The status and time left of an order."""
        return run(ctx, lambda db, user: TrackOutput(**tracking.track_order(db, user, order_id)))

    @mcp.tool()
    def get_suggestions(ctx: Context) -> SuggestionsOutput:
        """Ideas: the user's usual dishes from past orders, and dishes that suit this time of day. Only dishes the
        user may eat and that are open now. This only suggests. Adding to the cart still needs add_to_cart."""
        return run(ctx, lambda db, user: SuggestionsOutput(**suggestions.suggestions(db, user)))

    @mcp.tool()
    def cancel_order(ctx: Context, order_id: str) -> CancelOutput:
        """Cancel an order. Only possible while it is PLACED or ACCEPTED."""
        return run(ctx, lambda db, user: CancelOutput(**tracking.cancel_order(db, user, order_id)))

    return mcp
