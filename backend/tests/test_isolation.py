"""Isolation audit over the whole API (docs/spec.md, Acceptance Criteria,
"Isolation": AC1, AC2, AC3 and AC5; roadmap phase 8).

The per-endpoint test files each check their own routes. This file checks every
route the same way, from one table, `ROUTES`, and fails when the application
has a route the table does not describe. A new endpoint therefore cannot ship
without these checks: add it to `ROUTES` (and, for a list, to `_expected_ids`)
and every test below runs against it.

AC4 is in test_affected.py; AC6, AC7 and AC8 are database-level, in
test_rls.py and test_constraints.py.

While a test here runs, FIN-001 and FIN-004 each have an active flag on
`SUP-001`, an active flag on `FAC-0007` and a cleared flag on `FAC-0003`, so
both have flags and affected toys that the other must never see.
"""

import ast
import re
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest
from fastapi.routing import iter_route_contexts
from httpx import AsyncClient, Response
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import public_connection, request_context
from app.config import get_settings
from app.main import API_PREFIX, app
from app.models import TENANT_TABLES, Flag
from app.security import ALGORITHM, create_access_token
from tests.tenants import SEED_ROWS, TENANT_A, TENANT_B, Tenant, act_as, insert_flags

Auth = Callable[[str], dict[str, str]]
RouteKey = tuple[str, str]

APP_DIR = Path(__file__).resolve().parent.parent / "app"
REASON = {"reason": "isolation audit"}
NOT_AUTHENTICATED = {"detail": "Not authenticated"}
PAGE = 200


@dataclass(frozen=True)
class Route:
    """What the audit needs to know to call a route."""

    # Answers without a token. AC5 names the only three.
    public: bool = False
    # (Tenant attribute, code) of the row the path's `{id}` is filled with.
    target: tuple[str, str] | None = None
    # For a list: which rows it returns, a name `_expected_ids` understands.
    lists: str | None = None
    # JSON body of a valid request.
    body: dict[str, str] | None = None


LOGIN = ("POST", "/auth/login")

# Every route of the API. `test_every_route_is_in_the_audit` keeps it complete.
ROUTES: dict[RouteKey, Route] = {
    ("GET", "/health"): Route(public=True),
    ("GET", "/auth/finishers"): Route(public=True),
    # The body names the finisher to sign in as: see `_body`.
    LOGIN: Route(public=True, body={}),
    ("GET", "/me"): Route(),
    ("GET", "/summary"): Route(),
    ("GET", "/toys"): Route(lists="toys"),
    ("GET", "/toys/{toy_id}"): Route(target=("toys", "TOY-0092")),
    ("GET", "/parts"): Route(lists="parts"),
    ("GET", "/parts/{part_id}"): Route(target=("parts", "PRT-0006")),
    ("GET", "/suppliers"): Route(lists="suppliers"),
    ("GET", "/suppliers/{supplier_id}"): Route(target=("suppliers", "SUP-001")),
    ("GET", "/affected-toys"): Route(lists="affected toys"),
    ("GET", "/flags"): Route(lists="flags"),
    # Flag what is not flagged, unflag what is.
    ("POST", "/suppliers/{supplier_id}/flag"): Route(target=("suppliers", "SUP-002"), body=REASON),
    ("POST", "/suppliers/{supplier_id}/unflag"): Route(
        target=("suppliers", "SUP-001"), body=REASON
    ),
    ("POST", "/factories/{factory_id}/flag"): Route(target=("factories", "FAC-0008"), body=REASON),
    ("POST", "/factories/{factory_id}/unflag"): Route(
        target=("factories", "FAC-0007"), body=REASON
    ),
}

PUBLIC = {key for key, route in ROUTES.items() if route.public}
PROTECTED = sorted(key for key, route in ROUTES.items() if not route.public)
READS = [key for key in PROTECTED if key[0] == "GET"]
WRITES = [key for key in PROTECTED if key[0] != "GET"]
BY_ID = [key for key in PROTECTED if ROUTES[key].target is not None]
LISTS = [key for key in PROTECTED if ROUTES[key].lists is not None]

