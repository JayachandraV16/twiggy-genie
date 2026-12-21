# Twiggy Genie

India AI Open, Round 2 entry. Setup, test logins, eval results and feature status will be filled in as steps finish.

## AI usage log

| Date | Step | What Claude wrote | What Jay wrote | How it was checked |
|---|---|---|---|---|
| 21 Dec | 1 Setup | `config.py`, `database.py`, `main.py` (/health), `models.py`, `seed.py`, `.env.example`, `.gitignore`; fixed `.env` lookup bug | Created the Neon project, GitHub repo and `.env` connection string; moved the data files | Ran the seed twice against Neon (120 restaurants, 3000 dishes, no duplicates); `/health` returned ok |
| 21 Dec | 2 Search and menus | `timeutil.py`, `eta.py`, `catalog.py`, `routes_catalog.py`, `tests/conftest.py`, `tests/test_catalog.py` | Chose the plan and approved the libraries | 18 pytest tests pass (filters, ETA, hours past midnight, no description leak); called both REST endpoints on the seeded Neon data. Two of my first tests were wrong (23:00 is closing time; result order), fixed in the tests, not the code |
