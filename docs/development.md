# Development guide

How to run and change the code as it exists today. For what the system should do see [spec.md](spec.md); for what is built and what comes next see [roadmap.md](roadmap.md).

## What exists today

All 13 roadmap phases are done: every screen in the spec's UI table is built, and `docker compose up` runs the whole system. Phases 1 to 8 complete the backend: the scaffold, the full database schema, the seed from the CSVs, sign-in with tenant-scoped requests, flagging, the catalog read API, the affected-toys and summary API, and the isolation audit over all of it.

| Area | State |
|---|---|
| PostgreSQL 16 in docker compose, two roles, dev and test databases | done |
| FastAPI app with `GET /api/v1/health` | done |
| All nine tables, constraints, Row-Level Security, app-role grants (migration `0002`) | done |
| Database-level tests for isolation and constraints (AC6, AC7, AC8) | done |
| Seed command that loads the CSVs in `toy_data/` (`python -m app.seed`), with tests for AC9 to AC12 | done. The `migrate` container runs it on every `docker compose up`; by hand in local development. |
| Sign-in (`/auth/finishers`, `/auth/login`, `/me`), JWTs, the tenant-scoped request dependency, the shared error shape and list machinery | done |
| Flag and unflag a supplier or factory, flag history (`/suppliers/{id}/flag`, `/unflag`, the same under `/factories`, `GET /flags`) | done |
| Catalog read API: toys, parts and suppliers as lists and in detail, with what an active flag affects (`affected`, `flagged`, `has_clean_alternate`, `active_flag`) | done |
| `/affected-toys` with trace paths, alternate sources and totals; `/summary` | done |
| The isolation audit across every route (`tests/test_isolation.py`: AC1, AC2, AC3, AC5 and the session rule) | done |
| Frontend (`frontend/`): login, app shell, shared table components, typed API client | done (phase 9). See [frontend.md](frontend.md). |
| Frontend Toys and Toy detail screens | done (phase 10) |
| Frontend Suppliers and Supplier detail screens, and the flag and unflag dialog | done (phase 11) |
| Frontend Affected toys, Flag history and Dashboard screens | done (phase 12) |
| End-to-end tests (`e2e/`): Playwright against the compose stack, AC24 to AC26 | done (phase 13) |
| Backend and frontend containers, one-command `docker compose up` for the whole app | done (phase 13). See "The whole stack". |

## Layout

```
backend/
  app/
    config.py        Settings, from environment variables only
    db.py            The API's engine (app role) and the declarative Base
    models.py        The nine tables
    seed.py          The seed command: reads toy_data/, writes every finisher's copy
    security.py      Access tokens: issue and verify (HS256, 8 hours)
    main.py          FastAPI app factory; everything is mounted under /api/v1
    api/
      deps.py        Context: the one way an endpoint gets a database session
      errors.py      The {"detail": "..."} error shape, handlers and helpers
      listing.py     limit / offset / q parameters and the list envelope
      auth.py        /auth/finishers, /auth/login, /me
      flags.py       Flag and unflag for suppliers and factories, /flags; the shared Flag shape
      trace.py       source_hits(): which part sources an active flag hits. The one place that rule lives
      catalog.py     /toys, /parts, /suppliers, as lists and in detail
      affected.py    /affected-toys with its trace paths, /summary
      health.py      /health
  alembic/
    env.py           Always connects as the owner role
    versions/        0001 (empty baseline), 0002 (schema, RLS, grants)
  tests/
    conftest.py      Harness and fixtures
    tenants.py       Handles on the seeded data, expected row counts, the flags fixture's rows
  Dockerfile         One image for the `migrate` and `api` containers
frontend/            The React app; its own layout is in frontend.md
  Dockerfile         Builds the app and serves it with nginx
  nginx.conf         Serves the built files and forwards /api to the `api` container
e2e/
  playwright.config.ts
  tests/
    app.ts           Sign in, navigate, flag and reset, shared by the specs
    journey.spec.ts  AC24 and AC25
    stack.spec.ts    AC26
db/init/             Creates roles and databases on first start of an empty volume
docker-compose.yml   The four services: db, migrate, api, web
toy_data/            The six source CSVs, read-only
docs/                These documents
```

## Prerequisites

