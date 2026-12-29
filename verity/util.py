"""Small helpers shared across the dashboard."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    """Current UTC time as ISO 8601 with milliseconds, e.g. ``2026-01-31T10:15:00.000Z``."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def hours_between(start: str, end: str) -> float:
    return (parse_iso(end) - parse_iso(start)).total_seconds() / 3600


def load_json(value: object, fallback: Any) -> Any:
    """Parses a JSON column, returning ``fallback`` for NULL, empty or corrupt values."""
    if not isinstance(value, str) or not value:
        return fallback
    try:
        return json.loads(value)
    except ValueError:
        return fallback


def round_half_up(value: float, digits: int = 0) -> int | float:
    """Rounds .5 upwards and drops a trailing ``.0`` so figures read ``95%`` rather than ``95.0%``."""
    factor = 10**digits
    result = math.floor(value * factor + 0.5) / factor
    return int(result) if result.is_integer() else result


def percent(part: float, whole: float, digits: int = 1) -> int | float:
    return round_half_up(part / whole * 100, digits) if whole else 0
