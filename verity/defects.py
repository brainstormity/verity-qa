"""The defect engine: signatures, the workflow state machine and turning run results into defects.

Automation moves defects too: a failing re-test reopens, a passing re-test verifies.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .db import Database, Row
from .errors import NotFoundError, VerityError
from .qa import get_test_cases
from .triage import ANSI, heuristic_triage
from .util import load_json, now_iso

STATUSES = ("New", "Open", "In Progress", "Fixed", "Verified", "Closed", "Reopened", "Rejected", "Duplicate")
OPEN_STATUSES = ("New", "Open", "In Progress", "Reopened")
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "New": ("Open", "In Progress", "Fixed", "Rejected", "Duplicate"),
    "Open": ("In Progress", "Fixed", "Rejected", "Duplicate"),
    "In Progress": ("Fixed", "Open"),
    "Fixed": ("Verified", "Reopened"),
    "Verified": ("Closed", "Reopened"),
    "Closed": ("Reopened",),
    "Reopened": ("In Progress", "Fixed", "Rejected"),
    "Rejected": ("Reopened",),
    "Duplicate": ("Reopened",),
}
SEVERITIES = ("S1", "S2", "S3", "S4")
AUTOMATED_STEPS_MARKER = "— Automated steps executed —"


def defect_key(defect_id: int) -> str:
    return f"DEF-{defect_id:03d}"


# ------------------------------------------------------------------ results.json records
class _Record(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class ErrorInfo(_Record):
    message: str = ""
    stack: str | None = None
    snippet: str | None = None
    location: str | None = None


class Attachment(_Record):
    name: str
    content_type: str = Field(alias="contentType")
    path: str


class Annotation(_Record):
    type: str
    description: str | None = None


class ResultRecord(_Record):
    """One test in ``results.json``."""

    key: str
    title: str
    title_path: list[str] = Field(default_factory=list, alias="titlePath")
    file: str = ""
    line: int = 0
    project: str = ""
    tags: list[str] = Field(default_factory=list)
    test_case_ids: list[str] = Field(default_factory=list, alias="testCaseIds")
    story_ids: list[str] = Field(default_factory=list, alias="storyIds")
    outcome: Literal["passed", "failed", "flaky", "skipped"]
    duration_ms: float = Field(default=0, alias="durationMs")
    retries: int = 0
    error: ErrorInfo | None = None
    steps: list[str] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    annotations: list[Annotation] = Field(default_factory=list)

    @property
    def message(self) -> str:
        return self.error.message if self.error else ""


# ------------------------------------------------------------------ signatures
_NOISE_LINE = re.compile(r"^(Call log|at |- |\d+ \||>)")
_NOISE: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b\d+(\.\d+)?\s?ms\b"), "<ms>"),
    (re.compile(r"ORD-\d+"), "ORD-<n>"),
    (re.compile(r"qa\+[0-9a-f]+@"), "qa+<id>@"),
    (re.compile(r"\b(0x[0-9a-f]+|[0-9a-f]{8,})\b"), "<hex>"),
    (re.compile(r":\d{4,5}\b"), ":<port>"),
    (re.compile(r"\s+"), " "),
)


def normalize_error(message: str) -> str:
    """Removes run-specific noise (timings, ids, random emails, ANSI) so the same bug keeps one signature."""
    # Playwright's call log ("13 × locator resolved to …") varies with timing; the assertion above it does not.
    message = ANSI.sub("", message).split("Call log:", 1)[0]
    lines = (line.strip() for line in message.split("\n"))
    text = " | ".join([line for line in lines if line and not _NOISE_LINE.match(line)][:4])
    for pattern, replacement in _NOISE:
        text = pattern.sub(replacement, text)
    return text[:300]


def result_identity(record: ResultRecord) -> str:
    return f"{record.test_case_ids[0] if record.test_case_ids else 'untracked'}::{record.title}"


def signature_for(record: ResultRecord) -> str:
    source = f"{result_identity(record)}|{normalize_error(record.message)}"
    return hashlib.sha1(source.encode()).hexdigest()[:16]


def severity_for(tags: list[str], case_type: str | None = None) -> str:
    if "@critical" in tags:
        return "S1"
    if "@P1" in tags:
        return "S2"
    if "@P2" in tags or case_type == "security":
        return "S3"
    return "S4"


def expected_received(message: str) -> tuple[str | None, str | None]:
    """Pulls the ``Expected:`` / ``Received:`` values out of an assertion error, when present."""
    clean = ANSI.sub("", message)
    expected = re.search(r"Expected(?: string| pattern| value)?:\s*(.+)", clean)
    received = re.search(r"Received(?: string| value)?:\s*(.+)", clean)
    return (
        expected.group(1).strip() if expected else None,
        received.group(1).strip() if received else None,
    )


def summarize_error(message: str) -> str:
    """A short, human title fragment for a failure."""
    if axe := re.search(r'"?([a-z0-9-]+) \((serious|critical)\): ([^—"\n]+)', message):
        return f"{axe[1]} ({axe[2]}): {axe[3].strip()}"[:120]
    expected, received = expected_received(message)
    if expected and received:
        return f"expected {expected[:60]}, got {received[:60]}"
    clean = ANSI.sub("", message)
    waiting = re.search(r"waiting for (.+)", clean)
    if waiting and re.search(r"Timeout|timed out", clean, re.IGNORECASE):
        return f"timed out waiting for {waiting[1][:90]}"
    first = next((line for line in clean.split("\n") if line.strip()), None)
    return re.sub(r"^Error:\s*", "", first)[:110] if first else "test failed"


# ------------------------------------------------------------------ persistence
def copy_evidence(data_dir: Path, defect_id: int, run_id: int, attachments: list[Attachment]) -> list[dict[str, Any]]:
    """Copies artefacts out of the run directory so they survive run pruning."""
    target_dir = data_dir / "evidence" / defect_key(defect_id) / f"run-{run_id}"
    copied: list[dict[str, Any]] = []
    for attachment in attachments:
        source = Path(attachment.path)
        if not source.is_file():
            continue
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source.name
        # Different projects produce files with the same name (screenshot.png, trace.zip).
        counter = 1
        while target.exists():
            counter += 1
            target = target_dir / f"{source.stem}-{counter}{source.suffix}"
        shutil.copyfile(source, target)
        copied.append(
            {
                "name": attachment.name,
                "contentType": attachment.content_type,
                "path": target.relative_to(data_dir).as_posix(),
                "runId": run_id,
            }
        )
    return copied


def add_event(
    db: Database,
    defect_id: int,
    kind: str,
    note: str,
    actor: str,
    from_status: str | None = None,
    to_status: str | None = None,
) -> None:
    db.run(
        "INSERT INTO defect_events(defect_id, at, type, from_status, to_status, note, actor) VALUES(?,?,?,?,?,?,?)",
        defect_id,
        now_iso(),
        kind,
        from_status,
        to_status,
        note,
        actor,
    )


def set_status(db: Database, defect_id: int, to: str, note: str, actor: str, *, enforce: bool = True) -> None:
    """Moves a defect through the workflow. People must follow ``TRANSITIONS``; automation may override."""
    if to not in STATUSES:
        raise VerityError(f"Unknown status {to!r}")
    with db.tx():
        row = db.get("SELECT status FROM defects WHERE id = ?", defect_id)
        if not row:
            raise NotFoundError(f"Defect {defect_id} not found")
        current = row["status"]
        if current == to:
            return
        if enforce and to not in TRANSITIONS[current]:
            raise VerityError(f"Cannot move {defect_key(defect_id)} from {current} to {to}")
        assignments = ["status = ?", "updated_at = ?"]
        params: list[object] = [to, now_iso()]
        if to in ("Fixed", "Closed"):
            assignments.append(f"{to.lower()}_at = ?")
            params.append(now_iso())
        if to == "Reopened":
            assignments += ["reopen_count = reopen_count + 1", "passing_since_run = NULL"]
        db.run(f"UPDATE defects SET {', '.join(assignments)} WHERE id = ?", *params, defect_id)
        add_event(db, defect_id, "status", note, actor, current, to)
        db.emit("status", {"id": defect_id, "from": current, "to": to, "note": note, "actor": actor})


@dataclass
class ProcessSummary:
    created: list[int] = field(default_factory=list)
    occurrences: list[int] = field(default_factory=list)
    reopened: list[int] = field(default_factory=list)
    verified: list[int] = field(default_factory=list)
    passing_open: list[int] = field(default_factory=list)
    flaky: list[str] = field(default_factory=list)


def process_run(
    db: Database,
    run_id: int,
    results: list[ResultRecord],
    faults: list[str],
    base_url: str,
    data_dir: Path,
) -> ProcessSummary:
    """Turns a run's results into defect changes.

    * new failure signature  -> new defect (with evidence and heuristic triage)
    * known open signature   -> occurrence count +1
    * fixed/closed signature -> Reopened
    * test now passing       -> Fixed defects become Verified; open ones are marked "passing since"
    * flaky (passed on retry)-> reported as flaky, no defect
    """
    summary = ProcessSummary()
    groups: dict[str, list[ResultRecord]] = {}
    for record in results:
        if record.outcome != "skipped":
            groups.setdefault(result_identity(record), []).append(record)

    with db.tx():
        cases = {case["id"]: case for case in get_test_cases(db)}
        for identity, group in groups.items():
            if any(r.outcome == "flaky" for r in group):
                summary.flaky.append(identity)
            failed = [r for r in group if r.outcome == "failed"]
            if failed:
                defect_id = _record_failure(db, run_id, failed, cases, faults, base_url, data_dir, summary)
                keys = [r.key for r in failed]
                db.run(
                    f"UPDATE results SET defect_id = ? WHERE run_id = ? AND key IN ({','.join('?' * len(keys))})",
                    defect_id,
                    run_id,
                    *keys,
                )
            else:
                _record_pass(db, run_id, identity, summary)
        for defect_id in summary.created:
            db.emit("created", {"id": defect_id})
    return summary


def _record_failure(
    db: Database,
    run_id: int,
    failed: list[ResultRecord],
    cases: dict[str, Row],
    faults: list[str],
    base_url: str,
    data_dir: Path,
    summary: ProcessSummary,
) -> int:
    record = failed[0]
    signature = signature_for(record)
    projects = ", ".join(dict.fromkeys(r.project for r in failed))
    existing = db.get(
        "SELECT id, status, evidence FROM defects WHERE signature = ? ORDER BY id DESC LIMIT 1", signature
    )

    if existing:
        defect_id = existing["id"]
        db.run(
            """UPDATE defects SET occurrences = occurrences + 1, last_run_id = ?, last_seen_at = ?, updated_at = ?,
               passing_since_run = NULL WHERE id = ?""",
            run_id,
            now_iso(),
            now_iso(),
            defect_id,
        )
        if existing["status"] in ("Fixed", "Verified", "Closed"):
            evidence = load_json(existing["evidence"], []) + copy_evidence(
                data_dir, defect_id, run_id, record.attachments
            )
            db.run("UPDATE defects SET evidence = ? WHERE id = ?", json.dumps(evidence), defect_id)
            set_status(db, defect_id, "Reopened", f"Failed again in run #{run_id}", "automation", enforce=False)
            summary.reopened.append(defect_id)
        else:
            add_event(db, defect_id, "occurrence", f"Failed again in run #{run_id} ({projects})", "automation")
            summary.occurrences.append(defect_id)
        return defect_id

    case = cases.get(record.test_case_ids[0]) if record.test_case_ids else None
    expected, received = expected_received(record.message)
    steps: list[str] = []
    if case:
        if case["preconditions"]:
            steps.append(f"Precondition: {case['preconditions']}")
        steps += [step["action"] for step in case["steps"]]
    if record.steps:
        steps += [AUTOMATED_STEPS_MARKER, *record.steps[:25]]
    if expected is None and case:
        expected = " ".join(step["expected"] for step in case["steps"])
    triage = heuristic_triage(
        message=record.message,
        retries=record.retries,
        outcome=record.outcome,
        title=record.title,
    )
    title = f"{case['title'] if case else record.title} — {summarize_error(record.message)}"
    story_id = record.story_ids[0] if record.story_ids else (case["story_id"] if case else None)
    timestamp = now_iso()
    defect_id = db.insert(
        """INSERT INTO defects(title, severity, priority, status, signature, test_key, test_case_id, story_id,
             test_title, project, environment, steps, expected, actual, error, evidence, occurrences,
             first_run_id, last_run_id, last_seen_at, faults, triage, source, created_at, updated_at)
           VALUES(?,?,?, 'New', ?,?,?,?,?,?,?,?,?,?,?, '[]', 1, ?,?,?,?,?, 'automation', ?,?)""",
        title[:180],
        severity_for(record.tags, case["type"] if case else None),
        case["priority"] if case else "P3",
        signature,
        result_identity(record),
        record.test_case_ids[0] if record.test_case_ids else None,
        story_id,
        record.title,
        projects,
        f"ShopLite at {base_url} · {projects}",
        json.dumps(steps),
        expected,
        received or summarize_error(record.message),
        record.message or None,
        run_id,
        run_id,
        timestamp,
        json.dumps(faults),
        json.dumps(triage.to_json()),
        timestamp,
        timestamp,
    )
    evidence = copy_evidence(data_dir, defect_id, run_id, record.attachments)
    db.run("UPDATE defects SET evidence = ? WHERE id = ?", json.dumps(evidence), defect_id)
    add_event(
        db,
        defect_id,
        "created",
        f"Logged automatically from run #{run_id} ({projects})",
        "automation",
        None,
        "New",
    )
    summary.created.append(defect_id)
    return defect_id


def _record_pass(db: Database, run_id: int, identity: str, summary: ProcessSummary) -> None:
    """Every attempt of a test passed: treat that as re-test evidence for its linked defects."""
    linked = db.all(
        """SELECT id, status, passing_since_run FROM defects
           WHERE test_key = ? AND status IN ('Fixed','New','Open','In Progress','Reopened')""",
        identity,
    )
    for defect in linked:
        if defect["status"] == "Fixed":
            db.run("UPDATE defects SET passing_since_run = ? WHERE id = ?", run_id, defect["id"])
            set_status(db, defect["id"], "Verified", f"Re-test passed in run #{run_id}", "automation")
            summary.verified.append(defect["id"])
        elif not defect["passing_since_run"]:
            db.run(
                "UPDATE defects SET passing_since_run = ?, updated_at = ? WHERE id = ?", run_id, now_iso(), defect["id"]
            )
            add_event(
                db,
                defect["id"],
                "retest",
                f"Passed in run #{run_id} although not marked Fixed — ready to verify",
                "automation",
            )
            summary.passing_open.append(defect["id"])


@dataclass
class NewDefect:
    """A defect logged by a person or by the exploratory agent."""

    title: str
    severity: str = "S3"
    priority: str = "P2"
    story_id: str | None = None
    test_case_id: str | None = None
    steps: list[str] = field(default_factory=list)
    expected: str | None = None
    actual: str | None = None
    environment: str | None = None
    source: Literal["manual", "explorer"] = "manual"
    evidence: list[dict[str, Any]] = field(default_factory=list)
    note: str | None = None


def create_defect(db: Database, new: NewDefect, actor: str = "user") -> int:
    if not new.title.strip():
        raise VerityError("title is required")
    timestamp = now_iso()
    with db.tx():
        defect_id = db.insert(
            """INSERT INTO defects(title, severity, priority, status, test_case_id, story_id, steps, expected,
                 actual, environment, evidence, source, created_at, updated_at, last_seen_at)
               VALUES(?,?,?, 'New', ?,?,?,?,?,?,?,?,?,?,?)""",
            new.title.strip()[:180],
            new.severity if new.severity in SEVERITIES else "S3",
            new.priority,
            new.test_case_id,
            new.story_id,
            json.dumps(new.steps),
            new.expected,
            new.actual,
            new.environment,
            json.dumps(new.evidence),
            new.source,
            timestamp,
            timestamp,
            timestamp,
        )
        origin = "from an exploratory session" if new.source == "explorer" else "manually"
        add_event(db, defect_id, "created", new.note or f"Logged {origin}", actor, None, "New")
        db.emit("created", {"id": defect_id})
    return defect_id


def get_defect(db: Database, defect_id: int) -> Row:
    row = db.get("SELECT * FROM defects WHERE id = ?", defect_id)
    if not row:
        raise NotFoundError("Defect not found")
    return {
        **row,
        "key": defect_key(defect_id),
        "steps": load_json(row["steps"], []),
        "evidence": load_json(row["evidence"], []),
        "faults": load_json(row["faults"], []),
        "triage": load_json(row["triage"], None),
        "transitions": list(TRANSITIONS.get(row["status"], ())),
        "events": db.all("SELECT * FROM defect_events WHERE defect_id = ? ORDER BY id", defect_id),
        "results": db.all(
            "SELECT id, run_id, project, outcome, duration_ms FROM results "
            "WHERE defect_id = ? ORDER BY id DESC LIMIT 20",
            defect_id,
        ),
    }


def list_defects(db: Database) -> list[Row]:
    rows = db.all("SELECT * FROM defects ORDER BY id DESC")
    for row in rows:
        del row["steps"], row["error"]
        row["key"] = defect_key(row["id"])
        row["triage"] = load_json(row["triage"], None)
    return rows
