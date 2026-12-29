"""Controller-side reporting: session checks, progress lines and results.json."""
from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from tests.support.settings import base_url, run_dir

OUTCOMES = ("passed", "failed", "flaky", "skipped")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class RunReporter:
    """Registered only in the controller process (or the only process without xdist)."""

    def __init__(self, config: pytest.Config) -> None:
        self.config = config
        self.started_at = _now()
        self.records: dict[str, dict[str, Any]] = {}
        self.total: int | None = None
        self.rerunning: set[str] = set()
        self.interrupted = False

    # -- lifecycle -------------------------------------------------------

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionstart(self) -> None:
        """Fails fast if the application is down, then resets its data to a known state."""
        if self.config.option.collectonly:
            return
        shutil.rmtree(run_dir() / "artifacts", ignore_errors=True)
        with httpx.Client(base_url=base_url(), timeout=10) as client:
            try:
                client.get("/api/health").raise_for_status()
                reset = client.post("/__test/reset")
                if reset.status_code != 404:
                    reset.raise_for_status()
            except httpx.HTTPError as error:
                self._emit("end", status="failed", stats=self._write("failed"))
                pytest.exit(
                    f"Application under test is not reachable at {base_url()} ({error}). "
                    'Start it with "python -m verity_shop".',
                    returncode=1,
                )
        if reset.status_code == 404:
            self._print("[setup] Test hooks are off; running against existing data.")

    def pytest_keyboard_interrupt(self) -> None:
        self.interrupted = True

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if self.config.option.collectonly:
            return
        filtered = any(self.config.getoption(name) for name in ("grep", "grep_invert", "project"))
        if exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and filtered:
            session.exitstatus = exitstatus = pytest.ExitCode.OK
        self._begin(0)
        failed = exitstatus != pytest.ExitCode.OK or any(r["outcome"] == "failed" for r in self.records.values())
        status = "interrupted" if self.interrupted else "failed" if failed else "passed"
        stats = self._write(status)
        self._emit("end", status=status, stats=stats)

    # -- progress --------------------------------------------------------

    @pytest.hookimpl(wrapper=True)
    def pytest_report_teststatus(self) -> Any:
        """Drops pytest's progress dots in quiet mode; the @@VERITY lines report progress."""
        category, letter, word = yield
        return category, letter if self.config.option.verbose > 0 else "", word

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        if not self.config.option.collectonly:
            self._begin(len(session.items))

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: object, ids: list[str]) -> None:
        self._begin(len(ids))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # An attempt that will be rerun is marked "rerun"; its (passing) teardown is not final.
        if report.outcome == "rerun":
            self.rerunning.add(report.nodeid)
        if report.when == "teardown":
            if report.nodeid in self.rerunning:
                self.rerunning.discard(report.nodeid)
            elif record := getattr(report, "verity", None):
                self._finished(record)
        elif report.when not in ("setup", "call"):
            self._finished(self._crash_record(report))

    def _begin(self, total: int) -> None:
        if self.total is None:
            self.total = total
            self._emit("begin", total=total)

    def _finished(self, record: dict[str, Any]) -> None:
        self.records[record["key"]] = record
        self._emit(
            "test",
            done=len(self.records),
            total=self.total,
            title=record["title"],
            project=record["project"],
            outcome=record["outcome"],
            ids=record["testCaseIds"],
        )

    @staticmethod
    def _crash_record(report: pytest.TestReport) -> dict[str, Any]:
        """A test whose xdist worker died has no recording of its own."""
        return {
            "key": report.nodeid,
            "title": report.nodeid,
            "titlePath": [report.nodeid],
            "file": report.fspath.removeprefix("tests/"),
            "line": 0,
            "project": "",
            "tags": [],
            "testCaseIds": [],
            "storyIds": [],
            "outcome": "failed",
            "durationMs": 0,
            "retries": 0,
            "error": {"message": str(report.longrepr)[:4000]},
            "steps": [],
            "attachments": [],
            "annotations": [],
        }

    # -- output ----------------------------------------------------------

    def _write(self, status: str) -> dict[str, int]:
        tests = list(self.records.values())
        stats = {"total": len(tests)} | {o: sum(t["outcome"] == o for t in tests) for o in OUTCOMES}
        results = {
            "startedAt": self.started_at,
            "finishedAt": _now(),
            "status": status,
            "baseURL": base_url(),
            "projects": list(dict.fromkeys(t["project"] for t in tests)),
            "stats": stats,
            "tests": tests,
        }
        target = run_dir() / "results.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        draft = target.with_suffix(".tmp")
        draft.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        draft.replace(target)
        return stats

    def _emit(self, event: str, **data: object) -> None:
        self._print(f"@@VERITY {json.dumps({'event': event, **data})}")

    def _print(self, line: str) -> None:
        """Writes a whole line, even in the middle of pytest's progress dots."""
        terminal = self.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is None:
            print(line, flush=True)
            return
        writer = terminal._tw
        if writer.width_of_current_line:
            writer.line()
        writer.line(line)
        writer.flush()
