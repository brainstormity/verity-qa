"""API contract models, mirroring the shop's OpenAPI description."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

Money = Annotated[float, Field(ge=0)]
ISO_TIMESTAMP = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?Z$"


class ContractModel(BaseModel):
    """Strict (no type coercion) with camelCase JSON names; extra fields are allowed."""

    model_config = ConfigDict(strict=True, alias_generator=to_camel)


class Product(ContractModel):
    id: str = Field(pattern=r"^p\d+$")
    name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    price: Money
    stock: int = Field(ge=0)
    in_stock: bool
    rating: float = Field(ge=0, le=5)
    description: str


class ProductList(ContractModel):
    items: list[Product]
    total: int


class CartLine(ContractModel):
    product_id: str
    name: str
    qty: int = Field(ge=1)
    unit_price: Money
    line_total: Money


class Cart(ContractModel):
    items: list[CartLine]
    item_count: int = Field(ge=0)
    subtotal: Money
    discount: Money
    shipping: Money
    tax: Money
    total: Money
    promo: str | None


class ShipTo(ContractModel):
    full_name: str
    email: str
    address: str
    city: str
    zip: str


class Order(ContractModel):
    id: str = Field(pattern=r"^ORD-\d+$")
    created_at: str = Field(pattern=ISO_TIMESTAMP)
    status: Literal["confirmed"]
    items: list[CartLine] = Field(min_length=1)
    subtotal: Money
    discount: Money
    shipping: Money
    tax: Money
    total: Money
    promo: str | None
    ship_to: ShipTo
    card_last4: str = Field(min_length=4, max_length=4)


class AuthUser(ContractModel):
    id: str
    name: str
    email: str
    role: Literal["customer", "admin"]


class Auth(ContractModel):
    token: str = Field(min_length=20)
    user: AuthUser


def contract_errors(model: type[ContractModel], data: object) -> list[str]:
    """Readable contract failures: every path that broke the model, empty when it matches."""
    try:
        model.model_validate(data)
    except ValidationError as error:
        return [f"{'.'.join(map(str, e['loc'])) or '(root)'}: {e['msg']}" for e in error.errors()]
    return []
