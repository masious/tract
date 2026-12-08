"""Test harness.

Tests run against real PostgreSQL from docker compose, in the test database,
never the dev one. Once per run, as the owner role, the test database is
migrated and then seeded from `toy_data/`.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path

# Point the app at the test database before anything imports app settings.
os.environ["DB_NAME"] = os.environ.get("TEST_DB_NAME", "fairtoy_test")

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.db import engine as app_engine
from app.main import API_PREFIX, app
from app.security import create_access_token
from app.seed import seed
from tests.tenants import TENANT_A, TENANT_B, Tenant, TwoTenants, insert_flags, load_tenants

BACKEND_DIR = Path(__file__).resolve().parent.parent
DB_WAIT_SECONDS = 30


async def _wait_for_database() -> None:
    """Wait until the owner role can connect, so tests can start right after `compose up -d`."""
    engine = create_async_engine(get_settings().owner_database_url, poolclass=NullPool)
    deadline = asyncio.get_running_loop().time() + DB_WAIT_SECONDS
    try:
        while True:
            try:
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                return
            except Exception as exc:
                if asyncio.get_running_loop().time() >= deadline:
                    settings = get_settings()
                    raise RuntimeError(
                        f"Cannot reach PostgreSQL at {settings.db_host}:{settings.db_port}"
                        f"/{settings.db_name}. Start it with `docker compose up -d db`."
                    ) from exc
                await asyncio.sleep(0.5)
    finally:
        await engine.dispose()


async def _public_tables() -> list[str]:
    engine = create_async_engine(get_settings().owner_database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
            )
            return list(result.scalars())
    finally:
        await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> list[str]:
    """Migrate the test database, once per run, as the owner role.

    Goes head, back down to base, then head again, so every run also proves the
    downgrade path and that the migrations build a database from nothing. It
    happens here, before any test data exists, because a downgrade drops every
    table. Returns the tables left in `public` at base, for test_migrations.py.

    Synchronous on purpose: Alembic's env.py starts its own event loop.
    """
    db_name = get_settings().db_name
    if not db_name.endswith("_test"):
        raise RuntimeError(f"Refusing to run tests against database {db_name!r}")
    asyncio.run(_wait_for_database())
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    tables_at_base = asyncio.run(_public_tables())
    command.upgrade(config, "head")
    return tables_at_base


@pytest.fixture(scope="session")
async def owner_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(get_settings().owner_database_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
async def app_role_engine() -> AsyncIterator[AsyncEngine]:
    """The application's own engine, connected as the app role."""
    yield app_engine
    await app_engine.dispose()


@pytest.fixture
async def owner_conn(owner_engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Connection as the owner role. It owns the tables, but FORCE ROW LEVEL SECURITY
    applies to it too, so it sees tenant rows only after setting app.finisher_id.
    Nothing is committed: the transaction is rolled back when the test ends."""
    async with owner_engine.connect() as conn:
        yield conn


@pytest.fixture
async def app_conn(app_role_engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Connection as the app role, exactly as the API connects. Use this for RLS tests.
    Nothing is committed: the transaction is rolled back when the test ends."""
    async with app_role_engine.connect() as conn:
        yield conn


@pytest.fixture
async def client(app_role_engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """HTTP client bound to the app in-process. Paths are relative to /api/v1."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=f"http://test{API_PREFIX}") as c:
        yield c


@pytest.fixture(scope="session", autouse=True)
async def seeded(migrated_database: list[str], owner_engine: AsyncEngine) -> dict[str, Tenant]:
    """The real seed, loaded once per run from `toy_data/` and shared by every test.

    Returns each finisher's ids keyed by finisher code ("FIN-001" ...). The
    migration round trip just before this left the tables empty, so the seed
    always runs. The data stays in the test database after the run, for
    inspection; the next run's downgrade drops it.

    Tests must leave it as they found it: do not commit on `owner_conn` or
    `app_conn`, and anything written through the API (flags) is removed by the
    test or fixture that wrote it.
    """
    async with owner_engine.begin() as conn:
        counts = await seed(conn)
    assert counts is not None, "the test database was not empty before seeding"
    async with owner_engine.connect() as conn:
        return await load_tenants(conn)


@pytest.fixture
def auth(seeded: dict[str, Tenant]) -> Callable[[str], dict[str, str]]:
    """Request headers that sign in as a finisher's user:

        await client.get("/me", headers=auth("FIN-001"))

    The token is made directly, without calling the login endpoint."""

    def headers(finisher_code: str) -> dict[str, str]:
        token = create_access_token(seeded[finisher_code].user_id)
        return {"Authorization": f"Bearer {token}"}

    return headers


@pytest.fixture(scope="module")
async def two_tenants(
    seeded: dict[str, Tenant], owner_engine: AsyncEngine
) -> AsyncIterator[TwoTenants]:
    """FIN-001 and FIN-004 from the seed, each with the two flags the seed cannot
    produce (one active, one cleared), committed while the requesting module runs.

    For the database-level isolation and constraint tests. Tests must not commit
    changes to it. Described at the top of tests/tenants.py.
    """
    async with owner_engine.begin() as conn:
        # TRUNCATE is not subject to Row-Level Security.
        await conn.execute(text("TRUNCATE flags"))
        a = await insert_flags(conn, seeded[TENANT_A])
        b = await insert_flags(conn, seeded[TENANT_B])
    yield TwoTenants(a=a, b=b)
    async with owner_engine.begin() as conn:
        await conn.execute(text("TRUNCATE flags"))
