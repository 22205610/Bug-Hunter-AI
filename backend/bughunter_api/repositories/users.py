"""Users table access."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import User


class EmailTakenError(Exception):
    """An account with this e-mail (compared without case) already exists."""


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def by_email(self, email: str) -> User | None:
        # citext column: the comparison ignores case.
        return await self.session.scalar(select(User).where(User.email == email))

    async def add(
        self, email: str, password_hash: str, *, user_id: uuid.UUID | None = None
    ) -> User:
        """Insert and commit. The unique index decides duplicates, so concurrent sign-ups
        with the same e-mail cannot both succeed."""
        user = User(email=email, password_hash=password_hash)
        if user_id is not None:
            user.id = user_id
        self.session.add(user)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            if "uq_users_email" in str(exc.orig):
                raise EmailTakenError(email) from exc
            raise  # pragma: no cover (no other constraint can fail here)
        return user

    async def record_login(self, user: User, at: datetime, new_hash: str | None) -> None:
        user.last_login_at = at
        if new_hash is not None:
            user.password_hash = new_hash
        await self.session.commit()
