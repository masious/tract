"""The catalog read API: toys, parts and suppliers, as lists and in detail
(docs/spec.md, "Read" and the Toy, Part and Supplier shapes; D7, D8, D13, D15;
AC1 and AC23 for these three lists; roadmap phase 6).

Flags are written through the API and commit for real, so `no_flags` empties
`flags` around each test.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.db import engine as app_engine
from tests.tenants import SEED_ROWS, Tenant, act_as

Auth = Callable[[str], dict[str, str]]

LISTS = ["toys", "parts", "suppliers"]
# What a "not found" is called, by list.
NOUN = {"toys": "Toy", "parts": "Part", "suppliers": "Supplier"}
# The status filter of each list.
STATUS_FILTER = {"toys": "affected", "parts": "flagged", "suppliers": "flagged"}

TOY_KEYS = {
    "id",
    "code",
    "name",
    "retail_price_usd",
    "units_per_year",
    "annual_revenue_usd",
    "part_count",
    "affected",
    "flagged_part_count",
}
PART_KEYS = {"id", "code", "name", "source_count", "toy_count", "flagged", "has_clean_alternate"}
SUPPLIER_KEYS = {
    "id",
    "code",
    "name",
    "hq_country",
    "factory_count",
    "part_count",
    "toy_count",
    "active_flag",
    "flagged_factory_count",
}
ITEM_KEYS = {"toys": TOY_KEYS, "parts": PART_KEYS, "suppliers": SUPPLIER_KEYS}

# Statements one list request runs, whatever the page size: load the user, set
# the tenant, count, read the page. Suppliers read the page's flags as well.
LIST_STATEMENTS = {"toys": 4, "parts": 4, "suppliers": 5}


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
def fin1(seeded: dict[str, Tenant]) -> Tenant:
    return seeded["FIN-001"]


@pytest.fixture
def fin4(seeded: dict[str, Tenant]) -> Tenant:
    return seeded["FIN-004"]


@pytest.fixture
def api(client: AsyncClient, auth: Auth) -> "Api":
    return Api(client, auth)


class Api:
    """The handful of calls these tests repeat."""

    def __init__(self, client: AsyncClient, auth: Auth) -> None:
        self.client = client
        self.auth = auth

    async def get(self, path: str, tenant: Tenant, **params: Any) -> Any:
        response = await self.client.get(path, params=params, headers=self.auth(tenant.code))
        assert response.status_code == 200, response.text
        return response.json()

    async def one(self, kind: str, tenant: Tenant, code: str) -> dict[str, Any]:
        """The list item with exactly this code."""
        items = (await self.get(f"/{kind}", tenant, q=code))["items"]
        [item] = [i for i in items if i["code"] == code]
        return item

    async def detail(self, kind: str, tenant: Tenant, code: str) -> dict[str, Any]:
        return await self.get(f"/{kind}/{getattr(tenant, kind)[code]}", tenant)

    async def flag(self, tenant: Tenant, kind: str, code: str, action: str = "flag") -> Any:
        response = await self.client.post(
            f"/{kind}/{getattr(tenant, kind)[code]}/{action}",
            json={"reason": f"{action} {code}"},
            headers=self.auth(tenant.code),
        )
        assert response.status_code in (200, 201), response.text
        return response.json()

    async def everything(self, kind: str, tenant: Tenant, **params: Any) -> list[dict[str, Any]]:
        """Every item of a list, read page by page."""
        items: list[dict[str, Any]] = []
        while True:
            page = await self.get(f"/{kind}", tenant, limit=200, offset=len(items), **params)
            items += page["items"]
            if len(items) >= page["total"]:
                return items


def _bom_line(toy: dict[str, Any], part_code: str) -> dict[str, Any]:
    [line] = [line for line in toy["bom"] if line["part"]["code"] == part_code]
    return line


@contextmanager
def count_statements() -> Iterator[list[str]]:
    """The SQL statements the app's engine runs inside the block."""
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        statements.append(statement)

    event.listen(app_engine.sync_engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(app_engine.sync_engine, "before_cursor_execute", record)


# --- AC1: only the caller's rows, totals as seeded ---------------------------


@pytest.mark.parametrize("kind", LISTS)
@pytest.mark.parametrize("finisher", ["FIN-001", "FIN-004"])
async def test_ac1_list_returns_exactly_the_callers_rows(
    api: Api, seeded: dict[str, Tenant], kind: str, finisher: str
) -> None:
    tenant = seeded[finisher]

    page = await api.get(f"/{kind}", tenant, limit=1)
    items = await api.everything(kind, tenant)

    assert page["total"] == SEED_ROWS[finisher][kind]
    assert {item["code"]: uuid.UUID(item["id"]) for item in items} == getattr(tenant, kind)
    assert len(items) == SEED_ROWS[finisher][kind]


async def test_ac1_totals_for_fin_001_are_36_381_and_49(api: Api, fin1: Tenant) -> None:
    totals = [(await api.get(f"/{kind}", fin1))["total"] for kind in LISTS]

    assert totals == [36, 381, 49]


# --- AC23: limit, offset, q, total -------------------------------------------


@pytest.mark.parametrize("kind", LISTS)
async def test_defaults_are_limit_50_offset_0_ordered_by_code(
    api: Api, fin4: Tenant, kind: str
) -> None:
    body = await api.get(f"/{kind}", fin4)

    assert set(body) == {"items", "total", "limit", "offset"}
    assert (body["total"], body["limit"], body["offset"]) == (SEED_ROWS["FIN-004"][kind], 50, 0)
    codes = [item["code"] for item in body["items"]]
    assert len(codes) == min(50, SEED_ROWS["FIN-004"][kind])
    assert codes == sorted(codes)
    assert all(set(item) == ITEM_KEYS[kind] for item in body["items"])


@pytest.mark.parametrize("kind", LISTS)
async def test_limit_and_offset_walk_the_whole_list_without_overlap(
    api: Api, fin1: Tenant, kind: str
) -> None:
    total = SEED_ROWS["FIN-001"][kind]
    everything = await api.everything(kind, fin1)
    seen = []
    for offset in range(0, total, 17):
        page = await api.get(f"/{kind}", fin1, limit=17, offset=offset)
        assert (page["total"], page["limit"], page["offset"]) == (total, 17, offset)
        seen += page["items"]

    assert seen == everything
    assert len({item["id"] for item in seen}) == total


@pytest.mark.parametrize("kind", LISTS)
async def test_offset_past_the_end_is_an_empty_page_with_the_real_total(
    api: Api, fin1: Tenant, kind: str
) -> None:
    body = await api.get(f"/{kind}", fin1, offset=5000)

    assert body == {"items": [], "total": SEED_ROWS["FIN-001"][kind], "limit": 50, "offset": 5000}


@pytest.mark.parametrize("kind", LISTS)
@pytest.mark.parametrize(
    "params",
    [{"limit": 201}, {"limit": 0}, {"limit": -1}, {"limit": "ten"}, {"offset": -1}],
    ids=str,
)
async def test_ac23_out_of_range_paging_is_422(
    client: AsyncClient, auth: Auth, kind: str, params: dict
) -> None:
    response = await client.get(f"/{kind}", params=params, headers=auth("FIN-001"))

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"detail"}
    assert body["detail"].startswith(f"{next(iter(params))}: ")


