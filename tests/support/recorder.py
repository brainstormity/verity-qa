"""Collects what happens during one attempt of one test: steps, evidence and annotations.

One test runs at a time per process, so the current attempt is module state. The plugin
opens an attempt before fixtures are set up; fixtures, page objects and specs add to it.
"""
from __future__ import annotations

import functools
import inspect
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

Status = Literal["passed", "failed", "skipped"]


@dataclass
class Step:
    title: str
    depth: int
    failed: bool = False

    def __str__(self) -> str:
        return f"{'  ' * self.depth}{self.title}{'  ✗' if self.failed else ''}"


@dataclass
class StepLog:
    steps: list[Step] = field(default_factory=list)
    _depth: int = 0

    @contextmanager
    def record(self, title: str) -> Iterator[None]:
        entry = Step(title, self._depth)
        self.steps.append(entry)
        self._depth += 1
        try:
            yield
        except BaseException:
            entry.failed = True
            raise
        finally:
            self._depth -= 1


@dataclass
class Attempt:
    number: int
    directory: Path
    steps: StepLog = field(default_factory=StepLog)
    """Explicit ``step()`` blocks."""
    actions: StepLog = field(default_factory=StepLog)
    """Page-object actions; used as steps when a test declares none."""
    attachments: list[dict[str, str]] = field(default_factory=list)
    annotations: list[dict[str, str]] = field(default_factory=list)
    comparison: tuple[str, object, object] | None = None
    """``(operator, left, right)`` of the last failed ``assert`` comparison."""
    status: Status = "passed"
    error: dict[str, str] | None = None
    duration_s: float = 0.0

    def file(self, name: str) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        return self.directory / re.sub(r"[^\w.-]+", "-", name)

    def add_file(self, name: str, content_type: str, path: Path) -> None:
        self.attachments.append({"name": name, "contentType": content_type, "path": str(path)})

    def step_titles(self) -> list[str]:
        return [str(step) for step in (self.steps.steps or self.actions.steps)]


_current: Attempt | None = None


def start(attempt: Attempt) -> None:
    global _current
    _current = attempt


def current() -> Attempt | None:
    return _current


def attach(name: str, body: bytes | str, content_type: str) -> None:
    """Saves evidence for the running test (shown in reports and on defects)."""
    if _current is None:
        return
    path = _current.file(name)
    path.write_bytes(body.encode() if isinstance(body, str) else body)
    _current.add_file(name, content_type, path)


def annotate(kind: str, description: str) -> None:
    if _current is not None:
        _current.annotations.append({"type": kind, "description": description})


@contextmanager
def step(title: str) -> Iterator[None]:
    """Names a block of a test, like Playwright's ``test.step``."""
    if _current is None:
        yield
        return
    with _current.steps.record(title):
        yield


def action(title: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Records a page-object method as a step; ``title`` may reference its arguments."""

    def decorate(method: Callable[P, R]) -> Callable[P, R]:
        signature = inspect.signature(method)

        @functools.wraps(method)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            if _current is None:
                return method(*args, **kwargs)
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            values: dict[str, Any] = bound.arguments
            with _current.actions.record(title.format(**values).strip()):
                return method(*args, **kwargs)

        return wrapper

    return decorate
