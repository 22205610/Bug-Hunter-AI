import pytest

from bughunter_api.config import DEV_CREDENTIALS_KEY, Settings, get_settings
from tests.conftest import CREDENTIALS_KEY


def test_cors_origins_parsed_from_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test,")

    settings = Settings(_env_file=None, credentials_key=CREDENTIALS_KEY)

    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_cors_origins_accepts_list() -> None:
    settings = Settings(
        _env_file=None, credentials_key=CREDENTIALS_KEY, cors_origins=["http://x.test"]
    )

    assert settings.cors_origins == ["http://x.test"]


def test_invalid_environment_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "staging")

    with pytest.raises(ValueError, match="environment"):
        Settings(_env_file=None, credentials_key=CREDENTIALS_KEY)


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREDENTIALS_KEY", CREDENTIALS_KEY)
    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()


def test_development_secret_is_refused_in_production() -> None:
    with pytest.raises(ValueError, match="random value in production"):
        Settings(_env_file=None, credentials_key=CREDENTIALS_KEY, environment="production")


def test_development_secret_is_fine_in_development() -> None:
    assert (
        len(Settings(_env_file=None, credentials_key=CREDENTIALS_KEY).secret_key.get_secret_value())
        >= 32
    )


@pytest.mark.parametrize("environment", ["development", "test", "production"])
def test_short_secret_is_refused_everywhere(environment: str) -> None:
    with pytest.raises(ValueError, match="at least 32"):
        Settings(
            _env_file=None,
            credentials_key=CREDENTIALS_KEY,
            environment=environment,
            secret_key="x" * 31,
        )


def test_long_random_secret_is_accepted_in_production() -> None:
    settings = Settings(
        _env_file=None,
        credentials_key=CREDENTIALS_KEY,
        environment="production",
        secret_key="x" * 32,
    )
    assert settings.secret_key.get_secret_value() == "x" * 32
    assert "x" * 32 not in repr(settings)  # never printed in logs


@pytest.mark.parametrize(
    ("environment", "secure"), [("development", False), ("test", True), ("production", True)]
)
def test_cookies_are_secure_except_in_development(environment: str, secure: bool) -> None:
    settings = Settings(
        _env_file=None,
        credentials_key=CREDENTIALS_KEY,
        environment=environment,
        secret_key="k" * 40,
    )
    assert settings.cookie_secure is secure


def test_session_defaults_follow_adr_0003_and_us_2() -> None:
    settings = Settings(_env_file=None, credentials_key=CREDENTIALS_KEY)
    assert settings.access_token_ttl_s == 15 * 60
    assert (settings.login_max_failures, settings.login_window_s) == (10, 60)


class TestCredentialsKey:
    """US-5: without a valid encryption key the backend refuses to start, clearly."""

    def test_missing_key_is_refused_with_a_clear_message(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("CREDENTIALS_KEY", raising=False)
        with pytest.raises(ValueError, match="CREDENTIALS_KEY is required") as exc:
            Settings(_env_file=None)
        assert "Fernet.generate_key" in str(exc.value)

    def test_invalid_key_is_refused(self) -> None:
        with pytest.raises(ValueError, match="not a valid Fernet key"):
            Settings(_env_file=None, credentials_key="not-a-key")

    def test_the_server_does_not_start_without_a_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from bughunter_api.main import create_app

        monkeypatch.delenv("CREDENTIALS_KEY", raising=False)
        get_settings.cache_clear()
        with pytest.raises(ValueError, match="CREDENTIALS_KEY is required"):
            create_app()
        get_settings.cache_clear()

    @pytest.mark.parametrize(
        "keys", [DEV_CREDENTIALS_KEY, f"{CREDENTIALS_KEY}, {DEV_CREDENTIALS_KEY}"]
    )
    def test_production_refuses_the_public_development_key(self, keys: str) -> None:
        with pytest.raises(ValueError, match="public development key"):
            Settings(
                _env_file=None, environment="production", secret_key="s" * 40, credentials_key=keys
            )

    def test_the_development_key_is_fine_in_development(self) -> None:
        settings = Settings(_env_file=None, credentials_key=DEV_CREDENTIALS_KEY)
        assert settings.credential_keys == DEV_CREDENTIALS_KEY

    def test_the_key_never_appears_in_repr(self) -> None:
        assert CREDENTIALS_KEY not in repr(
            Settings(_env_file=None, credentials_key=CREDENTIALS_KEY)
        )
