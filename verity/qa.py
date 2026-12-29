"""The QA model: requirements and test cases from ``qa/*.yaml`` (the source of truth kept in git).

Files are validated and upserted into the database. Records created in the dashboard
(AI or rule-based drafts, manual cases) are kept; repository records are refreshed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError

from .db import Database, Row
from .errors import VerityError
from .util import load_json, now_iso

CASE_TYPES = (
    "functional",
    "negative",
    "api",
    "accessibility",
    "performance",
    "security",
    "visual",
    "ai",
    "exploratory",
)
PRIORITIES = ("P1", "P2", "P3")
AUTOMATION = ("automated", "manual")
Priority = Literal["P1", "P2", "P3"]


class AcceptanceDef(BaseModel):
    id: str = Field(pattern=r"^AC-\d{2}\.\d+$")
    text: str = Field(min_length=5)


class StoryDef(BaseModel):
    id: str = Field(pattern=r"^US-\d{2}$")
    epic: str
    title: str
    priority: Priority
    story: str
    acceptance: list[AcceptanceDef] = Field(min_length=1)


class StepDef(BaseModel):
    action: str = Field(min_length=1)
    expected: str = Field(min_length=1)


class CaseDef(BaseModel):
    id: str = Field(pattern=r"^TC-\d{3}$")
    title: str
    story: str = Field(pattern=r"^US-\d{2}$")
    covers: list[str] = Field(default_factory=list)
    type: Literal[
        "functional", "negative", "api", "accessibility", "performance", "security", "visual", "ai", "exploratory"
    ]
    priority: Priority
    automation: Literal["automated", "manual"]
    preconditions: str | None = None
    steps: list[StepDef] = Field(min_length=1)


@dataclass
class QaIssues:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def read_qa_files(qa_dir: Path) -> tuple[list[StoryDef], list[CaseDef]]:
    def read(name: str, key: str) -> list:
        document = yaml.safe_load((qa_dir / name).read_text(encoding="utf-8")) or {}
        return document.get(key) or []

    try:
        stories = [StoryDef.model_validate(s) for s in read("requirements.yaml", "stories")]
        cases = [CaseDef.model_validate(c) for c in read("test-cases.yaml", "cases")]
    except (OSError, yaml.YAMLError, ValidationError) as error:
        raise VerityError(f"Invalid QA files: {error}") from error
    return stories, cases


def validate_qa(stories: list[StoryDef], cases: list[CaseDef]) -> QaIssues:
    """Cross-checks the model: unique ids, valid links, every story and criterion covered."""
    issues = QaIssues()
    story_ids = {s.id for s in stories}
    criteria = {a.id for s in stories for a in s.acceptance}
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            issues.errors.append(f"{case.id}: duplicate test case id")
        seen.add(case.id)
        if case.story not in story_ids:
            issues.errors.append(f"{case.id}: unknown story {case.story}")
        issues.errors.extend(
            f"{case.id}: unknown acceptance criterion {ac}" for ac in case.covers if ac not in criteria
        )
    covered = {ac for case in cases for ac in case.covers}
    for story in stories:
        if not any(case.story == story.id for case in cases):
            issues.warnings.append(f"{story.id}: no test cases")
        issues.warnings.extend(f"{a.id}: not covered by any test case" for a in story.acceptance if a.id not in covered)
    return issues


def sync_qa(db: Database, qa_dir: Path) -> QaIssues:
    stories, cases = read_qa_files(qa_dir)
    issues = validate_qa(stories, cases)
    with db.tx():
        for story in stories:
            db.run(
                """INSERT INTO stories(id, epic, title, priority, story, acceptance) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET epic=excluded.epic, title=excluded.title,
                     priority=excluded.priority, story=excluded.story, acceptance=excluded.acceptance""",
                story.id,
                story.epic,
                story.title,
                story.priority,
                story.story,
                json.dumps([a.model_dump() for a in story.acceptance]),
            )
        for case in cases:
            db.run(
                """INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, preconditions,
                     steps, source, status, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?, 'repo', 'active', ?)
                   ON CONFLICT(id) DO UPDATE SET title=excluded.title, story_id=excluded.story_id,
                     covers=excluded.covers, type=excluded.type, priority=excluded.priority,
                     automation=excluded.automation, preconditions=excluded.preconditions, steps=excluded.steps,
                     source='repo', status='active'""",
                case.id,
                case.title,
                case.story,
                json.dumps(case.covers),
                case.type,
                case.priority,
                case.automation,
                case.preconditions,
                json.dumps([s.model_dump() for s in case.steps]),
                now_iso(),
            )
        # Repository cases removed from YAML disappear; dashboard-created ones stay.
        ids = [case.id for case in cases]
        placeholders = ",".join("?" * len(ids))
        db.run(f"DELETE FROM test_cases WHERE source = 'repo' AND id NOT IN ({placeholders})", *ids)
    return issues


def get_stories(db: Database) -> list[Row]:
    return [
        {**row, "acceptance": load_json(row["acceptance"], [])} for row in db.all("SELECT * FROM stories ORDER BY id")
    ]


def get_test_cases(db: Database, *, include_drafts: bool = True) -> list[Row]:
    where = "" if include_drafts else "WHERE status = 'active'"
    return [
        {**row, "covers": load_json(row["covers"], []), "steps": load_json(row["steps"], [])}
        for row in db.all(f"SELECT * FROM test_cases {where} ORDER BY id")
    ]


def next_test_case_id(db: Database) -> str:
    """Dashboard-created cases are numbered from TC-201 so they never collide with repository ids."""
    numbers = [int(row["id"][3:]) for row in db.all("SELECT id FROM test_cases")]
    return f"TC-{max([200, *numbers]) + 1:03d}"
