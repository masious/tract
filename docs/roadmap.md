# Roadmap

Build plan for the system described in [spec.md](spec.md). The work is cut into 13 phases, each sized for one agent in one session. Together they deliver everything spec.md calls "Phase 1" (read-only catalog plus flag/unflag). Work planned for after that is listed under [Later](#later) and is not scheduled here.

spec.md is the source of truth for behavior. This file only says in what order to build it and how to tell each step is finished. `Dn` and `ACn` refer to the Decisions and Acceptance Criteria in spec.md.

## Status

Update this table as the last step of every session.

| # | Phase | Depends on | Status |
|---|---|---|---|
| 1 | Backend scaffold and test harness | | done |
| 2 | Schema, constraints and Row-Level Security | 1 | done |
| 3 | Seed from CSV | 2 | done |
| 4 | Auth and tenant-scoped requests | 3 | done |
| 5 | Flag and unflag API | 4 | done |
| 6 | Catalog read API | 5 | done |
| 7 | Affected toys and summary API | 6 | done |
| 8 | Isolation audit | 7 | done |
| 9 | Frontend scaffold, login and shell | 4 | done |
| 10 | Toys screens | 6, 9 | done |
| 11 | Suppliers screens and flag dialog | 6, 10 | done |
| 12 | Affected toys, flag history and dashboard | 7, 11 | done |
| 13 | Full compose stack, end-to-end tests, README | 8, 12 | done |

Phases 1 to 8 are the backend and must run in order. Phase 9 can start any time after phase 4, so the frontend track (9 to 12) can run alongside backend phases 5 to 8 as long as each frontend phase waits for the API it calls.

## Rules for every session

1. Read this file and the spec.md sections named in your phase before writing code.
2. Build only what the phase lists. If something is needed from a later phase, stub it and say so in the hand-off note.
3. Do not change behavior defined in spec.md. If the spec is wrong or silent, stop and ask; once answered, record the answer in spec.md, not here.
4. A phase is finished when every "Done when" line holds and the whole existing test suite still passes, not only the new tests.
5. Finish by updating the Status table and adding a short hand-off note under the phase: what was built, anything stubbed, anything the next phase should know.
6. Keep [development.md](development.md) current: any new command, environment variable, fixture or setup step goes there in the same session. [index.md](index.md) says which document owns what.

## Layout and tooling

Fixed in phase 1 and followed by every later phase.

```
backend/     FastAPI app, Alembic migrations, seed command, pytest suite
frontend/    React + Vite + TypeScript SPA, Vitest suite
e2e/         Playwright tests
toy_data/    The six source CSVs (read-only)
docs/        Product documents: spec, this roadmap, development guide (see index.md)
db/init/     Script that creates the two roles and the dev and test databases on first start
docker-compose.yml
README.md    How to run the project
```

- Backend: Python managed with `uv`, `ruff` for lint and format, `pytest` with an async HTTP client.
- Tests always run against real PostgreSQL 16 from docker compose, in a separate database from the dev one. There is no SQLite and no mocked database anywhere.
- Two database roles from the start: an owner role for migrations and the seed, and `fairtoy_app` for the API. Tests that exercise the API or RLS connect as `fairtoy_app`.
- Frontend: `npm`, TanStack Query for server state, React Router, types generated from the backend's OpenAPI document.

---

## Phase 1: Backend scaffold and test harness

Read: D17, D19; SPEC "Tenant isolation" (roles only).

Build
- `git init`, `.gitignore`, the directory layout above.
- `backend/` project with FastAPI, async SQLAlchemy 2, Alembic, settings loaded from environment variables.
- `docker-compose.yml` with PostgreSQL 16 and an init script that creates the owner role, the `fairtoy_app` role (no superuser, no `BYPASSRLS`, not the owner) and the dev and test databases.
- `GET /api/v1/health` that runs `SELECT 1` through the app role.
- Alembic wired to the owner role, with an empty first revision.
- pytest harness: migrates the test database once per run, provides an HTTP client fixture and separate owner and app connection fixtures.

Not in this phase: any table, any frontend.

Done when
- `docker compose up -d db` then `uv run pytest` passes with one test that calls the health endpoint.
- A test proves `fairtoy_app` is not superuser and has no `BYPASSRLS`.
- `uv run ruff check` and `uv run ruff format --check` pass.

Hand-off (done 2026-12-08)
- Built: everything listed. Backend commands run from `backend/`: `uv run pytest`, `uv run alembic upgrade head`, `uv run uvicorn app.main:app`. Five tests pass; lint and format are clean.
- Database: roles `fairtoy_owner` and `fairtoy_app`, databases `fairtoy` and `fairtoy_test`, created by `db/init/01-roles-and-databases.sh`. That script runs only on an empty volume, so after changing it run `docker compose down -v`. 
- Settings (`app/config.py`) come from environment variables only; defaults match `docker-compose.yml`, and `.env.example` lists them. `app_database_url` is the API's connection, `owner_database_url` is for Alembic and the seed.
- Test harness (`tests/conftest.py`): forces `DB_NAME` to `fairtoy_test` and refuses any database not ending in `_test`; waits up to 30 s for the database; runs `alembic upgrade head` once per run. Fixtures: `client` (base URL already includes `/api/v1`), `app_conn` (as `fairtoy_app`), `owner_conn` (as `fairtoy_owner`). All tests share one session-scoped event loop.
- `fairtoy_app` has `CONNECT` on both databases and nothing else: no `CREATE` on schema `public`, and no table grants. Phase 2 must add the grants in its migration (`ALTER DEFAULT PRIVILEGES` or explicit `GRANT`s).
- `Base` (the declarative base) lives in `app/db.py` and is already Alembic's `target_metadata`. Revision `0001` is empty; phase 2 adds `0002`. Import the models where `alembic/env.py` can see them.
- `/health` takes a connection straight from the engine, with no tenant setting. It is the one deliberate exception to the phase 4 rule that endpoints get a session only through the request dependency; phase 8's check must allow for it. It returns `503 {"detail": "database unavailable"}` when the query fails.
- Nothing stubbed. `frontend/` and `e2e/` exist but are empty. No commit was made.

## Phase 2: Schema, constraints and Row-Level Security

Read: SPEC "Data Model" and "Tenant isolation" in full; D10, D14.

Build
- SQLAlchemy models and one Alembic migration for all nine tables with every constraint in the Data Model table: per-finisher unique codes, composite foreign keys, the checks on `flags`, the two partial unique indexes.
- `ENABLE` and `FORCE ROW LEVEL SECURITY` plus the single policy on each tenant table. Grants for `fairtoy_app`: read on everything, insert and update on `flags` only.
- A small hand-written two-tenant test fixture (a few rows per table), since the real seed does not exist yet.

Not in this phase: CSV loading, any endpoint.

Done when
- AC6, AC7 and AC8 pass as database-level tests.
- Tests show each `flags` constraint rejects bad rows: both targets set, neither set, blank reason, partly filled `cleared_*`, second active flag on one target.
- `alembic downgrade base` then `alembic upgrade head` works on a clean database.

Hand-off (done 2026-12-08)
- Built: everything listed. Models in `app/models.py`, migration `0002_schema_and_rls.py` (hand-written; holds the RLS policies and grants, which the models cannot express). 101 tests pass; lint and format are clean.
- Constraint names follow the naming convention on `Base.metadata` (`app/db.py`): `uq_<table>_<cols>`, `fk_<table>_<cols>_<target>`, `ck_<table>_<name>`. The two partial unique indexes are `uq_flags_active_supplier` and `uq_flags_active_factory`: phase 5 catches a conflict on those names for idempotent flagging.
- The owner role is under RLS too (`FORCE`). The phase 3 seed must call `set_config('app.finisher_id', <id>, true)` before inserting each finisher's tenant rows, or every insert fails the policy. `tests/tenants.py::act_as` shows the call. `TRUNCATE` is not subject to RLS.
- `fairtoy_app` grants: `SELECT` on all nine tables, `INSERT` on `flags`, `UPDATE` on `flags (cleared_reason, cleared_by, cleared_at)` only. Phase 5 must clear a flag with an `UPDATE` that sets just those three columns; touching any other column is a permission error. No sequence grants are needed: ids default to `gen_random_uuid()`.
- Additions beyond the Data Model table as it stood, now recorded in spec.md: the policy wraps the setting in `NULLIF(..., '')` (a pooled connection reports an expired transaction-local setting as `''`, which would otherwise fail the uuid cast instead of returning no rows; a test covers it); `users` has `UNIQUE (finisher_id, id)` and `flags.flagged_by` / `cleared_by` are composite FKs, so a flag cannot name another finisher's user; `cleared_reason` must not be blank when set; "not blank" means "contains a non-whitespace character" (`~ '\S'`), since `btrim` strips spaces only.
- Money columns are `NUMERIC(14, 2)`, `units_per_year` and `quantity` are `INTEGER`, text columns are `TEXT`, timestamps are `TIMESTAMPTZ`. Sum units per year as `BIGINT` in phase 7.
- Test harness: `migrated_database` now runs head, base, head on every run, before any data exists (a downgrade drops every table), and `test_migrations.py` checks the result plus that models and migrations agree (`compare_metadata`; it does not compare check constraints or policies, keep those in step by hand). `owner_conn` and `app_conn` never commit, so a test's writes vanish when it ends.
- Stand-in for the seed: session fixture `two_tenants` (`tests/tenants.py`), two finishers `FIN-T01` and `FIN-T02` with identical codes, committed for the run and truncated afterwards. Phase 3 replaces it with the real seed; the tests in `test_rls.py` and `test_constraints.py` take their ids and per-table counts from it (`ROWS_PER_TENANT`), so they need porting to seeded data, not rewriting.
- Running locally: see [development.md](development.md), including what to do when host port 5432 is taken.
- Nothing stubbed. No commit was made.

## Phase 3: Seed from CSV

Read: SPEC "Source Data Findings", "Seed"; D7, D9, D11.

Build
- A seed command (`uv run python -m app.seed` or similar) that follows the six seed steps, in one transaction, as the owner role, and does nothing when `finishers` already has rows.
- The test harness now seeds the test database once per run from `toy_data/`. Tests that write flags clean up after themselves so the seeded data is shared safely.

Not in this phase: running the seed at container start (phase 13).

Done when
- AC9, AC10, AC11 and AC12 pass. AC9 checks all eight rows of the expected-counts table, not only the total.
- Blank factory address and city are stored as `NULL`.
- The phase 2 hand-written fixture is removed or reduced to the cases the seed cannot produce.

Hand-off (done 2026-12-08)
- Built: everything listed. `app/seed.py`, run as `uv run python -m app.seed` from `backend/`. 134 tests pass; lint and format are clean. How to run and re-run it is in [development.md](development.md), "Seeding".
- Two halves: `load_plan(data_dir)` reads the CSVs and decides each finisher's rows (no database, tested on small CSVs), and `seed(conn, data_dir=None)` writes them on the caller's connection without committing. `run()` wraps `seed` in its own owner-role transaction; that is what the command calls and what phase 13 should call at container start. Both return the rows written per finisher code, or `None` when `finishers` already had rows.
- The plan is derived in the order of the six seed steps, but rows are inserted parents first (suppliers, factories, parts, part sources, toys, BOM lines), because the foreign keys are checked per statement.
- The seed takes a transaction-level advisory lock before checking `finishers`, so two processes starting together cannot both seed. A second `seed` call on another connection waits until the first transaction ends: do not call `run()` while a test's own connection is inside `seed`.
- New setting `SEED_DATA_DIR` (default `toy_data/` at the repository root). Phase 13's backend image must either copy `toy_data/` to that relative place or set the variable.
- Test harness: session fixture `seeded` (automatic) seeds the test database once per run and returns a `Tenant` per finisher code with ids by code. Phase 4 can take a finisher id for login tests from `seeded["FIN-001"].finisher_id`. The seeded data has no flags.
- The phase 2 fixture is reduced, not removed: `two_tenants` is now `FIN-001` and `FIN-004` from the seed plus the two flags per finisher that the seed cannot produce (active on `SUP-001`, cleared on `FAC-0003`). It is module-scoped and truncates `flags` when its module ends, so API tests in other modules start with no flags. `test_rls.py` and `test_constraints.py` were ported by changing codes only; the codes they rely on are listed at the top of `tests/tenants.py`.
- From phase 5 on, tests that flag through the API commit for real and must clean up (`TRUNCATE flags` as the owner, in a fixture teardown). The rule is in development.md, "Tests".
- Recorded in spec.md, "Seed": no flags are seeded, a part's name comes from its first parts.csv row, and inconsistent files stop the seed with nothing written.
- Nothing stubbed. Not done here by design: running the seed at container start (phase 13). No commit was made.

## Phase 4: Auth and tenant-scoped requests

Read: SPEC "API Contract" conventions and "Auth"; "Tenant isolation"; D16.

Build
- `GET /auth/finishers`, `POST /auth/login`, `GET /me`.
- JWT issue and verify (HS256, 8 hours, `sub` is the user id, secret from the environment).
- The one request dependency every later endpoint uses: verify token, load user, open a transaction, call `set_config('app.finisher_id', ..., true)`, yield the session. No endpoint may obtain a session any other way.
- The shared error shape `{"detail": ...}` and the shared list machinery from D15: `limit`, `offset`, `q`, and the `{items, total, limit, offset}` envelope.

Not in this phase: any catalog or flag endpoint.

Done when
- Login as each of the eight finishers returns a token whose `/me` names that finisher; an unknown finisher returns `404`.
- Missing, malformed, wrongly signed and expired tokens each return `401`.
- A test using the dependency directly shows a session opened for FIN-001 counts 36 toys, and that after the request ends the pooled connection no longer has `app.finisher_id` set.

Hand-off (done 2026-12-08)
- Built: everything listed. 207 tests pass; lint and format are clean. New dependency: `pyjwt`.
- The request dependency is `Context` in `app/api/deps.py`. An endpoint declares `ctx: Context` and gets `ctx.session` (already scoped to the finisher), `ctx.user` and `ctx.finisher`. Phase 5 takes `flagged_by` from `ctx.user.id` and `finisher_id` from `ctx.finisher.id`.
- One transaction per request: committed when the endpoint returns, rolled back when it raises (an `HTTPException` included). Endpoints never call `commit` or `rollback`. For phase 5's idempotent flag, catch the unique-index conflict inside a savepoint (`async with ctx.session.begin_nested()`), or the whole request transaction is aborted.
- `Context` uses `Depends(..., scope="function")`, so the commit happens before the response is sent. The session is closed by the time FastAPI serializes the return value: build the response models inside the endpoint, do not return ORM objects.
- Two places get a connection without a tenant, on purpose, and neither ever sets one: `PublicConnection` (same file, used only by `/auth/finishers` and `/auth/login`) and `/health`. `engine` is imported only in `app/api/deps.py` and `app/api/health.py`. Phase 8's check should assert exactly that, and that `PublicConnection` appears only in `app/api/auth.py`.
- Every authentication failure is the same response: `401 {"detail": "Not authenticated"}` with `WWW-Authenticate: Bearer`. That includes a valid token whose user no longer exists.
- Errors (`app/api/errors.py`): `not_found("Supplier")` raises `404 {"detail": "Supplier not found"}`; use it for both an unknown id and another finisher's id, with no separate branch (AC2). Validation failures are flattened to one string, `{"detail": "limit: Input should be less than or equal to 200"}`; unhandled exceptions return `500 {"detail": "Internal server error"}`. Pass `responses=UNAUTHENTICATED | NOT_FOUND | INVALID` (as applicable) to each route so the OpenAPI document, and the frontend types generated from it, describe the errors correctly.
- Lists (`app/api/listing.py`): `ListQuery` (the `limit`, `offset`, `q` parameters), `Page[T]` (the envelope), `search(stmt, q, *columns)` and `fetch_page(session, stmt, params, *order_by)`. The module docstring shows a complete endpoint. `/affected-toys` can subclass `Page` to add `totals`.
- Tokens (`app/security.py`): claims are `sub`, `iat`, `exp` only. The finisher is looked up from the user on every request. The secret is the new setting `JWT_SECRET`; its default is for local development, and phase 13's compose file must set a real value for the backend container.
- Tests: fixture `auth` gives headers for a finisher, `client.get("/toys", headers=auth("FIN-001"))`, without calling login. `tests/test_listing.py` exercises the list machinery through a stand-in app with a `/toys` route; once phase 6 has real list endpoints, AC23 is tested against those and the stand-in can shrink to the error-shape tests.
- Recorded in spec.md, "API Contract": `detail` is always a string, `limit` is at least 1, `q` is literal text of at most 100 characters and blank means no filter, `/auth/finishers` is a plain array ordered by code, the shapes of `user` and `finisher`, and that every `401` is identical.
- For phase 9: `GET /api/v1/openapi.json` now has the auth endpoints, the `HTTPBearer` security scheme and `ErrorDetail`.
- Nothing stubbed. No commit was made.

## Phase 5: Flag and unflag API

Read: SPEC "Write" and the Flag shape; D2 to D6.

Build
- `POST /suppliers/{id}/flag`, `/suppliers/{id}/unflag`, `/factories/{id}/flag`, `/factories/{id}/unflag`.
- `GET /flags` with `active`, `supplier_id` and `factory_id` filters, newest first.
- Idempotency that is safe under concurrency: rely on the partial unique index and handle the conflict, rather than check-then-insert.

Not in this phase: what a flag affects. No trace logic yet.

Done when
- AC20 (including the concurrent case), AC21 and AC22 pass.
- The history half of AC19 passes: a cleared flag stays in `/flags` with all three `cleared_*` fields set.
- Flag and unflag on another finisher's supplier or factory id return `404` with the same body as an unknown UUID.
- Clearing a supplier flag leaves an active flag on one of its factories untouched (D3).

Hand-off (done 2026-12-08)
- Built: everything listed, in `app/api/flags.py`. 295 tests pass (88 new, `tests/test_flags.py`); lint and format are clean. No migration, no new dependency, no new setting.
- Idempotent flag: `INSERT ... ON CONFLICT (supplier_id) WHERE cleared_at IS NULL DO NOTHING RETURNING id` (the same on `factory_id`), which is arbitrated by the partial unique index. No row back means an active flag exists, and the endpoint reads and returns it with `200`. No savepoint is needed, so the request transaction is never aborted. If the winning flag is cleared between the two statements the pair is retried (`FLAG_ATTEMPTS`).
- Unflag is one `UPDATE ... WHERE <target> AND cleared_at IS NULL RETURNING id` that sets only the three `cleared_*` columns (all the app role may update). No row back means nothing was active: `200` with `null`.
- `flagged_at` and `cleared_at` are both `now()`, the start of the request's transaction.
- For phases 6 and 7: `flag_select()` and `FlagOut.from_row(row)` in `app/api/flags.py` read and shape a Flag in one statement (target, owning supplier, both users). Use them for a supplier's or factory's `active_flag` and for the `flags` of a trace path instead of shaping a Flag again. `TargetRef` is the `{"id", "code", "name"}` reference. The OpenAPI schema is named `FlagOut`.
- `/flags` uses the shared `ListQuery` and `Page`, ordered `flagged_at DESC, id DESC` instead of by code. It does not use `search()`, because `q` is matched against the target's code and name (a `coalesce` of factory and supplier).
- Answered during this phase and recorded in spec.md ("Read" table, Flag shape, "Write"): a factory flag's `supplier` is the factory's owner, never `null`; `/flags?supplier_id=` returns the supplier's own flags and those on its factories, matching what `/affected-toys?supplier_id=` and the suppliers `flagged` filter will mean; `/flags` is paginated; reason length is counted after trimming.
- Tests: `test_flags.py` has an automatic `no_flags` fixture that truncates `flags` before and after each test, and `stored_flags`, which reads every finisher's flag rows as the owner to check what was really written. Phases 6 and 7 can copy both.
- For phase 8: the five new routes need a token; `/flags` already has a test that a `finisher_id` query parameter changes nothing.
- Nothing stubbed. Not done here by design: anything a flag affects (phases 6 and 7). No commit was made.

## Phase 6: Catalog read API

Read: SPEC "Read" table and the Toy, Part and Supplier shapes; D7, D8, D13, D15.

Build
- One shared query building block that answers "which part sources are hit by an active flag, and by which flags" (supplier flag via the factory's supplier, or factory flag directly). Phase 7 reuses it; do not write this logic twice.
- `GET /toys`, `/toys/{id}`, `/parts`, `/parts/{id}`, `/suppliers`, `/suppliers/{id}`, with the computed fields in the spec: `affected`, `flagged_part_count`, `has_clean_alternate`, `toy_count`, `active_flag`, `flagged_factory_count`, `annual_revenue_usd`, and the `affected` and `flagged` filters.

Not in this phase: `/affected-toys`, `/summary`.

Done when
- AC1 passes for toys, parts and suppliers: totals for FIN-001 are 36, 381 and 49.
- AC23 passes on all three lists.
- With `SUP-001` flagged as FIN-001, `GET /toys?affected=true` has total 27, and the supplier list item for `SUP-001` shows `toy_count` 27 both before and after flagging.
- Toy detail for a toy using `PRT-0014` shows two sources for that part, and `has_clean_alternate` true when only `SUP-014` is flagged.
- No list endpoint issues a query per row; a test asserts a fixed query count for a page of toys.

Hand-off (done 2026-12-08)
- Built: everything listed. The shared building block is `source_hits()` in `app/api/trace.py`; the six endpoints are in `app/api/catalog.py`. 389 tests pass (114 new in `tests/test_catalog.py`); lint and format are clean. No migration, no new dependency, no new setting.
- `source_hits()` returns one row per (part source, active flag that hits it), with columns `source_id`, `part_id`, `factory_id`, `supplier_id`, `flag_id`. It is the only place the D3 rule is written. Phase 7 builds trace paths with `flag_select().join(hits, hits.c.flag_id == Flag.id)` for full Flag objects, filters paths on `hits.c.supplier_id` or `hits.c.factory_id`, and gets alternates as the sources of the same part whose id is not in the hits.
- For phase 7: `toy_select()` and `ToyItem.from_row(row)` in `catalog.py` give the Toy list item `/affected-toys` embeds; `affected=true` there is `_flagged_part_count() > 0`. `SourceFactory`, `SourceOut` and `_sources()` shape part sources. A source under both kinds of flag gives two rows in `source_hits()`, so count toys with `DISTINCT`.
- Every list runs a fixed number of statements whatever the page size (toys and parts 4, suppliers 5, counting the two the request dependency runs). Counts are correlated subqueries of the page query; a supplier page's flags are read in one extra statement. `count_statements()` in `tests/test_catalog.py` is the helper that asserts it.
- The figures in the "Done when" lines hold, and so do AC15's (12 toys for `FAC-0007`, 5 for `FAC-0003`) through `/toys?affected=true` and the factories' `toy_count`.
- Answered during this phase and recorded in spec.md ("Shapes" and the notes after them): the Part list item and what `/parts/{id}` adds, chosen from how the endpoints are used (no UI screen calls them; the shape follows the Toy and BOM conventions); when `has_clean_alternate` is false; that a supplier's `active_flag` is only its own flag; the order of `bom`, `sources`, `toys` and `factories`; the three `404` messages.
- `tests/test_listing.py` is now `tests/test_errors.py` and holds only the error-shape tests; AC23 is tested against the three real lists in `test_catalog.py`.
- For phase 8: six new routes, all behind `Context`. `test_catalog.py` already checks `401`, the foreign-id `404` and an ignored `finisher_id` parameter for each; AC2 for a part covers `GET` only, since parts cannot be flagged.
- For phases 10 and 11: `frontend/src/api/schema.d.ts` was regenerated with the new routes. Toy detail's `bom[].sources[].flags` is the short form (`SourceFlag`), not `FlagOut`.
- Nothing stubbed. Not done here by design: `/affected-toys`, `/summary`. No commit was made.

## Phase 7: Affected toys and summary API

Read: SPEC "Trace", the `/affected-toys` and `/summary` shapes; D3, D8, D13.

Build
- `GET /affected-toys` with trace paths, alternate sources, `supplier_id` and `factory_id` filters, and `totals` computed over the whole filtered result.
- `GET /summary`.

Done when
- AC13 to AC19 pass, with the exact figures in AC14, AC15 and AC18.
- AC16 is checked by a test that re-derives every returned path from the tables independently of the endpoint's own query.
- A toy reached by several paths is counted once in every total.
- AC4 passes: FIN-004's four responses are byte-identical before and after FIN-001 flags `SUP-001`.

Hand-off (done 2026-12-08)
- Built: both endpoints, in `app/api/affected.py`. 433 tests pass (44 new, `tests/test_affected.py`); lint and format are clean. No migration, no new dependency, no new setting.
- Everything is built on `source_hits()`; the D3 rule is not restated. `_affected(supplier_id, factory_id)` is the per-toy "has a matching path" condition, and `_totals()` is the one statement that sums toys, units and revenue. Both endpoints call it, so `/summary` and the `/affected-toys` totals cannot disagree, and it sums over toys, never over paths, so a toy is counted once.
- `/affected-toys` runs 7 statements whatever the page size (2 from the request dependency, totals, the page, its paths, their flags, the alternates); `/summary` runs 4. Both are asserted.
- AC16 is tested by `_derive_paths()` in `tests/test_affected.py`: it reads each table on its own as the owner, works out every expected path in Python with no join, and the test requires the returned paths to equal that set exactly (none invented, none missing), including flags and alternates.
- Answered during this phase and recorded in spec.md ("Read" table and "Affected toys and summary"): a new `sort=code|revenue` parameter on `/affected-toys`, default `code`, so the dashboard can ask for its top five; `flagged_supplier_count` counts suppliers flagged themselves, not those with only a flagged factory. Chosen to match `/flags` and the catalog and recorded in the same place: `/affected-toys` takes `limit`, `offset` and `q`; the two id filters combine with AND and an unknown or foreign id gives an empty list; a filter narrows `paths` but not the `toy` item; the order of `paths`, `flags` and `alternate_sources`; empty totals are `"0.00"`.
- For phase 8: two new routes, both behind `Context`. `test_affected.py` already checks `401`, an ignored `finisher_id` parameter and AC4 for them. `/affected-toys` has no `{id}` route; a foreign `supplier_id` or `factory_id` filter is an empty `200`, the same as an unknown one, so AC2's `404` does not apply to it. AC1 for `/affected-toys` is still to be added there.
- For phase 12: `frontend/src/api/schema.d.ts` was regenerated; the response schema is `AffectedPage`, the tiles are `Summary`. The dashboard's top five is `/affected-toys?sort=revenue&limit=5`. Path `flags` are full `FlagOut` objects, unlike the short `SourceFlag` in toy detail. The supplier-detail link is `/affected-toys?supplier_id=`.
- Nothing stubbed. No commit was made.

## Phase 8: Isolation audit

Read: SPEC Acceptance Criteria, "Isolation" group.

A phase with almost no feature code. Its job is to prove the headline requirement across the finished API instead of trusting the per-phase tests.

Build
- A test that walks every route in the OpenAPI document and fails if a new route is not covered, so later phases cannot add an unchecked endpoint.
- For every route: `401` without a token (AC5); `404` identical to an unknown UUID for another finisher's ids, for both reads and writes (AC2).
- AC3: sending `finisher_id` as a query parameter, header or body field changes nothing.
- AC1 across every list endpoint, including `/flags` and `/affected-toys`.
- Fix whatever this finds.

Done when
- AC1 to AC8 all pass in one run, and the route-coverage test passes.
- A grep-level check or test confirms no endpoint gets a database session except through the phase 4 dependency.

Hand-off (done 2026-12-08)
- Built: `tests/test_isolation.py`, 195 tests. 628 tests pass in one run, AC1 to AC8 among them; lint and format are clean. No application code changed: the audit found no isolation fault. No migration, no new dependency, no new setting.
- The audit is driven by one table, `ROUTES`, with an entry for each of the 17 routes saying whether it is public, which row fills its `{id}`, whether it is a list and what body it takes. `test_every_route_is_in_the_audit` compares the table with the application's routes and with the OpenAPI document, and a second test checks each entry against the document (`security`, path parameters, request body, the list envelope, id query parameters), so a route cannot be added, or described as something it is not, without the run failing. What to do when it fails is in [development.md](development.md), "Adding an endpoint".
- Run for every route from that table: AC5 (ten kinds of missing or wrong token, against the caller's own id, a foreign id and an unknown one, always the same `401` and nothing written); AC2 (a foreign id gives the bytes of an unknown id's `404`, reads and writes, both directions, flagged and unflagged targets, nothing written); AC3 (the other finisher named in the query string, headers, a cookie, the body or an extra token claim: reads are byte-identical, writes land on the caller's row only); AC1 (every list as each of the eight finishers returns exactly that finisher's ids, with seed totals, and no UUID anywhere in any response belongs to another finisher). `/flags` and `/affected-toys` are included; the affected set is derived by a separate SQL statement, not the application's trace query.
- The session check is both static and structural. Static (the source under `app/` is parsed): `engine` is imported only by `app/api/deps.py`, `app/api/health.py` and `app/main.py` (which only disposes it on shutdown; the phase 4 note did not list it), `PublicConnection` only by `app/api/auth.py`, and nothing but `deps.py` opens a session. Structural: every protected route depends on `request_context` and the two auth routes on `public_connection`, read from FastAPI's own dependency graph.
- The audit was checked against two deliberate faults, both removed again: an unlisted route that imported `engine`, and a request dependency that let an `X-Finisher-Id` header choose the tenant. Each failed the run.
- AC4, AC6, AC7 and AC8 were already covered (`test_affected.py`, `test_rls.py`, `test_constraints.py`) and are not repeated.
- Recorded in spec.md, AC5: the OpenAPI document and its viewer (`/openapi.json`, `/docs`) are served without a token. They hold no data, phase 9 already generates the frontend types from the document, and the audit pins them as the only routes outside the document. Phase 13 may choose to switch them off in the production image; if so, update AC5 and `DOCUMENTATION` in the test.
- Corrected: the phase 6 note said `tests/test_listing.py` had become `tests/test_errors.py`, but the file was never renamed. It is now.
- For phases 11 and 12: no backend change. For phase 13: an endpoint added there (none is planned) must go into `ROUTES`.
- Nothing stubbed. No commit was made.

## Phase 9: Frontend scaffold, login and shell

Read: SPEC "UI" (Login, Shell, and the two closing paragraphs); "Auth".

Build
- `frontend/` with Vite, React, TypeScript, React Router, TanStack Query, Vitest and Testing Library.
- API types generated from the backend OpenAPI document, and one fetch wrapper that attaches the token and, on `401`, clears it and routes to login.
- Login screen (finisher picker), token in `sessionStorage`, app shell with finisher name, navigation and Sign out, placeholder pages for the other routes.
- Shared pieces every later screen uses: data table with loading, empty and error states, pagination control, search box, status badge that pairs color with text or an icon.

Not in this phase: any real data screen.

Done when
- A user can pick a finisher, land in the shell showing that finisher's name, reload and stay signed in, sign out and be returned to login.
- Component tests cover the three table states and the `401` redirect.
- `npm run lint`, `npm run typecheck` and `npm test` pass.

Hand-off (done 2026-12-08)
- Built: everything listed. 21 component tests pass; lint, type-check and the production build are clean. The four "Done when" behaviors were also checked by hand in Chrome against the real API.
- [frontend.md](frontend.md) is new and owns how the frontend is built: the API client, session handling, routes, shared components, design tokens and test helpers. Read it before phase 10.
- Versions: Vite 8, React 19, React Router 7, TanStack Query 5, Vitest 4. TypeScript is held at 5.9, the newest that `openapi-typescript` accepts. Type-safe calls use `openapi-fetch`.
- API types: `npm run gen:api` writes `src/api/schema.d.ts` from the backend app, with no server running. The committed file was generated while phase 5 was in progress, so it already has the flag endpoints as they stood then. Phases 5 to 7 should regenerate it when they finish; phase 10 must regenerate before using `/toys`.
- The app calls `/api/v1/...` on its own origin. In development Vite forwards `/api` to the backend (`API_PROXY_TARGET`), so the backend has no CORS configuration. Phase 13 must give the frontend container the same forwarding (for example nginx `location /api`), and serve `index.html` for unknown paths so a reload on `/toys` works.
- A `401` is handled in one place: the client clears the token, the route guard shows login, and the query cache is emptied. Screens do nothing about it. The cache is emptied on Sign out too, which is what AC25 needs.
- After a `401` or sign-out the user always lands on the dashboard at next sign-in, not on the page they were on: a detail URL holds one finisher's id and would be a `404` for another.
- Placeholders: Dashboard, Toys, Toy detail, Suppliers, Supplier detail, Affected toys and Flag history routes all exist and render "This screen is not built yet". Phases 10 to 12 replace the element in `src/routes.tsx`.
- Not built, left to the phase that first needs it: keeping `q` and `offset` in the URL, the boolean filter control, the dialog, number and money formatting helpers.
- Nothing in `backend/` was changed. No commit was made.

## Phase 10: Toys screens

Read: SPEC "UI" rows Toys and Toy detail.

Build
- Toys table with search, affected filter and pagination, all held in the URL.
- Toy detail: facts, then the BOM table with every source of every part, flagged sources highlighted with the flag reason, and the "alternate source available" note.

Done when
- Component tests cover a toy with no flagged parts, one with a flagged single-source part, and one with a flagged source plus a clean alternate.
- Search, filter and page survive a reload and the browser back button.

Hand-off (done 2026-12-08)
- Built: the Toys table (`src/pages/ToysPage.tsx`) and Toy detail (`src/pages/ToyDetailPage.tsx`), replacing their placeholders. 35 component tests pass (14 new); lint, type-check and the production build are clean. Both screens were also checked in Chrome against the real API as FIN-001 with `SUP-014` flagged (the AC17 case: `TOY-0032`, `PRT-0014`, alternate source `FAC-0113`).
- New shared pieces, all described in [frontend.md](frontend.md); phase 11 should use them for Suppliers instead of writing its own:
  - `useListParams(filterKey)` in `src/lib/listParams.ts` keeps `q`, `offset` and one yes/no filter in the URL. Suppliers calls it with `'flagged'`. `PAGE_SIZE` (50) is there too.
  - `BoolFilter` is the three-way select for a `true`/`false` API filter.
  - `formatMoney`, `formatNumber`, `formatDate` in `src/lib/format.ts`.
  - `DataTable` gained `rowClassName`, used to highlight flagged BOM rows.
- Query keys: the list is `['toys', 'list', {...}]` and the detail `['toys', 'detail', id]`. After a flag or unflag, phase 11 must invalidate `['toys']` (and its own supplier keys) so both screens refetch.
- The BOM table has one row per source, not per part. A part with several sources spans several rows; the part and quantity are drawn on the first row only and repeated as hidden text on the others for screen readers.
- Supplier and factory names in the BOM are plain text. Phase 11 can turn the supplier into a link to `/suppliers/:supplierId` once that screen exists. A part detail screen is not in the spec's UI table, so part codes are not links.
- A toy id that is unknown, foreign (`404`) or not a UUID (`422`) shows "Toy not found" with a link back to the list.
- `src/api/schema.d.ts` was regenerated from the backend as of phase 7; it now has every endpoint phases 11 and 12 call.
- The seeded FIN-001 has 36 toys, fewer than one page of 50, so paging cannot be seen in the dev data for that finisher; the component tests cover it with a 120-toy stub. Phase 13's end-to-end test should not expect a second page for FIN-001.
- The hand check left one cleared flag on `SUP-014` in FIN-001's flag history in the dev database (flagged, then unflagged). It affects nothing; a fresh seed removes it.
- Nothing in `backend/` was changed. No commit was made.

## Phase 11: Suppliers screens and flag dialog

Read: SPEC "UI" rows Suppliers and Supplier detail, and the dialog paragraph; D5, D6.

Build
- Suppliers table with search, flagged filter and pagination.
- Supplier detail with its factories table.
- One flag/unflag dialog used for both suppliers and factories: names the target, states how many toys use it, requires a non-blank reason before confirm enables, shows the server error if the call fails.
- After success, invalidate every query whose result depends on flags, so toys and supplier screens are correct without a reload.

Done when
- Component tests cover: confirm disabled for empty and whitespace-only reasons, successful flag, successful unflag, failed call.
- Flagging a supplier then opening a toy that uses it shows the toy as affected with no manual refresh.

Hand-off (done 2026-12-08)
- Built: the Suppliers table (`src/pages/SuppliersPage.tsx`), Supplier detail (`src/pages/SupplierDetailPage.tsx`) and the dialog (`src/components/FlagDialog.tsx`), replacing two placeholders. 55 component tests pass (20 new); lint, type-check and the production build are clean. Checked in Chrome against the real API as FIN-001: `SUP-001` flagged and unflagged through the dialog, 27 toys under `/toys?affected=true` while it was flagged.
- The dialog is the only caller of the four write endpoints. How to open it from a screen, and what it does on success and failure, is in [frontend.md](frontend.md), "The flag dialog". Phase 12 can open it from Flag history or the dashboard's active flags without change, if it wants an Unflag button there (the spec does not ask for one).
- After a flag or unflag the dialog calls `invalidateFlagDependent` (`src/api/queries.ts`), which invalidates `['toys']`, `['suppliers']`, `['affected-toys']`, `['flags']` and `['summary']`. Phase 12 must start its query keys with those last three names (for example `['affected-toys', 'list', {...}]`, `['flags', 'list', {...}]`, `['summary']`) and then needs no invalidation code of its own.
- Supplier detail links to `/affected-toys?supplier_id=<uuid>`, which is still a placeholder. Phase 12's screen must read `supplier_id` (and `factory_id`) from the query string.
- The supplier code in a toy's bill of materials is now a link to Supplier detail, as the phase 10 note suggested.
- UI wording chosen here and recorded in frontend.md, "Showing what is flagged": a supplier with no flag of its own but flagged factories reads "1 flagged factory"; a factory with no flag of its own under a flagged supplier reads "Covered by supplier flag". Nothing in spec.md changed.
- New shared pieces for phase 12: button variants `button--danger` and `button--small`, the `flag-line` "Flagged (date) by (user): (reason)" style, token `--scrim`, and `src/test/suppliers.ts` with builders for supplier, factory and full Flag bodies.
- The hand check left one more cleared flag in FIN-001's history in the dev database (on `SUP-001`). It affects nothing; a fresh seed removes it.
- Nothing in `backend/` was changed. Nothing stubbed. No commit was made.

## Phase 12: Affected toys, flag history and dashboard

Read: SPEC "UI" rows Affected toys, Flag history and Dashboard.

Build
- Affected toys: totals bar, table, expandable rows showing each path as `part → factory → supplier → flag` with alternate sources, filter by supplier or factory. The "affected toys" link on supplier detail lands here pre-filtered.
- Flag history: active and cleared flags with who, when and why.
- Dashboard: summary tiles, the five affected toys with the highest revenue at risk, active flags. Replaces the phase 9 placeholder home.

Done when
- Component tests cover trace rendering for a single path, several paths on one toy, a path with two flags, and a path with an alternate source.
- With no flags, each of the three screens shows its empty state rather than a blank area.
- No placeholder page from phase 9 remains.

Hand-off (done 2026-12-08)
- Built: Affected toys (`src/pages/AffectedToysPage.tsx`), Flag history (`src/pages/FlagsPage.tsx`) and the Dashboard (`src/pages/DashboardPage.tsx`). `PlaceholderPage` is deleted; every route renders a real screen. 74 component tests pass (19 new); lint, type-check and the production build are clean. Checked in Chrome against the real API as FIN-001 with `SUP-014` and its factory `FAC-0064` flagged: 24 affected toys, `TOY-0032` showing a two-flag path with alternate source `FAC-0113` and a path with no alternate; the supplier link landing pre-filtered; the factory filter narrowing to 12 toys; then the empty states of the Dashboard and Affected toys after both flags were cleared. Flag history's empty state is covered by its component test only, because the dev database already holds cleared flags.
- The trace is `TracePaths` (`src/components/TracePaths.tsx`): one line per path, four steps in the order part, factory, supplier, flag, then the alternate sources or "No alternate source". The four "Done when" cases are in `pages/AffectedToysPage.test.tsx`.
- New shared pieces, all described in [frontend.md](frontend.md): `DataTable` takes `expandedRow` for a row that opens; `SelectFilter` is a labelled select for an id filter; `useIdParams` keeps `supplier_id` and `factory_id` in the URL; `useListParams()` can be called with no yes/no filter; `supplierDetailQuery` in `src/api/queries.ts` is shared by Supplier detail and the factory filter.
- Choices made here where the spec's UI table is silent, recorded in frontend.md, "The three flag screens". Nothing in spec.md changed.
  - Affected toys: the factory filter offers the factories of the chosen supplier, so a supplier is picked first. A link with `factory_id` alone still works. The supplier list is one call with `limit=200`; `toy_data/suppliers.csv` has 50 suppliers in all, and FIN-001 has 49.
  - Flag history has the `active` filter and the `q` search the API offers, both in the URL. It has no Unflag button; unflagging stays on Supplier detail.
  - Dashboard: active flags shows the 10 newest and says so when there are more, with a link to Flag history.
- Dates are the UTC day (`formatDate`), as everywhere else. Flag history does not show the time of day.
- For phase 13's Playwright journey: the trace toggle is a button named "Show trace for TOY-0032" (then "Hide trace for ..."), the opened trace is a list named "Trace paths for TOY-0032", the totals are the `dl` labelled "Totals", and the dashboard tiles the `dl` labelled "Summary figures". With no flags the dashboard says "Nothing is flagged, so no toy is at risk."
- `src/auth/session.test.tsx` no longer counts requests after sign-in, because the dashboard now makes its own; it checks that `/me` is not called.
- The hand check left two more cleared flags in FIN-001's history in the dev database (on `SUP-014` and `FAC-0064`). They affect nothing; a fresh seed removes them.
- Nothing in `backend/` was changed. Nothing stubbed. No commit was made.

## Phase 13: Full compose stack, end-to-end tests, README

Read: D19; AC24 to AC26.

Build
- Dockerfiles for backend and frontend. `docker compose up` starts the database, runs migrations and the seed as the owner role, then serves the API as `fairtoy_app` and the built SPA.
- Playwright suite in `e2e/` against the compose stack: the AC24 journey, and AC25 (sign in as a second finisher and see none of the first one's flags or affected toys).
- `README.md`: a short page on how to run the project, and nothing more. How to test is in [development.md](development.md); decisions, trade-offs and limits stay in spec.md ("Decisions", "Non-goals"); what comes next is under [Later](#later). (Changed on 2026-12-08 at the owner's request: the README was first planned to repeat all of these.)

Done when
- AC26 passes from a fresh clone with no volumes and no manual steps.
- AC24 and AC25 pass in Playwright.
- One documented command runs each suite: backend, frontend, end-to-end.
- Every AC in spec.md is covered by a named test; development.md lists the mapping.

Hand-off (done 2026-12-08)
- Built: `backend/Dockerfile`, `frontend/Dockerfile` with `frontend/nginx.conf`, the four-service `docker-compose.yml`, the Playwright suite in `e2e/`, and `README.md`. How the stack fits together is in [development.md](development.md), "The whole stack".
- AC26 was checked from nothing: a second compose project with no volume and its own newly built images (`docker compose -p fairtoy-fresh up -d --build --wait` on spare ports) came up with the database healthy, `migrate` exited 0 after seeding 8 finishers, the API healthy and the app served; the Playwright suite passed against it; then it was removed with its volume. The same run on the existing dev volume also passes: `migrate` finds the schema at head and the data seeded, and changes nothing.
- All suites pass: 628 backend tests, 74 frontend component tests, 3 end-to-end tests. `ruff`, `eslint` and both type-checks are clean.
- The `api` container gets the app role's credentials only; the owner's password is given to `migrate` alone. The API is not published on the host: it is reached through `web` at `/api`.
- Answers to earlier hand-offs. `JWT_SECRET`: compose passes the variable to `api` and falls back to the development value, so that `docker compose up` needs no setup (AC26); anything shared or deployed must set it, as development.md says. The OpenAPI document and its viewer stay on in the image, as AC5 allows; nothing in spec.md changed.
- The end-to-end tests run against the dev database and clear the active flags of `FIN-001` and `FIN-004` before and after each test. They leave cleared flags in those two histories.
- `stack.spec.ts` adds a named test for AC26 beyond what this phase listed, so that every AC has one.
- The README is deliberately short (see Build above). The AC-to-test table is in development.md, "Acceptance criteria and their tests".
- Nothing in `backend/app/` or `frontend/src/` was changed. Nothing stubbed. No commit was made.

---

## Later

Named in spec.md as planned but outside this roadmap. Each needs its own spec pass before it is broken into phases.

- Create, edit and delete for toys and BOM lines.
- Graph visualization of a toy's supply chain with flagged paths highlighted.

Not planned at all: see "Non-goals" in spec.md.
