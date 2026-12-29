"""Hand-written OpenAPI 3.1 description of the ShopLite JSON API."""
from __future__ import annotations

from typing import Any

_MONEY = {"type": "number", "minimum": 0}


def _object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "required": required or list(properties), "properties": properties}


_PRODUCT = _object(
    {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "category": {"type": "string"},
        "price": _MONEY,
        "stock": {"type": "integer"},
        "inStock": {"type": "boolean"},
        "rating": {"type": "number"},
        "description": {"type": "string"},
    }
)
_LINE = _object(
    {
        "productId": {"type": "string"},
        "name": {"type": "string"},
        "qty": {"type": "integer"},
        "unitPrice": _MONEY,
        "lineTotal": _MONEY,
    }
)
_CART = _object(
    {
        "items": {"type": "array", "items": _LINE},
        "itemCount": {"type": "integer"},
        "subtotal": _MONEY,
        "discount": _MONEY,
        "shipping": _MONEY,
        "tax": _MONEY,
        "total": _MONEY,
        "promo": {"type": ["string", "null"]},
    }
)
_ORDER = _object(
    {
        **_CART["properties"],
        "id": {"type": "string", "pattern": r"^ORD-\d+$"},
        "createdAt": {"type": "string", "format": "date-time"},
        "status": {"const": "confirmed"},
    },
    required=[
        "id",
        "createdAt",
        "status",
        "items",
        "subtotal",
        "discount",
        "shipping",
        "tax",
        "total",
        "shipTo",
        "cardLast4",
    ],
)


def _operation(summary: str, *statuses: int, auth: bool = False, **extra: Any) -> dict[str, Any]:
    operation: dict[str, Any] = {"summary": summary, "responses": {str(status): {} for status in statuses}, **extra}
    if auth:
        operation["security"] = [{"bearer": []}]
    return operation


OPENAPI: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "ShopLite API", "version": "1.0.0"},
    "components": {
        "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
        "schemas": {"product": _PRODUCT, "cart": _CART, "order": _ORDER},
    },
    "paths": {
        "/api/auth/login": {"post": _operation("Log in and receive a bearer token", 200, 401, 423)},
        "/api/users": {"post": _operation("Register a customer", 201, 400, 409)},
        "/api/products": {
            "get": _operation(
                "Search and filter products",
                200,
                parameters=[{"name": name, "in": "query"} for name in ("q", "category", "sort")],
            )
        },
        "/api/products/{id}": {"get": _operation("Get one product", 200, 404)},
        "/api/cart": {"get": _operation("Current cart with totals", 200, 401, auth=True)},
        "/api/cart/items": {"post": _operation("Add a product", 201, 400, 404, 409, auth=True)},
        "/api/cart/items/{productId}": {
            "patch": _operation("Change quantity (1-10)", 200, 400, 404, auth=True),
            "delete": _operation("Remove a line", 200, 404, auth=True),
        },
        "/api/cart/promo": {
            "post": _operation("Apply a promo code", 200, 400, auth=True),
            "delete": _operation("Remove the promo code", 200, auth=True),
        },
        "/api/orders": {
            "get": _operation("Order history", 200, auth=True),
            "post": _operation("Place an order from the cart", 201, 400, 402, 409, auth=True),
        },
        "/api/orders/{id}": {"get": _operation("One order", 200, 404, auth=True)},
    },
}
