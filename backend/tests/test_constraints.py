"""Constraints of the data model, checked in the database itself (AC8 and the
`flags` rules).

Everything here runs as the owner role with the tenant set to finisher A. The
owner has every privilege and the rows satisfy the RLS policy, so each failure
is caused by the named constraint and nothing else.

The data is the real seed plus the four flags of `two_tenants`; tests/tenants.py
lists the codes these tests rely on.
"""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.tenants import (
    PART_IN_TOY_0092,
    SOURCED_PART,
    SOURCED_PART_FACTORY,
    Tenant,
    TwoTenants,
    act_as,
)


@pytest.fixture
async def conn(owner_conn: AsyncConnection, two_tenants: TwoTenants) -> AsyncConnection:
    await act_as(owner_conn, two_tenants.a.finisher_id)
    return owner_conn


async def _insert(conn: AsyncConnection, table: str, **values: Any) -> None:
    columns = ", ".join(values)
    params = ", ".join(f":{name}" for name in values)
    await conn.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({params})"), values)


def _flag(t: Tenant, **overrides: Any) -> dict[str, Any]:
    """A valid new flag on finisher `t`'s unflagged supplier SUP-002."""
    return {
        "finisher_id": t.finisher_id,
        "supplier_id": t.suppliers["SUP-002"],
        "factory_id": None,
        "reason": "audit finding",
        "flagged_by": t.user_id,
        "cleared_reason": None,
        "cleared_by": None,
        "cleared_at": None,
        **overrides,
    }


async def _insert_flag(conn: AsyncConnection, values: dict[str, Any]) -> None:
    cleared_at = "now()" if values.pop("cleared_at") is not None else "NULL"
    columns = ", ".join(values)
    params = ", ".join(f":{name}" for name in values)
    await conn.execute(
        text(f"INSERT INTO flags ({columns}, cleared_at) VALUES ({params}, {cleared_at})"),
        values,
    )


# --- AC8: composite foreign keys ------------------------------------------------------


def _cross_tenant_rows(a: Tenant, b: Tenant) -> dict[str, tuple[str, dict[str, Any], str]]:
    """Rows of finisher A that each point at one row of finisher B."""
    fin = {"finisher_id": a.finisher_id}
    return {
        "factory -> supplier": (
            "factories",
            {
                **fin,
                "supplier_id": b.suppliers["SUP-001"],
                "code": "FAC-9999",
                "name": "n",
                "country": "X",
            },
            "fk_factories_finisher_id_supplier_id_suppliers",
        ),
        "part source -> part": (
            "part_sources",
            {
                **fin,
                "part_id": b.parts["PRT-0002"],
                "factory_id": a.factories["FAC-0007"],
                "unit_cost_usd": 1,
            },
            "fk_part_sources_finisher_id_part_id_parts",
        ),
        "part source -> factory": (
            "part_sources",
            {
                **fin,
                "part_id": a.parts["PRT-0002"],
                "factory_id": b.factories["FAC-0007"],
                "unit_cost_usd": 1,
            },
            "fk_part_sources_finisher_id_factory_id_factories",
        ),
        "bom line -> toy": (
            "bom_lines",
            {**fin, "toy_id": b.toys["TOY-0092"], "part_id": a.parts["PRT-0001"], "quantity": 1},
            "fk_bom_lines_finisher_id_toy_id_toys",
        ),
        "bom line -> part": (
            "bom_lines",
            {**fin, "toy_id": a.toys["TOY-0092"], "part_id": b.parts["PRT-0001"], "quantity": 1},
            "fk_bom_lines_finisher_id_part_id_parts",
        ),
        "flag -> supplier": (
            "flags",
            {
                **fin,
                "supplier_id": b.suppliers["SUP-002"],
                "reason": "r",
                "flagged_by": a.user_id,
            },
            "fk_flags_finisher_id_supplier_id_suppliers",
        ),
        "flag -> factory": (
            "flags",
            {
                **fin,
                "factory_id": b.factories["FAC-0007"],
                "reason": "r",
                "flagged_by": a.user_id,
            },
            "fk_flags_finisher_id_factory_id_factories",
        ),
        "flag -> flagged_by": (
            "flags",
            {
                **fin,
                "supplier_id": a.suppliers["SUP-002"],
                "reason": "r",
                "flagged_by": b.user_id,
            },
            "fk_flags_finisher_id_flagged_by_users",
        ),
    }


CROSS_TENANT_CASES = (
    "factory -> supplier",
    "part source -> part",
    "part source -> factory",
    "bom line -> toy",
    "bom line -> part",
    "flag -> supplier",
    "flag -> factory",
    "flag -> flagged_by",
)


