"""Page Object Model.

Locators prefer user-facing roles and labels (what a user or screen reader perceives) and
fall back to ``data-testid`` for values with no accessible role.
"""
from tests.pages.accounts import LoginPage, RegisterPage
from tests.pages.cart import CartPage
from tests.pages.catalog import CatalogPage, ProductPage
from tests.pages.checkout import CheckoutPage, ConfirmationPage
from tests.pages.orders import OrdersPage

__all__ = [
    "CartPage",
    "CatalogPage",
    "CheckoutPage",
    "ConfirmationPage",
    "LoginPage",
    "OrdersPage",
    "ProductPage",
    "RegisterPage",
]
