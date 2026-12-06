"""Application settings, loaded from environment variables (and an optional .env file)."""

from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# The documented development default; production refuses it.
DEV_SECRET = "dev-only-insecure-secret-do-not-use-in-production"  # noqa: S105
MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Bug Hunter API"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://bughunter:change-me@localhost:5432/bughunter"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # --- Sessions (ADR 0003) ---
    secret_key: SecretStr = SecretStr(DEV_SECRET)
    access_token_ttl_s: int = Field(default=15 * 60, gt=0)
    refresh_token_ttl_s: int = Field(default=7 * 24 * 3600, gt=0)
    # A second refresh with the token just replaced (two tabs refreshing together) gets a
    # 401 instead of ending the session, if it arrives within this many seconds.
    refresh_grace_s: int = Field(default=30, ge=0)

    # --- Login rate limit (US-2: 10 failed logins within a minute -> HTTP 429) ---
    login_max_failures: int = Field(default=10, gt=0)
    login_window_s: int = Field(default=60, gt=0)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Accept a comma-separated string, e.g. ``CORS_ORIGINS=http://a,http://b``."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _strong_secret(self) -> Self:
        """HS256 needs a key of at least 32 bytes (RFC 7518 3.2); production also refuses the
        public development default."""
        secret = self.secret_key.get_secret_value()
        hint = "generate one with: python -c 'import secrets; print(secrets.token_urlsafe(48))'"
        if len(secret) < MIN_SECRET_LENGTH:
            raise ValueError(f"SECRET_KEY must be at least {MIN_SECRET_LENGTH} characters; {hint}")
        if self.environment == "production" and secret == DEV_SECRET:
            raise ValueError(f"SECRET_KEY must be a random value in production; {hint}")
        return self

    @property
    def cookie_secure(self) -> bool:
        """Cookies are ``Secure`` everywhere except plain-HTTP local development (ADR 0003)."""
        return self.environment != "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()