@pytest.mark.parametrize("case", CROSS_TENANT_CASES)
async def test_ac8_a_row_cannot_reference_another_finishers_row(
    conn: AsyncConnection, two_tenants: TwoTenants, case: str
) -> None:
    cases = _cross_tenant_rows(two_tenants.a, two_tenants.b)
    assert set(cases) == set(CROSS_TENANT_CASES)
    table, values, constraint = cases[case]

    with pytest.raises(IntegrityError, match=constraint):
        await _insert(conn, table, **values)


async def test_ac8_a_flag_cannot_be_cleared_by_another_finishers_user(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a, two_tenants.b

    with pytest.raises(IntegrityError, match="fk_flags_finisher_id_cleared_by_users"):
        await conn.execute(
            text(
                "UPDATE flags SET cleared_reason = 'x', cleared_by = :user, cleared_at = now() "
                "WHERE id = :id"
            ),
            {"user": b.user_id, "id": a.active_supplier_flag_id},
        )


async def test_ac8_an_existing_reference_cannot_be_repointed_across_finishers(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a, two_tenants.b

    with pytest.raises(IntegrityError, match="fk_factories_finisher_id_supplier_id_suppliers"):
        await conn.execute(
            text("UPDATE factories SET supplier_id = :supplier WHERE id = :id"),
            {"supplier": b.suppliers["SUP-001"], "id": a.factories["FAC-0007"]},
        )


# --- flags ----------------------------------------------------------------------------


async def test_a_valid_flag_is_accepted(conn: AsyncConnection, two_tenants: TwoTenants) -> None:
    a = two_tenants.a

    await _insert_flag(conn, _flag(a))
    await _insert_flag(conn, _flag(a, supplier_id=None, factory_id=a.factories["FAC-0007"]))

    flagged_at = (
        await conn.execute(
            text("SELECT flagged_at FROM flags WHERE supplier_id = :id"),
            {"id": a.suppliers["SUP-002"]},
        )
    ).scalar_one()
    assert flagged_at.tzinfo is not None


async def test_flag_with_both_targets_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a

    with pytest.raises(IntegrityError, match="ck_flags_one_target"):
        await _insert_flag(conn, _flag(a, factory_id=a.factories["FAC-0008"]))


async def test_flag_with_no_target_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    with pytest.raises(IntegrityError, match="ck_flags_one_target"):
        await _insert_flag(conn, _flag(two_tenants.a, supplier_id=None))


@pytest.mark.parametrize("reason", ["", "   ", " \t\n "])
async def test_flag_with_blank_reason_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants, reason: str
) -> None:
    with pytest.raises(IntegrityError, match="ck_flags_reason_not_blank"):
        await _insert_flag(conn, _flag(two_tenants.a, reason=reason))


async def test_flag_without_a_reason_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    with pytest.raises(IntegrityError, match='"reason".*not-null'):
        await _insert_flag(conn, _flag(two_tenants.a, reason=None))


@pytest.mark.parametrize(
    "filled",
    [
        {"cleared_reason"},
        {"cleared_by"},
        {"cleared_at"},
        {"cleared_reason", "cleared_by"},
        {"cleared_reason", "cleared_at"},
        {"cleared_by", "cleared_at"},
    ],
    ids=lambda filled: "+".join(sorted(filled)),
)
async def test_flag_with_partly_filled_cleared_columns_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants, filled: set[str]
) -> None:
    a = two_tenants.a
    cleared = {"cleared_reason": "resolved", "cleared_by": a.user_id, "cleared_at": True}

    with pytest.raises(IntegrityError, match="ck_flags_cleared_all_or_none"):
        await _insert_flag(conn, _flag(a, **{name: cleared[name] for name in filled}))


