"""Run artefacts, defect evidence and explorer screenshots under ``/files``."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ..errors import NotFoundError
from .deps import DashboardDep

router = APIRouter(include_in_schema=False)
# Only artefact folders are public; the database next to them is not.
PUBLIC_DIRS = ("runs", "evidence", "explorer")
MEDIA_TYPES = {".webm": "video/webm", ".zip": "application/zip", ".log": "text/plain; charset=utf-8"}


def resolve_artefact(data_dir: Path, relative: str) -> Path:
    """Maps a URL path to a file inside a public folder, refusing anything that escapes it."""
    try:
        target = (data_dir / relative).resolve()
        if target.is_dir():
            target = (target / "index.html").resolve()
    except (OSError, ValueError) as error:
        raise NotFoundError("File not found") from error
    roots = [(data_dir / name).resolve() for name in PUBLIC_DIRS]
    if not any(target.is_relative_to(root) for root in roots) or not target.is_file():
        raise NotFoundError("File not found")
    return target


@router.get("/files/{path:path}")
def artefact(path: str, app: DashboardDep):
    target = resolve_artefact(app.config.data_dir, path)
    headers = {"X-Content-Type-Options": "nosniff"}
    is_report = target.name == "index.html" and target.parent.name == "html"
    if target.suffix in (".html", ".htm", ".svg", ".xhtml") and not is_report:
        # Attachments can contain markup captured from the application under test: render it without an origin.
        headers["Content-Security-Policy"] = "sandbox"
    return FileResponse(target, media_type=MEDIA_TYPES.get(target.suffix), headers=headers)
