"""Test execution: suites, a one-at-a-time queue, live output, result ingestion and retention.

Each run spawns ``python -m pytest`` in its own process group. The pytest plugin
prints ``@@VERITY {json}`` progress lines and writes ``results.json`` to ``RUN_DIR``.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .config import ROOT, Config
from .db import Database
from .defects import ResultRecord, process_run
from .errors import VerityError
from .events import Hub
from .util import load_json, now_iso, parse_iso

log = logging.getLogger(__name__)

PROGRESS_PREFIX = "@@VERITY "
LOG_CAP = 3000
KILL_AFTER_S = 8.0
DEFAULT_PROJECTS = ("api", "chromium", "mobile")
PROJECTS = (*DEFAULT_PROJECTS, "firefox", "webkit")
# pytest exit codes that still mean "the session ran": all passed, some failed, nothing collected.
SESSION_EXIT_CODES = (0, 1, 5)


@dataclass(frozen=True)
class Suite:
    label: str
    description: str
    grep: str | None = None
    projects: tuple[str, ...] = ()
    path: str | None = None


SUITES: dict[str, Suite] = {
    "smoke": Suite("Smoke", "Critical paths on desktop, mobile and API (tag @smoke).", grep="@smoke"),
    "regression": Suite("Full regression", "Every automated test on every default project."),
    "e2e": Suite("End-to-end UI", "Browser journeys in tests/specs/e2e.", projects=("chromium",), path="specs/e2e"),
    "api": Suite("API", "Contract, functional and latency tests over HTTP.", projects=("api",)),
    "a11y": Suite("Accessibility", "axe-core WCAG 2.2 AA audits and keyboard checks.", "@a11y", ("chromium",)),
    "visual": Suite("Visual regression", "Screenshot comparison against approved baselines.", "@visual"),
    "performance": Suite("Performance", "Load-time and latency budgets.", "@perf"),
    "security": Suite("Security", "XSS, auth guards, open redirect, headers.", "@security"),
    "ai": Suite("AI checks", "Vision-model assertions (needs ANTHROPIC_API_KEY).", "@ai", ("chromium",)),
}


@dataclass
class RunRequest:
    suite: str
    grep: str | None = None
    projects: list[str] = field(default_factory=list)
    workers: int | None = None
    label: str | None = None
    trigger: str = "dashboard"


def grep_for_cases(case_ids: list[str]) -> str:
    """A ``--grep`` pattern selecting the tests tagged with any of the given ids."""
    return "|".join(rf"@{case_id}\b" for case_id in case_ids)


def build_args(request: RunRequest, tests_dir: Path) -> tuple[list[str], list[str]]:
    """Returns the pytest arguments for a request and the projects it will run on."""
    suite = SUITES.get(request.suite)
    if request.suite in ("custom", "rerun"):
        if not request.grep:
            raise VerityError("A grep pattern is required for custom runs")
    elif not suite:
        raise VerityError(f'Unknown suite "{request.suite}"')
    unknown = [p for p in request.projects if p not in PROJECTS]
    if unknown:
        raise VerityError(f"Unknown project: {', '.join(unknown)}")
    grep = request.grep or (suite.grep if suite else None)
    if grep:
        try:
            re.compile(grep)
        except re.error as error:
            raise VerityError(f"The grep pattern must be a valid regular expression: {error}") from error
    projects = list(request.projects or (suite.projects if suite else ()))

    target = tests_dir / suite.path if suite and suite.path else tests_dir
    args = [str(target.relative_to(ROOT) if target.is_relative_to(ROOT) else target)]
    for project in projects:
        args += ["--project", project]
    if grep:
        args.append(f"--grep={grep}")
    if request.workers and request.workers > 1:
        args += ["-n", str(min(request.workers, 8))]
    return args, projects or list(DEFAULT_PROJECTS)


@dataclass
class ActiveRun:
    id: int
    process: subprocess.Popen[str] | None = None
    cancelled: bool = False
    lines: deque[str] = field(default_factory=lambda: deque(maxlen=LOG_CAP))
    done: int = 0
    total: int = 0

    @property
    def progress(self) -> dict[str, int]:
        return {"done": self.done, "total": self.total}


class Runner:
    def __init__(self, db: Database, hub: Hub, config: Config, active_faults: Callable[[], list[str]]) -> None:
        self.db = db
        self.hub = hub
        self.config = config
        self._active_faults = active_faults
        self._queue: queue.Queue[tuple[int, RunRequest] | None] = queue.Queue()
        self._lock = threading.RLock()
        self._active: ActiveRun | None = None
        self._stopping = False
        self._worker: threading.Thread | None = None

    # ---------------------------------------------------------------- lifecycle
    def recover(self) -> None:
        """Runs left unfinished by a previous process can never complete."""
        self.db.run(
            "UPDATE runs SET status = 'error', error = 'Dashboard restarted during the run', finished_at = ? "
            "WHERE status IN ('running','queued')",
            now_iso(),
        )

    def start(self) -> None:
        self._worker = threading.Thread(target=self._work, name="runner", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
            if self._active and self._active.process:
                _kill_group(self._active.process, signal.SIGKILL)
        self._queue.put(None)
        if self._worker:
            self._worker.join(timeout=10)

    # ---------------------------------------------------------------- public API
    def run_dir(self, run_id: int) -> Path:
        return self.config.runs_dir / str(run_id)

    def submit(self, request: RunRequest) -> int:
        _, projects = build_args(request, self.config.tests_dir)  # validate before queueing
        if request.label:
            label = request.label
        elif request.suite == "custom":
            label = f"Custom: {request.grep}"
        elif request.suite == "rerun":
            label = "Re-run failures"
        else:
            label = SUITES[request.suite].label
        run_id = self.db.insert(
            "INSERT INTO runs(label, suite, grep, projects, status, trigger, started_at) "
            "VALUES(?,?,?,?, 'queued', ?, ?)",
            label,
            request.suite,
            request.grep,
            json.dumps(projects),
            request.trigger,
            now_iso(),
        )
        self._queue.put((run_id, request))
        self.hub.publish("runs", "queued", {"id": run_id})
        return run_id

    def cancel(self, run_id: int) -> bool:
        with self._lock:
            active = self._active
            if active and active.id == run_id:
                active.cancelled = True
                self.db.run("UPDATE runs SET status = 'cancelled' WHERE id = ?", run_id)
                if active.process:
                    _terminate(active.process)
                return True
            changed = self.db.run(
                "UPDATE runs SET status = 'cancelled', finished_at = ? WHERE id = ? AND status = 'queued'",
                now_iso(),
                run_id,
            )
        if changed:
            self.hub.publish(f"run:{run_id}", "done", {"status": "cancelled"})
        return bool(changed)

    def active(self) -> dict[str, Any] | None:
        with self._lock:
            return {"id": self._active.id, "progress": self._active.progress} if self._active else None

    def log(self, run_id: int) -> list[str]:
        with self._lock:
            if self._active and self._active.id == run_id:
                return list(self._active.lines)
        path = self.run_dir(run_id) / "run.log"
        if not path.is_file():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_CAP:]

    def follow(self, run_id: int, subscriber: Callable[[str, Any], None]) -> Callable[[], None]:
        """Subscribes to a run's events, first replaying the current state so no line is lost or repeated."""
        with self._lock:  # output is published under the same lock
            subscriber(
                "snapshot",
                {
                    "lines": self.log(run_id),
                    "progress": self._active.progress if self._active and self._active.id == run_id else None,
                },
            )
            unsubscribe = self.hub.subscribe(f"run:{run_id}", subscriber)
            run = self.db.get("SELECT status FROM runs WHERE id = ?", run_id)
            running = self._active and self._active.id == run_id
            if not running and (not run or run["status"] not in ("queued", "running")):
                subscriber("done", {"status": run["status"] if run else "missing"})
        return unsubscribe

    # ---------------------------------------------------------------- execution
    def _work(self) -> None:
        while (item := self._queue.get()) is not None and not self._stopping:
            run_id, request = item
            try:
                self._execute(run_id, request)
            except Exception as error:  # the worker must survive any single run
                log.exception("run %s failed", run_id)
                self.db.run(
                    "UPDATE runs SET status = 'error', error = ?, finished_at = ? WHERE id = ?",
                    str(error),
                    now_iso(),
                    run_id,
                )
            finally:
                with self._lock:
                    self._active = None
            run = self.db.get("SELECT status FROM runs WHERE id = ?", run_id)
            self.hub.publish(f"run:{run_id}", "done", run)
            self.hub.publish("runs", "finished", {"id": run_id})
            self._prune()

    def _execute(self, run_id: int, request: RunRequest) -> None:
        with self._lock:
            row = self.db.get("SELECT status FROM runs WHERE id = ?", run_id)
            if not row or row["status"] != "queued":
                return
            active = self._active = ActiveRun(run_id)
        directory = self.run_dir(run_id)
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)
        try:
            faults = self._active_faults()
        except VerityError:
            faults = []
        args, _ = build_args(request, self.config.tests_dir)
        with self._lock:
            if active.cancelled:
                self.db.run("UPDATE runs SET finished_at = ? WHERE id = ?", now_iso(), run_id)
                return
            self.db.run(
                "UPDATE runs SET status = 'running', started_at = ?, faults = ? WHERE id = ?",
                now_iso(),
                json.dumps(faults),
                run_id,
            )
        env = {
            **os.environ,
            "RUN_DIR": str(directory),
            "BASE_URL": self.config.base_url,
            "CI": "",
            "NO_COLOR": "1",
            "PYTHONUNBUFFERED": "1",
            **({"WORKERS": str(request.workers)} if request.workers else {}),
        }
        process = subprocess.Popen(
            [sys.executable, "-m", "pytest", *args],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        with self._lock:
            active.process = process
            if active.cancelled:
                _terminate(process)
        self.hub.publish(f"run:{run_id}", "status", {"status": "running", "command": f"pytest {' '.join(args)}"})

        with (directory / "run.log").open("w", encoding="utf-8") as log_file:
            reader = threading.Thread(target=self._read_output, args=(active, process, log_file), daemon=True)
            reader.start()
            exit_code = process.wait()
            reader.join(timeout=5)
            if reader.is_alive():  # a stray child still holds the pipe
                _kill_group(process, signal.SIGKILL)
                reader.join(timeout=5)
        self._finalize(run_id, exit_code)

    def _read_output(self, active: ActiveRun, process: subprocess.Popen[str], log_file: Any) -> None:
        assert process.stdout is not None
        for raw in process.stdout:
            text, marker, payload = raw.rstrip("\n").partition(PROGRESS_PREFIX)
            with self._lock:
                if marker:
                    self._on_progress(active, payload)
                if text.strip():
                    active.lines.append(text)
                    log_file.write(f"{text}\n")
                    log_file.flush()
                    self.hub.publish(f"run:{active.id}", "log", text)

    def _on_progress(self, active: ActiveRun, payload: str) -> None:
        try:
            event = json.loads(payload)
            kind = event["event"]
        except (ValueError, TypeError, KeyError):
            return
        if kind == "begin":
            active.total = event.get("total", 0)
        elif kind == "test":
            active.done, active.total = event.get("done", active.done), event.get("total", active.total)
        self.hub.publish(f"run:{active.id}", "progress", event)

    def _finalize(self, run_id: int, exit_code: int) -> None:
        current = self.db.get("SELECT status, faults FROM runs WHERE id = ?", run_id)
        assert current is not None
        cancelled = current["status"] == "cancelled"
        results_file = self.run_dir(run_id) / "results.json"
        if not results_file.is_file():
            self.db.run(
                "UPDATE runs SET status = ?, exit_code = ?, finished_at = ?, error = COALESCE(error, ?) WHERE id = ?",
                "cancelled" if cancelled else "error",
                exit_code,
                now_iso(),
                None if cancelled else "No results were produced (see the log)",
                run_id,
            )
            return
        try:
            data = json.loads(results_file.read_text(encoding="utf-8"))
            tests = [ResultRecord.model_validate(t) for t in data["tests"]]
            stats = data["stats"]
            duration = parse_iso(data["finishedAt"]) - parse_iso(data["startedAt"])
        except (ValueError, KeyError, TypeError, ValidationError) as error:
            raise VerityError(f"Unreadable results.json: {error}") from error

        with self.db.tx():
            for test in tests:
                self._insert_result(run_id, test)
        error = None
        if cancelled:
            status = "cancelled"
        elif stats["failed"]:
            status = "failed"
        elif exit_code not in SESSION_EXIT_CODES:
            status, error = "error", f"pytest exited with code {exit_code} (see the log)"
        elif not stats["total"]:
            status, error = "error", "No tests matched this selection"
        else:
            status = "passed"
        self.db.run(
            "UPDATE runs SET status = ?, error = ?, exit_code = ?, finished_at = ?, total = ?, passed = ?, "
            "failed = ?, flaky = ?, skipped = ?, duration_ms = ? WHERE id = ?",
            status,
            error,
            exit_code,
            now_iso(),
            stats["total"],
            stats["passed"],
            stats["failed"],
            stats["flaky"],
            stats["skipped"],
            round(duration.total_seconds() * 1000),
            run_id,
        )
        if status != "cancelled":
            process_run(
                self.db,
                run_id,
                tests,
                load_json(current["faults"], []),
                self.config.base_url,
                self.config.data_dir,
            )

    def _insert_result(self, run_id: int, test: ResultRecord) -> None:
        error = test.error
        attachments = [
            {
                "name": a.name,
                "contentType": a.content_type,
                "path": Path(os.path.relpath(a.path, self.config.data_dir)).as_posix(),
            }
            for a in test.attachments
        ]
        self.db.run(
            "INSERT INTO results(run_id, key, title, title_path, file, line, project, test_case_ids, story_ids, tags, "
            "outcome, duration_ms, retries, error_message, error_stack, error_location, steps, attachments, "
            "annotations) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            run_id,
            test.key,
            test.title,
            json.dumps(test.title_path),
            test.file,
            test.line,
            test.project,
            json.dumps(test.test_case_ids),
            json.dumps(test.story_ids),
            json.dumps(test.tags),
            test.outcome,
            round(test.duration_ms),
            test.retries,
            error.message if error else None,
            error.stack if error else None,
            error.location if error else None,
            json.dumps(test.steps),
            json.dumps(attachments),
            json.dumps([a.model_dump(exclude_none=True) for a in test.annotations]),
        )

    def _prune(self) -> None:
        """Keeps the newest runs; defects hold their own copies of evidence."""
        old = self.db.all(
            "SELECT id FROM runs WHERE status NOT IN ('queued','running') ORDER BY id DESC LIMIT -1 OFFSET ?",
            self.config.keep_runs,
        )
        for run in old:
            shutil.rmtree(self.run_dir(run["id"]), ignore_errors=True)
            self.db.run("DELETE FROM runs WHERE id = ?", run["id"])


def _kill_group(process: subprocess.Popen[str], sig: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, sig)


def _terminate(process: subprocess.Popen[str]) -> None:
    """Asks the process group to stop, and forces it if it does not."""
    _kill_group(process, signal.SIGTERM)
    timer = threading.Timer(KILL_AFTER_S, lambda: process.poll() is None and _kill_group(process, signal.SIGKILL))
    timer.daemon = True
    timer.start()


class NightlyScheduler:
    """Optional nightly run, configured in Settings."""

    DEFAULT: dict[str, Any] = {"enabled": False, "hour": 2, "suite": "regression"}

    def __init__(self, db: Database, runner: Runner, interval_s: float = 60.0) -> None:
        self.db = db
        self.runner = runner
        self.interval_s = interval_s
        self._stop = threading.Event()

    def settings(self) -> dict[str, Any]:
        return self.db.setting("schedule", self.DEFAULT)

    def tick(self, now: datetime) -> int | None:
        """Starts today's scheduled run if it is due. Returns the run id."""
        schedule = self.settings()
        today = now.date().isoformat()
        if not schedule["enabled"] or now.hour != schedule["hour"] or self.db.setting("schedule_last", "") == today:
            return None
        self.db.set_setting("schedule_last", today)
        suite = schedule["suite"]
        label = f"Nightly {SUITES[suite].label if suite in SUITES else suite}"
        return self.runner.submit(RunRequest(suite=suite, label=label, trigger="schedule"))

    def start(self) -> None:
        threading.Thread(target=self._work, name="scheduler", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _work(self) -> None:
        while not self._stop.wait(self.interval_s):
            try:
                self.tick(datetime.now())
            except VerityError:
                log.exception("scheduled run could not start")
