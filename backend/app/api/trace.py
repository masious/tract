"""Which part sources an active flag hits (docs/spec.md, "Trace", D3 and D8).

`source_hits` is the one place that rule is written. Everything that reports
what a flag affects (a toy's `affected`, a part's `flagged`, the trace paths of
`/affected-toys`, the summary) is built on it; do not restate the rule.
"""

from typing import Any

from sqlalchemy import Select, and_, or_, select

from app.models import Factory, Flag, PartSource


def source_hits() -> Select[Any]:
    """One row per (part source, active flag that hits it).

    A supplier flag hits every source at any of the supplier's factories; a
    factory flag hits the sources at that factory only. A source under both
    kinds of flag gives two rows, one per flag.

    Columns: `source_id`, `part_id`, `factory_id`, `supplier_id`, `flag_id`.
    Use it as a subquery:

        hits = source_hits().subquery()
        affected_parts = select(hits.c.part_id)
        flags_per_source = flag_select().join(hits, hits.c.flag_id == Flag.id)
    """
    return (
        select(
            PartSource.id.label("source_id"),
            PartSource.part_id,
            PartSource.factory_id,
            Factory.supplier_id,
            Flag.id.label("flag_id"),
        )
        .select_from(PartSource)
        .join(Factory, Factory.id == PartSource.factory_id)
        .join(
            Flag,
            and_(
                Flag.cleared_at.is_(None),
                or_(Flag.factory_id == Factory.id, Flag.supplier_id == Factory.supplier_id),
            ),
        )
    )