# Routes FastAPI serves outside the OpenAPI document: the document itself and
# its viewer. Static, the same for everyone, and public (spec.md, AC5).
DOCUMENTATION = {
    f"{API_PREFIX}/openapi.json",
    f"{API_PREFIX}/docs",
    "/docs/oauth2-redirect",
}

# Rows of the other finisher to aim at, by Tenant attribute (AC2): flagged and
# unflagged ones, so neither an existing flag nor its absence gives a foreign id away.
FOREIGN_CODES = {
    "toys": ["TOY-0092"],
    "parts": ["PRT-0006"],
    "suppliers": ["SUP-001", "SUP-002"],
    "factories": ["FAC-0003", "FAC-0007", "FAC-0008"],
}

# Query parameters that take an id, and a row of the caller's that matches something.
ID_FILTERS: dict[tuple[str, str], tuple[str, str]] = {
    ("/flags", "supplier_id"): ("suppliers", "SUP-001"),
    ("/flags", "factory_id"): ("factories", "FAC-0007"),
    ("/affected-toys", "supplier_id"): ("suppliers", "SUP-001"),
    ("/affected-toys", "factory_id"): ("factories", "FAC-0007"),
}

# Where a request could try to name another finisher (AC3).
SMUGGLE = ["query", "header", "cookie", "body", "token claim"]


def _id(key: RouteKey) -> str:
    return f"{key[0]} {key[1]}"


def _params(keys: list[RouteKey]) -> list[Any]:
    return [pytest.param(key, id=_id(key)) for key in keys]


def _path(key: RouteKey, row_id: uuid.UUID | None = None) -> str:
    return re.sub(r"\{\w+\}", str(row_id), key[1])


def _own_id(key: RouteKey, tenant: Tenant) -> uuid.UUID | None:
    target = ROUTES[key].target
    return None if target is None else getattr(tenant, target[0])[target[1]]


def _body(key: RouteKey, tenant: Tenant) -> dict[str, str] | None:
    return {"finisher_id": str(tenant.finisher_id)} if key == LOGIN else ROUTES[key].body


async def _call(
    client: AsyncClient,
    key: RouteKey,
    tenant: Tenant,
    headers: dict[str, str] | None = None,
    *,
    row_id: uuid.UUID | None = None,
    params: dict[str, str] | None = None,
    json: dict[str, str] | None = None,
) -> Response:
    """A valid request to the route about `tenant`'s own row, unless told otherwise."""
    return await client.request(
        key[0],
        _path(key, row_id or _own_id(key, tenant)),
        headers=headers,
        params=params,
        json=json if json is not None else _body(key, tenant),
    )


def _token(subject: uuid.UUID, secret: str | None = None, **claims: Any) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(subject), "iat": now, "exp": now + timedelta(hours=1), **claims}
    return jwt.encode(payload, secret or get_settings().jwt_secret, algorithm=ALGORITHM)


UUID_RE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def _uuids(body: str) -> set[uuid.UUID]:
    return {uuid.UUID(match) for match in UUID_RE.findall(body)}


# --------------------------------------------------------------------- fixtures


@pytest.fixture(autouse=True)
async def flags_for_both(
    seeded: dict[str, Tenant], owner_engine: AsyncEngine
) -> AsyncIterator[None]:
    """Give FIN-001 and FIN-004 the same three flags each, and remove every flag afterwards."""
    async with owner_engine.begin() as conn:
        # TRUNCATE is not subject to Row-Level Security.
        await conn.execute(text("TRUNCATE flags"))
        for code in (TENANT_A, TENANT_B):
            tenant = await insert_flags(conn, seeded[code])
            await act_as(conn, tenant.finisher_id)
            await conn.execute(
                insert(Flag),
                [
                    {
                        "id": uuid.uuid4(),
                        "finisher_id": tenant.finisher_id,
                        "supplier_id": None,
                        "factory_id": tenant.factories["FAC-0007"],
                        "reason": "site visit",
                        "flagged_by": tenant.user_id,
                    }
                ],
            )
            await act_as(conn, None)
    yield
    async with owner_engine.begin() as conn:
        await conn.execute(text("TRUNCATE flags"))


