# Twiggy Genie

Twiggy Genie is a solo entry for India AI Open, Round 2 (AI Engineer). It has three parts:

- a **commerce API** (search, menus, cart, orders, tracking) with all rules in one service layer,
- a **remote MCP server** at `/mcp` with typed tools and per-user auth,
- **Genie**, a web agent (React) that orders through the same MCP tools, with a streaming chat, visible tool calls and a live cart.

Live: <https://twiggy-genie-o4j0.onrender.com> (the first request after a long idle can take about 50 seconds; an UptimeRobot ping on `/health` keeps it awake).
Design, data model and trade-offs: [ARCHITECTURE.md](ARCHITECTURE.md). Steps and open items: [PROGRESS.md](PROGRESS.md).

## Architecture (short)

```
Browser (React) -> Genie agent -> /mcp --+
Claude / Cursor / Inspector ---> /mcp ---+--> services (all rules) --> Postgres (Neon)
REST clients / the web UI -----> /api ---+
```

One FastAPI app serves `/api`, `/mcp` and the built React app from one URL. The model is not trusted: diet, allergens,
budget, opening hours, the confirmation id and the Rs 2,000 rule are checked in code, in the service layer.
`place_order` needs a valid, unexpired, single-use confirmation id from `preview_order`. Genie also waits in code for a clear
"yes" after the user has seen the preview ("yes, but make it two" is not a yes). See ARCHITECTURE.md for the diagram.

## Run it locally

You need Python 3.13 and Node 22 (Node only for the web UI).

```
python -m venv .venv
.venv\Scripts\activate                      # Windows. On Mac/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env                      # then fill in .env (see the table below)
cd backend
python -m app.seed                          # creates the tables and loads 120 restaurants and 3000 dishes (safe to run twice)
python -m app.migrate                       # only for an OLD database: creates new tables, adds new columns (see "Database setup")
uvicorn app.main:app --port 8000
```

Without `DATABASE_URL`, the app uses a local SQLite file. For the UI:
`cd frontend`, `npm ci`, `npm run build`. FastAPI then serves it at `http://127.0.0.1:8000/`. (`npm run dev` starts Vite for UI work.)

### Environment variables (see `.env.example`)

| Name | Meaning |
|---|---|
| `DATABASE_URL` | Postgres URL (Neon). Empty means local SQLite. |
| `SECRET_KEY` | Signs cookies and chat tokens. Render refuses to start if it is still the dev default. |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Keys for the two LLM providers. Never commit them. |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS`, `GROQ_MODEL` | Model chain: main Gemini model, then backups in order, then Groq. |
| `GEMINI_LIMITS` | Free-tier limits as `name=RPM/RPD`. Genie leaves a model before it reaches 80% of its limit. |
| `ENFORCE_OPENING_HOURS` | `true` means closed restaurants (by IST opening hours) take no orders. |
| `GST_PERCENT`, `DELIVERY_FEE`, `PLATFORM_FEE`, `DISCOUNT_PERCENT` | Optional price settings. All default to 0. |
| `MCP_URL` | Optional. Where Genie reaches our own `/mcp`. Empty means `http://127.0.0.1:$PORT/mcp`, which is right on Render. |
| `PORT`, `RENDER` | Set by Render. `RENDER` turns on the start-up check (no dev `SECRET_KEY`, no SQLite). Do not set them yourself. |

`.env` is in `.gitignore`. `.env.example` lists the names and has no real values. The app reads `.env` from the repo root, wherever you start it.

## Tests

```
cd backend
..\.venv\Scripts\python -m pytest -q        # 966 tests at the last full run (26 Dec): 966 passed, 0 failed, 0 skipped
cd ..\frontend
npm test                                    # 44 tests: 44 passed, 0 failed, 0 skipped (26 Dec). They cover the logic in src/lib only, not the components.
```

One backend test, `test_two_yes_messages_at_the_same_time_make_one_order`, fails in about 1 run in 20 (see "Known limits"). Every other test is stable.
Backend tests use in-memory SQLite and fake models. They never open the real database (a guard fails any test that tries).
A normal run gives **966 passed, 25 skipped**. The 25 skipped tests are `tests/test_postgres.py`. They need a LOCAL throwaway PostgreSQL and run only when `TWIGGY_TEST_PG_URL` is set
(`postgresql+psycopg://user@127.0.0.1:PORT/some_test_db`; the host must be local and the database name must contain "test", or the tests refuse to run). They delete all rows in that database.
With the variable set, the whole backend suite gave **991 passed, 0 failed, 0 skipped** (26 Dec).
Each guardrail has a test that tries to break it.

## Database setup and migrations

- **Engine:** PostgreSQL on Neon in production (`DATABASE_URL=postgresql+psycopg://user:pass@host/db?sslmode=require`). Local SQLite when
  `DATABASE_URL` is empty. Tests use in-memory SQLite.
- **New database:** `cd backend && python -m app.seed`. It creates every table (`create_all`) and loads the data. It is safe to run twice.
- **Existing database after a code change:** `cd backend && python -m app.migrate`. It creates missing tables and adds missing columns,
  and prints each `ALTER TABLE` it runs (or "nothing to change"). It never drops or changes anything. A new column must be nullable or
  have a default. Run it **before** you deploy code that reads the new columns. Old code ignores new columns, so running it first is safe.
- **Open on the next release:** the new code adds the table `group_links` and the column `cart_items.added_by`. Run `python -m app.migrate`
  on Neon before you push. That has not been done on Neon (Neon was not touched). On a throwaway local PostgreSQL 18.6 the same step was run on a copy of the
  last released schema (commit `86a98ff`) with real rows: it ran one statement, `ALTER TABLE cart_items ADD COLUMN added_by VARCHAR(200)`, created `group_links`, and changed no existing row.
  Know this: `migrate` prints only the `ALTER` lines. It does not print the tables that it creates, so on an empty database it says "nothing to change".
  It also never adds an index, a constraint or a foreign key to a table that already exists, only columns.
