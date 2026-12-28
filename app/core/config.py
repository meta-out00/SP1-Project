from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Gateway SP1"
    database_url: str
    jwt_secret: str = Field(min_length=16)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=60, gt=0)
    fernet_key: str
    default_rpm_limit: int = Field(default=60, gt=0)
    admin_username: str
    admin_password: str = Field(min_length=8)


@lru_cache
def get_settings() -> Settings:
    return Settings()
