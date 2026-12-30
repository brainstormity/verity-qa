"""``python -m verity``: serve the dashboard."""

from __future__ import annotations

import logging

import uvicorn

from .config import Config, load_dotenv
from .llm import ai_enabled
from .services import Dashboard
from .web import create_app


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = Config.from_env()
    dashboard = Dashboard(config)
    print(
        f"Verity QA dashboard on http://{config.host}:{config.port} · testing {config.base_url} · "
        f"AI {'on' if ai_enabled() else 'off'} · Linear {'on' if dashboard.linear.configured else 'off'}",
        flush=True,
    )
    if dashboard.qa_issues.errors:
        print(f"QA model errors: {dashboard.qa_issues.errors}", flush=True)
    uvicorn.run(
        create_app(dashboard),
        host=config.host,
        port=config.port,
        log_level="warning",
        timeout_graceful_shutdown=3,  # open event streams must not block shutdown
    )


if __name__ == "__main__":
    main()