@pytest.fixture(scope="module")
async def row_owner(seeded: dict[str, Tenant], owner_engine: AsyncEngine) -> dict[uuid.UUID, str]:
    """The finisher code that owns each seeded id: every row of every tenant
    table but `flags`, and each finisher and user. Read past the API."""
    owner: dict[uuid.UUID, str] = {}
    async with owner_engine.connect() as conn:
        for tenant in seeded.values():
            owner[tenant.finisher_id] = owner[tenant.user_id] = tenant.code
            await act_as(conn, tenant.finisher_id)
            for table in TENANT_TABLES:
                if table != "flags":
                    ids = await conn.scalars(text(f"SELECT id FROM {table}"))
                    owner.update(dict.fromkeys(ids, tenant.code))
    return owner


@pytest.fixture
def stored_flags(
    owner_engine: AsyncEngine, seeded: dict[str, Tenant]
) -> Callable[[], Any]:  # async () -> {finisher code: {flag id: row}}
    """Every flag row in the database, by finisher, read past the API."""

    async def read() -> dict[str, dict[uuid.UUID, tuple[Any, ...]]]:
        flags = {}
        async with owner_engine.connect() as conn:
            for tenant in seeded.values():
                await act_as(conn, tenant.finisher_id)
                rows = (await conn.execute(text("SELECT * FROM flags"))).all()
                assert all(row.finisher_id == tenant.finisher_id for row in rows)
                flags[tenant.code] = {row.id: tuple(row) for row in rows}
        return flags

    return read


@pytest.fixture
def assert_only(
    row_owner: dict[uuid.UUID, str], stored_flags: Callable[[], Any]
) -> Callable[..., Any]:  # async (finisher code, response text) -> None
    """Fail unless every UUID anywhere in a response belongs to the caller's finisher."""

    async def check(code: str, body: str, *, expect_ids: bool = True) -> None:
        owner = dict(row_owner)
        for finisher, flags in (await stored_flags()).items():
            owner.update(dict.fromkeys(flags, finisher))
        found = _uuids(body)
        assert found or not expect_ids, "the response has no id to check"
        strangers = {str(u): owner.get(u, "no row") for u in found if owner.get(u) != code}
        assert not strangers, f"ids that are not {code}'s: {strangers}"

    return check


async def _all_pages(
    client: AsyncClient, path: str, headers: dict[str, str]
) -> tuple[list[dict[str, Any]], int, str]:
    """Every item of a list, its `total`, and the raw text of every page."""
    items: list[dict[str, Any]] = []
    raw = ""
    while True:
        response = await client.get(
            path, params={"limit": PAGE, "offset": len(items)}, headers=headers
        )
        assert response.status_code == 200, response.text
        page = response.json()
        items += page["items"]
        raw += response.text
        if not page["items"] or len(items) >= page["total"]:
            return items, page["total"], raw


# ------------------------------------------------- the table covers every route


def _served() -> Iterator[tuple[str, str, Any]]:
    """(method, full path, route) for everything the application serves."""
    for route in iter_route_contexts(app.routes):
        for method in sorted(set(route.methods or ()) - {"HEAD", "OPTIONS"}):
            yield method, route.path, route


def _schema(spec: dict[str, Any], operation: dict[str, Any]) -> dict[str, Any]:
    schema = (
        operation["responses"].get("200", {}).get("content", {}).get("application/json", {})
    ).get("schema", {})
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    return schema


def _operations() -> dict[RouteKey, dict[str, Any]]:
    return {
        (method.upper(), path.removeprefix(API_PREFIX)): operation
        for path, methods in app.openapi()["paths"].items()
        for method, operation in methods.items()
    }


def test_every_route_is_in_the_audit() -> None:
    """A route added to the application must be added to `ROUTES`, or this fails."""
    described = {
        (method, path.removeprefix(API_PREFIX))
        for method, path, route in _served()
        if route.include_in_schema
    }

    assert described == set(ROUTES)
    assert set(_operations()) == set(ROUTES)


def test_nothing_is_served_outside_the_openapi_document_but_the_document_itself() -> None:
    hidden = {path for _, path, route in _served() if not route.include_in_schema}

    assert hidden == DOCUMENTATION
    assert all(path.startswith(API_PREFIX) for _, path, r in _served() if r.include_in_schema)


