"""Failures that carry explicit ``Expected:`` / ``Received:`` lines."""
from __future__ import annotations

from dataclasses import dataclass, field


def failure(message: str, *, expected: object, received: object) -> AssertionError:
    return AssertionError(f"{message}\nExpected: {expected}\nReceived: {received}")


@dataclass
class SoftAssertions:
    """Checks every budget before failing, so one run reports all of them."""

    failures: list[str] = field(default_factory=list)

    def less_than(self, value: float, limit: float, message: str) -> None:
        if not value < limit:
            self.failures.append(str(failure(message, expected=f"< {limit:g}", received=f"{value:.0f}")))

    def verify(self) -> None:
        if self.failures:
            raise AssertionError("\n".join(self.failures))
