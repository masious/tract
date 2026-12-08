"""The shared error shape (docs/spec.md, "API Contract", Errors), where it needs
a route the real app does not have: one that fails unexpectedly.

The list machinery (`limit`, `offset`, `q`, the envelope; AC23) is tested
against the real list endpoints in test_catalog.py and test_flags.py.
"""

from collections.abc import AsyncIterator, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import Context
from app.api.errors import install_error_handlers

Auth = Callable[[str], dict[str, str]]


def _probe_app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/boom")
    async def boom(ctx: Context) -> None:
        raise RuntimeError("secret internals")

    return app


@pytest.fixture
async def probe(app_role_engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=_probe_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_unhandled_error_is_a_500_in_the_shared_shape_without_internals(
    probe: AsyncClient, auth: Auth
) -> None:
    response = await probe.get("/boom", headers=auth("FIN-001"))

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}


async def test_unknown_path_is_a_404_in_the_shared_shape(client: AsyncClient) -> None:
    response = await client.get("/no-such-thing")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


async def test_openapi_describes_errors_in_the_shared_shape(client: AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()

    assert "HTTPValidationError" not in spec["components"]["schemas"]
    login = spec["paths"]["/api/v1/auth/login"]["post"]["responses"]
    assert login["422"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorDetail"
    }
    me = spec["paths"]["/api/v1/me"]["get"]
    assert "401" in me["responses"]
    assert me["security"] == [{"HTTPBearer": []}]
    assert "security" not in spec["paths"]["/api/v1/auth/finishers"]["get"]
