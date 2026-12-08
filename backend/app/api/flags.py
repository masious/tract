"""Flag and unflag a supplier or a factory, and the flag history
(docs/spec.md, "Write" and the Flag shape; D2 to D6).

Nothing here says what a flag affects: that is the trace, built on top of
these rows by the catalog and affected-toys endpoints.

`flag_select` and `FlagOut.from_row` are the one way a Flag is read and
shaped. Other endpoints that return a Flag (a supplier's `active_flag`, a
trace path's `flags`) should use them too.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, StringConstraints
from sqlalchemy import ColumnElement, Row, Select, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.auth import UserOut
from app.api.deps import Context
from app.api.errors import INVALID, NOT_FOUND, UNAUTHENTICATED, not_found
from app.api.listing import ListQuery, Page, fetch_page
from app.models import Factory, Flag, Supplier, User

router = APIRouter(tags=["flags"], responses=UNAUTHENTICATED)

REASON_MAX_LENGTH = 1000

# A flag request that loses a race re-reads the winner's flag. If that flag was
# cleared in between, it tries again; more than a couple of rounds would need a
# flag and an unflag to land between two statements every time.
FLAG_ATTEMPTS = 5


class TargetRef(BaseModel):
    """A supplier or factory, as named inside a Flag."""

    id: uuid.UUID
    code: str
    name: str


class FlagOut(BaseModel):
    """The Flag shape of docs/spec.md."""

    id: uuid.UUID
    target: Literal["supplier", "factory"]
    # The flagged supplier, or the supplier that owns the flagged factory.
    supplier: TargetRef
    # Set only when the target is a factory.
    factory: TargetRef | None
    reason: str
    flagged_by: UserOut
    flagged_at: datetime
    cleared_reason: str | None
    cleared_by: UserOut | None
    cleared_at: datetime | None
    active: bool

    @classmethod
    def from_row(cls, row: Row[Any]) -> "FlagOut":
        """Build from a row of `flag_select()`."""
        flag: Flag = row.Flag
        return cls(
            id=flag.id,
            target="supplier" if flag.factory_id is None else "factory",
            supplier=TargetRef(id=row.supplier_id, code=row.supplier_code, name=row.supplier_name),
            factory=None
            if flag.factory_id is None
            else TargetRef(id=flag.factory_id, code=row.factory_code, name=row.factory_name),
            reason=flag.reason,
            flagged_by=UserOut(id=flag.flagged_by, display_name=row.flagged_by_name),
            flagged_at=flag.flagged_at,
            cleared_reason=flag.cleared_reason,
            cleared_by=None
            if flag.cleared_by is None
            else UserOut(id=flag.cleared_by, display_name=row.cleared_by_name),
            cleared_at=flag.cleared_at,
            active=flag.cleared_at is None,
        )


class ReasonBody(BaseModel):
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=REASON_MAX_LENGTH),
    ]


# The factory a factory flag is on, and the supplier behind either kind of flag.
_factory = aliased(Factory)
_supplier = aliased(Supplier)
_flagger = aliased(User)
_clearer = aliased(User)

NEWEST_FIRST = (Flag.flagged_at.desc(), Flag.id.desc())


def flag_select() -> Select[Any]:
    """Flags with everything `FlagOut.from_row` needs, in one statement."""
    return (
        select(
            Flag,
            _supplier.id.label("supplier_id"),
            _supplier.code.label("supplier_code"),
            _supplier.name.label("supplier_name"),
            _factory.code.label("factory_code"),
            _factory.name.label("factory_name"),
            _flagger.display_name.label("flagged_by_name"),
            _clearer.display_name.label("cleared_by_name"),
        )
        .outerjoin(_factory, _factory.id == Flag.factory_id)
        .join(_supplier, _supplier.id == func.coalesce(Flag.supplier_id, _factory.supplier_id))
        .join(_flagger, _flagger.id == Flag.flagged_by)
        .outerjoin(_clearer, _clearer.id == Flag.cleared_by)
    )


async def _flag_where(session: AsyncSession, *where: ColumnElement[bool]) -> FlagOut | None:
    row = (await session.execute(flag_select().where(*where))).one_or_none()
    return None if row is None else FlagOut.from_row(row)


async def _require(session: AsyncSession, model: type[Supplier | Factory], id: uuid.UUID) -> None:
    """404 unless the target exists. Row-Level Security hides another finisher's
    row, so that case takes this same path."""
    if await session.scalar(select(model.id).where(model.id == id)) is None:
        raise not_found(model.__name__)


async def _flag(
    ctx: Context,
    response: Response,
    model: type[Supplier | Factory],
    column: Any,
    target_id: uuid.UUID,
    reason: str,
) -> FlagOut:
    await _require(ctx.session, model, target_id)
    active = (column == target_id, Flag.cleared_at.is_(None))
    for _ in range(FLAG_ATTEMPTS):
        # No check-then-insert: the partial unique index on active flags decides.
        # When another request holds an uncommitted active flag on this target,
        # the insert waits for it, then either yields to it or goes ahead.
        new_id = await ctx.session.scalar(
            insert(Flag)
            .values(
                finisher_id=ctx.finisher.id,
                reason=reason,
                flagged_by=ctx.user.id,
                **{column.key: target_id},
            )
            .on_conflict_do_nothing(index_elements=[column], index_where=Flag.cleared_at.is_(None))
            .returning(Flag.id)
        )
        if new_id is not None:
            flag = await _flag_where(ctx.session, Flag.id == new_id)
            assert flag is not None
            return flag
        existing = await _flag_where(ctx.session, *active)
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return existing
    raise RuntimeError(f"Could not flag {model.__name__} {target_id}: lost every race")


async def _unflag(
    ctx: Context,
    model: type[Supplier | Factory],
    column: Any,
    target_id: uuid.UUID,
    reason: str,
) -> FlagOut | None:
    await _require(ctx.session, model, target_id)
    # Sets the three cleared_* columns and nothing else: the app role may not
    # update any other column. Of two concurrent requests, the second waits,
    # finds no active flag left, and clears nothing.
    cleared_id = await ctx.session.scalar(
        update(Flag)
        .where(column == target_id, Flag.cleared_at.is_(None))
        .values(cleared_reason=reason, cleared_by=ctx.user.id, cleared_at=func.now())
        .returning(Flag.id)
    )
    if cleared_id is None:
        return None
    return await _flag_where(ctx.session, Flag.id == cleared_id)


FLAG_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_200_OK: {
        "model": FlagOut,
        "description": "The target was already flagged: the existing active flag, unchanged.",
    },
    **NOT_FOUND,
    **INVALID,
}


@router.post(
    "/suppliers/{supplier_id}/flag",
    status_code=status.HTTP_201_CREATED,
    responses=FLAG_RESPONSES,
)
async def flag_supplier(
    supplier_id: uuid.UUID, body: ReasonBody, ctx: Context, response: Response
) -> FlagOut:
    """Flag a supplier. Every part source at any of its factories is hit."""
    return await _flag(ctx, response, Supplier, Flag.supplier_id, supplier_id, body.reason)


@router.post("/suppliers/{supplier_id}/unflag", responses=NOT_FOUND | INVALID)
async def unflag_supplier(supplier_id: uuid.UUID, body: ReasonBody, ctx: Context) -> FlagOut | None:
    """Clear the supplier's active flag. `null` if it has none. Flags on its
    factories stay as they are."""
    return await _unflag(ctx, Supplier, Flag.supplier_id, supplier_id, body.reason)


@router.post(
    "/factories/{factory_id}/flag",
    status_code=status.HTTP_201_CREATED,
    responses=FLAG_RESPONSES,
)
async def flag_factory(
    factory_id: uuid.UUID, body: ReasonBody, ctx: Context, response: Response
) -> FlagOut:
    """Flag one factory. Only part sources at that factory are hit."""
    return await _flag(ctx, response, Factory, Flag.factory_id, factory_id, body.reason)


@router.post("/factories/{factory_id}/unflag", responses=NOT_FOUND | INVALID)
async def unflag_factory(factory_id: uuid.UUID, body: ReasonBody, ctx: Context) -> FlagOut | None:
    """Clear the factory's active flag. `null` if it has none."""
    return await _unflag(ctx, Factory, Flag.factory_id, factory_id, body.reason)


