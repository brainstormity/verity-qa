"""JSON representations used by the API."""
from __future__ import annotations

from typing import Any

from verity_shop.store import Order, PricedLine, Product, Totals


def _number(value: float) -> float | int:
    """Writes whole numbers without a fraction (``204``, not ``204.0``), as JavaScript clients do."""
    return int(value) if value == int(value) else value


def _dollars(cents: int) -> float | int:
    return _number(cents / 100)


def product_json(product: Product) -> dict[str, Any]:
    return {
        "id": product.id,
        "name": product.name,
        "category": product.category,
        "price": _dollars(product.price_cents),
        "stock": product.stock,
        "inStock": product.stock > 0,
        "rating": _number(product.rating),
        "description": product.description,
    }


def _line_json(line: PricedLine) -> dict[str, Any]:
    return {
        "productId": line.product_id,
        "name": line.name,
        "qty": line.qty,
        "unitPrice": _dollars(line.unit_cents),
        "lineTotal": _dollars(line.line_cents),
    }


def _amounts_json(totals: Totals) -> dict[str, Any]:
    return {
        "subtotal": _dollars(totals.subtotal_cents),
        "discount": _dollars(totals.discount_cents),
        "shipping": _dollars(totals.shipping_cents),
        "tax": _dollars(totals.tax_cents),
        "total": _dollars(totals.total_cents),
        "promo": totals.promo,
    }


def cart_json(totals: Totals) -> dict[str, Any]:
    return {
        "items": [_line_json(line) for line in totals.lines],
        "itemCount": totals.item_count,
        **_amounts_json(totals),
    }


def order_json(order: Order) -> dict[str, Any]:
    ship = order.ship_to
    return {
        "id": order.id,
        "createdAt": order.created_at,
        "status": order.status,
        "items": [_line_json(line) for line in order.totals.lines],
        **_amounts_json(order.totals),
        "shipTo": {
            "fullName": ship.full_name,
            "email": ship.email,
            "address": ship.address,
            "city": ship.city,
            "zip": ship.zip,
        },
        "cardLast4": order.card_last4,
    }
