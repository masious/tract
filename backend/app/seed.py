"""Seed the database from the six source CSVs (docs/spec.md, "Seed").

    uv run python -m app.seed

Runs as the owner role, in one transaction, and does nothing when `finishers`
already has rows. Every finisher gets its own copy of what its BOMs reach
(D10, D11): nothing is shared between tenants.

Two halves, so the rules can be tested without a database:

- `load_plan` reads the CSVs and decides which rows each finisher gets.
- `seed` writes a plan through one connection.
"""

import asyncio
import csv
import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.models import BomLine, Factory, Finisher, Part, PartSource, Supplier, Toy, User

# The columns each file must have. `parts.supplier_id` is in the export but is
# not read: the supplier of a source is the supplier of its factory.
CSV_COLUMNS = {
    "finishers": ("finisher_id", "finisher_name", "hq_country"),
    "suppliers": ("supplier_id", "supplier_name", "hq_country"),
    "factories": (
        "factory_id",
        "supplier_id",
        "factory_name",
        "address_line",
        "city",
        "country",
    ),
    "parts": ("part_id", "part_name", "factory_id", "unit_cost_usd"),
    "toys": ("toy_id", "toy_name", "finisher_id", "retail_price_usd", "units_per_year"),
    "bill_of_materials": ("toy_id", "part_id", "quantity"),
}

# Serializes concurrent seed runs, so two containers starting at once cannot
# both see an empty database. Any constant works; it only has to be the same.
SEED_LOCK_KEY = 4_117_001

Row = dict[str, str]
Counts = dict[str, int]


class SeedError(Exception):
    """The source files are missing, malformed or inconsistent."""


@dataclass(frozen=True)
class FinisherPlan:
    """Everything one finisher receives, as CSV rows."""

    finisher: Row
    toys: list[Row]
    bom: list[Row]
    parts: list[Row]  # one row per distinct part_id
    sources: list[Row]  # every parts.csv row of those parts
    factories: list[Row]
    suppliers: list[Row]

    @property
    def code(self) -> str:
        return self.finisher["finisher_id"]

    @property
    def counts(self) -> Counts:
        return {
            "toys": len(self.toys),
            "bom_lines": len(self.bom),
            "parts": len(self.parts),
            "part_sources": len(self.sources),
            "factories": len(self.factories),
            "suppliers": len(self.suppliers),
        }


def _read(data_dir: Path, name: str) -> list[Row]:
    path = data_dir / f"{name}.csv"
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            missing = set(CSV_COLUMNS[name]) - set(reader.fieldnames or ())
            if missing:
                raise SeedError(f"{path.name}: missing column(s) {', '.join(sorted(missing))}")
            return list(reader)
    except FileNotFoundError as exc:
        raise SeedError(f"Seed file not found: {path}") from exc


def _by_id(rows: list[Row], column: str, file: str) -> dict[str, Row]:
    index: dict[str, Row] = {}
    for row in rows:
        if row[column] in index:
            raise SeedError(f"{file}.csv: {column} {row[column]} appears more than once")
        index[row[column]] = row
    return index


def _lookup(index: Mapping[str, Any], key: str, what: str, referrer: str) -> Any:
    try:
        return index[key]
    except KeyError:
        raise SeedError(f"{referrer} refers to unknown {what} {key}") from None


def load_plan(data_dir: Path) -> list[FinisherPlan]:
    """Read the CSVs and work out each finisher's rows, following the seed steps."""
    finishers = _read(data_dir, "finishers")
    _by_id(finishers, "finisher_id", "finishers")
    suppliers = _by_id(_read(data_dir, "suppliers"), "supplier_id", "suppliers")
    factories = _by_id(_read(data_dir, "factories"), "factory_id", "factories")

    # A part_id that appears twice is one part with two sources (D7).
    sources_by_part: dict[str, list[Row]] = defaultdict(list)
    for row in _read(data_dir, "parts"):
        sources_by_part[row["part_id"]].append(row)

    # The BOM is keyed by toy_id only, so both owners of a duplicated toy_id
    # receive a copy of its lines (D9).
    bom_by_toy: dict[str, list[Row]] = defaultdict(list)
    for row in _read(data_dir, "bill_of_materials"):
        bom_by_toy[row["toy_id"]].append(row)

    toys_by_finisher: dict[str, list[Row]] = defaultdict(list)
    known_finishers = {f["finisher_id"] for f in finishers}
    for row in _read(data_dir, "toys"):
        if row["finisher_id"] not in known_finishers:
            raise SeedError(f"Toy {row['toy_id']} refers to unknown finisher {row['finisher_id']}")
        toys_by_finisher[row["finisher_id"]].append(row)

    # Plain dict from here on: a defaultdict would answer an unknown part with
    # an empty list instead of failing.
    sources_of = dict(sources_by_part)

    plans = []
    for finisher in finishers:
        toys = toys_by_finisher.get(finisher["finisher_id"], [])
        bom = [line for toy in toys for line in bom_by_toy.get(toy["toy_id"], [])]
        part_codes = sorted({line["part_id"] for line in bom})
        sources = [
            source
            for code in part_codes
            for source in _lookup(sources_of, code, "part", "The bill of materials")
        ]
        factory_codes = sorted({source["factory_id"] for source in sources})
        factory_rows = [_lookup(factories, code, "factory", "A part") for code in factory_codes]
        supplier_codes = sorted({factory["supplier_id"] for factory in factory_rows})
        plans.append(
            FinisherPlan(
                finisher=finisher,
                toys=toys,
                bom=bom,
                parts=[sources_of[code][0] for code in part_codes],
                sources=sources,
                factories=factory_rows,
                suppliers=[_lookup(suppliers, c, "supplier", "A factory") for c in supplier_codes],
            )
        )
    return plans