async def test_clearing_a_flag_needs_all_three_columns(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    with pytest.raises(IntegrityError, match="ck_flags_cleared_all_or_none"):
        await conn.execute(
            text("UPDATE flags SET cleared_at = now() WHERE id = :id"),
            {"id": two_tenants.a.active_supplier_flag_id},
        )


async def test_flag_cleared_with_a_blank_reason_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a

    with pytest.raises(IntegrityError, match="ck_flags_cleared_reason_not_blank"):
        await _insert_flag(
            conn, _flag(a, cleared_reason="  ", cleared_by=a.user_id, cleared_at=True)
        )


async def test_second_active_flag_on_a_supplier_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a

    with pytest.raises(IntegrityError, match="uq_flags_active_supplier"):
        await _insert_flag(conn, _flag(a, supplier_id=a.suppliers["SUP-001"]))


async def test_second_active_flag_on_a_factory_is_rejected(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a
    factory_flag = _flag(a, supplier_id=None, factory_id=a.factories["FAC-0007"])
    await _insert_flag(conn, dict(factory_flag))

    with pytest.raises(IntegrityError, match="uq_flags_active_factory"):
        await _insert_flag(conn, dict(factory_flag))


async def test_a_target_can_be_flagged_again_once_its_flag_is_cleared(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a
    # FAC-0003 already has a cleared flag. Cleared flags do not count, however many.
    on_factory = {"supplier_id": None, "factory_id": a.factories["FAC-0003"]}
    cleared = {"cleared_reason": "resolved", "cleared_by": a.user_id, "cleared_at": True}

    await _insert_flag(conn, _flag(a, **on_factory, **cleared))
    await _insert_flag(conn, _flag(a, **on_factory))

    counts = (
        await conn.execute(
            text(
                "SELECT count(*) AS total, count(*) FILTER (WHERE cleared_at IS NULL) AS active "
                "FROM flags WHERE factory_id = :id"
            ),
            {"id": a.factories["FAC-0003"]},
        )
    ).one()
    assert (counts.total, counts.active) == (3, 1)


async def test_supplier_and_one_of_its_factories_can_both_be_flagged(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    """D3: the two kinds of flag are independent. SUP-001 is flagged already."""
    a = two_tenants.a

    await _insert_flag(conn, _flag(a, supplier_id=None, factory_id=a.factories["FAC-0007"]))


# --- codes, uniqueness, quantity ------------------------------------------------------


async def test_the_same_code_exists_once_in_each_finisher(
    owner_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    for tenant in (two_tenants.a, two_tenants.b):
        await act_as(owner_conn, tenant.finisher_id)
        for table, code in (
            ("suppliers", "SUP-001"),
            ("factories", "FAC-0007"),
            ("parts", "PRT-0001"),
            ("toys", "TOY-0092"),
        ):
            ids = (
                (
                    await owner_conn.execute(
                        text(f"SELECT id FROM {table} WHERE code = :code"), {"code": code}
                    )
                )
                .scalars()
                .all()
            )
            assert len(ids) == 1, (table, code)
    assert two_tenants.a.suppliers["SUP-001"] != two_tenants.b.suppliers["SUP-001"]


@pytest.mark.parametrize(
    ("table", "extra"),
    [
        ("suppliers", {"code": "SUP-001", "name": "n", "hq_country": "X"}),
        ("factories", {"code": "FAC-0007", "name": "n", "country": "X"}),
        ("parts", {"code": "PRT-0001", "name": "n"}),
        ("toys", {"code": "TOY-0092", "name": "n", "retail_price_usd": 1, "units_per_year": 1}),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
async def test_a_code_cannot_repeat_within_one_finisher(
    conn: AsyncConnection, two_tenants: TwoTenants, table: str, extra: dict[str, Any]
) -> None:
    a = two_tenants.a
    if table == "factories":
        extra = {**extra, "supplier_id": a.suppliers["SUP-001"]}

    with pytest.raises(IntegrityError, match=f"uq_{table}_finisher_id_code"):
        await _insert(conn, table, finisher_id=a.finisher_id, **extra)


async def test_finisher_code_is_unique(conn: AsyncConnection, two_tenants: TwoTenants) -> None:
    with pytest.raises(IntegrityError, match="uq_finishers_code"):
        await _insert(conn, "finishers", code="FIN-001", name="n", hq_country="X")


async def test_a_part_has_one_source_per_factory(
    conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a

    with pytest.raises(IntegrityError, match="uq_part_sources_part_id_factory_id"):
        await _insert(
            conn,
            "part_sources",
            finisher_id=a.finisher_id,
            part_id=a.parts[SOURCED_PART],
            factory_id=a.factories[SOURCED_PART_FACTORY],
            unit_cost_usd=2,
        )


async def test_a_toy_lists_a_part_once(conn: AsyncConnection, two_tenants: TwoTenants) -> None:
    a = two_tenants.a

    with pytest.raises(IntegrityError, match="uq_bom_lines_toy_id_part_id"):
        await _insert(
            conn,
            "bom_lines",
            finisher_id=a.finisher_id,
            toy_id=a.toys["TOY-0092"],
            part_id=a.parts[PART_IN_TOY_0092],
            quantity=5,
        )


@pytest.mark.parametrize("quantity", [0, -1])
async def test_bom_quantity_must_be_positive(
    conn: AsyncConnection, two_tenants: TwoTenants, quantity: int
) -> None:
    a = two_tenants.a

    with pytest.raises(IntegrityError, match="ck_bom_lines_quantity_positive"):
        await _insert(
            conn,
            "bom_lines",
            finisher_id=a.finisher_id,
            toy_id=a.toys["TOY-0092"],
            part_id=a.parts["PRT-0001"],
            quantity=quantity,
        )
