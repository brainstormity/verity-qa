"""The shopping cart."""
from __future__ import annotations

from playwright.sync_api import Locator, Page

from tests.data.shop import to_cents
from tests.pages.base import BasePage
from tests.support.recorder import action


class CartPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.lines = page.get_by_test_id("cart-line")
        self.promo_input = page.get_by_label("Promo code")
        self.apply_promo = page.get_by_role("button", name="Apply")
        self.subtotal = page.get_by_test_id("subtotal")
        self.discount = page.get_by_test_id("discount")
        self.shipping = page.get_by_test_id("shipping")
        self.tax = page.get_by_test_id("tax")
        self.total = page.get_by_test_id("total")
        self.empty_state = page.get_by_test_id("cart-empty")
        self.checkout = page.get_by_role("link", name="Checkout", exact=True)

    @action("Open the cart")
    def goto(self) -> None:
        self.page.goto("/cart")

    def line(self, name: str) -> Locator:
        return self.lines.filter(has_text=name)

    def line_total(self, name: str) -> Locator:
        return self.line(name).get_by_test_id("line-total")

    def qty_input(self, name: str) -> Locator:
        return self.page.get_by_label(f"Quantity for {name}")

    @action("Change the quantity of {name} to {qty}")
    def set_qty(self, name: str, qty: int) -> None:
        field = self.qty_input(name)
        field.fill(str(qty))
        field.press("Tab")  # commits the change event

    @action("Remove {name}")
    def remove(self, name: str) -> None:
        self.page.get_by_role("button", name=f"Remove {name}").click()

    @action("Apply promo code {code}")
    def use_promo(self, code: str) -> None:
        self.promo_input.fill(code)
        self.apply_promo.click()

    @staticmethod
    def cents(locator: Locator) -> int:
        return to_cents(locator.inner_text())
