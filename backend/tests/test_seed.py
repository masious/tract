"""The seed (AC9 to AC12), checked on the database the harness seeded from
`toy_data/`, and the seed rules checked on small hand-written CSVs.
"""

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import TENANT_TABLES
from app.seed import SeedError, load_plan, run, seed
from tests.tenants import SEED_ROWS, SEED_TOTALS, Tenant, act_as

FINISHERS = tuple(SEED_ROWS)
SEEDED_TABLES = tuple(SEED_TOTALS)


async def _count(conn: AsyncConnection, table: str, where: str = "true") -> int:
    return (await conn.execute(text(f"SELECT count(*) FROM {table} WHERE {where}"))).scalar_one()


# --- AC9: row counts and pruning ------------------------------------------------------


def test_the_expected_counts_table_adds_up() -> None:
    assert len(FINISHERS) == 8
    for table, total in SEED_TOTALS.items():
        assert sum(rows[table] for rows in SEED_ROWS.values()) == total, table


async def test_ac9_eight_finishers_each_with_one_user(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant]
) -> None:
    rows = (
        await owner_conn.execute(
            text(
                "SELECT f.code, f.name, f.hq_country, u.display_name "
                "FROM finishers f JOIN users u ON u.finisher_id = f.id ORDER BY f.code"
            )
        )
    ).all()

    assert tuple(r.code for r in rows) == tuple(seeded) == FINISHERS
    assert all(r.display_name == f"{r.name} user" for r in rows)
    assert (rows[0].name, rows[0].hq_country) == ("Brightwell Toys", "United Kingdom")
    assert await _count(owner_conn, "users") == 8


@pytest.mark.parametrize("finisher", FINISHERS)
async def test_ac9_row_counts_match_the_seed_table(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant], finisher: str
) -> None:
    await act_as(owner_conn, seeded[finisher].finisher_id)

    counts = {table: await _count(owner_conn, table) for table in SEEDED_TABLES}

    assert counts == SEED_ROWS[finisher]
    assert await _count(owner_conn, "flags") == 0


@pytest.mark.parametrize("finisher", FINISHERS)
async def test_ac9_nothing_unreachable_from_a_bom_is_seeded(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant], finisher: str
) -> None:
    """D11: no SUP-038, and no factory, supplier or part that leads to no toy."""
    await act_as(owner_conn, seeded[finisher].finisher_id)

    assert await _count(owner_conn, "suppliers", "code = 'SUP-038'") == 0
    unreachable = {
        "factory without a part": (
            "factories f",
            "NOT EXISTS (SELECT 1 FROM part_sources s WHERE s.factory_id = f.id)",
        ),
        "supplier without a factory": (
            "suppliers s",
            "NOT EXISTS (SELECT 1 FROM factories f WHERE f.supplier_id = s.id)",
        ),
        "part without a source": (
            "parts p",
            "NOT EXISTS (SELECT 1 FROM part_sources s WHERE s.part_id = p.id)",
        ),
        "part in no toy": (
            "parts p",
            "NOT EXISTS (SELECT 1 FROM bom_lines b WHERE b.part_id = p.id)",
        ),
        "toy without a BOM": (
            "toys t",
            "NOT EXISTS (SELECT 1 FROM bom_lines b WHERE b.toy_id = t.id)",
        ),
    }
    for what, (table, where) in unreachable.items():
        assert await _count(owner_conn, table, where) == 0, what


# --- AC10: a toy_id shared by two finishers -------------------------------------------


async def test_ac10_toy_0092_is_copied_to_both_of_its_finishers(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant]
) -> None:
    toys, boms = {}, {}
    for finisher in FINISHERS:
        await act_as(owner_conn, seeded[finisher].finisher_id)
        rows = (
            await owner_conn.execute(
                text("SELECT id, retail_price_usd FROM toys WHERE code = 'TOY-0092'")
            )
        ).all()
        if not rows:
            continue
        (toys[finisher],) = rows
        bom = await owner_conn.execute(
            text(
                "SELECT p.code, b.quantity FROM bom_lines b JOIN parts p ON p.id = b.part_id "
                "WHERE b.toy_id = :toy ORDER BY p.code"
            ),
            {"toy": toys[finisher].id},
        )
        boms[finisher] = [tuple(row) for row in bom]

    assert set(toys) == {"FIN-001", "FIN-004"}
    assert toys["FIN-001"].retail_price_usd == Decimal("12.27")
    assert toys["FIN-004"].retail_price_usd == Decimal("12.36")
    assert toys["FIN-001"].id != toys["FIN-004"].id
    assert boms["FIN-001"] == boms["FIN-004"]
    assert len(boms["FIN-001"]) == 47


