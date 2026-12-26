# Twiggy Genie: design note

Status (26 December): the code in the working tree is described here. Not all of it is on the live site. The live site runs the last
pushed commit (`86a98ff`). It has 9 MCP tools and has no group link, no status stream, no suggestions and no Hinglish "yes".
[README.md](README.md) has the table that says, for each feature, what is only tested, what was run locally and what was checked live.
Not built: voice input, and a share link for order tracking.

## Shape

```
Browser (React) ──> Genie agent ──> /mcp ─┐
Claude / Cursor / Inspector ────> /mcp ───┼──> services (all rules) ──> Postgres (Neon)
REST clients ───────────────────> /api ───┘
Friend with a share link ───> /api/group ─┘  (can only add dishes)
```

One FastAPI app serves everything from one URL. The rules are only in the service
layer. Because of this, each client gets the same checks. The model is not trusted.

## Rules the server enforces

| Rule | Detail |
|---|---|
| Diet | veg: `veg` dishes. jain: `veg` and `jain_friendly` dishes. eggetarian: `veg` or `egg` dishes. nonveg: all dishes. |
| Allergens | A dish must not share an allergen with the profile or with the extra list of this order. Common words map to the dataset names (peanuts, tree nuts, milk, eggs, wheat, shrimp, prawns, soya). Unknown words stay as typed. |
| Budget | A limit that is stated for an order is hard. The profile budget is only a default. Both are checked against the final amount (`payable`: dishes + tax + fees - discount). |
| High value | A final amount above ₹2,000 needs a second, explicit confirmation. |
| Price | `pricing.breakdown` gives subtotal, tax, delivery fee, platform fee, discount and payable. The rates are settings and are all 0 for now. |
| Instructions | `preview_order` takes cutlery, a kitchen note, a rider note and a diet for this order. The diet can only be stricter than the profile. The text is data and never changes a rule. |
| Open | `is_open` is true, and the time in IST is inside the opening hours. The hours can cross midnight. |
| One restaurant | A dish from a second restaurant is refused. The cart is never cleared silently. |
| Confirmation | It is valid for 10 minutes. It is single use. It is tied to the user and to the cart version. |
| Place order | It checks all the rules above again, in one transaction. |
| Injection | Restaurant descriptions never go to a model. No tool can change the address. |

## MCP tools (10)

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
| `get_suggestions` (added) | | |

MCP runs in stateless mode with JSON replies: a restart loses no session. A bearer token is
checked twice, once by a gate on `/mcp` and once inside each tool.

`update_cart_item` and `get_suggestions` are extra tools. The eight required tools cannot remove a dish
or decrease a quantity. The names of the required tools do not change.
`get_suggestions` only reads. It gives the dishes that the user ordered most often (cancelled orders do not count) and well-rated dishes
that suit the time of day in IST (breakfast, lunch, snacks, dinner, late night). Both lists come from the same user-filtered search as
`search_restaurants`, so they respect diet, allergens and opening hours. The time-of-day match is a small word list on dish names,
because the data has no meal category. A suggestion never adds anything to a cart.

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
- **Languages (in code, `gate.py`):** the whole message must be one of a fixed list of short phrases. The list has English, Hinglish
  (Hindi in Roman letters, for example "haan ji", "theek hai") and Hindi in Devanagari (for example "हाँ", "ठीक है"). The text is
  normalised first, and only Latin and Devanagari letters are kept. A message with any digit is never a yes ("yes, 2 please"), so a change
  cannot hide inside a yes. A yes in another script, or one that uses look-alike letters, is not a yes. The prompt tells the model to
  answer in the language of the user, but the rules do not change with the language. Voice input is not built.
- **Model chain (`fallback_llm.py`, `limits.py`):** `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite`, `gemini-3-flash-preview`,
  `gemini-3.6-flash`, then Groq `openai/gpt-oss-120b`. A usage tracker counts our own requests per model and moves on at 80% of a
  known free limit. The counts are in memory.
- Restaurant descriptions are never sent to a model. Tool results are data, never instructions.
- The chat route limits each user (20 a minute) and each address (60 a minute), and allows one turn at a time per user.

## Group share links (backend only)

The owner shares a link to the cart. A friend opens it, sees the dishes of the one restaurant that the owner may eat, and adds dishes.
The owner still sees the whole cart, gets the preview and says yes. The code is in `services/group.py` and `routes_group.py`.

- A friend can only add. A friend cannot remove, preview or place anything. A friend can add only dishes of the restaurant of the link.
- Every add goes through `cart.add_to_cart` for the owner. The owner's diet, allergens and opening hours apply. A friend can name
  allergens of their own (at most 8). They count for that one add and are not saved.
- A friend's add changes the cart version. An older preview is then refused by the server.
- The token is random and is shown once. Only its SHA-256 hash is stored. A new link switches off the old one. A link lasts 2 hours
  and takes at most 40 adds. An unknown, expired or revoked link gives one and the same error text.
- A friend's name (1 to 30 characters, control characters and `<` `>` removed) is stored in `cart_items.added_by` and shown in the
  web page only. It is not part of the cart output that MCP and Genie read, so it never goes to a model.
- The two public friend routes are rate limited (60 a minute per address).
- There is no page for it in the web app yet.

