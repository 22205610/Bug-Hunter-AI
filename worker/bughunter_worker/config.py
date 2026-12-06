"""Worker settings, loaded from environment variables. The LLM settings (LLM_PROVIDER,
GEMINI_API_KEY, ...) are read by the agent's own ``LLMSettings.from_env``."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql+asyncpg://bughunter:change-me@localhost:5432/bughunter"
    screenshot_dir: Path = Path("/data/screenshots")
    log_format: str = Field(default="json", pattern="^(json|text)$")
    log_level: str = "INFO"

    # Decrypts a project's saved site login (FR-5, ADR 0017): the backend's CREDENTIALS_KEY.
    # Optional: without it, runs of projects without a saved login still work; a run whose
    # project has one fails with a clear message instead of testing logged out.
    credentials_key: SecretStr | None = None

    # Concurrency: runs at once per worker (NFR-4: at least 2).
    max_jobs: int = Field(default=2, ge=1)

    # Cancellation (FR-9: the agent stops within 10 s). The loop stops by itself between
    # steps; if a step is still busy after the grace period, the run task is cancelled.
    cancel_poll_s: float = Field(default=1.0, gt=0)
    cancel_grace_s: float = Field(default=5.0, ge=0)

    # The agent checks its time limit between steps; one slow step could overrun it, so
    # the job stops the run this long after the limit (it then ends as timed_out).
    overrun_grace_s: float = Field(default=60.0, ge=0)

    # Orphaned runs (NFR-6: marked failed within 60 s of a worker dying).
    heartbeat_interval_s: float = Field(default=10.0, gt=0)
    heartbeat_ttl_s: int = Field(default=30, gt=0)
    queued_lost_after_s: int = Field(default=300, gt=0)

    @property
    def job_timeout_s(self) -> int:
        """ARQ's hard limit: longer than the longest allowed run (15 min) plus grace."""
        return int(900 + self.overrun_grace_s + 120)
