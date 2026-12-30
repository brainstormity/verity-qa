"""Typed client for the ShopLite JSON API.

Used by the API tests and to arrange state quickly for UI tests: seeding a cart through the
API is faster and less flaky than clicking.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from tests.data.checkout import valid_checkout
from tests.data.shop import Identity
from tests.schemas import Cart
from tests.support.checks import failure


class ShopApi:
    def __init__(self, client: httpx.Client, token: str | None = None) -> None:
        self._client = client
        self._token = token

    def with_token(self, token: str) -> ShopApi:
        return ShopApi(self._client, token)

    def request(self, method: str, url: str, json: object = None, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        return self._client.request(method, url, json=json, headers=headers, **kwargs)

    @staticmethod
    def _body(response: httpx.Response) -> Any:
        """The JSON of a response that must have succeeded."""
        if not response.is_success:
            raise failure(
                f"{response.request.method} {response.url} failed: {response.text}",
                expected="a 2xx status",
                received=response.status_code,
            )
        return response.json()

    def login(self, email: str, password: str) -> httpx.Response:
        return self.request("POST", "/api/auth/login", {"email": email, "password": password})

    def register(self, name: str, email: str, password: str) -> httpx.Response:
        return self.request("POST", "/api/users", {"name": name, "email": email, "password": password})

    def products(self, **params: str) -> httpx.Response:
        return self.request("GET", "/api/products", params=params or None)

    def cart(self) -> Cart:
        return Cart.model_validate(self._body(self.request("GET", "/api/cart")))

    def add_item(self, product_id: str, qty: int = 1) -> httpx.Response:
        return self.request("POST", "/api/cart/items", {"productId": product_id, "qty": qty})

    def seed_cart(self, items: Mapping[str, int]) -> Cart:
        """Adds ``{product_id: qty}`` and returns the resulting cart."""
        for product_id, qty in items.items():
            self._body(self.add_item(product_id, qty))
        return self.cart()

    def set_qty(self, product_id: str, qty: int) -> httpx.Response:
        return self.request("PATCH", f"/api/cart/items/{product_id}", {"qty": qty})

    def apply_promo(self, code: str) -> httpx.Response:
        return self.request("POST", "/api/cart/promo", {"code": code})

    def place_order(self, **overrides: str) -> httpx.Response:
        return self.request("POST", "/api/orders", valid_checkout() | overrides)

    def place_order_ok(self, **overrides: str) -> dict[str, Any]:
        """Places an order that must succeed. Contract checks belong to the contract test."""
        return self._body(self.place_order(**overrides))

    def orders(self) -> httpx.Response:
        return self.request("GET", "/api/orders")

    def order(self, order_id: str) -> httpx.Response:
        return self.request("GET", f"/api/orders/{order_id}")


@dataclass(frozen=True)
class Customer:
    """A freshly registered shopper."""

    identity: Identity
    api: ShopApi
    """API client authenticated as this customer."""