@router.get("/flags", responses=INVALID)
async def list_flags(
    ctx: Context,
    params: ListQuery,
    active: Annotated[
        bool | None, Query(description="Only active flags (true) or only cleared ones (false).")
    ] = None,
    supplier_id: Annotated[
        uuid.UUID | None,
        Query(description="Flags on this supplier or on any of its factories."),
    ] = None,
    factory_id: Annotated[uuid.UUID | None, Query(description="Flags on this factory.")] = None,
) -> Page[FlagOut]:
    """Flag history, active and cleared, newest first. `q` searches the code and
    name of the flagged supplier or factory."""
    stmt = flag_select()
    if active is not None:
        stmt = stmt.where(Flag.cleared_at.is_(None) if active else Flag.cleared_at.is_not(None))
    if supplier_id is not None:
        stmt = stmt.where(_supplier.id == supplier_id)
    if factory_id is not None:
        stmt = stmt.where(Flag.factory_id == factory_id)
    term = (params.q or "").strip()
    if term:
        # The target itself: a factory flag is not found by its supplier's name.
        code = func.coalesce(_factory.code, _supplier.code)
        name = func.coalesce(_factory.name, _supplier.name)
        stmt = stmt.where(
            or_(code.icontains(term, autoescape=True), name.icontains(term, autoescape=True))
        )
    rows, total = await fetch_page(ctx.session, stmt, params, *NEWEST_FIRST)
    return params.page([FlagOut.from_row(row) for row in rows], total)
