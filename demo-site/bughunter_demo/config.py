"""Settings, from environment variables."""

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from bughunter_demo.bugs import parse_bug_selection


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    demo_bugs: str = Field(
        default="all", description="'all', 'none' or a comma-separated list of bug IDs"
    )
    demo_slow_scale: float = Field(
        default=1.0, ge=0, le=10, description="Multiplier for planted delays"
    )

    # The one test account (/login). Without a password nobody can sign in, so a password is
    # never part of the code: set DEMO_PASSWORD to try logged-in testing (ADR 0017).
    demo_username: str = Field(default="shopper@example.com", min_length=1)
    demo_password: SecretStr | None = None

    @field_validator("demo_bugs")
    @classmethod
    def _known_ids(cls, value: str) -> str:
        parse_bug_selection(value)  # raises on unknown IDs, so a typo fails at start-up
        return value

    @property
    def enabled_bugs(self) -> frozenset[str]:
        return parse_bug_selection(self.demo_bugs)
