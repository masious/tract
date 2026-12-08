## Context
The toy industry has four types of companies:
- Retailers sell toys to the public; 
- Finishers build packaged, finished toys for retailers; 
- Suppliers are contract manufacturers that produce toy parts across multiple factories;
- and Basic Materials companies extract and sell raw materials to suppliers.

Retailers won't sell toys produced using child labor. If a Finisher's supplier is found to use child labor, the Finisher halts all orders from that supplier until the affected toys are recalled.

Our company, FairToy, is building a SaaS platform for Finishers to input their suppliers, parts, and toys, flag a supplier for child labor, and see which toys are affected.

## Problem
Finishers need a dashboard in order to:
- See their toys and the relation between toys, parts, and suppliers
- Flag a supplier as using child labor
- See which toys are affected, traceable from the toy back through the parts to the flagged supplier

A user belongs to a Finisher and must only see and act on that Finisher's data. Their data should be seeded from finishers.csv.

The attached toy_data.zip contains six CSV files, shaped like something exported from a customer's systems: messy, flat, and potentially redundant.

- finishers.csv: FairToy's customers
- suppliers.csv: Contract manufacturers
- factories.csv: Supplier sites
- parts.csv: Parts, and where each one is manufactured
- toys.csv: Finished toys
- bill_of_materials.csv: Which parts go into which toys, and in what quantity

You're free to transform, normalize, or restructure this data however you see fit, and to decide some of it isn't relevant.

## Out Of Scope
Sign-up, password reset, roles, third-party auth providers, sophistication of the login flow.
deployment and infrastructure, real-time updates/websockets/streaming, alerting/email/notifications.

## Decisions
Outcome of the spec interview. Each one is a deliberate choice, not a default.

| # | Topic | Decision |
|---|---|---|
| D1 | Flag visibility | Per finisher. A flag raised by Finisher A is invisible to Finisher B, even for the "same" real-world supplier. |
| D2 | Flag target | A supplier **or** a single factory. |
| D3 | Flag rules | Supplier flag cascades to every part source at any of its factories. Factory flag hits only part sources at that factory. Both kinds can be active at once and are independent: clearing a supplier flag leaves its factory flags active. |
| D4 | Flag lifecycle | Flag and unflag, full history kept (who, when, why, for both actions). No recall workflow. |
| D5 | Flag input | Reason text is **required** for both flag and unflag. |
| D6 | Repeated actions | Idempotent. Flagging an already-flagged target returns the existing active flag unchanged (the new reason is discarded). Unflagging a target with no active flag is a successful no-op. |
| D7 | Duplicate `part_id` | A part is multi-sourced: one part, many (factory, unit cost) sources. |
| D8 | "Affected" | A toy is affected if **any** source of **any** of its parts is hit by an active flag. If the part also has a source that is not hit, the trace shows it as a clean alternate source. No separate "at risk" status. |
| D9 | Duplicate `toy_id` | Each finisher gets its own toy row; both receive a copy of that `toy_id`'s BOM lines. |
| D10 | Catalog ownership | Suppliers, factories, parts and part sources are copied per finisher. No row is shared between tenants. |
| D11 | Seed pruning | A finisher gets only what its BOMs reach: parts used by its toys, the sources of those parts, and the factories and suppliers behind those sources. |
| D12 | Write scope | Phase 1 is read-only plus flag/unflag. |
| D13 | Financial columns | All kept. Affected views show units per year and annual revenue at risk. |
| D14 | Identifiers | UUID primary keys in URLs. The CSV id is kept as `code`, unique per finisher, and shown in the UI. |
| D15 | Lists | Limit/offset pagination with total, `q` search on code and name, boolean status filters. |
| D16 | Auth | Pick-a-finisher login, no password. One seeded user per finisher. |
| D17 | Stack | FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL 16 with Row-Level Security. React, Vite, TypeScript SPA. |
| D18 | UI shape | Tables with drill-down trace. |
| D19 | Deliverable | `docker compose up` runs everything. Backend tests against real Postgres, frontend component tests, Playwright end-to-end. |

## Source Data Findings
Measured on the supplied CSVs; these drive the model and the seed.

