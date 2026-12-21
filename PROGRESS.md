# Progress

**Current step: 3 (Jay: 1 injection test left) and 4a done, 4b next**

A step is done only when its check passes.

## Mon 21
- [x] 1. Setup (done Mon 21: 120 restaurants, 3000 dishes in Neon, /health ok; not yet pushed). Public GitHub repo, Neon database, `.env`, seed, run the server.
      The config, database, model and seed code exists: walk me through it.
      Check: 120 restaurants, 3000 dishes, `/health` answers.
- [x] 2. Search and menus with filters and ETA (done Mon 21: 18 tests pass; REST /api/search and /api/restaurants/{id}/menu).
      Check: tests for filters, ETA and opening hours past midnight.

## Tue 22
- [ ] 3. `guardrails.py` (I write the bodies). Check: its tests pass.
- [ ] 4. Cart (add, update, view), preview, place.
      4a done Mon 21 (cart.py, 28 tests). 4b (preview, place, confirmations) not started.
      Check: reused, expired and changed-cart confirmations fail; placing twice
      makes one order; bad quantities are refused.
- [ ] 5. Order status, tracking, cancel. Check: tests with a set clock.

## Wed 23
- [ ] 6. Sign-up, login, profile, `/api/eval/token`.
- [ ] 7. MCP server, 8 required tools plus `update_cart_item`.
      Check: MCP Inspector places an order locally.
- [ ] 8. Deploy, with an uptime ping on `/health`.
      Check: Inspector places an order on the live URL.
      **Checkpoint: if this fails at the end of the 23rd, do nothing else first.**

## Thu 24
- [ ] 9. Genie agent loop, clarifying question, "yes" gate.
      Check: "make it two" and "swap the paneer" work.

## Fri 25
- [ ] 10. UI: login, profile, chat with tool trace, live cart, confirm, order
      status, streaming. Add it to the Dockerfile and redeploy.

## Sat 26
- [ ] 11. Eval script, 25+ intents. Results in README.
- [ ] 12. Attack script against the live URL. Only if everything mandatory works:
      "Try to break it" page, "Connect your assistant" page, voice.

## Sun 27
- [ ] 13. README, ARCHITECTURE.md, secret check of the git history, incognito
      test, 20-minute mock walkthrough. Submit by 7 PM.

Cut first if behind: voice, preference memory, live push tracking, styling.

## Owed explanations
- Step 1 questions (health vs DB, pool_pre_ping, SQLite default, psycopg prefix): not yet answered.
- Step 2 questions (midnight hours logic, why descriptions are never returned, why `now` is a parameter): not yet asked.

## Eval failures and fixes
(input, what went wrong, why, the fix, result on rerun)

## Organiser answers