def test_only_the_three_routes_of_ac5_are_public() -> None:
    assert {("GET", "/health"), ("GET", "/auth/finishers"), LOGIN} == PUBLIC


@pytest.mark.parametrize("key", _params(sorted(ROUTES)))
def test_the_audit_describes_the_route_as_the_openapi_document_does(key: RouteKey) -> None:
    """`ROUTES` cannot call a route public, or miss that it takes an id, returns
    a list or reads a body: each of those decides which checks below run."""
    spec = app.openapi()
    operation = _operations()[key]
    route = ROUTES[key]
    parameters = operation.get("parameters", [])
    properties = _schema(spec, operation).get("properties", {})

    assert ("security" not in operation) == route.public
    assert [p["name"] for p in parameters if p["in"] == "path"] == re.findall(r"\{(\w+)\}", key[1])
    assert len(re.findall(r"\{", key[1])) == (0 if route.target is None else 1)
    assert ("requestBody" in operation) == (route.body is not None)
    assert ({"items", "total"} <= set(properties)) == (route.lists is not None)
    # A query parameter that takes an id needs its own foreign-id check.
    id_filters = {
        (key[1], p["name"]) for p in parameters if p["in"] == "query" and "id" in p["name"]
    }
    assert id_filters == {f for f in ID_FILTERS if f[0] == key[1]}


def test_every_kind_of_id_in_a_path_has_foreign_rows_to_aim_at() -> None:
    assert {ROUTES[key].target[0] for key in BY_ID} == set(FOREIGN_CODES)  # type: ignore[index]


# ----------------------------------- a session only through the request dependency


def _dependencies(dependant: Any) -> set[Any]:
    found = set()
    for sub in dependant.dependencies:
        found.add(sub.call)
        found |= _dependencies(sub)
    return found


@pytest.mark.parametrize("key", _params(sorted(ROUTES)))
def test_route_reaches_the_database_only_as_its_kind_may(key: RouteKey) -> None:
    """A protected route depends on `request_context`, which scopes the session
    to the caller's finisher; nothing else hands it a connection."""
    (route,) = [
        r for method, path, r in _served() if (method, path) == (key[0], API_PREFIX + key[1])
    ]
    dependencies = _dependencies(route.dependant)

    assert (request_context in dependencies) == (not ROUTES[key].public)
    assert (public_connection in dependencies) == (key[1].startswith("/auth/"))
    # Nothing from outside the API package that could open a second way in.
    assert all(
        getattr(d, "__module__", "").startswith(("fastapi.", "app.api.")) for d in dependencies
    )


def _modules() -> dict[str, ast.Module]:
    return {
        path.relative_to(APP_DIR).as_posix(): ast.parse(path.read_text())
        for path in sorted(APP_DIR.rglob("*.py"))
    }


def _imports(tree: ast.Module) -> set[tuple[str, str]]:
    """(module, name) for every `from module import name`, and (module, "") for `import module`."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found |= {(node.module or "", alias.name) for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {(alias.name, "") for alias in node.names}
    return found


def _importers(module: str, name: str) -> set[str]:
    """Files under app/ that import `name` from `module`, or the module whole."""
    return {
        file
        for file, tree in _modules().items()
        if _imports(tree) & {(module, name), (module, "*"), (module, "")}
    }


def _uses(file: str, name: str) -> set[str]:
    """How `name` is used in a file: the attribute taken from it, or "" for any other use."""
    tree = _modules()[file]
    attributes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == name
    ]
    loads = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == name]
    return {node.attr for node in attributes} | ({""} if len(loads) > len(attributes) else set())


def test_the_engine_is_imported_only_where_the_spec_allows() -> None:
    """The request dependency, `/health` and the shutdown hook. Everything else
    gets a session from `Context`, already scoped to the caller's finisher."""
    assert _importers("app.db", "engine") == {"api/deps.py", "api/health.py", "main.py"}
    # /health takes a connection for `SELECT 1`; main only closes the pool.
    assert _uses("api/health.py", "engine") == {"connect"}
    assert _uses("main.py", "engine") == {"dispose"}
    assert not any(
        module == "app" and name == "db"
        for t in _modules().values()
        for module, name in _imports(t)
    )


