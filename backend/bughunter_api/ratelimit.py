"""Login rate limiting (NFR-9, US-2): failed logins are counted per client IP and per e-mail.

Fixed windows in Redis: the first failure starts a window of ``window_s`` seconds. When a
counter reaches the limit, logins for that IP or e-mail are refused (HTTP 429 with
``Retry-After``) until its window ends, even with the right password, so guessing cannot
continue. A successful login clears the e-mail's counter. E-mails are hashed in the keys.
"""

import hashlib

from redis.asyncio import Redis

PREFIX = "bh:login-failures:"


class LoginLimiter:
    def __init__(self, redis: Redis, *, max_failures: int, window_s: int) -> None:
        self.redis = redis
        self.max_failures = max_failures
        self.window_s = window_s

    @staticmethod
    def keys(ip: str, email: str) -> tuple[str, str]:
        digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()
        return f"{PREFIX}ip:{ip}", f"{PREFIX}email:{digest}"

    async def retry_after(self, ip: str, email: str) -> int | None:
        """Seconds until a login may be tried again, or ``None`` if it may be tried now."""
        waits = []
        for key in self.keys(ip, email):
            count = await self.redis.get(key)
            if count is not None and int(count) >= self.max_failures:
                ttl = await self.redis.ttl(key)
                waits.append(max(int(ttl), 1))
        return max(waits) if waits else None

    async def record_failure(self, ip: str, email: str) -> None:
        async with self.redis.pipeline(transaction=True) as pipe:
            for key in self.keys(ip, email):
                pipe.incr(key)
                pipe.expire(key, self.window_s, nx=True)  # the first failure starts the window
            await pipe.execute()

    async def record_success(self, ip: str, email: str) -> None:
        await self.redis.delete(self.keys(ip, email)[1])
