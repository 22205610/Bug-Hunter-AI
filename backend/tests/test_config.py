import pytest

from bughunter_api.config import Settings, get_settings


def test_cors_origins_parsed_from_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test,")

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_cors_origins_accepts_list() -> None:
    settings = Settings(_env_file=None, cors_origins=["http://x.test"])

    assert settings.cors_origins == ["http://x.test"]


def test_invalid_environment_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "staging")

    with pytest.raises(ValueError, match="environment"):
        Settings(_env_file=None)


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_development_secret_is_refused_in_production() -> None:
    with pytest.raises(ValueError, match="random value in production"):
        Settings(_env_file=None, environment="production")


def test_development_secret_is_fine_in_development() -> None:
    assert len(Settings(_env_file=None).secret_key.get_secret_value()) >= 32


@pytest.mark.parametrize("environment", ["development", "test", "production"])
def test_short_secret_is_refused_everywhere(environment: str) -> None:
    with pytest.raises(ValueError, match="at least 32"):
        Settings(_env_file=None, environment=environment, secret_key="x" * 31)


def test_long_random_secret_is_accepted_in_production() -> None:
    settings = Settings(_env_file=None, environment="production", secret_key="x" * 32)
    assert settings.secret_key.get_secret_value() == "x" * 32
    assert "x" * 32 not in repr(settings)  # never printed in logs


@pytest.mark.parametrize(
    ("environment", "secure"), [("development", False), ("test", True), ("production", True)]
)
def test_cookies_are_secure_except_in_development(environment: str, secure: bool) -> None:
    settings = Settings(_env_file=None, environment=environment, secret_key="k" * 40)
    assert settings.cookie_secure is secure


def test_session_defaults_follow_adr_0003_and_us_2() -> None:
    settings = Settings(_env_file=None)
    assert settings.access_token_ttl_s == 15 * 60
    assert (settings.login_max_failures, settings.login_window_s) == (10, 60)
