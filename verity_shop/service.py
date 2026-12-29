"""Catalog, cart and order rules, independent of HTTP."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from verity_shop.faults import FaultRegistry
from verity_shop.pricing import MAX_QTY, compute_totals
from verity_shop.store import Address, Cart, CartLine, Order, Product, Store, Totals, User
from verity_shop.validation import DECLINE_CARD, as_text, normalise_card, validate_checkout

_SORTERS: dict[str, tuple[Callable[[Product], Any], bool]] = {
    # sort option -> (key, reverse)
    "price-asc": (lambda p: p.price_cents, False),
    "price-desc": (lambda p: p.price_cents, True),
    "name-asc": (lambda p: p.name.casefold(), False),
    "rating": (lambda p: p.rating, True),
}


class CartError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class OrderError(Exception):
    def __init__(self, status: int, errors: dict[str, str]) -> None:
        super().__init__(str(errors))
        self.status = status
        self.errors = errors


def as_quantity(value: object) -> int:
    """Accepts whole numbers of at least 1 (also as numeric text, like the web form sends)."""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        number = 0.0
    if not number.is_integer() or number < 1:
        raise CartError(400, "Quantity must be a whole number of at least 1.")
    return int(number)


class Shop:
    def __init__(self, store: Store, faults: FaultRegistry) -> None:
        self.store = store
        self.faults = faults

    def search(self, query: str = "", category: str = "", sort: str = "featured") -> list[Product]:
        needle = query.strip()
        items = list(self.store.products.values())
        if needle:
            case_sensitive = self.faults.is_on("search-case-sensitive")

            def matches(product: Product) -> bool:
                haystack = f"{product.name} {product.description} {product.category}"
                return needle in haystack if case_sensitive else needle.lower() in haystack.lower()

            items = [p for p in items if matches(p)]
        if category:
            items = [p for p in items if p.category == category]
        if sort in _SORTERS:
            key, reverse = _SORTERS[sort]
            items.sort(key=key, reverse=reverse)
        return items

    def totals(self, cart: Cart) -> Totals:
        return compute_totals(cart, self.store.products, self.faults)

    def _check_limits(self, product: Product, qty: int) -> None:
        if qty > MAX_QTY and not self.faults.is_on("qty-limit-bypass"):
            raise CartError(400, f"You can buy at most {MAX_QTY} of each item.")
        if qty > product.stock:
            raise CartError(409, f"Only {product.stock} in stock.")

    def add_to_cart(self, user_id: str, product_id: str, qty: object) -> None:
        product = self.store.products.get(product_id)
        if product is None:
            raise CartError(404, "Product not found.")
        amount = as_quantity(qty)
        if product.stock == 0:
            raise CartError(409, "This product is out of stock.")
        cart = self.store.cart(user_id)
        line = cart.line(product_id)
        wanted = (line.qty if line else 0) + amount
        self._check_limits(product, wanted)
        if line:
            line.qty = wanted
        else:
            cart.lines.append(CartLine(product_id, wanted))

    def set_quantity(self, user_id: str, product_id: str, qty: object) -> None:
        line = self.store.cart(user_id).line(product_id)
        if line is None:
            raise CartError(404, "This item is not in your cart.")
        amount = as_quantity(qty)
        self._check_limits(self.store.products[product_id], amount)
        line.qty = amount

    def remove_from_cart(self, user_id: str, product_id: str) -> None:
        cart = self.store.cart(user_id)
        line = cart.line(product_id)
        if line is None:
            raise CartError(404, "This item is not in your cart.")
        cart.lines.remove(line)

    def place_order(self, user: User, data: Mapping[str, object]) -> Order:
        cart = self.store.cart(user.id)
        if not cart.lines:
            raise OrderError(409, {"cart": "Your cart is empty."})
        if errors := validate_checkout(data, self.faults):
            raise OrderError(400, errors)
        card = normalise_card(data.get("cardNumber"))
        if card == DECLINE_CARD:
            raise OrderError(402, {"payment": "Your card was declined. Try another card."})
        totals = self.totals(cart)
        order = Order(
            id=self.store.next_order_id(),
            user_id=user.id,
            created_at=datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            totals=totals,
            ship_to=Address(*(as_text(data.get(k)) for k in ("fullName", "email", "address", "city", "zip"))),
            card_last4=card[-4:],
        )
        for line in totals.lines:
            self.store.products[line.product_id].stock -= line.qty
        self.store.orders[order.id] = order
        self.store.carts[user.id] = Cart()
        return order

    def orders_for(self, user_id: str) -> list[Order]:
        """Newest first."""
        return [o for o in reversed(self.store.orders.values()) if o.user_id == user_id]
