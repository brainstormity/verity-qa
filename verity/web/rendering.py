"""Jinja environment, view helpers, flash messages and redirects."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from ..defects import AUTOMATED_STEPS_MARKER, defect_key
from ..util import parse_iso
from .security import CSRF_COOKIE, csrf_token

HERE = Path(__file__).parent
STATIC_DIR = HERE / "static"
FLASH_COOKIE = "verity_flash"
REFRESH_HEADER = "x-verity-refresh"

NAV = (
    ("/", "Overview", "◎"),
    ("/requirements", "Requirements", "☰"),
    ("/test-cases", "Test cases", "✓"),
    ("/runs", "Test runs", "▶"),
    ("/defects", "Defects", "✱"),
    ("/reports", "Reports", "▤"),
    ("/ai", "AI lab", "✦"),
    ("/faults", "Fault injection", "⚡"),
    ("/settings", "Integrations", "⚙"),
)

_TONE_VALUES = {
    "green": ("passed", "Verified", "GO", "caught", "pass", "online", "connected"),
    "red": ("failed", "error", "Reopened", "S1", "NO-GO", "missed", "fail", "product-bug", "offline"),
    "amber": ("flaky", "In Progress", "GO WITH KNOWN RISKS", "test-issue"),
    "orange": ("S2", "partial", "uncovered"),
    "blue": ("running", "New"),
    "indigo": ("Open",),
    "teal": ("Fixed",),
    "yellow": ("S3",),
    "purple": ("blocked", "draft", "ai"),
}
TONES = {value: tone for tone, values in _TONE_VALUES.items() for value in values}


def badge(value: str | None, title: str | None = None) -> Markup:
    if not value:
        return Markup("")
    attribute = Markup(' title="{}"').format(title) if title else Markup("")
    return Markup('<span class="badge {}"{}>{}</span>').format(TONES.get(value, "gray"), attribute, value)


def time_tag(value: str | None) -> Markup:
    """A UTC timestamp that the browser re-formats in the viewer's locale and time zone."""
    if not value:
        return Markup("—")
    return Markup('<time datetime="{}">{}</time>').format(value, parse_iso(value).strftime("%d %b %Y, %H:%M UTC"))


def duration(ms: float | None) -> str:
    if not ms:
        return "—"
    if ms < 1000:
        return f"{round(ms)} ms"
    if ms < 60_000:
        return f"{ms / 1000:.1f} s"
    minutes, seconds = divmod(round(ms / 1000), 60)
    return f"{minutes} min {seconds} s"


def file_url(path: str) -> str:
    return "/files/" + quote(path)


def url_path(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}" if parts.query else parts.path


def steps_split(steps: list[str]) -> tuple[list[str], list[str]]:
    """Splits defect steps into the reproduction steps and the automated step log."""
    if AUTOMATED_STEPS_MARKER not in steps:
        return steps, []
    at = steps.index(AUTOMATED_STEPS_MARKER)
    return steps[:at], steps[at + 1 :]


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.trim_blocks = True
templates.env.lstrip_blocks = True
templates.env.globals.update(badge=badge, defect_key=defect_key, NAV=NAV)
templates.env.filters.update(
    time=time_tag, duration=duration, file_url=file_url, url_path=url_path, steps_split=steps_split
)


def _read_flash(request: Request) -> dict[str, str] | None:
    raw = request.cookies.get(FLASH_COOKIE)
    if not raw:
        return None
    try:
        flash = json.loads(unquote(raw))
        return {"text": str(flash["text"]), "kind": "error" if flash["kind"] == "error" else "ok"}
    except (ValueError, KeyError, TypeError):
        return None


def render(request: Request, template: str, context: dict[str, Any], status_code: int = 200) -> HTMLResponse:
    refresh = REFRESH_HEADER in request.headers  # background refreshes must not consume the flash message
    token = csrf_token(request)
    response = templates.TemplateResponse(
        request,
        template,
        {
            "meta": request.app.state.dashboard.meta(),
            "csrf": Markup('<input type="hidden" name="csrf_token" value="{}">').format(escape(token)),
            "flash": None if refresh else _read_flash(request),
            "page_url": url_path(str(request.url)),
            **context,
        },
        status_code=status_code,
    )
    if request.cookies.get(CSRF_COOKIE) != token:
        response.set_cookie(CSRF_COOKIE, token, httponly=True, samesite="strict")
    if not refresh and FLASH_COOKIE in request.cookies:
        response.delete_cookie(FLASH_COOKIE)
    return response


def redirect(url: str, message: str | None = None, *, error: bool = False) -> RedirectResponse:
    """Post/redirect/get, optionally carrying a one-off notification."""
    response = RedirectResponse(url, status_code=303)
    if message:
        payload = json.dumps({"text": message[:600], "kind": "error" if error else "ok"})
        response.set_cookie(FLASH_COOKIE, quote(payload), max_age=60, httponly=True, samesite="lax")
    return response


def back(request: Request, fallback: str = "/") -> str:
    """The same-site page a form was submitted from."""
    referer = urlsplit(request.headers.get("referer", ""))
    if referer.netloc != request.url.netloc or not referer.path.startswith("/"):
        return fallback
    return url_path(referer.geturl())
