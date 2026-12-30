"""Runtime configuration from environment variables and an optional ``.env`` in the repository root."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
_ENV_LINE = re.compile(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$")


def load_dotenv(path: Path = ROOT / ".env", env: MutableMapping[str, str] = os.environ) -> None:
    """Loads ``KEY=value`` lines without overriding variables that are already set."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        if match := _ENV_LINE.match(line):
            key, value = match.groups()
            env.setdefault(key, re.sub(r"""^(['"])(.*)\1$""", r"\2", value))


def public_shop_url(base_url: str, public_url: str) -> str:
    """The shop as other devices reach it.

    The suite talks to the shop over loopback, but a link to 127.0.0.1 only works on this machine.
    When the dashboard has a network address (PUBLIC_URL) and the shop is local, use that host instead.
    """
    shop, public = urlsplit(base_url), urlsplit(public_url)
    if public.hostname and shop.hostname in {"127.0.0.1", "localhost", "0.0.0.0"}:
        netloc = public.hostname + (f":{shop.port}" if shop.port else "")
        return urlunsplit((shop.scheme, netloc, shop.path, "", "")).rstrip("/")
    return base_url


@dataclass(frozen=True)
class Config:
    data_dir: Path
    host: str = "127.0.0.1"
    port: int = 5310
    public_url: str = "http://127.0.0.1:5310"
    base_url: str = "http://127.0.0.1:5300"
    shop_public_url: str = ""  # address browsers use to open the shop; defaults to base_url
    qa_dir: Path = ROOT / "qa"
    tests_dir: Path = ROOT / "tests"
    keep_runs: int = 40
    password: str = ""
    linear_api_key: str = ""
    linear_team_key: str = ""
    linear_auto_sync: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Config:
        def get(key: str, default: str = "") -> str:
            return env.get(key) or default

        host = get("HOST", "127.0.0.1")
        port = int(get("DASHBOARD_PORT", "5310"))
        local_host = "127.0.0.1" if host == "0.0.0.0" else host
        return cls(
            host=host,
            port=port,
            public_url=get("PUBLIC_URL", f"http://{local_host}:{port}").rstrip("/"),
            base_url=(base_url := get("BASE_URL", "http://127.0.0.1:5300").rstrip("/")),
            shop_public_url=get("SHOP_PUBLIC_URL").rstrip("/") or public_shop_url(base_url, get("PUBLIC_URL")),
            data_dir=(ROOT / get("DATA_DIR", "data")).resolve(),
            tests_dir=(ROOT / get("TESTS_DIR", "tests")).resolve(),
            keep_runs=int(get("KEEP_RUNS", "40")),
            password=get("DASHBOARD_PASSWORD"),
            linear_api_key=get("LINEAR_API_KEY"),
            linear_team_key=get("LINEAR_TEAM_KEY"),
            linear_auto_sync=get("LINEAR_AUTO_SYNC", "1") == "1",
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "verity.db"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def explorer_dir(self) -> Path:
        return self.data_dir / "explorer"

    @property
    def generated_specs_dir(self) -> Path:
        return self.tests_dir / "specs" / "generated"

    def ensure_dirs(self) -> None:
        for directory in (self.data_dir, self.runs_dir, self.evidence_dir, self.explorer_dir):
            directory.mkdir(parents=True, exist_ok=True)
