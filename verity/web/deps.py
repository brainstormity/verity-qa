"""Shared request dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from ..services import Dashboard


def _dashboard(request: Request) -> Dashboard:
    return request.app.state.dashboard


DashboardDep = Annotated[Dashboard, Depends(_dashboard)]
