"""All nine tables, their constraints, Row-Level Security and app-role grants.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import SchemaItem

from app.config import get_settings

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Parents before children. Dropped in reverse.
TENANT_TABLES = (
    "suppliers",
    "factories",
    "parts",
    "part_sources",
    "toys",
    "bom_lines",
    "flags",
)
ALL_TABLES = ("finishers", "users", *TENANT_TABLES)

# The setting is absent on a fresh connection (NULL) and an empty string on a
# pooled connection that has used it before. Both must match no row, so the
# empty string is turned into NULL before the cast instead of raising.
TENANT_PREDICATE = "finisher_id = NULLIF(current_setting('app.finisher_id', true), '')::uuid"

MONEY = sa.Numeric(14, 2)


def _id() -> sa.Column:
    return sa.Column(
        "id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()")
    )


def _uuid(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, postgresql.UUID(as_uuid=True), nullable=nullable)


def _text(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Text(), nullable=nullable)


def _base(table: str) -> list[SchemaItem]:
    """Columns and constraints shared by every table that belongs to a finisher."""
    return [
        _id(),
        _uuid("finisher_id"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        sa.ForeignKeyConstraint(
            ["finisher_id"], ["finishers.id"], name=op.f(f"fk_{table}_finisher_id_finishers")
        ),
        sa.UniqueConstraint("finisher_id", "id", name=op.f(f"uq_{table}_finisher_id_id")),
    ]


def _code_unique(table: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint("finisher_id", "code", name=op.f(f"uq_{table}_finisher_id_code"))


def _tenant_fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    """Composite foreign key: the referenced row must belong to the same finisher."""
    return sa.ForeignKeyConstraint(
        ["finisher_id", column],
        [f"{target}.finisher_id", f"{target}.id"],
        name=op.f(f"fk_{table}_finisher_id_{column}_{target}"),
    )


def _check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    op.create_table(
        "finishers",
        _id(),
        _text("code"),
        _text("name"),
        _text("hq_country"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finishers")),
        sa.UniqueConstraint("code", name=op.f("uq_finishers_code")),
    )
    op.create_table("users", *_base("users"), _text("display_name"))

    op.create_table(
        "suppliers",
        *_base("suppliers"),
        _text("code"),
        _text("name"),
        _text("hq_country"),
        _code_unique("suppliers"),
    )
    op.create_table(
        "factories",
        *_base("factories"),
        _uuid("supplier_id"),
        _text("code"),
        _text("name"),
        _text("address_line", nullable=True),
        _text("city", nullable=True),
        _text("country"),
        _code_unique("factories"),
        _tenant_fk("factories", "supplier_id", "suppliers"),
    )
    op.create_index(op.f("ix_factories_supplier_id"), "factories", ["supplier_id"])

    op.create_table(
        "parts",
        *_base("parts"),
        _text("code"),
        _text("name"),
        _code_unique("parts"),
    )
    op.create_table(
        "part_sources",
        *_base("part_sources"),
        _uuid("part_id"),
        _uuid("factory_id"),
        sa.Column("unit_cost_usd", MONEY, nullable=False),
        sa.UniqueConstraint(
            "part_id", "factory_id", name=op.f("uq_part_sources_part_id_factory_id")
        ),
        _tenant_fk("part_sources", "part_id", "parts"),
        _tenant_fk("part_sources", "factory_id", "factories"),
    )
    op.create_index(op.f("ix_part_sources_factory_id"), "part_sources", ["factory_id"])

    op.create_table(
        "toys",
        *_base("toys"),
        _text("code"),
        _text("name"),
        sa.Column("retail_price_usd", MONEY, nullable=False),
        sa.Column("units_per_year", sa.Integer(), nullable=False),
        _code_unique("toys"),
    )
    op.create_table(
        "bom_lines",
        *_base("bom_lines"),
        _uuid("toy_id"),
        _uuid("part_id"),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.UniqueConstraint("toy_id", "part_id", name=op.f("uq_bom_lines_toy_id_part_id")),
        _tenant_fk("bom_lines", "toy_id", "toys"),
        _tenant_fk("bom_lines", "part_id", "parts"),
        _check("bom_lines", "quantity_positive", "quantity > 0"),
    )
    op.create_index(op.f("ix_bom_lines_part_id"), "bom_lines", ["part_id"])

    op.create_table(
        "flags",
        *_base("flags"),
        _uuid("supplier_id", nullable=True),
        _uuid("factory_id", nullable=True),
        _text("reason"),
        _uuid("flagged_by"),
        sa.Column(
            "flagged_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _text("cleared_reason", nullable=True),
        _uuid("cleared_by", nullable=True),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        # MATCH SIMPLE: a NULL target column switches that foreign key off.
        _tenant_fk("flags", "supplier_id", "suppliers"),
        _tenant_fk("flags", "factory_id", "factories"),
        _tenant_fk("flags", "flagged_by", "users"),
        _tenant_fk("flags", "cleared_by", "users"),
        _check("flags", "one_target", "num_nonnulls(supplier_id, factory_id) = 1"),
        _check("flags", "reason_not_blank", r"reason ~ '\S'"),
        _check(
            "flags",
            "cleared_all_or_none",
            "num_nulls(cleared_reason, cleared_by, cleared_at) IN (0, 3)",
        ),
        _check(
            "flags",
            "cleared_reason_not_blank",
            r"cleared_reason ~ '\S'",
        ),
    )
    # At most one active flag per target. This is what makes flagging
    # idempotent under concurrent requests.
    for column, name in (
        ("supplier_id", "uq_flags_active_supplier"),
        ("factory_id", "uq_flags_active_factory"),
    ):
        op.create_index(
            name,
            "flags",
            [column],
            unique=True,
            postgresql_where=sa.text("cleared_at IS NULL"),
        )

    # Row-Level Security. FORCE makes it apply to the table owner too, so the
    # seed (owner role) must also set app.finisher_id.
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} FOR ALL "
            f"USING ({TENANT_PREDICATE}) WITH CHECK ({TENANT_PREDICATE})"
        )

    # Grants for the API role: read everything, write flags only. A flag can be
    # inserted, and afterwards only its cleared_* columns can change. No DELETE.
    role = op.get_bind().dialect.identifier_preparer.quote_identifier(get_settings().app_db_user)
    op.execute(f"GRANT SELECT ON {', '.join(ALL_TABLES)} TO {role}")
    op.execute(f"GRANT INSERT ON flags TO {role}")
    op.execute(f"GRANT UPDATE (cleared_reason, cleared_by, cleared_at) ON flags TO {role}")


def downgrade() -> None:
    # Dropping a table drops its policy, indexes and grants with it.
    for table in reversed(ALL_TABLES):
        op.drop_table(table)
