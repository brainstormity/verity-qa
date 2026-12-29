"""Prices, promo codes and totals, computed in integer cents."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from verity_shop.faults import FaultRegistry
from verity_shop.store import Cart, PricedLine, Product, Totals

TAX_PERCENT = 8
FREE_SHIPPING_THRESHOLD_CENTS = 5000
SHIPPING_CENTS = 599
MAX_QTY = 10


@dataclass(frozen=True)
class Promo:
    code: str
    kind: Literal["percent", "fixed"]
    value: int
    min_subtotal_cents: int = 0
    expired: bool = False


PROMOS: tuple[Promo, ...] = (
    Promo("SAVE10", "percent", 10),
    Promo("WELCOME5", "fixed", 500, min_subtotal_cents=2500),
    Promo("EXPIRED20", "percent", 20, expired=True),
)


class PromoError(ValueError):
    """A promo code that cannot be applied; the message is shown to the customer."""


def money(cents: int) -> str:
    return f"${cents / 100:.2f}"


def percent_of(cents: int, percent: int) -> int:
    """Rounds half up using integer arithmetic only."""
    return (cents * percent + 50) // 100


def check_promo(code: str, subtotal_cents: int, faults: FaultRegistry) -> Promo:
    """Returns the promo for ``code`` or raises :class:`PromoError`."""
    wanted = code.strip().upper()
    promo = next((p for p in PROMOS if p.code == wanted), None)
    if promo is None:
        raise PromoError("This promo code is not valid.")
    if promo.expired and not faults.is_on("promo-expired-accepted"):
        raise PromoError("This promo code has expired.")
    if subtotal_cents < promo.min_subtotal_cents:
        raise PromoError(f"This code needs a subtotal of at least {money(promo.min_subtotal_cents)}.")
    return promo


def line_cents(unit_cents: int, qty: int, faults: FaultRegistry) -> int:
    # Fault: drops the cents of the unit price before multiplying.
    if faults.is_on("cart-total-rounding"):
        return unit_cents // 100 * 100 * qty
    return unit_cents * qty


def compute_totals(cart: Cart, products: Mapping[str, Product], faults: FaultRegistry) -> Totals:
    lines = tuple(
        PricedLine(p.id, p.name, line.qty, p.price_cents, line_cents(p.price_cents, line.qty, faults))
        for line in cart.lines
        if (p := products.get(line.product_id)) is not None
    )
    subtotal = sum(line.line_cents for line in lines)
    discount, applied = 0, None
    if cart.promo:
        try:
            promo = check_promo(cart.promo, subtotal, faults)
        except PromoError:
            pass  # A stored code that no longer qualifies simply gives no discount.
        else:
            applied = promo.code
            discount = percent_of(subtotal, promo.value) if promo.kind == "percent" else min(promo.value, subtotal)
    after_discount = subtotal - discount
    shipping = 0 if not lines or after_discount >= FREE_SHIPPING_THRESHOLD_CENTS else SHIPPING_CENTS
    tax = percent_of(after_discount, TAX_PERCENT)
    return Totals(
        lines=lines,
        item_count=sum(line.qty for line in lines),
        subtotal_cents=subtotal,
        discount_cents=discount,
        shipping_cents=shipping,
        tax_cents=tax,
        total_cents=after_discount + shipping + tax,
        promo=applied,
    )
