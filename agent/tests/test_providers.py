"""Provider settings from the environment and .env, and building the chain (ADR 0007)."""

from pathlib import Path

import httpx
import pytest

from bughunter_agent.llm.base import LLMRequest
from bughunter_agent.llm.chain import ProviderChain
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.llm.gemini import GeminiProvider
from bughunter_agent.llm.ollama import OllamaProvider
from bughunter_agent.providers import (
    ConfigError,
    LLMSettings,
    build_chain,
    load_dotenv,
    local_ollama_url,
    split_names,
)


def test_defaults_match_env_example() -> None:
    settings = LLMSettings.from_env({})
    assert settings.provider == "gemini"
    assert settings.fallbacks == ("ollama",)
    assert settings.ollama_base_url == "http://localhost:11434"
    assert settings.ollama_model == "gemma3:4b"
    assert settings.ollama_num_ctx == 8192
    assert settings.gemini_api_key == ""


def test_values_from_the_environment() -> None:
    settings = LLMSettings.from_env(
        {
            "LLM_PROVIDER": " Ollama ",
            "LLM_FALLBACK_PROVIDERS": "gemini, ollama",
            "GEMINI_API_KEY": " key ",
            "GEMINI_MODEL": "gemini-x",
            "OLLAMA_BASE_URL": "http://gpu-box:11434",
            "OLLAMA_MODEL": "",  # empty means default
            "OLLAMA_NUM_CTX": "16384",
        }
    )
    assert settings.provider == "ollama"
    assert settings.fallbacks == ("gemini", "ollama")
    assert settings.order == ["ollama", "gemini"]
    assert settings.gemini_api_key == "key"
    assert settings.gemini_model == "gemini-x"
    assert settings.ollama_base_url == "http://gpu-box:11434"
    assert settings.ollama_model == "gemma3:4b"
    assert settings.ollama_num_ctx == 16384
    assert "key" not in repr(settings)  # the API key never shows in logs


@pytest.mark.parametrize(
    ("value", "expected"),
    [("", ()), ("none", ()), ("ollama", ("ollama",)), (" Gemini ,, ollama ", ("gemini", "ollama"))],
)
def test_split_names(value: str, expected: tuple[str, ...]) -> None:
    assert split_names(value) == expected


def test_cli_overrides() -> None:
    base = LLMSettings()
    assert base.with_overrides().order == ["gemini", "ollama"]
    assert base.with_overrides("ollama", "none").order == ["ollama"]
    assert base.with_overrides(None, "").order == ["gemini"]


def names(chain: ProviderChain) -> list[str]:
    return [p.name for p in chain.providers]


async def test_gemini_without_a_key_is_skipped_with_a_note() -> None:
    chain, notes = build_chain(LLMSettings(), inside_container=False)
    assert names(chain) == ["ollama:gemma3:4b"]
    assert notes == ["gemini skipped: GEMINI_API_KEY is not set"]
    await chain.aclose()


async def test_full_chain_in_order() -> None:
    settings = LLMSettings(gemini_api_key="k", gemini_model="gemini-2.5-flash")
    chain, notes = build_chain(settings, inside_container=False)
    assert names(chain) == ["gemini:gemini-2.5-flash", "ollama:gemma3:4b"]
    assert isinstance(chain.providers[0], GeminiProvider)
    assert notes == []
    await chain.aclose()


async def test_docker_host_is_rewritten_outside_containers_only() -> None:
    settings = LLMSettings(provider="ollama", ollama_base_url="http://host.docker.internal:11434")
    outside, notes = build_chain(settings, inside_container=False)
    inside, inside_notes = build_chain(settings, inside_container=True)
    assert isinstance(outside.providers[0], OllamaProvider)
    assert notes == ["ollama: using http://localhost:11434 (outside Docker)"]
    assert inside_notes == []
    assert local_ollama_url("http://host.docker.internal:1", inside_container=True).startswith(
        "http://host.docker.internal"
    )
    await outside.aclose()
    await inside.aclose()


def test_unknown_or_unusable_providers_are_config_errors() -> None:
    with pytest.raises(ConfigError, match="unknown LLM provider openai"):
        build_chain(LLMSettings(provider="openai"))
    with pytest.raises(ConfigError, match="no usable LLM provider: gemini skipped"):
        build_chain(LLMSettings(fallbacks=()))


async def test_providers_close_only_clients_they_own() -> None:
    shared = httpx.AsyncClient()
    borrowed = OllamaProvider(client=shared)
    owned = OllamaProvider()
    chain = ProviderChain([borrowed, owned, ScriptedProvider()])  # scripted has no aclose
    await chain.aclose()
    assert not shared.is_closed
    assert owned._client.is_closed
    gemini = GeminiProvider("k")
    await gemini.aclose()
    assert gemini._client.is_closed
    await shared.aclose()


def test_load_dotenv(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "\n"
        "LLM_PROVIDER=ollama\n"
        "export GEMINI_MODEL='gemini-x'\n"
        'OLLAMA_MODEL="llava:7b"\n'
        "OLLAMA_BASE_URL=http://box:11434  # the GPU box\n"
        "GEMINI_API_KEY=from-file\n"
        "not a setting\n",
        encoding="utf-8",
    )
    env = {"GEMINI_API_KEY": "already-set"}
    load_dotenv(env_file, env)
    assert env == {
        "GEMINI_API_KEY": "already-set",  # the real environment wins
        "LLM_PROVIDER": "ollama",
        "GEMINI_MODEL": "gemini-x",
        "OLLAMA_MODEL": "llava:7b",
        "OLLAMA_BASE_URL": "http://box:11434",
    }


def test_missing_dotenv_is_fine(tmp_path: Path) -> None:
    assert load_dotenv(tmp_path / "nope.env", {}) == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("", 14.0), ("30", 30.0), ("0", 0.0), ("14.5", 14.5)],
)
def test_gemini_rpm_setting(value: str, expected: float) -> None:
    env = {"GEMINI_RPM": value} if value else {}
    assert LLMSettings.from_env(env).gemini_rpm == expected


@pytest.mark.parametrize(
    ("value", "message"), [("fast", "must be a number"), ("0.5", "at least 1")]
)
def test_bad_gemini_rpm_is_a_config_error(value: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        LLMSettings.from_env({"GEMINI_RPM": value})


@pytest.mark.parametrize(("value", "message"), [("big", "whole number"), ("1024", "at least 2048")])
def test_bad_ollama_context_is_a_config_error(value: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        LLMSettings.from_env({"OLLAMA_NUM_CTX": value})


def test_the_chain_passes_the_ollama_context_size() -> None:
    chain, _ = build_chain(LLMSettings(provider="ollama", fallbacks=(), ollama_num_ctx=12288))
    provider = chain.providers[0]
    assert isinstance(provider, OllamaProvider)
    body = provider.build_body(LLMRequest(system="s", messages=()))
    assert body["options"]["num_ctx"] == 12288


def test_the_chain_limits_gemini_unless_told_not_to() -> None:
    limited, _ = build_chain(LLMSettings(gemini_api_key="k", fallbacks=()))
    free, _ = build_chain(LLMSettings(gemini_api_key="k", fallbacks=(), gemini_rpm=0))
    gemini_limited, gemini_free = limited.providers[0], free.providers[0]
    assert isinstance(gemini_limited, GeminiProvider)
    assert isinstance(gemini_free, GeminiProvider)
    assert gemini_limited.limiter is not None
    assert gemini_limited.limiter.limit == 14
    assert gemini_free.limiter is None
