# Twiggy Genie: design note

Status: agreed on 21 December. The tables, the seed script, search, menus, ETA, the
cart, orders, tracking, accounts, the guardrails functions and the MCP server exist so far.

## Shape

```
Browser (React) ──> Genie agent ──> /mcp ─┐
Claude / Cursor / Inspector ────> /mcp ───┼──> services (all rules) ──> Postgres (Neon)
REST clients ───────────────────> /api ───┘
```

One FastAPI app serves everything from one URL. The rules are only in the service
layer. Because of this, each client gets the same checks. The model is not trusted.

## Rules the server enforces

| Rule | Detail |
|---|---|
| Diet | veg: `veg` dishes. jain: `veg` and `jain_friendly` dishes. eggetarian: `veg` or `egg` dishes. nonveg: all dishes. |
| Allergens | A dish must not share an allergen with the profile or with the extra list of this order. |
| Budget | A limit that is stated for an order is hard. The profile budget is only a default. Both are checked against the final amount (`payable`: dishes + tax + fees - discount). |
| High value | A final amount above ₹2,000 needs a second, explicit confirmation. |
| Price | `pricing.breakdown` gives subtotal, tax, delivery fee, platform fee, discount and payable. The rates are settings and are all 0 for now. |
| Instructions | `preview_order` takes cutlery, a kitchen note, a rider note and a diet for this order. The diet can only be stricter than the profile. The text is data and never changes a rule. |
| Open | `is_open` is true, and the time in IST is inside the opening hours. The hours can cross midnight. |
| One restaurant | A dish from a second restaurant is refused. The cart is never cleared silently. |
| Confirmation | It is valid for 10 minutes. It is single use. It is tied to the user and to the cart version. |
| Place order | It checks all the rules above again, in one transaction. |
| Injection | Restaurant descriptions never go to a model. No tool can change the address. |

## MCP tools

| Tool | Required | Optional |
|---|---|---|
| `search_restaurants` | | query, cuisine, veg_only, max_price, min_rating, min_spice, max_eta_minutes, exclude_allergens |
| `get_menu` | restaurant_id | |
| `add_to_cart` | dish_id | quantity, exclude_allergens, max_total |
| `update_cart_item` (added) | dish_id, quantity (0 removes the dish) | |
| `view_cart` | | |
| `preview_order` | | exclude_allergens, max_total, cutlery, food_note, delivery_note, diet_for_this_order |
| `place_order` | confirmation_id | confirm_high_value |
| `track_order` | | order_id (default: the latest order) |
| `cancel_order` | order_id | |

MCP runs in stateless mode with JSON replies: a restart loses no session. A bearer token is
checked twice, once by a gate on `/mcp` and once inside each tool.

`update_cart_item` is an extra tool. The eight required tools cannot remove a dish
or decrease a quantity. The names of the required tools do not change.

## Data model

- `users` 1─n `api_tokens`.
- `users` 1─1 `carts` 1─n `cart_items`.
- `restaurants` 1─n `dishes`.
- `users` 1─n `confirmations` 1─0..1 `orders` 1─n `order_items`.

## Delivery time and order status

- ETA = the longest prep time in the cart + the straight-line travel time at 20 km/h.
- A user who gave only a city is placed at the middle of the restaurants in that city.
- The server calculates the status from `placed_at`: PLACED, ACCEPTED (after 1 minute),
  PREPARING (after 3 minutes), OUT_FOR_DELIVERY (after the prep time) and DELIVERED
  (at the ETA).
- A user can cancel while the status is PLACED or ACCEPTED.

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| One service, not microservices | One URL and one deploy | The whole service scales as one unit |
| Calculated status, no worker | It survives restarts. The database can sleep. | No push without an open connection |
| Own agent loop, no framework | Every step is visible | We write the retries and limits ourselves |
| SQL filters, no vector search | Exact results that we can test | No fuzzy match for words such as "comfort food" |
| `create_all`, no migrations | Faster for one week | A new column needs `python -m app.migrate` (adds missing columns only) |

## Known limit

An outside MCP client can send a request. The server cannot prove that a human said
yes. The server can only force a separate preview step. Genie also waits for a real
"yes" in code.

## Open questions for the organisers

1. Does "closed" mean only `is_open: false`? Or does it also mean outside the opening hours?
2. Do the tests expect particular tool parameter names?
3. Which delivery address do the test users get?

## Plan

| Day | Goal |
|---|---|
| Mon 21 | Tables, seed, search with ETA |
| Tue 22 | Cart, preview, place, guardrails, order status |
| Wed 23 | Auth, MCP server, deploy (checkpoint: MCP works on the live URL) |
| Thu 24 | Agent loop and the "yes" gate |
| Fri 25 | Chat UI, live cart, streaming |
| Sat 26 | Evals, attack script, fixes |
| Sun 27 | Docs, mock walkthrough, submit in the early evening |
