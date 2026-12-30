"""Run configuration taken from the environment."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = ROOT / "tests"
SPECS_DIR = TESTS_DIR / "specs"


def base_url() -> str:
    """Address of the application under test."""
    return (os.environ.get("BASE_URL") or "http://127.0.0.1:5300").rstrip("/")


def run_dir() -> Path:
    """Where this run writes results, reports and evidence."""
    return Path(os.environ.get("RUN_DIR") or ROOT / "reports").resolve()


def retries() -> int:
    if value := os.environ.get("RETRIES"):
        return int(value)
    return 2 if os.environ.get("CI") else 1
