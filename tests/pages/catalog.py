"""Catalog and product pages."""
from __future__ import annotations

from playwright.sync_api import Locator, Page

from tests.data.shop import to_cents
from tests.pages.base import BasePage
from tests.support.recorder import action


class CatalogPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.search = page.get_by_role("searchbox", name="Search products")
        self.category = page.get_by_label("Category")
        self.sort = page.get_by_label("Sort by")
        self.apply = page.get_by_role("button", name="Apply")
        self.cards = page.get_by_test_id("product-card")
        self.result_count = page.get_by_test_id("result-count")
        self.empty_state = page.get_by_test_id("empty-results")
        self.clear_filters = page.get_by_role("link", name="Clear filters")

    @action("Open the catalog {query}")
    def goto(self, query: str = "") -> None:
        self.page.goto(f"/{query}")

    def card(self, name: str) -> Locator:
        return self.cards.filter(has=self.page.get_by_role("heading", name=name, exact=True))

    def add_button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=f"Add to cart ({name})")

    @action("Add {name} to the cart")
    def add_to_cart(self, name: str) -> None:
        self.add_button(name).click()

    @action("Apply the filters")
    def apply_filters(self) -> None:
        # Waits for the reload so that reading the results afterwards sees the new page.
        with self.page.expect_navigation():
            self.apply.click()

    @action("Search for {term}")
    def search_for(self, term: str) -> None:
        self.search.fill(term)
        self.apply_filters()

    def names(self) -> list[str]:
        return self.cards.get_by_role("heading").all_inner_texts()

    def prices_cents(self) -> list[int]:
        return [to_cents(text) for text in self.cards.get_by_test_id("price").all_inner_texts()]


class ProductPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.heading = page.get_by_role("heading", level=1)
        self.qty = page.get_by_label("Quantity")
        self.add = page.get_by_role("button", name="Add to cart")
        self.stock = page.get_by_test_id("stock")

    @action("Open product {product_id}")
    def goto(self, product_id: str) -> None:
        self.page.goto(f"/products/{product_id}")

    @action("Add {qty} to the cart")
    def add_quantity(self, qty: int) -> None:
        self.qty.select_option(str(qty))
        self.add.click()
