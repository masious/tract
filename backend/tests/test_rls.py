"""Row-Level Security and grants, checked in the database itself (AC6, AC7).

`app_conn` is the role the API uses. `owner_conn` owns the tables and has every
privilege, which makes it the right role for showing that a rejection comes
from the policy and not from a missing grant.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import TENANT_TABLES
from tests.tenants import ROWS_PER_TENANT, TwoTenants, act_as

ALL_TABLES = ("finishers", "users", *TENANT_TABLES)
RLS_ERROR = "row-level security policy"
PERMISSION_ERROR = "permission denied"


async def _count(conn: AsyncConnection, table: str) -> int:
    return (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()


async def _insert_flag(
    conn: AsyncConnection, finisher_id: uuid.UUID, supplier_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    await conn.execute(
        text(
            "INSERT INTO flags (finisher_id, supplier_id, reason, flagged_by) "
            "VALUES (:finisher_id, :supplier_id, 'test', :user_id)"
        ),
        {"finisher_id": finisher_id, "supplier_id": supplier_id, "user_id": user_id},
    )


# --- The policy is in place on every tenant table -------------------------------------


async def test_tenant_tables_are_exactly_the_tables_with_a_finisher_id_and_rls(
    owner_conn: AsyncConnection,
) -> None:
    rows = (
        await owner_conn.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname <> 'alembic_version'"
            )
        )
    ).all()

    enabled = {r.relname for r in rows if r.relrowsecurity}
    forced = {r.relname for r in rows if r.relforcerowsecurity}
    assert {r.relname for r in rows} == set(ALL_TABLES)
    assert enabled == forced == set(TENANT_TABLES)


async def test_each_tenant_table_has_one_policy_for_all_commands(
    owner_conn: AsyncConnection,
) -> None:
    rows = (
        await owner_conn.execute(
            text(
                "SELECT tablename, cmd, permissive, roles::text AS roles, qual, with_check "
                "FROM pg_policies WHERE schemaname = 'public'"
            )
        )
    ).all()

    assert sorted(r.tablename for r in rows) == sorted(TENANT_TABLES)
    for r in rows:
        assert r.cmd == "ALL"
        assert r.permissive == "PERMISSIVE"
        assert r.roles == "{public}"
        assert "app.finisher_id" in r.qual
        assert r.qual == r.with_check


# --- AC6: no tenant set, no rows ------------------------------------------------------


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_ac6_app_role_sees_nothing_without_a_tenant(
    app_conn: AsyncConnection, owner_conn: AsyncConnection, two_tenants: TwoTenants, table: str
) -> None:
    # The rows are there: the owner sees them once it names a tenant.
    await act_as(owner_conn, two_tenants.a.finisher_id)
    assert await _count(owner_conn, table) == ROWS_PER_TENANT[table]

    assert await _count(app_conn, table) == 0


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_ac6_holds_on_a_connection_that_served_a_tenant_before(
    app_conn: AsyncConnection, two_tenants: TwoTenants, table: str
) -> None:
    """After a transaction-local setting ends, PostgreSQL leaves it as '' rather
    than absent. A pooled connection in that state must still see nothing."""
    await act_as(app_conn, two_tenants.a.finisher_id)
    assert await _count(app_conn, table) == ROWS_PER_TENANT[table]
    await app_conn.commit()

    setting = (
        await app_conn.execute(text("SELECT current_setting('app.finisher_id', true)"))
    ).scalar_one()
    assert setting == ""
    assert await _count(app_conn, table) == 0


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_owner_role_is_under_rls_too(
    owner_conn: AsyncConnection, two_tenants: TwoTenants, table: str
) -> None:
    assert await _count(owner_conn, table) == 0


async def test_writes_without_a_tenant_are_rejected(
    app_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a
    with pytest.raises(DBAPIError, match=RLS_ERROR):
        await _insert_flag(app_conn, a.finisher_id, a.suppliers["SUP-002"], a.user_id)


# --- AC7: a tenant sees and writes only its own rows ----------------------------------


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_ac7_app_role_sees_only_its_own_finisher(
    app_conn: AsyncConnection, two_tenants: TwoTenants, table: str
) -> None:
    await act_as(app_conn, two_tenants.a.finisher_id)

    finisher_ids = (
        (await app_conn.execute(text(f"SELECT finisher_id FROM {table}"))).scalars().all()
    )

    assert len(finisher_ids) == ROWS_PER_TENANT[table]
    assert set(finisher_ids) == {two_tenants.a.finisher_id}


async def test_ac7_other_finishers_rows_cannot_be_read_by_id(
    app_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    await act_as(app_conn, two_tenants.a.finisher_id)

    for table, id_ in (
        ("suppliers", two_tenants.b.suppliers["SUP-001"]),
        ("factories", two_tenants.b.factories["FAC-0007"]),
        ("parts", two_tenants.b.parts["PRT-0001"]),
        ("toys", two_tenants.b.toys["TOY-0092"]),
        ("flags", two_tenants.b.active_supplier_flag_id),
    ):
        found = (
            await app_conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE id = :id"), {"id": id_}
            )
        ).scalar_one()
        assert found == 0, table


async def test_ac7_app_role_cannot_insert_a_row_for_another_finisher(
    app_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a, two_tenants.b
    await act_as(app_conn, a.finisher_id)

    # Internally consistent row for B, so only the policy can reject it.
    with pytest.raises(DBAPIError, match=RLS_ERROR):
        await _insert_flag(app_conn, b.finisher_id, b.suppliers["SUP-002"], b.user_id)


async def test_ac7_app_role_cannot_update_another_finishers_row(
    app_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a, two_tenants.b
    await act_as(app_conn, a.finisher_id)

    result = await app_conn.execute(
        text(
            "UPDATE flags SET cleared_reason = 'x', cleared_by = :user, cleared_at = now() "
            "WHERE id = :id"
        ),
        {"user": a.user_id, "id": b.active_supplier_flag_id},
    )

    assert result.rowcount == 0


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_ac7_policy_rejects_moving_a_row_to_another_finisher(
    owner_conn: AsyncConnection, two_tenants: TwoTenants, table: str
) -> None:
    """As the owner, which has UPDATE on every column: the refusal is the policy's."""
    await act_as(owner_conn, two_tenants.a.finisher_id)

    with pytest.raises(DBAPIError, match=RLS_ERROR):
        await owner_conn.execute(
            text(f"UPDATE {table} SET finisher_id = :b"), {"b": two_tenants.b.finisher_id}
        )


