# 0015: Server-side sessions in Redis, with refresh-token rotation

**Status:** Accepted, 2026-12-06 (refines [0003](0003-jwt-in-httponly-cookies.md))

## Context
ADR 0003 puts a 15-minute JWT and a refresh token in httpOnly cookies. FR-2 also says that
"logout invalidates the session". A JWT on its own cannot be withdrawn: a copy taken before
logout would keep working until it expires. The contract also had no refresh endpoint,
although ADR 0003 needs one.

## Decision
- **Sessions live in Redis**, already part of the stack. A session is a hash
  `bh:session:{sid}` holding the user id and the id (`jti`) of the one refresh token that is
  currently valid. It expires with the refresh lifetime (7 days, renewed by each refresh).
- **Both tokens name the session.** A request is authenticated only while the session exists,
  so logout (deleting it) works at once, for every copy of the tokens. The cost is one Redis
  read per authenticated request.
- **`POST /api/auth/refresh` rotates the refresh token.** It runs as one atomic Lua script, and
  the outcome depends on which refresh token was presented:
  - **The current token:** it is replaced by a new one.
  - **A token that was already replaced:** it was copied, so the whole session ends.
  - **The token replaced within the last 30 s:** a second tab refreshed at the same moment.
    The request gets `409` and no cookie changes. Clearing the cookies there would delete the
    new ones the browser has just received from the other tab and log the user out.
- **The CSRF token is an HMAC of the session id.** The header must equal the cookie, and the
  cookie must be this session's token. A pair that an attacker plants through a sibling
  subdomain therefore fails.
- **Failed logins are counted in Redis** in fixed 60-second windows, per client IP and per
  e-mail (hashed in the key). After 10, logins answer `429` with `Retry-After`, even with the
  right password. A successful login clears the e-mail's counter.

## Consequences
- **Logout and refresh-token theft are handled server-side.** Tests show that a copied access
  token stops working after logout, and that replaying a replaced refresh token ends the
  session.
- **Authentication needs Redis.** If Redis is down, logged-in requests fail, as the job queue
  and live events already do. The backend tests run against a real Redis (database 15).
- **The client IP is the direct peer.** Behind a reverse proxy, the proxy's address would be
  counted, so a deployment behind one must forward the real IP (uvicorn `--proxy-headers`
  with a trusted `--forwarded-allow-ips`).
- **`SECRET_KEY` must be at least 32 characters** (the HS256 key-size advice in RFC 7518),
  and production refuses the public development default.
