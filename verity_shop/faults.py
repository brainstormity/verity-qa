"""Fault injection registry.

Each fault is a deliberate, switchable product defect. They exist so the test suite can be
proven effective: switch a fault on and the suite must catch it (a red result and a logged
defect); switch it off ("the fix ships") and the re-test must pass, which verifies and
closes the defect.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Fault:
    id: str
    area: str
    title: str
    description: str
    breaks: str
    """Requirement the fault breaks, used for traceability in docs and the dashboard."""
    detected_by: tuple[str, ...]
    """Test cases expected to fail while the fault is on (the fault-detection matrix)."""


FAULTS: tuple[Fault, ...] = (
    Fault(
        "cart-total-rounding",
        "Cart",
        "Line totals drop the cents",
        "Line totals use the whole-dollar part of the unit price, so $19.99 x 2 shows $38.00.",
        "US-04",
        ("TC-030", "TC-031", "TC-034", "TC-040", "TC-043", "TC-120"),
    ),
    Fault(
        "search-case-sensitive",
        "Catalog",
        "Search is case-sensitive",
        'Searching "HEADPHONES" finds nothing although "Headphones" exists.',
        "US-02",
        ("TC-011", "TC-015"),
    ),
    Fault(
        "promo-expired-accepted",
        "Cart",
        "Expired promo codes are accepted",
        "EXPIRED20 applies a 20% discount instead of being rejected.",
        "US-05",
        ("TC-042",),
    ),
    Fault(
        "zip-accepts-4-digits",
        "Checkout",
        "ZIP validation accepts 4 digits",
        "A 4-digit ZIP passes validation; orders ship to incomplete addresses.",
        "US-06",
        ("TC-052",),
    ),
    Fault(
        "email-label-missing",
        "Accessibility",
        "Checkout email field has no label",
        "The email input loses its <label>, so screen readers announce an unnamed field.",
        "US-09",
        ("TC-082",),
    ),
    Fault(
        "slow-catalog",
        "Performance",
        "Catalog responds slowly",
        "The catalog page waits 2.5 s before responding, breaking the load-time budget.",
        "US-10",
        ("TC-090",),
    ),
    Fault(
        "flaky-cart-badge",
        "Catalog",
        "Cart badge sometimes updates late",
        'About one time in three the cart badge updates 6 s after "Add to cart" (a race condition).',
        "US-03",
        ("TC-020", "TC-021", "TC-050"),
    ),
    Fault(
        "orders-api-missing-total",
        "API",
        "Order API omits the total",
        'POST /api/orders returns an order without the "total" field, breaking the API contract.',
        "US-08",
        ("TC-074", "TC-070"),
    ),
    Fault(
        "qty-limit-bypass",
        "Cart",
        "Quantity limit not enforced",
        "The cart accepts quantities above the maximum of 10 per line.",
        "US-04",
        ("TC-032",),
    ),
)

_KNOWN_IDS = frozenset(fault.id for fault in FAULTS)


class FaultRegistry:
    """Which faults are currently switched on."""

    def __init__(self, spec: str | None = None) -> None:
        """``spec`` is a comma separated list of fault ids (``SHOP_FAULTS``); unknown ids are ignored."""
        self._active = {part.strip() for part in (spec or "").split(",")} & _KNOWN_IDS

    def is_on(self, fault_id: str) -> bool:
        return fault_id in self._active

    def set(self, fault_id: str, enabled: bool) -> bool:
        """Switches a fault; returns ``False`` when the id is unknown."""
        if fault_id not in _KNOWN_IDS:
            return False
        if enabled:
            self._active.add(fault_id)
        else:
            self._active.discard(fault_id)
        return True

    def enabled_ids(self) -> list[str]:
        return [fault.id for fault in FAULTS if fault.id in self._active]

    def as_json(self) -> list[dict[str, object]]:
        return [
            {
                "id": fault.id,
                "area": fault.area,
                "title": fault.title,
                "description": fault.description,
                "breaks": fault.breaks,
                "detectedBy": list(fault.detected_by),
                "enabled": fault.id in self._active,
            }
            for fault in FAULTS
        ]
