"""Checkout form and order confirmation."""
from __future__ import annotations

import re
from collections.abc import Mapping

from playwright.sync_api import Locator, Page

from tests.pages.base import BasePage
from tests.support.recorder import action


class CheckoutPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.full_name = page.get_by_label("Full name")
        # The email field is targeted by its form contract (name attribute) instead of its label on
        # purpose: its accessible name is asserted by the accessibility test TC-082, so a labelling
        # regression produces one focused defect instead of failing every checkout test.
        self.email = page.locator('input[name="email"]')
        self.zip = page.get_by_label("ZIP code")
        self.fields: dict[str, Locator] = {
            "fullName": self.full_name,
            "email": self.email,
            "address": page.get_by_label("Street address"),
            "city": page.get_by_label("City"),
            "zip": self.zip,
            "cardNumber": page.get_by_label("Card number"),
            "expiry": page.get_by_label("Expiry (MM/YY)"),
            "cvc": page.get_by_label("CVC"),
        }
        self.place_order = page.get_by_role("button", name=re.compile("Place order"))
        self.error_summary = page.get_by_test_id("error-summary")

    @action("Open the checkout")
    def goto(self) -> None:
        self.page.goto("/checkout")

    def field_error(self, field: str) -> Locator:
        return self.page.locator(f"#{field}-error")

    @action("Fill in the checkout form")
    def fill(self, data: Mapping[str, str]) -> None:
        """Fills the fields named like the form inputs (``fullName``, ``zip``, ...)."""
        for name, value in data.items():
            self.fields[name].fill(value)

    @action("Place the order")
    def submit(self) -> None:
        self.place_order.click()


class ConfirmationPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.heading = page.get_by_role("heading", name="Thank you for your order!")
        self.order_id = page.get_by_test_id("order-id")
        self.total = page.get_by_test_id("order-total")