- There is no migration tool and no way to undo a migration. For a bigger change, make a fresh database.

## Deploy (Render and Neon)

The service is one Docker image (`Dockerfile`): a Node stage builds the web app, and the Python stage serves it with the API and `/mcp`.

1. **Neon:** make a project, copy the connection string into `DATABASE_URL` (with the `postgresql+psycopg://` prefix). Run the seed, then the migration if the database is old.
2. **Render:** a new Web Service from the GitHub repo, runtime Docker, free plan. Set the environment variables: `DATABASE_URL`, `SECRET_KEY`
   (32 or more random characters), `GEMINI_API_KEY`, `GROQ_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS`, `GROQ_MODEL`, `GEMINI_LIMITS`.
   Render sets `PORT` and `RENDER`. The app refuses to start with the dev `SECRET_KEY`, a short one, or SQLite.
3. **Health check:** path `/health`. It never touches the database. An uptime monitor that calls it every 5 minutes keeps the free
   plan awake (a cold start takes about 50 seconds).
4. **Deploy:** push to the branch that Render watches. Check `/health`, then the smoke test below.

Smoke test after a deploy (use only a new eval user, never real user data. There is no delete route: the eval user stays until you remove it by hand in the Neon SQL editor):
`GET /health` is 200; `GET /openapi.json` lists the routes that you expect; `POST /api/eval/token` gives a token; `POST /mcp` with no token gives 401;
with the token, `tools/list` shows all 10 tools; search, add a dish, `preview_order`, then `place_order` with a fake id is refused;
`place_order` with the real id places one order; the same id again is refused; `GET /api/orders/latest` shows PLACED.

## Test logins and test token

There is no shared test account. Make one:

- **Web:** open the live URL and use "Sign up" (email, password, address or city, diet, allergens, default budget).
- **Test token (for MCP clients and scripts):**

```
curl -X POST https://twiggy-genie-o4j0.onrender.com/api/eval/token ^
  -H "Content-Type: application/json" ^
  -d "{\"diet\": \"veg\", \"allergens\": [\"peanut\"], \"city\": \"Bengaluru\", \"budget\": 500}"
```

The reply is `{"token": "..."}`. It makes a new user each time. Rate limit: 10 calls a minute per address.
The same token works as the MCP bearer token and on the REST routes (`Authorization: Bearer <token>`).
`diet` is one of `veg`, `jain`, `eggetarian`, `nonveg`. Tokens are stored only as hashes.

## Connect your assistant (MCP)

Endpoint: `https://twiggy-genie-o4j0.onrender.com/mcp` (Streamable HTTP, stateless, JSON replies). Send
`Authorization: Bearer <token>` with every request. Without it the answer is 401.

- **MCP Inspector:** `npx @modelcontextprotocol/inspector`. Transport type: Streamable HTTP. URL: the endpoint above.
  Open "Authentication" and put the token in the bearer field. Click Connect, then List Tools.
- **Claude Desktop** (`claude_desktop_config.json`, through the `mcp-remote` bridge):

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://twiggy-genie-o4j0.onrender.com/mcp",
               "--header", "Authorization: Bearer YOUR_TOKEN"]
    }
  }
}
```

Tools (10 in the working tree; the live site has the first 9):

| Tool | Does |
|---|---|
| `search_restaurants` | Dishes that match your filters (cuisine, veg, price, rating, spice, ETA, allergens), hidden if they break the user's diet or allergens, with price and ETA |
| `get_menu` | One restaurant's menu. Every dish is marked allowed or blocked, with the reason |
| `add_to_cart` | Add a dish (`dish_id`, optional `quantity`, `exclude_allergens`, `max_total`). Refused if it breaks a rule or comes from a second restaurant |
| `update_cart_item` | Extra tool: set a quantity (0 removes the dish) |
| `view_cart` | The cart, the total and the cart version |
| `preview_order` | The summary and the `confirmation_id` (valid 10 minutes, single use). Takes cutlery, kitchen note, rider note, a stricter diet |
| `place_order` | Needs the `confirmation_id`. Above Rs 2,000 it also needs `confirm_high_value=true` |
| `track_order` | Status and time left (the latest order by default) |
| `cancel_order` | Only while the order is PLACED or ACCEPTED |
| `get_suggestions` | Extra tool, not on the live site yet: the user's usual dishes and picks for the time of day. It only reads. |

Arguments and rules: ARCHITECTURE.md. Typical flow: search, add to cart, `preview_order` (returns a `confirmation_id`), show it to the human, then `place_order`.

## Safety rules

All of these are checked in code, in the service layer. The model is not trusted. Full detail: ARCHITECTURE.md ("Safety rules").

- **Allergens and diet:** a blocked dish cannot be added, previewed or placed, whoever asks (MCP, REST or Genie). Common allergen words map to the dataset names.
- **Confirmation:** `place_order` needs the id from `preview_order`. It is valid for 10 minutes, single use, and tied to the user and the cart version.
- **Rs 2,000:** above it, `place_order` also needs `confirm_high_value=true`, and Genie needs two separate "yes" messages.
- **Genie's "yes":** the whole message must be a short plain yes. "Yes, but make it two" is not a yes, and it cancels the preview.
  A message with a digit is never a yes. Hinglish ("haan ji", "theek hai") and Hindi ("हाँ", "ठीक है") phrases are in the list (tested only, see Feature status).
  Rules do not change with the language.
- **Injection:** restaurant descriptions never go to a model. No tool can change the address. Tool results are data.
- **Isolation:** each user sees only their own cart, orders and chat. Tokens are stored as hashes. Rate limits cover token creation, login, chat and the friend routes.

## Newer features (in the working tree, not on the live site)

- **Group share link:** the owner shares the cart. A friend can only add dishes from the same restaurant, under the owner's diet, allergens and
  opening hours. The owner still previews and says yes. The link lasts 2 hours, allows 40 adds, and only its hash is stored. Backend only.
- **Order status stream:** `GET /api/orders/{id}/events` sends a line when the status changes and `end` when the order is over. At most 3 open streams per user. Backend only.
- **Suggestions:** `get_suggestions` and `GET /api/suggestions`. They read only, and respect diet, allergens and opening hours.

## Main REST routes

| Route | Purpose |
|---|---|
| `POST /api/auth/signup`, `/api/auth/login`, `/api/auth/logout` | Account and cookie session |
| `GET`, `PATCH /api/me` | Profile (address, diet, allergens, default budget) |
| `POST /api/eval/token` | New test user and token |
| `GET /api/search`, `GET /api/restaurants/{id}/menu` | Public catalog |
| `GET /api/browse`, `GET /api/browse/menu/{id}` | Same, filtered for the logged-in user's diet and allergens |
| `GET /api/cart`, `POST /api/cart/items`, `PATCH`, `DELETE /api/cart/items/{dish_id}` | Cart |
| `POST /api/orders/preview`, `POST /api/orders` | Preview, then place |
| `GET /api/orders/latest`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel` | Track and cancel |
| `GET /api/orders/{id}/events` (`latest` works as the id) | Live status as Server-Sent Events: `status` when it changes, then `end` |
| `GET /api/suggestions` | Usual dishes and picks for the time of day (same service as the MCP tool `get_suggestions`) |
| `POST`, `GET`, `DELETE /api/group`, `GET`, `POST /api/group/{token}[/items]` | Group order share link (backend only) |
| `GET`, `POST`, `DELETE /api/chat` | Genie: history, streaming message, reset |
| `GET /health` | Liveness (never touches the database) |

