"""What the active flags affect: `/affected-toys` with its trace paths and
`/summary` (docs/spec.md, "Trace" and the two shapes; D3, D8, D13; AC13 to
AC19 and AC4; roadmap phase 7).

Flags are written through the API and commit for real, so `no_flags` empties
`flags` around each test.
"""

import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.tenants import Tenant, act_as
from tests.test_catalog import Api, count_statements

Auth = Callable[[str], dict[str, str]]

# AC14: FIN-001 with SUP-001 flagged.
SUP_001_TOYS = 27
SUP_001_UNITS = 46_148_706
SUP_001_REVENUE = "2314319683.26"

NOTHING = {"toy_count": 0, "units_per_year": 0, "annual_revenue_usd": "0.00"}

# Statements per request, whatever the page size. Both: load the user, set the
# tenant. Affected toys: totals, the page, its paths, their flags, the
# alternates. Summary: the counts, the totals.
AFFECTED_STATEMENTS = 7
SUMMARY_STATEMENTS = 4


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
def api(client: AsyncClient, auth: Auth) -> Api:
    return Api(client, auth)


async def _affected(api: Api, tenant: Tenant, **params: Any) -> dict[str, Any]:
    """The whole (filtered) result in one page: no finisher has over 200 toys."""
    body = await api.get("/affected-toys", tenant, limit=200, **params)
    assert len(body["items"]) == body["total"]
    return body


def _codes(body: dict[str, Any]) -> list[str]:
    return [item["toy"]["code"] for item in body["items"]]


def _item(body: dict[str, Any], toy_code: str) -> dict[str, Any]:
    [item] = [item for item in body["items"] if item["toy"]["code"] == toy_code]
    return item


