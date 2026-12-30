"""What every ShopLite page has: the header, toast and flash messages."""
from __future__ import annotations

from playwright.sync_api import Page, expect

from tests.support.recorder import action


class BasePage:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.cart_badge = page.get_by_test_id("cart-count")
        self.toast = page.get_by_test_id("toast")
        self.flash = page.get_by_test_id("flash")
        self.greeting = page.get_by_test_id("user-greeting")
        self.logout_button = page.get_by_role("button", name="Log out")

    def expect_cart_count(self, count: int) -> None:
        expect(self.cart_badge).to_have_text(str(count))

    @action("Log out")
    def log_out(self) -> None:
        self.logout_button.click()
