"""Test hooks: reset data and drive fault injection. Mounted only when ``SHOP_TEST_HOOKS=1``."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from verity_shop.context import body_fields, sessions_of, shop_of
from verity_shop.store import DEMO_PASSWORD

router = APIRouter()


@router.post("/__test/reset")
async def reset(request: Request) -> dict[str, Any]:
    shop_of(request).store.reset()
    sessions_of(request).clear()
    return {"ok": True, "demoPassword": DEMO_PASSWORD}


@router.get("/__faults")
async def list_faults(request: Request) -> dict[str, Any]:
    return {"faults": shop_of(request).faults.as_json()}


@router.put("/__faults/{fault_id}")
async def set_fault(request: Request, fault_id: str, body: Annotated[dict[str, Any], Depends(body_fields)]) -> Any:
    faults = shop_of(request).faults
    if not faults.set(fault_id, bool(body.get("enabled"))):
        return JSONResponse({"error": "Unknown fault."}, status_code=404)
    return {"faults": faults.as_json()}
