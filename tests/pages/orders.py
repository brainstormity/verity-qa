"""Order history."""
from __future__ import annotations

from playwright.sync_api import Page

from tests.pages.base import BasePage
from tests.support.recorder import action


class OrdersPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.loading = page.get_by_test_id("orders-loading")
        self.empty = page.get_by_test_id("orders-empty")
        self.error = page.get_by_test_id("orders-error")
        self.rows = page.get_by_test_id("order-row")
        self.retry = page.get_by_role("button", name="Try again")

    @action("Open the order history")
    def goto(self) -> None:
        self.page.goto("/orders")