| File | Rows | Finding |
|---|---|---|
| finishers.csv | 8 | Clean. |
| suppliers.csv | 50 | Clean. `SUP-038` has no factories and no parts. |
| factories.csv | 231 | 46 factories make no part. 6 have blank `address_line` and `city` (5 of them are used by parts). 27 factory names are not unique. |
| parts.csv | 422 | 400 distinct `part_id`. 22 ids appear twice, each time with a different supplier, factory and unit cost. `parts.supplier_id` always equals the factory's supplier, so it is redundant. Only 18 distinct part names, so the name does not identify a part. |
| toys.csv | 305 | 300 distinct `toy_id`. 5 ids appear twice under two different finishers with different price and volume: TOY-0028 (FIN-004, FIN-008), TOY-0036 (FIN-004, FIN-008), TOY-0092 (FIN-001, FIN-004), TOY-0108 (FIN-006, FIN-007), TOY-0270 (FIN-002, FIN-008). |
| bill_of_materials.csv | 10,463 | No duplicate (toy, part) pairs, quantities are integers 1 to 12. Keyed by `toy_id` only, so it cannot tell the two owners of a duplicated toy apart. |

No orphaned references in any file. Every toy has a BOM (18 to 50 parts) and every part is used by some toy. All 49 active suppliers are used by all 8 finishers.

## Assumptions
- The 22 repeated `part_id`s are real dual sourcing, not export noise (D7).
- The 5 repeated `toy_id`s are two finishers each selling their own version of a toy that happens to share an id and a BOM (D9).
- A finisher does not know which source a given unit of a multi-sourced part came from, so any flagged source taints the toy (D8).
- Suppliers have no multi-tier structure in this data. Basic Materials companies are not modelled.
- Annual revenue at risk is `retail_price_usd × units_per_year`. The total counts each affected toy once, however many paths lead to it.
- One user per finisher is enough to demonstrate "a user belongs to a Finisher". All users of a finisher see the same flags.
- Money is USD only, stored as `NUMERIC`, serialized as decimal strings.
- Blank address and city are stored as `NULL` and shown as a dash.
- Seed data is trusted: no cleaning of names, no fuzzy matching of duplicate factory names.

## Data Model
PostgreSQL 16. Every table has `id UUID` as primary key. Tables marked **T** are tenant tables: they carry `finisher_id`, are under Row-Level Security, and have `UNIQUE (finisher_id, id)` so children can reference them with a composite foreign key. That makes it impossible for a row to point at another finisher's row, even if application code is wrong.

| Table | T | Columns | Constraints |
|---|---|---|---|
| `finishers` | | `code`, `name`, `hq_country` | `UNIQUE (code)` |
| `users` | | `finisher_id`, `display_name` | FK to `finishers`; `UNIQUE (finisher_id, id)` so `flags` can reference a user together with its finisher |
| `suppliers` | T | `code`, `name`, `hq_country` | `UNIQUE (finisher_id, code)` |
| `factories` | T | `supplier_id`, `code`, `name`, `address_line` null, `city` null, `country` | `UNIQUE (finisher_id, code)`; FK `(finisher_id, supplier_id)` |
| `parts` | T | `code`, `name` | `UNIQUE (finisher_id, code)` |
| `part_sources` | T | `part_id`, `factory_id`, `unit_cost_usd` | `UNIQUE (part_id, factory_id)`; composite FKs to `parts` and `factories` |
| `toys` | T | `code`, `name`, `retail_price_usd`, `units_per_year` | `UNIQUE (finisher_id, code)` |
| `bom_lines` | T | `toy_id`, `part_id`, `quantity` | `UNIQUE (toy_id, part_id)`; `quantity > 0`; composite FKs to `toys` and `parts` |
| `flags` | T | `supplier_id` null, `factory_id` null, `reason`, `flagged_by`, `flagged_at`, `cleared_reason` null, `cleared_by` null, `cleared_at` null | composite FKs `(finisher_id, supplier_id)`, `(finisher_id, factory_id)`, `(finisher_id, flagged_by)` and `(finisher_id, cleared_by)` to `suppliers`, `factories` and `users`; exactly one of `supplier_id`, `factory_id` is set; `reason` not blank (must contain a non-whitespace character); the three `cleared_*` columns are all null or all set; `cleared_reason`, when set, not blank; partial unique index on `supplier_id` where `cleared_at IS NULL`, and the same on `factory_id` |