@pytest.mark.parametrize("kind", LISTS)
async def test_limit_200_is_allowed_and_q_over_100_characters_is_422(
    client: AsyncClient, auth: Auth, kind: str
) -> None:
    ok = await client.get(f"/{kind}", params={"limit": 200}, headers=auth("FIN-001"))
    too_long = await client.get(f"/{kind}", params={"q": "x" * 101}, headers=auth("FIN-001"))

    assert (ok.status_code, ok.json()["limit"]) == (200, 200)
    assert too_long.status_code == 422
    assert too_long.json()["detail"].startswith("q: ")


@pytest.mark.parametrize("kind", LISTS)
async def test_q_matches_code_or_name_ignoring_case(api: Api, fin1: Tenant, kind: str) -> None:
    everything = await api.everything(kind, fin1)
    first = everything[0]
    word = first["name"].split()[0]

    code_hit = await api.get(f"/{kind}", fin1, q=first["code"].lower())
    name_hit = await api.everything(kind, fin1, q=word.upper())

    assert [item["code"] for item in code_hit["items"]] == [first["code"]]
    assert code_hit["total"] == 1
    expected = [item["code"] for item in everything if word.lower() in item["name"].lower()]
    assert [item["code"] for item in name_hit] == expected
    assert len(expected) >= 1


