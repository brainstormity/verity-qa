"""Request helpers shared by the page, API and test-hook routes."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request

from verity_shop.service import Shop
from verity_shop.sessions import Session, SessionStore
from verity_shop.store import User


def shop_of(request: Request) -> Shop:
    return request.app.state.shop


def sessions_of(request: Request) -> SessionStore:
    return request.app.state.sessions


def session_of(request: Request) -> Session:
    """The visitor's session, created on first use (the cookie is set by the app middleware)."""
    if (session := getattr(request.state, "session", None)) is None:
        session = sessions_of(request).get(request.cookies.get("sid"))
        if session is None:
            request.state.new_sid, session = sessions_of(request).create()
        request.state.session = session
    return session


def current_user(request: Request) -> User | None:
    """Bearer token if one is sent, otherwise the cookie session."""
    authorization = request.headers.get("authorization", "")
    if authorization.startswith("Bearer "):
        user_id = sessions_of(request).user_id_for_token(authorization.removeprefix("Bearer "))
    else:
        user_id = session_of(request).user_id
    return shop_of(request).store.users.get(user_id) if user_id else None


async def body_fields(request: Request) -> dict[str, Any]:
    """Fields of a JSON object or URL-encoded form body; anything else is treated as empty."""
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    raw = await request.body()
    if content_type == "application/x-www-form-urlencoded":
        return dict(parse_qsl(raw.decode("utf-8", errors="replace"), keep_blank_values=True))
    if content_type != "application/json" or not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise HTTPException(400, "Malformed JSON body.") from error
    return data if isinstance(data, dict) else {}
