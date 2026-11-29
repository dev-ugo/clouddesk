import os
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

bearer = HTTPBearer(
    auto_error=False,
    description="Shared API key configured in CLOUDDESK_API_KEY.",
)

DOCS_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc"})


def require_api_key(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    expected = os.getenv("CLOUDDESK_API_KEY", "")
    if len(expected) < 32 or expected != expected.strip():
        raise HTTPException(503, "La clé d'API n'est pas configurée correctement.")

    if credentials is None or not compare_digest(
        credentials.credentials.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            401,
            "Clé d'API absente ou invalide.",
            headers={"WWW-Authenticate": "Bearer"},
        )


class _RequestTooLargeError(Exception):
    """Raised when the streamed request body exceeds the configured limit."""


class RequestSizeLimitMiddleware:
    """Reject oversized HTTP request bodies before full buffering."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        default_max_bytes: int = 64 * 1024,
        path_limits: dict[str, int] | None = None,
    ) -> None:
        self.app = app
        self.default_max_bytes = default_max_bytes
        self.path_limits = path_limits or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        max_bytes = self.path_limits.get(scope.get("path", ""), self.default_max_bytes)

        content_lengths = [
            value
            for name, value in scope.get("headers", ())
            if name.lower() == b"content-length"
        ]
        if len(content_lengths) > 1:
            response = JSONResponse(
                {"detail": "En-tête Content-Length invalide."},
                status_code=400,
            )
            await response(scope, receive, send)
            return

        if len(content_lengths) == 1:
            raw_length = content_lengths[0].strip()
            if not raw_length.isdigit():
                response = JSONResponse(
                    {"detail": "En-tête Content-Length invalide."},
                    status_code=400,
                )
                await response(scope, receive, send)
                return
            if int(raw_length) > max_bytes:
                response = JSONResponse(
                    {"detail": "La requête dépasse la taille maximale autorisée."},
                    status_code=413,
                )
                await response(scope, receive, send)
                return

        received = 0
        too_large = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    too_large = True
                    raise _RequestTooLargeError
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if too_large and not response_started:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _RequestTooLargeError:
            if response_started:
                raise

        if too_large and not response_started:
            response = JSONResponse(
                {"detail": "La requête dépasse la taille maximale autorisée."},
                status_code=413,
            )
            await response(scope, receive, send)


class SecurityHeadersMiddleware:
    """Attach defensive HTTP headers to all HTTP responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("x-content-type-options", "nosniff")
                headers.setdefault("x-frame-options", "DENY")
                headers.setdefault("referrer-policy", "no-referrer")
                headers.setdefault("cache-control", "no-store")
                if path not in DOCS_PATHS:
                    headers.setdefault(
                        "content-security-policy",
                        "default-src 'none'; frame-ancestors 'none'",
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)
