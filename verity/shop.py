"""Client for the application under test: health and the fault-injection hooks (``SHOP_TEST_HOOKS=1``)."""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote

import httpx

from .errors import NotFoundError, UnavailableError

HOOKS_HINT = "Fault injection is unavailable: start the shop with SHOP_TEST_HOOKS=1"
HEALTH_TTL_S = 10.0


@dataclass
class ShopFault:
    id: str
    title: str
    description: str
    area: str
    breaks: str
    detected_by: list[str]
    enabled: bool

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ShopFault:
        return cls(
            id=data["id"],
            title=data["title"],
            description=data.get("description", ""),
            area=data.get("area", ""),
            breaks=data.get("breaks") or data.get("requirement", ""),
            detected_by=data.get("detectedBy", []),
            enabled=bool(data.get("enabled")),
        )

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["detectedBy"] = data.pop("detected_by")
        return data


class ShopClient:
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url
        self._http = httpx.Client(base_url=base_url, timeout=5.0, transport=transport)
        self._health: tuple[float, dict[str, bool]] | None = None
        self._lock = threading.Lock()

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise UnavailableError(HOOKS_HINT) from error

    def list_faults(self) -> list[ShopFault]:
        data = self._call("GET", "/__faults")
        items = data["faults"] if isinstance(data, dict) else data
        return [ShopFault.from_json(item) for item in items]

    def active_faults(self) -> list[str]:
        return [fault.id for fault in self.list_faults() if fault.enabled]

    def fault(self, fault_id: str) -> ShopFault:
        for fault in self.list_faults():
            if fault.id == fault_id:
                return fault
        raise NotFoundError("Unknown fault")

    def set_fault(self, fault_id: str, enabled: bool) -> None:
        self.fault(fault_id)
        self._call("PUT", f"/__faults/{quote(fault_id, safe='')}", json={"enabled": enabled})

    def health(self) -> dict[str, bool]:
        """Reachability and hook availability, cached briefly because every page shows it."""
        with self._lock:
            if self._health and time.monotonic() - self._health[0] < HEALTH_TTL_S:
                return self._health[1]
            status = {"reachable": False, "testHooks": False}
            try:
                self._http.get("/api/health", timeout=2.0).raise_for_status()
                status["reachable"] = True
                self._http.get("/__faults", timeout=2.0).raise_for_status()
                status["testHooks"] = True
            except httpx.HTTPError:
                pass
            self._health = (time.monotonic(), status)
            return status

    def close(self) -> None:
        self._http.close()