Notes
- `part_sources` has no `supplier_id`: the supplier is reached through the factory.
- A flag is **active** while `cleared_at IS NULL`. Flag rows are never updated except to clear them, and never deleted.
- The partial unique indexes guarantee at most one active flag per target and make D6 safe under concurrent requests.
- "Affected" is always computed by query, never stored.

### Trace
A trace path is `toy → bom_line → part → part_source → factory → supplier`, ending at an active flag on either the factory or the supplier. One toy can have many paths. A part source hit by both a factory flag and a supplier flag yields one path listing both flags.

### Tenant isolation
Two layers, both required.

1. **Application.** Every request resolves the user from the token and the finisher from the user. Nothing in a request body, path or query string can select a finisher.
2. **Database.** Tenant tables have `ENABLE` and `FORCE ROW LEVEL SECURITY` with one policy for all commands: `finisher_id = NULLIF(current_setting('app.finisher_id', true), '')::uuid`, used for both `USING` and `WITH CHECK`.
   - The API connects as role `fairtoy_app`: not the table owner, not superuser, no `BYPASSRLS`.
   - Each request runs in one transaction that first calls `set_config('app.finisher_id', <id>, true)`. The setting is transaction-local, so it cannot leak through the connection pool.
   - With the setting absent the policy matches nothing: the system fails closed. The `NULLIF` covers a pooled connection that served a request before: PostgreSQL leaves an expired transaction-local setting as an empty string, not as absent, and that must also match nothing rather than fail the cast.
   - `fairtoy_app` may `SELECT` every table, `INSERT` into `flags`, and `UPDATE` only the three `cleared_*` columns of `flags`. It has no other write privilege and no `DELETE`, so the database itself enforces that a flag is only ever cleared.
   - Migrations and the seed run as a separate owner role. `FORCE` puts the owner under the policy too, so the seed sets `app.finisher_id` for each finisher it loads.
   - `finishers` and `users` are not under RLS because login must read them before a tenant is known. `users` is never listed by the API.

### Seed
An idempotent command run at container start, inside one transaction, skipped when `finishers` is not empty.

For each finisher in finishers.csv:
1. Create the finisher and one user named `<finisher name> user`.
2. Create a toy for each toys.csv row with that `finisher_id`.
3. Create a BOM line for every bill_of_materials.csv row of those `toy_id`s.
4. Create a part for each distinct `part_id` in those BOM lines.
5. Create a part source for each parts.csv row of those parts.
6. Create the factories those sources name, then the suppliers that own them.

Dropped as irrelevant: factories with no part, supplier `SUP-038`, and `parts.supplier_id`.

The seed creates no flags. A part's name is taken from its first parts.csv row. If a file or column is missing, or a row refers to an id that does not exist, the seed stops with an error and writes nothing.

Expected row counts after seeding:

| Finisher | Toys | BOM lines | Parts | Part sources | Factories | Suppliers |
|---|---|---|---|---|---|---|
| FIN-001 | 36 | 1,231 | 381 | 402 | 185 | 49 |
| FIN-002 | 40 | 1,347 | 388 | 410 | 185 | 49 |
| FIN-003 | 37 | 1,343 | 378 | 399 | 182 | 49 |
| FIN-004 | 42 | 1,519 | 391 | 413 | 185 | 49 |
| FIN-005 | 35 | 1,247 | 382 | 403 | 182 | 49 |
| FIN-006 | 37 | 1,329 | 390 | 411 | 185 | 49 |
| FIN-007 | 36 | 1,172 | 376 | 398 | 181 | 49 |
| FIN-008 | 42 | 1,460 | 393 | 414 | 184 | 49 |
| Total | 305 | 10,648 | 3,079 | 3,250 | 1,469 | 392 |

## API Contract
JSON over HTTP, base path `/api/v1`, described by the generated OpenAPI document.

