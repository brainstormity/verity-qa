"""Application factory: wiring, security headers and error handling."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from verity_shop import api, hooks, pages
from verity_shop.faults import FaultRegistry
from verity_shop.service import CartError, Shop
from verity_shop.sessions import SessionStore
from verity_shop.store import Store

log = logging.getLogger("verity_shop")


def _is_api(request: Request) -> bool:
    return request.url.path == "/api" or request.url.path.startswith("/api/")


async def _http_error(request: Request, error: HTTPException) -> Response:
    # An unknown path and a known path with an unknown method are both "not found".
    if error.status_code in (404, 405):
        return JSONResponse({"error": "Not found."}, 404) if _is_api(request) else pages.not_found(request)
    return JSONResponse({"error": error.detail}, error.status_code)


async def _cart_error(_request: Request, error: CartError) -> Response:
    return JSONResponse({"error": error.message}, error.status)


async def _unexpected_error(request: Request, error: Exception) -> Response:
    log.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=error)
    if _is_api(request):
        return JSONResponse({"error": "Internal error."}, 500)
    return PlainTextResponse("Internal error", 500)


def create_app(*, test_hooks: bool = False, faults: str | None = None) -> FastAPI:
    """Builds an isolated shop with freshly seeded data."""
    app = FastAPI(title="ShopLite API", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.shop = Shop(Store(), FaultRegistry(faults))
    app.state.sessions = SessionStore()

    @app.middleware("http")
    async def headers_and_cookie(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if sid := getattr(request.state, "new_sid", None):
            response.set_cookie("sid", sid, path="/", httponly=True, samesite="lax")
        return response

    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(CartError, _cart_error)
    app.add_exception_handler(Exception, _unexpected_error)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.include_router(pages.router)
    app.include_router(api.router)
    if test_hooks:
        app.include_router(hooks.router)
    return app