# --- AC11: a part with two sources ----------------------------------------------------


async def test_ac11_prt_0235_has_two_sources_in_fin_002(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant]
) -> None:
    await act_as(owner_conn, seeded["FIN-002"].finisher_id)

    sources = (
        await owner_conn.execute(
            text(
                "SELECT f.code AS factory, s.code AS supplier, ps.unit_cost_usd "
                "FROM part_sources ps "
                "JOIN parts p ON p.id = ps.part_id "
                "JOIN factories f ON f.id = ps.factory_id "
                "JOIN suppliers s ON s.id = f.supplier_id "
                "WHERE p.code = 'PRT-0235' ORDER BY f.code"
            )
        )
    ).all()

    assert [tuple(row) for row in sources] == [
        ("FAC-0008", "SUP-002", Decimal("4.18")),
        ("FAC-0104", "SUP-022", Decimal("4.40")),
    ]
    assert await _count(owner_conn, "parts", "code = 'PRT-0235'") == 1


# --- AC12: idempotent -----------------------------------------------------------------


async def _fingerprint(conn: AsyncConnection, seeded: dict[str, Tenant]) -> dict:
    """Row count and a hash of every row, per table and finisher."""

    async def of(table: str) -> tuple:
        return tuple(
            (
                await conn.execute(
                    text(
                        "SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t.id), ''))"
                        f" FROM {table} t"
                    )
                )
            ).one()
        )

    result = {(table, None): await of(table) for table in ("finishers", "users")}
    for tenant in seeded.values():
        await act_as(conn, tenant.finisher_id)
        for table in TENANT_TABLES:
            result[table, tenant.code] = await of(table)
    await act_as(conn, None)
    return result


async def test_ac12_seeding_again_changes_nothing(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant]
) -> None:
    before = await _fingerprint(owner_conn, seeded)
    await owner_conn.rollback()

    # The command's own entry point: its own connection and transaction, committed.
    assert await run() is None

    assert await _fingerprint(owner_conn, seeded) == before
    assert before["toys", "FIN-001"][0] == 36


async def test_ac12_seed_skips_before_reading_any_file(
    owner_conn: AsyncConnection, tmp_path: Path
) -> None:
    """With finishers present the CSVs are not even opened: an empty directory is fine."""
    assert await seed(owner_conn, tmp_path) is None


# --- Blank address --------------------------------------------------------------------


@pytest.mark.parametrize("finisher", ["FIN-001", "FIN-007"])
async def test_blank_factory_address_and_city_are_stored_as_null(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant], finisher: str
) -> None:
    await act_as(owner_conn, seeded[finisher].finisher_id)

    row = (
        await owner_conn.execute(
            text("SELECT address_line, city, country FROM factories WHERE code = 'FAC-0032'")
        )
    ).one()

    assert (row.address_line, row.city) == (None, None)
    assert row.country
    blank = "btrim(address_line) = '' OR btrim(city) = ''"
    assert await _count(owner_conn, "factories", blank) == 0
    # A filled address survives untouched.
    assert await _count(owner_conn, "factories", "address_line IS NOT NULL") > 170


async def test_blank_addresses_in_the_source_all_become_null(
    owner_conn: AsyncConnection, seeded: dict[str, Tenant]
) -> None:
    """Five of the six blank factories make a part. FAC-0131 makes none, so it is dropped."""
    await act_as(owner_conn, seeded["FIN-001"].finisher_id)

    codes = (
        (
            await owner_conn.execute(
                text(
                    "SELECT code FROM factories WHERE address_line IS NULL OR city IS NULL "
                    "ORDER BY code"
                )
            )
        )
        .scalars()
        .all()
    )

    assert codes == ["FAC-0032", "FAC-0035", "FAC-0037", "FAC-0135", "FAC-0197"]


# --- The seed rules on small data (no database) ---------------------------------------

SMALL = {
    "finishers": "finisher_id,finisher_name,hq_country\nFIN-A,Alpha,X\nFIN-B,Beta,Y\n",
    "suppliers": (
        "supplier_id,supplier_name,hq_country\nSUP-1,One,X\nSUP-2,Two,X\nSUP-3,No factories,X\n"
    ),
    "factories": (
        "factory_id,supplier_id,factory_name,address_line,city,country\n"
        "FAC-1,SUP-1,F1,1 Road,Town,X\n"
        "FAC-2,SUP-2,F2,,,X\n"
        "FAC-3,SUP-2,Makes nothing,3 Road,Town,X\n"
    ),
    "parts": (
        "part_id,part_name,supplier_id,factory_id,unit_cost_usd\n"
        "PRT-1,wheel,SUP-1,FAC-1,1.5\n"
        "PRT-1,wheel,SUP-2,FAC-2,1.75\n"
        "PRT-2,axle,SUP-2,FAC-2,0.4\n"
    ),
    "toys": (
        "toy_id,toy_name,finisher_id,retail_price_usd,units_per_year\n"
        "TOY-1,Shared,FIN-A,9.99,1000\n"
        "TOY-1,Shared,FIN-B,8.5,2000\n"
        "TOY-2,Only B,FIN-B,5,10\n"
    ),
    "bill_of_materials": "toy_id,part_id,quantity\nTOY-1,PRT-2,3\nTOY-2,PRT-1,2\n",
}


