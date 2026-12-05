"""Settings, from environment variables."""

from pydantic import Field, field_validator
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

    @field_validator("demo_bugs")
    @classmethod
    def _known_ids(cls, value: str) -> str:
        parse_bug_selection(value)  # raises on unknown IDs, so a typo fails at start-up
        return value

    @property
    def enabled_bugs(self) -> frozenset[str]:
        return parse_bug_selection(self.demo_bugs)
