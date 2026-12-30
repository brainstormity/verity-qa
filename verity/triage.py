"""Failure triage without AI: deterministic rules that classify a failure as a likely
product bug, test issue, environment problem or flaky test. AI triage (``ai.py``)
refines this with the screenshot, test code and requirement.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TriageCategory = Literal["product-bug", "test-issue", "environment", "flaky"]
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class Triage(BaseModel):
    """Stored as camelCase JSON on the defect."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    category: TriageCategory
    confidence: float = Field(ge=0, le=1)
    summary: str
    root_cause: str = Field(alias="rootCause")
    suggested_fix: str = Field(alias="suggestedFix")
    mode: Literal["rules", "ai"]
    model: str | None = None
    duplicate_of: str | None = Field(default=None, alias="duplicateOf")
    suggested_severity: str | None = Field(default=None, alias="suggestedSeverity")

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude_none=True)


def _search(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def heuristic_triage(*, message: str, retries: int, outcome: str, title: str) -> Triage:
    text = ANSI.sub("", message)

    def rule(category: TriageCategory, confidence: float, root_cause: str, suggested_fix: str) -> Triage:
        return Triage(
            category=category,
            confidence=confidence,
            summary=f"{title}: {root_cause}",
            root_cause=root_cause,
            suggested_fix=suggested_fix,
            mode="rules",
        )

    if outcome == "flaky":
        return rule(
            "flaky",
            0.8,
            "The test failed and then passed on retry, which points to timing or shared state.",
            "Look for races (async UI updates, animations, shared data) "
            "and replace fixed waits with web-first assertions.",
        )
    if _search(
        r"ECONNREFUSED|ERR_CONNECTION|net::ERR|getaddrinfo|socket hang up|503 Service Unavailable"
        r"|ConnectError|Connection refused|NS_ERROR_CONNECTION",
        text,
    ):
        return rule(
            "environment",
            0.85,
            "The application or a dependency was unreachable during the test.",
            "Check that the application under test is running and healthy, then re-run.",
        )
    if (
        _search(r"axe|accessib|violations", text)
        and not _search(r"contract violations", text)
        or _search(r"\(serious\)|\(critical\)", text)
    ):
        return rule(
            "product-bug",
            0.85,
            "An accessibility rule is violated on the page.",
            "Fix the markup reported by axe-core (labels, names, contrast) and re-run the audit.",
        )
    if _search(r"contract violations|schema|invalid_type|validation errors? for|Required", text):
        return rule(
            "product-bug",
            0.85,
            "The API response no longer matches its published contract.",
            "Restore the missing or mistyped fields, or version the API if the change is intentional.",
        )
    if _search(r"toHaveScreenshot|Screenshot comparison failed|visual (diff|regression)|pixels .*differ", text):
        return rule(
            "product-bug",
            0.55,
            "The page looks different from its approved visual baseline.",
            "Review the diff image: fix the regression, or update the baseline if the change was intended.",
        )
    if _search(r"strict mode violation", text):
        return rule(
            "test-issue",
            0.75,
            "The locator matched more than one element.",
            "Make the locator more specific (role + name, or scope it to a container).",
        )
    if (
        _search(r"Timeout|timed out|exceeded", text)
        and _search(r"waiting for (locator|getBy|get_by)", text)
        and "Expected" not in text
    ):
        return rule(
            "flaky" if retries > 0 else "test-issue",
            0.55,
            "An element the test needed never appeared, so either the UI changed or it loaded too slowly.",
            "Open the trace: if the element was renamed, update the page object; "
            "if it appeared late, investigate performance.",
        )
    if _search(r"budget|ttfb|load \(ms\)|latency", text):
        return rule(
            "product-bug",
            0.7,
            "A performance budget was exceeded.",
            "Profile the slow endpoint or page and compare with the previous release.",
        )
    if _search(r"Expected|toEqual|toBe|toHaveText|to_(have|be|contain)_\w+|AssertionError", text):
        return rule(
            "product-bug",
            0.75,
            "The application returned a different value than the requirement specifies.",
            "Compare expected and received values with the acceptance criterion and fix the calculation or behaviour.",
        )
    return rule(
        "test-issue",
        0.4,
        "The failure does not match a known pattern.",
        "Inspect the trace and error context to decide whether the product or the test is at fault.",
    )
