"""Login, tokens and `/me` (docs/spec.md, "Auth"; roadmap phase 4)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient

from app.config import get_settings
from app.security import ALGORITHM, TOKEN_LIFETIME, create_access_token
from tests.tenants import SEED_ROWS, Tenant

NOT_AUTHENTICATED = {"detail": "Not authenticated"}


def _token(claims: dict, *, secret: str | None = None, algorithm: str = ALGORITHM) -> str:
    return jwt.encode(claims, secret or get_settings().jwt_secret, algorithm=algorithm)


def _in_an_hour() -> datetime:
    return datetime.now(UTC) + timedelta(hours=1)


async def test_finishers_lists_all_eight_for_the_login_picker(
    client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    response = await client.get("/auth/finishers")

    assert response.status_code == 200
    finishers = response.json()
    assert [f["code"] for f in finishers] == sorted(SEED_ROWS)
    assert all(set(f) == {"id", "code", "name"} for f in finishers)
    assert {f["code"]: f["id"] for f in finishers} == {
        code: str(tenant.finisher_id) for code, tenant in seeded.items()
    }


@pytest.mark.parametrize("code", sorted(SEED_ROWS))
async def test_login_returns_a_token_whose_me_names_that_finisher(
    client: AsyncClient, seeded: dict[str, Tenant], code: str
) -> None:
    tenant = seeded[code]

    login = await client.post("/auth/login", json={"finisher_id": str(tenant.finisher_id)})

    assert login.status_code == 200
    body = login.json()
    assert set(body) == {"access_token", "token_type", "user", "finisher"}
    assert body["token_type"] == "bearer"
    assert body["finisher"]["id"] == str(tenant.finisher_id)
    assert body["finisher"]["code"] == code
    assert body["user"]["id"] == str(tenant.user_id)
    assert body["user"]["display_name"] == f"{body['finisher']['name']} user"

    me = await client.get("/me", headers={"Authorization": f"Bearer {body['access_token']}"})

    assert me.status_code == 200
    assert me.json() == {"user": body["user"], "finisher": body["finisher"]}


async def test_token_is_hs256_for_eight_hours_with_the_user_as_subject(
    client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    tenant = seeded["FIN-001"]
    login = await client.post("/auth/login", json={"finisher_id": str(tenant.finisher_id)})
    token = login.json()["access_token"]

    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    claims = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    assert claims["sub"] == str(tenant.user_id)
    assert claims["exp"] - claims["iat"] == 8 * 60 * 60
    # The token names a user only: there is no tenant claim to tamper with.
    assert set(claims) == {"sub", "iat", "exp"}


async def test_login_with_an_unknown_finisher_is_404(client: AsyncClient) -> None:
    response = await client.post("/auth/login", json={"finisher_id": str(uuid.uuid4())})

    assert response.status_code == 404
    assert response.json() == {"detail": "Finisher not found"}


async def test_login_does_not_accept_a_user_id_as_a_finisher(
    client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    response = await client.post(
        "/auth/login", json={"finisher_id": str(seeded["FIN-001"].user_id)}
    )

    assert response.status_code == 404


@pytest.mark.parametrize("body", [{}, {"finisher_id": "FIN-001"}, {"finisher_id": None}])
async def test_login_with_a_bad_body_is_422_in_the_shared_error_shape(
    client: AsyncClient, body: dict
) -> None:
    response = await client.post("/auth/login", json=body)

    assert response.status_code == 422
    detail = response.json()
    assert set(detail) == {"detail"}
    assert isinstance(detail["detail"], str)
    assert detail["detail"].startswith("finisher_id: ")


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Bearer not-a-jwt",
        "Bearer a.b.c",
        "Basic dXNlcjpwYXNz",
        "Token abc",
    ],
    ids=repr,
)
async def test_missing_or_malformed_token_is_401(client: AsyncClient, header: str | None) -> None:
    headers = {} if header is None else {"Authorization": header}

    response = await client.get("/me", headers=headers)

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_a_raw_token_without_the_bearer_scheme_is_401(
    client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    token = create_access_token(seeded["FIN-001"].user_id)

    response = await client.get("/me", headers={"Authorization": token})

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_wrongly_signed_token_is_401(client: AsyncClient, seeded: dict[str, Tenant]) -> None:
    token = _token(
        {"sub": str(seeded["FIN-001"].user_id), "exp": _in_an_hour()},
        secret="another-secret-that-is-long-enough-for-hs256",
    )

    response = await client.get("/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_tampered_token_is_401(client: AsyncClient, seeded: dict[str, Tenant]) -> None:
    """A FIN-001 token whose payload is swapped for FIN-004's user keeps the old signature."""
    header, _, signature = create_access_token(seeded["FIN-001"].user_id).split(".")
    _, other_payload, _ = create_access_token(seeded["FIN-004"].user_id).split(".")

    response = await client.get(
        "/me", headers={"Authorization": f"Bearer {header}.{other_payload}.{signature}"}
    )

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_expired_token_is_401(client: AsyncClient, seeded: dict[str, Tenant]) -> None:
    issued = datetime.now(UTC) - TOKEN_LIFETIME - timedelta(seconds=1)
    token = create_access_token(seeded["FIN-001"].user_id, now=issued)

    response = await client.get("/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_token_about_to_expire_still_works(
    client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    issued = datetime.now(UTC) - TOKEN_LIFETIME + timedelta(minutes=1)
    token = create_access_token(seeded["FIN-001"].user_id, now=issued)

    response = await client.get("/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param(lambda t: {"sub": str(t.user_id)}, id="no-exp"),
        pytest.param(lambda t: {"exp": _in_an_hour()}, id="no-sub"),
        pytest.param(lambda t: {"sub": "FIN-001", "exp": _in_an_hour()}, id="sub-not-a-uuid"),
        pytest.param(lambda t: {"sub": str(uuid.uuid4()), "exp": _in_an_hour()}, id="unknown-user"),
        pytest.param(
            lambda t: {"sub": str(t.finisher_id), "exp": _in_an_hour()}, id="sub-is-a-finisher-id"
        ),
    ],
)
async def test_correctly_signed_token_with_bad_claims_is_401(
    client: AsyncClient, seeded: dict[str, Tenant], claims: Callable[[Tenant], dict]
) -> None:
    token = _token(claims(seeded["FIN-001"]))

    response = await client.get("/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_unsigned_token_is_401(client: AsyncClient, seeded: dict[str, Tenant]) -> None:
    token = jwt.encode(
        {"sub": str(seeded["FIN-001"].user_id), "exp": _in_an_hour()}, key=None, algorithm="none"
    )

    response = await client.get("/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_the_token_alone_decides_the_finisher(
    client: AsyncClient, seeded: dict[str, Tenant], auth: Callable[[str], dict[str, str]]
) -> None:
    """Nothing else in the request can select a finisher (the start of AC3)."""
    other = str(seeded["FIN-004"].finisher_id)

    response = await client.get(
        "/me",
        params={"finisher_id": other},
        headers={**auth("FIN-001"), "X-Finisher-Id": other},
    )

    assert response.status_code == 200
    assert response.json()["finisher"]["code"] == "FIN-001"


async def test_public_endpoints_need_no_token_and_ignore_a_bad_one(client: AsyncClient) -> None:
    for headers in ({}, {"Authorization": "Bearer not-a-jwt"}):
        response = await client.get("/auth/finishers", headers=headers)
        assert response.status_code == 200
