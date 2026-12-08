"""Build the LLM provider chain from settings (environment, ``.env``, CLI flags) - ADR 0007.

The same names as ``.env.example``: LLM_PROVIDER, LLM_FALLBACK_PROVIDERS, GEMINI_API_KEY,
GEMINI_MODEL, GEMINI_RPM, OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_NUM_CTX. A Gemini entry
without a key is skipped with a note, so a fresh checkout still runs on a local Ollama."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from bughunter_agent.llm import gemini, ollama
from bughunter_agent.llm.base import LLMProvider
from bughunter_agent.llm.chain import ProviderChain

KNOWN = ("gemini", "ollama")
DOCKER_HOST = "host.docker.internal"


class ConfigError(ValueError):
    """The settings cannot produce a usable provider chain."""


def requests_per_minute(value: str) -> float:
    """``GEMINI_RPM``: a number of requests per minute, at least 1, or 0 for no limit."""
    try:
        number = float(value)
    except ValueError:
        raise ConfigError(f"GEMINI_RPM must be a number, not {value!r}") from None
    if number != 0 and number < 1:
        raise ConfigError("GEMINI_RPM must be at least 1, or 0 for no limit")
    return number


def context_tokens(value: str) -> int:
    """``OLLAMA_NUM_CTX``: the context window Ollama allocates, in tokens (at least 2048)."""
    try:
        number = int(value)
    except ValueError:
        raise ConfigError(f"OLLAMA_NUM_CTX must be a whole number, not {value!r}") from None
    if number < 2048:
        raise ConfigError("OLLAMA_NUM_CTX must be at least 2048")
    return number


@dataclass(frozen=True)
class LLMSettings:
    provider: str = "gemini"
    fallbacks: tuple[str, ...] = ("ollama",)
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = gemini.DEFAULT_MODEL
    gemini_rpm: float = gemini.DEFAULT_REQUESTS_PER_MINUTE  # 0: no client-side limit
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ollama.DEFAULT_MODEL
    ollama_num_ctx: int = ollama.DEFAULT_CONTEXT_TOKENS

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "LLMSettings":
        def get(name: str, default: str) -> str:
            value = env.get(name, "").strip()
            return value or default

        base = cls()
        return cls(
            provider=get("LLM_PROVIDER", base.provider).lower(),
            fallbacks=split_names(env.get("LLM_FALLBACK_PROVIDERS", ",".join(base.fallbacks))),
            gemini_api_key=env.get("GEMINI_API_KEY", "").strip(),
            gemini_model=get("GEMINI_MODEL", base.gemini_model),
            gemini_rpm=requests_per_minute(get("GEMINI_RPM", str(base.gemini_rpm))),
            ollama_base_url=get("OLLAMA_BASE_URL", base.ollama_base_url),
            ollama_model=get("OLLAMA_MODEL", base.ollama_model),
            ollama_num_ctx=context_tokens(get("OLLAMA_NUM_CTX", str(base.ollama_num_ctx))),
        )

    def with_overrides(
        self, provider: str | None = None, fallbacks: str | None = None
    ) -> "LLMSettings":
        updated = self
        if provider:
            updated = replace(updated, provider=provider.lower())
        if fallbacks is not None:
            updated = replace(updated, fallbacks=split_names(fallbacks))
        return updated

    @property
    def order(self) -> list[str]:
        """Primary first, then fallbacks, each once."""
        names: list[str] = []
        for name in (self.provider, *self.fallbacks):
            if name and name not in names:
                names.append(name)
        return names


def split_names(value: str) -> tuple[str, ...]:
    return tuple(n.strip().lower() for n in value.split(",") if n.strip() and n.strip() != "none")


def in_container() -> bool:
    return Path("/.dockerenv").exists()


def local_ollama_url(url: str, *, inside_container: bool) -> str:
    """``host.docker.internal`` only resolves inside a container; on the host it is localhost."""
    return url if inside_container else url.replace(DOCKER_HOST, "localhost")


def build_chain(
    settings: LLMSettings, *, inside_container: bool | None = None
) -> tuple[ProviderChain, list[str]]:
    """The provider chain in the configured order, and notes about what was skipped or changed."""
    if inside_container is None:
        inside_container = in_container()
    unknown = [n for n in settings.order if n not in KNOWN]
    if unknown:
        raise ConfigError(
            f"unknown LLM provider {', '.join(unknown)!s}; choose from {', '.join(KNOWN)}"
        )
    notes: list[str] = []
    providers: list[LLMProvider] = []
    for name in settings.order:
        if name == "gemini":
            if not settings.gemini_api_key:
                notes.append("gemini skipped: GEMINI_API_KEY is not set")
                continue
            providers.append(
                gemini.GeminiProvider(
                    settings.gemini_api_key,
                    settings.gemini_model,
                    requests_per_minute=settings.gemini_rpm or None,
                )
            )
        else:
            url = local_ollama_url(settings.ollama_base_url, inside_container=inside_container)
            if url != settings.ollama_base_url:
                notes.append(f"ollama: using {url} (outside Docker)")
            providers.append(
                ollama.OllamaProvider(
                    url, settings.ollama_model, context_tokens=settings.ollama_num_ctx
                )
            )
    if not providers:
        raise ConfigError("no usable LLM provider: " + "; ".join(notes))
    return ProviderChain(providers), notes


def load_dotenv(path: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    """Read KEY=VALUE lines into ``env`` (default ``os.environ``) without overriding values that
    are already set. Comments, blank lines and ``export`` prefixes are allowed; quotes are
    stripped. A missing file is not an error."""
    target: dict[str, str] = env if env is not None else os.environ  # type: ignore[assignment]
    if not path.is_file():
        return target
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        target.setdefault(key, value)
    return target
