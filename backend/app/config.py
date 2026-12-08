"""Settings, loaded from environment variables only."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings
from sqlalchemy import URL


class Settings(BaseSettings):
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "fairtoy"

    # The API connects as this role. It is not the table owner, not superuser
    # and has no BYPASSRLS, so Row-Level Security always applies to it.
    app_db_user: str = "fairtoy_app"
    app_db_password: str = "fairtoy_app"

    # Migrations and the seed connect as this role. The API never does.
    owner_db_user: str = "fairtoy_owner"
    owner_db_password: str = "fairtoy_owner"

    # Signs and verifies access tokens (HS256). The default is for local
    # development only: anyone who knows it can sign in as any user, so every
    # shared or deployed environment must set JWT_SECRET.
    jwt_secret: str = "dev-only-secret-change-me-outside-local-dev"

    # Directory holding the six source CSVs read by the seed command.
    seed_data_dir: Path = Path(__file__).resolve().parents[2] / "toy_data"

    def _url(self, user: str, password: str) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=user,
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    @property
    def app_database_url(self) -> URL:
        return self._url(self.app_db_user, self.app_db_password)

    @property
    def owner_database_url(self) -> URL:
        return self._url(self.owner_db_user, self.owner_db_password)


@lru_cache
def get_settings() -> Settings:
    return Settings()