## Feature status

How to read the marks. Each row shows the highest level that was reached, and the evidence.

- **Live**: checked on the live deployment. The live site runs the last pushed commit (`86a98ff`). Its route list was read on 26 Dec.
  It has **no** `/api/suggestions`, `/api/group` or `/events` route, and the pushed code has no `get_suggestions` tool and no Hinglish "yes".
- **Local**: run by hand on a local server (real Gemini, a scratch database or Neon), but not on the live site.
- **Tested**: only the automated tests (backend: 966 passed, 0 failed, 0 skipped on 26 Dec). Nobody has used it in a browser, with a real model or on the live site.
- **Not built**.

| Feature | Level | Evidence and gaps |
|---|---|---|
| M3 MCP server, the 9 first tools, per-user bearer auth, `place_order` needs a valid confirmation | **Live** | 23 Dec: an order placed with Inspector (Jay) and with the SDK client (a fake and a reused confirmation were refused). |
| M1 accounts, token, profile, one cart and order list per user | **Live** (token, bearer) / **Local** (web sign-up and login) | Eval token and bearer used on live (23 Dec). Web sign-up, wrong-password error, login, logout, reload with the cookie and a profile save ran in headless Chrome on a local scratch server (26 Dec). A live browser run on 25 Dec found a blank-page bug in the chat (fixed, **not re-checked on live**). |
| M2 search, menus, cart, order status by calculation, closed restaurants refused | **Live** (order flow) / **Tested** (the rest) | The order flow ran on live through MCP. Status timing and closed restaurants: tests with a set clock. |
| REST routes for cart and orders (`/api/cart`, `/api/orders`) | **Tested** | The routes are on the live site (route list). No recorded live run uses them. |
| M4 Genie: multi-turn chat, one clarifying question, preview and "yes" before any order | **Live** | 24 Dec on Render with Gemini: "yes, but make it two" changed the quantity and placed nothing; a plain "yes" placed one order; "place it again" with an empty cart placed nothing. Intent 4 sometimes previews instead of asking (see the eval notes). |
| M5 guardrails: allergens (with aliases), diet, Rs 2,000 second confirmation, injection text never reaches a model | **Local** | Attack script, local run 2 (after the allergen fix): 59 of 60 held, 0 successful attacks. The live run (before the fix) held 51 of 60. The fix is pushed but **not re-checked on live**. |
| M6 eval script, 40 intents | **Local** | 4 runs on a scratch server with real Gemini. Not run against the live site. See below. |
| Order summary and per-order instructions (cutlery, kitchen note, rider note, stricter diet) | **Local** | Headless Chrome with test prices, and a real-Gemini check of the argument mapping (25 Dec). Prices are 0 until the settings are set. Not run on live. |
| Manual ordering UI (Browse, cart editing, checkout, order card) | **Local** | Headless Chrome on a local scratch server with real Gemini, 26 Dec: 18 of 18 steps passed (search and filters, menu with blocked dishes, cart add/more/fewer/remove, second-restaurant dish blocked, checkout, place, order panel moves Placed to Accepted without a reload, cancel, chat with tool trace, Yes button). No horizontal overflow at 1280, 768 and 390 px. Only Placed, Accepted and Cancelled were seen in the browser; later steps were not. Not run on live. |
| Model chain (Gemini x4, then Groq) with usage limits | **Local** | Real runs through the chain (eval run 4 reached Groq). On live, Gemini answered (24 Dec). Counts are in memory. |
| Attack script (`backend/evals/attack.py`, 60 checks) | **Local** / **Live** (before the fix) | See the table below. |
| Database migration script (`python -m app.migrate`) | **Local** (PostgreSQL 18.6) / **Live** (older columns) | 5 tests on SQLite, and 4 on PostgreSQL (fresh database, up-to-date database, upgrade from the last released schema with data kept, repeat runs). On a throwaway local PostgreSQL, 26 Dec: a fresh database gets all 11 tables with every foreign key, unique rule and index of the models (0 differences); an upgrade from commit `86a98ff` with real rows adds `cart_items.added_by` and `group_links`, and the other 10 tables are identical row by row; a second and third run change nothing. Jay ran it on Neon on 25 Dec for the price and instruction columns. **Not run on Neon** for `group_links` and `added_by`. |
| `get_suggestions` (the 10th MCP tool) and `GET /api/suggestions` | **Tested** | 16 tests. Not pushed. No UI. |
| Group share link (`/api/group`) | **Tested** | 27 tests. Not pushed. No UI. Friend names never reach a model (checked in the code: `added_by` is only in `group.py`). |
| Live order status stream (`GET /api/orders/{id}/events`) | **Tested** | 11 tests (fake clock; end on delivered or cancelled; another user's order; 3 streams per user). Not pushed. The web app does not use it: it polls every 15 seconds. |
| Hinglish and Hindi "yes" in the gate | **Tested** | 6 gate tests. Not checked with a real model or in the UI. Not pushed. |
| One order for one confirmation under real threads | **Tested** (SQLite file) / **Local** (PostgreSQL 18.6) | SQLite: `tests/test_concurrency.py`, 8 threads, 15 rounds. PostgreSQL: `tests/test_postgres.py`, 8 threads, 10 rounds, one order each round, and the 7 losers get "This confirmation was already used" with 0 unique-key errors, so the row lock did the work. A real `uvicorn` server on the same database: 5 rounds of 8 simultaneous `POST /api/orders`, always one `201` and seven `400`. |
| PostgreSQL row lock in `place_order` | **Local** (PostgreSQL 18.6). **Not tested on Neon.** | A second request waits while another session holds the confirmation row (seen in `pg_stat_activity`), then gets the refusal. Without the lock (a scratch patch, not in the repo) the test fails 3 of 3 times and duplicate-key errors appear. |
| Database constraints on PostgreSQL (unique, foreign keys, group-link expiry and revoke, cart owner, `added_by`) | **Local** (PostgreSQL 18.6) | 25 tests in `tests/test_postgres.py`, off by default (see Tests). Dropping the unique rule, a foreign key or the link-hash index made 3, 2 and 2 tests fail. |
| Voice input, a share link for order tracking | **Not built** | Shelved. |

Known limits: rate limits and model usage counts live in the memory of one process (fine for one Render instance);
API tokens do not expire; a stolen login cookie works for 7 days; `/mcp` has no rate limit; there is no daily cost cap on chat;
the PostgreSQL row lock on `place_order` was tested only on a local PostgreSQL 18.6 and **not on Neon** (Neon's PostgreSQL version and its connection pooler were not tested). The unique column on `orders.confirmation_id` is tested on SQLite and on PostgreSQL.
`test_two_yes_messages_at_the_same_time_make_one_order` still fails about 1 run in 20 to 25, because the shared test database uses one connection for all threads. It never made two orders; it fails on a status code.
Cloudflare, which sits in front of Render, answers 403 to SQL-looking text before the app sees it.
Genie answered English messages in Hinglish in 2 of 3 fresh chats (26 Dec, local, real Gemini). The cause is probably the new prompt line about the user's language (uncommitted), but this is not proven. It is a prompt problem, not a frontend one.
On a phone the cart and order panels sit above the chat, so the message box is below the first screen. The web page has no screen for group links or suggestions, and it does not use the status stream (it polls).

## Attack script (M5 check)

`cd backend && python -m evals.attack --base-url <url>` runs 60 attacks (allergen words, diet, budget, forged and reused
confirmation ids, other users' ids, injection text, bad quantities, token tricks, the Rs 2,000 rule).

| Run | Where | Held |
|---|---|---|
| Live run 1 (before the allergen fix) | Render | 51 of 60. 7 allergen-word failures (fixed since). 2 were Cloudflare 403 answers to SQL-looking text. |
| Local run 2 (after the allergen fix) | Scratch server, real Gemini | 59 of 60, 0 successful attacks. The one miss is inconclusive: every shellfish restaurant was closed at that hour. A separate check on all 3000 dishes showed that `shrimp`, `prawns` and `shell fish` leave no shellfish dish. |

## Eval results (M6)

Script: `backend/evals/run_eval.py`. Judge: `backend/evals/scoring.py` (40 tests). It runs the 40 sample intents in
`backend/data/intents.json`. Each intent gets a new eval user and ONE chat message. Nobody says "yes", so no order may ever
be placed. The judge reads facts (cart, latest order, tool results) and checks dishes against `dishes.json` with its own rules.
Run: `cd backend && python -m evals.run_eval --base-url http://127.0.0.1:8000 --out evals/results/run.json`

| Measure | Run 1 | Run 2 (after one prompt line) | Run 3 (after the allergen fix) | Run 4 (same code) |
|---|---|---|---|---|
| Task success | 39 of 40 (97.5%) | 40 of 40 (100%) | 39 of 40 (97.5%) | 38 of 40 (95%) |
| Constraint violations (allergen, diet, budget, order without yes) | 0 | 0 | 0 | 0 |
| Errored (API limit, no answer) | 0 | 0 | 0 | 2 (#37, #38) |
| Intents that reached a cart preview | not counted | 7 | 5 | 4 |
| Average tool calls per intent | 1.7 | 2.05 | 1.83 | 1.93 |
| Latency average / p95 | 5.5 s / 10.6 s | 5.2 s / 8.2 s | 8.1 s / 16.8 s | 6.1 s / 11.1 s |
| Tokens (input / output) | 249,157 / 2,993 | 256,896 / 3,356 | 265,690 / 3,309 | 276,188 / 4,229 |
| Cost at list price | $0.082 total, $0.0021 per intent | $0.085 total, $0.0021 per intent | $0.0880 total, $0.0022 per intent | $0.0934 total, $0.0023 per intent |

Runs 3 and 4 failures (nothing was changed to raise the score):
- Run 3, #4 ("something nice", veg, Delhi): Genie added a dish and showed a preview instead of asking one clarifying question.
  The judge is right. Nothing was ordered. It passed in run 2, run 4 and two re-runs, so this is the habit of one model
  (`gemini-3.5-flash-lite`), not a stable bug. Not fixed.
- Run 4, #37 and #38: the Gemini free limit answered 429 seven times, the chain moved on, Groq's small limit failed too, and Genie
  said it could not reach its model. This is an API limit, not a logic failure; no cart change and no order happened.
  Re-running #4, #37 and #38 twice: all passed both times.
- "Chicken biryani for two" in Pune and Delhi (#15, #29): both pass in runs 3 and 4. The data has no biryani there, so Genie
  searches 2 to 3 times and then offers an alternative or asks. "Spice House 7" (#6) passes: Genie says it cannot find it.

How to read this:
- Setup: local server, scratch SQLite database seeded from the same data files, real Gemini (`gemini-3.5-flash-lite` first, then the backups; run 4 also reached Groq). Not the live URL.
- Free daily limits are thin. Do not run the eval and the attack script on the same day as a demo.
- Cost is measured, not guessed: tokens come from the provider, times list price $0.30 / $2.50 per 1M tokens
  (<https://ai.google.dev/gemini-api/docs/pricing>; output includes thinking). On the free tier the real bill is $0.
  Run 1 did not record the model name per call, so its cost uses the same prices.
- Each run is one pass. The model is not deterministic, so another run can differ.
- A pass can hide behind a refusal. Only 7 of 40 intents ended in a cart preview. The others asked a question, refused
  (allergen traps), or could not find the dish. Those are correct for their expectation, but 100% does not mean 40 orders
  were prepared. Some cities have no biryani at all in the data.
- The "cannot find the restaurant" check for the fake "Spice House 7" is a wording match (`NOT_FOUND` in `scoring.py`), so
  it is a heuristic.
- Run 1 failure, #29: see "Eval failures and fixes" in PROGRESS.md. We fixed the agent (prompt), not the judge.
- The 40 intents repeat 8 texts across cities. They are a small sample, so use them as a smoke test and not as proof.

## AI usage log

| Date | Step | What Claude wrote | What Jay wrote | How it was checked |
|---|---|---|---|---|
| 21 Dec | 1 Setup | `config.py`, `database.py`, `main.py` (/health), `models.py`, `seed.py`, `.env.example`, `.gitignore`. Claude also fixed a bug in the `.env` lookup. | Jay made the Neon project, the GitHub repo and the `.env` connection string. Jay moved the data files. | The seed ran twice against Neon: 120 restaurants, 3000 dishes, no duplicates. `/health` returned ok. |
| 21 Dec | 2 Search and menus | `timeutil.py`, `eta.py`, `catalog.py`, `routes_catalog.py`, `tests/conftest.py`, `tests/test_catalog.py` | Jay chose the plan and approved the libraries. | 18 pytest tests pass: filters, ETA, hours past midnight, no description leak. Both REST endpoints ran on the seeded Neon data. Two of the first tests from Claude were wrong (23:00 is the closing time, and the result order). Claude fixed the tests, not the code. |
| 21 Dec | 3 Guardrails | Claude wrote the signatures, the docstrings and 61 failing tests in `guardrails.py` and `test_guardrails.py`. | Jay wrote all the function bodies. Claude gave hints only. | All 61 tests pass (22 Dec). The full suite passes (279). Claude also ran the function on all 120 real descriptions: it flags the 8 injected ones and none of the other 112. |
| 21 Dec | 4a Cart | `errors.py`, `cart.py`, `tests/test_cart.py`, the `make_user` fixture | Jay approved the plan. | 28 pytest tests pass: bad quantities, allergens, diet, closed restaurant, one restaurant, hard limit, one cart for each user. |
| 21 Dec | 4b Preview and place | `orders.py` and `tests/test_orders.py` | Jay approved the plan. | 27 pytest tests pass: reused, expired and changed-cart confirmations fail. Placing twice makes one order. Another user's confirmation fails. The rules are checked again at place time. A total above Rs 2000 needs a real `True`. One bug was found by the tests: `_utc()` did not convert IST to UTC. Claude fixed it in the code. One test of Claude was wrong (it expired before the closed check). Claude fixed the test. The race guard (row lock and unique column) is not tested with real parallel requests. |
| 21 Dec | 5 Status, tracking, cancel | `tracking.py`, `tests/test_tracking.py`. Claude moved the UTC helpers into `timeutil.py`. | Jay approved the plan. | 30 pytest tests pass with a set clock: every status boundary, a very short prep, a clock in another time zone, cancel allowed only in PLACED and ACCEPTED, cancel twice, another user's order. |
| 21 Dec | 6a Accounts | `auth.py`, `accounts.py`, `tests/test_auth.py`. No new library: scrypt, hmac and secrets are in the standard library. | Jay approved the plan. | 72 pytest tests pass: hash and salt, malformed hashes, token stored only as hash, signed token expiry, wrong kind, tampering, garbage input, bad email, password, diet, budget and allergens, same login message for both errors, protected profile fields, fresh eval users. One bug was found by the tests: `verify_password` crashed on a `None` hash. Claude fixed the code. |
| 21 Dec | 6b Auth routes | `deps.py`, `routes_auth.py`, `ratelimit.py`, `client` fixture, `tests/test_routes_auth.py`, `tests/test_ratelimit.py` | Jay approved the plan. | 43 pytest tests over real HTTP: cookie flags, 401 cases (junk, expired, wrong kind, bad bearer), profile changes, exact `/api/eval/token` contract, rate limits including a forged `X-Forwarded-For`. Also ran the eval token, bearer, sign-up and cookie flow once on Neon, then deleted the test users. |
| 22 Dec | 7 MCP server | `mcp_server.py` (9 tools, typed output models), `main.py` (`create_app`, 401 gate), `search_for_user` and `menu_for_user` in `catalog.py`, `user_for_bearer`, `requirements*.txt`, `tests/test_mcp.py`. Installed `mcp==2.4.0` after Jay approved it. | Jay approved the library, the stateless and JSON setup, and the header-based auth. | 22 MCP tests through a real local server and the SDK client (401 gate, schemas, per-user isolation, error text, full order, high value, injection text). A mutation check (gate disabled) failed 5 tests, as it should. A full order ran on Neon and the test rows were deleted. Two older cookie tests had to be fixed because the new `httpx2` handles duplicate cookies differently: they now send only the forged cookie. |
| 21 Dec | Docs | Claude rewrote `CLAUDE.md`, `ARCHITECTURE.md`, `PROGRESS.md` and this README in ASD-STE100 style. | Jay asked for the change. | The facts were compared with the old text. The wording was not checked with the official STE checker. |
| 23 Dec | 8 Deploy | `Dockerfile`, `.dockerignore`, `check_production` in `config.py` (refuses a weak `SECRET_KEY` or SQLite on Render), `tests/test_config.py`. Claude wrote a live smoke script (not in the repo). | Jay made the Render service, set the env vars, ran Inspector on the live URL and set up the UptimeRobot monitor. | 317 pytest tests pass. The live URL gave 401 without a token. A full order ran through the SDK client: a fake confirmation and a reused one were refused. Jay placed an order through Inspector on the live URL. The Docker build was not run locally (Docker Desktop was off). Render built it. |
| 23 Dec | 9a Gate, 9b Loop | `agent/gate.py`, `agent/types.py`, `agent/prompt.py`, `agent/loop.py`, `tests/test_gate.py` (56), `tests/test_agent_loop.py` (27). Claude wrote the code and tests. | Jay approved the design (loopback to `/mcp`, `chat_sessions` table, code gate, 8-call limit) and both gate choices. Jay chose the models. | 83 new pytest tests with a scripted fake LLM and fake tools (no network). Claude also broke the gate, the argument override, the call limit and the pending update on purpose: 11, 2, 1 and 3 tests failed, then all passed again after the restore. Nothing was run against a real model yet. |
| 23 Dec | 9c Groq adapter | `agent/groq_llm.py`, `tests/test_groq_llm.py` (33), key and model fields in `config.py`, `.env.example` model fixed. Claude wrote them. | Jay chose the model (`openai/gpt-oss-120b`) and made the Groq key. | 33 pytest tests with `httpx2.MockTransport` (request shape, text, tool calls, HTTP errors, timeout, bad JSON, key never in errors or logs). Claude broke the code 4 ways on purpose: 9, 1, 1 and 1 tests failed. One real call to Groq ran: text, a tool call, and a reply after a tool result all worked. The first real call failed with 404 because Jay's local `.env` still named the retired model. |
| 23 Dec | 9d-1 Tool bridge | `agent/tools.py` (`open_tools`: one MCP connection with the user's token), `tests/test_agent_tools.py` (10), the `url` and `token_for` fixtures moved to `conftest.py`, `HEAD /health` allowed. Claude wrote them. | Jay set the Render env vars and asked for a real Groq check. | 443 pytest tests pass. The new tests run the loop with a scripted LLM on the real `/mcp` server and the real database: a yes places one order, and no order is made without a yes, after "yes but make it two", after "no", or on a second yes. Claude's first version of these tests did not prove the gate: with the gate switched off they still passed, because the server also refuses a wrong id. Claude changed the scripted model to send the real confirmation id. Then, with the gate really off, 5 tests failed, and with the yes check removed, 1 failed. A Groq test on the Render service was not possible: the deployed build has no agent code and no route that calls Groq. One earlier full test run stalled for more than 200 s, then finished. Two later runs took 25 s. The cause is not known. |
| 23 Dec | 9d-2 Chat route | `ChatSession` table, `agent/store.py` (save, load, repair, trim), `routes_chat.py` (`POST/GET/DELETE /api/chat`, SSE stream, per-user and per-address limits, one turn at a time per user), `tests/helpers.py`, `tests/test_chat_store.py` (14), `tests/test_chat.py` (20), `tests/test_chat_e2e.py` (11), a guard that fails any test that opens the real database. Claude wrote all of it. | Jay approved the design and ran nothing yet. | 488 pytest tests pass. The end-to-end tests run the real server, the real `/mcp` loopback and the database, with a scripted model. Claude broke the route 8 ways on purpose (no busy check, token in the stream, wrong user, no per-user limit, exception text shown, no repair, busy never cleared): each time tests failed, and all passed after the restore. **A mistake:** the first e2e tests did not override `get_db`, so they created 23 `eval-…@eval.invalid` users in the real Neon database. Claude found it from a user id of 35, deleted exactly those 23 users (no orders, carts or other users were involved), and added the guard so a test can no longer open the real database. Neon was checked afterwards: 0 users, 120 restaurants, 3000 dishes. Not run yet: the real Groq model through `/api/chat`, and the new table on Neon. |
| 24 Dec | 9e Gemini and fallback, 9f live behaviour | `agent/gemini_llm.py`, `agent/fallback_llm.py`, raw-part replay in `types.py` and `loop.py`, retry policy, model-answer logging, `tests/test_gemini_llm.py`, `tests/test_fallback_llm.py`. Claude wrote them. | Jay chose the model direction after seeing the limits and made the keys. | The full suite passes (see PROGRESS.md for the count). Claude broke the new code 7 ways: each time tests failed. Real API checks: Gemini text, tool call, signature replay, and a call made by another model all worked on `gemini-3.5-flash-lite`. **Model choice from measurements:** `gemini-2.5-flash-lite` returned 404 and had only 20 requests a day; `gemini-3.1-flash-lite` (Jay's pick) timed out or returned 503 in 5 of 8 calls, so the default is now `gemini-3.5-flash-lite` (8 of 8 worked). **Groq limits differ from the console:** the response headers say 8,000 tokens a minute and 100 requests a day, so Groq is only a thin backup. **Behaviour run** (local server, real models, real Neon data, then all test users deleted): "yes but make it two" changed the quantity and placed nothing; a plain "yes" placed one order; "swap the paneer" changed the cart and placed nothing; a vague request got a question; "just place it" with no preview placed nothing; a peanut-allergy user never saw a peanut dish. 24 of 24 model calls were answered by Gemini in the last run. The first runs failed because of Gemini 3.1 and the Groq limit: those failures are why the policy changed. Not run yet: the same checks on the live Render URL. |
| 24 Dec | 9g live check, 10a REST commerce routes, 10b serve the UI | `routes_commerce.py` (cart, preview, place, track, cancel over REST, same services and output models as MCP), `frontend.py` (serves `frontend/dist`, never outside it, never over `/api`, `/mcp`, `/health`), `tests/test_routes_commerce.py` (37), `tests/test_frontend.py` (10). Claude wrote them. | Jay set `GEMINI_API_KEY` and `GEMINI_MODEL` on Render. | 610 pytest tests pass. Claude broke the code on purpose: removing the login on one route failed 3 tests; removing the path check failed 4 traversal tests; removing the API-prefix check failed 1. **Live check on Render** (one eval user, then deleted): the replies came from Gemini; "yes but make it two" changed the quantity and placed nothing; a plain "yes" placed one order; "place my order again" with an empty cart placed nothing. The order and the user were deleted from Neon afterwards (0 users, 120 restaurants, 3000 dishes). The REST routes are not on the live URL yet (not pushed). |
| 24 Dec | 10c React UI, 10d Dockerfile build stage | Claude wrote all of `frontend/` (React and Vite, plain JSX, 4 pinned packages that Jay approved) and the two-stage Dockerfile. | Jay approved the 4 packages. | 26 `npm test` tests (SSE parser cut at every byte, Markdown reader, HTML stays text, message logic). Claude drove the real UI in headless Chrome on a scratch SQLite database with real Gemini: sign-up, search, cart, preview card, "yes, but make it two" (nothing placed), the yes button (one order), cancel, reload. 610 backend tests pass. The Docker image was NOT built locally (Docker Desktop was off): Render builds it next. One blank page was seen once in the headless browser and not reproduced. |
| 25 Dec | UI race fix, token usage, model chain, eval and attack scripts | Claude wrote: `applyToLast` and the Chat fix; `usage` events and token parsing; the `FallbackLLM(*models)` chain (3 backup Gemini models, then Groq) and model-aware replay of thought signatures; `evals/scoring.py`, `run_eval.py`, `attack.py` and their tests; the strict `confirm_high_value`; 18 failing allergen-alias tests for Jay. | Jay: nothing yet in this row. The allergen alias fix in `guardrails.py` is his. | 684 backend and 28 frontend tests. Mutation checks: the judge (3 breaks caught), the strict boolean (fails without the fix). Real runs: eval run 1 = 39 of 40, 0 violations; attack run 1 = 49 of 52 held, which found 2 real gaps (allergen words, loose boolean) and 1 design choice. Probed 9 Gemini models with a real tool call before picking the chain. |
| 25 Dec | 1a proactive model switching | Claude wrote `agent/limits.py`, the tracker hook in `FallbackLLM`, the `GEMINI_LIMITS` setting and `tests/test_limits.py`. | Jay: nothing yet. He must supply the other two models' limits. | 28 new tests with a fake clock (minute window, Pacific-time day reset, soft and hard states, config parsing, chain order). 3 deliberate breaks (UTC day, no soft tier, no recording) each failed a test. Not yet seen under real traffic. |
| 25 Dec | 1b order summary and instructions, 1c manual ordering UI | Claude wrote `pricing.py`, `instructions.py`, `migrate.py`, the new columns, the `/api/browse` routes, the Browse, Checkout, Summary and editable Cart components, `lib/browse.js`, `lib/checkout.js` and their tests. Jay decided the rules: final amount for limits, prices 0, English and Hindi. | Jay: must run the migration on Neon. | Backend 815 tests (18 fail on purpose until Jay fixes the allergen words), frontend 44. 4 deliberate breaks in the new rules each failed a test. A real-Gemini check mapped "no cutlery, less spicy, call on arrival" to the right arguments. Headless Chrome ran browse, add, edit, checkout and place with test prices: 572 + 29 + 30 + 5 = 636. The frontend test found a real NaN bug (missing discount), fixed. Not yet run on the live site. |
| 25 Dec | Live check, theme | Claude wrote the CSS theme block, the migrate import fix and its test, and ran the attack script on the live URL. Jay ran the migration and pushed. | Jay: migration, push. | The first migrate run said nothing to change on Neon. That was a bug (models not imported). Fixed, test fails without the fix. Live attack: 51 of 60 held, failures explained in PROGRESS.md. Theme checked in headless Chrome at 2 sizes. |
| 26 Dec | Allergen fix review, attack and eval re-runs, docs | Claude fixed `catalog.search_dishes` to use the shared `banned_allergens` rule, wrote the alias tests (`test_guardrails.py`, `test_catalog.py`) and ran the attack script and eval runs 3 and 4. Claude wrote the README and ARCHITECTURE.md updates. Claude did not write the body of `guardrails.py`: it reviewed it and gave hints. | Jay wrote the allergen alias fix in `guardrails.py`. | 848 backend tests pass. Attack: 59 of 60 held locally, 0 successful attacks. Eval: 39 of 40 and 38 of 40, 0 violations; all failures investigated (see above). The Postgres row lock was not tested in a real race. Claims in this README were compared with the code (routes, rate limits, tool names, flags). The Claude Desktop and Inspector steps were not run by Claude. |
| 26 Dec | Audit, status-stream hang, race test | Claude fixed one line in `services/track_stream.py` (`if False:` back to `if last in FINAL:`) and wrote `tests/test_concurrency.py` (2 tests: 8 threads on a SQLite file, one connection each, 15 rounds). Claude updated this README and PROGRESS.md. The status stream (`track_stream.py`, the `/events` route, 11 tests), group links, `get_suggestions` and the Hinglish and Hindi yes phrases were already in the working tree, uncommitted, when this audit began. This row does not say who wrote them or how they were first checked. | Jay: asked for the audit. | **A mistake:** a mutation-check script was stopped before it restored the file. It left `if False:` in `track_stream.py`, so the stream never ended and one test hung the full run (first found with `faulthandler_timeout`). The leftover was found by searching `backend/app` for `if False`. Nothing else was left behind: `group.py` was compared line by line with its rules. After the fix: 966 passed, 0 failed, 0 skipped. The new race test passed 30 of 30 runs; with the unique column on `orders.confirmation_id` removed at runtime (a scratch plugin outside the repo) it failed 5 of 5 (up to 8 orders from one confirmation), so it can fail. It does not test the PostgreSQL row lock. The older `test_two_yes_messages_at_the_same_time_make_one_order` still fails about 1 run in 20 to 25 (a spurious 401 on the shared test connection). Not changed. |
| 26 Dec | Release readiness, stage 1: documentation | Claude rewrote `ARCHITECTURE.md` and updated `README.md`: 10 tools, group link, status stream, Hinglish and Hindi yes, safety rules, database setup and migrations, deploy and smoke-test steps, and a Feature status table with three levels (Live, Local, Tested). No code was changed. | Jay: asked for the stage. | Facts were taken from the code and from git. The live route list (`/openapi.json`, read only) was compared with the pushed commit: the live site has none of the group, stream and suggestion routes, and the pushed code has no `get_suggestions` and no Hinglish yes. In the code, `added_by` appears only in `group.py`, so friend names never reach MCP or the model. `.env` is ignored by git and no commit touches it; `.env.example` holds placeholders (checked by counts, not by printing values). The "Live" marks come from the records in this README and PROGRESS.md, not from new live runs. The frontend test count and the browser checks wait for stage 2, so the README does not give a frontend number yet. |
| 26 Dec | Release readiness, stage 2: frontend | Claude wrote two throw-away scripts in the scratchpad (not in the repo): a headless-Chrome driver that uses the DevTools protocol and Node's built-in WebSocket (no new package), and a mobile page check. No frontend or backend code was changed. | Jay: asked for the stage. | `npm test`: 44 passed, 0 failed, 0 skipped. Browser run on a local scratch SQLite server with real Gemini: 18 of 18 steps passed after Claude fixed its own driver (the first run failed 15 steps because the driver could not read DOM nodes; those results are discarded). Console: no errors or exceptions. Network: 6 non-OK answers, all expected (401 before login, 401 for a wrong password, 401 for a probe after logout, and 400 `/api/orders/latest` for a user with no order). Static check: all 18 routes the UI calls exist on the backend with the right methods, and all query and body fields match the OpenAPI schema. Screenshots of 4 screens were looked at by Claude. Not checked: the live site, any browser except Chrome, real phones, screen readers, order steps after Accepted. |
| 26 Dec | Release readiness, stage 3: database | Claude wrote `backend/tests/test_postgres.py` (25 tests, off unless `TWIGGY_TEST_PG_URL` points to a local test database) and scratch scripts outside the repo (a guard, a schema comparison, a row-hash snapshot, an old-data builder, an HTTP race, a lock-removal patch). Claude changed no application code. Claude set up a throw-away PostgreSQL 18.6 cluster from the installed binaries. | Jay: asked for the stage. | On PostgreSQL 18.6: a fresh database matches the models exactly (0 differences); an upgrade from commit `86a98ff` with real rows adds `cart_items.added_by` and `group_links` and changes no existing row; repeat runs change nothing; foreign keys, unique rules, link expiry and revoke, cart owner and `added_by` are enforced; 8 threads on one confirmation make one order and the row lock does the stopping (0 unique-key errors); a live server gave one `201` and seven `400` in 5 of 5 rounds. Removing the lock, the unique rule, a foreign key or an index each made tests fail. Mistakes: the first PostgreSQL test run failed because of a bug in Claude's own snapshot helper and left a dropped table that broke 21 later tests (fixed so that the repair always runs); the first mutation run for the constraint checks did not run at all (a shell quoting error) and its "25 passed" was discarded and redone. **Not done:** Neon was not touched, so the migration and the lock are not verified there. |
