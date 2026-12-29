"""AI-assisted checks. Skipped without an Anthropic API key."""
from __future__ import annotations

import pytest
from playwright.sync_api import Page

from tests.ai_assert import expect_ai
from tests.api_client import Customer
from tests.data.shop import HEADPHONES
from tests.pages import CartPage
from verity.llm import ai_enabled

pytestmark = [
    pytest.mark.tags("ai"),
    pytest.mark.skipif(not ai_enabled(), reason="AI checks need ANTHROPIC_API_KEY"),
]


class TestAiChecks:
    """AI-assisted checks"""

    @pytest.mark.tags("TC-120", "US-04", "P3")
    @pytest.mark.usefixtures("authed_page")
    def test_cart_summary(self, customer: Customer, cart: CartPage, page: Page) -> None:
        """AI visual check of the cart summary"""
        customer.api.seed_cart({HEADPHONES.id: 1})
        cart.goto()
        expect_ai(
            page,
            'The cart contains exactly one line, "Aurora Wireless Headphones" at $129.99, and the order summary '
            "shows a tax line and a total that is larger than the subtotal.",
        )
