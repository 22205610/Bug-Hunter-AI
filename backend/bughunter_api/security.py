"""Password hashing, session tokens and CSRF tokens (NFR-8, NFR-9, ADR 0003).

Nothing here touches HTTP, the database or Redis, so it is tested in isolation.
"""

import base64
import hashlib
import hmac
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

ALGORITHM = "HS256"
TokenType = Literal["access", "refresh"]


class Passwords:
    """Argon2id hashing (argon2-cffi defaults: the RFC 9106 low-memory profile)."""

    def __init__(self, hasher: PasswordHasher | None = None) -> None:
        self.hasher = hasher or PasswordHasher()
        # Compared against when the e-mail is unknown, so a login takes as long for an
        # unknown address as for a wrong password and does not reveal who has an account.
        self.dummy_hash = self.hasher.hash(secrets.token_urlsafe(16))

    def hash(self, password: str) -> str:
        return self.hasher.hash(password)

    def verify(self, password_hash: str, password: str) -> bool:
        try:
            return self.hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    def verify_dummy(self, password: str) -> bool:
        self.verify(self.dummy_hash, password)
        return False

    def needs_rehash(self, password_hash: str) -> bool:
        return self.hasher.check_needs_rehash(password_hash)


class InvalidTokenError(Exception):
    """The token is malformed, forged, expired or of the wrong type."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    session_id: str
    type: TokenType
    expires_at: int
    jti: str | None = None


class Tokens:
    """Signed JWTs (HS256). Expiry is checked against an injectable clock."""

    def __init__(
        self,
        secret: str,
        *,
        access_ttl_s: int,
        refresh_ttl_s: int,
        clock: Callable[[], float],
    ) -> None:
        self.secret = secret
        self.access_ttl_s = access_ttl_s
        self.refresh_ttl_s = refresh_ttl_s
        self.clock = clock

    def issue(
        self, user_id: uuid.UUID, session_id: str, type_: TokenType, jti: str | None = None
    ) -> str:
        now = int(self.clock())
        ttl = self.access_ttl_s if type_ == "access" else self.refresh_ttl_s
        claims: dict[str, object] = {
            "sub": str(user_id),
            "sid": session_id,
            "typ": type_,
            "iat": now,
            "exp": now + ttl,
        }
        if jti is not None:
            claims["jti"] = jti
        return jwt.encode(claims, self.secret, algorithm=ALGORITHM)

    def decode(self, token: str, expected: TokenType) -> TokenClaims:
        try:
            claims = jwt.decode(
                token,
                self.secret,
                algorithms=[ALGORITHM],  # never "none", never a key-confusion algorithm
                # Times are checked below against the injected clock, not PyJWT's own.
                options={
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                    "require": ["sub", "sid", "typ", "exp"],
                },
            )
            parsed = TokenClaims(
                user_id=uuid.UUID(str(claims["sub"])),
                session_id=str(claims["sid"]),
                type=claims["typ"],
                expires_at=int(claims["exp"]),
                jti=str(claims["jti"]) if "jti" in claims else None,
            )
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise InvalidTokenError("malformed or forged token") from exc
        if parsed.type != expected:
            raise InvalidTokenError(f"expected a {expected} token")
        if parsed.expires_at <= self.clock():
            raise InvalidTokenError("token expired")
        if expected == "refresh" and parsed.jti is None:
            raise InvalidTokenError("refresh token without jti")
        return parsed


def new_id() -> str:
    """A random, URL-safe identifier (session ids, refresh-token ids)."""
    return secrets.token_urlsafe(24)


def csrf_token(secret: str, session_id: str) -> str:
    """The session's CSRF token: an HMAC of its id.

    Plain double-submit trusts any equal cookie and header; tying the value to the session
    means a cookie planted by another site (or subdomain) does not pass.
    """
    mac = hmac.new(secret.encode(), b"csrf:" + session_id.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def same(a: str | None, b: str | None) -> bool:
    """Constant-time string comparison; ``None`` never matches."""
    return a is not None and b is not None and hmac.compare_digest(a.encode(), b.encode())