def _blank_to_none(value: str) -> str | None:
    return value if value.strip() else None


def _number(convert: Any, row: Row, column: str) -> Any:
    try:
        return convert(row[column])
    except (ValueError, InvalidOperation):
        raise SeedError(f"{column} is not a number: {row[column]!r} in {row}") from None


def _new_ids(rows: list[Row], column: str) -> dict[str, uuid.UUID]:
    return {row[column]: uuid.uuid4() for row in rows}


async def _insert(conn: AsyncConnection, model: type, rows: list[dict[str, Any]]) -> None:
    if rows:
        await conn.execute(insert(model), rows)


async def _insert_finisher(conn: AsyncConnection, plan: FinisherPlan) -> None:
    finisher_id = uuid.uuid4()
    fin = {"finisher_id": finisher_id}
    f = plan.finisher

    await _insert(
        conn,
        Finisher,
        [
            {
                "id": finisher_id,
                "code": plan.code,
                "name": f["finisher_name"],
                "hq_country": f["hq_country"],
            }
        ],
    )
    await _insert(conn, User, [{**fin, "display_name": f"{f['finisher_name']} user"}])

    # The owner role is under FORCE ROW LEVEL SECURITY: tenant rows can only be
    # written for the finisher named here. Transaction-local, like a request.
    await conn.execute(
        text("SELECT set_config('app.finisher_id', :id, true)"), {"id": str(finisher_id)}
    )

    supplier_ids = _new_ids(plan.suppliers, "supplier_id")
    factory_ids = _new_ids(plan.factories, "factory_id")
    part_ids = _new_ids(plan.parts, "part_id")
    toy_ids = _new_ids(plan.toys, "toy_id")

    # Parents before children: the foreign keys are checked per statement.
    await _insert(
        conn,
        Supplier,
        [
            {
                "id": supplier_ids[r["supplier_id"]],
                **fin,
                "code": r["supplier_id"],
                "name": r["supplier_name"],
                "hq_country": r["hq_country"],
            }
            for r in plan.suppliers
        ],
    )
    await _insert(
        conn,
        Factory,
        [
            {
                "id": factory_ids[r["factory_id"]],
                **fin,
                "supplier_id": supplier_ids[r["supplier_id"]],
                "code": r["factory_id"],
                "name": r["factory_name"],
                "address_line": _blank_to_none(r["address_line"]),
                "city": _blank_to_none(r["city"]),
                "country": r["country"],
            }
            for r in plan.factories
        ],
    )
    await _insert(
        conn,
        Part,
        [
            {"id": part_ids[r["part_id"]], **fin, "code": r["part_id"], "name": r["part_name"]}
            for r in plan.parts
        ],
    )
    await _insert(
        conn,
        PartSource,
        [
            {
                **fin,
                "part_id": part_ids[r["part_id"]],
                "factory_id": factory_ids[r["factory_id"]],
                "unit_cost_usd": _number(Decimal, r, "unit_cost_usd"),
            }
            for r in plan.sources
        ],
    )
    await _insert(
        conn,
        Toy,
        [
            {
                "id": toy_ids[r["toy_id"]],
                **fin,
                "code": r["toy_id"],
                "name": r["toy_name"],
                "retail_price_usd": _number(Decimal, r, "retail_price_usd"),
                "units_per_year": _number(int, r, "units_per_year"),
            }
            for r in plan.toys
        ],
    )
    await _insert(
        conn,
        BomLine,
        [
            {
                **fin,
                "toy_id": toy_ids[r["toy_id"]],
                "part_id": part_ids[r["part_id"]],
                "quantity": _number(int, r, "quantity"),
            }
            for r in plan.bom
        ],
    )


async def seed(conn: AsyncConnection, data_dir: Path | None = None) -> dict[str, Counts] | None:
    """Load every finisher through `conn`, which must be the owner role.

    The caller owns the transaction: nothing is committed here, so a failure
    anywhere leaves the database as it was. Returns the rows written per
    finisher code, or None when the database was already seeded.
    """
    await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SEED_LOCK_KEY})
    already_seeded = (await conn.execute(text("SELECT EXISTS (SELECT 1 FROM finishers)"))).scalar()
    if already_seeded:
        return None

    plans = load_plan(data_dir or get_settings().seed_data_dir)
    for plan in plans:
        await _insert_finisher(conn, plan)
    await conn.execute(text("SELECT set_config('app.finisher_id', '', true)"))
    return {plan.code: plan.counts for plan in plans}


async def run(data_dir: Path | None = None) -> dict[str, Counts] | None:
    """Seed in a transaction of its own, as the owner role."""
    engine = create_async_engine(get_settings().owner_database_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            return await seed(conn, data_dir)
    finally:
        await engine.dispose()


def main() -> None:
    try:
        result = asyncio.run(run())
    except SeedError as exc:
        raise SystemExit(f"Seed failed, nothing was written: {exc}") from exc
    if result is None:
        print("Already seeded: finishers is not empty. Nothing was changed.")
        return
    for code, counts in result.items():
        print(code, " ".join(f"{table}={n}" for table, n in counts.items()))
    print(f"Seeded {len(result)} finishers.")


if __name__ == "__main__":
    main()
