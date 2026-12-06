"""Password hashing, tokens and CSRF tokens, without HTTP, database or Redis."""

import base64
import json
import uuid

import jwt
import pytest
from argon2 import PasswordHasher

from bughunter_api.security import (
    InvalidTokenError,
    Passwords,
    Tokens,
    csrf_token,
    new_id,
    same,
)
from tests.conftest import Clock

SECRET = "s" * 40
USER = uuid.UUID("12345678-1234-4234-8234-123456789abc")


@pytest.fixture
def tokens(clock: Clock) -> Tokens:
    return Tokens(SECRET, access_ttl_s=900, refresh_ttl_s=3600, clock=clock)


class TestPasswords:
    def test_hashes_with_argon2id_and_a_salt(self, passwords: Passwords) -> None:
        a, b = passwords.hash("correct horse battery"), passwords.hash("correct horse battery")
        assert a.startswith("$argon2id$")
        assert a != b  # random salt
        assert "correct horse" not in a

    def test_verifies_only_the_right_password(self, passwords: Passwords) -> None:
        h = passwords.hash("correct horse battery")
        assert passwords.verify(h, "correct horse battery")
        assert not passwords.verify(h, "Correct horse battery")

    def test_a_corrupt_hash_never_verifies(self, passwords: Passwords) -> None:
        assert not passwords.verify("not-a-hash", "whatever")

    def test_dummy_verification_always_fails(self, passwords: Passwords) -> None:
        assert passwords.verify_dummy("anything at all") is False

    def test_default_hasher_uses_the_rfc_9106_profile(self) -> None:
        params = PasswordHasher()
        assert (params.time_cost, params.memory_cost, params.parallelism) == (3, 65536, 4)

    def test_weaker_hashes_need_rehashing(self, passwords: Passwords) -> None:
        strong = Passwords(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))
        assert strong.needs_rehash(passwords.hash("correct horse battery"))
        assert not passwords.needs_rehash(passwords.hash("correct horse battery"))


class TestTokens:
    def test_access_token_round_trip(self, tokens: Tokens, clock: Clock) -> None:
        claims = tokens.decode(tokens.issue(USER, "sid1", "access"), "access")
        assert (claims.user_id, claims.session_id, claims.type) == (USER, "sid1", "access")
        assert claims.expires_at == int(clock.now) + 900
        assert claims.jti is None

    def test_refresh_token_carries_its_id(self, tokens: Tokens) -> None:
        claims = tokens.decode(tokens.issue(USER, "sid1", "refresh", jti="j1"), "refresh")
        assert claims.jti == "j1"

    def test_access_token_expires_after_its_lifetime(self, tokens: Tokens, clock: Clock) -> None:
        token = tokens.issue(USER, "sid1", "access")
        clock.advance(899)
        tokens.decode(token, "access")
        clock.advance(1)
        with pytest.raises(InvalidTokenError, match="expired"):
            tokens.decode(token, "access")

    def test_types_cannot_be_swapped(self, tokens: Tokens) -> None:
        with pytest.raises(InvalidTokenError, match="expected a refresh"):
            tokens.decode(tokens.issue(USER, "s", "access"), "refresh")
        with pytest.raises(InvalidTokenError, match="expected a access"):
            tokens.decode(tokens.issue(USER, "s", "refresh", jti="j"), "access")

    def test_refresh_token_without_id_is_rejected(self, tokens: Tokens) -> None:
        with pytest.raises(InvalidTokenError, match="jti"):
            tokens.decode(tokens.issue(USER, "s", "refresh"), "refresh")

    def test_another_key_is_rejected(self, tokens: Tokens, clock: Clock) -> None:
        other = Tokens("o" * 40, access_ttl_s=900, refresh_ttl_s=3600, clock=clock)
        with pytest.raises(InvalidTokenError):
            tokens.decode(other.issue(USER, "s", "access"), "access")

    def test_unsigned_token_is_rejected(self, tokens: Tokens, clock: Clock) -> None:
        def part(obj: dict[str, object]) -> str:
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

        claims = {"sub": str(USER), "sid": "s", "typ": "access", "exp": int(clock.now) + 60}
        forged = f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."
        with pytest.raises(InvalidTokenError):
            tokens.decode(forged, "access")

    def test_tampered_payload_is_rejected(self, tokens: Tokens) -> None:
        header, payload, sig = tokens.issue(USER, "s", "access").split(".")
        data = json.loads(base64.urlsafe_b64decode(payload + "=="))
        data["sub"] = str(uuid.uuid4())
        forged_payload = base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=")
        with pytest.raises(InvalidTokenError):
            tokens.decode(f"{header}.{forged_payload.decode()}.{sig}", "access")

    @pytest.mark.parametrize(
        "claims",
        [
            {"sid": "s", "typ": "access", "exp": 2_000_000_000},  # no subject
            {"sub": "not-a-uuid", "sid": "s", "typ": "access", "exp": 2_000_000_000},
            {"sub": str(USER), "sid": "s", "typ": "access"},  # no expiry
        ],
    )
    def test_incomplete_claims_are_rejected(
        self, tokens: Tokens, claims: dict[str, object]
    ) -> None:
        with pytest.raises(InvalidTokenError):
            tokens.decode(jwt.encode(claims, SECRET, algorithm="HS256"), "access")

    @pytest.mark.parametrize("garbage", ["", "abc", "a.b.c", "x" * 500])
    def test_garbage_is_rejected(self, tokens: Tokens, garbage: str) -> None:
        with pytest.raises(InvalidTokenError):
            tokens.decode(garbage, "access")


class TestCsrf:
    def test_token_is_stable_per_session_and_differs_between_sessions(self) -> None:
        assert csrf_token(SECRET, "a") == csrf_token(SECRET, "a")
        assert csrf_token(SECRET, "a") != csrf_token(SECRET, "b")
        assert csrf_token(SECRET, "a") != csrf_token("o" * 40, "a")

    def test_token_is_long_and_url_safe(self) -> None:
        token = csrf_token(SECRET, "a")
        assert len(token) >= 40
        assert set(token) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")

    def test_comparison(self) -> None:
        assert same("abc", "abc")
        assert not same("abc", "abd")
        assert not same(None, "abc")
        assert not same(None, None)


def test_ids_are_random_and_url_safe() -> None:
    ids = {new_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(len(i) == 32 and "/" not in i and "+" not in i for i in ids)