## Live order status (backend only)

`GET /api/orders/{id}/events` (`latest` works as the id) is a Server-Sent Events stream. There is no worker: the stream calculates the status
from `placed_at` every 5 seconds, through the same `tracking.track_order`. It sends `status` when the status changes (the first one is the
status at the time of connecting) and then `end` when the order is DELIVERED or CANCELLED. It stops after 90 minutes. Another user's order
gives the same error as a missing order. A user can have at most 3 open streams (429 after that, counted in the memory of one process).
The count goes back down when a stream closes. The web app does not use it yet: it polls `GET /api/orders/{id}` every 15 seconds.

## Web app

React 19 and Vite, plain JSX, built in the first Docker stage and served by FastAPI (`frontend.py`, never outside `frontend/dist`,
never over `/api`, `/mcp` or `/health`). It has login and sign-up, a profile, the streaming chat with visible tool calls, a live cart,
a Browse tab and a checkout (all with the same service rules), and an order status card. Manual ordering uses `/api/browse` and
`/api/cart`, `/api/orders` on the same services as MCP.

## Safety rules (summary)

1. The model is not trusted. Diet, allergens, budget, opening hours, the confirmation and the Rs 2,000 rule are checked in the service layer.
   MCP, REST and Genie all reach the same checks.
2. `place_order` needs a confirmation id from `preview_order`. It is valid for 10 minutes, single use, and tied to the user and to the cart version.
3. Genie adds a second lock in code: no `place_order` without a clear "yes" after the preview, a changed or doubtful message cancels the
   preview, and above Rs 2,000 two separate yes messages are needed. `confirm_high_value` must be a real boolean.
4. Restaurant descriptions and friend names never reach a model. `contains_injection` is a second line of defence only.
5. No tool can change the delivery address.
6. API tokens are stored as hashes. Passwords use scrypt with a salt. The login message is the same for a wrong email and a wrong password.
   The web cookie is `HttpOnly` and `SameSite=Lax` (and `Secure` on https). Genie gets a short-lived signed token, not the API token.
7. A user sees only their own cart, orders and chat. Another user's order looks like a missing one.
8. Rate limits: 10 a minute per address for `/api/eval/token`, 20 for auth routes, 20 per user and 60 per address for chat,
   60 per address for the friend routes. They live in the memory of one process. `/mcp` has no rate limit.
9. The app refuses to start on Render with the dev `SECRET_KEY` or with SQLite.

## Data model

- `users` 1─n `api_tokens`.
- `users` 1─1 `carts` 1─n `cart_items`. `cart_items.added_by` holds the names of friends who added the dish through a share link.
- `users` 1─n `group_links` (only the token hash is stored; `restaurant_id`, `adds`, `expires_at`, `revoked_at`).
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
| Status stream that polls the calculation | No worker, and the stream needs no new state | Each open stream wakes the database every 5 seconds, so it is limited to 3 per user and 90 minutes |
| Own agent loop, no framework | Every step is visible | We write the retries and limits ourselves |
| SQL filters, no vector search | Exact results that we can test | No fuzzy match for words such as "comfort food" |
| Own agent loop, with a model chain | Free-tier limits are thin, so Genie can use 5 models | Counts are in one process; a restart resets them |
| A fixed list of yes phrases, not a model | A yes cannot be faked by clever text | Only the listed phrases count; "ok great, go ahead" is not a yes |
| `create_all` plus `python -m app.migrate`, no migration tool | Faster for one week, and no new library | `migrate` only creates tables and adds missing columns. It never changes or drops anything |

## Known limits

- The row lock in `place_order` (`with_for_update`) was tested in real races on a local PostgreSQL 18.6 (`tests/test_postgres.py`, and a live
  server with 8 simultaneous requests). It was not tested on Neon. SQLite ignores the lock, so the SQLite race test (`tests/test_concurrency.py`)
  proves only the unique column on `orders.confirmation_id`. Both layers hold: with the lock removed, the unique column still allows one order only.
- `python -m app.migrate` creates missing tables and adds missing columns only. It prints only the `ALTER` lines (not the tables that it creates), and it
  never adds an index, a constraint or a foreign key to a table that already exists.
- API tokens do not expire. A login cookie lives 7 days and logout only clears it in the browser. `/mcp` has no rate limit.
  There is no daily cost cap on chat.
- Rate limits, the stream count and the model usage counts are in the memory of one process. This is fine for one Render instance.
- `test_two_yes_messages_at_the_same_time_make_one_order` fails in about 1 run in 20, because the shared in-memory test database uses
  one connection for all threads. It has never made two orders.

An outside MCP client can send a request. The server cannot prove that a human said
yes. The server can only force a separate preview step. Genie also waits for a real
"yes" in code.

## Open questions for the organisers

1. Does "closed" mean only `is_open: false`? Or does it also mean outside the opening hours?
2. Do the tests expect particular tool parameter names?
3. Which delivery address do the test users get?

## Plan (kept for the record)

Mon 21 tables, seed, search. Tue 22 cart, orders, guardrails, status. Wed 23 auth, MCP, deploy. Thu 24 agent and gate. Fri 25 UI, pricing, models. Sat 26 evals, attacks, docs. Sun 27 final checks and submit.
