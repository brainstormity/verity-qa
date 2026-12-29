"""Traceability, execution status, flakiness, overview figures and the fault detection matrix."""

from __future__ import annotations

from typing import Any

from .db import Database, Row
from .defects import OPEN_STATUSES
from .qa import get_stories, get_test_cases
from .shop import ShopFault
from .util import hours_between, load_json, percent, round_half_up

CASE_STATUSES = ("passed", "failed", "flaky", "skipped", "blocked", "not-run")
FINISHED = "('passed','failed')"
NOT_RUN: Row = {"status": "not-run", "runId": None, "at": None, "source": None}
_MANUAL_STATUS = {"pass": "passed", "fail": "failed", "blocked": "blocked"}


def _recent_results(db: Database, run_limit: int = 40, since_run_id: int = 0) -> list[Row]:
    return db.all(
        f"""SELECT r.run_id, r.test_case_ids, r.outcome, r.title, r.key, ru.started_at
            FROM results r JOIN runs ru ON ru.id = r.run_id
            WHERE ru.status IN {FINISHED} AND ru.id >= ?
              AND ru.id IN (SELECT id FROM runs WHERE status IN {FINISHED} ORDER BY id DESC LIMIT ?)
            ORDER BY r.run_id DESC""",
        since_run_id,
        run_limit,
    )


def latest_by_test_case(db: Database, since_run_id: int = 0) -> dict[str, Row]:
    """Latest status of every test case: its most recent automated run, or the latest manual execution."""
    outcomes: dict[str, tuple[int, str, list[str]]] = {}
    for result in _recent_results(db, 40, since_run_id):
        for case_id in load_json(result["test_case_ids"], []):
            current = outcomes.get(case_id)
            if current is None:
                outcomes[case_id] = (result["run_id"], result["started_at"], [result["outcome"]])
            elif current[0] == result["run_id"]:
                current[2].append(result["outcome"])

    latest: dict[str, Row] = {}
    for case_id, (run_id, started_at, seen) in outcomes.items():
        if "failed" in seen:
            status = "failed"
        elif "flaky" in seen:
            status = "flaky"
        elif all(outcome == "skipped" for outcome in seen):
            status = "skipped"
        else:
            status = "passed"
        latest[case_id] = {"status": status, "runId": run_id, "at": started_at, "source": "automation"}

    manual = db.all(
        """SELECT m.* FROM manual_results m
           JOIN (SELECT test_case_id, MAX(id) id FROM manual_results GROUP BY test_case_id) x ON x.id = m.id"""
    )
    for record in manual:
        latest[record["test_case_id"]] = {
            "status": _MANUAL_STATUS.get(record["status"], "not-run"),
            "runId": None,
            "at": record["created_at"],
            "source": "manual",
            "note": record["notes"],
        }
    return latest


def flaky_tests(db: Database, runs: int = 15) -> list[Row]:
    """Tests that passed on retry, or flipped between pass and fail at least twice, worst first."""
    tests: dict[str, Row] = {}
    for result in reversed(_recent_results(db, runs)):  # oldest first
        ids = load_json(result["test_case_ids"], [])
        case_id = ids[0] if ids else None
        identity = f"{case_id or 'untracked'}::{result['title']}"
        entry = tests.setdefault(
            identity,
            {
                "identity": identity,
                "title": result["title"],
                "testCaseId": case_id,
                "flakyCount": 0,
                "flips": 0,
                "runs": 0,
                "last": None,
            },
        )
        entry["runs"] += 1
        if result["outcome"] == "flaky":
            entry["flakyCount"] += 1
        verdict = {"failed": "F", "skipped": None}.get(result["outcome"], "P")
        if verdict and entry["last"] and verdict != entry["last"]:
            entry["flips"] += 1
        entry["last"] = verdict or entry["last"]

    flaky = [t for t in tests.values() if t["flakyCount"] > 0 or t["flips"] >= 2]
    for test in flaky:
        del test["last"]
        test["score"] = min(100, int(round_half_up((test["flakyCount"] + test["flips"]) / test["runs"] * 100)))
    return sorted(flaky, key=lambda t: -t["score"])


def _criterion_status(covering: list[Row]) -> str:
    if not covering:
        return "uncovered"
    if any(case["status"] == "failed" for case in covering):
        return "failed"
    if all(case["status"] in ("passed", "flaky") for case in covering):
        return "passed"
    return "not-run"


def rtm(db: Database, since_run_id: int = 0) -> list[Row]:
    """Requirements traceability matrix: story -> acceptance criteria -> test cases -> latest status."""
    latest = latest_by_test_case(db, since_run_id)
    cases = get_test_cases(db, include_drafts=False)
    open_defects = db.all(
        f"""SELECT id, story_id, test_case_id, severity, status, title FROM defects
            WHERE status IN ({",".join("?" * len(OPEN_STATUSES))}) OR status = 'Fixed'""",
        *OPEN_STATUSES,
    )
    matrix: list[Row] = []
    for story in get_stories(db):
        with_status = [
            {
                **{k: c[k] for k in ("id", "title", "type", "priority", "automation", "covers")},
                **latest.get(c["id"], NOT_RUN),
            }
            for c in cases
            if c["story_id"] == story["id"]
        ]
        acceptance = []
        for criterion in story["acceptance"]:
            covering = [c for c in with_status if criterion["id"] in c["covers"]]
            acceptance.append(
                {**criterion, "testCases": [c["id"] for c in covering], "status": _criterion_status(covering)}
            )
        statuses = [a["status"] for a in acceptance]
        if "failed" in statuses:
            status = "failed"
        elif all(s == "passed" for s in statuses):
            status = "passed"
        elif "uncovered" in statuses:
            status = "partial"
        else:
            status = "not-run"
        matrix.append(
            {
                **story,
                "testCases": with_status,
                "acceptanceStatus": acceptance,
                "defects": [d for d in open_defects if d["story_id"] == story["id"]],
                "status": status,
            }
        )
    return matrix