@pytest.mark.parametrize("kind", LISTS)
async def test_total_counts_the_filtered_set_not_the_page(
    api: Api, fin1: Tenant, kind: str
) -> None:
    everything = await api.everything(kind, fin1)
    prefix = everything[0]["code"][:5]  # "TOY-0", "PRT-0", "SUP-0"

    body = await api.get(f"/{kind}", fin1, q=prefix, limit=1)

    assert len(body["items"]) == 1
    assert body["total"] == sum(prefix in item["code"] for item in everything) > 1


@pytest.mark.parametrize("kind", LISTS)
@pytest.mark.parametrize("q", ["", "   "])
async def test_blank_q_filters_nothing(api: Api, fin1: Tenant, kind: str, q: str) -> None:
    assert (await api.get(f"/{kind}", fin1, q=q))["total"] == SEED_ROWS["FIN-001"][kind]


@pytest.mark.parametrize("kind", LISTS)
@pytest.mark.parametrize("q", ["%", "_", "___-____", "T%", "\\"])
async def test_q_is_literal_text_not_a_pattern(api: Api, fin1: Tenant, kind: str, q: str) -> None:
    assert await api.get(f"/{kind}", fin1, q=q) == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
    }


async def test_q_does_not_reach_another_finishers_rows(
    api: Api, fin1: Tenant, fin4: Tenant
) -> None:
    only_fin_004 = sorted(set(fin4.toys) - set(fin1.toys))[0]

    assert (await api.get("/toys", fin1, q=only_fin_004))["total"] == 0
    assert (await api.get("/toys", fin4, q=only_fin_004))["total"] == 1


@pytest.mark.parametrize("kind", LISTS)
async def test_ac23_status_filter_splits_the_list_in_two(api: Api, fin1: Tenant, kind: str) -> None:
    name = STATUS_FILTER[kind]
    total = SEED_ROWS["FIN-001"][kind]
    await api.flag(fin1, "suppliers", "SUP-001")

    yes = await api.everything(kind, fin1, **{name: "true"})
    no = await api.everything(kind, fin1, **{name: "false"})
    narrowed = await api.get(f"/{kind}", fin1, **{name: "true"}, limit=1, offset=1)

    assert 0 < len(yes) < total
    assert len(yes) + len(no) == total
    assert not {item["id"] for item in yes} & {item["id"] for item in no}
    assert (narrowed["total"], len(narrowed["items"])) == (len(yes), min(1, len(yes) - 1))
    assert narrowed["items"] == yes[1:2]


@pytest.mark.parametrize("kind", LISTS)
async def test_status_filter_that_is_not_a_boolean_is_422(
    client: AsyncClient, auth: Auth, kind: str
) -> None:
    name = STATUS_FILTER[kind]

    response = await client.get(f"/{kind}", params={name: "maybe"}, headers=auth("FIN-001"))

    assert response.status_code == 422
    assert response.json()["detail"].startswith(f"{name}: ")


@pytest.mark.parametrize("kind", LISTS)
async def test_with_no_flags_nothing_is_affected(api: Api, fin1: Tenant, kind: str) -> None:
    name = STATUS_FILTER[kind]

    assert (await api.get(f"/{kind}", fin1, **{name: "true"}))["total"] == 0
    assert (await api.get(f"/{kind}", fin1, **{name: "false"}))["total"] == SEED_ROWS["FIN-001"][
        kind
    ]


# --- Toys ---------------------------------------------------------------------


async def test_toy_list_item_has_the_spec_shape_and_values(api: Api, fin1: Tenant) -> None:
    toy = await api.one("toys", fin1, "TOY-0092")

    assert toy == {
        "id": str(fin1.toys["TOY-0092"]),
        "code": "TOY-0092",
        "name": "Comet Fort",
        "retail_price_usd": "12.27",
        "units_per_year": 860078,
        "annual_revenue_usd": "10553157.06",
        "part_count": 47,
        "affected": False,
        "flagged_part_count": 0,
    }


async def test_the_other_owner_of_a_shared_toy_code_sees_its_own_toy(
    api: Api, fin4: Tenant
) -> None:
    toy = await api.one("toys", fin4, "TOY-0092")

    assert toy["id"] == str(fin4.toys["TOY-0092"])
    assert toy["retail_price_usd"] == "12.36"


