"""Server-rendered pages and the forms they post."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from starlette.datastructures import FormData

from ..ai import ai_triage, generate_spec, generate_test_cases
from ..defects import SEVERITIES, NewDefect, get_defect, list_defects
from ..errors import UnavailableError, VerityError
from ..explorer import get_session, list_sessions
from ..metrics import CASE_STATUSES, overview, rtm
from ..qa import CASE_TYPES, PRIORITIES, StepDef
from ..reports import closure_report
from ..runner import DEFAULT_PROJECTS, RunRequest, grep_for_cases
from .deps import DashboardDep
from .rendering import redirect, render
from .security import csrf_form

router = APIRouter(dependencies=[Depends(csrf_form)], include_in_schema=False)
Form = Annotated[FormData, Depends(csrf_form)]

BOARD_COLUMNS = (
    ("New / Open", ("New", "Open", "Reopened")),
    ("In progress", ("In Progress",)),
    ("Fixed · awaiting re-test", ("Fixed",)),
    ("Verified", ("Verified",)),
    ("Closed / Rejected", ("Closed", "Rejected", "Duplicate")),
)
WORKFLOW = ("New", "Open", "In Progress", "Fixed", "Verified", "Closed")
CHARTERS = (
    "Try to break checkout validation with unusual but realistic input: unicode names, very long addresses, "
    "card numbers with spaces or dashes.",
    "Explore the cart: change quantities to extreme values, apply and remove promo codes, and check that totals "
    "always add up.",
    "Explore search and filters with odd queries (symbols, very long text, HTML) and verify results and empty "
    "states make sense.",
    "Walk the whole purchase journey as a first-time customer and report anything confusing, inconsistent or broken.",
)
CRITERIA_LABELS = {
    "minPassRate": "Minimum pass rate (%)",
    "requireP1Pass": "All P1 test cases must pass",
    "maxOpenS1": "Maximum open S1 defects",
    "maxOpenS2": "Maximum open S2 defects",
    "minRequirementCoverage": "Minimum acceptance-criteria coverage (%)",
    "maxFlakyRate": "Maximum flaky result rate (%)",
}
RESULT_ORDER = {"failed": 0, "flaky": 1, "passed": 2, "skipped": 3}


def _text(form: FormData, key: str) -> str:
    value = form.get(key, "")
    return value.replace("\r\n", "\n").strip() if isinstance(value, str) else ""


def _lines(form: FormData, key: str) -> list[str]:
    return [line.strip() for line in _text(form, key).split("\n") if line.strip()]


def _number(form: FormData, key: str, default: int) -> int:
    value = _text(form, key)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        raise VerityError(f"{key} must be a whole number") from None


# ------------------------------------------------------------------ overview
@router.get("/")
def overview_page(request: Request, app: DashboardDep):
    try:
        fault_score = app.fault_matrix()["score"]
    except UnavailableError:
        fault_score = None
    return render(
        request,
        "overview.html",
        {
            "data": overview(app.db),
            "active_run": app.runner.active(),
            "fault_score": fault_score,
        },
    )


# ------------------------------------------------------------------ requirements
@router.get("/requirements")
def requirements_page(request: Request, app: DashboardDep, open: str | None = None):
    stories = rtm(app.db)
    criteria = [a for story in stories for a in story["acceptanceStatus"]]
    return render(request, "requirements.html", {"stories": stories, "criteria": criteria, "open": open})


@router.post("/requirements/reload")
def reload_requirements(app: DashboardDep):
    issues = app.reload_qa()
    if issues.errors:
        return redirect("/requirements", f"QA files have {len(issues.errors)} error(s)", error=True)
    return redirect("/requirements", f"Reloaded · {len(issues.warnings)} warning(s)")


@router.post("/requirements/{story_id}/generate-tests")
def design_tests(story_id: str, app: DashboardDep):
    result = generate_test_cases(app.db, story_id)
    mode = "AI" if result["mode"] == "ai" else "rule-based"
    return redirect("/test-cases?status=draft", f"{len(result['ids'])} draft test case(s) created ({mode})")


# ------------------------------------------------------------------ test cases
@router.get("/test-cases")
def test_cases_page(
    request: Request,
    app: DashboardDep,
    q: str = "",
    story: str = "",
    type: str = "",
    automation: str = "",
    status: str = "",
):
    cases = app.test_cases()

    def matches(case: dict) -> bool:
        return (
            (not q or q.lower() in f"{case['id']} {case['title']}".lower())
            and (not story or case["story_id"] == story)
            and (not type or case["type"] == type)
            and (not automation or case["automation"] == automation)
            and (not status or (case["status"] == "draft" if status == "draft" else case["latest"]["status"] == status))
        )

    return render(
        request,
        "test_cases.html",
        {
            "cases": cases,
            "rows": [c for c in cases if matches(c)],
            "story_ids": [s["id"] for s in rtm(app.db)],
            "types": CASE_TYPES,
            "priorities": PRIORITIES,
            "statuses": [s for s in CASE_STATUSES if s != "skipped"] + ["draft"],
            "filters": {"q": q, "story": story, "type": type, "automation": automation, "status": status},
        },
    )


@router.post("/test-cases")
def new_test_case(app: DashboardDep, form: Form):
    steps = []
    for line in _lines(form, "steps"):
        action, _, expected = line.partition("|")
        if action.strip():
            steps.append(StepDef(action=action.strip(), expected=expected.strip() or "As specified"))
    case_id = app.create_test_case(
        title=_text(form, "title"),
        story_id=_text(form, "story_id"),
        type=_text(form, "type"),
        priority=_text(form, "priority"),
        steps=steps,
    )
    return redirect(f"/test-cases/{case_id}", f"{case_id} created")


def _render_case(request: Request, app: DashboardDep, case_id: str, generated: dict | None = None):
    case = app.test_case(case_id)
    return render(
        request,
        "test_case.html",
        {
            "case": case,
            "generated": generated,
            "grep": grep_for_cases([case_id]),
            "page_url": f"/test-cases/{case_id}",
        },
    )


@router.get("/test-cases/{case_id}")
def test_case_page(case_id: str, request: Request, app: DashboardDep):
    return _render_case(request, app, case_id)


@router.post("/test-cases/{case_id}/approve")
def approve_draft(case_id: str, app: DashboardDep):
    app.update_test_case(case_id, {"status": "active"})
    return redirect(f"/test-cases/{case_id}", f"{case_id} approved")


@router.post("/test-cases/{case_id}/discard")
def discard_draft(case_id: str, app: DashboardDep):
    app.delete_test_case(case_id)
    return redirect("/test-cases?status=draft", f"{case_id} discarded")


@router.post("/test-cases/{case_id}/manual-result")
def manual_execution(case_id: str, app: DashboardDep, form: Form):
    status, notes = _text(form, "status"), _text(form, "notes")
    app.record_manual_result(case_id, status, notes, _text(form, "tester") or None)
    if form.get("log_defect") and status == "fail":
        case = app.test_case(case_id)
        defect_id = app.log_defect(
            NewDefect(
                title=f"{case['title']} — failed in manual execution",
                severity="S2" if case["priority"] == "P1" else "S3",
                test_case_id=case_id,
                story_id=case["story_id"],
                steps=[s["action"] for s in case["steps"]],
                expected=" ".join(s["expected"] for s in case["steps"]),
                actual=notes or None,
            )
        )
        return redirect(f"/defects/{defect_id}", "Result recorded and defect logged")
    return redirect(f"/test-cases/{case_id}", "Result recorded")


@router.post("/test-cases/{case_id}/generate-spec")
def generate_spec_form(case_id: str, request: Request, app: DashboardDep):
    return _render_case(request, app, case_id, generate_spec(app.db, app.config.tests_dir, case_id))


@router.post("/test-cases/{case_id}/save-spec")
def save_spec_form(case_id: str, app: DashboardDep, form: Form):
    path = app.save_spec(case_id, _text(form, "code") + "\n")
    return redirect(f"/test-cases/{case_id}", f"Saved to {path}")


# ------------------------------------------------------------------ runs
@router.get("/runs")
def runs_page(request: Request, app: DashboardDep):
    return render(request, "runs.html", {"runs": app.runs(), "projects": DEFAULT_PROJECTS})


@router.post("/runs")
def start_run(app: DashboardDep, form: Form):
    suite = _text(form, "suite") or "smoke"
    run_id = app.runner.submit(
        RunRequest(
            suite=suite,
            grep=_text(form, "grep") or None if suite == "custom" else None,
            projects=[p for p in form.getlist("projects") if isinstance(p, str)],
            workers=_number(form, "workers", 1),
            label=_text(form, "label") or None,
        )
    )
    return redirect(f"/runs/{run_id}", f"Run #{run_id} queued")


@router.get("/runs/{run_id}")
def run_page(run_id: int, request: Request, app: DashboardDep, outcome: str = ""):
    run = app.run(run_id)
    results = sorted(
        (r for r in run["results"] if not outcome or r["outcome"] == outcome),
        key=lambda r: (RESULT_ORDER.get(r["outcome"], 9), r["title"]),
    )
    live = run["status"] in ("running", "queued")
    return render(
        request,
        "run.html",
        {
            "run": run,
            "results": results,
            "outcome": outcome,
            "live": live,
            "log": app.runner.log(run_id),
        },
    )


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, app: DashboardDep):
    cancelled = app.runner.cancel(run_id)
    return redirect(f"/runs/{run_id}", "Run cancelled" if cancelled else "That run is not active", error=not cancelled)


@router.post("/runs/{run_id}/rerun")
def rerun(run_id: int, app: DashboardDep):
    new_id = app.rerun_failures(run_id)
    return redirect(f"/runs/{new_id}", f"Run #{new_id} queued")


# ------------------------------------------------------------------ defects
@router.get("/defects")
def defects_page(request: Request, app: DashboardDep, view: str = "board", severity: str = ""):
    defects = list_defects(app.db)
    rows = [d for d in defects if not severity or d["severity"] == severity]
    return render(
        request,
        "defects.html",
        {
            "defects": defects,
            "rows": rows,
            "columns": [(title, [d for d in rows if d["status"] in statuses]) for title, statuses in BOARD_COLUMNS],
            "view": "table" if view == "table" else "board",
            "severity": severity,
            "severities": SEVERITIES,
        },
    )


@router.post("/defects")
def new_defect(app: DashboardDep, form: Form):
    defect_id = app.log_defect(
        NewDefect(
            title=_text(form, "title"),
            severity=_text(form, "severity"),
            story_id=_text(form, "story_id") or None,
            test_case_id=_text(form, "test_case_id") or None,
            steps=_lines(form, "steps"),
            expected=_text(form, "expected") or None,
            actual=_text(form, "actual") or None,
        )
    )
    return redirect(f"/defects/{defect_id}", "Defect logged")


@router.get("/defects/{defect_id}")
def defect_page(defect_id: int, request: Request, app: DashboardDep):
    defect = get_defect(app.db, defect_id)
    return render(
        request,
        "defect.html",
        {
            "defect": defect,
            "workflow": WORKFLOW if defect["status"] in WORKFLOW else (*WORKFLOW, defect["status"]),
            "severities": SEVERITIES,
            "grep": grep_for_cases([defect["test_case_id"]]) if defect["test_case_id"] else None,
        },
    )


@router.post("/defects/{defect_id}")
def update_defect(defect_id: int, app: DashboardDep, form: Form):
    status = _text(form, "status") or None
    note = _text(form, "note") or None
    severity = _text(form, "severity") or None
    app.update_defect(defect_id, status=status, severity=severity, title=_text(form, "title") or None, note=note)
    return redirect(f"/defects/{defect_id}", f"Moved to {status}" if status else "Defect updated")


@router.post("/defects/{defect_id}/triage")
def triage_defect(defect_id: int, app: DashboardDep):
    ai_triage(app.db, app.config.data_dir, app.config.tests_dir, defect_id)
    return redirect(f"/defects/{defect_id}", "AI triage complete")


@router.post("/defects/{defect_id}/linear")
def create_linear_issue(defect_id: int, app: DashboardDep):
    app.linear.push_defect(defect_id)
    return redirect(f"/defects/{defect_id}", "Linear issue created")


# ------------------------------------------------------------------ reports
@router.get("/reports")
def reports_page(request: Request, app: DashboardDep, runs: int = 10, ai: str = ""):
    report, problem = None, None
    try:
        report = closure_report(app.db, base_url=app.config.base_url, last_runs=runs)
    except VerityError as error:
        problem = str(error)
    return render(
        request,
        "reports.html",
        {
            "report": report.data if report else None,
            "problem": problem,
            "cycle": runs,
            "ai": ai == "1",
            "history": [r for r in app.runs() if r["total"]][:15],
        },
    )


# ------------------------------------------------------------------ AI lab
@router.get("/ai")
def ai_page(request: Request, app: DashboardDep, session: int | None = None):
    sessions = list_sessions(app.db)
    current_id = session or (sessions[0]["id"] if sessions else None)
    return render(
        request,
        "ai.html",
        {
            "sessions": sessions,
            "current": get_session(app.db, current_id) if current_id else None,
            "charters": CHARTERS,
        },
    )


@router.post("/ai/sessions")
def start_session(app: DashboardDep, form: Form):
    session_id = app.explorer.start(_text(form, "charter"), _number(form, "max_steps", 10), bool(form.get("signed_in")))
    mode = "AI" if app.meta()["ai"]["enabled"] else "heuristic monkey"
    return redirect(f"/ai?session={session_id}", f"Session #{session_id} started ({mode} mode)")


@router.post("/ai/sessions/{session_id}/findings/{index}/defect")
def log_finding(session_id: int, index: int, app: DashboardDep):
    defect_id = app.log_finding(session_id, index)
    return redirect(f"/defects/{defect_id}", "Finding logged as a defect")


# ------------------------------------------------------------------ fault injection
@router.get("/faults")
def faults_page(request: Request, app: DashboardDep):
    matrix, problem = None, None
    try:
        matrix = app.fault_matrix()
    except UnavailableError as error:
        problem = str(error)
    return render(request, "faults.html", {"matrix": matrix, "problem": problem})


@router.post("/faults/{fault_id}")
def toggle_fault(fault_id: str, app: DashboardDep, form: Form):
    enabled = _text(form, "enabled") == "1"
    app.set_fault(fault_id, enabled)
    return redirect("/faults", f"Fault {fault_id} switched {'on' if enabled else 'off'}")


@router.post("/faults/{fault_id}/ship-fix")
def ship_fix(fault_id: str, app: DashboardDep):
    fixed = app.ship_fix(fault_id)
    message = f"Fix shipped · {', '.join(fixed)} → Fixed" if fixed else "Fix shipped (no open defects linked yet)"
    return redirect("/faults", message)


# ------------------------------------------------------------------ settings & integrations
@router.get("/settings")
def settings_page(request: Request, app: DashboardDep):
    return render(
        request,
        "settings.html",
        {
            "linear": app.linear.status(),
            "settings": app.settings(),
            "criteria_labels": CRITERIA_LABELS,
        },
    )


@router.post("/settings/exit-criteria")
def save_exit_criteria(app: DashboardDep, form: Form):
    current = app.settings()["exitCriteria"]
    values = {
        key: bool(form.get(key)) if isinstance(value, bool) else _float(form, key) for key, value in current.items()
    }
    app.save_exit_criteria(values)
    return redirect("/settings", "Exit criteria saved")


def _float(form: FormData, key: str) -> float:
    try:
        return float(_text(form, key))
    except ValueError:
        raise VerityError(f"{key} must be a number") from None


@router.post("/settings/schedule")
def save_schedule(app: DashboardDep, form: Form):
    app.save_schedule(
        {
            "enabled": bool(form.get("enabled")),
            "hour": _number(form, "hour", 2),
            "suite": _text(form, "suite"),
        }
    )
    return redirect("/settings", "Schedule saved")


@router.post("/settings/linear-sync")
def linear_sync(app: DashboardDep, form: Form):
    result = app.linear_sync(_text(form, "what") or "all")
    return redirect("/settings", f"Linear sync: {', '.join(f'{v} {k}' for k, v in result.items())}")
