"""Application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from ..errors import VerityError
from ..services import VERSION, Dashboard
from . import api, files, pages
from .rendering import STATIC_DIR, back, redirect, render
from .security import ApiHeaderMiddleware, BasicAuthMiddleware

log = logging.getLogger(__name__)


def create_app(dashboard: Dashboard) -> FastAPI:
    """Builds the web application; background workers run for as long as it is served."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        dashboard.start()
        try:
            yield
        finally:
            await run_in_threadpool(dashboard.stop)

    app = FastAPI(
        title="Verity QA",
        version=VERSION,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.dashboard = dashboard
    app.add_middleware(ApiHeaderMiddleware)
    if dashboard.config.password:
        app.add_middleware(BasicAuthMiddleware, password=dashboard.config.password)

    async def error_response(request: Request, status: int, message: str) -> Response:
        """JSON for the API; for pages, a notification after form posts and an error page otherwise."""
        if request.url.path.startswith(("/api/", "/files/", "/static/")):
            return JSONResponse({"error": message}, status_code=status)
        if request.method == "POST" and status != 403:
            return redirect(back(request), message, error=True)
        return await run_in_threadpool(render, request, "error.html", {"status": status, "message": message}, status)

    @app.exception_handler(VerityError)
    async def domain_error(request: Request, error: VerityError) -> Response:
        return await error_response(request, error.status, str(error))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> Response:
        message = "Page not found." if error.status_code == 404 else str(error.detail)
        return await error_response(request, error.status_code, message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> Response:
        details = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in error.errors())
        status = 404 if any(e["loc"][0] == "path" for e in error.errors()) else 400
        return await error_response(request, status, details)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception) -> Response:
        log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=error)
        return JSONResponse({"error": "Internal server error"}, status_code=500)

    app.include_router(api.router)
    app.include_router(files.router)
    app.include_router(pages.router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