Conventions
- Auth: `Authorization: Bearer <JWT>` on everything except the two public endpoints and `/health`. HS256, 8 hour expiry, `sub` is the user id. The token carries no finisher: the finisher is looked up from the user on every request.
- Errors: `{"detail": "..."}`, where `detail` is always one string, for validation failures and unexpected server errors too. `401` missing, invalid or expired token, or a token whose user does not exist; every `401` has the same body, `{"detail": "Not authenticated"}`, and a `WWW-Authenticate: Bearer` header. `404` unknown id **or an id that belongs to another finisher**; the two are indistinguishable. `422` validation failure, with `detail` naming the field, for example `limit: Input should be less than or equal to 200`.
- Lists: `limit` (default 50, min 1, max 200), `offset` (default 0), `q` (case-insensitive substring on `code` and `name`). `q` is literal text, at most 100 characters: `%` and `_` are not wildcards, and a blank `q` filters nothing. Response is `{"items": [...], "total": n, "limit": n, "offset": n}`, where `total` counts the whole filtered result. Default order is `code` ascending.
- Money is a decimal string, timestamps are ISO 8601 UTC.

### Auth
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/auth/finishers` | public | Finishers for the login picker: a plain array of `{"id", "code", "name"}` ordered by `code`, not paginated. |
| POST | `/auth/login` | public | Body `{"finisher_id"}` (the finisher's UUID). Signs in as that finisher's user. Returns `{"access_token", "token_type": "bearer", "user", "finisher"}`. `404` for an unknown finisher. |
| GET | `/me` | bearer | Current `{"user", "finisher"}`. |

`user` is `{"id", "display_name"}` and `finisher` is `{"id", "code", "name"}`, in both responses.

### Read
| Method | Path | Purpose |
|---|---|---|
| GET | `/summary` | Tiles for the dashboard home. Takes no parameters. |
| GET | `/toys` | List. Extra filter `affected=true\|false`. |
| GET | `/toys/{id}` | Toy with its full BOM and every source of every part. |
| GET | `/parts` | List. Extra filter `flagged=true\|false` (any source hit). |
| GET | `/parts/{id}` | Part with its sources and the toys that use it. |
| GET | `/suppliers` | List. Extra filter `flagged=true\|false` (supplier flag, or any of its factories flagged). |
| GET | `/suppliers/{id}` | Supplier with its factories. |
| GET | `/affected-toys` | Affected toys with their trace paths. A list with the usual envelope, `limit`, `offset` and `q` (toy code and name), plus `totals`. Optional `supplier_id` or `factory_id` narrows to paths through that target. `sort=code` (default) or `sort=revenue`. Details under "Affected toys and summary" below. |
| GET | `/flags` | Flag history, active and cleared, newest first (by `flagged_at`). A list with the usual envelope, `limit` and `offset`. Filters, combined with AND: `active=true\|false`; `supplier_id`, flags on that supplier **or on any of its factories**; `factory_id`, flags on that factory. An id that matches nothing gives an empty list, not `404`. `q` searches the code and name of the flagged target itself (the factory for a factory flag, the supplier for a supplier flag). |

Shapes

```jsonc
// GET /summary
{
  "toy_count": 36, "affected_toy_count": 27,
  "supplier_count": 49,
  "flagged_supplier_count": 1,  // suppliers with an active flag on the supplier itself
  "flagged_factory_count": 0,   // factories with an active flag of their own
  "units_per_year_at_risk": 46148706, "annual_revenue_at_risk_usd": "2314319683.26"
}

// Toy, as a list item
{
  "id": "uuid", "code": "TOY-0092", "name": "Comet Fort",
  "retail_price_usd": "12.27", "units_per_year": 860078, "annual_revenue_usd": "10553157.06",
  "part_count": 47, "affected": true, "flagged_part_count": 2
}

// GET /toys/{id} adds
"bom": [{
  "part": {"id": "uuid", "code": "PRT-0014", "name": "axle assembly"},
  "quantity": 4,
  "affected": true,
  "has_clean_alternate": true,
  "sources": [{
    "id": "uuid", "unit_cost_usd": "1.57",
    "factory":  {"id": "uuid", "code": "FAC-0064", "name": "...", "city": "...", "country": "..."},
    "supplier": {"id": "uuid", "code": "SUP-014", "name": "..."},
    "flags": [{"id": "uuid", "target": "supplier", "reason": "...", "flagged_at": "..."}]
  }]
}]

// Part, as a list item
{
  "id": "uuid", "code": "PRT-0014", "name": "axle assembly",
  "source_count": 2, "toy_count": 1,
  "flagged": true,              // any source hit: the same thing a BOM line calls "affected"
  "has_clean_alternate": true
}

