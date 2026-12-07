"""Security headers on every HTTP response (OWASP A02, docs/security/review.md).

The API serves JSON, images and reports, never pages to frame or sniff: browsers must not
guess content types, frame a response or send the API's URLs as referrers. A response that
sets one of these itself (the report's stricter policy, for example) keeps its own value.
HSTS belongs to the TLS-terminating proxy in front of a production deployment.

A plain ASGI middleware, so WebSocket traffic and streamed bodies pass through untouched.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


class SecurityHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)
