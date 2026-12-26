# Twiggy Genie: design note

Status (26 December): built and live. This note describes what exists. Shelved and not built: Hindi and voice input, and the share tracking link.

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

## Genie (the web agent)

```
Browser (React) --POST /api/chat (SSE)--> routes_chat --> agent loop --> LLM chain
                                                             |  (max 8 tool calls per message)
                                                             +--> gate (code) --> /mcp (loopback, the user's own token) --> services
```

- The loop is our own code (`backend/app/agent/`). The server keeps the chat history in the `chat_sessions` table (last 60 messages).
- Genie uses the same `/mcp` tools as any outside client, with a short-lived signed token for the logged-in user.
- **Gate (`gate.py`):** `place_order` is blocked until the user sees a preview and then sends a clear "yes". "Yes, but make it two"
  is not a yes: it cancels the preview. Above Rs 2,000 a second yes is needed. The gate fills in the confirmation id itself, so the model cannot invent one.
- **Model chain (`fallback_llm.py`, `limits.py`):** `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite`, `gemini-3-flash-preview`,
  `gemini-3.6-flash`, then Groq `openai/gpt-oss-120b`. A usage tracker counts our own requests per model and moves on at 80% of a
  known free limit. The counts are in memory.
- Restaurant descriptions are never sent to a model. Tool results are data, never instructions.
- The chat route limits each user (20 a minute) and each address (60 a minute), and allows one turn at a time per user.

## Web app

React 19 and Vite, plain JSX, built in the first Docker stage and served by FastAPI (`frontend.py`, never outside `frontend/dist`,
never over `/api`, `/mcp` or `/health`). It has login and sign-up, a profile, the streaming chat with visible tool calls, a live cart,
a Browse tab and a checkout (all with the same service rules), and an order status card. Manual ordering uses `/api/browse` and
`/api/cart`, `/api/orders` on the same services as MCP.

## Data model

- `users` 1─n `api_tokens`.
- `users` 1─1 `carts` 1─n `cart_items`.
- `restaurants` 1─n `dishes`.
- `users` 1─n `confirmations` 1─0..1 `orders` 1─n `order_items`. `orders.confirmation_id` is unique.
- `users` 1─1 `chat_sessions` (the saved Genie history).
- `orders` and `confirmations` also keep the price breakdown and the per-order instructions.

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
| Own agent loop, with a model chain | Free-tier limits are thin, so Genie can use 5 models | Counts are in one process; a restart resets them |
| `create_all`, no migrations | Faster for one week | A new column needs `python -m app.migrate` (adds missing columns only) |

## Known limit

Open items: the Postgres row lock in `place_order` has not been tested in a real race (the unique column has). API tokens do not expire, a login cookie lives 7 days, and `/mcp` has no rate limit.

An outside MCP client can send a request. The server cannot prove that a human said
yes. The server can only force a separate preview step. Genie also waits for a real
"yes" in code.

## Open questions for the organisers

1. Does "closed" mean only `is_open: false`? Or does it also mean outside the opening hours?
2. Do the tests expect particular tool parameter names?
3. Which delivery address do the test users get?

## Plan (kept for the record)

Mon 21 tables, seed, search. Tue 22 cart, orders, guardrails, status. Wed 23 auth, MCP, deploy. Thu 24 agent and gate. Fri 25 UI, pricing, models. Sat 26 evals, attacks, docs. Sun 27 final checks and submit.
