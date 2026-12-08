"""What the active flags affect: the affected toys with their trace paths, and
the dashboard summary (docs/spec.md, "Trace" and the `/affected-toys` and
`/summary` shapes; D3, D8, D13).

A trace path is toy → BOM line → part → part source → factory → supplier,
ending at the active flags that hit the source. Which sources are hit comes
from `trace.source_hits` and nowhere else.

Both endpoints take their totals from `_totals`, so the summary and the
affected-toys list cannot disagree. A toy is counted once however many paths
lead to it: the totals are computed over toys, never over paths.

`/affected-toys` runs a fixed number of statements whatever the page size.
"""

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.catalog import ToyItem, toy_select
from app.api.deps import Context
from app.api.errors import INVALID, UNAUTHENTICATED
from app.api.flags import FlagOut, TargetRef, flag_select
from app.api.listing import ListQuery, Page, search
from app.api.trace import source_hits
from app.models import BomLine, Factory, Flag, Part, PartSource, Supplier, Toy

router = APIRouter(tags=["affected"], responses=UNAUTHENTICATED)

CENT = Decimal("0.01")
REVENUE = Toy.retail_price_usd * Toy.units_per_year


# --- Shapes -----------------------------------------------------------------


class AlternateSource(BaseModel):
    """Another source of a path's part that no active flag hits."""

    source_id: uuid.UUID
    factory: TargetRef
    supplier: TargetRef


class TracePath(BaseModel):
    """One hit source of one part of the toy."""

    part: TargetRef
    quantity: int
    source_id: uuid.UUID
    factory: TargetRef
    supplier: TargetRef
    # The active flags that hit the source: one or two, oldest first.
    flags: list[FlagOut]
    # The part's sources that are not hit, by factory code. Empty when there are none.
    alternate_sources: list[AlternateSource]


class AffectedToy(BaseModel):
    toy: ToyItem
    paths: list[TracePath]


class AffectedTotals(BaseModel):
    """Over the whole filtered result, each toy counted once."""

    toy_count: int
    units_per_year: int
    annual_revenue_usd: Decimal


class AffectedPage(Page[AffectedToy]):
    totals: AffectedTotals


class Summary(BaseModel):
    toy_count: int
    affected_toy_count: int
    supplier_count: int
    # Suppliers with an active flag on the supplier itself.
    flagged_supplier_count: int
    # Factories with an active flag of their own.
    flagged_factory_count: int
    units_per_year_at_risk: int
    annual_revenue_at_risk_usd: Decimal


# --- Queries ----------------------------------------------------------------


def _affected(
    supplier_id: uuid.UUID | None = None, factory_id: uuid.UUID | None = None
) -> ColumnElement[bool]:
    """Per toy: it has a part with a hit source, at the given supplier and
    factory when they are set."""
    hits = source_hits().subquery()
    stmt = (
        select(1)
        .select_from(BomLine)
        .join(hits, hits.c.part_id == BomLine.part_id)
        .where(BomLine.toy_id == Toy.id)
    )
    if supplier_id is not None:
        stmt = stmt.where(hits.c.supplier_id == supplier_id)
    if factory_id is not None:
        stmt = stmt.where(hits.c.factory_id == factory_id)
    return exists(stmt)


async def _totals(
    session: AsyncSession, affected: ColumnElement[bool], q: str | None = None
) -> AffectedTotals:
    """Count, units and revenue of the toys matching `affected` and `q`. One row
    per toy goes into the sums, so a toy reached by several paths is counted once."""
    stmt = select(
        func.count(),
        func.coalesce(func.sum(Toy.units_per_year), 0),
        func.coalesce(func.sum(REVENUE), 0),
    ).where(affected)
    row = (await session.execute(search(stmt, q, Toy.code, Toy.name))).one()
    return AffectedTotals(
        toy_count=row[0],
        units_per_year=row[1],
        annual_revenue_usd=Decimal(row[2]).quantize(CENT),
    )


