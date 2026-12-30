"""Accessibility audit with the vendored axe-core (WCAG 2.0 to 2.2, levels A and AA)."""
from __future__ import annotations

import json
from typing import Any

from playwright.sync_api import Page

from tests.support import recorder
from tests.support.checks import failure
from tests.support.settings import TESTS_DIR

AXE_SCRIPT = TESTS_DIR / "vendor" / "axe.min.js"
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
BLOCKING_IMPACTS = ("serious", "critical")


def audit(page: Page) -> list[dict[str, Any]]:
    """Runs axe on the page, attaches the full report and returns the violations."""
    page.add_script_tag(path=AXE_SCRIPT)
    violations = page.evaluate(
        "async tags => (await axe.run(document, { runOnly: { type: 'tag', values: tags } })).violations",
        WCAG_TAGS,
    )
    recorder.attach("axe-results.json", json.dumps(violations, indent=2), "application/json")
    return violations


def assert_accessible(page: Page) -> None:
    """Fails on serious or critical violations, one line per broken rule."""
    lines = [
        f"{v['id']} ({v['impact']}): {v['help']} — {len(v['nodes'])} element(s): "
        + ", ".join(" ".join(map(str, node["target"])) for node in v["nodes"])
        for v in audit(page)
        if v["impact"] in BLOCKING_IMPACTS
    ]
    if lines:
        raise failure(
            "\n".join(["axe violations", *lines]),
            expected="0 serious or critical violations",
            received=len(lines),
        )