def mean_time_to_fix_hours(defects: list[Row]) -> int | float | None:
    durations = [hours_between(d["created_at"], d["fixed_at"]) for d in defects if d["fixed_at"]]
    return round_half_up(sum(durations) / len(durations), 1) if durations else None


def overview(db: Database) -> dict[str, Any]:
    runs = db.all(f"SELECT * FROM runs WHERE status IN {FINISHED} ORDER BY id DESC LIMIT 20")[::-1]
    trend = [
        {
            "id": r["id"],
            "label": r["label"],
            "at": r["started_at"],
            "total": r["total"],
            "passed": r["passed"],
            "failed": r["failed"],
            "flaky": r["flaky"],
            "passRate": percent(r["passed"] + r["flaky"], r["total"] - r["skipped"]),
            "durationMs": r["duration_ms"],
        }
        for r in runs
    ]
    cases = get_test_cases(db, include_drafts=False)
    latest = latest_by_test_case(db)
    execution = dict.fromkeys(CASE_STATUSES, 0)
    for case in cases:
        execution[latest.get(case["id"], NOT_RUN)["status"]] += 1
    matrix = rtm(db)
    criteria = [a for story in matrix for a in story["acceptanceStatus"]]
    defects = db.all("SELECT status, severity, created_at, fixed_at, reopen_count FROM defects")
    open_defects = [d for d in defects if d["status"] in OPEN_STATUSES]
    by_status: dict[str, int] = {}
    for defect in defects:
        by_status[defect["status"]] = by_status.get(defect["status"], 0) + 1
    by_severity = dict.fromkeys(("S1", "S2", "S3", "S4"), 0)
    for defect in open_defects:
        by_severity[defect["severity"]] += 1
    drafts = db.get("SELECT COUNT(*) n FROM test_cases WHERE status = 'draft'")
    return {
        "lastRun": db.get("SELECT * FROM runs ORDER BY id DESC LIMIT 1"),
        "trend": trend,
        "tests": {
            "total": len(cases),
            "automated": sum(c["automation"] == "automated" for c in cases),
            "manual": sum(c["automation"] == "manual" for c in cases),
            "drafts": drafts["n"] if drafts else 0,
        },
        "execution": execution,
        "coverage": {
            "stories": len(matrix),
            "storiesPassing": sum(s["status"] == "passed" for s in matrix),
            "acceptance": len(criteria),
            "acceptanceCovered": sum(a["status"] != "uncovered" for a in criteria),
            "acceptancePassing": sum(a["status"] == "passed" for a in criteria),
        },
        "defects": {
            "total": len(defects),
            "open": len(open_defects),
            "byStatus": by_status,
            "openBySeverity": by_severity,
            "mttrHours": mean_time_to_fix_hours(defects),
            "reopened": sum(d["reopen_count"] for d in defects),
        },
        "flaky": flaky_tests(db)[:8],
    }


def fault_matrix(db: Database, faults: list[ShopFault]) -> dict[str, Any]:
    """Did the suite catch each injected fault the last time it ran with that fault switched on?"""
    runs = db.all(f"SELECT id, faults, started_at FROM runs WHERE status IN {FINISHED} ORDER BY id DESC LIMIT 40")
    rows = [_fault_verdict(db, fault, runs) for fault in faults]
    tested = [r for r in rows if r["verdict"] != "untested"]
    caught = sum(r["verdict"] == "caught" for r in tested)
    return {"faults": rows, "score": int(round_half_up(caught / len(tested) * 100)) if tested else None}


def _fault_verdict(db: Database, fault: ShopFault, runs: list[Row]) -> Row:
    expected = set(fault.detected_by)
    for run in runs:
        if fault.id not in load_json(run["faults"], []):
            continue
        results = db.all("SELECT test_case_ids, outcome FROM results WHERE run_id = ?", run["id"])
        relevant = [(load_json(r["test_case_ids"], []), r["outcome"]) for r in results]
        relevant = [(ids, outcome) for ids, outcome in relevant if expected.intersection(ids)]
        if not relevant:
            continue
        caught_by = list(
            dict.fromkeys(
                case_id
                for ids, outcome in relevant
                if outcome in ("failed", "flaky")
                for case_id in ids
                if case_id in expected
            )
        )
        return {
            **fault.to_json(),
            "verdict": "caught" if caught_by else "missed",
            "runId": run["id"],
            "at": run["started_at"],
            "caughtBy": caught_by,
        }
    return {**fault.to_json(), "verdict": "untested", "runId": None, "at": None, "caughtBy": []}
