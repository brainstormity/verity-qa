"""Catalog search, filters, sorting and add to cart."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from tests.api_client import Customer
from tests.data.shop import HEADPHONES, LAMP, RING, SPEAKER
from tests.pages import CatalogPage, ProductPage


@pytest.mark.tags("US-02")
class TestCatalogSearch:
    """Catalog search and filters"""

    @pytest.mark.tags("TC-010", "smoke", "mobile", "P1")
    def test_search_by_keyword(self, catalog: CatalogPage) -> None:
        """search by keyword"""
        catalog.goto()
        catalog.search_for("headphones")
        names = catalog.names()
        assert len(names) > 0
        for name in names:
            assert "headphones" in name.lower()
        expect(catalog.result_count).to_have_text(f'{len(names)} products for "headphones"')

    @pytest.mark.tags("TC-011", "P2")
    def test_search_ignores_case(self, catalog: CatalogPage) -> None:
        """search ignores letter case"""
        catalog.goto("?q=headphones")
        lower = catalog.names()
        catalog.goto("?q=HEADPHONES")
        assert catalog.names() == lower, "uppercase search should return the same products"

    @pytest.mark.tags("TC-012", "P3")
    def test_empty_state(self, catalog: CatalogPage) -> None:
        """a search with no matches shows the empty state"""
        catalog.goto()
        catalog.search_for("zzqxv-nothing")
        expect(catalog.empty_state).to_contain_text('No products match "zzqxv-nothing"')
        expect(catalog.cards).to_have_count(0)
        catalog.clear_filters.click()
        expect(catalog.cards).to_have_count(16)

    @pytest.mark.tags("TC-013", "P2")
    def test_category_filter(self, catalog: CatalogPage) -> None:
        """filter by category"""
        catalog.goto()
        catalog.category.select_option("Wearables")
        catalog.apply_filters()
        expect(catalog.cards).to_have_count(4)
        assert set(catalog.cards.locator(".cat").all_inner_texts()) == {"Wearables"}

    @pytest.mark.tags("TC-014", "P2")
    @pytest.mark.parametrize(
        ("option", "label", "descending"),
        [
            pytest.param("price-asc", "Price: low to high", False, id="price-asc"),
            pytest.param("price-desc", "Price: high to low", True, id="price-desc"),
        ],
    )
    def test_sort_by_price(self, catalog: CatalogPage, option: str, label: str, descending: bool) -> None:
        """sort by {label}"""
        catalog.goto()
        catalog.sort.select_option(option)
        catalog.apply_filters()
        prices = catalog.prices_cents()
        assert prices == sorted(prices, reverse=descending)


@pytest.mark.tags("US-03")
class TestAddToCart:
    """Add to cart"""

    @pytest.mark.tags("TC-020", "smoke", "P1")
    @pytest.mark.usefixtures("authed_page")
    def test_add_from_catalog(self, catalog: CatalogPage) -> None:
        """add a product from the catalog"""
        catalog.goto()
        catalog.expect_cart_count(0)
        catalog.add_to_cart(HEADPHONES.name)
        catalog.expect_cart_count(1)
        expect(catalog.toast).to_have_text(f"Added {HEADPHONES.name} to cart")

    @pytest.mark.tags("TC-021", "P2")
    @pytest.mark.usefixtures("authed_page")
    def test_add_quantity_from_product_page(self, product_page: ProductPage, customer: Customer) -> None:
        """add a chosen quantity from the product page"""
        product_page.goto(SPEAKER.id)
        expect(product_page.heading).to_have_text(SPEAKER.name)
        product_page.add_quantity(3)
        product_page.expect_cart_count(3)
        assert [(line.product_id, line.qty) for line in customer.api.cart().items] == [(SPEAKER.id, 3)]

    @pytest.mark.tags("TC-022", "P2")
    def test_out_of_stock(self, catalog: CatalogPage, product_page: ProductPage) -> None:
        """out-of-stock products cannot be added"""
        catalog.goto()
        button = catalog.card(RING.name).get_by_role("button")
        expect(button).to_have_accessible_name(f"Out of stock ({RING.name})")
        expect(button).to_be_disabled()
        product_page.goto(RING.id)
        expect(product_page.stock).to_have_text("Out of stock")

    @pytest.mark.tags("TC-023", "P2")
    def test_guest_is_sent_to_login(self, catalog: CatalogPage, page: Page) -> None:
        """guests are sent to log in when adding to the cart"""
        catalog.goto()
        catalog.add_to_cart(LAMP.name)
        expect(page).to_have_url(re.compile(r"/login\?next=%2F"))
