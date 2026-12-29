"""Access control: optional HTTP Basic auth and CSRF protection.

State-changing ``/api`` calls must carry the ``X-Verity: 1`` header, which a cross-site
form or image cannot send. HTML forms carry a token that must match a same-site cookie.
"""

from __future__ import annotations

import base64
import binascii
import secrets

from fastapi import HTTPException, Request
from starlette.datastructures import FormData, Headers
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

CSRF_COOKIE = "verity_csrf"
CSRF_FIELD = "csrf_token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class BasicAuthMiddleware:
    """Protects the whole dashboard with one password (any user name)."""

    def __init__(self, app: ASGIApp, password: str) -> None:
        self.app = app
        self.password = password

    def _authorized(self, scope: Scope) -> bool:
        scheme, _, encoded = Headers(scope=scope).get("authorization", "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            _, _, password = base64.b64decode(encoded, validate=True).decode().partition(":")
        except (binascii.Error, UnicodeDecodeError):
            return False
        return secrets.compare_digest(password.encode(), self.password.encode())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._authorized(scope):
            await self.app(scope, receive, send)
            return
        response = PlainTextResponse(
            "Authentication required", status_code=401, headers={"WWW-Authenticate": 'Basic realm="Verity QA"'}
        )
        await response(scope, receive, send)


class ApiHeaderMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["path"].startswith("/api/")
            and scope["method"] not in SAFE_METHODS
            and Headers(scope=scope).get("x-verity") != "1"
        ):
            await JSONResponse({"error": "Missing X-Verity header"}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def csrf_token(request: Request) -> str:
    """The token to embed in forms: the existing cookie value, or a new one (set by the renderer)."""
    return request.cookies.get(CSRF_COOKIE) or secrets.token_urlsafe(24)


async def csrf_form(request: Request) -> FormData:
    """Dependency for HTML form posts: verifies the token and returns the form."""
    if request.method in SAFE_METHODS:
        return FormData()
    form = await request.form()
    sent, expected = form.get(CSRF_FIELD), request.cookies.get(CSRF_COOKIE)
    if not isinstance(sent, str) or not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
        raise HTTPException(403, "Invalid or missing form token. Reload the page and try again.")
    return form