- Docker with the compose plugin.
- [uv](https://docs.astral.sh/uv/). It installs Python 3.13 (pinned in `backend/.python-version`) and the dependencies on first use.
- Node.js 20.19 or newer, with npm, for the frontend and the end-to-end tests.

Running the app needs only Docker; uv and Node.js are for working on the code and running the tests.

## The whole stack

```sh
docker compose up --build      # http://localhost:8080
```

| Service | What it does |
|---|---|
| `db` | PostgreSQL 16. On an empty volume it creates the two roles and both databases. Published on `DB_PORT`. |
| `migrate` | Runs `alembic upgrade head`, then `python -m app.seed`, as the owner role, and exits. It runs on every start and both steps are safe to repeat. It is the only container given the owner role's password. `toy_data/` is mounted into it read-only. |
| `api` | The FastAPI app, connected as `fairtoy_app`. Starts only after `migrate` has exited with success. Not published on the host. |
| `web` | nginx with the built SPA. It forwards `/api` to `api`, so the browser uses one origin, as with the dev server. Published on `WEB_PORT` (default 8080). Starts once `api` answers `/health`. |

The API is reached through `web`: `http://localhost:8080/api/v1/health`, `http://localhost:8080/api/v1/docs`.

After changing code, `docker compose up --build` rebuilds what changed. `docker compose down` keeps the data; `docker compose down -v` deletes it, and the next start migrates and seeds again.

The stack and local development share the `db` service and its dev database, so they can run side by side: `uvicorn` on port 8000 and the Vite dev server on 5173 do not collide with `web` on 8080.

## First run for development

From the repository root:

```sh
docker compose up -d db        # PostgreSQL, roles, both databases
cd backend
uv run alembic upgrade head    # create the tables in the dev database
uv run python -m app.seed      # load toy_data/ into the dev database
uv run pytest                  # migrates and uses the test database
uv run uvicorn app.main:app --reload
```

Then `http://localhost:8000/api/v1/health` returns `{"status": "ok"}` and `http://localhost:8000/api/v1/docs` shows the OpenAPI page.

To call the API by hand, sign in as a finisher and send the token back:

```sh
curl -s localhost:8000/api/v1/auth/finishers                     # pick an id
curl -s localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
     -d '{"finisher_id": "<finisher uuid>"}'                      # copy access_token
curl -s localhost:8000/api/v1/me -H 'Authorization: Bearer <access_token>'
```

On the OpenAPI page, the Authorize button takes the same token.

To try flagging by hand, take a supplier id from the list and see what the flag affects:

```sh
curl -s 'localhost:8000/api/v1/suppliers?q=SUP-001' -H 'Authorization: Bearer <access_token>'
curl -s -X POST localhost:8000/api/v1/suppliers/<supplier uuid>/flag \
     -H 'Authorization: Bearer <access_token>' -H 'Content-Type: application/json' \
     -d '{"reason": "audit finding"}'
curl -s localhost:8000/api/v1/flags -H 'Authorization: Bearer <access_token>'
curl -s 'localhost:8000/api/v1/toys?affected=true' -H 'Authorization: Bearer <access_token>'
```

### Frontend

With the API running on port 8000, in a second terminal:

```sh
cd frontend
npm install
npm run dev                    # http://localhost:5173
```

Pick a finisher and continue. The dev server forwards `/api` to the backend, so the browser only ever talks to port 5173 and the backend needs no CORS settings. If the API runs elsewhere, say where: `API_PROXY_TARGET=http://localhost:8010 npm run dev`.

### If port 5432 is already in use

Another PostgreSQL on host port 5432 makes compose fail to bind, or worse, leaves the backend talking to the wrong server, which shows up as `password authentication failed for user "fairtoy_owner"`. Use another host port, with the same value on both sides:

```sh
DB_PORT=5433 docker compose up -d db
cd backend
DB_PORT=5433 uv run pytest
```

To make it stick, copy `.env.example` to `.env`, set `DB_PORT` there, and run backend commands as `uv run --env-file ../.env <command>`. Compose reads `.env` by itself; the backend reads real environment variables only.

## Commands

All from `backend/`.

| Task | Command |
|---|---|
| Run the tests | `uv run pytest` |
| Run one file or test | `uv run pytest tests/test_rls.py -k ac6` |
| Lint | `uv run ruff check` |
| Check formatting | `uv run ruff format --check` |
| Format | `uv run ruff format` |
| Run the API | `uv run uvicorn app.main:app --reload` |
| Migrate the dev database | `uv run alembic upgrade head` |
| Seed the dev database | `uv run python -m app.seed` |
| Undo every migration (drops the seeded data too) | `uv run alembic downgrade base` |
| Show the current revision | `uv run alembic current` |
| Check models against the database | `uv run alembic check` |

A change is ready when `pytest`, `ruff check` and `ruff format --check` all pass.

From `frontend/`:

| Task | Command |
|---|---|
| Run the dev server | `npm run dev` |
| Run the tests | `npm test` |
| Run the tests on every change | `npm run test:watch` |
| Run one file | `npx vitest run src/components/DataTable.test.tsx` |
| Lint | `npm run lint` |
| Type-check | `npm run typecheck` |
| Production build into `dist/` | `npm run build` |
| Regenerate the API types after a backend change | `npm run gen:api` |

From `e2e/`, with the whole stack running (`docker compose up -d --build --wait` from the repository root):

| Task | Command |
|---|---|
| Install, once | `npm install && npx playwright install chromium` |
| Run the tests | `npm test` |
| Run them in a visible browser | `npm run test:headed` |
| Open the report of the last run | `npm run report` |
| Type-check | `npm run typecheck` |

The three suites, one command each: `uv run pytest` in `backend/`, `npm test` in `frontend/`, `npm test` in `e2e/`.

A frontend change is ready when `npm run lint`, `npm run typecheck` and `npm test` all pass. After changing an endpoint or a response model in the backend, run `npm run gen:api` and commit `src/api/schema.d.ts` in the same change; the frontend type-check then shows every screen the change breaks.

TypeScript is held at 5.9 because `openapi-typescript` 7 does not accept a newer one.

## Configuration

Every setting has a default that matches `docker-compose.yml`, so nothing needs to be set for a standard local run. `.env.example` lists them all.

| Variable | Default | Used by |
|---|---|---|
| `DB_HOST` | `localhost` | backend |
| `DB_PORT` | `5432` | compose (host port) and backend. Inside the stack the containers always use `db:5432`. |
| `WEB_PORT` | `8080` | compose only: host port of the web app |
| `E2E_BASE_URL` | `http://localhost:8080` | the end-to-end tests: where the stack answers. Set it when `WEB_PORT` is not 8080. |
| `DB_NAME` | `fairtoy` | compose and backend. Tests override it with `TEST_DB_NAME`. |
| `TEST_DB_NAME` | `fairtoy_test` | compose and the test harness |
| `POSTGRES_PASSWORD` | `postgres` | compose only: the cluster superuser, used by the init script |
| `OWNER_DB_USER`, `OWNER_DB_PASSWORD` | `fairtoy_owner` | Alembic, the seed, tests |
| `APP_DB_USER`, `APP_DB_PASSWORD` | `fairtoy_app` | the API |
| `SEED_DATA_DIR` | `toy_data/` at the repository root | the seed: directory holding the six CSVs |
| `API_PROXY_TARGET` | `http://localhost:8000` | the frontend dev server only: where it forwards `/api`. Not read by the built app. |
| `JWT_SECRET` | a fixed development value | the API, and compose, which passes it to the `api` container: signs and verifies access tokens. Anyone who knows it can sign in as any user, so set a long random value (`openssl rand -hex 32`) anywhere but a local machine. Changing it invalidates every token already issued. |

## Database

### Roles

| Role | Used for | Privileges |
|---|---|---|
| `fairtoy_owner` | Migrations, the seed, test setup | Owns both databases and every table. Still under Row-Level Security, because the tenant tables use `FORCE ROW LEVEL SECURITY`. |
| `fairtoy_app` | The API | Not superuser, no `BYPASSRLS`, owns nothing. `SELECT` on all tables, `INSERT` on `flags`, `UPDATE` on the three `cleared_*` columns of `flags`. Nothing else. |

The roles and databases are created by `db/init/01-roles-and-databases.sh`, which PostgreSQL runs only when the data volume is empty. After editing that script, recreate the volume with `docker compose down -v` (this deletes the dev data).

### Looking at tenant data by hand

The seven tenant tables (`suppliers`, `factories`, `parts`, `part_sources`, `toys`, `bom_lines`, `flags`) return no rows until the session names a finisher, for both roles:

```sh
docker compose exec db psql -U fairtoy_owner fairtoy
```

```sql
SELECT id, code FROM finishers;                      -- not under RLS
BEGIN;
SELECT set_config('app.finisher_id', '<finisher uuid>', true);
SELECT count(*) FROM toys;                           -- that finisher's rows only
COMMIT;
```

The third argument `true` makes the setting last for the transaction only. Application and seed code must always use it that way, so a pooled connection cannot carry one finisher's identity into the next request. The rules themselves are in [spec.md](spec.md), "Tenant isolation".

### Seeding

`uv run python -m app.seed` loads the six CSVs into the database named by `DB_NAME`, as the owner role, in one transaction. The rules for what each finisher receives are in [spec.md](spec.md), "Seed".

- It prints the rows written per finisher. When `finishers` already has rows it prints `Already seeded` and changes nothing, so it is safe to run again.
- To seed again from scratch: `uv run alembic downgrade base`, `uv run alembic upgrade head`, then the seed.
- A missing file, a missing column or a reference to an unknown id stops it with `Seed failed, nothing was written: ...`.
- The tables must exist first (`alembic upgrade head`).

### Changing the schema

1. Change `app/models.py`.
2. Add a new revision in `alembic/versions/`, numbered after the last one (`0003_...`), with both `upgrade` and `downgrade`. Do not edit a revision that has been applied anywhere else.
3. Name every constraint explicitly with `op.f(...)`, following the convention in `app/db.py`: `uq_<table>_<columns>`, `fk_<table>_<columns>_<target>`, `ck_<table>_<name>`, `ix_<table>_<columns>`. Tests and error handling match on these names.
4. A new tenant table also needs, in the migration: `finisher_id`, `UNIQUE (finisher_id, id)`, composite foreign keys to its parents, `ENABLE` and `FORCE ROW LEVEL SECURITY`, the `tenant_isolation` policy, and a `GRANT SELECT` to the app role. Add it to `TENANT_TABLES` in `app/models.py`; the RLS tests then cover it once the seed (or the `two_tenants` fixture) gives it rows and `ROWS_PER_TENANT` in `tests/tenants.py` has its count.
5. Row-Level Security, grants and check constraints are not compared by `alembic check`. Keep the model and the migration in step by hand and cover them with a test.
6. Update the Data Model table in [spec.md](spec.md) in the same change.

## Adding an endpoint

The rules an endpoint must follow are in [spec.md](spec.md), "API Contract" and "Tenant isolation". The code that implements them is shared; use it instead of writing it again.

- **Session.** Declare `ctx: Context` (`app/api/deps.py`). It verifies the token and gives `ctx.session`, `ctx.user` and `ctx.finisher`. The session is inside one transaction already scoped to the finisher, so queries need no `finisher_id` filter: Row-Level Security applies it. Never import `engine` in an endpoint.
- **Transaction.** It commits when the endpoint returns and rolls back when it raises. Do not call `commit` or `rollback`. To survive an expected database error (a unique-index conflict, say), run that statement inside `async with ctx.session.begin_nested():`.
- **Return value.** Build the response models inside the endpoint. The session is closed before FastAPI serializes the result, so do not return ORM objects.
- **Flags in a response.** Read them with `flag_select()` and shape them with `FlagOut.from_row(row)` from `app/api/flags.py`, so every endpoint returns the same Flag.
- **What a flag affects.** Build on `source_hits()` from `app/api/trace.py`, as a subquery. It is the only place that says which part sources a supplier flag or a factory flag hits; do not write that join again.
- **No query per row.** A list runs a fixed number of statements whatever the page size: compute counts as correlated subqueries of the page query, and read related rows (flags, sources) once for the whole page. `app/api/catalog.py` shows both, `_paths()` in `app/api/affected.py` shows the second for nested rows, and `count_statements()` in `tests/test_catalog.py` asserts it.
- **Errors.** Raise `not_found("Supplier")` from `app/api/errors.py` for an id that matches no row. Another finisher's id matches no row either, and must get that same error with no branch of its own. Add `responses=UNAUTHENTICATED | NOT_FOUND | INVALID` (whichever apply) to the route so the OpenAPI document is right.
- **Lists.** Take `params: ListQuery`, filter with `search(stmt, params.q, Model.code, Model.name)`, run with `fetch_page(ctx.session, stmt, params, Model.code)` and return `params.page(items, total)` as a `Page[Item]`. The docstring of `app/api/listing.py` has a complete example.
- **Router.** Create an `APIRouter` in `app/api/<name>.py` and include it in `create_app` (`app/main.py`).
- **Isolation audit.** Add the route to `ROUTES` in `tests/test_isolation.py`, or the run fails. The entry says whether the route is public, which seeded row fills its `{id}`, which list it is and what body it takes; the audit then runs AC1, AC2, AC3 and AC5 against it. A new list also needs a branch in `_expected_ids` there (the ids it must return, worked out without the endpoint's own query), a query parameter that takes an id needs an entry in `ID_FILTERS`, and a new kind of `{id}` needs codes in `FOREIGN_CODES`. The same file fails if a module other than `app/api/deps.py` opens a session, or if `engine` or `PublicConnection` is imported anywhere new.

## Tests

Tests run against real PostgreSQL, in `fairtoy_test`, never the dev database. There is no SQLite and no mocked database. The harness refuses to start if the database name does not end in `_test`.

At the start of every run the harness waits up to 30 seconds for the database, then migrates the test database to head, down to base, and to head again. That proves the downgrade path on every run, and it is done before any data exists because a downgrade drops every table. It then runs the real seed from `toy_data/` once; every test shares that data. The data is left in `fairtoy_test` after the run so it can be inspected, and the next run starts by dropping it.

| Fixture | Gives you |
|---|---|
| `client` | HTTP client against the app in-process. Paths are relative to `/api/v1`. |
| `app_conn` | Connection as `fairtoy_app`, as the API connects. Use it to test what the API is allowed to do. |
| `owner_conn` | Connection as `fairtoy_owner`. Has every privilege, so a rejection seen here comes from a constraint or the policy, not a missing grant. |
| `auth` | Headers that sign in as a finisher's user, without calling login: `await client.get("/me", headers=auth("FIN-001"))`. |
| `seeded` | The seeded data: a `Tenant` per finisher code (`seeded["FIN-001"]`), holding the finisher id, user id and the ids of its suppliers, factories, parts and toys by code. Loaded automatically, once per run. No flags exist. |
| `two_tenants` | `FIN-001` (`a`) and `FIN-004` (`b`) from the seed, each with one active flag on `SUP-001` and one cleared flag on `FAC-0003`, committed while the requesting module runs and removed when it ends. For database-level isolation and constraint tests. The codes those tests rely on are listed at the top of `tests/tenants.py`. |

Rules for writing tests:

- The seeded data is shared by the whole run, so every test must leave it as it found it. `app_conn` and `owner_conn` never commit; whatever a test writes through them is rolled back when it ends. Do not commit on them.
- A test that writes through the API (flags) commits for real: it must remove what it wrote, in a fixture's teardown so a failing test cleans up too. `TRUNCATE flags` as the owner does it; `TRUNCATE` is not subject to Row-Level Security. The `no_flags` fixture in `tests/test_flags.py` is the pattern, and `stored_flags` there reads back what was really written, for every finisher.
- Expected seed counts live in `SEED_ROWS` and `SEED_TOTALS` in `tests/tenants.py`, copied from the table in spec.md. Assert against those, not against numbers read back from the database.
- To read or write tenant rows, call `await act_as(conn, finisher_id)` from `tests/tenants.py` first.
- After a statement fails, PostgreSQL aborts the transaction. Assert one expected failure per test.
- All tests share one event loop, so the app's connection pool is shared too.

| File | Covers |
|---|---|
| `test_health.py` | The health endpoint |
| `test_auth.py` | Login as each finisher, `/me`, the token's claims, and every way a token can be wrong (`401`) |
| `test_request_context.py` | The request dependency used directly: a session sees one finisher's rows, the pooled connection keeps no tenant afterwards, commit on success, rollback on failure |
| `test_errors.py` | The error shape where it needs a route that fails unexpectedly (a stand-in app): `500` without internals, unknown path, errors in the OpenAPI document |
| `test_catalog.py` | `/toys`, `/parts`, `/suppliers` and their detail routes: AC1 and AC23 on all three lists, the computed fields against the tables, the `affected` and `flagged` filters, clean alternates, `404` for another finisher's id, `401`, isolation between finishers, and a fixed statement count per list page |
| `test_affected.py` | `/affected-toys` and `/summary`: AC13 to AC19 with the exact figures, AC16 by re-deriving every path in Python from plain reads of each table, AC4 byte for byte, a toy counted once in every total, the `supplier_id` and `factory_id` filters, `sort`, paging and `q` with `totals`, `401`, isolation, and a fixed statement count |
| `test_flags.py` | Flag and unflag for suppliers and factories: AC20 (repeat and concurrent requests), AC21, AC22, D3, `404` for another finisher's id, `401`; `GET /flags`: history half of AC19, filters, order, pagination, isolation |
| `test_isolation.py` | The isolation audit, the same checks for every route from one table that must list them all: AC5 (`401` for every kind of bad token), AC2 (a foreign id is byte for byte an unknown one, reads and writes), AC3 (another finisher named in the query, headers, cookie, body or token changes nothing), AC1 (every list as every finisher, and no foreign id anywhere in a response); and that endpoints reach the database only through `Context` |
| `test_roles.py` | The app role cannot sidestep Row-Level Security |
| `test_migrations.py` | Downgrade leaves a clean database; models and migrations agree |
| `test_rls.py` | AC6, AC7, the policy on every tenant table, the app role's grants |
| `test_constraints.py` | AC8 (composite foreign keys), every `flags` rule, unique codes, BOM quantity |
| `test_seed.py` | AC9 to AC12, blank addresses stored as `NULL`, and the seed rules on small hand-written CSVs (pruning, shared toy ids, rejected files) |

Frontend tests need no database and no running API: see [frontend.md](frontend.md), "Tests".

### End-to-end tests

Playwright, in Chromium, against the app served by `docker compose up`. The suite starts nothing itself: bring the stack up first.

- The tests sign in through the login screen and use what a person sees: roles, labels and visible text. Shared steps are in `e2e/tests/app.ts`.
- They write to the stack's database, which is the dev database. Before and after each test, `clearActiveFlags` clears every active flag of `FIN-001` and `FIN-004` through the API, so a run neither depends on nor leaves an active flag. Cleared flags stay in those two finishers' history; `docker compose down -v` removes them.
- Each run uses a reason with the time in it, so a flag from an earlier run cannot satisfy an assertion.
- Tests run one at a time (`workers: 1`) because they share that data.
- After a failure, `npm run report` opens the trace and a screenshot.

### Acceptance criteria and their tests

Every criterion in [spec.md](spec.md) has at least one test named after it. Backend tests are in `backend/tests/`, end-to-end tests in `e2e/tests/`.

| Criterion | Tests |
|---|---|
| AC1 | `test_isolation.py`: `test_ac1_*` (every list and single resource, as every finisher); `test_catalog.py`: `test_ac1_*` |
| AC2 | `test_isolation.py`: `test_ac2_*` |
| AC3 | `test_isolation.py`: `test_ac3_*` |
| AC4 | `test_affected.py`: `test_ac4_another_finishers_flag_changes_nothing_byte_for_byte` |
| AC5 | `test_isolation.py`: `test_ac5_*`, `test_only_the_three_routes_of_ac5_are_public` |
| AC6 | `test_rls.py`: `test_ac6_*` |
| AC7 | `test_rls.py`: `test_ac7_*` |
| AC8 | `test_constraints.py`: `test_ac8_*` |
| AC9 | `test_seed.py`: `test_ac9_*` |
| AC10 | `test_seed.py`: `test_ac10_toy_0092_is_copied_to_both_of_its_finishers` |
| AC11 | `test_seed.py`: `test_ac11_prt_0235_has_two_sources_in_fin_002` |
| AC12 | `test_seed.py`: `test_ac12_*` |
| AC13 | `test_affected.py`: `test_ac13_with_no_flags_nothing_is_affected` |
| AC14 | `test_affected.py`: `test_ac14_flagging_sup_001_gives_the_same_figures_in_both_endpoints` |
| AC15 | `test_affected.py`: `test_ac15_a_factory_flag_affects_only_toys_sourced_there` |
| AC16 | `test_affected.py`: `test_ac16_*` |
| AC17 | `test_affected.py`: `test_ac17_sup_014_reaches_toy_0032_through_prt_0014_with_an_alternate` |
| AC18 | `test_affected.py`: `test_ac18_a_source_under_both_flags_is_one_path_listing_both` |
| AC19 | `test_affected.py`: `test_ac19_unflagging_restores_the_previous_affected_set_exactly`; `test_flags.py`: `test_ac19_history_keeps_cleared_flags_with_all_three_cleared_fields` |
| AC20 | `test_flags.py`: `test_ac20_*` |
| AC21 | `test_flags.py`: `test_ac21_unflagging_an_unflagged_target_returns_200_null_and_writes_nothing` |
| AC22 | `test_flags.py`: `test_ac22_*` |
| AC23 | `test_catalog.py`: `test_ac23_*` |
| AC24 | `journey.spec.ts`: "AC24: sign in, open a toy, flag its supplier, trace the affected toys, unflag" |
| AC25 | `journey.spec.ts`: "AC25: a second finisher sees none of the first one's flags or affected toys" |
| AC26 | `stack.spec.ts`: "AC26: the compose stack serves a migrated, seeded, working app". It checks what `docker compose up` must leave behind; that it does so from an empty volume was checked by hand in phase 13 (see the hand-off in [roadmap.md](roadmap.md)). |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The login screen says `Could not load the finishers` | The dev server cannot reach the API. Start it (`uv run uvicorn app.main:app --reload`), or set `API_PROXY_TARGET` if it is not on port 8000. |
| The finisher dropdown is empty | The dev database is not seeded: `uv run python -m app.seed`. |
| `npm run typecheck` fails after a backend change | A screen uses a field or endpoint that changed. Run `npm run gen:api`, then fix what the compiler reports. |
| `password authentication failed for user "fairtoy_owner"` | The backend is reaching a different PostgreSQL. See "If port 5432 is already in use". |
| `Cannot reach PostgreSQL at ...` from pytest | The database is not running or not healthy yet: `docker compose up -d db`, then `docker compose ps`. |
| Every request returns `401 Not authenticated` | The token is missing, older than 8 hours, signed with a different `JWT_SECRET` (the server was restarted with another value), or the database was re-seeded, which gives every user a new id. Sign in again. |
| `Refusing to run tests against database ...` | `TEST_DB_NAME` is set to a name that does not end in `_test`. |
| A query on a tenant table returns nothing | `app.finisher_id` is not set in this transaction. See "Looking at tenant data by hand". In the dev database it can also mean the seed has not been run. |
| `relation "finishers" does not exist` from the seed | The dev database is not migrated: `uv run alembic upgrade head`. |
| `Seed file not found: ...` | `SEED_DATA_DIR` points somewhere without the six CSVs. Unset it to use `toy_data/`. |
| `new row violates row-level security policy` | The row's `finisher_id` differs from the session's `app.finisher_id`, or the setting is missing. |
| `permission denied for table ...` as `fairtoy_app` | Working as intended: the app role writes to `flags` only, and updates only its `cleared_*` columns. |
| `docker compose up` fails with `port is already allocated` | Another program holds 8080 or 5432. Set `WEB_PORT` or `DB_PORT`, on the command line or in `.env`. |
| `service "migrate" didn't complete successfully` | Migration or seed failed; nothing was served. `docker compose logs migrate` has the reason. |
| The app at port 8080 does not show a code change | The containers hold the code as built. `docker compose up --build`. |
| Every end-to-end test fails at once with `ECONNREFUSED` | The stack is not running, or not on port 8080: start it, or set `E2E_BASE_URL`. |
| Playwright says `Executable doesn't exist` | The browser is not installed: `npx playwright install chromium` in `e2e/`. |
| Changes to `db/init/` have no effect | The init script runs only on an empty volume: `docker compose down -v`, then start again. |
