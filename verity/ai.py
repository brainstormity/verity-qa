"""AI features: test design, spec generation and failure triage, with rule-based fallbacks where they make sense."""

from __future__ import annotations

import ast
import base64
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError

from .config import ROOT
from .db import Database, Row
from .defects import OPEN_STATUSES, add_event, defect_key
from .errors import NotFoundError, VerityError
from .llm import AiUnavailableError, Image, Reply, ai_enabled, ai_model, claude, claude_json
from .qa import CASE_TYPES, PRIORITIES, StepDef, get_stories, get_test_cases, next_test_case_id
from .triage import Triage
from .util import load_json, now_iso

APP_CONTEXT = (
    "ShopLite is a web store: catalog with search/category/sort, product pages, cart (quantity 1-10, promo codes "
    "SAVE10/WELCOME5/EXPIRED20, 8% tax, free shipping from $50), checkout with shipping + card validation (Luhn, "
    "MM/YY expiry, 5-digit ZIP), order history, and a JSON API with bearer tokens."
)
FRAMEWORK_CONTRACT = (
    "The suite is pytest + Playwright for Python (sync API). Browser tests take the `page` fixture, or "
    "`authed_page` to start signed in. Every test declares its tags with one marker, e.g. "
    '@pytest.mark.tags("TC-030", "US-04", "P1"). Group actions with `with step("..."):` from '
    "tests.support.recorder and use `from playwright.sync_api import expect` for web-first assertions."
)
MAX_IMAGE_BYTES = 4_500_000
T = TypeVar("T")


class AiError(VerityError):
    """The model could not be reached or returned something unusable."""

    status = 502


def log_ai_usage(db: Database, feature: str, reply: Reply) -> None:
    db.run(
        "INSERT INTO ai_log(at, feature, model, input_tokens, output_tokens) VALUES(?,?,?,?,?)",
        now_iso(),
        feature,
        reply.model,
        reply.usage.input_tokens,
        reply.usage.output_tokens,
    )


def ai_status(db: Database) -> dict[str, Any]:
    usage = db.get(
        "SELECT COUNT(*) calls, COALESCE(SUM(input_tokens),0) input, COALESCE(SUM(output_tokens),0) output FROM ai_log"
    )
    return {"enabled": ai_enabled(), "model": ai_model(), "usage": usage}