// GET /parts/{id} adds
"sources": [ /* the same objects as bom[].sources in GET /toys/{id} */ ],
"toys": [{"toy": {"id": "uuid", "code": "TOY-0032", "name": "Willow Pony"}, "quantity": 11}]

// Supplier, as a list item
{
  "id": "uuid", "code": "SUP-001", "name": "Orient Components", "hq_country": "Poland",
  "factory_count": 5, "part_count": 10,
  "toy_count": 27,            // toys using this supplier: what a flag would affect
  "active_flag": null,        // or a Flag: the active flag on the supplier itself, never one on a factory
  "flagged_factory_count": 0  // its factories that carry an active flag of their own
}

// GET /suppliers/{id} adds
"factories": [{
  "id": "uuid", "code": "FAC-0003", "name": "...", "address_line": null, "city": null, "country": "Malaysia",
  "part_count": 2, "toy_count": 5, "active_flag": null
}]

// GET /affected-toys
{
  "items": [{
    "toy": { /* Toy list item */ },
    "paths": [{
      "part": {"id": "uuid", "code": "PRT-0014", "name": "axle assembly"},
      "quantity": 4,
      "source_id": "uuid",
      "factory":  {"id": "uuid", "code": "FAC-0064", "name": "..."},
      "supplier": {"id": "uuid", "code": "SUP-014", "name": "..."},
      "flags": [ /* one or two Flag objects that hit this source, oldest first */ ],
      "alternate_sources": [{"source_id": "uuid", "factory": {...}, "supplier": {...}}]  // [] when the part has none
    }]
  }],
  "total": 27, "limit": 50, "offset": 0,
  "totals": {"toy_count": 27, "units_per_year": 46148706, "annual_revenue_usd": "2314319683.26"}
}

