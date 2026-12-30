"""Turns any test failure into a short message with ``Expected:`` / ``Received:`` lines.

The dashboard's defect engine reads those two lines, so Playwright ``expect`` messages and
pytest's rewritten ``assert`` statements are both reshaped into that form.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.support.settings import SPECS_DIR, TESTS_DIR

MAX_MESSAGE = 4000
_MAX_VALUE = 500
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_EXPECT_METHOD = re.compile(r'Expect "(?:not_)?(\w+)"')


def clean(text: str) -> str:
    return _ANSI.sub("", text)


def _show(value: object) -> str:
    """One line, with strings quoted."""
    if value is None or isinstance(value, str | int | float | dict | list | tuple):
        text = json.dumps(value, ensure_ascii=False, default=repr)
    else:
        text = repr(value).replace("\n", " ")
    return text if len(text) <= _MAX_VALUE else f"{text[:_MAX_VALUE]}…"


def _comparison_lines(operator: str, left: object, right: object) -> tuple[str, str]:
    """``assert actual <op> expected`` -> (expected, received)."""
    match operator:
        case "==" | "is":
            return _show(right), _show(left)
        case "!=" | "is not":
            return f"not {_show(right)}", _show(left)
        case "in":
            return f"to contain {_show(left)}", _show(right)
        case "not in":
            return f"not to contain {_show(left)}", _show(right)
        case _:
            return f"{operator} {_show(right)}", _show(left)


def _from_assert(text: str, comparison: tuple[str, object, object]) -> str:
    title, marker, explanation = f"\n{text}".partition("\nassert ")
    expected, received = _comparison_lines(*comparison)
    lines = [title.strip(), f"Expected: {expected}", f"Received: {received}", "", f"{marker.strip()} {explanation}"]
    return "\n".join(lines).strip()


def _from_expect(text: str, method: str) -> str:
    """Reshapes a Playwright ``expect`` message (``Actual value:`` plus a call log)."""
    header, _, call_log = text.partition("\nCall log:")
    title = header.partition("\n")[0]
    quoted = re.search(r"(?:^Expected value: | expected (?:not )?to [^'\n]*)'(.*)'\s*$", header, re.MULTILINE)
    actual = re.search(r"^Actual value: (.*?)\s*(?=\nError: |\Z)", header, re.MULTILINE | re.DOTALL)
    numeric = method == "to_have_count"

    if quoted:
        value = quoted[1]
        if pattern := re.fullmatch(r"re\.compile\('(.*)'.*\)", value):
            expected = f"/{pattern[1]}/"
        else:
            expected = value if numeric else _show(value)
        if "contain" in method:
            expected = f"to contain {expected}"
    else:
        expected = method.removeprefix("to_be_").replace("_", " ")
    if re.search(r" expected not to |^Expect \"not_", header):
        expected = f"not {expected}"

    if "element(s) not found" in header:
        received = "element(s) not found"
    elif actual is None:
        received = "unknown"
    elif numeric or not quoted:
        received = actual[1]
    else:
        received = _show(actual[1])

    call_log = call_log.partition("\nAria snapshot:")[0].rstrip()
    return f"{title}\nExpected: {expected}\nReceived: {received}\nCall log:{call_log}"


def normalise(error: BaseException, comparison: tuple[str, object, object] | None) -> str:
    text = clean(str(error))
    if isinstance(error, AssertionError):
        if expect := _EXPECT_METHOD.search(text):
            text = _from_expect(text, expect[1])
        elif comparison and re.search(r"(^|\n)assert ", text):
            text = _from_assert(text, comparison)
    else:
        text = f"{type(error).__name__}: {text}"
    return text[:MAX_MESSAGE]


def _source_frame(excinfo: pytest.ExceptionInfo[BaseException]) -> tuple[Path, int] | None:
    """The deepest frame in a spec, falling back to any frame in the suite."""
    frames = [(Path(entry.path), entry.lineno) for entry in excinfo.traceback if isinstance(entry.path, Path)]
    for root in (SPECS_DIR, TESTS_DIR):
        for path, line in reversed(frames):
            if path.is_relative_to(root):
                return path, line
    return None


def describe(
    excinfo: pytest.ExceptionInfo[BaseException],
    comparison: tuple[str, object, object] | None,
    traceback_text: str,
) -> dict[str, Any]:
    """The ``error`` object of a results.json record."""
    error: dict[str, Any] = {
        "message": normalise(excinfo.value, comparison),
        "stack": clean(traceback_text)[:MAX_MESSAGE],
    }
    if frame := _source_frame(excinfo):
        path, line = frame  # line is zero-based
        source = path.read_text(encoding="utf-8").splitlines()
        first = max(line - 2, 0)
        error["snippet"] = "\n".join(
            f"{'>' if number == line else ' '} {number + 1:4} | {source[number]}"
            for number in range(first, min(line + 3, len(source)))
        )
        error["location"] = f"{path.relative_to(TESTS_DIR).as_posix()}:{line + 1}"
    return error
