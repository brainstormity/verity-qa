"""Automated accessibility checks."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from tests.api_client import Customer
from tests.data.shop import CABLE, HEADPHONES, LAMP
from tests.pages import CartPage, CatalogPage, CheckoutPage
from tests.support.a11y import assert_accessible
from tests.support.recorder import step

CHECKOUT_FIELDS = ("Full name", "Email", "Street address", "City", "ZIP code", "Card number", "Expiry (MM/YY)", "CVC")


@pytest.mark.tags("US-09", "a11y")
class TestAccessibility:
    """Accessibility"""

    @pytest.mark.tags("TC-080", "P1")
    def test_catalog(self, catalog: CatalogPage, page: Page) -> None:
        """catalog has no serious accessibility violations"""
        catalog.goto()
        assert_accessible(page)

    @pytest.mark.tags("TC-081", "P1")
    @pytest.mark.usefixtures("authed_page")
    def test_cart(self, customer: Customer, cart: CartPage, page: Page) -> None:
        """cart has no serious accessibility violations"""
        customer.api.seed_cart({HEADPHONES.id: 1, CABLE.id: 2})
        cart.goto()
        assert_accessible(page)

    @pytest.mark.tags("TC-082", "P1")
    @pytest.mark.usefixtures("authed_page")
    def test_checkout(self, customer: Customer, checkout: CheckoutPage, page: Page) -> None:
        """checkout has no serious accessibility violations"""
        customer.api.seed_cart({LAMP.id: 1})
        checkout.goto()
        assert_accessible(page)
        with step("every form field has an accessible name"):
            for name in CHECKOUT_FIELDS:
                expect(page.get_by_role("textbox", name=name, exact=True), f'field "{name}"').to_be_visible()

    @pytest.mark.tags("TC-083", "P3")
    def test_skip_link(self, catalog: CatalogPage, page: Page) -> None:
        """skip link moves focus to the main content"""
        catalog.goto()
        page.keyboard.press("Tab")
        expect(page.get_by_role("link", name="Skip to content")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page).to_have_url(re.compile(r"#main$"))
