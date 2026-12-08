"""The read-only catalog: toys, parts and suppliers, as lists and in detail
(docs/spec.md, "Read" and the Toy, Part and Supplier shapes; D7, D8, D13, D15).

Whether something is affected is computed in each query from
`trace.source_hits`, never stored and never decided here.

Every list is a fixed number of statements whatever the page size: the counts
are correlated subqueries of the page query, and flags are read once for the
whole page.
"""

import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Row, ScalarSelect, Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Context
from app.api.errors import INVALID, NOT_FOUND, UNAUTHENTICATED, not_found
from app.api.flags import FlagOut, TargetRef, flag_select
from app.api.listing import ListQuery, Page, fetch_page, search
from app.api.trace import source_hits
from app.models import BomLine, Factory, Flag, Part, PartSource, Supplier, Toy

router = APIRouter(tags=["catalog"], responses=UNAUTHENTICATED)

DETAIL_RESPONSES = NOT_FOUND | INVALID


# --- Shapes -----------------------------------------------------------------


class ToyItem(BaseModel):
    """A toy, as a list item."""

    id: uuid.UUID
    code: str
    name: str
    retail_price_usd: Decimal
    units_per_year: int
    # retail_price_usd × units_per_year
    annual_revenue_usd: Decimal
    part_count: int
    # True when any source of any of its parts is hit by an active flag.
    affected: bool
    # Parts in the BOM with at least one hit source.
    flagged_part_count: int

    @classmethod
    def from_row(cls, row: Row[Any]) -> "ToyItem":
        """Build from a row of `toy_select()`."""
        toy: Toy = row.Toy
        return cls(
            id=toy.id,
            code=toy.code,
            name=toy.name,
            retail_price_usd=toy.retail_price_usd,
            units_per_year=toy.units_per_year,
            annual_revenue_usd=toy.retail_price_usd * toy.units_per_year,
            part_count=row.part_count,
            affected=row.flagged_part_count > 0,
            flagged_part_count=row.flagged_part_count,
        )


class SourceFactory(TargetRef):
    city: str | None
    country: str


class SourceFlag(BaseModel):
    """An active flag that hits a part source, in brief. The full Flag is in `/flags`."""

    id: uuid.UUID
    target: Literal["supplier", "factory"]
    reason: str
    flagged_at: datetime


class SourceOut(BaseModel):
    """One place a part is made, and the active flags that hit it."""

    id: uuid.UUID
    unit_cost_usd: Decimal
    factory: SourceFactory
    supplier: TargetRef
    flags: list[SourceFlag]


class BomLineOut(BaseModel):
    part: TargetRef
    quantity: int
    # True when any source of the part is hit.
    affected: bool
    # True when the part is affected and also has a source that is not hit.
    has_clean_alternate: bool
    sources: list[SourceOut]


class ToyDetail(ToyItem):
    bom: list[BomLineOut]


class PartItem(BaseModel):
    """A part, as a list item."""

    id: uuid.UUID
    code: str
    name: str
    source_count: int
    toy_count: int
    # True when any of its sources is hit by an active flag.
    flagged: bool
    # True when the part is flagged and also has a source that is not hit.
    has_clean_alternate: bool

    @classmethod
    def from_row(cls, row: Row[Any]) -> "PartItem":
        """Build from a row of `part_select()`."""
        part: Part = row.Part
        return cls(
            id=part.id,
            code=part.code,
            name=part.name,
            source_count=row.source_count,
            toy_count=row.toy_count,
            flagged=row.hit_source_count > 0,
            has_clean_alternate=0 < row.hit_source_count < row.source_count,
        )


class PartToy(BaseModel):
    toy: TargetRef
    quantity: int


class PartDetail(PartItem):
    sources: list[SourceOut]
    toys: list[PartToy]


class SupplierItem(BaseModel):
    """A supplier, as a list item."""

    id: uuid.UUID
    code: str
    name: str
    hq_country: str
    factory_count: int
    part_count: int
    # Toys using this supplier: what a flag on it would affect, flagged or not.
    toy_count: int
    # The active flag on the supplier itself. Flags on its factories are not here.
    active_flag: FlagOut | None
    # Its factories that carry an active flag of their own.
    flagged_factory_count: int

    @classmethod
    def from_row(cls, row: Row[Any], active_flag: FlagOut | None) -> "SupplierItem":
        """Build from a row of `supplier_select()`."""
        supplier: Supplier = row.Supplier
        return cls(
            id=supplier.id,
            code=supplier.code,
            name=supplier.name,
            hq_country=supplier.hq_country,
            factory_count=row.factory_count,
            part_count=row.part_count,
            toy_count=row.toy_count,
            active_flag=active_flag,
            flagged_factory_count=row.flagged_factory_count,
        )


