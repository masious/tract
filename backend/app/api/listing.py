"""Shared machinery for list endpoints (docs/spec.md, "API Contract", Lists).

A list endpoint takes `ListParams`, builds a SELECT, narrows it with `search`
and its own filters, and hands it to `fetch_page`:

    @router.get("/toys")
    async def list_toys(ctx: Context, params: ListQuery) -> Page[ToyItem]:
        stmt = search(select(Toy), params.q, Toy.code, Toy.name)
        rows, total = await fetch_page(ctx.session, stmt, params, Toy.code)
        return params.page([ToyItem.model_validate(r.Toy) for r in rows], total)
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Row, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


class Page[T](BaseModel):
    items: list[T]
    # Size of the whole filtered result, not of this page.
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class ListParams:
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Page size.")] = DEFAULT_LIMIT
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0
    q: Annotated[
        str | None,
        Query(max_length=100, description="Case-insensitive substring of code or name."),
    ] = None

    def page[T](self, items: list[T], total: int) -> Page[T]:
        return Page[T](items=items, total=total, limit=self.limit, offset=self.offset)


ListQuery = Annotated[ListParams, Depends()]


def search[S: Select[Any]](stmt: S, q: str | None, *columns: ColumnElement[str]) -> S:
    """Keep rows where any of `columns` contains `q`, ignoring case.

    `q` is matched literally: `%` and `_` are not wildcards. A blank `q` filters nothing.
    """
    term = (q or "").strip()
    if not term:
        return stmt
    return stmt.where(or_(*(column.icontains(term, autoescape=True) for column in columns)))


async def fetch_page(
    session: AsyncSession,
    stmt: Select[Any],
    params: ListParams,
    *order_by: ColumnElement[Any],
) -> tuple[Sequence[Row[Any]], int]:
    """Run an already filtered `stmt` for one page. Returns the page's rows and
    the total number of rows `stmt` matches.

    Pass `order_by` (by default `code`) and make it unique per row, or pages can
    overlap.
    """
    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = await session.execute(stmt.order_by(*order_by).limit(params.limit).offset(params.offset))
    return rows.all(), total or 0
