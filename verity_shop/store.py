"""In-memory data model and demo data. All money is held in integer cents."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field, replace
from typing import Literal

Role = Literal["customer", "admin"]


@dataclass
class Product:
    id: str
    name: str
    category: str
    price_cents: int
    stock: int
    rating: float
    description: str


@dataclass
class User:
    id: str
    name: str
    email: str
    password_hash: str
    locked: bool = False
    role: Role = "customer"

    @property
    def first_name(self) -> str:
        return self.name.split(" ")[0]


@dataclass
class CartLine:
    product_id: str
    qty: int


@dataclass
class Cart:
    lines: list[CartLine] = field(default_factory=list)
    promo: str | None = None

    def line(self, product_id: str) -> CartLine | None:
        return next((line for line in self.lines if line.product_id == product_id), None)


@dataclass(frozen=True)
class Address:
    full_name: str
    email: str
    address: str
    city: str
    zip: str


@dataclass(frozen=True)
class PricedLine:
    product_id: str
    name: str
    qty: int
    unit_cents: int
    line_cents: int


@dataclass(frozen=True)
class Totals:
    lines: tuple[PricedLine, ...]
    item_count: int
    subtotal_cents: int
    discount_cents: int
    shipping_cents: int
    tax_cents: int
    total_cents: int
    promo: str | None


@dataclass(frozen=True)
class Order:
    id: str
    user_id: str
    created_at: str
    totals: Totals
    ship_to: Address
    card_last4: str
    status: Literal["confirmed"] = "confirmed"


SEED_PRODUCTS: tuple[Product, ...] = (
    Product("p01", "Aurora Wireless Headphones", "Audio", 12999, 25, 4.6, "Over-ear headphones with active noise cancelling and 40-hour battery life."),
    Product("p02", "Pulse Bluetooth Speaker", "Audio", 4999, 40, 4.3, "Portable waterproof speaker with deep bass and a 12-hour battery."),
    Product("p03", "Echo Earbuds", "Audio", 7999, 60, 4.1, "True wireless earbuds with a pocket-sized charging case."),
    Product("p04", "Studio Monitor Headphones", "Audio", 19999, 8, 4.8, "Flat-response wired headphones for mixing and mastering."),
    Product("p05", "Stride Fitness Band", "Wearables", 5999, 35, 4.0, "Tracks steps, heart rate and sleep with a 7-day battery."),
    Product("p06", "Orbit Smartwatch", "Wearables", 24999, 15, 4.5, "AMOLED smartwatch with GPS, contactless payments and LTE."),
    Product("p07", "Trail GPS Watch", "Wearables", 32999, 5, 4.7, "Rugged outdoor watch with topographic maps and solar charging."),
    Product("p08", "Halo Smart Ring", "Wearables", 29999, 0, 4.2, "Titanium ring that tracks recovery and sleep quality."),
    Product("p09", "Lumen Desk Lamp", "Home", 3999, 50, 4.4, "Dimmable LED desk lamp with adjustable colour temperature."),
    Product("p10", "Breeze Air Purifier", "Home", 14999, 12, 4.3, "HEPA purifier for rooms up to 40 m², whisper-quiet at night."),
    Product("p11", "Nest Thermostat Mini", "Home", 8999, 22, 3.9, "Learns your schedule and cuts heating costs automatically."),
    Product("p12", "Glow Smart Bulb (2-pack)", "Home", 1999, 120, 4.1, "Colour smart bulbs that work with voice assistants."),
    Product("p13", "Volt USB-C Charger 65W", "Accessories", 3499, 80, 4.6, "Compact GaN charger that powers a laptop and a phone at once."),
    Product("p14", "Braided USB-C Cable", "Accessories", 1299, 200, 4.5, "Two-metre braided cable rated for 100 W charging."),
    Product("p15", "Shield Laptop Sleeve", "Accessories", 2999, 45, 4.2, "Water-resistant padded sleeve for 13-14 inch laptops."),
    Product("p16", "Pocket Power Bank", "Accessories", 4499, 30, 4.0, "10,000 mAh power bank with fast charging in both directions."),
)

DEMO_PASSWORD = "Passw0rd!"
"""Password of the fixed demo accounts, documented in the README and used by the test suite."""

# (id, name, email, locked, role)
_SEED_USERS: tuple[tuple[str, str, str, bool, Role], ...] = (
    ("u1", "Alex Customer", "customer@shop.test", False, "customer"),
    ("u2", "Lee Locked", "locked@shop.test", True, "customer"),
    ("u3", "Ada Admin", "admin@shop.test", False, "admin"),
)


def _scrypt(password: str, salt: str) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    return f"{salt}:{_scrypt(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, _, digest = stored.partition(":")
    return hmac.compare_digest(_scrypt(password, salt), bytes.fromhex(digest))


class Store:
    def __init__(self) -> None:
        self._seeded_hash = hash_password(DEMO_PASSWORD)
        self._user_seq = 100  # not reset, so a user id is never handed out twice
        self.reset()

    def reset(self) -> None:
        """Restores the seed data: products, demo accounts, no carts, no orders."""
        self.products = {p.id: replace(p) for p in SEED_PRODUCTS}
        self.users = {
            uid: User(uid, name, email, self._seeded_hash, locked, role)
            for uid, name, email, locked, role in _SEED_USERS
        }
        self.carts: dict[str, Cart] = {}
        self.orders: dict[str, Order] = {}
        self._order_seq = 1000

    def user_by_email(self, email: str) -> User | None:
        wanted = email.strip().lower()
        return next((user for user in self.users.values() if user.email == wanted), None)

    def check_credentials(self, email: str, password: str) -> User | None:
        """The matching account (which may be locked), or ``None`` for a wrong email or password."""
        user = self.user_by_email(email)
        return user if user and verify_password(password, user.password_hash) else None

    def create_user(self, name: str, email: str, password: str) -> User:
        self._user_seq += 1
        user = User(f"u{self._user_seq}", name.strip(), email.strip().lower(), hash_password(password))
        self.users[user.id] = user
        return user

    def cart(self, user_id: str) -> Cart:
        return self.carts.setdefault(user_id, Cart())

    def next_order_id(self) -> str:
        self._order_seq += 1
        return f"ORD-{self._order_seq}"

    def categories(self) -> list[str]:
        return sorted({p.category for p in self.products.values()})
