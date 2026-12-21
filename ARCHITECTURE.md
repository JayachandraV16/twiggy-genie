# Twiggy Genie: design note

Status: agreed on 21 Dec. Only the tables and seed script exist so far.

## Shape

```
Browser (React) ──> Genie agent ──> /mcp ─┐
Claude / Cursor / Inspector ────> /mcp ───┼──> services (all rules) ──> Postgres (Neon)
REST clients ───────────────────> /api ───┘
```

One FastAPI app serves everything from one URL. Rules live only in the service
layer, so every client gets the same checks. The model is treated as untrusted.

## Rules the server enforces

| Rule | Detail |
|---|---|
| Diet | veg: `veg` dishes. jain: `veg` and `jain_friendly`. eggetarian: `veg` or `egg`. nonveg: all. |
| Allergens | No dish may share an allergen with the profile or with this order's extra list |
| Budget | A limit stated for an order is hard. The profile budget is only a default. |
| High value | Total above ₹2,000 needs a second, explicit confirmation |
| Open | `is_open` is true and the time in IST is inside opening hours (which may cross midnight) |
| One restaurant | A dish from a second restaurant is refused; the cart is never cleared silently |
| Confirmation | 10 minutes, single use, tied to the user and the cart version |
| Place order | Re-checks every rule above, in one transaction |
| Injection | Restaurant descriptions never reach a model. No tool can change the address. |

## MCP tools

| Tool | Required | Optional |
|---|---|---|
| `search_restaurants` | | query, cuisine, veg_only, max_price, min_rating, min_spice, max_eta_minutes, exclude_allergens |
| `get_menu` | restaurant_id | |
| `add_to_cart` | dish_id | quantity, exclude_allergens, max_total |
| `update_cart_item` (added) | dish_id, quantity (0 removes) | |
| `view_cart` | | |
| `preview_order` | | exclude_allergens, max_total |
| `place_order` | confirmation_id | confirm_high_value |
| `track_order` | | order_id (default: latest) |
| `cancel_order` | order_id | |

`update_cart_item` is extra: the eight required tools cannot remove a dish or
lower a quantity. The required names are unchanged.

## Data model

`users` 1─n `api_tokens`; `users` 1─1 `carts` 1─n `cart_items`;
`restaurants` 1─n `dishes`; `users` 1─n `confirmations` 1─0..1 `orders` 1─n `order_items`.

## Delivery time and order status

- ETA = longest prep time in the cart + straight-line distance at 20 km/h.
- Users with only a city are placed at the middle of that city's restaurants.
- Status is calculated from `placed_at`: PLACED, ACCEPTED (1 min), PREPARING
  (3 min), OUT_FOR_DELIVERY (after prep time), DELIVERED (at ETA).
- Cancel is allowed while PLACED or ACCEPTED.

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| One service, not microservices | One URL, one deploy | Scales as one unit |
| Status calculated, no worker | Survives restarts, lets the database sleep | No push without an open connection |
| Own agent loop, no framework | Every step is visible | We write retries and limits ourselves |
| SQL filters, no vector search | Exact, testable results | No fuzzy "comfort food" matching |
| `create_all`, no migrations | Faster for one week | A schema change means recreating tables |

## Known limit

From an outside MCP client, the server cannot prove a human said yes. It can
only force a separate preview step. Genie also waits for a real "yes" in code.

## Open questions for the organisers

1. Does "closed" mean only `is_open: false`, or also outside opening hours?
2. Do the tests expect particular tool parameter names?
3. Which delivery address do test users get?

## Plan

| Day | Goal |
|---|---|
| Mon 21 | Tables, seed, search with ETA |
| Tue 22 | Cart, preview, place, guardrails, order status |
| Wed 23 | Auth, MCP server, deploy (checkpoint: MCP works on the live URL) |
| Thu 24 | Agent loop and the "yes" gate |
| Fri 25 | Chat UI, live cart, streaming |
| Sat 26 | Evals, attack script, fixes |
| Sun 27 | Docs, mock walkthrough, submit by early evening |
