"""Suite arguments, scheduling and one real pytest subprocess feeding the defect engine."""

import json
import time
from datetime import datetime
from pathlib import Path

import pytest

from verity.config import Config
from verity.db import Database
from verity.defects import get_defect, list_defects
from verity.errors import VerityError
from verity.events import Hub
from verity.runner import NightlyScheduler, Runner, RunRequest, build_args, grep_for_cases

# A stand-in for the real plugin: same options, progress lines and results.json.
FAKE_PLUGIN = """
import json, os
from pathlib import Path

records = []

def pytest_addoption(parser):
    parser.addoption("--project", action="append", default=[])
    parser.addoption("--grep")

def pytest_runtest_logreport(report):
    if report.when != "call":
        return
    failed = report.failed
    records.append({
        "key": "api::" + report.nodeid, "title": "totals add up", "project": "api",
        "tags": ["@TC-030", "@critical"], "testCaseIds": ["TC-030"], "storyIds": ["US-04"],
        "outcome": "failed" if failed else "passed", "durationMs": 5,
        "error": {"message": "Expected: 2\\nReceived: 3"} if failed else None,
        "attachments": [{"name": "log", "contentType": "text/plain", "path": str(evidence())}] if failed else [],
    })
    print("@@VERITY " + json.dumps({"event": "test", "done": len(records), "total": 1}), flush=True)

def evidence():
    path = Path(os.environ["RUN_DIR"]) / "artifacts" / "evidence.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("boom")
    return path

def pytest_sessionstart():
    print("@@VERITY " + json.dumps({"event": "begin", "total": 1}), flush=True)

def pytest_sessionfinish():
    failed = sum(r["outcome"] == "failed" for r in records)
    stats = {"total": len(records), "passed": len(records) - failed, "failed": failed, "flaky": 0, "skipped": 0}
    Path(os.environ["RUN_DIR"], "results.json").write_text(json.dumps({
        "startedAt": "2026-01-01T00:00:00.000Z", "finishedAt": "2026-01-01T00:00:02.000Z",
        "stats": stats, "tests": records,
    }))
"""


def test_suites_become_pytest_arguments(tmp_path):
    args, projects = build_args(RunRequest("a11y", workers=3), tmp_path)
    assert args == [str(tmp_path), "--project", "chromium", "--grep=@a11y", "-n", "3"]
    assert projects == ["chromium"]

    args, projects = build_args(RunRequest("e2e"), tmp_path)
    assert args[0] == str(tmp_path / "specs" / "e2e")
    assert build_args(RunRequest("regression"), tmp_path) == ([str(tmp_path)], ["api", "chromium", "mobile"])
    assert build_args(RunRequest("custom", grep="@TC-030", projects=["mobile"]), tmp_path)[0][1:] == [
        "--project",
        "mobile",
        "--grep=@TC-030",
    ]


@pytest.mark.parametrize(
    ("request_", "message"),
    [
        (RunRequest("nope"), "Unknown suite"),
        (RunRequest("custom"), "grep pattern is required"),
        (RunRequest("custom", grep="("), "valid regular expression"),
        (RunRequest("smoke", projects=["--evil"]), "Unknown project"),
    ],
)
def test_invalid_requests_are_rejected_before_queueing(tmp_path, request_, message):
    with pytest.raises(VerityError, match=message):
        build_args(request_, tmp_path)


def test_rerun_pattern_selects_whole_ids():
    assert grep_for_cases(["TC-030", "TC-042"]) == r"@TC-030\b|@TC-042\b"


@pytest.fixture
def setup(tmp_path):
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "conftest.py").write_text(FAKE_PLUGIN)
    (suite / "test_cart.py").write_text(
        "import os\ndef test_totals():\n    print('computing')\n"
        f"    assert os.path.exists({str(tmp_path / 'fixed')!r})\n"
    )
    config = Config(data_dir=tmp_path / "data", tests_dir=suite, keep_runs=2)
    config.ensure_dirs()
    db = Database(config.db_path)
    runner = Runner(db, Hub(), config, lambda: ["cart-total-rounding"])
    runner.start()
    yield tmp_path, db, runner
    runner.stop()
    db.close()


def finished(runner: Runner, run_id: int) -> dict:
    events: list[tuple[str, object]] = []
    unsubscribe = runner.follow(run_id, lambda event, data: events.append((event, data)))
    deadline = time.monotonic() + 60
    while not any(event == "done" for event, _ in events):
        assert time.monotonic() < deadline, f"run did not finish: {runner.log(run_id)}"
        time.sleep(0.05)
    unsubscribe()
    return runner.db.get("SELECT * FROM runs WHERE id = ?", run_id)


def test_a_run_streams_output_ingests_results_and_drives_the_defect_lifecycle(setup):
    tmp_path, db, runner = setup
    run = finished(runner, runner.submit(RunRequest("smoke")))
    assert (run["status"], run["total"], run["failed"], run["duration_ms"]) == ("failed", 1, 1, 2000)
    assert json.loads(run["faults"]) == ["cart-total-rounding"]
    assert any("assert" in line for line in runner.log(run["id"]))
    [defect] = list_defects(db)
    assert get_defect(db, defect["id"])["evidence"][0]["path"] == "evidence/DEF-001/run-1/evidence.txt"

    db.run("UPDATE defects SET status = 'Fixed' WHERE id = ?", defect["id"])
    (tmp_path / "fixed").touch()
    assert finished(runner, runner.submit(RunRequest("rerun", grep="@TC-030")))["status"] == "passed"
    assert get_defect(db, defect["id"])["status"] == "Verified"

    finished(runner, runner.submit(RunRequest("regression")))
    assert [r["id"] for r in db.all("SELECT id FROM runs ORDER BY id")] == [2, 3], "only KEEP_RUNS are retained"
    assert not runner.run_dir(1).exists()
    assert Path(runner.config.data_dir, "evidence/DEF-001/run-1/evidence.txt").is_file()


def test_a_running_suite_can_be_cancelled(setup):
    tmp_path, db, runner = setup
    (tmp_path / "suite" / "test_cart.py").write_text("import time\ndef test_slow():\n    time.sleep(60)\n")
    run_id = runner.submit(RunRequest("smoke"))
    queued = runner.submit(RunRequest("smoke"))
    assert runner.cancel(queued)
    deadline = time.monotonic() + 30
    while not (runner.active() and runner.active()["progress"]["total"]):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert runner.cancel(run_id)
    assert finished(runner, run_id)["status"] == "cancelled"
    assert finished(runner, queued)["status"] == "cancelled"
    assert list_defects(db) == []


def test_the_nightly_run_starts_once_in_its_hour(tmp_path):
    config = Config(data_dir=tmp_path, tests_dir=tmp_path)
    db = Database(config.db_path)
    scheduler = NightlyScheduler(db, Runner(db, Hub(), config, list))
    at_two, at_three = datetime(2026, 1, 1, 2, 30), datetime(2026, 1, 1, 3, 0)
    assert scheduler.tick(at_two) is None, "disabled by default"
    db.set_setting("schedule", {"enabled": True, "hour": 2, "suite": "smoke"})
    assert scheduler.tick(at_three) is None
    run_id = scheduler.tick(at_two)
    assert db.get("SELECT label, trigger FROM runs WHERE id = ?", run_id) == {
        "label": "Nightly Smoke",
        "trigger": "schedule",
    }
    assert scheduler.tick(at_two) is None, "only once a day"