async def test_ac7_policy_rejects_inserting_for_another_finisher_on_any_table(
    owner_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    await act_as(owner_conn, two_tenants.a.finisher_id)

    with pytest.raises(DBAPIError, match=RLS_ERROR):
        await owner_conn.execute(
            text(
                "INSERT INTO suppliers (finisher_id, code, name, hq_country) "
                "VALUES (:b, 'SUP-999', 'n', 'X')"
            ),
            {"b": two_tenants.b.finisher_id},
        )


# --- Grants: read everything, write flags only ----------------------------------------


async def test_app_role_grants_are_read_everywhere_and_write_on_flags_only(
    app_conn: AsyncConnection,
) -> None:
    rows = (
        await app_conn.execute(
            text(
                "SELECT t.name, p.privilege, "
                "has_table_privilege(current_user, t.name, p.privilege) AS granted "
                "FROM unnest(CAST(:tables AS text[])) AS t(name) "
                "CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) "
                "AS p(privilege)"
            ),
            {"tables": list(ALL_TABLES)},
        )
    ).all()

    granted = {(r.name, r.privilege) for r in rows if r.granted}
    assert granted == {(t, "SELECT") for t in ALL_TABLES} | {("flags", "INSERT")}


async def test_app_role_can_update_only_the_cleared_columns_of_a_flag(
    app_conn: AsyncConnection,
) -> None:
    columns = (
        (
            await app_conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'flags' "
                    "AND has_column_privilege(current_user, 'flags', column_name, 'UPDATE')"
                )
            )
        )
        .scalars()
        .all()
    )

    assert set(columns) == {"cleared_reason", "cleared_by", "cleared_at"}


async def test_app_role_can_flag_and_clear_within_its_own_finisher(
    app_conn: AsyncConnection, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a
    await act_as(app_conn, a.finisher_id)

    await _insert_flag(app_conn, a.finisher_id, a.suppliers["SUP-002"], a.user_id)
    cleared = await app_conn.execute(
        text(
            "UPDATE flags SET cleared_reason = 'resolved', cleared_by = :user, cleared_at = now() "
            "WHERE supplier_id = :supplier AND cleared_at IS NULL"
        ),
        {"user": a.user_id, "supplier": a.suppliers["SUP-002"]},
    )

    assert cleared.rowcount == 1


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE flags SET reason = 'rewritten'",
        "UPDATE flags SET finisher_id = gen_random_uuid()",
        "DELETE FROM flags",
        "UPDATE suppliers SET name = 'renamed'",
        "DELETE FROM toys",
        "INSERT INTO parts (finisher_id, code, name) VALUES (gen_random_uuid(), 'P', 'n')",
        "INSERT INTO finishers (code, name, hq_country) VALUES ('FIN-X', 'n', 'X')",
        "UPDATE users SET display_name = 'renamed'",
    ],
)
async def test_app_role_cannot_write_anything_else(
    app_conn: AsyncConnection, two_tenants: TwoTenants, statement: str
) -> None:
    await act_as(app_conn, two_tenants.a.finisher_id)

    with pytest.raises(DBAPIError, match=PERMISSION_ERROR):
        await app_conn.execute(text(statement))