async def _paths(
    session: AsyncSession,
    toy_ids: list[uuid.UUID],
    supplier_id: uuid.UUID | None,
    factory_id: uuid.UUID | None,
) -> dict[uuid.UUID, list[TracePath]]:
    """The trace paths of the given toys, by toy, ordered by part code then
    factory code. Three statements however many toys."""
    hits = source_hits().subquery()
    hit_sources = select(hits.c.source_id)

    path_stmt = (
        select(
            BomLine.toy_id,
            BomLine.quantity,
            Part.id.label("part_id"),
            Part.code.label("part_code"),
            Part.name.label("part_name"),
            PartSource.id.label("source_id"),
            Factory.id.label("factory_id"),
            Factory.code.label("factory_code"),
            Factory.name.label("factory_name"),
            Supplier.id.label("supplier_id"),
            Supplier.code.label("supplier_code"),
            Supplier.name.label("supplier_name"),
        )
        .select_from(BomLine)
        .join(Part, Part.id == BomLine.part_id)
        .join(PartSource, PartSource.part_id == Part.id)
        .join(Factory, Factory.id == PartSource.factory_id)
        .join(Supplier, Supplier.id == Factory.supplier_id)
        .where(BomLine.toy_id.in_(toy_ids), PartSource.id.in_(hit_sources))
        .order_by(Part.code, Factory.code)
    )
    if supplier_id is not None:
        path_stmt = path_stmt.where(Factory.supplier_id == supplier_id)
    if factory_id is not None:
        path_stmt = path_stmt.where(Factory.id == factory_id)
    path_rows = (await session.execute(path_stmt)).all()

    flag_rows = await session.execute(
        flag_select()
        .add_columns(hits.c.source_id.label("hit_source_id"))
        .join(hits, hits.c.flag_id == Flag.id)
        .where(hits.c.source_id.in_([row.source_id for row in path_rows]))
        .order_by(Flag.flagged_at, Flag.id)
    )
    flags: dict[uuid.UUID, list[FlagOut]] = defaultdict(list)
    for row in flag_rows:
        flags[row.hit_source_id].append(FlagOut.from_row(row))

    alternate_rows = await session.execute(
        select(
            PartSource.id,
            PartSource.part_id,
            Factory.id.label("factory_id"),
            Factory.code.label("factory_code"),
            Factory.name.label("factory_name"),
            Supplier.id.label("supplier_id"),
            Supplier.code.label("supplier_code"),
            Supplier.name.label("supplier_name"),
        )
        .select_from(PartSource)
        .join(Factory, Factory.id == PartSource.factory_id)
        .join(Supplier, Supplier.id == Factory.supplier_id)
        .where(
            PartSource.part_id.in_({row.part_id for row in path_rows}),
            PartSource.id.not_in(hit_sources),
        )
        .order_by(Factory.code)
    )
    alternates: dict[uuid.UUID, list[AlternateSource]] = defaultdict(list)
    for row in alternate_rows:
        alternates[row.part_id].append(
            AlternateSource(
                source_id=row.id,
                factory=_ref(row, "factory"),
                supplier=_ref(row, "supplier"),
            )
        )

    paths: dict[uuid.UUID, list[TracePath]] = defaultdict(list)
    for row in path_rows:
        paths[row.toy_id].append(
            TracePath(
                part=_ref(row, "part"),
                quantity=row.quantity,
                source_id=row.source_id,
                factory=_ref(row, "factory"),
                supplier=_ref(row, "supplier"),
                flags=flags[row.source_id],
                alternate_sources=alternates[row.part_id],
            )
        )
    return paths


def _ref(row: Any, prefix: str) -> TargetRef:
    return TargetRef(
        id=getattr(row, f"{prefix}_id"),
        code=getattr(row, f"{prefix}_code"),
        name=getattr(row, f"{prefix}_name"),
    )


# --- Endpoints --------------------------------------------------------------


@router.get("/affected-toys", responses=INVALID)
async def list_affected_toys(
    ctx: Context,
    params: ListQuery,
    supplier_id: Annotated[
        uuid.UUID | None,
        Query(description="Only paths through a factory of this supplier."),
    ] = None,
    factory_id: Annotated[
        uuid.UUID | None, Query(description="Only paths through this factory.")
    ] = None,
    sort: Annotated[
        Literal["code", "revenue"],
        Query(description="By toy code, or by annual revenue with the highest first."),
    ] = "code",
) -> AffectedPage:
    """The toys an active flag reaches, each with its trace paths. With
    `supplier_id` or `factory_id`, only the toys and paths through that target.
    `totals` covers the whole filtered result, not the page."""
    affected = _affected(supplier_id, factory_id)
    stmt = search(toy_select().where(affected), params.q, Toy.code, Toy.name)
    totals = await _totals(ctx.session, affected, params.q)
    order = (REVENUE.desc(), Toy.code) if sort == "revenue" else (Toy.code,)
    rows = (
        await ctx.session.execute(stmt.order_by(*order).limit(params.limit).offset(params.offset))
    ).all()
    paths = await _paths(ctx.session, [row.Toy.id for row in rows], supplier_id, factory_id)
    items = [AffectedToy(toy=ToyItem.from_row(row), paths=paths[row.Toy.id]) for row in rows]
    return AffectedPage(
        items=items,
        total=totals.toy_count,
        limit=params.limit,
        offset=params.offset,
        totals=totals,
    )


@router.get("/summary")
async def get_summary(ctx: Context) -> Summary:
    """The figures on the dashboard tiles."""
    active = Flag.cleared_at.is_(None)
    counts = (
        await ctx.session.execute(
            select(
                select(func.count()).select_from(Toy).scalar_subquery(),
                select(func.count()).select_from(Supplier).scalar_subquery(),
                select(func.count(Flag.supplier_id)).where(active).scalar_subquery(),
                select(func.count(Flag.factory_id)).where(active).scalar_subquery(),
            )
        )
    ).one()
    at_risk = await _totals(ctx.session, _affected())
    return Summary(
        toy_count=counts[0],
        affected_toy_count=at_risk.toy_count,
        supplier_count=counts[1],
        flagged_supplier_count=counts[2],
        flagged_factory_count=counts[3],
        units_per_year_at_risk=at_risk.units_per_year,
        annual_revenue_at_risk_usd=at_risk.annual_revenue_usd,
    )
