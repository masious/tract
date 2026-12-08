"""Database engine for the API, and the declarative base for models.

The only engine in the application connects as the app role. The owner role is
used by Alembic (alembic/env.py) and by the seed command (app/seed.py).
"""

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

# Every constraint gets a predictable name, so migrations can drop it and
# tests and error handlers can tell which one fired.
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


engine: AsyncEngine = create_async_engine(get_settings().app_database_url, pool_pre_ping=True)
