
"""
AI ESTATE AGENT - SECURITY CONTROLS

Adds HTTP security headers.

Features:
- Prevent sensitive API response caching
- Disable MIME content-type sniffing
- Restrict referrer information
- Prevent browser iframe embedding
- Apply HSTS only over HTTPS

This middleware does not replace:
- Authentication
- Authorisation
- Rate limiting
- CSRF protection, where applicable
- HTTPS termination
- Data encryption
"""

from starlette.types import (
    ASGIApp,
    Receive,
    Scope,
    Send,
)


class SecurityHeadersMiddleware:
    """
    Lightweight ASGI middleware.

    Adds security headers to HTTP responses
    without buffering or modifying their bodies.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(
                    message.get("headers", [])
                )

                # Prevent duplicate header names.
                def replace_header(name, value):
                    nonlocal headers

                    encoded_name = name.encode("ascii")
                    encoded_value = value.encode("ascii")

                    headers = [
                        (key, val)
                        for key, val in headers
                        if key.lower() != encoded_name
                    ]

                    headers.append(
                        (encoded_name, encoded_value)
                    )

                replace_header(
                    "x-content-type-options",
                    "nosniff",
                )

                replace_header(
                    "x-frame-options",
                    "DENY",
                )

                replace_header(
                    "referrer-policy",
                    "no-referrer",
                )

                replace_header(
                    "permissions-policy",
                    "camera=(), microphone=(), "
                    "geolocation=()",
                )

                # Protect all API response bodies,
                # including successful and error responses.
                # Match /v1 and /v1/... but not /v10.
                if path == "/v1" or path.startswith(
                    "/v1/"
                ):
                    replace_header(
                        "cache-control",
                        "no-store",
                    )

                    replace_header(
                        "pragma",
                        "no-cache",
                    )

                # HSTS is only meaningful over HTTPS.
                # Never advertise HSTS for localhost HTTP.
                if scope.get("scheme") == "https":
                    replace_header(
                        "strict-transport-security",
                        "max-age=31536000",
                    )

                message["headers"] = headers

            await send(message)

        await self.app(
            scope,
            receive,
            send_with_headers,
        )
