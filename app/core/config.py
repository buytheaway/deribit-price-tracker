from typing import Literal

from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://tracker:local-development@127.0.0.1:5432/prices"
    redis_url: str = "redis://127.0.0.1:6379/0"
    deribit_base_url: HttpUrl = HttpUrl("https://www.deribit.com/api/v2")
    deribit_timeout_seconds: float = Field(default=10, gt=0, le=20)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=10)
    db_statement_timeout_ms: int = Field(default=5000, ge=100, le=10000)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if make_url(value).drivername != "postgresql+psycopg":
            raise ValueError("DATABASE_URL must use postgresql+psycopg")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        if make_url(value).drivername not in {"redis", "rediss"}:
            raise ValueError("REDIS_URL must use redis or rediss")
        return value
