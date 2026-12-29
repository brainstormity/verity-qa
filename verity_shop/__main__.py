"""``python -m verity_shop``: serve ShopLite with uvicorn."""
from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from verity_shop.app import create_app


def load_env_file(path: Path) -> None:
    """Loads ``KEY=value`` lines from an optional .env file; real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def main() -> None:
    load_env_file(Path(__file__).resolve().parent.parent / ".env")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("SHOP_PORT", "5300"))
    test_hooks = os.environ.get("SHOP_TEST_HOOKS") == "1"
    app = create_app(test_hooks=test_hooks, faults=os.environ.get("SHOP_FAULTS"))
    enabled = ", ".join(app.state.shop.faults.enabled_ids()) or "none"
    print(
        f"ShopLite listening on http://{host}:{port} · test hooks {'on' if test_hooks else 'off'} · faults: {enabled}",
        flush=True,
    )
    uvicorn.run(app, host=host, port=port, log_level="warning", server_header=False)


if __name__ == "__main__":
    main()