def _all_paths(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [path for item in body["items"] for path in item["paths"]]


# --- AC13: nothing flagged -----------------------------------------------------


async def test_ac13_with_no_flags_nothing_is_affected(api: Api, fin1: Tenant) -> None:
    affected = await api.get("/affected-toys", fin1)
    summary = await api.get("/summary", fin1)

    assert affected == {"items": [], "total": 0, "limit": 50, "offset": 0, "totals": NOTHING}
    assert summary == {
        "toy_count": 36,
        "affected_toy_count": 0,
        "supplier_count": 49,
        "flagged_supplier_count": 0,
        "flagged_factory_count": 0,
        "units_per_year_at_risk": 0,
        "annual_revenue_at_risk_usd": "0.00",
    }


# --- AC14, AC15: the figures ---------------------------------------------------


async def test_ac14_flagging_sup_001_gives_the_same_figures_in_both_endpoints(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")

    affected = await _affected(api, fin1)
    summary = await api.get("/summary", fin1)

    assert affected["total"] == SUP_001_TOYS
    assert affected["totals"] == {
        "toy_count": SUP_001_TOYS,
        "units_per_year": SUP_001_UNITS,
        "annual_revenue_usd": SUP_001_REVENUE,
    }
    # Exactly the example in spec.md.
    assert summary == {
        "toy_count": 36,
        "affected_toy_count": SUP_001_TOYS,
        "supplier_count": 49,
        "flagged_supplier_count": 1,
        "flagged_factory_count": 0,
        "units_per_year_at_risk": SUP_001_UNITS,
        "annual_revenue_at_risk_usd": SUP_001_REVENUE,
    }


@pytest.mark.parametrize(("factory", "expected"), [("FAC-0007", 12), ("FAC-0003", 5)])
async def test_ac15_a_factory_flag_affects_only_toys_sourced_there(
    api: Api, fin1: Tenant, factory: str, expected: int
) -> None:
    await api.flag(fin1, "factories", factory)

    affected = await _affected(api, fin1)
    summary = await api.get("/summary", fin1)

    assert affected["total"] == affected["totals"]["toy_count"] == expected
    assert {path["factory"]["code"] for path in _all_paths(affected)} == {factory}
    assert summary["affected_toy_count"] == expected
    # The tiles count flags of each kind: a factory flag is not a flagged supplier.
    assert (summary["flagged_supplier_count"], summary["flagged_factory_count"]) == (0, 1)
    assert summary["units_per_year_at_risk"] == affected["totals"]["units_per_year"]
    assert summary["annual_revenue_at_risk_usd"] == affected["totals"]["annual_revenue_usd"]


async def test_the_tiles_count_supplier_flags_and_factory_flags_separately(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-014")
    await api.flag(fin1, "factories", "FAC-0007")
    await api.flag(fin1, "factories", "FAC-0008")
    await api.flag(fin1, "factories", "FAC-0003")
    await api.flag(fin1, "factories", "FAC-0003", "unflag")

    summary = await api.get("/summary", fin1)

    assert (summary["flagged_supplier_count"], summary["flagged_factory_count"]) == (2, 2)


# --- AC16: every path is real, re-derived from the tables ----------------------


async def _derive_paths(conn: AsyncConnection, tenant: Tenant) -> dict[tuple, dict[str, Any]]:
    """Every trace path the tenant should have, worked out in Python from plain
    reads of each table: no join, and none of the endpoint's query.

    Keyed by (toy id, part id, source id)."""
    await act_as(conn, tenant.finisher_id)

    async def table(sql: str) -> list[Any]:
        return list((await conn.execute(text(sql))).all())

    bom = await table("SELECT toy_id, part_id, quantity FROM bom_lines")
    sources = await table("SELECT id, part_id, factory_id FROM part_sources")
    factories = {r.id: r for r in await table("SELECT id, supplier_id, code, name FROM factories")}
    suppliers = {r.id: r for r in await table("SELECT id, code, name FROM suppliers")}
    parts = {r.id: r for r in await table("SELECT id, code, name FROM parts")}
    flags = await table(
        "SELECT id, supplier_id, factory_id FROM flags WHERE cleared_at IS NULL"
        " ORDER BY flagged_at, id"
    )
    await act_as(conn, None)

    def ref(row: Any) -> dict[str, str]:
        return {"id": str(row.id), "code": row.code, "name": row.name}

    def hitting(source: Any) -> list[str]:
        supplier_id = factories[source.factory_id].supplier_id
        return [
            str(flag.id)
            for flag in flags
            if flag.factory_id == source.factory_id or flag.supplier_id == supplier_id
        ]

    by_part = defaultdict(list)
    for source in sources:
        by_part[source.part_id].append(source)

    expected = {}
    for line in bom:
        for source in by_part[line.part_id]:
            if not hitting(source):
                continue
            factory = factories[source.factory_id]
            expected[(str(line.toy_id), str(line.part_id), str(source.id))] = {
                "part": ref(parts[line.part_id]),
                "quantity": line.quantity,
                "source_id": str(source.id),
                "factory": ref(factory),
                "supplier": ref(suppliers[factory.supplier_id]),
                "flags": hitting(source),
                "alternates": sorted(
                    str(other.id) for other in by_part[line.part_id] if not hitting(other)
                ),
            }
    return expected


def _returned_paths(body: dict[str, Any]) -> dict[tuple, dict[str, Any]]:
    """The paths of a response, in the form `_derive_paths` gives."""
    returned = {}
    for item in body["items"]:
        for path in item["paths"]:
            key = (item["toy"]["id"], path["part"]["id"], path["source_id"])
            assert key not in returned, "a path is listed twice"
            returned[key] = {
                "part": path["part"],
                "quantity": path["quantity"],
                "source_id": path["source_id"],
                "factory": path["factory"],
                "supplier": path["supplier"],
                "flags": [flag["id"] for flag in path["flags"]],
                "alternates": sorted(alt["source_id"] for alt in path["alternate_sources"]),
            }
    return returned


async def test_ac16_every_path_is_real_and_none_is_missing(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    # Supplier flags, factory flags, a factory under both, and a cleared flag.
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "factories", "FAC-0007")
    await api.flag(fin1, "suppliers", "SUP-014")
    await api.flag(fin1, "factories", "FAC-0008")
    await api.flag(fin1, "factories", "FAC-0003")
    await api.flag(fin1, "factories", "FAC-0003", "unflag")

    body = await _affected(api, fin1)
    expected = await _derive_paths(owner_conn, fin1)

    assert expected, "the flags hit nothing: the test proves nothing"
    assert _returned_paths(body) == expected
    assert {item["toy"]["id"] for item in body["items"]} == {toy for toy, _, _ in expected}
    for path in _all_paths(body):
        assert 1 <= len(path["flags"]) <= 2
        assert all(flag["active"] for flag in path["flags"])
    assert any(len(path["flags"]) == 2 for path in _all_paths(body))
    assert any(path["alternate_sources"] for path in _all_paths(body))


async def test_ac16_holds_for_another_finisher_with_only_a_factory_flag(
    api: Api, fin4: Tenant, owner_conn: AsyncConnection
) -> None:
    await api.flag(fin4, "factories", "FAC-0008")

    body = await _affected(api, fin4)
    expected = await _derive_paths(owner_conn, fin4)

    assert expected
    assert _returned_paths(body) == expected


async def test_an_alternate_names_its_real_factory_and_supplier(
    api: Api, fin1: Tenant, owner_conn: AsyncConnection
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-014")
    body = await _affected(api, fin1)

    await act_as(owner_conn, fin1.finisher_id)
    rows = await owner_conn.execute(
        text(
            "SELECT ps.id, f.id AS f_id, f.code AS f_code, f.name AS f_name,"
            " s.id AS s_id, s.code AS s_code, s.name AS s_name"
            " FROM part_sources ps JOIN factories f ON f.id = ps.factory_id"
            " JOIN suppliers s ON s.id = f.supplier_id"
        )
    )
    sources = {
        str(r.id): {
            "source_id": str(r.id),
            "factory": {"id": str(r.f_id), "code": r.f_code, "name": r.f_name},
            "supplier": {"id": str(r.s_id), "code": r.s_code, "name": r.s_name},
        }
        for r in rows
    }

    alternates = [alt for path in _all_paths(body) for alt in path["alternate_sources"]]
    assert alternates
    assert all(alt == sources[alt["source_id"]] for alt in alternates)


# --- AC17: the clean alternate -------------------------------------------------


async def test_ac17_sup_014_reaches_toy_0032_through_prt_0014_with_an_alternate(
    api: Api, fin1: Tenant
) -> None:
    flag = await api.flag(fin1, "suppliers", "SUP-014")

    body = await _affected(api, fin1)

    item = _item(body, "TOY-0032")
    assert item["toy"]["affected"] is True
    [path] = [path for path in item["paths"] if path["part"]["code"] == "PRT-0014"]
    assert set(path) == {
        "part",
        "quantity",
        "source_id",
        "factory",
        "supplier",
        "flags",
        "alternate_sources",
    }
    assert path["part"] == {
        "id": str(fin1.parts["PRT-0014"]),
        "code": "PRT-0014",
        "name": path["part"]["name"],
    }
    assert path["supplier"]["id"] == str(fin1.suppliers["SUP-014"])
    assert path["supplier"]["code"] == "SUP-014"
    assert path["factory"]["id"] == str(fin1.factories[path["factory"]["code"]])
    # The full Flag, exactly as the flag endpoint returned it.
    assert path["flags"] == [flag]
    [alternate] = path["alternate_sources"]
    assert set(alternate) == {"source_id", "factory", "supplier"}
    assert (alternate["supplier"]["code"], alternate["factory"]["code"]) == ("SUP-024", "FAC-0113")
    assert alternate["factory"]["id"] == str(fin1.factories["FAC-0113"])
    assert alternate["supplier"]["id"] == str(fin1.suppliers["SUP-024"])
    assert alternate["source_id"] != path["source_id"]


async def test_a_part_hit_on_every_source_has_no_alternate(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-014")
    await api.flag(fin1, "suppliers", "SUP-024")

    body = await _affected(api, fin1)

    paths = [p for p in _item(body, "TOY-0032")["paths"] if p["part"]["code"] == "PRT-0014"]
    assert sorted(path["supplier"]["code"] for path in paths) == ["SUP-014", "SUP-024"]
    assert all(path["alternate_sources"] == [] for path in paths)


# --- AC18: a supplier flag and a factory flag together -------------------------


async def test_ac18_a_source_under_both_flags_is_one_path_listing_both(
    api: Api, fin1: Tenant
) -> None:
    supplier_flag = await api.flag(fin1, "suppliers", "SUP-001")
    factory_flag = await api.flag(fin1, "factories", "FAC-0007")

    both = await _affected(api, fin1)

    assert both["total"] == both["totals"]["toy_count"] == SUP_001_TOYS
    assert both["totals"]["units_per_year"] == SUP_001_UNITS
    assert both["totals"]["annual_revenue_usd"] == SUP_001_REVENUE
    through = [p for p in _all_paths(both) if p["factory"]["code"] == "FAC-0007"]
    elsewhere = [p for p in _all_paths(both) if p["factory"]["code"] != "FAC-0007"]
    assert through and elsewhere
    # Oldest first.
    assert all(path["flags"] == [supplier_flag, factory_flag] for path in through)
    assert all(path["flags"] == [supplier_flag] for path in elsewhere)
    assert (await api.get("/summary", fin1))["affected_toy_count"] == SUP_001_TOYS

    await api.flag(fin1, "suppliers", "SUP-001", "unflag")
    after = await _affected(api, fin1)

    assert after["total"] == after["totals"]["toy_count"] == 12
    assert all(path["flags"] == [factory_flag] for path in _all_paths(after))
    assert {path["factory"]["code"] for path in _all_paths(after)} == {"FAC-0007"}
    summary = await api.get("/summary", fin1)
    assert summary["affected_toy_count"] == 12
    assert (summary["flagged_supplier_count"], summary["flagged_factory_count"]) == (0, 1)


# --- AC19: unflagging restores the previous set --------------------------------


@pytest.mark.parametrize("already", [[], [("factories", "FAC-0007")], [("suppliers", "SUP-014")]])
async def test_ac19_unflagging_restores_the_previous_affected_set_exactly(
    api: Api, fin1: Tenant, already: list[tuple[str, str]]
) -> None:
    for kind, code in already:
        await api.flag(fin1, kind, code)
    before = (await _affected(api, fin1), await api.get("/summary", fin1))

    await api.flag(fin1, "suppliers", "SUP-001")
    during = await _affected(api, fin1)
    cleared = await api.flag(fin1, "suppliers", "SUP-001", "unflag")

    assert during != before[0]
    assert (await _affected(api, fin1), await api.get("/summary", fin1)) == before
    history = await api.get("/flags", fin1, active="false")
    assert history["items"] == [cleared]
    assert cleared["cleared_reason"] == "unflag SUP-001"
    assert cleared["cleared_by"]["id"] == str(fin1.user_id)
    assert cleared["cleared_at"] is not None
    assert cleared["active"] is False


# --- A toy is counted once -----------------------------------------------------


async def test_a_toy_reached_by_several_paths_is_counted_once_in_every_total(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-014")
    await api.flag(fin1, "factories", "FAC-0007")

    body = await _affected(api, fin1)
    summary = await api.get("/summary", fin1)

    toys = [item["toy"] for item in body["items"]]
    assert any(len(item["paths"]) > 1 for item in body["items"])
    assert len({toy["id"] for toy in toys}) == len(toys) == body["total"]
    assert body["totals"] == {
        "toy_count": len(toys),
        "units_per_year": sum(toy["units_per_year"] for toy in toys),
        "annual_revenue_usd": str(sum(Decimal(toy["annual_revenue_usd"]) for toy in toys)),
    }
    assert summary["affected_toy_count"] == len(toys)
    assert summary["units_per_year_at_risk"] == body["totals"]["units_per_year"]
    assert summary["annual_revenue_at_risk_usd"] == body["totals"]["annual_revenue_usd"]
    # Each of a toy's paths is listed once.
    for item in body["items"]:
        keys = [(path["part"]["id"], path["source_id"]) for path in item["paths"]]
        assert len(set(keys)) == len(keys)


async def test_the_toy_is_the_toy_list_item_and_the_set_matches_the_toys_filter(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "factories", "FAC-0008")

    body = await _affected(api, fin1)
    toys = await api.everything("toys", fin1, affected="true")

    assert [item["toy"] for item in body["items"]] == toys
    assert set(body) == {"items", "total", "limit", "offset", "totals"}
    assert all(set(item) == {"toy", "paths"} for item in body["items"])
    for item in body["items"]:
        assert item["paths"]
        # Parts with a hit source, however many of their sources are hit.
        parts = {path["part"]["id"] for path in item["paths"]}
        assert len(parts) == item["toy"]["flagged_part_count"]


async def test_paths_are_ordered_by_part_code_then_factory_code(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-014")
    await api.flag(fin1, "suppliers", "SUP-024")

    body = await _affected(api, fin1)

    for item in body["items"]:
        order = [(path["part"]["code"], path["factory"]["code"]) for path in item["paths"]]
        assert order == sorted(order)
    assert len(_item(body, "TOY-0032")["paths"]) > 1


async def test_a_path_quantity_is_the_bom_quantity(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-014")

    body = await _affected(api, fin1)
    toy = await api.detail("toys", fin1, "TOY-0032")

    quantities = {line["part"]["code"]: line["quantity"] for line in toy["bom"]}
    paths = _item(body, "TOY-0032")["paths"]
    assert all(path["quantity"] == quantities[path["part"]["code"]] for path in paths)


# --- Filters: supplier_id, factory_id ------------------------------------------


async def test_supplier_filter_narrows_toys_paths_and_totals(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-014")
    everything = await _affected(api, fin1)

    body = await _affected(api, fin1, supplier_id=str(fin1.suppliers["SUP-001"]))

    assert everything["total"] > SUP_001_TOYS
    assert body["total"] == SUP_001_TOYS
    assert body["totals"] == {
        "toy_count": SUP_001_TOYS,
        "units_per_year": SUP_001_UNITS,
        "annual_revenue_usd": SUP_001_REVENUE,
    }
    assert {path["supplier"]["code"] for path in _all_paths(body)} == {"SUP-001"}
    # The toy itself is not narrowed: it is the same item as without the filter.
    by_code = {item["toy"]["code"]: item for item in everything["items"]}
    for item in body["items"]:
        whole = by_code[item["toy"]["code"]]
        assert item["toy"] == whole["toy"]
        assert item["paths"] == [p for p in whole["paths"] if p["supplier"]["code"] == "SUP-001"]


async def test_factory_filter_narrows_to_paths_through_that_factory(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")

    body = await _affected(api, fin1, factory_id=str(fin1.factories["FAC-0007"]))

    assert body["total"] == body["totals"]["toy_count"] == 12
    assert {path["factory"]["code"] for path in _all_paths(body)} == {"FAC-0007"}
    assert all(item["paths"] for item in body["items"])


async def test_supplier_filter_finds_toys_hit_through_a_factory_flag(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "factories", "FAC-0007")
    await api.flag(fin1, "suppliers", "SUP-014")

    body = await _affected(api, fin1, supplier_id=str(fin1.suppliers["SUP-001"]))

    assert body["total"] == 12
    assert {path["factory"]["code"] for path in _all_paths(body)} == {"FAC-0007"}


async def test_a_filter_on_an_unflagged_target_is_empty(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")

    by_supplier = await _affected(api, fin1, supplier_id=str(fin1.suppliers["SUP-002"]))
    by_factory = await _affected(api, fin1, factory_id=str(fin1.factories["FAC-0008"]))

    assert (by_supplier["items"], by_supplier["totals"]) == ([], NOTHING)
    assert (by_factory["items"], by_factory["totals"]) == ([], NOTHING)


async def test_both_filters_combine_with_and(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "suppliers", "SUP-002")
    sup_001, sup_002 = str(fin1.suppliers["SUP-001"]), str(fin1.suppliers["SUP-002"])
    fac_0007 = str(fin1.factories["FAC-0007"])

    own = await _affected(api, fin1, supplier_id=sup_001, factory_id=fac_0007)
    other = await _affected(api, fin1, supplier_id=sup_002, factory_id=fac_0007)

    assert own["total"] == 12
    assert (other["total"], other["items"], other["totals"]) == (0, [], NOTHING)


async def test_a_filter_by_an_unknown_or_foreign_id_is_an_empty_page(
    api: Api, fin1: Tenant, fin4: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin4, "suppliers", "SUP-001")

    for params in (
        {"supplier_id": str(uuid.uuid4())},
        {"factory_id": str(uuid.uuid4())},
        {"supplier_id": str(fin4.suppliers["SUP-001"])},
        {"factory_id": str(fin4.factories["FAC-0007"])},
    ):
        body = await api.get("/affected-toys", fin1, **params)
        assert body == {"items": [], "total": 0, "limit": 50, "offset": 0, "totals": NOTHING}


# --- Order, search and paging --------------------------------------------------


async def test_default_order_is_toy_code_and_sort_revenue_is_highest_first(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")

    by_code = await _affected(api, fin1)
    explicit = await _affected(api, fin1, sort="code")
    by_revenue = await _affected(api, fin1, sort="revenue")
    top5 = await api.get("/affected-toys", fin1, sort="revenue", limit=5)

    assert _codes(by_code) == sorted(_codes(by_code))
    assert explicit == by_code
    revenue = [Decimal(item["toy"]["annual_revenue_usd"]) for item in by_revenue["items"]]
    assert revenue == sorted(revenue, reverse=True)
    assert len(set(revenue)) > 1
    assert sorted(_codes(by_revenue)) == _codes(by_code)
    assert by_revenue["totals"] == by_code["totals"]
    # What the dashboard asks for.
    assert top5["items"] == by_revenue["items"][:5]
    assert (top5["total"], top5["totals"]) == (SUP_001_TOYS, by_code["totals"])


async def test_pages_walk_the_whole_result_and_totals_cover_all_of_it(
    api: Api, fin1: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    whole = await _affected(api, fin1)

    seen = []
    for offset in range(0, SUP_001_TOYS, 5):
        page = await api.get("/affected-toys", fin1, limit=5, offset=offset)
        assert (page["total"], page["limit"], page["offset"]) == (SUP_001_TOYS, 5, offset)
        assert page["totals"] == whole["totals"]
        seen += page["items"]
    past = await api.get("/affected-toys", fin1, offset=500)

    assert seen == whole["items"]
    assert (past["items"], past["total"], past["totals"]) == ([], SUP_001_TOYS, whole["totals"])


async def test_q_narrows_the_toys_and_the_totals(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    whole = await _affected(api, fin1)
    target = whole["items"][3]["toy"]

    by_code = await _affected(api, fin1, q=target["code"].lower())
    by_name = await _affected(api, fin1, q=target["name"].upper())
    blank = await _affected(api, fin1, q="   ")
    literal = await _affected(api, fin1, q="%")

    assert [item["toy"] for item in by_code["items"]] == [target]
    assert by_code["totals"] == {
        "toy_count": 1,
        "units_per_year": target["units_per_year"],
        "annual_revenue_usd": target["annual_revenue_usd"],
    }
    assert target["code"] in _codes(by_name)
    assert all(target["name"].lower() in i["toy"]["name"].lower() for i in by_name["items"])
    assert by_name["totals"]["toy_count"] == by_name["total"] < SUP_001_TOYS
    assert blank == whole
    assert (literal["items"], literal["totals"]) == ([], NOTHING)


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"q": "x" * 101},
        {"sort": "name"},
        {"supplier_id": "SUP-001"},
        {"factory_id": "not-a-uuid"},
    ],
)
async def test_bad_parameters_are_422(
    client: AsyncClient, auth: Auth, params: dict[str, Any]
) -> None:
    response = await client.get("/affected-toys", params=params, headers=auth("FIN-001"))

    assert response.status_code == 422
    assert set(response.json()) == {"detail"}
    assert response.json()["detail"].startswith(f"{next(iter(params))}: ")


# --- Isolation -----------------------------------------------------------------

AC4_PATHS = ["/summary", "/suppliers", "/affected-toys", "/flags"]


@pytest.mark.parametrize("fin4_has_flags", [False, True])
async def test_ac4_another_finishers_flag_changes_nothing_byte_for_byte(
    api: Api, client: AsyncClient, auth: Auth, fin1: Tenant, fin4: Tenant, fin4_has_flags: bool
) -> None:
    if fin4_has_flags:
        await api.flag(fin4, "suppliers", "SUP-002")
        await api.flag(fin4, "factories", "FAC-0007")

    async def responses() -> list[bytes]:
        found = []
        for path in AC4_PATHS:
            response = await client.get(path, headers=auth("FIN-004"))
            assert response.status_code == 200
            found.append(response.content)
        return found

    before = await responses()
    await api.flag(fin1, "suppliers", "SUP-001")

    assert (await _affected(api, fin1))["total"] == SUP_001_TOYS
    assert await responses() == before
    assert (await api.get("/summary", fin4))["affected_toy_count"] == (
        (await api.get("/affected-toys", fin4))["total"]
    )


async def test_each_finisher_sees_only_its_own_toys_and_ids(
    api: Api, fin1: Tenant, fin4: Tenant
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin4, "suppliers", "SUP-001")

    for tenant, other in ((fin1, fin4), (fin4, fin1)):
        body = await _affected(api, tenant)
        assert body["items"]
        assert {uuid.UUID(item["toy"]["id"]) for item in body["items"]} <= set(tenant.toys.values())
        foreign = (
            set(other.toys.values())
            | set(other.parts.values())
            | set(other.factories.values())
            | set(other.suppliers.values())
        )
        ids = {uuid.UUID(item["toy"]["id"]) for item in body["items"]}
        for path in _all_paths(body):
            ids |= {uuid.UUID(path[key]["id"]) for key in ("part", "factory", "supplier")}
            ids |= {uuid.UUID(flag["flagged_by"]["id"]) for flag in path["flags"]}
        assert not ids & foreign
        assert other.user_id not in ids
        summary = await api.get("/summary", tenant)
        assert summary["affected_toy_count"] == body["total"]
        assert summary["flagged_supplier_count"] == 1


@pytest.mark.parametrize("path", ["/affected-toys", "/summary"])
async def test_a_finisher_id_parameter_changes_nothing(
    api: Api, fin1: Tenant, fin4: Tenant, path: str
) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    plain = await api.get(path, fin1)

    assert await api.get(path, fin1, finisher_id=str(fin4.finisher_id)) == plain


@pytest.mark.parametrize("path", ["/affected-toys", "/summary"])
async def test_without_a_token_it_is_401(client: AsyncClient, path: str) -> None:
    for headers in ({}, {"Authorization": "Bearer nonsense"}):
        response = await client.get(path, headers=headers)

        assert response.status_code == 401
        assert response.json() == {"detail": "Not authenticated"}
        assert response.headers["WWW-Authenticate"] == "Bearer"


# --- Query count ---------------------------------------------------------------


async def test_affected_toys_runs_a_fixed_number_of_statements(api: Api, fin1: Tenant) -> None:
    await api.flag(fin1, "suppliers", "SUP-001")
    await api.flag(fin1, "factories", "FAC-0007")
    await api.flag(fin1, "suppliers", "SUP-014")

    counts = {}
    for limit in (1, 10, 200):
        with count_statements() as statements:
            page = await api.get("/affected-toys", fin1, limit=limit)
        counts[len(page["items"])] = len(statements)

    assert len(counts) == 3  # three different page sizes were really read
    assert set(counts.values()) == {AFFECTED_STATEMENTS}


async def test_summary_runs_a_fixed_number_of_statements(api: Api, fin1: Tenant) -> None:
    counts = set()
    for supplier in (None, "SUP-001", "SUP-014"):
        if supplier:
            await api.flag(fin1, "suppliers", supplier)
        with count_statements() as statements:
            await api.get("/summary", fin1)
        counts.add(len(statements))

    assert counts == {SUMMARY_STATEMENTS}


# --- OpenAPI -------------------------------------------------------------------


async def test_openapi_describes_both_routes(client: AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()

    affected = spec["paths"]["/api/v1/affected-toys"]["get"]
    assert {p["name"] for p in affected["parameters"]} == {
        "limit",
        "offset",
        "q",
        "supplier_id",
        "factory_id",
        "sort",
    }
    assert set(affected["responses"]) == {"200", "401", "422"}
    assert affected["security"] == [{"HTTPBearer": []}]
    page = spec["components"]["schemas"]["AffectedPage"]
    assert set(page["required"]) == {"items", "total", "limit", "offset", "totals"}

    summary = spec["paths"]["/api/v1/summary"]["get"]
    assert "parameters" not in summary
    assert set(summary["responses"]) == {"200", "401"}
    assert summary["security"] == [{"HTTPBearer": []}]
    assert set(spec["components"]["schemas"]["Summary"]["required"]) == {
        "toy_count",
        "affected_toy_count",
        "supplier_count",
        "flagged_supplier_count",
        "flagged_factory_count",
        "units_per_year_at_risk",
        "annual_revenue_at_risk_usd",
    }
