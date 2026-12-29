"""Cart totals, limits, shipping, tax and promo codes."""
from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.api_client import Customer
from tests.data.shop import BULBS, CABLE, EARBUDS, HEADPHONES, LAMP, SPEAKER, fmt
from tests.pages import CartPage
from tests.support.recorder import step

TAX_PERCENT = 8


def tax_on(cents: int) -> int:
    return round(cents * TAX_PERCENT / 100)


@pytest.mark.tags("US-04")
@pytest.mark.usefixtures("authed_page")
class TestCart:
    """Cart"""

    @pytest.mark.tags("TC-030", "critical", "P1")
    def test_line_totals(self, customer: Customer, cart: CartPage) -> None:
        """line totals and subtotal are correct to the cent"""
        with step("seed 2 x headphones and 3 x cable through the API"):
            customer.api.seed_cart({HEADPHONES.id: 2, CABLE.id: 3})
        cart.goto()
        with step("each line total is unit price x quantity"):
            expect(cart.line_total(HEADPHONES.name)).to_have_text(fmt(HEADPHONES.cents * 2))
            expect(cart.line_total(CABLE.name)).to_have_text(fmt(CABLE.cents * 3))
        with step("subtotal is the sum of line totals"):
            expect(cart.subtotal).to_have_text(fmt(HEADPHONES.cents * 2 + CABLE.cents * 3))

    @pytest.mark.tags("TC-031", "P1")
    def test_quantity_change(self, customer: Customer, cart: CartPage, page: Page) -> None:
        """changing a quantity recalculates totals"""
        customer.api.seed_cart({LAMP.id: 1})
        cart.goto()
        navigations: list[object] = []
        page.on("framenavigated", navigations.append)
        cart.set_qty(LAMP.name, 4)
        subtotal = LAMP.cents * 4
        expect(cart.line_total(LAMP.name)).to_have_text(fmt(subtotal))
        expect(cart.subtotal).to_have_text(fmt(subtotal))
        expect(cart.total).to_have_text(fmt(subtotal + tax_on(subtotal)))
        cart.expect_cart_count(4)
        assert navigations == [], "totals should update without a page reload"

    @pytest.mark.tags("TC-032", "P2")
    def test_quantity_limit(self, customer: Customer, cart: CartPage) -> None:
        """quantity is limited to 10 per line"""
        customer.api.seed_cart({CABLE.id: 2})
        cart.goto()
        cart.set_qty(CABLE.name, 11)
        expect(cart.toast).to_have_text("You can buy at most 10 of each item.")
        expect(cart.qty_input(CABLE.name)).to_have_value("2")
        assert customer.api.set_qty(CABLE.id, 11).status_code == 400

    @pytest.mark.tags("TC-033", "P3")
    def test_remove_last_item(self, customer: Customer, cart: CartPage) -> None:
        """removing the last item shows the empty cart"""
        customer.api.seed_cart({BULBS.id: 1})
        cart.goto()
        cart.remove(BULBS.name)
        expect(cart.empty_state).to_contain_text("Your cart is empty.")
        cart.expect_cart_count(0)

    # Boundary value analysis around the $50.00 free-shipping threshold. The rule applies to the
    # subtotal after discounts, so a promo can push a cart back under the threshold.
    @pytest.mark.tags("TC-034", "P2")
    @pytest.mark.parametrize(
        ("label", "items", "promo", "shipping"),
        [
            pytest.param("$49.99, one cent below", {SPEAKER.id: 1}, None, "$5.99", id="below"),
            pytest.param("$51.96, above", {CABLE.id: 4}, None, "Free", id="above"),
            pytest.param(
                "$52.98 with SAVE10 ($47.68 after discount)",
                {LAMP.id: 1, CABLE.id: 1},
                "SAVE10",
                "$5.99",
                id="below-after-promo",
            ),
        ],
    )
    def test_shipping_threshold(
        self,
        customer: Customer,
        cart: CartPage,
        label: str,
        items: dict[str, int],
        promo: str | None,
        shipping: str,
    ) -> None:
        """shipping for a subtotal of {label}"""
        customer.api.seed_cart(items)
        if promo:
            assert customer.api.apply_promo(promo).is_success
        cart.goto()
        expect(cart.shipping).to_have_text(shipping)

    @pytest.mark.tags("TC-035", "P2")
    def test_tax_after_discount(self, customer: Customer, cart: CartPage) -> None:
        """tax is 8% of the discounted subtotal"""
        customer.api.seed_cart({HEADPHONES.id: 1})
        cart.goto()
        cart.use_promo("SAVE10")
        expect(cart.discount).to_be_visible()
        subtotal = cart.cents(cart.subtotal)
        discount = cart.cents(cart.discount)
        assert cart.cents(cart.tax) == tax_on(subtotal - discount)


@pytest.mark.tags("US-05")
class TestPromoCodes:
    """Promo codes"""

    @pytest.fixture(autouse=True)
    def seeded_cart(self, authed_page: Page, customer: Customer) -> None:
        customer.api.seed_cart({EARBUDS.id: 1})

    @pytest.mark.tags("TC-040", "P2")
    def test_save10(self, cart: CartPage) -> None:
        """SAVE10 takes 10% off"""
        cart.goto()
        cart.use_promo("save10")
        expect(cart.flash).to_have_text("Promo code SAVE10 applied.")
        expect(cart.discount).to_have_text(f"−{fmt(round(EARBUDS.cents * 0.1))}")

    @pytest.mark.tags("TC-041", "P3")
    def test_unknown_code(self, cart: CartPage) -> None:
        """unknown promo codes are refused"""
        cart.goto()
        cart.use_promo("NOPE123")
        expect(cart.flash).to_have_text("This promo code is not valid.")
        expect(cart.discount).to_have_count(0)

    @pytest.mark.tags("TC-042", "P1")
    def test_expired_code(self, cart: CartPage) -> None:
        """expired promo codes are refused"""
        cart.goto()
        cart.use_promo("EXPIRED20")
        expect(cart.flash).to_have_text("This promo code has expired.")
        expect(cart.discount).to_have_count(0)