def ask(call: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Runs a model call, turning its failures into errors the dashboard can show."""
    try:
        return call(*args, **kwargs)
    except AiUnavailableError as error:
        raise VerityError(str(error)) from error
    except (RuntimeError, ValueError, httpx.HTTPError) as error:
        raise AiError(f"AI request failed: {error}") from error


# ------------------------------------------------------------------ test design
class DraftCase(BaseModel):
    title: str = Field(min_length=1)
    type: str = "functional"
    priority: str = "P2"
    preconditions: str | None = None
    covers: list[str] = Field(default_factory=list)
    steps: list[StepDef] = Field(default_factory=list)


def rule_based_cases(story: Row) -> list[DraftCase]:
    """One positive case per acceptance criterion, plus boundary cases where the criterion contains a limit."""
    drafts: list[DraftCase] = []
    for criterion in story["acceptance"]:
        ac_id, text = criterion["id"], criterion["text"]
        if parts := re.search(r"Given (.+?),\s*when (.+?),\s*then (.+)$", text, re.IGNORECASE):
            steps = [
                StepDef(action=f"Arrange: {parts[1]}", expected="The precondition holds"),
                StepDef(action=f"Act: {parts[2]}", expected=parts[3].removesuffix(".")),
            ]
        else:
            steps = [
                StepDef(action=f"Exercise the behaviour: {text}", expected="Behaviour matches the acceptance criterion")
            ]
        title = f"Verify {ac_id}: {text[:70]}{'…' if len(text) > 70 else ''}"
        drafts.append(DraftCase(title=title, priority=story["priority"], covers=[ac_id], steps=steps))

        limit = re.search(r"(\$?\d+(?:\.\d+)?)\s*(%|digits|characters|ms|s\b)?", text)
        if limit and re.search(
            r"least|most|under|exactly|or more|limited|free when|budget|\d+-\d+", text, re.IGNORECASE
        ):
            value = limit[0].strip()
            drafts.append(
                DraftCase(
                    title=f"Boundary values for {ac_id} around {value}",
                    type="negative",
                    covers=[ac_id],
                    steps=[
                        StepDef(action=f"Test just below {value}", expected="Handled as specified below the limit"),
                        StepDef(action=f"Test exactly at {value}", expected="Handled as specified at the limit"),
                        StepDef(action=f"Test just above {value}", expected="Handled as specified above the limit"),
                    ],
                )
            )
    return drafts


def _ai_cases(db: Database, story: Row, existing: list[Row]) -> list[DraftCase]:
    criteria = "\n".join(f"- {a['id']}: {a['text']}" for a in story["acceptance"])
    known = "\n".join(f"- {c['id']}: {c['title']}" for c in existing) or "(none)"
    data, reply = ask(
        claude_json,
        f"{APP_CONTEXT}\n\nUser story {story['id']}: {story['title']}\n{story['story']}\n"
        f"Acceptance criteria:\n{criteria}\n\nExisting test cases (do not duplicate):\n{known}\n\n"
        "Propose 3 to 6 NEW test cases that close gaps (edge cases, negative paths, boundaries, accessibility or "
        'security angles). Return {"cases":[{"title","type":"functional|negative|api|accessibility|performance|'
        'security|visual","priority":"P1|P2|P3","preconditions","covers":["AC-xx.y"],"steps":[{"action","expected"}]}]}',
        system="You are a senior QA engineer designing test cases with equivalence partitioning, boundary value "
        "analysis, negative testing and risk-based prioritisation.",
        max_tokens=2500,
    )
    log_ai_usage(db, "test-design", reply)
    try:
        return [DraftCase.model_validate(case) for case in data["cases"]]
    except (KeyError, TypeError, ValidationError) as error:
        raise AiError("AI request failed: the reply did not contain valid test cases") from error


def generate_test_cases(db: Database, story_id: str) -> dict[str, Any]:
    """Creates draft test cases for a story, to be reviewed before they join the plan."""
    story = next((s for s in get_stories(db) if s["id"] == story_id), None)
    if not story:
        raise NotFoundError(f"Story {story_id} not found")
    existing = [c for c in get_test_cases(db) if c["story_id"] == story_id]
    mode = "ai" if ai_enabled() else "rules"
    drafts = _ai_cases(db, story, existing) if mode == "ai" else rule_based_cases(story)
    ids: list[str] = []
    with db.tx():
        for draft in drafts:
            case_id = next_test_case_id(db)
            db.run(
                """INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, preconditions,
                     steps, source, status, created_at)
                   VALUES(?,?,?,?,?,?, 'manual', ?, ?, ?, 'draft', ?)""",
                case_id,
                draft.title,
                story_id,
                json.dumps(draft.covers),
                draft.type if draft.type in CASE_TYPES else "functional",
                draft.priority if draft.priority in PRIORITIES else "P2",
                draft.preconditions,
                json.dumps([step.model_dump() for step in draft.steps]),
                mode,
                now_iso(),
            )
            ids.append(case_id)
    return {"mode": mode, "ids": ids}


# ------------------------------------------------------------------ spec generation
def spec_filename(case_id: str) -> str:
    if not re.fullmatch(r"TC-\d{3,}", case_id):
        raise VerityError("Invalid test case id")
    return f"test_{case_id.lower().replace('-', '_')}.py"


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def template_spec(case: Row) -> str:
    """A skeleton with one step per test step that ends by skipping, so it never reads as a pass."""
    name = spec_filename(case["id"]).removesuffix(".py")
    tags = ", ".join(json.dumps(t) for t in (case["id"], case["story_id"], "generated", case["priority"]))
    title = _one_line(case["title"]).replace("\\", "/").replace('"', "'")
    steps = ""
    for number, step in enumerate(case["steps"], start=1):
        heading = json.dumps(f"{number}. {_one_line(step['action'])}", ensure_ascii=False)
        steps += f"    with step({heading}):\n        pass  # Expected: {_one_line(step['expected'])}\n"
    return (
        "import pytest\n"
        "from playwright.sync_api import Page\n\n"
        "from tests.support.recorder import step\n\n\n"
        f"@pytest.mark.tags({tags})\n"
        f"def {name}(authed_page: Page) -> None:\n"
        f'    """{title}"""\n'
        f"{steps}"
        '    pytest.skip("Skeleton: implement these steps with the page objects in tests/pages")\n'
    )


def _framework_context(tests_dir: Path) -> str:
    """The fixtures, page objects and an example spec, so generated code uses real APIs."""
    sources = [
        tests_dir / "conftest.py",
        *sorted((tests_dir / "pages").glob("*.py")),
        tests_dir / "api_client.py",
        tests_dir / "schemas.py",
        *sorted((tests_dir / "data").glob("*.py")),
        tests_dir / "ai_assert.py",
    ]
    examples = sorted((tests_dir / "specs" / "e2e").glob("test_*.py"))
    sources += sorted(examples, key=lambda p: "cart" not in p.name)[:1]
    blocks = [
        f"--- tests/{path.relative_to(tests_dir).as_posix()} ---\n{path.read_text(encoding='utf-8')[:9000]}"
        for path in sources
        if path.is_file()
    ]
    return "\n\n".join([FRAMEWORK_CONTRACT, *blocks])


def strip_fences(text: str) -> str:
    """Removes Markdown code fences, including an unterminated opening fence from a truncated reply."""
    if fenced := re.search(r"```(?:python|py)?[^\n]*\n(.*?)```", text, re.DOTALL):
        return fenced[1].strip() + "\n"
    text = re.sub(r"^\s*```[^\n]*\n", "", text)
    return re.sub(r"\n```\s*$", "", text).strip() + "\n"


def _find_case(db: Database, case_id: str) -> Row:
    case = next((c for c in get_test_cases(db) if c["id"] == case_id), None)
    if not case:
        raise NotFoundError(f"Test case {case_id} not found")
    return case


def generate_spec(db: Database, tests_dir: Path, case_id: str) -> dict[str, str]:
    case = _find_case(db, case_id)
    if not ai_enabled():
        return {"mode": "template", "code": template_spec(case)}
    steps = "\n".join(f"{n}. {s['action']} → expected: {s['expected']}" for n, s in enumerate(case["steps"], 1))
    tags = ", ".join(json.dumps(t) for t in (case["id"], case["story_id"], "generated", case["priority"]))
    reply = ask(
        claude,
        f"{APP_CONTEXT}\n\n{_framework_context(tests_dir)}\n\n"
        "Use only APIs shown above; never guess response shapes. "
        f"Write tests/specs/generated/{spec_filename(case_id)} implementing this test case. "
        f"Decorate the test with @pytest.mark.tags({tags}) and give it the test case title as its docstring.\n\n"
        f"Test case {case['id']}: {case['title']}\nType: {case['type']}\n"
        f"Preconditions: {case['preconditions'] or 'none'}\nSteps:\n{steps}",
        system="You write production-quality pytest code with Playwright for Python. Use only the fixtures and page "
        "objects provided, web-first assertions and no fixed waits. Output a single Python file and nothing else.",
        max_tokens=6000,
    )
    log_ai_usage(db, "spec-generation", reply)
    return {"mode": "ai", "code": strip_fences(reply.text)}


def save_spec(tests_dir: Path, case_id: str, code: str) -> str:
    """Validates a spec and writes it to ``tests/specs/generated``. Returns the path relative to the repository."""
    filename = spec_filename(case_id)
    code = code.replace("\r\n", "\n")
    if not re.search(rf"""mark\.tags\([^)]*["']{case_id}["']""", code):
        raise VerityError(f'The spec must be tagged @pytest.mark.tags("{case_id}", …) so results trace back to it')
    try:
        ast.parse(code, filename)
    except SyntaxError as error:
        raise VerityError(f"The spec must be valid Python (line {error.lineno}: {error.msg})") from error
    target = tests_dir / "specs" / "generated" / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(code, encoding="utf-8")
    return str(target.relative_to(ROOT) if target.is_relative_to(ROOT) else target)


# ------------------------------------------------------------------ failure triage
def _spec_snippet(tests_dir: Path, location: str | None) -> str:
    if not location:
        return ""
    match = re.match(r"(.+?):(\d+)", location)
    if not match:
        return ""
    file, line = match[1], int(match[2])
    for candidate in (tests_dir / file, tests_dir / "specs" / file, tests_dir.parent / file):
        if candidate.is_file():
            lines = candidate.read_text(encoding="utf-8").split("\n")
            start = max(0, line - 25)
            return "\n".join(f"{n}: {text}" for n, text in enumerate(lines[start : line + 5], start + 1))
    return ""


def ai_triage(db: Database, data_dir: Path, tests_dir: Path, defect_id: int) -> Triage:
    defect = db.get("SELECT * FROM defects WHERE id = ?", defect_id)
    if not defect:
        raise NotFoundError("Defect not found")
    case = next((c for c in get_test_cases(db) if c["id"] == defect["test_case_id"]), None)
    story = next((s for s in get_stories(db) if s["id"] == defect["story_id"]), None)
    latest = db.get("SELECT error_location FROM results WHERE defect_id = ? ORDER BY id DESC LIMIT 1", defect_id)
    images: list[Image] = []
    shot = next((e for e in load_json(defect["evidence"], []) if e["contentType"] == "image/png"), None)
    if shot and (path := data_dir / shot["path"]).is_file() and path.stat().st_size < MAX_IMAGE_BYTES:
        images.append(Image(base64.b64encode(path.read_bytes()).decode()))
    others = db.all(
        f"SELECT id, title FROM defects WHERE id != ? AND status IN ({','.join('?' * len(OPEN_STATUSES))})",
        defect_id,
        *OPEN_STATUSES,
    )

    requirement = "unknown"
    if story:
        criteria = "\n".join(f"- {a['id']}: {a['text']}" for a in story["acceptance"])
        requirement = f"{story['id']} {story['title']}\n{criteria}"
    test_case = defect["test_title"] or defect["title"]
    if case:
        steps = "\n".join(f"- {s['action']} → {s['expected']}" for s in case["steps"])
        test_case = f"{case['id']} {case['title']}\n{steps}"
    executed = "\n".join(load_json(defect["steps"], []))
    duplicates = "\n".join(f"- {defect_key(o['id'])}: {o['title']}" for o in others) or "(none)"
    snippet = _spec_snippet(tests_dir, latest["error_location"] if latest else None)

    data, reply = ask(
        claude_json,
        f"{APP_CONTEXT}\n\nRequirement: {requirement}\n\nTest case: {test_case}\n\n"
        f"Error:\n{str(defect['error'] or defect['actual'] or '')[:3000]}\n\n"
        f"Steps executed:\n{executed[:2000]}\n\n"
        f"Test code around the failure:\n{snippet or '(not available)'}\n\n"
        f"Other open defects (for duplicate detection):\n{duplicates}\n\n"
        f"{'The screenshot taken at the moment of failure is attached.' if images else ''}\n\n"
        'Return {"category":"product-bug|test-issue|environment|flaky","confidence":0-1,'
        '"summary":"a clear defect title under 90 characters","rootCause":"2-3 sentences",'
        '"suggestedFix":"1-2 sentences","suggestedSeverity":"S1|S2|S3|S4","duplicateOf":"DEF-xxx or null"}',
        system="You are a senior QA engineer triaging an automated test failure. Decide whether it is a product bug, "
        "a test issue (wrong locator, outdated expectation, bad test data), an environment problem, or flaky "
        "behaviour. Ground every claim in the evidence provided.",
        images=images,
        max_tokens=900,
    )
    log_ai_usage(db, "triage", reply)
    try:
        triage = Triage.model_validate({**data, "mode": "ai", "model": reply.model})
    except (TypeError, ValidationError) as error:
        raise AiError("AI request failed: the reply was not a valid triage") from error
    if triage.duplicate_of == "null":
        triage.duplicate_of = None
    with db.tx():
        db.run(
            "UPDATE defects SET triage = ?, updated_at = ? WHERE id = ?",
            json.dumps(triage.to_json()),
            now_iso(),
            defect_id,
        )
        add_event(
            db,
            defect_id,
            "triage",
            f"AI triage: {triage.category} ({round(triage.confidence * 100)}%) — {triage.root_cause}",
            "ai",
        )
    return triage
