"""JSON API under ``/api``."""
from __future__ import annotations

import asyncio
import random
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from verity_shop.context import body_fields, current_user, sessions_of, shop_of
from verity_shop.openapi import OPENAPI
from verity_shop.pricing import PromoError, check_promo
from verity_shop.serializers import cart_json, order_json, product_json
from verity_shop.service import OrderError, Shop
from verity_shop.store import Cart, User
from verity_shop.validation import as_text, validate_registration

router = APIRouter(prefix="/api")


def api_user(request: Request) -> User:
    if user := current_user(request):
        return user
    raise HTTPException(401, "Authentication required.")


ApiUser = Annotated[User, Depends(api_user)]
Body = Annotated[dict[str, Any], Depends(body_fields)]


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _session_payload(request: Request, user: User) -> dict[str, Any]:
    return {
        "token": sessions_of(request).issue_token(user.id),
        "user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role},
    }


def _cart_of(shop: Shop, user: User) -> dict[str, Any]:
    return cart_json(shop.totals(shop.store.cart(user.id)))


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    return {"status": "ok", "faults": shop_of(request).faults.enabled_ids()}


@router.get("/openapi.json")
async def openapi_document() -> dict[str, Any]:
    return OPENAPI


@router.post("/auth/login")
async def login(request: Request, body: Body) -> Any:
    user = shop_of(request).store.check_credentials(str(body.get("email", "")), str(body.get("password", "")))
    if user is None:
        return _error(401, "Invalid email or password.")
    if user.locked:
        return _error(423, "This account is locked.")
    return _session_payload(request, user)


@router.post("/users")
async def register(request: Request, body: Body) -> JSONResponse:
    store = shop_of(request).store
    name, email, password = (str(body.get(key, "")) for key in ("name", "email", "password"))
    if errors := validate_registration(name, email, password):
        return JSONResponse({"errors": errors}, status_code=400)
    if store.user_by_email(email):
        return _error(409, "An account with this email already exists.")
    return JSONResponse(_session_payload(request, store.create_user(name, email, password)), status_code=201)


@router.get("/products")
async def products(request: Request, q: str = "", category: str = "", sort: str = "featured") -> dict[str, Any]:
    items = shop_of(request).search(q, category, sort)
    return {"items": [product_json(p) for p in items], "total": len(items)}


@router.get("/products/{product_id}")
async def product(request: Request, product_id: str) -> Any:
    found = shop_of(request).store.products.get(product_id)
    return product_json(found) if found else _error(404, "Product not found.")


@router.get("/cart")
async def cart(request: Request, user: ApiUser) -> dict[str, Any]:
    return _cart_of(shop_of(request), user)


@router.post("/cart/items")
async def add_item(request: Request, user: ApiUser, body: Body) -> JSONResponse:
    shop = shop_of(request)
    # Fault: a race in the web client path; roughly one call in three answers 6 s late.
    if (
        shop.faults.is_on("flaky-cart-badge")
        and request.headers.get("x-requested-with") == "shoplite-web"
        and random.random() < 0.34
    ):
        await asyncio.sleep(6)
    shop.add_to_cart(user.id, str(body.get("productId", "")), body.get("qty", 1))
    return JSONResponse(_cart_of(shop, user), status_code=201)


@router.patch("/cart/items/{product_id}")
async def set_quantity(request: Request, product_id: str, user: ApiUser, body: Body) -> dict[str, Any]:
    shop = shop_of(request)
    shop.set_quantity(user.id, product_id, body.get("qty"))
    return _cart_of(shop, user)


@router.delete("/cart/items/{product_id}")
async def remove_item(request: Request, product_id: str, user: ApiUser) -> dict[str, Any]:
    shop = shop_of(request)
    shop.remove_from_cart(user.id, product_id)
    return _cart_of(shop, user)


@router.post("/cart/promo")
async def apply_promo(request: Request, user: ApiUser, body: Body) -> Any:
    shop = shop_of(request)
    current = shop.store.cart(user.id)
    subtotal = shop.totals(Cart(current.lines)).subtotal_cents
    try:
        current.promo = check_promo(as_text(body.get("code")), subtotal, shop.faults).code
    except PromoError as error:
        return _error(400, str(error))
    return _cart_of(shop, user)


@router.delete("/cart/promo")
async def remove_promo(request: Request, user: ApiUser) -> dict[str, Any]:
    shop = shop_of(request)
    shop.store.cart(user.id).promo = None
    return _cart_of(shop, user)


@router.post("/orders")
async def place_order(request: Request, user: ApiUser, body: Body) -> JSONResponse:
    shop = shop_of(request)
    try:
        payload = order_json(shop.place_order(user, body))
    except OrderError as error:
        return JSONResponse({"errors": error.errors}, status_code=error.status)
    if shop.faults.is_on("orders-api-missing-total"):
        del payload["total"]
    return JSONResponse(payload, status_code=201)


@router.get("/orders")
async def order_history(request: Request, user: ApiUser) -> dict[str, Any]:
    items = [order_json(o) for o in shop_of(request).orders_for(user.id)]
    return {"items": items, "total": len(items)}


@router.get("/orders/{order_id}")
async def get_order(request: Request, order_id: str, user: ApiUser) -> Any:
    order = shop_of(request).store.orders.get(order_id)
    if order is None or order.user_id != user.id:
        return _error(404, "Order not found.")
    return order_json(order)
