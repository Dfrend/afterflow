from functools import lru_cache

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env."""

    app_name: str = "智能电商售后系统"
    app_env: str = "development"

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "after_sales"
    postgres_user: str = "after_sales"
    postgres_password: str
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")

    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    deepseek_reasoning_effort: Literal["low", "high", "max"] = "high"
    deepseek_timeout_seconds: float = Field(default=120, gt=0)

    afterflow_embedding_dimension: int = Field(default=1536, gt=0, le=2000)
    knowledge_embedding_provider: Literal["deterministic", "http"] = "deterministic"
    knowledge_embedding_base_url: str | None = None
    knowledge_embedding_api_key: SecretStr | None = None
    knowledge_embedding_model: str = "text-embedding-3-small"
    knowledge_embedding_timeout_seconds: float = Field(default=30, gt=0)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def sqlalchemy_database_url(self) -> str:
        """Build the SQLAlchemy URL from env vars unless DATABASE_URL is provided."""
        if self.database_url:
            return self.database_url

        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
