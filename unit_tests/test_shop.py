"""Unit tests for ShopLite's pricing, validation and fault switching."""
from __future__ import annotations

from datetime import date

import pytest

from verity_shop.faults import FaultRegistry
from verity_shop.pricing import PromoError, check_promo, compute_totals
from verity_shop.store import Cart, CartLine, Store, Totals
from verity_shop.validation import luhn_valid, validate_checkout

TODAY = date(2026, 6, 15)
VALID_FORM = {
    "fullName": "A B",
    "email": "a@b.co",
    "address": "1 Main St",
    "city": "Austin",
    "zip": "78701",
    "cardNumber": "4242 4242 4242 4242",
    "expiry": "12/40",
    "cvc": "123",
}


@pytest.fixture(scope="module")
def store() -> Store:
    return Store()


@pytest.fixture
def faults() -> FaultRegistry:
    return FaultRegistry()


def totals(store: Store, faults: FaultRegistry, quantities: dict[str, int], promo: str | None = None) -> Totals:
    cart = Cart([CartLine(product_id, qty) for product_id, qty in quantities.items()], promo)
    return compute_totals(cart, store.products, faults)


class TestPricing:
    def test_line_totals_tax_and_shipping_are_exact_to_the_cent(self, store: Store, faults: FaultRegistry) -> None:
        result = totals(store, faults, {"p01": 2, "p14": 3})
        assert result.subtotal_cents == 25998 + 3897
        assert result.tax_cents == round(29895 * 0.08)
        assert result.shipping_cents == 0

    def test_shipping_is_charged_below_50_dollars_after_discounts(self, store: Store, faults: FaultRegistry) -> None:
        result = totals(store, faults, {"p09": 1, "p14": 1}, "SAVE10")
        assert result.discount_cents == 530
        assert result.shipping_cents == 599

    @pytest.mark.parametrize(("code", "subtotal"), [("EXPIRED20", 10000), ("WELCOME5", 2499), ("NOPE", 10000)])
    def test_promo_codes_outside_their_limits_are_refused(
        self, faults: FaultRegistry, code: str, subtotal: int
    ) -> None:
        with pytest.raises(PromoError):
            check_promo(code, subtotal, faults)

    def test_promo_codes_ignore_case_and_accept_the_minimum(self, faults: FaultRegistry) -> None:
        assert check_promo("welcome5", 2500, faults).code == "WELCOME5"

    def test_fault_injection_changes_behaviour_only_while_switched_on(
        self, store: Store, faults: FaultRegistry
    ) -> None:
        faults.set("cart-total-rounding", True)
        assert totals(store, faults, {"p01": 1}).subtotal_cents == 12900
        faults.set("cart-total-rounding", False)
        assert totals(store, faults, {"p01": 1}).subtotal_cents == 12999


class TestCheckoutValidation:
    def test_a_valid_form_is_accepted(self, faults: FaultRegistry) -> None:
        assert validate_checkout(VALID_FORM, faults, TODAY) == {}

    def test_luhn_check(self) -> None:
        assert luhn_valid("4242424242424242")
        assert not luhn_valid("4242424242424241")

    @pytest.mark.parametrize(
        ("field", "value"),
        [("zip", "1234"), ("expiry", "05/26"), ("expiry", "13/30"), ("expiry", "1230")],
    )
    def test_bad_zip_expired_card_and_malformed_expiry_are_rejected(
        self, faults: FaultRegistry, field: str, value: str
    ) -> None:
        assert field in validate_checkout({**VALID_FORM, field: value}, faults, TODAY)

    def test_a_card_is_valid_through_the_end_of_its_expiry_month(self, faults: FaultRegistry) -> None:
        assert "expiry" not in validate_checkout({**VALID_FORM, "expiry": "06/26"}, faults, TODAY)
