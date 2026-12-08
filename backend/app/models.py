"""The nine tables of the data model (docs/spec.md, "Data Model").

Tenant tables carry `finisher_id` and `UNIQUE (finisher_id, id)`. Children
reference them with a composite foreign key that includes `finisher_id`, so a
row cannot point at another finisher's row whatever the application does.

Row-Level Security and the grants for the app role are not expressible here.
They live in the migration (alembic/versions/0002_schema_and_rls.py).
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# Tables under Row-Level Security, parents before children.
TENANT_TABLES = (
    "suppliers",
    "factories",
    "parts",
    "part_sources",
    "toys",
    "bom_lines",
    "flags",
)

Money = Numeric(14, 2)


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=func.gen_random_uuid())


def _finisher_id() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("finishers.id"))


def _tenant_fk(column: str, target: str) -> ForeignKeyConstraint:
    """Composite foreign key that pins the referenced row to the same finisher."""
    return ForeignKeyConstraint(["finisher_id", column], [f"{target}.finisher_id", f"{target}.id"])


class Finisher(Base):
    __tablename__ = "finishers"
    __table_args__ = (UniqueConstraint("code"),)

    id: Mapped[uuid.UUID] = _id()
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    hq_country: Mapped[str] = mapped_column(Text)


class User(Base):
    __tablename__ = "users"
    # Lets `flags` reference a user together with its finisher.
    __table_args__ = (UniqueConstraint("finisher_id", "id"),)

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    display_name: Mapped[str] = mapped_column(Text)


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        UniqueConstraint("finisher_id", "code"),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    hq_country: Mapped[str] = mapped_column(Text)


class Factory(Base):
    __tablename__ = "factories"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        UniqueConstraint("finisher_id", "code"),
        _tenant_fk("supplier_id", "suppliers"),
        Index(None, "supplier_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    supplier_id: Mapped[uuid.UUID]
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    address_line: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str] = mapped_column(Text)


class Part(Base):
    __tablename__ = "parts"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        UniqueConstraint("finisher_id", "code"),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)


class PartSource(Base):
    """One place a part is made. The supplier is reached through the factory."""

    __tablename__ = "part_sources"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        UniqueConstraint("part_id", "factory_id"),
        _tenant_fk("part_id", "parts"),
        _tenant_fk("factory_id", "factories"),
        Index(None, "factory_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    part_id: Mapped[uuid.UUID]
    factory_id: Mapped[uuid.UUID]
    unit_cost_usd: Mapped[Decimal] = mapped_column(Money)


class Toy(Base):
    __tablename__ = "toys"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        UniqueConstraint("finisher_id", "code"),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    retail_price_usd: Mapped[Decimal] = mapped_column(Money)
    units_per_year: Mapped[int] = mapped_column(Integer)


class BomLine(Base):
    __tablename__ = "bom_lines"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        UniqueConstraint("toy_id", "part_id"),
        _tenant_fk("toy_id", "toys"),
        _tenant_fk("part_id", "parts"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index(None, "part_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    toy_id: Mapped[uuid.UUID]
    part_id: Mapped[uuid.UUID]
    quantity: Mapped[int] = mapped_column(Integer)


class Flag(Base):
    """A child-labor flag on a supplier or on one factory.

    Active while `cleared_at IS NULL`. Rows are only ever updated to clear
    them, and never deleted. The two partial unique indexes allow at most one
    active flag per target.
    """

    __tablename__ = "flags"
    __table_args__ = (
        UniqueConstraint("finisher_id", "id"),
        # MATCH SIMPLE: a NULL target column switches that foreign key off.
        _tenant_fk("supplier_id", "suppliers"),
        _tenant_fk("factory_id", "factories"),
        _tenant_fk("flagged_by", "users"),
        _tenant_fk("cleared_by", "users"),
        CheckConstraint("num_nonnulls(supplier_id, factory_id) = 1", name="one_target"),
        CheckConstraint(r"reason ~ '\S'", name="reason_not_blank"),
        CheckConstraint(
            "num_nulls(cleared_reason, cleared_by, cleared_at) IN (0, 3)",
            name="cleared_all_or_none",
        ),
        CheckConstraint(
            r"cleared_reason ~ '\S'",
            name="cleared_reason_not_blank",
        ),
        Index(
            "uq_flags_active_supplier",
            "supplier_id",
            unique=True,
            postgresql_where=text("cleared_at IS NULL"),
        ),
        Index(
            "uq_flags_active_factory",
            "factory_id",
            unique=True,
            postgresql_where=text("cleared_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    finisher_id: Mapped[uuid.UUID] = _finisher_id()
    supplier_id: Mapped[uuid.UUID | None]
    factory_id: Mapped[uuid.UUID | None]
    reason: Mapped[str] = mapped_column(Text)
    flagged_by: Mapped[uuid.UUID]
    flagged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cleared_reason: Mapped[str | None] = mapped_column(Text)
    cleared_by: Mapped[uuid.UUID | None]
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
