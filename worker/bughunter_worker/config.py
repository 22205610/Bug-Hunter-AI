"""Worker settings, loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"
    max_jobs: int = 2
    job_timeout_seconds: int = 600
