"""Flag, unflag and the flag history (docs/spec.md, "Write", the Flag shape,
D2 to D6; AC20, AC21, AC22 and the history half of AC19; roadmap phase 5).

Every request here commits for real, so `no_flags` empties `flags` around each test.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.tenants import Tenant, act_as

Auth = Callable[[str], dict[str, str]]

FLAG_KEYS = {
    "id",
    "target",
    "supplier",
    "factory",
    "reason",
    "flagged_by",
    "flagged_at",
    "cleared_reason",
    "cleared_by",
    "cleared_at",
    "active",
}

# (route prefix, Tenant attribute, code). FAC-0007 belongs to SUP-001.
SUPPLIER = ("suppliers", "SUP-001")
FACTORY = ("factories", "FAC-0007")
TARGETS = [pytest.param(SUPPLIER, id="supplier"), pytest.param(FACTORY, id="factory")]
ACTIONS = ["flag", "unflag"]

CONCURRENT_REQUESTS = 8


def _id(tenant: Tenant, target: tuple[str, str]) -> uuid.UUID:
    kind, code = target
    return getattr(tenant, kind)[code]


def _url(tenant: Tenant, target: tuple[str, str], action: str) -> str:
    return f"/{target[0]}/{_id(tenant, target)}/{action}"


@pytest.fixture(autouse=True)
async def no_flags(owner_engine: AsyncEngine) -> AsyncIterator[None]:
    async def truncate() -> None:
        async with owner_engine.begin() as conn:
            # TRUNCATE is not subject to Row-Level Security.
            await conn.execute(text("TRUNCATE flags"))

    await truncate()
    yield
    await truncate()


@pytest.fixture
def stored_flags(
    owner_engine: AsyncEngine, seeded: dict[str, Tenant]
) -> Callable[[], Any]:  # async () -> list[Row]
    """Every flag row in the database, across all finishers, read past the API."""

    async def read() -> list[Row[Any]]:
        rows: list[Row[Any]] = []
        async with owner_engine.connect() as conn:
            for tenant in seeded.values():
                await act_as(conn, tenant.finisher_id)
                rows += (await conn.execute(text("SELECT * FROM flags"))).all()
        return rows

    return read


@pytest.fixture
def fin1(seeded: dict[str, Tenant]) -> Tenant:
    return seeded["FIN-001"]


@pytest.fixture
def fin4(seeded: dict[str, Tenant]) -> Tenant:
    return seeded["FIN-004"]


async def _post(
    client: AsyncClient, auth: Auth, tenant: Tenant, target: tuple[str, str], action: str, reason
) -> Response:
    return await client.post(
        _url(tenant, target, action), json={"reason": reason}, headers=auth(tenant.code)
    )


# --- Flagging ---------------------------------------------------------------


async def test_flagging_a_supplier_returns_201_and_the_new_flag(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags
) -> None:
    response = await _post(client, auth, fin1, SUPPLIER, "flag", "  audit finding \n")

    assert response.status_code == 201
    flag = response.json()
    assert set(flag) == FLAG_KEYS
    assert flag["target"] == "supplier"
    assert set(flag["supplier"]) == {"id", "code", "name"}
    assert flag["supplier"]["id"] == str(fin1.suppliers["SUP-001"])
    assert flag["supplier"]["code"] == "SUP-001"
    assert flag["factory"] is None
    assert flag["reason"] == "audit finding"  # trimmed
    assert flag["flagged_by"]["id"] == str(fin1.user_id)
    assert set(flag["flagged_by"]) == {"id", "display_name"}
    assert datetime.fromisoformat(flag["flagged_at"]).utcoffset() is not None
    assert (flag["cleared_reason"], flag["cleared_by"], flag["cleared_at"]) == (None, None, None)
    assert flag["active"] is True

    [row] = await stored_flags()
    assert str(row.id) == flag["id"]
    assert (row.finisher_id, row.supplier_id, row.factory_id) == (
        fin1.finisher_id,
        fin1.suppliers["SUP-001"],
        None,
    )
    assert row.reason == "audit finding"


async def test_flagging_a_factory_names_the_factory_and_its_owning_supplier(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags
) -> None:
    response = await _post(client, auth, fin1, FACTORY, "flag", "press report")

    assert response.status_code == 201
    flag = response.json()
    assert set(flag) == FLAG_KEYS
    assert flag["target"] == "factory"
    assert set(flag["factory"]) == {"id", "code", "name"}
    assert flag["factory"]["id"] == str(fin1.factories["FAC-0007"])
    assert flag["factory"]["code"] == "FAC-0007"
    assert flag["supplier"]["id"] == str(fin1.suppliers["SUP-001"])
    assert flag["supplier"]["code"] == "SUP-001"
    assert flag["active"] is True

    [row] = await stored_flags()
    # The row targets the factory only; the supplier in the response is derived.
    assert (row.supplier_id, row.factory_id) == (None, fin1.factories["FAC-0007"])


@pytest.mark.parametrize("target", TARGETS)
async def test_ac20_flagging_again_returns_200_and_the_original_flag(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    first = await _post(client, auth, fin1, target, "flag", "original reason")
    second = await _post(client, auth, fin1, target, "flag", "a different reason")

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json() == first.json()
    assert second.json()["reason"] == "original reason"
    rows = await stored_flags()
    assert len(rows) == 1
    assert rows[0].reason == "original reason"


@pytest.mark.parametrize("target", TARGETS)
async def test_ac20_concurrent_flag_requests_produce_exactly_one_active_flag(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    responses = await asyncio.gather(
        *(
            _post(client, auth, fin1, target, "flag", f"reason {n}")
            for n in range(CONCURRENT_REQUESTS)
        )
    )

    assert sorted(r.status_code for r in responses) == [200] * (CONCURRENT_REQUESTS - 1) + [201]
    [created] = [r.json() for r in responses if r.status_code == 201]
    assert all(r.json() == created for r in responses)
    rows = await stored_flags()
    assert len(rows) == 1
    assert rows[0].cleared_at is None
    assert rows[0].reason == created["reason"]


async def test_the_same_supplier_code_can_be_flagged_by_two_finishers(
    client: AsyncClient, auth: Auth, fin1: Tenant, fin4: Tenant, stored_flags
) -> None:
    a = await _post(client, auth, fin1, SUPPLIER, "flag", "from one")
    b = await _post(client, auth, fin4, SUPPLIER, "flag", "from four")

    assert (a.status_code, b.status_code) == (201, 201)
    assert a.json()["id"] != b.json()["id"]
    assert b.json()["supplier"]["id"] == str(fin4.suppliers["SUP-001"])
    assert len(await stored_flags()) == 2


# --- Unflagging -------------------------------------------------------------


@pytest.mark.parametrize("target", TARGETS)
async def test_unflagging_returns_the_cleared_flag(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    flagged = (await _post(client, auth, fin1, target, "flag", "audit finding")).json()

    response = await _post(client, auth, fin1, target, "unflag", "  audit passed  ")

    assert response.status_code == 200
    cleared = response.json()
    assert set(cleared) == FLAG_KEYS
    assert cleared["active"] is False
    assert cleared["cleared_reason"] == "audit passed"  # trimmed
    assert cleared["cleared_by"] == flagged["flagged_by"]
    assert datetime.fromisoformat(cleared["cleared_at"]) >= datetime.fromisoformat(
        flagged["flagged_at"]
    )
    # Clearing changes the three cleared_* fields and `active`, nothing else.
    unchanged = FLAG_KEYS - {"active", "cleared_reason", "cleared_by", "cleared_at"}
    assert {k: cleared[k] for k in unchanged} == {k: flagged[k] for k in unchanged}

    [row] = await stored_flags()
    assert (row.cleared_reason, row.cleared_by) == ("audit passed", fin1.user_id)
    assert row.cleared_at is not None


@pytest.mark.parametrize("target", TARGETS)
async def test_ac21_unflagging_an_unflagged_target_returns_200_null_and_writes_nothing(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    response = await _post(client, auth, fin1, target, "unflag", "nothing to clear")

    assert response.status_code == 200
    assert response.content == b"null"
    assert await stored_flags() == []


@pytest.mark.parametrize("target", TARGETS)
async def test_unflagging_twice_clears_once_and_keeps_the_first_reason(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    await _post(client, auth, fin1, target, "flag", "audit finding")
    first = await _post(client, auth, fin1, target, "unflag", "first")
    second = await _post(client, auth, fin1, target, "unflag", "second")

    assert first.json()["cleared_reason"] == "first"
    assert (second.status_code, second.json()) == (200, None)
    [row] = await stored_flags()
    assert row.cleared_reason == "first"


@pytest.mark.parametrize("target", TARGETS)
async def test_concurrent_unflag_requests_clear_the_flag_once(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    flagged = (await _post(client, auth, fin1, target, "flag", "audit finding")).json()

    responses = await asyncio.gather(
        *(
            _post(client, auth, fin1, target, "unflag", f"clear {n}")
            for n in range(CONCURRENT_REQUESTS)
        )
    )

    assert all(r.status_code == 200 for r in responses)
    [cleared] = [r.json() for r in responses if r.json() is not None]
    assert cleared["id"] == flagged["id"]
    [row] = await stored_flags()
    assert row.cleared_reason == cleared["cleared_reason"]


@pytest.mark.parametrize("target", TARGETS)
async def test_flagging_after_a_clear_creates_a_new_flag_and_keeps_the_old_one(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    first = (await _post(client, auth, fin1, target, "flag", "first finding")).json()
    await _post(client, auth, fin1, target, "unflag", "resolved")

    response = await _post(client, auth, fin1, target, "flag", "second finding")

    assert response.status_code == 201
    second = response.json()
    assert second["id"] != first["id"]
    assert (second["reason"], second["active"]) == ("second finding", True)
    rows = await stored_flags()
    assert {str(r.id): r.cleared_at is None for r in rows} == {
        first["id"]: False,
        second["id"]: True,
    }


async def test_d3_clearing_a_supplier_flag_leaves_its_factory_flag_active(
    client: AsyncClient, auth: Auth, fin1: Tenant
) -> None:
    await _post(client, auth, fin1, SUPPLIER, "flag", "supplier finding")
    factory_flag = (await _post(client, auth, fin1, FACTORY, "flag", "factory finding")).json()

    await _post(client, auth, fin1, SUPPLIER, "unflag", "supplier resolved")

    active = await client.get("/flags", params={"active": True}, headers=auth("FIN-001"))
    assert active.json()["items"] == [factory_flag]


async def test_d3_clearing_a_factory_flag_leaves_its_supplier_flag_active(
    client: AsyncClient, auth: Auth, fin1: Tenant
) -> None:
    supplier_flag = (await _post(client, auth, fin1, SUPPLIER, "flag", "supplier finding")).json()
    await _post(client, auth, fin1, FACTORY, "flag", "factory finding")

    await _post(client, auth, fin1, FACTORY, "unflag", "factory resolved")

    active = await client.get("/flags", params={"active": True}, headers=auth("FIN-001"))
    assert active.json()["items"] == [supplier_flag]


# --- Reason (AC22) ----------------------------------------------------------

BAD_BODIES = [
    pytest.param({}, id="missing"),
    pytest.param({"reason": None}, id="null"),
    pytest.param({"reason": ""}, id="empty"),
    pytest.param({"reason": "   "}, id="spaces"),
    pytest.param({"reason": " \n\t\r "}, id="whitespace"),
    pytest.param({"reason": 7}, id="not-a-string"),
    pytest.param({"reason": "x" * 1001}, id="too-long"),
]


@pytest.mark.parametrize("body", BAD_BODIES)
@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("target", TARGETS)
async def test_ac22_a_bad_reason_is_422_and_writes_nothing(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target, action, body
) -> None:
    response = await client.post(_url(fin1, target, action), json=body, headers=auth("FIN-001"))

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    assert detail.startswith("reason: ")
    assert await stored_flags() == []


@pytest.mark.parametrize("target", TARGETS)
async def test_ac22_unflag_with_a_blank_reason_leaves_the_flag_active(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, target
) -> None:
    await _post(client, auth, fin1, target, "flag", "audit finding")

    response = await _post(client, auth, fin1, target, "unflag", "   ")

    assert response.status_code == 422
    [row] = await stored_flags()
    assert (row.cleared_at, row.cleared_by, row.cleared_reason) == (None, None, None)


async def test_a_body_that_is_not_an_object_is_422(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags
) -> None:
    response = await client.post(
        _url(fin1, SUPPLIER, "flag"), content=b"not json", headers=auth("FIN-001")
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert await stored_flags() == []


async def test_reason_length_is_counted_after_trimming(
    client: AsyncClient, auth: Auth, fin1: Tenant
) -> None:
    longest = "x" * 1000

    flagged = await _post(client, auth, fin1, SUPPLIER, "flag", f"  {longest}  ")
    cleared = await _post(client, auth, fin1, SUPPLIER, "unflag", f"\n{longest}\n")

    assert (flagged.status_code, cleared.status_code) == (201, 200)
    assert flagged.json()["reason"] == longest
    assert cleared.json()["cleared_reason"] == longest


# --- Isolation and unknown ids ---------------------------------------------


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("target", TARGETS)
async def test_another_finishers_id_is_404_exactly_like_an_unknown_uuid(
    client: AsyncClient, auth: Auth, fin1: Tenant, fin4: Tenant, stored_flags, target, action
) -> None:
    headers = auth("FIN-001")
    body = {"reason": "audit finding"}

    theirs = await client.post(_url(fin4, target, action), json=body, headers=headers)
    unknown = await client.post(f"/{target[0]}/{uuid.uuid4()}/{action}", json=body, headers=headers)

    assert (theirs.status_code, unknown.status_code) == (404, 404)
    assert theirs.content == unknown.content
    assert theirs.headers["content-type"] == unknown.headers["content-type"]
    assert await stored_flags() == []


@pytest.mark.parametrize("target", TARGETS)
async def test_another_finishers_flag_cannot_be_cleared_or_seen_through_flagging(
    client: AsyncClient, auth: Auth, fin1: Tenant, fin4: Tenant, stored_flags, target
) -> None:
    theirs = (await _post(client, auth, fin4, target, "flag", "their finding")).json()
    headers = auth("FIN-001")
    body = {"reason": "not mine"}

    unflag = await client.post(_url(fin4, target, "unflag"), json=body, headers=headers)
    flag = await client.post(_url(fin4, target, "flag"), json=body, headers=headers)

    assert (unflag.status_code, flag.status_code) == (404, 404)
    [row] = await stored_flags()
    assert (str(row.id), row.cleared_at, row.reason) == (theirs["id"], None, "their finding")


@pytest.mark.parametrize("action", ACTIONS)
async def test_a_factory_id_on_the_supplier_route_is_404_and_the_reverse(
    client: AsyncClient, auth: Auth, fin1: Tenant, stored_flags, action
) -> None:
    headers = auth("FIN-001")
    body = {"reason": "audit finding"}

    as_supplier = await client.post(
        f"/suppliers/{fin1.factories['FAC-0007']}/{action}", json=body, headers=headers
    )
    as_factory = await client.post(
        f"/factories/{fin1.suppliers['SUP-001']}/{action}", json=body, headers=headers
    )

    assert as_supplier.status_code == 404
    assert as_supplier.json() == {"detail": "Supplier not found"}
    assert as_factory.status_code == 404
    assert as_factory.json() == {"detail": "Factory not found"}
    assert await stored_flags() == []


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("kind", ["suppliers", "factories"])
async def test_an_id_that_is_not_a_uuid_is_422(
    client: AsyncClient, auth: Auth, kind: str, action: str
) -> None:
    response = await client.post(
        f"/{kind}/SUP-001/{action}", json={"reason": "audit finding"}, headers=auth("FIN-001")
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("target", TARGETS)
async def test_flag_and_unflag_need_a_token_even_with_a_bad_body(
    client: AsyncClient, fin1: Tenant, stored_flags, target, action
) -> None:
    good = await client.post(_url(fin1, target, action), json={"reason": "audit finding"})
    bad = await client.post(_url(fin1, target, action), json={})

    for response in (good, bad):
        assert response.status_code == 401
        assert response.json() == {"detail": "Not authenticated"}
    assert await stored_flags() == []


async def test_flags_needs_a_token(client: AsyncClient) -> None:
    response = await client.get("/flags")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


# --- GET /flags -------------------------------------------------------------


@pytest.fixture
async def history(client: AsyncClient, auth: Auth, fin1: Tenant) -> dict[str, dict]:
    """FIN-001's flags, made oldest first:

    old_sup1   SUP-001   cleared
    fac3       FAC-0003  cleared   (a factory of SUP-001)
    sup2       SUP-002   active
    fac7       FAC-0007  active    (a factory of SUP-001)
    sup1       SUP-001   active
    """
    sup1, sup2 = ("suppliers", "SUP-001"), ("suppliers", "SUP-002")
    fac3, fac7 = ("factories", "FAC-0003"), ("factories", "FAC-0007")

    async def do(target: tuple[str, str], action: str, reason: str) -> dict:
        response = await _post(client, auth, fin1, target, action, reason)
        assert response.status_code in (200, 201)
        return response.json()

    await do(sup1, "flag", "first finding")
    flags = {"old_sup1": await do(sup1, "unflag", "resolved")}
    await do(fac3, "flag", "press report")
    flags["fac3"] = await do(fac3, "unflag", "report retracted")
    flags["sup2"] = await do(sup2, "flag", "audit finding")
    flags["fac7"] = await do(fac7, "flag", "inspection")
    flags["sup1"] = await do(sup1, "flag", "second finding")
    return flags


NEWEST_FIRST = ["sup1", "fac7", "sup2", "fac3", "old_sup1"]


async def _flags(client: AsyncClient, auth: Auth, **params: Any) -> dict:
    response = await client.get("/flags", params=params, headers=auth("FIN-001"))
    assert response.status_code == 200
    return response.json()


def _expect(history: dict[str, dict], names: list[str]) -> list[dict]:
    return [history[name] for name in names]


async def test_flags_with_no_flags_is_an_empty_page(client: AsyncClient, auth: Auth) -> None:
    assert await _flags(client, auth) == {"items": [], "total": 0, "limit": 50, "offset": 0}


async def test_ac19_history_keeps_cleared_flags_with_all_three_cleared_fields(
    client: AsyncClient, auth: Auth, fin1: Tenant, history
) -> None:
    body = await _flags(client, auth)

    assert (body["total"], body["limit"], body["offset"]) == (5, 50, 0)
    assert body["items"] == _expect(history, NEWEST_FIRST)
    assert all(set(item) == FLAG_KEYS for item in body["items"])
    cleared = [item for item in body["items"] if not item["active"]]
    assert len(cleared) == 2
    for item in cleared:
        assert item["cleared_reason"]
        assert item["cleared_at"] is not None
        assert item["cleared_by"]["id"] == str(fin1.user_id)
    for item in body["items"]:
        if item["active"]:
            assert (item["cleared_reason"], item["cleared_by"], item["cleared_at"]) == (
                None,
                None,
                None,
            )


async def test_flags_are_newest_first(client: AsyncClient, auth: Auth, history) -> None:
    stamps = [
        datetime.fromisoformat(item["flagged_at"]) for item in (await _flags(client, auth))["items"]
    ]

    assert stamps == sorted(stamps, reverse=True)


@pytest.mark.parametrize(
    ("active", "names"),
    [("true", ["sup1", "fac7", "sup2"]), ("false", ["fac3", "old_sup1"])],
)
async def test_flags_active_filter(
    client: AsyncClient, auth: Auth, history, active: str, names: list[str]
) -> None:
    body = await _flags(client, auth, active=active)

    assert body["total"] == len(names)
    assert body["items"] == _expect(history, names)


async def test_flags_supplier_filter_covers_the_supplier_and_its_factories(
    client: AsyncClient, auth: Auth, fin1: Tenant, history
) -> None:
    body = await _flags(client, auth, supplier_id=str(fin1.suppliers["SUP-001"]))

    assert body["total"] == 4
    assert body["items"] == _expect(history, ["sup1", "fac7", "fac3", "old_sup1"])
    assert {item["supplier"]["code"] for item in body["items"]} == {"SUP-001"}


async def test_flags_factory_filter_is_that_factory_only(
    client: AsyncClient, auth: Auth, fin1: Tenant, history
) -> None:
    body = await _flags(client, auth, factory_id=str(fin1.factories["FAC-0007"]))

    assert body["total"] == 1
    assert body["items"] == _expect(history, ["fac7"])


async def test_flags_filters_combine(
    client: AsyncClient, auth: Auth, fin1: Tenant, history
) -> None:
    sup1, sup2 = str(fin1.suppliers["SUP-001"]), str(fin1.suppliers["SUP-002"])
    fac3 = str(fin1.factories["FAC-0003"])

    active_sup1 = await _flags(client, auth, supplier_id=sup1, active="true")
    cleared_sup1 = await _flags(client, auth, supplier_id=sup1, active="false")
    fac3_of_sup1 = await _flags(client, auth, supplier_id=sup1, factory_id=fac3)
    fac3_of_sup2 = await _flags(client, auth, supplier_id=sup2, factory_id=fac3)

    assert active_sup1["items"] == _expect(history, ["sup1", "fac7"])
    assert cleared_sup1["items"] == _expect(history, ["fac3", "old_sup1"])
    assert fac3_of_sup1["items"] == _expect(history, ["fac3"])
    assert (fac3_of_sup2["items"], fac3_of_sup2["total"]) == ([], 0)


async def test_flags_filter_by_an_unknown_or_foreign_id_is_an_empty_page(
    client: AsyncClient, auth: Auth, fin4: Tenant, history
) -> None:
    for params in (
        {"supplier_id": str(uuid.uuid4())},
        {"factory_id": str(uuid.uuid4())},
        {"supplier_id": str(fin4.suppliers["SUP-001"])},
        {"factory_id": str(fin4.factories["FAC-0007"])},
    ):
        body = await _flags(client, auth, **params)
        assert (body["items"], body["total"]) == ([], 0)


async def test_flags_pagination_keeps_the_order_and_the_total(
    client: AsyncClient, auth: Auth, history
) -> None:
    first = await _flags(client, auth, limit=2)
    second = await _flags(client, auth, limit=2, offset=2)
    last = await _flags(client, auth, limit=2, offset=4)

    assert [(p["total"], p["limit"], p["offset"]) for p in (first, second, last)] == [
        (5, 2, 0),
        (5, 2, 2),
        (5, 2, 4),
    ]
    assert first["items"] + second["items"] + last["items"] == _expect(history, NEWEST_FIRST)


async def test_flags_q_searches_the_code_and_name_of_the_flagged_target(
    client: AsyncClient, auth: Auth, history
) -> None:
    by_supplier_code = await _flags(client, auth, q="sup-001")
    by_factory_code = await _flags(client, auth, q="FAC-0007")
    by_name = await _flags(client, auth, q=history["sup2"]["supplier"]["name"].upper())
    no_wildcards = await _flags(client, auth, q="%")
    blank = await _flags(client, auth, q="   ")

    # The target itself: SUP-001's factories are not matched by its code.
    assert by_supplier_code["items"] == _expect(history, ["sup1", "old_sup1"])
    assert by_factory_code["items"] == _expect(history, ["fac7"])
    assert history["sup2"] in by_name["items"]
    assert (no_wildcards["items"], no_wildcards["total"]) == ([], 0)
    assert blank["total"] == 5


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"limit": 201}, "limit"),
        ({"limit": 0}, "limit"),
        ({"offset": -1}, "offset"),
        ({"active": "maybe"}, "active"),
        ({"supplier_id": "SUP-001"}, "supplier_id"),
        ({"factory_id": "FAC-0007"}, "factory_id"),
    ],
)
async def test_flags_rejects_bad_parameters(
    client: AsyncClient, auth: Auth, params: dict, field: str
) -> None:
    response = await client.get("/flags", params=params, headers=auth("FIN-001"))

    assert response.status_code == 422
    assert response.json()["detail"].startswith(f"{field}: ")


async def test_flags_shows_a_finisher_only_its_own_flags(
    client: AsyncClient, auth: Auth, fin4: Tenant, history
) -> None:
    before = await client.get("/flags", headers=auth("FIN-004"))
    assert before.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}

    theirs = (await _post(client, auth, fin4, SUPPLIER, "flag", "their finding")).json()

    assert (await client.get("/flags", headers=auth("FIN-004"))).json()["items"] == [theirs]
    mine = await _flags(client, auth)
    assert mine["items"] == _expect(history, NEWEST_FIRST)


async def test_a_finisher_parameter_does_not_change_whose_flags_are_returned(
    client: AsyncClient, auth: Auth, fin4: Tenant, history
) -> None:
    body = await _flags(client, auth, finisher_id=str(fin4.finisher_id))

    assert body["items"] == _expect(history, NEWEST_FIRST)


# --- OpenAPI ----------------------------------------------------------------


async def test_openapi_describes_the_flag_routes(client: AsyncClient) -> None:
    document = (await client.get("/openapi.json")).json()
    paths = document["paths"]

    for kind, name in (("suppliers", "supplier_id"), ("factories", "factory_id")):
        flag = paths[f"/api/v1/{kind}/{{{name}}}/flag"]["post"]
        unflag = paths[f"/api/v1/{kind}/{{{name}}}/unflag"]["post"]
        assert set(flag["responses"]) == {"200", "201", "401", "404", "422"}
        assert set(unflag["responses"]) == {"200", "401", "404", "422"}
        for status in ("200", "201"):
            schema = flag["responses"][status]["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/FlagOut"}
    assert set(paths["/api/v1/flags"]["get"]["responses"]) == {"200", "401", "422"}
    assert set(document["components"]["schemas"]["FlagOut"]["required"]) == FLAG_KEYS
