"""Handles on the seeded data, plus the few flags the seed cannot produce.

The test database is seeded once per run from `toy_data/` (fixture `seeded`).
Tests reach rows through a `Tenant`: the ids of one finisher's rows by code.

`two_tenants` is the pair used by the isolation and constraint tests:

    a = FIN-001, b = FIN-004

Both own a copy of every code those tests name, with different UUIDs:

    SUP-001 ─┬ FAC-0003
             └ FAC-0007
    SUP-002 ── FAC-0008
    PRT-0001 ── made at FAC-0075 only; not in TOY-0092's BOM
    PRT-0002 ── not in TOY-0092's BOM
    PRT-0006 ── in TOY-0092's BOM
    TOY-0092 ── the one toy_id FIN-001 and FIN-004 both have (D9)

The seed creates no flags, so `two_tenants` adds two per finisher and removes
them when its module ends:

    one active on SUP-001, one cleared on FAC-0003.
    Unflagged targets left for tests to use: SUP-002, FAC-0007, FAC-0008.
"""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import Flag

# Expected rows per finisher after seeding: the table in docs/spec.md, "Seed".
SEED_ROWS = {
    "FIN-001": {"toys": 36, "bom_lines": 1231, "parts": 381, "part_sources": 402},
    "FIN-002": {"toys": 40, "bom_lines": 1347, "parts": 388, "part_sources": 410},
    "FIN-003": {"toys": 37, "bom_lines": 1343, "parts": 378, "part_sources": 399},
    "FIN-004": {"toys": 42, "bom_lines": 1519, "parts": 391, "part_sources": 413},
    "FIN-005": {"toys": 35, "bom_lines": 1247, "parts": 382, "part_sources": 403},
    "FIN-006": {"toys": 37, "bom_lines": 1329, "parts": 390, "part_sources": 411},
    "FIN-007": {"toys": 36, "bom_lines": 1172, "parts": 376, "part_sources": 398},
    "FIN-008": {"toys": 42, "bom_lines": 1460, "parts": 393, "part_sources": 414},
}
for _code, _factories in zip(SEED_ROWS, (185, 185, 182, 185, 182, 185, 181, 184), strict=True):
    SEED_ROWS[_code] |= {"factories": _factories, "suppliers": 49}

SEED_TOTALS = {
    "toys": 305,
    "bom_lines": 10648,
    "parts": 3079,
    "part_sources": 3250,
    "factories": 1469,
    "suppliers": 392,
}

TENANT_A = "FIN-001"
TENANT_B = "FIN-004"
FLAGS_PER_TENANT = 2

# Rows tenant A has in each tenant table while `two_tenants` is active.
ROWS_PER_TENANT = {**SEED_ROWS[TENANT_A], "flags": FLAGS_PER_TENANT}

# An existing (part, factory) source and an existing (TOY-0092, part) BOM line.
SOURCED_PART, SOURCED_PART_FACTORY = "PRT-0001", "FAC-0075"
PART_IN_TOY_0092 = "PRT-0006"


@dataclass(frozen=True)
class Tenant:
    """Ids of one finisher's rows, keyed by code."""

    code: str
    finisher_id: uuid.UUID
    user_id: uuid.UUID
    suppliers: dict[str, uuid.UUID] = field(default_factory=dict)
    factories: dict[str, uuid.UUID] = field(default_factory=dict)
    parts: dict[str, uuid.UUID] = field(default_factory=dict)
    toys: dict[str, uuid.UUID] = field(default_factory=dict)
    # Set only on the tenants of `two_tenants`.
    active_supplier_flag_id: uuid.UUID | None = None
    cleared_factory_flag_id: uuid.UUID | None = None


@dataclass(frozen=True)
class TwoTenants:
    a: Tenant
    b: Tenant


async def act_as(conn: AsyncConnection, finisher_id: uuid.UUID | None) -> None:
    """Set the tenant for the current transaction, the way a request will."""
    await conn.execute(
        text("SELECT set_config('app.finisher_id', :id, true)"),
        {"id": "" if finisher_id is None else str(finisher_id)},
    )


async def load_tenants(conn: AsyncConnection) -> dict[str, Tenant]:
    """Read every seeded finisher's ids on `conn` (owner role), keyed by finisher code."""
    finishers = (
        await conn.execute(
            text(
                "SELECT f.code, f.id, u.id AS user_id "
                "FROM finishers f JOIN users u ON u.finisher_id = f.id ORDER BY f.code"
            )
        )
    ).all()

    tenants = {}
    for f in finishers:
        await act_as(conn, f.id)
        ids = {}
        for table in ("suppliers", "factories", "parts", "toys"):
            rows = (await conn.execute(text(f"SELECT code, id FROM {table}"))).all()
            ids[table] = {r.code: r.id for r in rows}
        tenants[f.code] = Tenant(code=f.code, finisher_id=f.id, user_id=f.user_id, **ids)
    await act_as(conn, None)
    return tenants


async def insert_flags(conn: AsyncConnection, tenant: Tenant) -> Tenant:
    """Give `tenant` an active flag on SUP-001 and a cleared one on FAC-0003.

    On `conn` (owner role); the caller commits. Returns the tenant with the flag ids.
    """
    t = replace(tenant, active_supplier_flag_id=uuid.uuid4(), cleared_factory_flag_id=uuid.uuid4())
    fin = {"finisher_id": t.finisher_id}
    await act_as(conn, t.finisher_id)
    await conn.execute(
        insert(Flag),
        [
            {
                "id": t.active_supplier_flag_id,
                **fin,
                "supplier_id": t.suppliers["SUP-001"],
                "factory_id": None,
                "reason": "audit finding",
                "flagged_by": t.user_id,
                "cleared_reason": None,
                "cleared_by": None,
                "cleared_at": None,
            },
            {
                "id": t.cleared_factory_flag_id,
                **fin,
                "supplier_id": None,
                "factory_id": t.factories["FAC-0003"],
                "reason": "press report",
                "flagged_by": t.user_id,
                "cleared_reason": "report retracted",
                "cleared_by": t.user_id,
                "cleared_at": datetime.now(UTC),
            },
        ],
    )
    await act_as(conn, None)
    return t
