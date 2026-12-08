"""The app role must be unable to sidestep Row-Level Security."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.config import get_settings


async def test_app_role_is_not_superuser_and_cannot_bypass_rls(app_conn: AsyncConnection) -> None:
    row = (
        await app_conn.execute(
            text(
                "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
    ).one()

    assert row.rolname == get_settings().app_db_user == "fairtoy_app"
    assert row.rolsuper is False
    assert row.rolbypassrls is False
    assert row.rolcreaterole is False
    assert row.rolcreatedb is False


async def test_app_role_does_not_own_the_database_or_belong_to_the_owner(
    app_conn: AsyncConnection,
) -> None:
    owner = get_settings().owner_db_user
    row = (
        await app_conn.execute(
            text(
                "SELECT pg_get_userbyid(datdba) AS db_owner, "
                "pg_has_role(current_user, :owner, 'MEMBER') AS is_owner_member "
                "FROM pg_database WHERE datname = current_database()"
            ),
            {"owner": owner},
        )
    ).one()

    assert row.db_owner == owner
    assert row.is_owner_member is False


async def test_owner_and_app_fixtures_connect_as_different_roles(
    owner_conn: AsyncConnection, app_conn: AsyncConnection
) -> None:
    owner_user = (await owner_conn.execute(text("SELECT current_user"))).scalar_one()
    app_user = (await app_conn.execute(text("SELECT current_user"))).scalar_one()

    assert owner_user == get_settings().owner_db_user
    assert app_user == get_settings().app_db_user
    assert owner_user != app_user


async def test_app_role_cannot_create_tables(app_conn: AsyncConnection) -> None:
    can_create = (
        await app_conn.execute(
            text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
        )
    ).scalar_one()

    assert can_create is False
