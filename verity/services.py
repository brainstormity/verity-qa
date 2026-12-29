"""The dashboard's application services: one place for the actions shared by the HTML pages and the JSON API."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from .ai import ai_status, save_spec, spec_filename
from .config import Config
from .db import Database, Row
from .defects import (
    OPEN_STATUSES,
    SEVERITIES,
    STATUSES,
    TRANSITIONS,
    NewDefect,
    add_event,
    create_defect,
    defect_key,
    get_defect,
    set_status,
)
from .errors import NotFoundError, UnavailableError, VerityError
from .events import ACTIVITY, Hub
from .explorer import Explorer, get_session
from .linear import LinearClient, LinearSync
from .metrics import NOT_RUN, fault_matrix, latest_by_test_case
from .qa import (
    AUTOMATION,
    CASE_TYPES,
    PRIORITIES,
    QaIssues,
    StepDef,
    get_stories,
    get_test_cases,
    next_test_case_id,
    sync_qa,
)
from .reports import DEFAULT_EXIT_CRITERIA, exit_criteria
from .runner import SUITES, NightlyScheduler, Runner, RunRequest, grep_for_cases
from .shop import HOOKS_HINT, ShopClient
from .util import load_json, now_iso

VERSION = "2.0.0"
MANUAL_STATUSES = ("pass", "fail", "blocked")
RESULT_JSON_COLUMNS = ("test_case_ids", "story_ids", "tags", "steps", "attachments", "annotations", "title_path")


class Dashboard:
    def __init__(self, config: Config, *, shop: ShopClient | None = None) -> None:
        config.ensure_dirs()
        self.config = config
        self.db = Database(config.db_path)
        self.qa_issues: QaIssues = sync_qa(self.db, config.qa_dir)
        self.hub = Hub()
        self.shop = shop or ShopClient(config.base_url)
        self.runner = Runner(self.db, self.hub, config, self.shop.active_faults)
        self.explorer = Explorer(self.db, self.hub, config)
        self.linear = LinearSync(
            self.db,
            LinearClient(config.linear_api_key) if config.linear_api_key else None,
            config.linear_team_key,
            public_url=config.public_url,
            auto_sync=config.linear_auto_sync,
        )
        self.scheduler = NightlyScheduler(self.db, self.runner)
        self.db.subscribe(lambda _event, _payload: self.hub.publish(ACTIVITY, "defect"))
        self.runner.recover()
        self.explorer.recover()

    def start(self) -> None:
        self.runner.start()
        self.scheduler.start()
        self.linear.start()

    def stop(self) -> None:
        self.scheduler.stop()
        self.explorer.stop()
        self.runner.stop()
        self.linear.stop()
        self.shop.close()

    # ---------------------------------------------------------------- meta & QA model
    def meta(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "publicUrl": self.config.public_url,
            "shop": {"url": self.config.base_url, "publicUrl": self.config.shop_public_url, **self.shop.health()},
            "ai": ai_status(self.db),
            "linear": {
                "configured": self.linear.configured,
                "autoSync": self.linear.auto_sync,
                "teamKey": self.linear.team_key or None,
                "lastError": self.linear.last_error,
            },
            "qa": asdict(self.qa_issues),
            "suites": {
                key: {"label": s.label, "description": s.description, "projects": list(s.projects)}
                for key, s in SUITES.items()
            },
            "statuses": list(STATUSES),
            "transitions": {k: list(v) for k, v in TRANSITIONS.items()},
            "severities": list(SEVERITIES),
            "activeRun": self.runner.active(),
        }

    def reload_qa(self) -> QaIssues:
        self.qa_issues = sync_qa(self.db, self.config.qa_dir)
        return self.qa_issues

    # ---------------------------------------------------------------- test cases
    def test_cases(self) -> list[Row]:
        latest = latest_by_test_case(self.db)
        return [{**c, "latest": latest.get(c["id"], NOT_RUN)} for c in get_test_cases(self.db)]

    def test_case(self, case_id: str) -> Row:
        case = next((c for c in get_test_cases(self.db) if c["id"] == case_id), None)
        if not case:
            raise NotFoundError("Test case not found")
        history = self.db.all(
            """SELECT r.id, r.run_id, r.title, r.project, r.outcome, r.duration_ms, r.error_message, r.defect_id,
                 ru.started_at
               FROM results r JOIN runs ru ON ru.id = r.run_id WHERE r.test_case_ids LIKE ?
               ORDER BY r.id DESC LIMIT 60""",
            f'%"{case_id}"%',
        )
        for entry in history:
            entry["error_message"] = (entry["error_message"] or "").split("\n")[0]
        spec = self.config.generated_specs_dir / spec_filename(case_id)
        defects = self.db.all(
            "SELECT id, title, status, severity FROM defects WHERE test_case_id = ? ORDER BY id DESC", case_id
        )
        return {
            **case,
            "story": next((s for s in get_stories(self.db) if s["id"] == case["story_id"]), None),
            "latest": latest_by_test_case(self.db).get(case_id, NOT_RUN),
            "history": history,
            "manual": self.db.all(
                "SELECT * FROM manual_results WHERE test_case_id = ? ORDER BY id DESC LIMIT 20", case_id
            ),
            "defects": [{**d, "key": defect_key(d["id"])} for d in defects],
            "generatedSpec": spec.read_text(encoding="utf-8") if spec.is_file() else None,
        }

    def _case_row(self, case_id: str) -> Row:
        row = self.db.get("SELECT * FROM test_cases WHERE id = ?", case_id)
        if not row:
            raise NotFoundError("Test case not found")
        return row

    @staticmethod
    def _check_choice(name: str, value: str, allowed: tuple[str, ...]) -> str:
        if value not in allowed:
            raise VerityError(f"{name} must be one of: {', '.join(allowed)}")
        return value

    def create_test_case(
        self,
        *,
        title: str,
        story_id: str,
        type: str = "functional",
        priority: str = "P2",
        automation: str = "manual",
        covers: list[str] | None = None,
        preconditions: str | None = None,
        steps: list[StepDef] | None = None,
    ) -> str:
        if not title.strip() or not story_id:
            raise VerityError("title and story_id are required")
        if not self.db.get("SELECT id FROM stories WHERE id = ?", story_id):
            raise VerityError(f"Unknown story {story_id}")
        self._check_choice("type", type, CASE_TYPES)
        self._check_choice("priority", priority, PRIORITIES)
        self._check_choice("automation", automation, AUTOMATION)
        with self.db.tx():
            case_id = next_test_case_id(self.db)
            self.db.run(
                """INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, preconditions,
                     steps, source, status, created_at) VALUES(?,?,?,?,?,?,?,?,?, 'manual', 'active', ?)""",
                case_id,
                title.strip(),
                story_id,
                json.dumps(covers or []),
                type,
                priority,
                automation,
                preconditions,
                json.dumps([s.model_dump() for s in steps or []]),
                now_iso(),
            )
        self.hub.publish(ACTIVITY, "defect")
        return case_id

    def update_test_case(self, case_id: str, changes: dict[str, Any]) -> None:
        if self._case_row(case_id)["source"] == "repo":
            raise VerityError("Repository test cases are edited in qa/test-cases.yaml")
        allowed = {"type": CASE_TYPES, "priority": PRIORITIES, "automation": AUTOMATION, "status": ("draft", "active")}
        with self.db.tx():
            for column in ("title", "type", "priority", "automation", "preconditions", "status"):
                if (value := changes.get(column)) is None:
                    continue
                if column in allowed:
                    self._check_choice(column, value, allowed[column])
                self.db.run(f"UPDATE test_cases SET {column} = ? WHERE id = ?", value, case_id)
            if steps := changes.get("steps"):
                self.db.run("UPDATE test_cases SET steps = ? WHERE id = ?", json.dumps(steps), case_id)
        self.hub.publish(ACTIVITY, "defect")

    def delete_test_case(self, case_id: str) -> None:
        if not self.db.run("DELETE FROM test_cases WHERE id = ? AND source != 'repo'", case_id):
            raise VerityError("Only dashboard-created test cases can be deleted")
        self.hub.publish(ACTIVITY, "defect")

    def record_manual_result(self, case_id: str, status: str, notes: str | None, tester: str | None) -> None:
        self._case_row(case_id)
        self._check_choice("status", status, MANUAL_STATUSES)
        self.db.run(
            "INSERT INTO manual_results(test_case_id, status, notes, tester, created_at) VALUES(?,?,?,?,?)",
            case_id,
            status,
            notes or None,
            tester or "QA",
            now_iso(),
        )
        self.hub.publish(ACTIVITY, "manual-result")

    def save_spec(self, case_id: str, code: str) -> str:
        if self._case_row(case_id)["source"] == "repo":
            raise VerityError("Repository test cases already have their tests under tests/specs")
        path = save_spec(self.config.tests_dir, case_id, code)
        self.db.run("UPDATE test_cases SET automation = 'automated' WHERE id = ?", case_id)
        return path

    # ---------------------------------------------------------------- runs
    def runs(self) -> list[Row]:
        return self.db.all("SELECT * FROM runs ORDER BY id DESC LIMIT 60")

    def run(self, run_id: int) -> Row:
        run = self.db.get("SELECT * FROM runs WHERE id = ?", run_id)
        if not run:
            raise NotFoundError("Run not found")
        results = self.db.all("SELECT * FROM results WHERE run_id = ? ORDER BY id", run_id)
        for result in results:
            for column in RESULT_JSON_COLUMNS:
                result[column] = load_json(result[column], [])
        active = self.runner.active()
        return {
            **run,
            "projects": load_json(run["projects"], []),
            "faults": load_json(run["faults"], []),
            "results": results,
            "hasHtml": (self.runner.run_dir(run_id) / "html" / "index.html").is_file(),
            "active": active if active and active["id"] == run_id else None,
        }

    def rerun_failures(self, run_id: int) -> int:
        failed = self.db.all("SELECT test_case_ids FROM results WHERE run_id = ? AND outcome = 'failed'", run_id)
        ids = list(dict.fromkeys(i for row in failed for i in load_json(row["test_case_ids"], [])))
        if not ids:
            raise VerityError("That run has no failed tests with test case ids")
        return self.runner.submit(RunRequest(suite="rerun", grep=grep_for_cases(ids), trigger="rerun"))

    # ---------------------------------------------------------------- defects
    def log_defect(self, new: NewDefect) -> int:
        new.environment = new.environment or f"ShopLite at {self.config.base_url}"
        return create_defect(self.db, new)

    def update_defect(
        self,
        defect_id: int,
        *,
        status: str | None = None,
        severity: str | None = None,
        title: str | None = None,
        note: str | None = None,
    ) -> Row:
        current = get_defect(self.db, defect_id)
        with self.db.tx():
            if severity and severity != current["severity"]:
                self._check_choice("severity", severity, SEVERITIES)
                self.db.run(
                    "UPDATE defects SET severity = ?, updated_at = ? WHERE id = ?", severity, now_iso(), defect_id
                )
                add_event(self.db, defect_id, "edit", f"Severity set to {severity}", "user")
            if title and title != current["title"]:
                self.db.run(
                    "UPDATE defects SET title = ?, updated_at = ? WHERE id = ?", title[:180], now_iso(), defect_id
                )
                add_event(self.db, defect_id, "edit", "Title updated", "user")
            if status:
                set_status(self.db, defect_id, status, note or f"Moved to {status}", "user")
            elif note:
                add_event(self.db, defect_id, "comment", note, "user")
        self.hub.publish(ACTIVITY, "defect")
        return get_defect(self.db, defect_id)

    # ---------------------------------------------------------------- fault injection
    def fault_matrix(self) -> dict[str, Any]:
        try:
            return fault_matrix(self.db, self.shop.list_faults())
        except UnavailableError as error:
            raise UnavailableError(HOOKS_HINT) from error

    def set_fault(self, fault_id: str, enabled: bool) -> None:
        self.shop.set_fault(fault_id, enabled)
        self.hub.publish(ACTIVITY, "defect")

    def ship_fix(self, fault_id: str) -> list[str]:
        """Simulates a developer shipping the fix: the fault goes off and its open defects move to Fixed."""
        fault = self.shop.fault(fault_id)
        self.shop.set_fault(fault.id, False)
        open_defects = self.db.all(
            f"SELECT id, test_case_id, faults FROM defects WHERE status IN ({','.join('?' * len(OPEN_STATUSES))})",
            *OPEN_STATUSES,
        )
        fixed: list[str] = []
        for defect in open_defects:
            # Only defects seen while the fault was active are attributed to it.
            if defect["test_case_id"] in fault.detected_by and fault.id in load_json(defect["faults"], []):
                note = f"Fix deployed ({fault.title}); awaiting re-test"
                set_status(self.db, defect["id"], "Fixed", note, "developer", enforce=False)
                fixed.append(defect_key(defect["id"]))
        self.hub.publish(ACTIVITY, "defect")
        return fixed

    # ---------------------------------------------------------------- exploratory sessions
    def log_finding(self, session_id: int, index: int) -> int:
        """Turns an explorer finding into a defect (once)."""
        with self.db.tx():
            session = get_session(self.db, session_id)
            findings = session["findings"]
            if not 0 <= index < len(findings):
                raise NotFoundError("Finding not found")
            finding = findings[index]
            if finding.get("defectId"):
                return finding["defectId"]
            screenshot = finding.get("screenshot")
            defect_id = self.log_defect(
                NewDefect(
                    title=finding["title"],
                    severity=finding["severity"],
                    steps=[s["outcome"] for s in session["steps"] if s["index"] <= finding["step"]],
                    expected=finding.get("expected"),
                    actual=finding.get("actual") or finding.get("description"),
                    source="explorer",
                    evidence=[
                        {"name": f"explorer step {finding['step']}", "contentType": "image/jpeg", "path": screenshot}
                    ]
                    if screenshot
                    else [],
                    note=f"Logged from exploratory session #{session_id} (step {finding['step']}, {finding['oracle']})",
                )
            )
            findings[index] = {**finding, "defectId": defect_id}
            self.db.run("UPDATE explorer_sessions SET findings = ? WHERE id = ?", json.dumps(findings), session_id)
        return defect_id

    # ---------------------------------------------------------------- settings & integrations
    def settings(self) -> dict[str, Any]:
        return {"exitCriteria": exit_criteria(self.db), "schedule": self.scheduler.settings()}

    def save_exit_criteria(self, values: dict[str, Any]) -> None:
        criteria: dict[str, Any] = {}
        for key, default in DEFAULT_EXIT_CRITERIA.items():
            if key not in values:
                continue
            value = values[key]
            if isinstance(default, bool):
                criteria[key] = bool(value)
            elif isinstance(value, (int, float)) and value >= 0:
                criteria[key] = int(value) if float(value).is_integer() else value
            else:
                raise VerityError(f"{key} must be a non-negative number")
        self.db.set_setting("exit_criteria", criteria)

    def save_schedule(self, schedule: dict[str, Any]) -> None:
        hour = schedule.get("hour", 2)
        if not isinstance(hour, int) or not 0 <= hour <= 23:
            raise VerityError("hour must be between 0 and 23")
        suite = self._check_choice("suite", schedule.get("suite", "regression"), tuple(SUITES))
        self.db.set_setting("schedule", {"enabled": bool(schedule.get("enabled")), "hour": hour, "suite": suite})

    def linear_sync(self, what: str = "all") -> dict[str, int]:
        actions = {
            "stories": lambda: {"stories": self.linear.sync_stories()},
            "test-cases": lambda: {"testCases": self.linear.sync_test_cases()},
            "defects": lambda: {"defects": self.linear.sync_defects()},
            "pull": lambda: {"pulled": self.linear.pull()},
            "all": self.linear.sync_all,
        }
        self._check_choice("what", what, tuple(actions))
        result = actions[what]()
        self.hub.publish(ACTIVITY, "defect")
        return result
