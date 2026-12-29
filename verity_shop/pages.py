"""Server-rendered HTML pages."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader

from verity_shop.context import body_fields, current_user, session_of, shop_of
from verity_shop.pricing import MAX_QTY, PromoError, check_promo, money
from verity_shop.service import OrderError
from verity_shop.sessions import Flash
from verity_shop.store import Cart, User
from verity_shop.validation import as_text, validate_registration

router = APIRouter()

SORTS = (
    ("featured", "Featured"),
    ("price-asc", "Price: low to high"),
    ("price-desc", "Price: high to low"),
    ("name-asc", "Name: A to Z"),
    ("rating", "Top rated"),
)


def _encode_component(value: str) -> str:
    """Same escaping as JavaScript's ``encodeURIComponent``."""
    return quote(value, safe="!'()*-._~")


templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=True,
    trim_blocks=True,
    lstrip_blocks=True,
)
templates.filters["money"] = money
templates.filters["component"] = _encode_component
templates.globals.update(MAX_QTY=MAX_QTY, SORTS=SORTS)


def render(request: Request, template: str, status: int = 200, **context: Any) -> HTMLResponse:
    """Renders a page inside the layout, with the header state of the current visitor."""
    shop = shop_of(request)
    user = current_user(request)
    cart_count = shop.totals(shop.store.cart(user.id)).item_count if user else 0
    html = templates.get_template(template).render(
        user=user, cart_count=cart_count, flash=session_of(request).take_flash(), **context
    )
    return HTMLResponse(html, status_code=status)


def not_found(request: Request) -> HTMLResponse:
    return render(request, "not_found.html", 404)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=302)


def login_redirect(request: Request) -> RedirectResponse:
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return redirect(f"/login?next={_encode_component(target)}")


def _sign_in(request: Request, user: User, greeting: str) -> None:
    session = session_of(request)
    session.user_id = user.id
    session.flash = Flash("success", greeting)


def _checkout_page(
    request: Request,
    user: User,
    *,
    values: dict[str, Any],
    errors: dict[str, str] | None = None,
    status: int = 200,
) -> HTMLResponse:
    shop = shop_of(request)
    return render(
        request,
        "checkout.html",
        status,
        totals=shop.totals(shop.store.cart(user.id)),
        errors=errors or {},
        values=values,
        email_label_missing=shop.faults.is_on("email-label-missing"),
    )


@router.get("/")
async def catalog(request: Request, q: str = "", category: str = "", sort: str = "featured") -> Response:
    shop = shop_of(request)
    if shop.faults.is_on("slow-catalog"):
        await asyncio.sleep(2.5)
    return render(
        request,
        "catalog.html",
        products=shop.search(q, category, sort),
        q=q,
        category=category,
        sort=sort,
        categories=shop.store.categories(),
    )


@router.get("/products/{product_id}")
async def product_page(request: Request, product_id: str) -> Response:
    product = shop_of(request).store.products.get(product_id)
    return render(request, "product.html", product=product) if product else not_found(request)


@router.get("/login")
async def login_form(request: Request) -> Response:
    if current_user(request):
        return redirect("/")
    return render(request, "login.html", error=None, email="", next=request.query_params.get("next", "/"))


@router.post("/login")
async def login(request: Request) -> Response:
    fields = await body_fields(request)
    email, password = str(fields.get("email", "")), str(fields.get("password", ""))
    wanted = str(fields.get("next", "/"))
    safe_next = wanted if wanted.startswith("/") and not wanted.startswith("//") else "/"

    def failed(message: str, status: int) -> Response:
        return render(request, "login.html", status, error=message, email=email, next=safe_next)

    if not email or not password:
        return failed("Enter your email and password.", 400)
    user = shop_of(request).store.check_credentials(email, password)
    if user is None:
        return failed("Invalid email or password.", 401)
    if user.locked:
        return failed("This account is locked. Contact support.", 423)
    _sign_in(request, user, f"Welcome back, {user.first_name}!")
    return redirect(safe_next)


@router.get("/register")
async def register_form(request: Request) -> Response:
    return render(request, "register.html", errors={}, values={})


@router.post("/register")
async def register(request: Request) -> Response:
    store = shop_of(request).store
    fields = await body_fields(request)
    name, email, password = (str(fields.get(key, "")) for key in ("name", "email", "password"))
    errors = validate_registration(name, email, password)
    if "email" not in errors and store.user_by_email(email):
        errors["email"] = "An account with this email already exists."
    if errors:
        return render(request, "register.html", 400, errors=errors, values={"name": name, "email": email})
    _sign_in(request, store.create_user(name, email, password), "Your account is ready.")
    return redirect("/")


@router.post("/logout")
async def logout(request: Request) -> Response:
    session = session_of(request)
    session.user_id = None
    session.flash = Flash("success", "You have been logged out.")
    return redirect("/")


@router.get("/cart")
async def cart_page(request: Request) -> Response:
    if not (user := current_user(request)):
        return login_redirect(request)
    shop = shop_of(request)
    cart = shop.store.cart(user.id)
    return render(request, "cart.html", totals=shop.totals(cart), promo_input=cart.promo or "")


@router.post("/cart/promo")
async def cart_promo(request: Request) -> Response:
    if not (user := current_user(request)):
        return login_redirect(request)
    shop = shop_of(request)
    cart = shop.store.cart(user.id)
    code = as_text((await body_fields(request)).get("code"))
    session = session_of(request)
    if not code:
        cart.promo = None
        session.flash = Flash("success", "Promo code removed.")
    else:
        try:
            promo = check_promo(code, shop.totals(Cart(cart.lines)).subtotal_cents, shop.faults)
        except PromoError as error:
            session.flash = Flash("error", str(error))
        else:
            cart.promo = promo.code
            session.flash = Flash("success", f"Promo code {promo.code} applied.")
    return redirect("/cart")


@router.get("/checkout")
async def checkout_form(request: Request) -> Response:
    if not (user := current_user(request)):
        return login_redirect(request)
    shop = shop_of(request)
    cart = shop.store.cart(user.id)
    if not cart.lines:
        return redirect("/cart")
    return _checkout_page(request, user, values={"fullName": user.name, "email": user.email})


@router.post("/checkout")
async def checkout(request: Request) -> Response:
    if not (user := current_user(request)):
        return login_redirect(request)
    shop = shop_of(request)
    fields = await body_fields(request)
    try:
        order = shop.place_order(user, fields)
    except OrderError as error:
        if "cart" in error.errors:
            return redirect("/cart")
        return _checkout_page(request, user, values=fields, errors=error.errors, status=error.status)
    return redirect(f"/orders/{order.id}/confirmation")


@router.get("/orders")
async def orders_page(request: Request) -> Response:
    return render(request, "orders.html") if current_user(request) else login_redirect(request)


@router.get("/orders/{order_id}/confirmation")
async def confirmation(request: Request, order_id: str) -> Response:
    if not (user := current_user(request)):
        return login_redirect(request)
    order = shop_of(request).store.orders.get(order_id)
    if order is None or order.user_id != user.id:
        return not_found(request)
    return render(request, "confirmation.html", order=order)
