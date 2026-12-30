"""Form and API input validation. Each function returns ``{field: message}``; empty means valid."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date

from verity_shop.faults import FaultRegistry

DECLINE_CARD = "4000000000000002"
"""Test card that always declines, mirroring how real payment sandboxes work."""

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}")
_EXPIRY = re.compile(r"(\d{2})\s*/\s*(\d{2})", re.ASCII)
_ZIP = re.compile(r"\d{5}", re.ASCII)
_LENIENT_ZIP = re.compile(r"\d{4,5}", re.ASCII)
_CARD = re.compile(r"\d{12,19}", re.ASCII)
_CVC = re.compile(r"\d{3,4}", re.ASCII)


def as_text(value: object) -> str:
    """Form and JSON values as trimmed text; missing values become an empty string."""
    return "" if value is None else str(value).strip()


def normalise_card(value: object) -> str:
    return re.sub(r"[\s-]", "", as_text(value))


def luhn_valid(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return len(digits) >= 12 and total % 10 == 0


def _expiry_error(value: str, today: date) -> str | None:
    match = _EXPIRY.fullmatch(value)
    if not match:
        return "Use the format MM/YY."
    month, year = int(match[1]), 2000 + int(match[2])
    if not 1 <= month <= 12:
        return "Use the format MM/YY."
    # A card is valid through the last day of its expiry month.
    if (year, month) < (today.year, today.month):
        return "This card has expired."
    return None


def validate_checkout(data: Mapping[str, object], faults: FaultRegistry, today: date | None = None) -> dict[str, str]:
    def value(key: str) -> str:
        return as_text(data.get(key))

    errors: dict[str, str] = {}
    if len(value("fullName")) < 2:
        errors["fullName"] = "Enter your full name."
    if not _EMAIL.fullmatch(value("email")):
        errors["email"] = "Enter a valid email address."
    if len(value("address")) < 5:
        errors["address"] = "Enter a street address."
    if len(value("city")) < 2:
        errors["city"] = "Enter a city."
    zip_rule = _LENIENT_ZIP if faults.is_on("zip-accepts-4-digits") else _ZIP
    if not zip_rule.fullmatch(value("zip")):
        errors["zip"] = "ZIP code must be 5 digits."
    card = normalise_card(data.get("cardNumber"))
    if not _CARD.fullmatch(card) or not luhn_valid(card):
        errors["cardNumber"] = "Enter a valid card number."
    if expiry_error := _expiry_error(value("expiry"), today or date.today()):
        errors["expiry"] = expiry_error
    if not _CVC.fullmatch(value("cvc")):
        errors["cvc"] = "CVC must be 3 or 4 digits."
    return errors


def validate_registration(name: str, email: str, password: str) -> dict[str, str]:
    errors: dict[str, str] = {}
    if len(name.strip()) < 2:
        errors["name"] = "Enter your name."
    if not _EMAIL.fullmatch(email.strip()):
        errors["email"] = "Enter a valid email address."
    if len(password) < 8 or not re.search(r"\d", password, re.ASCII):
        errors["password"] = "Password needs at least 8 characters and one number."
    return errors
