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
python -m app.seed                          # loads 120 restaurants and 3000 dishes (safe to run twice)
python -m app.migrate                       # only needed on an old database: adds missing columns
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

## Tests

```
cd backend
..\.venv\Scripts\python -m pytest -q        # 848 tests at the last full run
cd ..\frontend
npm test                                    # 44 tests
```

Backend tests use in-memory SQLite and fake models. They never open the real database (a guard fails any test that tries).
Each guardrail has a test that tries to break it.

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

Tools (9): `search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item` (extra: remove a dish or lower a quantity),
`view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. Arguments and rules: ARCHITECTURE.md.
Typical flow: search, add to cart, `preview_order` (returns a `confirmation_id`), show it to the human, then `place_order`.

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
| `GET`, `POST`, `DELETE /api/chat` | Genie: history, streaming message, reset |
| `GET /health` | Liveness (never touches the database) |

## Feature status

| Feature | Status |
|---|---|
| M1 sign-up, login, profile, one cart and order list per user | Done, on the live link |
| M2 search (cuisine, veg, price, rating, ETA), menus, cart, order lifecycle by calculation, closed restaurants refused | Done |
| M3 MCP server: typed input and output, per-user auth, `place_order` needs a valid confirmation | Done |
| M4 multi-turn Genie, one clarifying question, preview and "yes" before any order | Done (intent 4 sometimes previews instead of asking: see eval notes) |
| M5 guardrails in code: allergens (with aliases such as peanuts, milk, shrimp, nuts), diet, Rs 2,000 second confirmation, injection text never reaches a model | Done |
| M6 eval script (40 intents) and results below | Done |
| Order summary and per-order instructions (cutlery, kitchen note, rider note, stricter diet) | Done. Prices are 0 until the settings are set. |
| Manual ordering UI (Browse, cart editing, checkout) | Done |
| Model switching (Gemini chain, then Groq) with usage limits | Done. Counts are in memory. |
| Attack script (`backend/evals/attack.py`, 60 checks) | Done. Local: 59 of 60 held, 0 successful attacks. See below. |
| Hindi and voice input | Not built (shelved). `is_clear_yes` accepts only Latin letters. |
| Share tracking link | Not built (shelved) |

Known limits: rate limits and model usage counts live in the memory of one process (fine for one Render instance);
API tokens do not expire; a stolen login cookie works for 7 days; `/mcp` has no rate limit; there is no daily cost cap on chat;
the Postgres row lock on `place_order` has not been tested in a real race (the unique column on `orders.confirmation_id` has).
Cloudflare, which sits in front of Render, answers 403 to SQL-looking text before the app sees it.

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
