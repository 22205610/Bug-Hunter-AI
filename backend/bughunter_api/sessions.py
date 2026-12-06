"""Server-side sessions in Redis, so logout ends a session at once (FR-2).

A session is a hash ``bh:session:{sid}`` holding the user id and the id (``jti``) of the
one refresh token that is currently valid. Access tokens name the session; a request is only
authenticated while the session exists. Each refresh replaces the refresh token. Presenting a
replaced token again means it was copied: the session is ended (refresh-token reuse detection).
"""

import uuid
from enum import Enum
from typing import cast

from redis.asyncio import Redis

from bughunter_api.security import new_id

PREFIX = "bh:session:"

# Atomic compare-and-rotate. KEYS[1] = session key.
# ARGV: presented jti, new jti, now, ttl, grace seconds.
# Returns 0 unknown session, 1 rotated, 2 just rotated by a parallel request, 3 reuse (revoked).
ROTATE = """
local cur = redis.call('HGET', KEYS[1], 'jti')
if not cur then return 0 end
if cur == ARGV[1] then
  redis.call('HSET', KEYS[1], 'jti', ARGV[2], 'prev', ARGV[1], 'rotated_at', ARGV[3])
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4]))
  return 1
end
local prev = redis.call('HGET', KEYS[1], 'prev')
local at = tonumber(redis.call('HGET', KEYS[1], 'rotated_at') or '0')
if prev == ARGV[1] and tonumber(ARGV[3]) - at <= tonumber(ARGV[5]) then return 2 end
redis.call('DEL', KEYS[1])
return 3
"""


class Rotation(Enum):
    UNKNOWN = 0
    ROTATED = 1
    RACED = 2
    REUSED = 3


class SessionStore:
    def __init__(self, redis: Redis, *, ttl_s: int, grace_s: int) -> None:
        self.redis = redis
        self.ttl_s = ttl_s
        self.grace_s = grace_s
        self._rotate = redis.register_script(ROTATE)

    @staticmethod
    def key(session_id: str) -> str:
        return PREFIX + session_id

    async def create(self, user_id: uuid.UUID) -> tuple[str, str]:
        """A new session; returns ``(session id, refresh-token id)``."""
        session_id, jti = new_id(), new_id()
        key = self.key(session_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.hset(key, mapping={"user": str(user_id), "jti": jti})
            pipe.expire(key, self.ttl_s)
            await pipe.execute()
        return session_id, jti

    async def user_of(self, session_id: str) -> uuid.UUID | None:
        """The session's user, or ``None`` once it has ended or expired."""
        # redis-py 5 types hget as "awaitable or value"; the asyncio client always awaits.
        raw = await self.redis.hget(self.key(session_id), "user")  # type: ignore[misc]
        return uuid.UUID(cast(str, raw)) if raw else None

    async def rotate(self, session_id: str, presented_jti: str, now: float) -> tuple[Rotation, str]:
        new_jti = new_id()
        result = await self._rotate(
            keys=[self.key(session_id)],
            args=[presented_jti, new_jti, int(now), self.ttl_s, self.grace_s],
        )
        return Rotation(int(result)), new_jti

    async def revoke(self, session_id: str) -> None:
        await self.redis.delete(self.key(session_id))
