"""Cookie sessions for the web pages and bearer tokens for the API (both in memory)."""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Flash:
    """One-off message shown on the next rendered page."""

    kind: Literal["success", "error"]
    text: str


@dataclass
class Session:
    user_id: str | None = None
    flash: Flash | None = None

    def take_flash(self) -> Flash | None:
        flash, self.flash = self.flash, None
        return flash


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._tokens: dict[str, str] = {}

    def get(self, sid: str | None) -> Session | None:
        return self._sessions.get(sid) if sid else None

    def create(self) -> tuple[str, Session]:
        sid = secrets.token_urlsafe(18)
        session = self._sessions[sid] = Session()
        return sid, session

    def issue_token(self, user_id: str) -> str:
        token = secrets.token_urlsafe(24)
        self._tokens[token] = user_id
        return token

    def user_id_for_token(self, token: str) -> str | None:
        return self._tokens.get(token)

    def clear(self) -> None:
        self._sessions.clear()
        self._tokens.clear()
