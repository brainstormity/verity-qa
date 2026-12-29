"""Visual regression. Baselines live in ``specs/__snapshots__/<platform>/<project>/``.

Update them deliberately, with ``--update-snapshots``, after an approved UI change.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import Page

from tests.api_client import Customer
from tests.data.shop import CABLE, HEADPHONES
from tests.pages import CartPage, CatalogPage, LoginPage
from tests.support.visual import Snapshots


@pytest.mark.tags("US-12", "visual")
class TestVisualConsistency:
    """Visual consistency"""

    @pytest.mark.tags("TC-110", "P3")
    def test_catalog(self, catalog: CatalogPage, page: Page, snapshot: Snapshots) -> None:
        """catalog visual baseline"""
        catalog.goto()
        snapshot.match(page.locator("form.filters"), "catalog-filters.png")
        snapshot.match(catalog.card(HEADPHONES.name), "product-card.png")

    @pytest.mark.tags("TC-111", "P3")
    def test_login_page(self, login_page: LoginPage, page: Page, snapshot: Snapshots) -> None:
        """login page visual baseline"""
        login_page.goto()
        snapshot.match(page.locator("section.narrow"), "login-card.png")

    @pytest.mark.tags("TC-112", "mobile-only", "P3")
    @pytest.mark.usefixtures("authed_page")
    def test_cart_on_a_phone(self, customer: Customer, cart: CartPage, page: Page, snapshot: Snapshots) -> None:
        """cart layout on a phone"""
        customer.api.seed_cart({HEADPHONES.id: 1, CABLE.id: 2})
        cart.goto()
        snapshot.match(page.locator("main"), "cart-mobile.png", mask=[page.get_by_test_id("user-greeting")])