class SupplierFactory(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    address_line: str | None
    city: str | None
    country: str
    part_count: int
    # Toys using a part made at this factory: what a flag on it would affect.
    toy_count: int
    active_flag: FlagOut | None


class SupplierDetail(SupplierItem):
    factories: list[SupplierFactory]


# --- Queries ----------------------------------------------------------------


def _count(*columns: Any) -> Select[Any]:
    return select(func.count(*columns))


def _flagged_part_count() -> ScalarSelect[int]:
    """Per toy: BOM parts with at least one hit source."""
    hits = source_hits().subquery()
    return (
        _count()
        .select_from(BomLine)
        .where(BomLine.toy_id == Toy.id, BomLine.part_id.in_(select(hits.c.part_id)))
        .scalar_subquery()
    )


def toy_select() -> Select[Any]:
    """Toys with everything `ToyItem.from_row` needs, in one statement."""
    part_count = _count().select_from(BomLine).where(BomLine.toy_id == Toy.id).scalar_subquery()
    return select(
        Toy,
        part_count.label("part_count"),
        _flagged_part_count().label("flagged_part_count"),
    )


def _hit_source_count() -> ScalarSelect[int]:
    """Per part: sources hit by at least one active flag."""
    hits = source_hits().subquery()
    return _count(hits.c.source_id.distinct()).where(hits.c.part_id == Part.id).scalar_subquery()


def part_select() -> Select[Any]:
    """Parts with everything `PartItem.from_row` needs, in one statement."""
    source_count = (
        _count().select_from(PartSource).where(PartSource.part_id == Part.id).scalar_subquery()
    )
    toy_count = _count().select_from(BomLine).where(BomLine.part_id == Part.id).scalar_subquery()
    return select(
        Part,
        source_count.label("source_count"),
        toy_count.label("toy_count"),
        _hit_source_count().label("hit_source_count"),
    )


def _flagged_factory_count() -> ScalarSelect[int]:
    """Per supplier: factories with an active flag of their own."""
    return (
        _count()
        .select_from(Flag)
        .join(Factory, Factory.id == Flag.factory_id)
        .where(Factory.supplier_id == Supplier.id, Flag.cleared_at.is_(None))
        .scalar_subquery()
    )


def _toys_using(where: ColumnElement[bool]) -> ScalarSelect[int]:
    """Distinct toys with a part that has a source matching `where`."""
    return (
        _count(BomLine.toy_id.distinct())
        .select_from(BomLine)
        .join(PartSource, PartSource.part_id == BomLine.part_id)
        .join(Factory, Factory.id == PartSource.factory_id)
        .where(where)
        .scalar_subquery()
    )


def supplier_select() -> Select[Any]:
    """Suppliers with everything `SupplierItem.from_row` needs except the flag."""
    mine = Factory.supplier_id == Supplier.id
    factory_count = _count().select_from(Factory).where(mine).scalar_subquery()
    part_count = (
        _count(PartSource.part_id.distinct())
        .select_from(PartSource)
        .join(Factory, Factory.id == PartSource.factory_id)
        .where(mine)
        .scalar_subquery()
    )
    return select(
        Supplier,
        factory_count.label("factory_count"),
        part_count.label("part_count"),
        _toys_using(mine).label("toy_count"),
        _flagged_factory_count().label("flagged_factory_count"),
    )


async def _active_flags(session: AsyncSession, *where: ColumnElement[bool]) -> list[FlagOut]:
    rows = await session.execute(flag_select().where(Flag.cleared_at.is_(None), *where))
    return [FlagOut.from_row(row) for row in rows]


async def _sources(
    session: AsyncSession, part_ids: Select[Any]
) -> dict[uuid.UUID, list[SourceOut]]:
    """Every source of the parts in `part_ids`, by part, ordered by factory code,
    each with the active flags that hit it. Two statements however many parts."""
    hits = source_hits().subquery()
    flag_rows = await session.execute(
        select(hits.c.source_id, Flag.id, Flag.factory_id, Flag.reason, Flag.flagged_at)
        .select_from(hits)
        .join(Flag, Flag.id == hits.c.flag_id)
        .where(hits.c.part_id.in_(part_ids))
        .order_by(Flag.flagged_at, Flag.id)
    )
    flags: dict[uuid.UUID, list[SourceFlag]] = defaultdict(list)
    for row in flag_rows:
        flags[row.source_id].append(
            SourceFlag(
                id=row.id,
                target="supplier" if row.factory_id is None else "factory",
                reason=row.reason,
                flagged_at=row.flagged_at,
            )
        )

    source_rows = await session.execute(
        select(
            PartSource.id,
            PartSource.part_id,
            PartSource.unit_cost_usd,
            Factory.id.label("factory_id"),
            Factory.code.label("factory_code"),
            Factory.name.label("factory_name"),
            Factory.city,
            Factory.country,
            Supplier.id.label("supplier_id"),
            Supplier.code.label("supplier_code"),
            Supplier.name.label("supplier_name"),
        )
        .select_from(PartSource)
        .join(Factory, Factory.id == PartSource.factory_id)
        .join(Supplier, Supplier.id == Factory.supplier_id)
        .where(PartSource.part_id.in_(part_ids))
        .order_by(Factory.code)
    )
    sources: dict[uuid.UUID, list[SourceOut]] = defaultdict(list)
    for row in source_rows:
        sources[row.part_id].append(
            SourceOut(
                id=row.id,
                unit_cost_usd=row.unit_cost_usd,
                factory=SourceFactory(
                    id=row.factory_id,
                    code=row.factory_code,
                    name=row.factory_name,
                    city=row.city,
                    country=row.country,
                ),
                supplier=TargetRef(
                    id=row.supplier_id, code=row.supplier_code, name=row.supplier_name
                ),
                flags=flags[row.id],
            )
        )
    return sources


# --- Toys -------------------------------------------------------------------


@router.get("/toys", responses=INVALID)
async def list_toys(
    ctx: Context,
    params: ListQuery,
    affected: Annotated[
        bool | None,
        Query(description="Only affected toys (true) or only unaffected ones (false)."),
    ] = None,
) -> Page[ToyItem]:
    """The finisher's toys, by code."""
    stmt = search(toy_select(), params.q, Toy.code, Toy.name)
    if affected is not None:
        count = _flagged_part_count()
        stmt = stmt.where(count > 0 if affected else count == 0)
    rows, total = await fetch_page(ctx.session, stmt, params, Toy.code)
    return params.page([ToyItem.from_row(row) for row in rows], total)


@router.get("/toys/{toy_id}", responses=DETAIL_RESPONSES)
async def get_toy(toy_id: uuid.UUID, ctx: Context) -> ToyDetail:
    """A toy with its whole bill of materials and every source of every part."""
    row = (await ctx.session.execute(toy_select().where(Toy.id == toy_id))).one_or_none()
    if row is None:
        raise not_found("Toy")
    lines = await ctx.session.execute(
        select(BomLine.quantity, Part.id, Part.code, Part.name)
        .select_from(BomLine)
        .join(Part, Part.id == BomLine.part_id)
        .where(BomLine.toy_id == toy_id)
        .order_by(Part.code)
    )
    sources = await _sources(ctx.session, select(BomLine.part_id).where(BomLine.toy_id == toy_id))
    bom = []
    for line in lines:
        part_sources = sources[line.id]
        hit = [bool(source.flags) for source in part_sources]
        bom.append(
            BomLineOut(
                part=TargetRef(id=line.id, code=line.code, name=line.name),
                quantity=line.quantity,
                affected=any(hit),
                has_clean_alternate=any(hit) and not all(hit),
                sources=part_sources,
            )
        )
    return ToyDetail(**ToyItem.from_row(row).model_dump(), bom=bom)


# --- Parts ------------------------------------------------------------------


@router.get("/parts", responses=INVALID)
async def list_parts(
    ctx: Context,
    params: ListQuery,
    flagged: Annotated[
        bool | None,
        Query(description="Only parts with a hit source (true) or only parts with none (false)."),
    ] = None,
) -> Page[PartItem]:
    """The parts the finisher's toys use, by code."""
    stmt = search(part_select(), params.q, Part.code, Part.name)
    if flagged is not None:
        count = _hit_source_count()
        stmt = stmt.where(count > 0 if flagged else count == 0)
    rows, total = await fetch_page(ctx.session, stmt, params, Part.code)
    return params.page([PartItem.from_row(row) for row in rows], total)


@router.get("/parts/{part_id}", responses=DETAIL_RESPONSES)
async def get_part(part_id: uuid.UUID, ctx: Context) -> PartDetail:
    """A part with its sources and the toys that use it."""
    row = (await ctx.session.execute(part_select().where(Part.id == part_id))).one_or_none()
    if row is None:
        raise not_found("Part")
    sources = await _sources(ctx.session, select(Part.id).where(Part.id == part_id))
    toys = await ctx.session.execute(
        select(BomLine.quantity, Toy.id, Toy.code, Toy.name)
        .select_from(BomLine)
        .join(Toy, Toy.id == BomLine.toy_id)
        .where(BomLine.part_id == part_id)
        .order_by(Toy.code)
    )
    return PartDetail(
        **PartItem.from_row(row).model_dump(),
        sources=sources[part_id],
        toys=[
            PartToy(toy=TargetRef(id=t.id, code=t.code, name=t.name), quantity=t.quantity)
            for t in toys
        ],
    )


# --- Suppliers --------------------------------------------------------------


@router.get("/suppliers", responses=INVALID)
async def list_suppliers(
    ctx: Context,
    params: ListQuery,
    flagged: Annotated[
        bool | None,
        Query(
            description="Only suppliers with an active flag on them or on any of their "
            "factories (true), or only those with neither (false)."
        ),
    ] = None,
) -> Page[SupplierItem]:
    """The suppliers behind the finisher's parts, by code."""
    stmt = search(supplier_select(), params.q, Supplier.code, Supplier.name)
    if flagged is not None:
        is_flagged = or_(
            exists().where(and_(Flag.supplier_id == Supplier.id, Flag.cleared_at.is_(None))),
            _flagged_factory_count() > 0,
        )
        stmt = stmt.where(is_flagged if flagged else ~is_flagged)
    rows, total = await fetch_page(ctx.session, stmt, params, Supplier.code)
    flags = await _active_flags(ctx.session, Flag.supplier_id.in_([r.Supplier.id for r in rows]))
    by_supplier = {flag.supplier.id: flag for flag in flags}
    return params.page(
        [SupplierItem.from_row(row, by_supplier.get(row.Supplier.id)) for row in rows], total
    )


@router.get("/suppliers/{supplier_id}", responses=DETAIL_RESPONSES)
async def get_supplier(supplier_id: uuid.UUID, ctx: Context) -> SupplierDetail:
    """A supplier with its factories."""
    row = (
        await ctx.session.execute(supplier_select().where(Supplier.id == supplier_id))
    ).one_or_none()
    if row is None:
        raise not_found("Supplier")

    here = PartSource.factory_id == Factory.id
    part_count = _count().select_from(PartSource).where(here).scalar_subquery()
    toy_count = (
        _count(BomLine.toy_id.distinct())
        .select_from(BomLine)
        .join(PartSource, PartSource.part_id == BomLine.part_id)
        .where(here)
        .scalar_subquery()
    )
    factories = await ctx.session.execute(
        select(Factory, part_count.label("part_count"), toy_count.label("toy_count"))
        .where(Factory.supplier_id == supplier_id)
        .order_by(Factory.code)
    )
    # The supplier's own flag and those on its factories, in one statement.
    flags = await _active_flags(
        ctx.session,
        or_(
            Flag.supplier_id == supplier_id,
            Flag.factory_id.in_(select(Factory.id).where(Factory.supplier_id == supplier_id)),
        ),
    )
    own = next((flag for flag in flags if flag.factory is None), None)
    by_factory = {flag.factory.id: flag for flag in flags if flag.factory is not None}
    return SupplierDetail(
        **SupplierItem.from_row(row, own).model_dump(),
        factories=[
            SupplierFactory(
                id=f.Factory.id,
                code=f.Factory.code,
                name=f.Factory.name,
                address_line=f.Factory.address_line,
                city=f.Factory.city,
                country=f.Factory.country,
                part_count=f.part_count,
                toy_count=f.toy_count,
                active_flag=by_factory.get(f.Factory.id),
            )
            for f in factories
        ],
    )
