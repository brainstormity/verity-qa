"""Front-end performance budgets."""
from __future__ import annotations

import json

import pytest
from playwright.sync_api import Page

from tests.support.checks import SoftAssertions
from tests.support.recorder import annotate, attach

NAVIGATION_TIMING = """() => {
  const e = performance.getEntriesByType('navigation')[0];
  return {
    ttfb: e.responseStart - e.requestStart,
    domContentLoaded: e.domContentLoadedEventEnd - e.startTime,
    load: e.loadEventEnd - e.startTime,
    transferKb: Math.round(e.transferSize / 1024),
  };
}"""


@pytest.mark.tags("US-10", "perf")
class TestPerformanceBudgets:
    """Performance budgets"""

    @pytest.mark.tags("TC-090", "P2")
    def test_catalog_load_time(self, page: Page) -> None:
        """catalog meets its load-time budget"""
        page.goto("/", wait_until="load")
        timing = page.evaluate(NAVIGATION_TIMING)
        attach("navigation-timing.json", json.dumps(timing, indent=2), "application/json")
        annotate("metric", f"TTFB {timing['ttfb']:.0f} ms, load {timing['load']:.0f} ms")
        budgets = SoftAssertions()
        budgets.less_than(timing["ttfb"], 800, "server response time, TTFB (ms)")
        budgets.less_than(timing["load"], 1500, "page load (ms)")
        budgets.verify()