def test_the_tenantless_connection_is_used_only_by_the_public_auth_endpoints() -> None:
    users = _importers("app.api.deps", "PublicConnection") | _importers(
        "app.api.deps", "public_connection"
    )

    assert users == {"api/auth.py"}
    assert _importers("app.api.deps", "engine") == set()


def test_no_endpoint_module_makes_its_own_engine_or_session() -> None:
    """Nothing under app/api builds an engine, a session or a connection of its
    own, and nothing but the seed and Alembic can connect as the owner role."""
    makers = {"create_async_engine", "create_engine", "async_sessionmaker", "sessionmaker"}
    sessions = {"AsyncSession", "Session", "AsyncConnection", "Connection"}
    for file, tree in _modules().items():
        calls = {
            getattr(node.func, "id", getattr(node.func, "attr", None))
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
        }
        attributes = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imported = _imports(tree)
        if file not in ("db.py", "seed.py"):
            assert not calls & makers, f"{file} creates an engine"
        if file != "api/deps.py":
            assert not calls & sessions, f"{file} opens a session of its own"
        if file not in ("config.py", "seed.py"):
            assert "owner_database_url" not in attributes, f"{file} connects as the owner"
            assert not any(module == "app.seed" for module, _ in imported), f"{file} uses the seed"
        if file.startswith("api/"):
            assert not any(module in ("asyncpg", "psycopg") for module, _ in imported), file


# ------------------------------------------------------------------------- AC5


@pytest.mark.parametrize("key", _params(PROTECTED))
async def test_ac5_route_returns_the_same_401_without_a_valid_token(
    key: RouteKey,
    client: AsyncClient,
    seeded: dict[str, Tenant],
    stored_flags: Callable[[], Any],
) -> None:
    """Whatever is wrong with the token, and whether the id is the caller's own,
    another finisher's or nobody's: nothing but `401`, and nothing written."""
    a, b = seeded[TENANT_A], seeded[TENANT_B]
    long_ago = datetime.now(UTC) - timedelta(hours=9)
    wrong = {
        "no header": {},
        "empty": {"Authorization": ""},
        "not a token": {"Authorization": "Bearer not-a-token"},
        "no scheme": {"Authorization": create_access_token(a.user_id)},
        "basic": {"Authorization": f"Basic {create_access_token(a.user_id)}"},
        "wrong secret": {"Authorization": f"Bearer {_token(a.user_id, secret='x' * 32)}"},
        "expired": {"Authorization": f"Bearer {create_access_token(a.user_id, now=long_ago)}"},
        "unknown user": {"Authorization": f"Bearer {create_access_token(uuid.uuid4())}"},
        "finisher id as subject": {"Authorization": f"Bearer {_token(a.finisher_id)}"},
        "token in the query": {},
    }
    ids = [None] if ROUTES[key].target is None else [_own_id(key, a), _own_id(key, b), uuid.uuid4()]
    before = await stored_flags()

    for case, headers in wrong.items():
        params = {"access_token": create_access_token(a.user_id)} if "query" in case else None
        for row_id in ids:
            response = await _call(client, key, a, headers, row_id=row_id, params=params)

            assert response.status_code == 401, f"{case}: {response.text}"
            assert response.json() == NOT_AUTHENTICATED, case
            assert response.headers["www-authenticate"] == "Bearer", case
    assert await stored_flags() == before


