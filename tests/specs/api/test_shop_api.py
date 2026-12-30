"""HTTP-level contract, functional and latency tests (no browser)."""
from __future__ import annotations

import json
import math
import time

import pytest

from tests.api_client import Customer, ShopApi
from tests.data.shop import CABLE, DEMO_CUSTOMER, DEMO_LOCKED, HEADPHONES, LAMP, RING
from tests.schemas import Auth, Cart, Order, Product, ProductList, contract_errors
from tests.support.recorder import annotate, attach, step


@pytest.mark.tags("US-01", "api")
class TestAuthApi:
    """Auth API"""

    @pytest.mark.tags("TC-007", "smoke", "P1")
    def test_token_and_error_codes(self, api: ShopApi) -> None:
        """auth API returns a token and the right error codes"""
        ok = api.login(DEMO_CUSTOMER.email, DEMO_CUSTOMER.password)
        assert ok.status_code == 200
        assert contract_errors(Auth, ok.json()) == []

        wrong = api.login(DEMO_CUSTOMER.email, "nope-nope-1")
        assert wrong.status_code == 401
        assert wrong.json() == {"error": "Invalid email or password."}

        locked = api.login(DEMO_LOCKED.email, DEMO_LOCKED.password)
        assert locked.status_code == 423


@pytest.mark.tags("US-02", "api")
class TestProductsApi:
    """Products API"""

    @pytest.mark.tags("TC-015", "P2")
    def test_search_filter_and_schema(self, api: ShopApi) -> None:
        """products API search, filter and schema"""
        with step("full list matches the schema"):
            response = api.products()
            assert response.status_code == 200
            body = response.json()
            assert contract_errors(ProductList, body) == []
            assert body["total"] == len(body["items"])
        with step("keyword search"):
            found = api.products(q="usb-c").json()
            assert sorted(item["id"] for item in found["items"]) == ["p13", "p14"]
        with step("category filter and price sort"):
            items = api.products(category="Home", sort="price-asc").json()["items"]
            assert {item["category"] for item in items} == {"Home"}
            prices = [item["price"] for item in items]
            assert prices == sorted(prices)
        with step("single product and 404"):
            one = api.request("GET", f"/api/products/{HEADPHONES.id}")
            assert contract_errors(Product, one.json()) == []
            assert api.request("GET", "/api/products/p999").status_code == 404


@pytest.mark.tags("US-03", "US-04", "api")
class TestCartApi:
    """Cart API"""

    @pytest.mark.tags("TC-024", "P2")
    def test_add_to_cart_validation(self, customer: Customer) -> None:
        """cart API validates add-to-cart requests"""
        assert customer.api.add_item("p999").status_code == 404
        assert customer.api.add_item(RING.id).status_code == 409
        assert customer.api.add_item(LAMP.id, 0).status_code == 400
        good = customer.api.add_item(LAMP.id, 2)
        assert good.status_code == 201
        assert contract_errors(Cart, good.json()) == []

    @pytest.mark.tags("TC-032", "P2")
    def test_quantity_limit(self, customer: Customer) -> None:
        """cart API refuses more than 10 of an item"""
        customer.api.seed_cart({CABLE.id: 10})
        response = customer.api.add_item(CABLE.id)
        assert response.status_code == 400
        assert customer.api.cart().items[0].qty == 10

    # Boundary values for WELCOME5 (minimum subtotal $25.00): $12.99 is refused, $25.98 accepted.
    @pytest.mark.tags("TC-043", "US-05", "P3")
    def test_welcome5_minimum_subtotal(self, customer: Customer) -> None:
        """WELCOME5 minimum subtotal"""
        customer.api.seed_cart({CABLE.id: 1})  # $12.99
        below = customer.api.apply_promo("WELCOME5")
        assert below.status_code == 400
        assert "at least $25.00" in below.json()["error"]
        customer.api.seed_cart({CABLE.id: 1})  # $25.98
        at = customer.api.apply_promo("WELCOME5")
        assert at.status_code == 200
        assert at.json()["discount"] == 5


@pytest.mark.tags("US-08", "api")
class TestOrdersApi:
    """Orders API"""

    @pytest.mark.tags("TC-074", "critical", "P1")
    def test_contract(self, customer: Customer) -> None:
        """orders API matches its contract"""
        customer.api.seed_cart({HEADPHONES.id: 1, CABLE.id: 2})
        created = customer.api.place_order()
        assert created.status_code == 201
        order = created.json()
        with step("POST /api/orders response matches the order schema"):
            assert contract_errors(Order, order) == [], "contract violations"
        with step("totals add up"):
            assert order["subtotal"] == pytest.approx(sum(i["lineTotal"] for i in order["items"]), abs=0.005)
            expected = order["subtotal"] - order["discount"] + order["shipping"] + order["tax"]
            assert order["total"] == pytest.approx(expected, abs=0.005)
        with step("GET /api/orders/{id} returns the same order"):
            fetched = customer.api.order(order["id"]).json()
            assert contract_errors(Order, fetched) == []
            assert fetched["id"] == order["id"]
        with step("the cart is empty after ordering"):
            assert len(customer.api.cart().items) == 0

    @pytest.mark.tags("TC-075", "US-11", "P1")
    def test_authorization(self, api: ShopApi, customer: Customer) -> None:
        """orders API authorization"""
        assert api.orders().status_code == 401, "no token"
        customer.api.seed_cart({LAMP.id: 1})
        order = customer.api.place_order_ok()
        other = api.login(DEMO_CUSTOMER.email, DEMO_CUSTOMER.password)
        other_api = api.with_token(other.json()["token"])
        assert other_api.order(order["id"]).status_code == 404, "another customer's order"
        assert api.with_token("forged-token").orders().status_code == 401

    @pytest.mark.tags("TC-074", "P2")
    def test_empty_cart(self, customer: Customer) -> None:
        """empty cart cannot be ordered"""
        assert customer.api.place_order().status_code == 409


@pytest.mark.tags("US-10", "api", "perf")
class TestApiPerformance:
    """API performance"""

    @pytest.mark.tags("TC-091", "P3")
    def test_products_latency(self, api: ShopApi) -> None:
        """products API p95 latency"""
        samples: list[float] = []
        for i in range(30):
            started = time.perf_counter()
            response = api.products(q="watch" if i % 2 else "")
            assert response.is_success
            samples.append((time.perf_counter() - started) * 1000)
        samples.sort()
        p95 = samples[math.ceil(len(samples) * 0.95) - 1]
        p50 = samples[len(samples) // 2]
        attach("latency.json", json.dumps({"p50": p50, "p95": p95, "samples": samples}, indent=2), "application/json")
        annotate("metric", f"p50 {p50:.1f} ms, p95 {p95:.1f} ms")
        assert p95 < 300, "p95 latency (ms)"
