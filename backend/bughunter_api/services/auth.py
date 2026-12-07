"""Accounts and sessions: register, log in, refresh, log out (FR-1, FR-2, NFR-8, NFR-9)."""

import asyncio
import contextlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from bughunter_api.ratelimit import LoginLimiter
from bughunter_api.repositories.users import EmailTakenError, UserRepository
from bughunter_api.security import InvalidTokenError, Passwords, Tokens, csrf_token, same
from bughunter_api.sessions import Rotation, SessionStore
from bughunter_db import User

__all__ = [
    "AuthService",
    "CsrfMismatchError",
    "EmailTakenError",
    "InvalidCredentialsError",
    "NotAuthenticatedError",
    "RateLimitedError",
    "RefreshRaceError",
    "Session",
]


class InvalidCredentialsError(Exception):
    """Wrong e-mail or password (deliberately not saying which)."""


class RateLimitedError(Exception):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__(f"retry after {retry_after_s}s")
        self.retry_after_s = retry_after_s


class NotAuthenticatedError(Exception):
    """No valid session (missing, expired, forged or logged out)."""


class RefreshRaceError(Exception):
    """The refresh token was replaced moments ago by a parallel request (another tab).

    The session is fine and the browser already holds the new cookies: retry, don't log out.
    """


class CsrfMismatchError(Exception):
    """A valid session, but the CSRF token presented is not that session's."""


@dataclass(frozen=True)
class Session:
    """What the client receives after login or refresh (set as cookies by the router)."""

    user: User
    session_id: str
    access_token: str
    refresh_token: str
    csrf_token: str


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        *,
        passwords: Passwords,
        tokens: Tokens,
        sessions: SessionStore,
        limiter: LoginLimiter,
        secret: str,
        clock: Callable[[], float],
    ) -> None:
        self.users = users
        self.passwords = passwords
        self.tokens = tokens
        self.sessions = sessions
        self.limiter = limiter
        self.secret = secret
        self.clock = clock

    # --- accounts ---

    async def register(self, email: str, password: str) -> Session:
        """Create the account and log it in. Raises EmailTakenError."""
        password_hash = await asyncio.to_thread(self.passwords.hash, password)
        # The session first, the account last: if Redis is down nothing is stored, so trying
        # again later works (instead of "e-mail taken" for an account that never logged in).
        user_id = uuid.uuid4()
        session_id, jti = await self.sessions.create(user_id)
        try:
            user = await self.users.add(email, password_hash, user_id=user_id)
        except BaseException:
            # Best effort: a leftover session names a user that does not exist, so it could
            # not authenticate anyway; it expires with its TTL.
            with contextlib.suppress(Exception):
                await self.sessions.revoke(session_id)
            raise
        return self._session(user, session_id, jti)

    async def login(self, email: str, password: str, client_ip: str) -> Session:
        """Raises RateLimitedError or InvalidCredentialsError."""
        if (wait := await self.limiter.retry_after(client_ip, email)) is not None:
            raise RateLimitedError(wait)
        user = await self.users.by_email(email)
        if user is None:
            await asyncio.to_thread(self.passwords.verify_dummy, password)
            ok = False
        else:
            ok = await asyncio.to_thread(self.passwords.verify, user.password_hash, password)
        if user is None or not ok:
            await self.limiter.record_failure(client_ip, email)
            raise InvalidCredentialsError
        await self.limiter.record_success(client_ip, email)
        new_hash = None
        if self.passwords.needs_rehash(user.password_hash):  # hashing parameters were raised
            new_hash = await asyncio.to_thread(self.passwords.hash, password)
        await self.users.record_login(user, datetime.fromtimestamp(self.clock(), UTC), new_hash)
        return await self._start(user)

    # --- sessions ---

    async def _start(self, user: User) -> Session:
        session_id, jti = await self.sessions.create(user.id)
        return self._session(user, session_id, jti)

    def _session(self, user: User, session_id: str, jti: str) -> Session:
        return Session(
            user=user,
            session_id=session_id,
            access_token=self.tokens.issue(user.id, session_id, "access"),
            refresh_token=self.tokens.issue(user.id, session_id, "refresh", jti=jti),
            csrf_token=csrf_token(self.secret, session_id),
        )

    def csrf_matches(self, session_id: str, presented: str | None) -> bool:
        return same(presented, csrf_token(self.secret, session_id))

    async def authenticate(self, access_token: str | None) -> tuple[User, str]:
        """The user and session id behind an access token. Raises NotAuthenticatedError."""
        if not access_token:
            raise NotAuthenticatedError
        try:
            claims = self.tokens.decode(access_token, "access")
        except InvalidTokenError as exc:
            raise NotAuthenticatedError from exc
        return await self._live_user(claims.session_id, claims.user_id), claims.session_id

    async def _live_user(self, session_id: str, user_id: uuid.UUID) -> User:
        if await self.sessions.user_of(session_id) != user_id:  # logged out or expired
            raise NotAuthenticatedError
        user = await self.users.get(user_id)
        if user is None:  # account deleted
            await self.sessions.revoke(session_id)
            raise NotAuthenticatedError
        return user

    async def refresh(self, refresh_token: str | None, csrf: str | None) -> Session:
        """New access and refresh tokens.

        Raises NotAuthenticatedError, CsrfMismatchError or RefreshRaceError.
        """
        if not refresh_token:
            raise NotAuthenticatedError
        try:
            claims = self.tokens.decode(refresh_token, "refresh")
        except InvalidTokenError as exc:
            raise NotAuthenticatedError from exc
        if not self.csrf_matches(claims.session_id, csrf):
            raise CsrfMismatchError
        if claims.jti is None:  # pragma: no cover (Tokens.decode rejects such tokens)
            raise NotAuthenticatedError
        outcome, new_jti = await self.sessions.rotate(claims.session_id, claims.jti, self.clock())
        if outcome is Rotation.RACED:
            raise RefreshRaceError
        if outcome is not Rotation.ROTATED:  # unknown session, or reuse (now revoked)
            raise NotAuthenticatedError
        user = await self._live_user(claims.session_id, claims.user_id)
        return self._session(user, claims.session_id, new_jti)

    async def logout(
        self, access_token: str | None, refresh_token: str | None, csrf: str | None
    ) -> None:
        """End the session named by either token (the access token may have expired).

        Raises NotAuthenticatedError if neither token is valid, CsrfMismatchError if the CSRF
        token is not that session's.
        """
        claims = None
        if access_token:
            try:
                claims = self.tokens.decode(access_token, "access")
            except InvalidTokenError:
                claims = None
        if claims is None and refresh_token:
            try:
                claims = self.tokens.decode(refresh_token, "refresh")
            except InvalidTokenError:
                claims = None
        if claims is None:
            raise NotAuthenticatedError
        if not self.csrf_matches(claims.session_id, csrf):
            raise CsrfMismatchError
        await self.sessions.revoke(claims.session_id)
