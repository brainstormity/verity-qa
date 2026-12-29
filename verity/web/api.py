"""The JSON API under ``/api``."""

from __future__ import annotations

from functools import partial
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from ..ai import ai_triage, generate_spec, generate_test_cases
from ..defects import NewDefect, get_defect, list_defects
from ..events import ACTIVITY
from ..explorer import get_session, list_sessions
from ..metrics import flaky_tests, overview, rtm
from ..qa import StepDef
from ..reports import closure_report, execution_report, md_to_html, rtm_csv
from ..runner import RunRequest
from .deps import DashboardDep
from .sse import event_stream

router = APIRouter(prefix="/api")


class _Body(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class TestCaseIn(_Body):
    title: str
    story_id: str
    covers: list[str] = Field(default_factory=list)
    type: str = "functional"
    priority: str = "P2"
    automation: str = "manual"
    preconditions: str | None = None
    steps: list[StepDef] = Field(default_factory=list)


class TestCasePatch(_Body):
    title: str | None = None
    type: str | None = None
    priority: str | None = None
    automation: str | None = None
    preconditions: str | None = None
    status: str | None = None
    steps: list[StepDef] | None = None


class ManualResultIn(_Body):
    status: str
    notes: str | None = None
    tester: str | None = None


class SpecIn(_Body):
    code: str


class RunIn(_Body):
    suite: str = "smoke"
    grep: str | None = None
    projects: list[str] = Field(default_factory=list)
    workers: int | None = None
    label: str | None = None
    from_run: int | None = Field(default=None, alias="fromRun")


class DefectIn(_Body):
    title: str
    severity: str = "S3"
    story_id: str | None = Field(default=None, alias="storyId")
    test_case_id: str | None = Field(default=None, alias="testCaseId")
    steps: list[str] = Field(default_factory=list)
    expected: str | None = None
    actual: str | None = None


class DefectPatch(_Body):
    status: str | None = None
    severity: str | None = None
    title: str | None = None
    note: str | None = None


class FaultIn(_Body):
    enabled: bool


class ExplorerIn(_Body):
    charter: str
    max_steps: int = Field(default=10, alias="maxSteps")
    signed_in: bool = Field(default=True, alias="signedIn")


class SyncIn(_Body):
    what: str = "all"


class SettingsIn(_Body):
    exit_criteria: dict[str, Any] | None = Field(default=None, alias="exitCriteria")
    schedule: dict[str, Any] | None = None


def _download(content: str, media_type: str, filename: str) -> Response:
    return Response(
        content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


# ------------------------------------------------------------------ meta & overview
@router.get("/meta")
def meta(app: DashboardDep):
    return app.meta()


@router.get("/overview")
def get_overview(app: DashboardDep):
    return {**overview(app.db), "activeRun": app.runner.active()}


@router.get("/events")
def events(app: DashboardDep):
    return event_stream(partial(app.hub.subscribe, ACTIVITY), named=False)


# ------------------------------------------------------------------ requirements & test cases
@router.get("/stories")
def stories(app: DashboardDep):
    return rtm(app.db)


@router.post("/qa/reload")
def reload_qa(app: DashboardDep):
    return app.reload_qa()


@router.post("/stories/{story_id}/generate-tests")
def generate_tests(story_id: str, app: DashboardDep):
    return generate_test_cases(app.db, story_id)


@router.get("/test-cases")
def test_cases(app: DashboardDep):
    return app.test_cases()


@router.get("/test-cases/{case_id}")
def test_case(case_id: str, app: DashboardDep):
    return app.test_case(case_id)


@router.post("/test-cases", status_code=201)
def create_test_case(body: TestCaseIn, app: DashboardDep):
    return {"id": app.create_test_case(**{name: getattr(body, name) for name in TestCaseIn.model_fields})}


@router.patch("/test-cases/{case_id}")
def update_test_case(case_id: str, body: TestCasePatch, app: DashboardDep):
    app.update_test_case(case_id, body.model_dump(exclude_unset=True))
    return {"ok": True}


@router.delete("/test-cases/{case_id}")
def delete_test_case(case_id: str, app: DashboardDep):
    app.delete_test_case(case_id)
    return {"ok": True}


@router.post("/test-cases/{case_id}/manual-result", status_code=201)
def manual_result(case_id: str, body: ManualResultIn, app: DashboardDep):
    app.record_manual_result(case_id, body.status, body.notes, body.tester)
    return {"ok": True}


@router.post("/test-cases/{case_id}/generate-spec")
def spec_generate(case_id: str, app: DashboardDep):
    return generate_spec(app.db, app.config.tests_dir, case_id)


@router.post("/test-cases/{case_id}/save-spec")
def spec_save(case_id: str, body: SpecIn, app: DashboardDep):
    return {"file": app.save_spec(case_id, body.code)}


# ------------------------------------------------------------------ runs
@router.get("/runs")
def runs(app: DashboardDep):
    return {"runs": app.runs(), "active": app.runner.active()}


@router.post("/runs", status_code=202)
def start_run(body: RunIn, app: DashboardDep):
    if body.suite == "rerun" and body.from_run is not None:
        return {"id": app.rerun_failures(body.from_run)}
    request = RunRequest(body.suite, body.grep, body.projects, body.workers, body.label, trigger="api")
    return {"id": app.runner.submit(request)}


@router.get("/runs/{run_id}")
def run(run_id: int, app: DashboardDep):
    return app.run(run_id)


@router.get("/runs/{run_id}/log")
def run_log(run_id: int, app: DashboardDep):
    return {"lines": app.runner.log(run_id)}


@router.get("/runs/{run_id}/events")
def run_events(run_id: int, app: DashboardDep):
    return event_stream(partial(app.runner.follow, run_id))


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, app: DashboardDep):
    return {"ok": app.runner.cancel(run_id)}


# ------------------------------------------------------------------ defects
@router.get("/defects")
def defects(app: DashboardDep):
    return list_defects(app.db)


@router.get("/defects/{defect_id}")
def defect(defect_id: int, app: DashboardDep):
    return get_defect(app.db, defect_id)


@router.post("/defects", status_code=201)
def create_defect(body: DefectIn, app: DashboardDep):
    return {"id": app.log_defect(NewDefect(**body.model_dump()))}


@router.patch("/defects/{defect_id}")
def update_defect(defect_id: int, body: DefectPatch, app: DashboardDep):
    return app.update_defect(defect_id, **body.model_dump())


@router.post("/defects/{defect_id}/triage")
def triage(defect_id: int, app: DashboardDep):
    return ai_triage(app.db, app.config.data_dir, app.config.tests_dir, defect_id).to_json()


@router.post("/defects/{defect_id}/linear")
def push_to_linear(defect_id: int, app: DashboardDep):
    app.linear.push_defect(defect_id)
    return get_defect(app.db, defect_id)


# ------------------------------------------------------------------ reports
@router.get("/reports/execution/{run_id}")
def execution(run_id: int, app: DashboardDep, format: str | None = None):
    markdown = execution_report(app.db, run_id, base_url=app.config.base_url, public_url=app.config.public_url)
    if format == "html":
        return HTMLResponse(md_to_html(markdown, f"Execution report — run {run_id}"))
    if format == "md":
        return _download(markdown, "text/markdown", f"execution-report-run-{run_id}.md")
    return JSONResponse({"md": markdown})


@router.get("/reports/closure")
def closure(
    app: DashboardDep,
    runs: int = 10,
    ai: str | None = None,
    title: str | None = Query(None, max_length=200),
    format: str | None = None,
):
    report = closure_report(app.db, base_url=app.config.base_url, last_runs=runs, ai=ai == "1", title=title)
    if format == "html":
        return HTMLResponse(md_to_html(report.markdown, report.data["title"]))
    if format == "md":
        return _download(report.markdown, "text/markdown", "test-closure-report.md")
    return JSONResponse({"data": report.data, "md": report.markdown})


@router.get("/reports/rtm.csv")
def rtm_export(app: DashboardDep):
    return _download(rtm_csv(app.db), "text/csv", "traceability-matrix.csv")


@router.get("/flaky")
def flaky(app: DashboardDep):
    return flaky_tests(app.db)


# ------------------------------------------------------------------ fault injection
@router.get("/faults")
def faults(app: DashboardDep):
    return app.fault_matrix()


@router.put("/faults/{fault_id}")
def set_fault(fault_id: str, body: FaultIn, app: DashboardDep):
    app.set_fault(fault_id, body.enabled)
    return app.fault_matrix()


@router.post("/faults/{fault_id}/ship-fix")
def ship_fix(fault_id: str, app: DashboardDep):
    fixed = app.ship_fix(fault_id)
    return {"fixed": fixed, "matrix": app.fault_matrix()}


# ------------------------------------------------------------------ exploratory agent
@router.get("/explorer")
def explorer_sessions(app: DashboardDep):
    return list_sessions(app.db)


@router.post("/explorer", status_code=202)
def start_explorer(body: ExplorerIn, app: DashboardDep):
    return {"id": app.explorer.start(body.charter, body.max_steps, body.signed_in)}


@router.get("/explorer/{session_id}")
def explorer_session(session_id: int, app: DashboardDep):
    return get_session(app.db, session_id)


@router.get("/explorer/{session_id}/events")
def explorer_events(session_id: int, app: DashboardDep):
    def subscribe(push):
        unsubscribe = app.hub.subscribe(f"explorer:{session_id}", push)
        session = app.db.get("SELECT status, summary, error FROM explorer_sessions WHERE id = ?", session_id)
        if not session or session["status"] != "running":  # finished before the client connected
            push("done", session or {"status": "missing"})
        return unsubscribe

    return event_stream(subscribe)


@router.post("/explorer/{session_id}/findings/{index}/defect", status_code=201)
def finding_to_defect(session_id: int, index: int, app: DashboardDep):
    return {"id": app.log_finding(session_id, index)}


# ------------------------------------------------------------------ integrations & settings
@router.get("/linear")
def linear_status(app: DashboardDep):
    return app.linear.status()


@router.post("/linear/sync")
def linear_sync(app: DashboardDep, body: SyncIn | None = None):
    return app.linear_sync(body.what if body else "all")


@router.get("/settings")
def settings(app: DashboardDep):
    return app.settings()


@router.put("/settings")
def save_settings(body: SettingsIn, app: DashboardDep):
    if body.exit_criteria:
        app.save_exit_criteria(body.exit_criteria)
    if body.schedule:
        app.save_schedule(body.schedule)
    return {"ok": True}