@pytest.mark.parametrize("key", _params(sorted(PUBLIC)))
async def test_ac5_public_route_answers_without_a_token(
    key: RouteKey, client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    response = await _call(client, key, seeded[TENANT_A])

    assert response.status_code == 200, response.text


async def test_ac5_health_returns_no_data(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.json() == {"status": "ok"}


async def test_ac5_public_routes_show_no_tenant_row(
    client: AsyncClient, seeded: dict[str, Tenant], row_owner: dict[uuid.UUID, str]
) -> None:
    """What can be read without a token names finishers (the login picker) and
    the user signed in as, and no row of any tenant table."""
    public = {t.finisher_id for t in seeded.values()} | {t.user_id for t in seeded.values()}
    bodies = [(await _call(client, key, seeded[TENANT_A])).text for key in sorted(PUBLIC)]
    bodies += [(await client.get(path.removeprefix(API_PREFIX))).text for path in DOCUMENTATION]

    for body in bodies:
        assert not (_uuids(body) & set(row_owner)) - public


# ------------------------------------------------------------------------- AC1


async def _expected_ids(
    kind: str, tenant: Tenant, owner_engine: AsyncEngine
) -> tuple[set[uuid.UUID], int | None]:
    """The ids a list must return for `tenant`, and the count the seed table
    in spec.md gives for it (None where the seed says nothing)."""
    if kind in ("toys", "parts", "suppliers"):
        return set(getattr(tenant, kind).values()), SEED_ROWS[tenant.code][kind]
    async with owner_engine.connect() as conn:
        await act_as(conn, tenant.finisher_id)
        if kind == "flags":
            sql = "SELECT id FROM flags WHERE finisher_id = :finisher"
        elif kind == "affected toys":
            # Written out here, apart from the application's own trace query.
            sql = """
                SELECT DISTINCT b.toy_id
                FROM bom_lines b
                JOIN part_sources s ON s.part_id = b.part_id
                JOIN factories f ON f.id = s.factory_id
                JOIN flags g ON g.cleared_at IS NULL
                            AND (g.factory_id = f.id OR g.supplier_id = f.supplier_id)
                WHERE b.finisher_id = :finisher AND s.finisher_id = :finisher
                  AND f.finisher_id = :finisher AND g.finisher_id = :finisher
            """
        else:
            raise AssertionError(f"_expected_ids does not know the list {kind!r}")
        return set(await conn.scalars(text(sql), {"finisher": tenant.finisher_id})), None


@pytest.mark.parametrize("finisher", sorted(SEED_ROWS))
@pytest.mark.parametrize("key", _params(LISTS))
async def test_ac1_list_returns_exactly_the_callers_rows(
    key: RouteKey,
    finisher: str,
    client: AsyncClient,
    auth: Auth,
    seeded: dict[str, Tenant],
    owner_engine: AsyncEngine,
    assert_only: Callable[..., Any],
) -> None:
    """Every list, as every finisher: the rows are that finisher's, all of them
    and no others, and nothing nested inside them belongs to anyone else."""
    kind = ROUTES[key].lists
    assert kind is not None
    expected, seed_count = await _expected_ids(kind, seeded[finisher], owner_engine)

    items, total, raw = await _all_pages(client, key[1], auth(finisher))

    ids = [uuid.UUID(item["toy"]["id"] if "toy" in item else item["id"]) for item in items]
    assert len(ids) == len(set(ids)) == total
    assert set(ids) == expected
    if seed_count is not None:
        assert total == seed_count
    await assert_only(finisher, raw, expect_ids=bool(expected))


async def test_ac1_the_two_finishers_under_test_have_rows_in_every_list(
    client: AsyncClient, auth: Auth
) -> None:
    """So the test above is not satisfied by empty lists: with `SUP-001` flagged,
    FIN-001 has the 27 affected toys of AC14, and both have their three flags."""
    for finisher, affected in ((TENANT_A, 27), (TENANT_B, None)):
        totals = {
            key[1]: (await client.get(key[1], headers=auth(finisher))).json()["total"]
            for key in LISTS
        }

        assert all(total > 0 for total in totals.values()), totals
        assert totals["/flags"] == 3
        assert affected is None or totals["/affected-toys"] == affected


@pytest.mark.parametrize("finisher", [TENANT_A, TENANT_B])
@pytest.mark.parametrize("key", _params([k for k in READS if k not in LISTS]))
async def test_ac1_single_resource_holds_only_the_callers_rows(
    key: RouteKey,
    finisher: str,
    client: AsyncClient,
    auth: Auth,
    seeded: dict[str, Tenant],
    assert_only: Callable[..., Any],
) -> None:
    response = await _call(client, key, seeded[finisher], auth(finisher))

    assert response.status_code == 200, response.text
    # /summary is numbers only.
    await assert_only(finisher, response.text, expect_ids=key[1] != "/summary")


async def test_ac1_summary_counts_match_the_seed(client: AsyncClient, auth: Auth) -> None:
    for finisher, rows in SEED_ROWS.items():
        summary = (await client.get("/summary", headers=auth(finisher))).json()

        assert summary["toy_count"] == rows["toys"]
        assert summary["supplier_count"] == rows["suppliers"]


# ------------------------------------------------------------------------- AC2


@pytest.mark.parametrize("key", _params(BY_ID))
async def test_ac2_another_finishers_id_is_the_404_of_an_unknown_id(
    key: RouteKey,
    client: AsyncClient,
    auth: Auth,
    seeded: dict[str, Tenant],
    stored_flags: Callable[[], Any],
) -> None:
    """Reads and writes alike, and in both directions. FIN-004's `SUP-001` and
    `FAC-0007` carry an active flag, so an unflag that got through would show."""
    target = ROUTES[key].target
    assert target is not None
    before = await stored_flags()

    for me, other in ((TENANT_A, TENANT_B), (TENANT_B, TENANT_A)):
        unknown = await _call(client, key, seeded[me], auth(me), row_id=uuid.uuid4())
        assert unknown.status_code == 404, unknown.text

        for code in FOREIGN_CODES[target[0]]:
            foreign_id = getattr(seeded[other], target[0])[code]
            assert foreign_id != getattr(seeded[me], target[0])[code]

            foreign = await _call(client, key, seeded[me], auth(me), row_id=foreign_id)

            assert foreign.status_code == 404, f"{code}: {foreign.text}"
            assert foreign.content == unknown.content
            assert foreign.headers["content-type"] == unknown.headers["content-type"]
            assert str(foreign_id) not in foreign.text
    assert await stored_flags() == before

    # The same request with the caller's own id is accepted, so the 404s above
    # are about whose row it is and not about the request.
    own = await _call(client, key, seeded[TENANT_A], auth(TENANT_A))
    assert own.status_code in (200, 201), own.text


@pytest.mark.parametrize(("path", "name"), sorted(ID_FILTERS))
async def test_ac2_another_finishers_id_as_a_filter_matches_nothing(
    path: str, name: str, client: AsyncClient, auth: Auth, seeded: dict[str, Tenant]
) -> None:
    """An id filter is not a `404` route (spec.md, "Read"): a foreign id gives
    the same empty list as an unknown one."""
    attribute, code = ID_FILTERS[(path, name)]
    headers = auth(TENANT_A)

    own = await client.get(
        path, params={name: str(getattr(seeded[TENANT_A], attribute)[code])}, headers=headers
    )
    foreign = await client.get(
        path, params={name: str(getattr(seeded[TENANT_B], attribute)[code])}, headers=headers
    )
    unknown = await client.get(path, params={name: str(uuid.uuid4())}, headers=headers)

    assert own.json()["total"] > 0
    assert foreign.status_code == unknown.status_code == 200
    assert foreign.json()["total"] == 0
    assert foreign.content == unknown.content


# ------------------------------------------------------------------------- AC3


def _smuggle(
    where: str, key: RouteKey, me: Tenant, other: Tenant, headers: dict[str, str]
) -> dict[str, Any]:
    """Request arguments that name `other`'s finisher in one place, as `me`."""
    names = ("finisher_id", "finisherId", "finisher", "tenant_id")
    wanted = dict.fromkeys(names, str(other.finisher_id))
    args: dict[str, Any] = {"headers": dict(headers), "params": None, "json": None}
    if where == "query":
        args["params"] = wanted
    elif where == "header":
        args["headers"] |= {
            "X-Finisher-Id": wanted["finisher_id"],
            "Finisher-Id": wanted["finisher_id"],
            "X-Tenant-Id": wanted["finisher_id"],
            "X-User-Id": str(other.user_id),
        }
    elif where == "cookie":
        args["headers"]["Cookie"] = "; ".join(f"{name}={value}" for name, value in wanted.items())
    elif where == "body":
        args["json"] = (_body(key, me) or {}) | wanted | {"user_id": str(other.user_id)}
    elif where == "token claim":
        token = _token(me.user_id, **wanted, user_id=str(other.user_id))
        args["headers"]["Authorization"] = f"Bearer {token}"
    else:
        raise AssertionError(where)
    return args


@pytest.mark.parametrize("where", SMUGGLE)
@pytest.mark.parametrize("key", _params(READS))
async def test_ac3_naming_another_finisher_changes_no_read(
    key: RouteKey, where: str, client: AsyncClient, auth: Auth, seeded: dict[str, Tenant]
) -> None:
    """Byte for byte the answer without it. FIN-004 has different ids for
    everything, so any effect at all would change the bytes."""
    me, other = seeded[TENANT_A], seeded[TENANT_B]
    plain = await _call(client, key, me, auth(TENANT_A))

    smuggled = await _call(client, key, me, **_smuggle(where, key, me, other, auth(TENANT_A)))

    assert plain.status_code == smuggled.status_code == 200, smuggled.text
    assert smuggled.content == plain.content


@pytest.mark.parametrize("where", SMUGGLE)
@pytest.mark.parametrize("key", _params(WRITES))
async def test_ac3_naming_another_finisher_changes_no_write(
    key: RouteKey,
    where: str,
    client: AsyncClient,
    auth: Auth,
    seeded: dict[str, Tenant],
    stored_flags: Callable[[], Any],
    assert_only: Callable[..., Any],
) -> None:
    """The write lands on the caller's own row, is recorded as the caller's, and
    leaves every other finisher's flags as they were."""
    me, other = seeded[TENANT_A], seeded[TENANT_B]
    before = await stored_flags()

    response = await _call(client, key, me, **_smuggle(where, key, me, other, auth(TENANT_A)))

    assert response.status_code in (200, 201), response.text
    flag = response.json()
    assert flag is not None, "the route had nothing to do: pick another target in ROUTES"
    await assert_only(TENANT_A, response.text)
    after = await stored_flags()
    assert {code: flags for code, flags in after.items() if code != TENANT_A} == {
        code: flags for code, flags in before.items() if code != TENANT_A
    }
    changed = {
        flag_id for flag_id, row in after[TENANT_A].items() if before[TENANT_A].get(flag_id) != row
    }
    assert changed == {uuid.UUID(flag["id"])}
    assert flag["flagged_by"]["id"] == str(me.user_id)
    assert flag["active"] is key[1].endswith("/flag")
    assert (flag["cleared_by"] or {"id": str(me.user_id)})["id"] == str(me.user_id)


async def test_ac3_login_is_the_only_request_whose_body_chooses_a_finisher(
    client: AsyncClient, seeded: dict[str, Tenant]
) -> None:
    """The one place a finisher id in a request means something, and there it
    picks who signs in: the token it returns is for that finisher's user."""
    for tenant in (seeded[TENANT_A], seeded[TENANT_B]):
        login = (
            await client.post("/auth/login", json={"finisher_id": str(tenant.finisher_id)})
        ).json()

        me = await client.get("/me", headers={"Authorization": f"Bearer {login['access_token']}"})

        assert me.json()["finisher"]["id"] == login["finisher"]["id"] == str(tenant.finisher_id)
        claims = jwt.decode(login["access_token"], options={"verify_signature": False})
        assert set(claims) == {"sub", "iat", "exp"}


def test_no_route_declares_a_parameter_that_could_select_a_finisher() -> None:
    """Application layer of spec.md "Tenant isolation": nothing in a path, query
    string, header, cookie or body is a finisher or a user. Login is the exception."""
    spec = app.openapi()
    forbidden = re.compile(r"finisher|tenant|user", re.IGNORECASE)

    for key, operation in _operations().items():
        names = [p["name"] for p in operation.get("parameters", [])]
        body = operation.get("requestBody", {}).get("content", {}).get("application/json", {})
        ref = body.get("schema", {}).get("$ref")
        if ref is not None:
            names += spec["components"]["schemas"][ref.rsplit("/", 1)[1]].get("properties", {})
        offending = [name for name in names if forbidden.search(name)]

        assert offending == (["finisher_id"] if key == LOGIN else []), _id(key)
