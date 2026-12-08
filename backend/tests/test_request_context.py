"""The request dependency: one transaction per request, scoped to the token's finisher
(docs/spec.md, "Tenant isolation"; roadmap phase 4)."""

import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import RequestContext, request_context
from app.models import TENANT_TABLES, Flag, Toy
from app.security import create_access_token
from tests.tenants import SEED_ROWS, Tenant

# Pool size 5 plus overflow 10: the most connections the app engine ever holds.
MAX_POOLED = 15


def open_context(user_id: uuid.UUID):
    """Enter the dependency the way FastAPI does, for a token issued to `user_id`."""
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=create_access_token(user_id)
    )
    return asynccontextmanager(request_context)(credentials)


async def _backend_pid(ctx: RequestContext) -> int:
    return await ctx.session.scalar(text("SELECT pg_backend_pid()"))


@pytest.fixture
async def no_flags_left(owner_engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with owner_engine.begin() as conn:
        await conn.execute(text("TRUNCATE flags"))


async def test_session_for_fin_001_counts_36_toys_and_the_connection_keeps_no_tenant(
    seeded: dict[str, Tenant], app_role_engine: AsyncEngine
) -> None:
    async with open_context(seeded["FIN-001"].user_id) as ctx:
        assert ctx.finisher.code == "FIN-001"
        assert ctx.user.id == seeded["FIN-001"].user_id
        assert await ctx.session.scalar(select(func.count()).select_from(Toy)) == 36
        pid = await _backend_pid(ctx)

    # The request is over and its connection is back in the pool. Check out
    # connections until that same one comes back, then look at what it kept.
    async with AsyncExitStack() as held:
        for _ in range(MAX_POOLED):
            conn = await held.enter_async_context(app_role_engine.connect())
            if await conn.scalar(text("SELECT pg_backend_pid()")) == pid:
                break
        else:
            pytest.fail("the request's connection did not return to the pool")

        setting = await conn.scalar(text("SELECT current_setting('app.finisher_id', true)"))
        assert setting in (None, "")
        for table in TENANT_TABLES:
            assert await conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table


@pytest.mark.parametrize("code", sorted(SEED_ROWS))
async def test_each_finisher_sees_exactly_its_own_rows(
    seeded: dict[str, Tenant], code: str
) -> None:
    async with open_context(seeded[code].user_id) as ctx:
        for table, expected in SEED_ROWS[code].items():
            assert await ctx.session.scalar(text(f"SELECT count(*) FROM {table}")) == expected
        finisher_ids = (await ctx.session.scalars(select(Toy.finisher_id).distinct())).all()

    assert finisher_ids == [seeded[code].finisher_id]


async def test_two_open_requests_do_not_see_each_other(seeded: dict[str, Tenant]) -> None:
    async with (
        open_context(seeded["FIN-001"].user_id) as a,
        open_context(seeded["FIN-004"].user_id) as b,
    ):
        count = select(func.count()).select_from(Toy)
        assert await a.session.scalar(count) == SEED_ROWS["FIN-001"]["toys"]
        assert await b.session.scalar(count) == SEED_ROWS["FIN-004"]["toys"]
        assert await a.session.scalar(count) == SEED_ROWS["FIN-001"]["toys"]


async def test_no_credentials_is_401_before_any_database_work() -> None:
    with pytest.raises(HTTPException) as raised:
        async with asynccontextmanager(request_context)(None):
            pytest.fail("the dependency yielded without credentials")

    assert raised.value.status_code == 401


def _flag(tenant: Tenant) -> dict:
    return {
        "finisher_id": tenant.finisher_id,
        "supplier_id": tenant.suppliers["SUP-002"],
        "reason": "request context test",
        "flagged_by": tenant.user_id,
    }


async def _flag_count(owner_engine: AsyncEngine, tenant: Tenant) -> int:
    async with owner_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.finisher_id', :id, true)"), {"id": str(tenant.finisher_id)}
        )
        return await conn.scalar(text("SELECT count(*) FROM flags"))


async def test_work_is_committed_when_the_request_succeeds(
    seeded: dict[str, Tenant], owner_engine: AsyncEngine, no_flags_left: None
) -> None:
    tenant = seeded["FIN-001"]

    async with open_context(tenant.user_id) as ctx:
        await ctx.session.execute(insert(Flag).values(_flag(tenant)))

    assert await _flag_count(owner_engine, tenant) == 1


async def test_work_is_rolled_back_when_the_request_fails(
    seeded: dict[str, Tenant], owner_engine: AsyncEngine, no_flags_left: None
) -> None:
    tenant = seeded["FIN-001"]

    with pytest.raises(HTTPException):
        async with open_context(tenant.user_id) as ctx:
            await ctx.session.execute(insert(Flag).values(_flag(tenant)))
            raise HTTPException(status_code=404, detail="Supplier not found")

    assert await _flag_count(owner_engine, tenant) == 0


async def test_the_session_cannot_write_another_finishers_row(
    seeded: dict[str, Tenant], owner_engine: AsyncEngine, no_flags_left: None
) -> None:
    """The policy's WITH CHECK holds inside a request, even if a handler got the id wrong."""
    victim = seeded["FIN-004"]

    with pytest.raises(Exception, match="row-level security"):
        async with open_context(seeded["FIN-001"].user_id) as ctx:
            await ctx.session.execute(insert(Flag).values(_flag(victim)))

    assert await _flag_count(owner_engine, victim) == 0