def _write(directory: Path, **overrides: str) -> Path:
    for name, content in {**SMALL, **overrides}.items():
        (directory / f"{name}.csv").write_text(content, encoding="utf-8")
    return directory


def _codes(rows: list[dict[str, str]], column: str) -> list[str]:
    return [row[column] for row in rows]


def test_plan_gives_each_finisher_only_what_its_boms_reach(tmp_path: Path) -> None:
    a, b = load_plan(_write(tmp_path))

    # FIN-A: TOY-1 -> PRT-2 -> FAC-2 -> SUP-2. No PRT-1, FAC-1 or SUP-1.
    assert (a.code, _codes(a.toys, "toy_id")) == ("FIN-A", ["TOY-1"])
    assert _codes(a.parts, "part_id") == ["PRT-2"]
    assert _codes(a.factories, "factory_id") == ["FAC-2"]
    assert _codes(a.suppliers, "supplier_id") == ["SUP-2"]
    assert a.counts == {
        "toys": 1,
        "bom_lines": 1,
        "parts": 1,
        "part_sources": 1,
        "factories": 1,
        "suppliers": 1,
    }

    # FIN-B: both toys, the dual-sourced PRT-1 once with two sources. Never FAC-3 or SUP-3.
    assert _codes(b.toys, "toy_id") == ["TOY-1", "TOY-2"]
    assert _codes(b.bom, "toy_id") == ["TOY-1", "TOY-2"]
    assert _codes(b.parts, "part_id") == ["PRT-1", "PRT-2"]
    assert [(s["part_id"], s["factory_id"]) for s in b.sources] == [
        ("PRT-1", "FAC-1"),
        ("PRT-1", "FAC-2"),
        ("PRT-2", "FAC-2"),
    ]
    assert _codes(b.factories, "factory_id") == ["FAC-1", "FAC-2"]
    assert _codes(b.suppliers, "supplier_id") == ["SUP-1", "SUP-2"]


def test_plan_copies_a_shared_toy_id_with_each_owners_own_figures(tmp_path: Path) -> None:
    a, b = load_plan(_write(tmp_path))

    assert a.toys[0]["retail_price_usd"] == "9.99"
    assert b.toys[0]["retail_price_usd"] == "8.5"
    assert a.bom == [line for line in b.bom if line["toy_id"] == "TOY-1"]


@pytest.mark.parametrize(
    ("file", "content", "message"),
    [
        (
            "bill_of_materials",
            "toy_id,part_id,quantity\nTOY-1,PRT-9,1\n",
            "unknown part PRT-9",
        ),
        (
            "parts",
            "part_id,part_name,supplier_id,factory_id,unit_cost_usd\nPRT-2,axle,SUP-2,FAC-9,1\n",
            "unknown factory FAC-9",
        ),
        (
            "factories",
            "factory_id,supplier_id,factory_name,address_line,city,country\nFAC-2,SUP-9,F,,,X\n",
            "unknown supplier SUP-9",
        ),
        (
            "toys",
            "toy_id,toy_name,finisher_id,retail_price_usd,units_per_year\nTOY-1,T,FIN-Z,1,1\n",
            "unknown finisher FIN-Z",
        ),
        ("suppliers", "supplier_id,supplier_name\nSUP-1,One\n", "missing column.* hq_country"),
        (
            "finishers",
            "finisher_id,finisher_name,hq_country\nFIN-A,Alpha,X\nFIN-A,Again,X\n",
            "FIN-A appears more than once",
        ),
    ],
    ids=lambda value: value if value in SMALL else "",
)
def test_plan_rejects_inconsistent_files(
    tmp_path: Path, file: str, content: str, message: str
) -> None:
    with pytest.raises(SeedError, match=message):
        load_plan(_write(tmp_path, **{file: content}))


def test_plan_reports_a_missing_file(tmp_path: Path) -> None:
    _write(tmp_path)
    (tmp_path / "toys.csv").unlink()

    with pytest.raises(SeedError, match=r"Seed file not found: .*toys\.csv"):
        load_plan(tmp_path)
