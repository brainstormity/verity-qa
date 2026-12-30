"""Checkout, payment and order history."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, Route, expect

from tests.api_client import Customer
from tests.data.checkout import INVALID_CARDS, INVALID_ZIPS, Cards, InvalidPayment, valid_checkout
from tests.data.shop import BULBS, CABLE, EARBUDS, HEADPHONES, LAMP, SPEAKER
from tests.pages import CartPage, CatalogPage, CheckoutPage, ConfirmationPage, OrdersPage
from tests.support.recorder import step

ORDERS_API = "**/api/orders"


@pytest.mark.tags("US-06")
class TestCheckout:
    """Checkout"""

    @pytest.mark.tags("TC-050", "US-07", "smoke", "critical", "mobile", "P1")
    @pytest.mark.usefixtures("authed_page")
    def test_purchase_end_to_end(
        self,
        catalog: CatalogPage,
        cart: CartPage,
        checkout: CheckoutPage,
        confirmation: ConfirmationPage,
        page: Page,
    ) -> None:
        """complete a purchase end to end"""
        with step("add two products from the catalog"):
            catalog.goto()
            catalog.add_to_cart(HEADPHONES.name)
            catalog.expect_cart_count(1)
            catalog.add_to_cart(CABLE.name)
            catalog.expect_cart_count(2)
        with step("review the cart and continue to checkout"):
            cart.goto()
            expect(cart.lines).to_have_count(2)
            cart_total = cart.total.inner_text()
            cart.checkout.click()
            expect(page).to_have_url("/checkout")
            expect(checkout.place_order).to_contain_text(cart_total)
        with step("enter shipping and card details and place the order"):
            checkout.fill(valid_checkout())
            checkout.submit()
        with step("confirmation shows the order number and the charged total"):
            expect(confirmation.heading).to_be_visible()
            expect(confirmation.order_id).to_have_text(re.compile(r"^ORD-\d+$"))
            expect(confirmation.total).to_have_text(cart_total)
            confirmation.expect_cart_count(0)

    class TestValidation:
        """validation"""

        @pytest.fixture(autouse=True)
        def open_checkout(self, authed_page: Page, customer: Customer, checkout: CheckoutPage) -> None:
            customer.api.seed_cart({LAMP.id: 1})
            checkout.goto()

        @pytest.mark.tags("TC-051", "P1")
        def test_empty_form(self, checkout: CheckoutPage) -> None:
            """empty checkout shows an error summary"""
            checkout.fill({"fullName": "", "email": ""})
            checkout.submit()
            expect(checkout.error_summary).to_contain_text("Please fix 8 problems")
            for field in checkout.fields:
                expect(checkout.field_error(field), f"inline error for {field}").to_be_visible()

        @pytest.mark.tags("TC-052", "P2")
        @pytest.mark.parametrize(("zip_code", "why"), INVALID_ZIPS, ids=["short", "long", "letter", "empty"])
        def test_invalid_zip(self, checkout: CheckoutPage, zip_code: str, why: str) -> None:
            """ZIP rejected when {why}"""
            checkout.fill(valid_checkout() | {"zip": zip_code})
            checkout.submit()
            expect(checkout.field_error("zip")).to_have_text("ZIP code must be 5 digits.")
            expect(checkout.zip).to_have_attribute("aria-invalid", "true")

        @pytest.mark.tags("TC-053", "P2")
        @pytest.mark.parametrize(
            ("case", "why"),
            [(case, case.why) for case in INVALID_CARDS],
            ids=["luhn", "expired", "month-13", "short-cvc"],
        )
        def test_invalid_payment(self, checkout: CheckoutPage, case: InvalidPayment, why: str) -> None:
            """payment rejected when {why}"""
            checkout.fill(valid_checkout() | {case.field: case.value})
            checkout.submit()
            expect(checkout.field_error(case.field)).to_have_text(case.message)


@pytest.mark.tags("US-07")
@pytest.mark.usefixtures("authed_page")
class TestPayment:
    """Payment"""

    @pytest.mark.tags("TC-060", "P1")
    def test_declined_card(self, customer: Customer, checkout: CheckoutPage) -> None:
        """a declined card keeps the cart"""
        customer.api.seed_cart({EARBUDS.id: 2})
        checkout.goto()
        checkout.fill(valid_checkout() | {"cardNumber": Cards.DECLINED})
        checkout.submit()
        expect(checkout.error_summary).to_contain_text("Your card was declined.")
        assert [(line.product_id, line.qty) for line in customer.api.cart().items] == [(EARBUDS.id, 2)]

    @pytest.mark.tags("TC-061", "P1")
    def test_charged_total(
        self, customer: Customer, checkout: CheckoutPage, confirmation: ConfirmationPage
    ) -> None:
        """charged total equals the cart total"""
        seeded = customer.api.seed_cart({SPEAKER.id: 1, BULBS.id: 2})
        checkout.goto()
        checkout.fill(valid_checkout())
        checkout.submit()
        expect(confirmation.total).to_have_text(f"${seeded.total:.2f}")


@pytest.mark.tags("US-08")
@pytest.mark.usefixtures("authed_page")
class TestOrderHistory:
    """Order history"""

    @pytest.mark.tags("TC-070", "P2")
    def test_placed_order_is_listed(self, customer: Customer, orders: OrdersPage) -> None:
        """a placed order appears in the order history"""
        customer.api.seed_cart({LAMP.id: 1})
        order = customer.api.place_order_ok()
        assert "total" in order, "the order returned by the API has a total"
        orders.goto()
        expect(orders.rows).to_have_count(1)
        expect(orders.rows.first).to_contain_text(order["id"])
        expect(orders.rows.first.get_by_test_id("order-row-total")).to_have_text(f"${order['total']:.2f}")

    @pytest.mark.tags("TC-071", "P3")
    def test_empty_history(self, orders: OrdersPage) -> None:
        """order history empty state"""
        orders.goto()
        expect(orders.empty).to_contain_text("You have no orders yet.")

    @pytest.mark.tags("TC-072", "P2")
    def test_api_error_recovery(self, orders: OrdersPage, page: Page) -> None:
        """order history recovers from an API error"""
        calls: list[str] = []

        def fail_first(route: Route) -> None:
            calls.append(route.request.url)
            if len(calls) == 1:
                route.fulfill(status=500, json={"error": "boom"})
            else:
                route.continue_()

        page.route(ORDERS_API, fail_first)
        orders.goto()
        expect(orders.error).to_contain_text("couldn’t load your orders")
        orders.retry.click()
        expect(orders.empty).to_be_visible()
        assert len(calls) == 2

    @pytest.mark.tags("TC-073", "P3")
    def test_loading_state(self, orders: OrdersPage, page: Page) -> None:
        """order history shows a loading state"""
        held: list[Route] = []
        page.route(ORDERS_API, held.append)  # keep the request pending until the test releases it
        orders.goto()
        expect(orders.loading).to_be_visible()
        assert len(held) == 1, "one request for the order history"
        held[0].continue_()
        expect(orders.empty).to_be_visible()
        expect(orders.loading).to_be_hidden()