// Flag
{
  "id": "uuid", "target": "supplier",               // or "factory"
  "supplier": {"id": "uuid", "code": "SUP-001", "name": "..."},   // always set: the flagged supplier, or the owner of the flagged factory
  "factory": null,                                    // {"id", "code", "name"} when target is "factory"
  "reason": "...", "flagged_by": {"id": "uuid", "display_name": "..."}, "flagged_at": "...",
  "cleared_reason": null, "cleared_by": null, "cleared_at": null,
  "active": true
}
```

`totals` in `/affected-toys` covers the whole filtered result, not just the current page.

Affected toys and summary
- `/affected-toys` lists the toys with at least one trace path, one item per toy. `total` and `totals.toy_count` are the same number. `totals` counts each toy once, however many paths lead to it, and is `0`, `0` and `"0.00"` when nothing matches.
- One path per hit source of a BOM part. `paths` is ordered by part code, then factory code; a path's `flags` are oldest first; `alternate_sources` are the sources of the same part that no active flag hits, by factory code.
- `supplier_id` keeps the paths whose factory belongs to that supplier, whether the source is hit by a supplier flag or by a factory flag; `factory_id` keeps the paths through that factory. Given together they combine with AND. Toys left with no path drop out, and `total` and `totals` follow. An id that matches nothing, or belongs to another finisher, gives an empty list, not `404`.
- A filter narrows `paths` only. `toy` is always the whole Toy list item (its `flagged_part_count` still counts every flagged part), and `alternate_sources` still means "not hit by any flag".
- `sort=code` (default) orders by toy code ascending. `sort=revenue` orders by `annual_revenue_usd` descending, ties by code; the dashboard reads its top five with `sort=revenue&limit=5`. Any other value is `422`.
- `/summary`: `affected_toy_count`, `units_per_year_at_risk` and `annual_revenue_at_risk_usd` equal the unfiltered `/affected-toys` totals. `flagged_supplier_count` and `flagged_factory_count` count the active flags of each kind, so a supplier with only a flagged factory is not a flagged supplier here (unlike the `/suppliers` `flagged` filter).

Computed fields
- A source is **hit** when an active flag is on its factory or on that factory's supplier (D3).
- `affected` (toy, BOM line) and `flagged` (part) are true when at least one source is hit. `flagged_part_count` counts the BOM parts with a hit source.
- `has_clean_alternate` is true only when the part has a hit source **and** a source that is not hit. It is `false` for a part that is not affected, single-sourced, or hit on every source.
- `toy_count` and `part_count` on a supplier or factory count what uses it whether or not anything is flagged, so `toy_count` is what a flag would affect.
- `sources[].flags` is a short form of each active flag that hits the source (none, one or two, oldest first); the full Flag is in `/flags` and in `/affected-toys` paths.
- `annual_revenue_usd` is `retail_price_usd × units_per_year`.

Order inside a detail response: `bom` by part code, `sources` by factory code, a part's `toys` by toy code, a supplier's `factories` by code. None of them is paginated.

A detail `{id}` that is unknown or belongs to another finisher is `404` with `{"detail": "Toy not found"}`, `"Part not found"` or `"Supplier not found"`; one that is not a UUID is `422`.

### Write
| Method | Path | Body | Result |
|---|---|---|---|
| POST | `/suppliers/{id}/flag` | `{"reason"}` | `201` with the new Flag. `200` with the existing Flag if one is already active. |
| POST | `/suppliers/{id}/unflag` | `{"reason"}` | `200` with the cleared Flag. `200` with `null` if none was active. |
| POST | `/factories/{id}/flag` | `{"reason"}` | Same as supplier. |
| POST | `/factories/{id}/unflag` | `{"reason"}` | Same as supplier. |

`reason` is trimmed, then must be 1 to 1000 characters, otherwise `422`. The `404` for an unknown or foreign id is `{"detail": "Supplier not found"}` or `{"detail": "Factory not found"}`, by route; an `{id}` that is not a UUID is `422`. A request with both a bad token and a bad body gets the `401`.

Flagging again after a flag was cleared creates a new Flag (`201`); the cleared one stays in the history. Unflagging one target never touches a flag on another (D3).

## UI
React SPA. The token lives in `sessionStorage`. A `401` from any call returns the user to the login screen.

| Screen | Content |
|---|---|
| Login | Finisher dropdown and a Continue button. |
| Shell | Finisher name, navigation, Sign out. |
| Dashboard | Summary tiles, the 5 affected toys with the highest revenue at risk, active flags. |
| Toys | Table: code, name, price, units per year, parts, status badge. Search and affected filter. |
| Toy detail | Toy facts, then the BOM table: part, quantity, and for each source the factory, supplier and unit cost. Flagged sources are highlighted with the flag reason. A part with a flagged source and a clean one shows "alternate source available". |
| Suppliers | Table: code, name, country, factories, parts, toys using, status. Search and flagged filter. |
| Supplier detail | Supplier facts and Flag or Unflag button. Factories table with a Flag or Unflag button per row. Link to the affected toys for this supplier. |
| Affected toys | Totals bar (toys, units per year, revenue at risk). Table of affected toys; each row expands to its trace paths as `part → factory → supplier → flag`, with alternate sources noted. Filter by supplier or factory. |
| Flag history | All flags, active and cleared, with who, when and why. |

Flag and Unflag open a dialog that names the target, states how many toys use it, and requires a reason before the confirm button enables. After success, affected data is refetched.

Every table has a loading state, an empty state and an error state. Status is never conveyed by color alone.

## Acceptance Criteria
API must enforce data isolation.

Isolation
- AC1. With a FIN-001 token, every list endpoint returns only FIN-001 rows, and totals match the seed table above.
- AC2. With a FIN-001 token, `GET`, flag and unflag on the id of a FIN-004 toy, part, supplier or factory return `404`, with a body identical to that of a random unknown UUID.
- AC3. No request parameter, header or body field other than the bearer token changes which finisher's data is returned.
- AC4. After FIN-001 flags its `SUP-001`, FIN-004's `/summary`, `/suppliers`, `/affected-toys` and `/flags` are unchanged.
- AC5. Every endpoint except `/auth/finishers`, `/auth/login` and `/health` returns `401` without a valid token. `/health` returns no data: it only reports that the database is reachable. The generated OpenAPI document and its viewer (`/openapi.json`, `/docs`) are also served without a token: they describe the API and hold no data.
- AC6. Connected as `fairtoy_app` with `app.finisher_id` unset, `SELECT count(*)` on each tenant table returns 0.
- AC7. Connected as `fairtoy_app` with `app.finisher_id` set to FIN-001: selecting sees only FIN-001 rows; inserting or updating a row with another `finisher_id` fails.
- AC8. Inserting a row whose foreign key points at another finisher's row fails on the composite foreign key, even as the owner role.

Seed
- AC9. Row counts per finisher equal the seed table. No part-less factory and no `SUP-038` exists for any finisher.
- AC10. `TOY-0092` exists once for FIN-001 (price 12.27) and once for FIN-004 (price 12.36), with identical BOM part codes and quantities and different UUIDs.
- AC11. `PRT-0235` in FIN-002 has two sources: `FAC-0008` of `SUP-002` at 4.18 and `FAC-0104` of `SUP-022` at 4.40.
- AC12. Running the seed twice changes nothing.

Flagging and trace
- AC13. As FIN-001 with no flags, `/affected-toys` is empty and `/summary` shows zero at risk.
- AC14. As FIN-001, flagging `SUP-001` yields 27 affected toys, 46,148,706 units per year and 2,314,319,683.26 USD revenue at risk, in both `/summary` and `/affected-toys` totals.
- AC15. As FIN-001 with only factory `FAC-0007` flagged, 12 toys are affected; with only `FAC-0003`, 5.
- AC16. Every path returned by `/affected-toys` is real: the toy has that part in its BOM, the part has that source, the source's factory belongs to that supplier, and a listed flag is active on that factory or supplier.
- AC17. As FIN-001, flagging `SUP-014` makes `TOY-0032` affected through `PRT-0014`, and that path lists the `SUP-024` / `FAC-0113` source as an alternate.
- AC18. With `SUP-001` and its factory `FAC-0007` both flagged, a path through `FAC-0007` lists both flags, and the affected toy count is still 27. Unflagging `SUP-001` leaves 12 affected.
- AC19. Unflagging restores the previous affected set exactly, and the flag remains in `/flags` with `cleared_by`, `cleared_at` and `cleared_reason` set.
- AC20. Flagging an already-flagged target returns `200` and the original flag with its original reason; only one active flag exists. Two concurrent flag requests produce exactly one active flag and no `5xx`.
- AC21. Unflagging an unflagged target returns `200` with `null` and writes nothing.
- AC22. A missing, empty or whitespace-only `reason` returns `422` and writes nothing.

Lists
- AC23. `limit`, `offset`, `q` and the status filters behave as described, `total` reflects the filtered set, and `limit` above 200 returns `422`.

UI and delivery
- AC24. A user can sign in as a finisher, open a toy and see its parts, factories and suppliers, flag a supplier with a reason, see the affected toys with trace paths, and unflag it.
- AC25. After signing out and in as a different finisher, none of the first finisher's flags or affected toys are shown.
- AC26. `docker compose up` on a clean machine yields a migrated, seeded, working app with no manual steps.

### Verification
| Layer | Tool | Covers |
|---|---|---|
| Database and API | pytest against real Postgres, API connected as `fairtoy_app` | AC1 to AC23 |
| Frontend components | Vitest and Testing Library | Flag dialog validation, trace rendering, table states |
| End to end | Playwright against the compose stack | AC24, AC25 |

## Non-goals
Phase 1 does not include:
- Creating or editing toys, parts, suppliers, factories or BOM lines (planned: CRUD for toys and BOM).
- Graph visualization of the supply chain (planned).
- Recall tracking, order halting, or any per-toy remediation status.
- Flags shared between finishers or verified by FairToy.
- Flag reasons other than child labor, evidence attachments, or approval steps.
- Passwords, roles, multiple users per finisher, user management.
- CSV upload or re-import through the app.
- Multi-tier supply chains and Basic Materials companies.
- Export, reporting, internationalization, mobile-specific layouts.

## Open Questions?
None block phase 1. Each has a working assumption above.

1. Are the repeated `part_id`s really dual sourcing? If they are export errors, D7 and D8 collapse to one source per part.
2. Are the repeated `toy_id`s the same product sold by two finishers, or an id collision between unrelated exports? Either way D9 holds, but it changes whether BOMs should be allowed to diverge.
3. Should a toy with a clean alternate source rank lower than one with no alternative? Currently both are simply "affected".
4. Should FairToy be able to publish a verified flag to every finisher using that supplier? This conflicts with D1 and D10 and would need a shared supplier identity.
5. Does "until the affected toys are recalled" imply the product should track recall completion per toy?
6. Is revenue at risk the right impact measure, or do finishers care more about units, or about cost of the affected parts?
