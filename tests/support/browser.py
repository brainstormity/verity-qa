"""Browser fixtures: one browser per worker, a fresh context per test, evidence on failure."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, expect, sync_playwright

from tests.support import recorder

EXPECT_TIMEOUT_MS = 5_000
ACTION_TIMEOUT_MS = 10_000
NAVIGATION_TIMEOUT_MS = 15_000


@dataclass(frozen=True)
class Device:
    engine: str
    descriptor: str
    overrides: dict[str, Any] = field(default_factory=dict)


DEVICES = {
    "chromium": Device("chromium", "Desktop Chrome", {"viewport": {"width": 1280, "height": 800}}),
    "mobile": Device("chromium", "Pixel 7"),
    "firefox": Device("firefox", "Desktop Firefox"),
    "webkit": Device("webkit", "Desktop Safari"),
}


@pytest.fixture(scope="session")
def playwright_driver() -> Iterator[Playwright]:
    with sync_playwright() as playwright:
        expect.set_options(timeout=EXPECT_TIMEOUT_MS)
        yield playwright


@pytest.fixture(scope="session")
def launch_browser(playwright_driver: Playwright) -> Iterator[Callable[[str], Browser]]:
    browsers: dict[str, Browser] = {}

    def launch(engine: str) -> Browser:
        if engine not in browsers:
            browsers[engine] = getattr(playwright_driver, engine).launch()
        return browsers[engine]

    yield launch
    for browser in browsers.values():
        browser.close()


@pytest.fixture
def context(
    project: str,
    base_url: str,
    playwright_driver: Playwright,
    launch_browser: Callable[[str], Browser],
) -> Iterator[BrowserContext]:
    """An isolated browser context. Trace and video are kept only when the test fails."""
    attempt = recorder.current()
    assert attempt is not None, "browser fixtures only work for tests under tests/specs"
    device = DEVICES[project]
    options = dict(playwright_driver.devices[device.descriptor])
    options.pop("default_browser_type")
    browser_context = launch_browser(device.engine).new_context(
        **(options | device.overrides), base_url=base_url, record_video_dir=attempt.file("video")
    )
    browser_context.set_default_timeout(ACTION_TIMEOUT_MS)
    browser_context.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
    browser_context.tracing.start(screenshots=True, snapshots=True, sources=True)

    yield browser_context

    failed = attempt.status == "failed"
    videos = [page.video for page in browser_context.pages if page.video]
    trace = attempt.file("trace.zip") if failed else None
    browser_context.tracing.stop(path=trace)
    browser_context.close()
    if trace:
        attempt.add_file("trace", "application/zip", trace)
    for video in videos:
        if failed:
            target = attempt.file("video.webm")
            video.save_as(target)
            attempt.add_file("video", "video/webm", target)
        video.delete()


@pytest.fixture
def page(context: BrowserContext) -> Iterator[Page]:
    browser_page = context.new_page()
    yield browser_page
    attempt = recorder.current()
    if attempt and attempt.status == "failed" and not browser_page.is_closed():
        target = attempt.file("screenshot.png")
        browser_page.screenshot(path=target)
        attempt.add_file("screenshot", "image/png", target)