async def test_annual_revenue_is_price_times_units_for_every_toy(api: Api, fin1: Tenant) -> None:
    for toy in await api.everything("toys", fin1):
        expected = Decimal(toy["retail_price_usd"]) * toy["units_per_year"]
        assert Decimal(toy["annual_revenue_usd"]) == expected
        assert toy["annual_revenue_usd"] == f"{expected:.2f}"


async def test_flagging_sup_001_affects_27_toys(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")

    affected = await api.everything("toys", fin1, affected="true")
    clean = await api.everything("toys", fin1, affected="false")

    assert (len(affected), len(clean)) == (27, 9)
    assert all(toy["affected"] and toy["flagged_part_count"] >= 1 for toy in affected)
    assert all(not toy["affected"] and toy["flagged_part_count"] == 0 for toy in clean)


@pytest.mark.parametrize(("factory", "expected"), [("FAC-0007", 12), ("FAC-0003", 5)])
async def test_a_factory_flag_affects_only_toys_sourced_at_that_factory(
    api: Api, fin1: Tenant, factory: str, expected: int
) -> None:
    await api.flag(fin1, "factories", factory)

    assert (await api.get("/toys", fin1, affected="true"))["total"] == expected


async def test_supplier_and_factory_flag_together_do_not_double_count(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    before = await api.everything("toys", fin1)
    await api.flag(fin1, "factories", "FAC-0007")

    assert await api.everything("toys", fin1) == before
    assert (await api.get("/toys", fin1, affected="true"))["total"] == 27


async def test_a_cleared_flag_affects_nothing(api: Api, fin1: Tenant) -> None:
    before = await api.everything("toys", fin1)
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-001", "unflag")

    assert await api.everything("toys", fin1) == before
    assert (await api.get("/toys", fin1, affected="true"))["total"] == 0
    assert (await api.get("/parts", fin1, flagged="true"))["total"] == 0
    assert (await api.get("/suppliers", fin1, flagged="true"))["total"] == 0


async def test_flagged_part_count_matches_the_toy_detail(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    [item, *_] = await api.everything("toys", fin1, affected="true")

    toy = await api.get(f"/toys/{item['id']}", fin1)

    assert {key: toy[key] for key in TOY_KEYS} == item
    assert sum(line["affected"] for line in toy["bom"]) == item["flagged_part_count"]
    assert len(toy["bom"]) == item["part_count"]


async def test_toy_detail_is_the_whole_bom_with_every_source(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    toy = await api.detail("toys", fin1, "TOY-0092")

    await act_as(owner_conn, fin1.finisher_id)
    lines = (
        await owner_conn.execute(
            text(
                "SELECT p.code, b.quantity FROM bom_lines b JOIN parts p ON p.id = b.part_id "
                "WHERE b.toy_id = :toy ORDER BY p.code"
            ),
            {"toy": fin1.toys["TOY-0092"]},
        )
    ).all()
    sources = (
        await owner_conn.execute(
            text(
                "SELECT p.code AS part, f.code AS factory, s.code AS supplier, ps.unit_cost_usd "
                "FROM bom_lines b JOIN parts p ON p.id = b.part_id "
                "JOIN part_sources ps ON ps.part_id = p.id "
                "JOIN factories f ON f.id = ps.factory_id "
                "JOIN suppliers s ON s.id = f.supplier_id "
                "WHERE b.toy_id = :toy ORDER BY p.code, f.code"
            ),
            {"toy": fin1.toys["TOY-0092"]},
        )
    ).all()

    assert set(toy) == TOY_KEYS | {"bom"}
    assert [(line["part"]["code"], line["quantity"]) for line in toy["bom"]] == [
        (row.code, row.quantity) for row in lines
    ]
    assert len(toy["bom"]) == 47
    assert [
        (line["part"]["code"], s["factory"]["code"], s["supplier"]["code"], s["unit_cost_usd"])
        for line in toy["bom"]
        for s in line["sources"]
    ] == [(row.part, row.factory, row.supplier, str(row.unit_cost_usd)) for row in sources]
    for line in toy["bom"]:
        assert set(line) == {"part", "quantity", "affected", "has_clean_alternate", "sources"}
        assert set(line["part"]) == {"id", "code", "name"}
        assert (line["affected"], line["has_clean_alternate"]) == (False, False)
        for source in line["sources"]:
            assert set(source) == {"id", "unit_cost_usd", "factory", "supplier", "flags"}
            assert set(source["factory"]) == {"id", "code", "name", "city", "country"}
            assert set(source["supplier"]) == {"id", "code", "name"}
            assert source["flags"] == []


async def test_toy_detail_shows_both_sources_of_prt_0014_and_the_clean_alternate(
    api: Api, fin1: Tenant
) -> None:
    flag = await api.flag(fin1, "suppliers", "SUP-014")

    toy = await api.detail("toys", fin1, "TOY-0032")
    line = _bom_line(toy, "PRT-0014")

    assert toy["affected"] is True
    assert (line["affected"], line["has_clean_alternate"]) == (True, True)
    flagged, clean = line["sources"]
    assert (flagged["supplier"]["code"], flagged["factory"]["code"]) == ("SUP-014", "FAC-0064")
    assert flagged["unit_cost_usd"] == "1.57"
    assert flagged["flags"] == [
        {
            "id": flag["id"],
            "target": "supplier",
            "reason": "flag SUP-014",
            "flagged_at": flag["flagged_at"],
        }
    ]
    assert (clean["supplier"]["code"], clean["factory"]["code"]) == ("SUP-024", "FAC-0113")
    assert clean["flags"] == []


async def test_no_clean_alternate_when_every_source_is_hit_or_none_is(
    api: Api, fin1: Tenant
) -> None:
    untouched = _bom_line(await api.detail("toys", fin1, "TOY-0032"), "PRT-0014")
    await api.flag(fin1, "suppliers", "SUP-014")
    await api.flag(fin1, "factories", "FAC-0113")
    both = _bom_line(await api.detail("toys", fin1, "TOY-0032"), "PRT-0014")

    assert (untouched["affected"], untouched["has_clean_alternate"]) == (False, False)
    assert (both["affected"], both["has_clean_alternate"]) == (True, False)
    assert [source["flags"][0]["target"] for source in both["sources"]] == ["supplier", "factory"]


async def test_a_single_sourced_flagged_part_has_no_clean_alternate(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    [item, *_] = await api.everything("toys", fin1, affected="true")

    toy = await api.get(f"/toys/{item['id']}", fin1)
    single = [line for line in toy["bom"] if line["affected"] and len(line["sources"]) == 1]

    assert single
    assert not any(line["has_clean_alternate"] for line in single)


async def test_a_source_under_a_supplier_flag_and_a_factory_flag_lists_both(
    api: Api, fin1: Tenant
) -> None:
    supplier_flag = await api.flag(fin1, "suppliers", "SUP-001")
    factory_flag = await api.flag(fin1, "factories", "FAC-0007")
    factory_id = str(fin1.factories["FAC-0007"])

    seen = 0
    for item in await api.everything("toys", fin1, affected="true"):
        toy = await api.get(f"/toys/{item['id']}", fin1)
        for line in toy["bom"]:
            for source in line["sources"]:
                ids = [flag["id"] for flag in source["flags"]]
                if source["factory"]["id"] == factory_id:
                    seen += 1
                    assert ids == [supplier_flag["id"], factory_flag["id"]]
                elif source["supplier"]["code"] == "SUP-001":
                    assert ids == [supplier_flag["id"]]
                else:
                    assert ids == []

    assert seen >= 12  # AC15: 12 toys are sourced at FAC-0007


# --- Parts --------------------------------------------------------------------


async def test_part_list_item_counts_sources_and_toys(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    parts = await api.everything("parts", fin1)

    await act_as(owner_conn, fin1.finisher_id)
    rows = (
        await owner_conn.execute(
            text(
                "SELECT p.code, p.name, "
                "(SELECT count(*) FROM part_sources s WHERE s.part_id = p.id) AS sources, "
                "(SELECT count(*) FROM bom_lines b WHERE b.part_id = p.id) AS toys "
                "FROM parts p ORDER BY p.code"
            )
        )
    ).all()

    assert [(p["code"], p["name"], p["source_count"], p["toy_count"]) for p in parts] == [
        tuple(row) for row in rows
    ]
    assert sum(p["source_count"] for p in parts) == SEED_ROWS["FIN-001"]["part_sources"]
    assert sum(p["toy_count"] for p in parts) == SEED_ROWS["FIN-001"]["bom_lines"]
    assert not any(p["flagged"] or p["has_clean_alternate"] for p in parts)


async def test_parts_flagged_filter_follows_the_flagged_supplier(api: Api, fin1: Tenant) -> None:
    supplier = await api.one("suppliers", fin1, "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-001")

    flagged = await api.everything("parts", fin1, flagged="true")

    assert len(flagged) == supplier["part_count"] == 10
    assert all(part["flagged"] for part in flagged)
    assert (await api.get("/parts", fin1, flagged="false"))["total"] == 371


async def test_part_with_one_of_two_sources_hit_has_a_clean_alternate(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-014")
    one_hit = await api.one("parts", fin1, "PRT-0014")
    await api.flag(fin1, "suppliers", "SUP-024")
    both_hit = await api.one("parts", fin1, "PRT-0014")

    assert (one_hit["source_count"], one_hit["flagged"], one_hit["has_clean_alternate"]) == (
        2,
        True,
        True,
    )
    assert (both_hit["flagged"], both_hit["has_clean_alternate"]) == (True, False)


async def test_part_detail_has_its_sources_and_the_toys_that_use_it(api: Api, fin1: Tenant) -> None:
    flag = await api.flag(fin1, "suppliers", "SUP-014")

    part = await api.detail("parts", fin1, "PRT-0014")
    item = await api.one("parts", fin1, "PRT-0014")
    line = _bom_line(await api.detail("toys", fin1, "TOY-0032"), "PRT-0014")

    assert set(part) == PART_KEYS | {"sources", "toys"}
    assert {key: part[key] for key in PART_KEYS} == item
    assert part["name"] == "axle assembly"
    # The same Source shape as in a toy's BOM.
    assert part["sources"] == line["sources"]
    assert [s["factory"]["code"] for s in part["sources"]] == ["FAC-0064", "FAC-0113"]
    assert [f["id"] for f in part["sources"][0]["flags"]] == [flag["id"]]
    toy = await api.one("toys", fin1, "TOY-0032")
    assert part["toys"] == [
        {
            "toy": {"id": toy["id"], "code": "TOY-0032", "name": toy["name"]},
            "quantity": line["quantity"],
        }
    ]
    assert len(part["toys"]) == part["toy_count"]


async def test_part_detail_lists_using_toys_by_code(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    await act_as(owner_conn, fin1.finisher_id)
    busiest = (
        await owner_conn.execute(
            text(
                "SELECT p.code FROM parts p JOIN bom_lines b ON b.part_id = p.id "
                "GROUP BY p.code ORDER BY count(*) DESC, p.code LIMIT 1"
            )
        )
    ).scalar_one()
    expected = (
        await owner_conn.execute(
            text(
                "SELECT t.code, b.quantity FROM bom_lines b JOIN toys t ON t.id = b.toy_id "
                "JOIN parts p ON p.id = b.part_id WHERE p.code = :code ORDER BY t.code"
            ),
            {"code": busiest},
        )
    ).all()

    part = await api.detail("parts", fin1, busiest)

    assert len(expected) > 1
    assert [(t["toy"]["code"], t["quantity"]) for t in part["toys"]] == [
        tuple(row) for row in expected
    ]


# --- Suppliers ----------------------------------------------------------------


async def test_supplier_list_item_has_the_spec_shape_and_values(api: Api, fin1: Tenant) -> None:
    supplier = await api.one("suppliers", fin1, "SUP-001")

    assert supplier == {
        "id": str(fin1.suppliers["SUP-001"]),
        "code": "SUP-001",
        "name": "Orient Components",
        "hq_country": "Poland",
        "factory_count": 5,
        "part_count": 10,
        "toy_count": 27,
        "active_flag": None,
        "flagged_factory_count": 0,
    }


async def test_supplier_counts_match_the_tables(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    suppliers = await api.everything("suppliers", fin1)

    await act_as(owner_conn, fin1.finisher_id)
    rows = (
        await owner_conn.execute(
            text(
                "SELECT s.code, count(DISTINCT f.id), count(DISTINCT ps.part_id), "
                "count(DISTINCT b.toy_id) "
                "FROM suppliers s JOIN factories f ON f.supplier_id = s.id "
                "JOIN part_sources ps ON ps.factory_id = f.id "
                "JOIN bom_lines b ON b.part_id = ps.part_id "
                "GROUP BY s.code ORDER BY s.code"
            )
        )
    ).all()

    assert [
        (s["code"], s["factory_count"], s["part_count"], s["toy_count"]) for s in suppliers
    ] == [tuple(row) for row in rows]
    assert sum(s["factory_count"] for s in suppliers) == SEED_ROWS["FIN-001"]["factories"]


async def test_toy_count_is_27_before_and_after_flagging_sup_001(api: Api, fin1: Tenant) -> None:
    before = await api.one("suppliers", fin1, "SUP-001")
    flag = await api.flag(fin1, "suppliers", "SUP-001")
    after = await api.one("suppliers", fin1, "SUP-001")

    assert (before["toy_count"], before["active_flag"]) == (27, None)
    assert after == before | {"active_flag": flag}
    assert flag["active"] is True


async def test_suppliers_flagged_filter_covers_a_supplier_flag_and_a_factory_flag(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-002")
    await api.flag(fin1, "factories", "FAC-0007")  # belongs to SUP-001

    flagged = await api.everything("suppliers", fin1, flagged="true")
    clean = await api.get("/suppliers", fin1, flagged="false")

    assert [s["code"] for s in flagged] == ["SUP-001", "SUP-002"]
    by_factory, by_itself = flagged
    # A factory flag is not the supplier's own flag.
    assert (by_factory["active_flag"], by_factory["flagged_factory_count"]) == (None, 1)
    assert by_itself["active_flag"]["supplier"]["code"] == "SUP-002"
    assert by_itself["flagged_factory_count"] == 0
    assert clean["total"] == 47


async def test_supplier_detail_lists_its_factories_with_their_flags(api: Api, fin1: Tenant) -> None:
    supplier_flag = await api.flag(fin1, "suppliers", "SUP-001")
    factory_flag = await api.flag(fin1, "factories", "FAC-0007")

    supplier = await api.detail("suppliers", fin1, "SUP-001")
    item = await api.one("suppliers", fin1, "SUP-001")

    assert set(supplier) == SUPPLIER_KEYS | {"factories"}
    assert {key: supplier[key] for key in SUPPLIER_KEYS} == item
    assert supplier["active_flag"] == supplier_flag
    assert supplier["flagged_factory_count"] == 1
    factories = supplier["factories"]
    assert len(factories) == supplier["factory_count"] == 5
    assert [f["code"] for f in factories] == sorted(f["code"] for f in factories)
    for factory in factories:
        assert set(factory) == {
            "id",
            "code",
            "name",
            "address_line",
            "city",
            "country",
            "part_count",
            "toy_count",
            "active_flag",
        }
    by_code = {f["code"]: f for f in factories}
    assert by_code["FAC-0007"]["active_flag"] == factory_flag
    assert factory_flag["factory"]["id"] == by_code["FAC-0007"]["id"]
    assert [f["code"] for f in factories if f["active_flag"]] == ["FAC-0007"]
    # AC15: what flagging each of these factories affects.
    assert (by_code["FAC-0007"]["toy_count"], by_code["FAC-0003"]["toy_count"]) == (12, 5)
    assert by_code["FAC-0003"]["part_count"] == 2
    assert sum(f["part_count"] for f in factories) == supplier["part_count"]


async def test_supplier_detail_shows_a_blank_address_as_null(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    await act_as(owner_conn, fin1.finisher_id)
    row = (
        await owner_conn.execute(
            text(
                "SELECT f.code, s.code AS supplier FROM factories f "
                "JOIN suppliers s ON s.id = f.supplier_id "
                "WHERE f.city IS NULL ORDER BY f.code LIMIT 1"
            )
        )
    ).one()

    supplier = await api.detail("suppliers", fin1, row.supplier)
    [factory] = [f for f in supplier["factories"] if f["code"] == row.code]

    assert (factory["address_line"], factory["city"]) == (None, None)
    assert factory["country"]


# --- Isolation ------------------------------------------------------------------


@pytest.mark.parametrize("kind", LISTS)
async def test_another_finishers_id_is_the_same_404_as_an_unknown_id(
    client: AsyncClient, auth: Auth, fin1: Tenant, fin4: Tenant, kind: str
) -> None:
    code = sorted(getattr(fin4, kind))[0]
    foreign = await client.get(f"/{kind}/{getattr(fin4, kind)[code]}", headers=auth("FIN-001"))
    unknown = await client.get(f"/{kind}/{uuid.uuid4()}", headers=auth("FIN-001"))
    own = await client.get(f"/{kind}/{getattr(fin4, kind)[code]}", headers=auth("FIN-004"))

    assert foreign.status_code == unknown.status_code == 404
    assert foreign.content == unknown.content
    assert foreign.json() == {"detail": f"{NOUN[kind]} not found"}
    assert own.status_code == 200


@pytest.mark.parametrize("kind", LISTS)
async def test_an_id_that_is_not_a_uuid_is_422(client: AsyncClient, auth: Auth, kind: str) -> None:
    response = await client.get(f"/{kind}/not-a-uuid", headers=auth("FIN-001"))

    assert response.status_code == 422
    assert set(response.json()) == {"detail"}


@pytest.mark.parametrize("kind", LISTS)
async def test_without_a_token_list_and_detail_are_401(
    client: AsyncClient, fin1: Tenant, kind: str
) -> None:
    code = sorted(getattr(fin1, kind))[0]

    for path in (f"/{kind}", f"/{kind}/{getattr(fin1, kind)[code]}"):
        response = await client.get(path)
        assert response.status_code == 401
        assert response.json() == {"detail": "Not authenticated"}


async def test_one_finishers_flag_changes_nothing_for_another(
    api: Api, fin1: Tenant, fin4: Tenant
) -> None:
    before = {kind: await api.everything(kind, fin4) for kind in LISTS}
    toy_before = await api.detail("toys", fin4, "TOY-0092")
    supplier_before = await api.detail("suppliers", fin4, "SUP-001")

    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "factories", "FAC-0008")

    assert {kind: await api.everything(kind, fin4) for kind in LISTS} == before
    assert await api.detail("toys", fin4, "TOY-0092") == toy_before
    assert await api.detail("suppliers", fin4, "SUP-001") == supplier_before
    for kind in LISTS:
        assert (await api.get(f"/{kind}", fin4, **{STATUS_FILTER[kind]: "true"}))["total"] == 0


@pytest.mark.parametrize("kind", LISTS)
async def test_a_finisher_id_parameter_changes_nothing(
    api: Api, fin1: Tenant, fin4: Tenant, kind: str
) -> None:
    plain = await api.get(f"/{kind}", fin1)

    assert await api.get(f"/{kind}", fin1, finisher_id=str(fin4.finisher_id)) == plain


# --- Query count ----------------------------------------------------------------


@pytest.mark.parametrize("kind", LISTS)
async def test_a_list_page_runs_a_fixed_number_of_statements(
    api: Api, fin1: Tenant, kind: str
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "factories", "FAC-0008")

    counts = {}
    for limit in (1, 10, 30):
        with count_statements() as statements:
            page = await api.get(f"/{kind}", fin1, limit=limit)
        counts[len(page["items"])] = len(statements)

    assert len(counts) == 3  # three different page sizes were really read
    assert set(counts.values()) == {LIST_STATEMENTS[kind]}


async def test_toy_detail_runs_a_fixed_number_of_statements(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    toys = sorted(await api.everything("toys", fin1), key=lambda toy: toy["part_count"])

    counts = set()
    for toy in (toys[0], toys[-1]):
        with count_statements() as statements:
            await api.get(f"/toys/{toy['id']}", fin1)
        counts.add(len(statements))

    assert toys[0]["part_count"] < toys[-1]["part_count"]
    assert counts == {6}


# --- OpenAPI --------------------------------------------------------------------


async def test_openapi_describes_the_catalog_routes(client: AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()

    for kind in LISTS:
        listing = spec["paths"][f"/api/v1/{kind}"]["get"]
        assert {p["name"] for p in listing["parameters"]} == {
            "limit",
            "offset",
            "q",
            STATUS_FILTER[kind],
        }
        assert set(listing["responses"]) == {"200", "401", "422"}
        detail = spec["paths"][f"/api/v1/{kind}/{{{kind[:-1]}_id}}"]["get"]
        assert set(detail["responses"]) == {"200", "401", "404", "422"}
        assert detail["security"] == [{"HTTPBearer": []}]
