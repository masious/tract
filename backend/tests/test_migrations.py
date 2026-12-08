"""The migrations build the schema from nothing and take it down again."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import Base
from app.models import TENANT_TABLES


def test_downgrade_to_base_leaves_a_clean_database(migrated_database: list[str]) -> None:
    # The harness ran head -> base -> head. At base only Alembic's own table was left.
    assert migrated_database == ["alembic_version"]


async def test_upgrade_after_downgrade_recreates_every_table(owner_conn: AsyncConnection) -> None:
    tables = set(
        (
            await owner_conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        ).scalars()
    )
    version = (await owner_conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()

    assert tables == {"alembic_version", "finishers", "users", *TENANT_TABLES}
    assert version == "0002"


async def test_models_and_migrations_describe_the_same_schema(
    owner_conn: AsyncConnection,
) -> None:
    """Autogenerate finds nothing to add: tables, columns, keys and indexes agree."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    def diff(sync_conn) -> list:
        return compare_metadata(MigrationContext.configure(sync_conn), Base.metadata)

    assert await owner_conn.run_sync(diff) == []
