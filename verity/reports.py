"""Markdown reports (execution, test closure), their HTML rendering and the RTM export."""

from __future__ import annotations

import csv
import html
import io
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .ai import log_ai_usage
from .db import Database, Row
from .defects import OPEN_STATUSES, defect_key
from .errors import NotFoundError, VerityError
from .llm import ai_enabled, claude
from .metrics import NOT_RUN, flaky_tests, latest_by_test_case, mean_time_to_fix_hours, rtm
from .qa import get_test_cases
from .util import load_json, now_iso, parse_iso, percent, round_half_up

# Keys are the ones stored in settings and accepted by the API.
DEFAULT_EXIT_CRITERIA: dict[str, int | float | bool] = {
    "minPassRate": 95,
    "requireP1Pass": True,
    "maxOpenS1": 0,
    "maxOpenS2": 0,
    "minRequirementCoverage": 100,
    "maxFlakyRate": 5,
}


def exit_criteria(db: Database) -> dict[str, Any]:
    return {**DEFAULT_EXIT_CRITERIA, **db.setting("exit_criteria", {})}


def _cell(value: object) -> str:
    return str("" if value is None else value).replace("|", "\\|").replace("\n", " ")


def _date(value: str | None) -> str:
    return parse_iso(value).strftime("%Y-%m-%d %H:%M UTC") if value else "—"


def _table(header: list[str], rows: list[list[object]]) -> str:
    lines = [f"| {' | '.join(header)} |", f"|{'---|' * len(header)}"]
    lines += [f"| {' | '.join(str(c) for c in row)} |" for row in rows]
    return "\n".join(lines)


# ------------------------------------------------------------------ markdown -> HTML (for the subset we generate)
_SAFE_LINK = re.compile(r"\[([^\]]+)\]\(((?:https?://|/)[^)\s]*)\)")

REPORT_CSS = """
body{font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1.5rem;color:#1d1d1f}
h1{border-bottom:3px solid #4f46e5;padding-bottom:.4rem}h2{margin-top:2rem;color:#312e81}
table{border-collapse:collapse;width:100%;margin:.8rem 0;font-size:13.5px}
th,td{border:1px solid #d4d4d8;padding:.4rem .55rem;text-align:left;vertical-align:top}
th{background:#eef2ff}code{background:#f4f4f5;padding:0 .25rem;border-radius:3px}
blockquote{border-left:4px solid #4f46e5;margin:1rem 0;padding:.4rem 1rem;background:#f5f3ff}
@media print{body{margin:0}a{color:inherit}}
"""


def _inline(text: str) -> str:
    out = html.escape(text, quote=True)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    return _SAFE_LINK.sub(r'<a href="\2">\1</a>', out)


def md_to_html(markdown: str, title: str) -> str:
    out: list[str] = []
    lines = markdown.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if heading := re.match(r"^(#{1,3}) (.*)", line):
            level = len(heading[1])
            out.append(f"<h{level}>{_inline(heading[2])}</h{level}>")
        elif line.startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = re.split(r"(?<!\\)\|", lines[i][1:-1])
                rows.append([c.strip().replace("\\|", "|") for c in cells])
                i += 1
            head, body = rows[0], rows[2:]
            header = "".join(f"<th>{_inline(c)}</th>" for c in head)
            body_html = "".join(f"<tr>{''.join(f'<td>{_inline(c)}</td>' for c in r)}</tr>" for r in body)
            out.append(f"<table><thead><tr>{header}</tr></thead><tbody>{body_html}</tbody></table>")
            continue
        elif line.startswith("- "):
            items: list[str] = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{_inline(lines[i][2:])}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue
        elif line.startswith("> "):
            out.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
        i += 1
    body = "\n".join(out)
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
        f"<style>{REPORT_CSS}</style></head><body>{body}</body></html>"
    )


# ------------------------------------------------------------------ execution report (one run)
def execution_report(db: Database, run_id: int, *, base_url: str, public_url: str) -> str:
    run = db.get("SELECT * FROM runs WHERE id = ?", run_id)
    if not run:
        raise NotFoundError(f"Run {run_id} not found")
    results = db.all("SELECT * FROM results WHERE run_id = ? ORDER BY outcome, title", run_id)
    failed = [r for r in results if r["outcome"] == "failed"]
    flaky = [r for r in results if r["outcome"] == "flaky"]
    by_project: dict[str, Counter[str]] = {}
    for result in results:
        by_project.setdefault(result["project"], Counter())[result["outcome"]] += 1
    faults = load_json(run["faults"], [])
    executed = run["total"] - run["skipped"]

    def ids(result: Row) -> str:
        return ", ".join(load_json(result["test_case_ids"], []))

    blocks = [
        f"# Test Execution Report — Run #{run_id}",
        f"**Suite:** {run['label']} · **Status:** {run['status'].upper()} · **Started:** {_date(run['started_at'])}"
        f" · **Duration:** {int(round_half_up(run['duration_ms'] / 1000))} s",
        f"**Application under test:** {base_url} · **Projects:** {', '.join(load_json(run['projects'], []))}"
        f" · **Trigger:** {run['trigger']}",
        f"> Fault injection active during this run: {', '.join(faults)}" if faults else "",
        "## Summary",
        _table(
            ["Total", "Passed", "Failed", "Flaky", "Skipped", "Pass rate"],
            [
                [
                    run["total"],
                    run["passed"],
                    run["failed"],
                    run["flaky"],
                    run["skipped"],
                    f"{percent(run['passed'] + run['flaky'], executed)}%",
                ]
            ],
        ),
        "## By project",
        _table(
            ["Project", "Passed", "Failed", "Flaky", "Skipped"],
            [[p, c["passed"], c["failed"], c["flaky"], c["skipped"]] for p, c in by_project.items()],
        ),
        "## Failures",
        _table(
            ["Test case", "Test", "Project", "Error", "Defect"],
            [
                [
                    ids(r) or "—",
                    _cell(r["title"]),
                    r["project"],
                    _cell((r["error_message"] or "").split("\n")[0][:160]),
                    defect_key(r["defect_id"]) if r["defect_id"] else "—",
                ]
                for r in failed
            ],
        )
        if failed
        else "No failures.",
        "## Flaky tests (passed on retry)",
        "\n".join(
            f"- {ids(r)} {r['title']} ({r['project']}, {r['retries']} retr{'y' if r['retries'] == 1 else 'ies'})"
            for r in flaky
        )
        or "None.",
        "## Artefacts",
        f"- HTML report: {public_url}/files/runs/{run_id}/html/index.html",
        f"- JUnit XML: {public_url}/files/runs/{run_id}/junit.xml",
        f"_Generated {_date(now_iso())} by Verity QA._",
    ]
    return "\n\n".join(block for block in blocks if block)


# ------------------------------------------------------------------ closure report (a test cycle)
@dataclass
class ClosureReport:
    data: dict[str, Any]
    markdown: str


def _ai_summary(db: Database, data: dict[str, Any], open_defects: list[Row]) -> str:
    listed = [
        {"key": defect_key(d["id"]), "title": d["title"], "severity": d["severity"], "status": d["status"]}
        for d in open_defects
    ]
    try:
        reply = claude(
            "Write a 120-180 word executive summary (plain text, no headings) of this test cycle. Mention the "
            "recommendation, the main risks (name the open defects) and what must happen before release.\n\n"
            f"{ {**data, 'openDefects': listed} }",
            system="You are a QA lead writing the executive summary of a test closure report for engineering and "
            "product leadership. Be factual, concise and specific.",
            max_tokens=500,
        )
    except Exception as error:  # the report must still be produced when the model is unavailable
        return f"(AI summary unavailable: {error})"
    log_ai_usage(db, "closure-summary", reply)
    return reply.text.strip()


def closure_report(
    db: Database,
    *,
    base_url: str,
    last_runs: int = 10,
    title: str | None = None,
    ai: bool = False,
) -> ClosureReport:
    """Summarises the last ``last_runs`` finished runs against the exit criteria with a release recommendation."""
    last_runs = max(1, min(last_runs, 40))
    runs = db.all("SELECT * FROM runs WHERE status IN ('passed','failed') ORDER BY id DESC LIMIT ?", last_runs)[::-1]
    if not runs:
        raise VerityError("No finished runs yet. Run a suite first.")
    since_run, cycle_start = runs[0]["id"], runs[0]["started_at"]
    criteria = exit_criteria(db)
    cases = get_test_cases(db, include_drafts=False)
    latest = latest_by_test_case(db, since_run)

    def status(case_id: str) -> str:
        return latest.get(case_id, NOT_RUN)["status"]

    executed = [c for c in cases if status(c["id"]) not in ("not-run", "skipped")]
    passed = [c for c in cases if status(c["id"]) in ("passed", "flaky")]
    failed = [c for c in cases if status(c["id"]) == "failed"]
    blocked = [c for c in cases if status(c["id"]) == "blocked"]
    p1 = [c for c in cases if c["priority"] == "P1"]
    p1_passed = [c for c in p1 if status(c["id"]) in ("passed", "flaky")]
    matrix = rtm(db, since_run)
    acceptance = [a for story in matrix for a in story["acceptanceStatus"]]
    covered = [a for a in acceptance if a["status"] != "uncovered"]
    verified = [a for a in acceptance if a["status"] == "passed"]
    defects = db.all(
        f"""SELECT * FROM defects WHERE created_at >= ? OR status IN ({",".join("?" * len(OPEN_STATUSES))})
            OR status = 'Fixed' ORDER BY id""",
        cycle_start,
        *OPEN_STATUSES,
    )
    open_defects = [d for d in defects if d["status"] in (*OPEN_STATUSES, "Fixed")]
    open_by_severity = {s: sum(d["severity"] == s for d in open_defects) for s in ("S1", "S2", "S3", "S4")}
    pass_rate = percent(len(passed), len(executed))
    flaky_rate = percent(sum(r["flaky"] for r in runs), sum(r["total"] - r["skipped"] for r in runs))
    coverage = percent(len(covered), len(acceptance))

    def check(name: str, actual: str, met: bool, critical: bool = False) -> dict[str, Any]:
        return {"name": name, "actual": actual, "met": met, "critical": critical}

    checks = [
        check(
            f"Pass rate of executed test cases ≥ {criteria['minPassRate']}%",
            f"{pass_rate}%",
            pass_rate >= criteria["minPassRate"],
        ),
        check(
            "All P1 test cases executed and passed",
            f"{len(p1_passed)}/{len(p1)}",
            not criteria["requireP1Pass"] or len(p1_passed) == len(p1),
            critical=True,
        ),
        check(
            f"Open S1 (blocker) defects ≤ {criteria['maxOpenS1']}",
            str(open_by_severity["S1"]),
            open_by_severity["S1"] <= criteria["maxOpenS1"],
            critical=True,
        ),
        check(
            f"Open S2 (major) defects ≤ {criteria['maxOpenS2']}",
            str(open_by_severity["S2"]),
            open_by_severity["S2"] <= criteria["maxOpenS2"],
        ),
        check(
            f"Acceptance criteria covered by tests ≥ {criteria['minRequirementCoverage']}%",
            f"{coverage}%",
            coverage >= criteria["minRequirementCoverage"],
        ),
        check(
            f"Flaky result rate ≤ {criteria['maxFlakyRate']}%", f"{flaky_rate}%", flaky_rate <= criteria["maxFlakyRate"]
        ),
    ]
    if all(c["met"] for c in checks):
        recommendation = "GO"
    elif all(c["met"] for c in checks if c["critical"]):
        recommendation = "GO WITH KNOWN RISKS"
    else:
        recommendation = "NO-GO"

    data: dict[str, Any] = {
        "title": title or "Test Closure Report — ShopLite",
        "generatedAt": now_iso(),
        "cycle": {"from": cycle_start, "to": runs[-1]["finished_at"] or runs[-1]["started_at"], "runs": len(runs)},
        "scope": {
            "stories": len(matrix),
            "testCases": len(cases),
            "automated": sum(c["automation"] == "automated" for c in cases),
            "manual": sum(c["automation"] == "manual" for c in cases),
        },
        "execution": {
            "planned": len(cases),
            "executed": len(executed),
            "passed": len(passed),
            "failed": len(failed),
            "blocked": len(blocked),
            "notRun": len(cases) - len(executed) - len(blocked),
            "passRate": pass_rate,
        },
        "coverage": {
            "acceptance": len(acceptance),
            "covered": len(covered),
            "verified": len(verified),
            "pct": coverage,
        },
        "defects": {
            "found": sum(d["created_at"] >= cycle_start for d in defects),
            "open": len(open_defects),
            "openBySeverity": open_by_severity,
            "mttrHours": mean_time_to_fix_hours(defects),
            "reopened": sum(d["reopen_count"] or 0 for d in defects),
        },
        "flakyRate": flaky_rate,
        "checks": checks,
        "recommendation": recommendation,
        "executiveSummary": "",
    }
    if ai and ai_enabled():
        data["executiveSummary"] = _ai_summary(db, data, open_defects)
    if not data["executiveSummary"]:
        data["executiveSummary"] = (
            f"Across {len(runs)} run(s), {len(executed)} of {len(cases)} test cases were executed with a {pass_rate}% "
            f"pass rate. {len(open_defects)} defect(s) remain open or awaiting verification "
            f"(S1: {open_by_severity['S1']}, S2: {open_by_severity['S2']}). {coverage}% of acceptance criteria are "
            f"covered by tests and {percent(len(verified), len(acceptance))}% are verified by passing tests. "
            f"Recommendation: {recommendation}."
        )
    return ClosureReport(data, _closure_markdown(db, data, base_url, runs, cases, matrix, open_defects, status))


def _closure_markdown(db, data, base_url, runs, cases, matrix, open_defects, status) -> str:
    execution, defects, scope = data["execution"], data["defects"], data["scope"]
    criteria_count = data["coverage"]["acceptance"]
    uncovered = criteria_count - data["coverage"]["covered"]
    types = Counter(c["type"] for c in cases)
    failing = [c["id"] for c in cases if status(c["id"]) == "failed"]
    flaky = [f["testCaseId"] or f["title"] for f in flaky_tests(db)]
    manual_done = sum(c["automation"] == "manual" and status(c["id"]) != "not-run" for c in cases)
    open_by_severity = defects["openBySeverity"]

    risks = []
    if failing:
        risks.append(f"- {len(failing)} test case(s) failing: {', '.join(failing)}")
    if flaky:
        risks.append(f"- Flaky tests to stabilise: {', '.join(flaky)}")
    if uncovered:
        risks.append(f"- {uncovered} acceptance criteria without tests")
    risks.append(f"- Manual test cases executed: {manual_done}/{scope['manual']}")

    known_issues = "No open defects."
    if open_defects:
        known_issues = "### Open defects (known issues)\n\n" + _table(
            ["Defect", "Severity", "Status", "Title", "Story", "Linear"],
            [
                [
                    defect_key(d["id"]),
                    d["severity"],
                    d["status"],
                    _cell(d["title"]),
                    d["story_id"] or "—",
                    d["linear_identifier"] or "—",
                ]
                for d in open_defects
            ],
        )

    blocks = [
        f"# {data['title']}",
        f"**Cycle:** {_date(data['cycle']['from'])} → {_date(data['cycle']['to'])} ({len(runs)} runs)"
        f" · **Generated:** {_date(data['generatedAt'])}",
        f"> Recommendation: **{data['recommendation']}**",
        "## 1. Executive summary",
        data["executiveSummary"],
        "## 2. Scope",
        "\n".join(
            [
                f"- Application under test: ShopLite ({base_url})",
                f"- {len(matrix)} user stories, {criteria_count} acceptance criteria",
                f"- {len(cases)} active test cases: {scope['automated']} automated, {scope['manual']} manual",
                f"- Test types: {', '.join(f'{t} {n}' for t, n in types.items())}",
                "- Out of scope: load testing at production scale, payment-provider integration (sandbox cards only)",
            ]
        ),
        "## 3. Execution summary",
        _table(
            ["Planned", "Executed", "Passed", "Failed", "Blocked", "Not run", "Pass rate"],
            [
                [
                    execution["planned"],
                    execution["executed"],
                    execution["passed"],
                    execution["failed"],
                    execution["blocked"],
                    execution["notRun"],
                    f"{execution['passRate']}%",
                ]
            ],
        ),
        "### Runs in this cycle",
        _table(
            ["Run", "Suite", "Started", "Passed", "Failed", "Flaky", "Status"],
            [
                [
                    f"#{r['id']}",
                    _cell(r["label"]),
                    _date(r["started_at"]),
                    r["passed"],
                    r["failed"],
                    r["flaky"],
                    r["status"],
                ]
                for r in runs
            ],
        ),
        "## 4. Requirement coverage (traceability)",
        _table(
            ["Story", "Title", "Acceptance criteria", "Verified", "Test cases", "Open defects", "Status"],
            [
                [
                    s["id"],
                    _cell(s["title"]),
                    len(s["acceptanceStatus"]),
                    sum(a["status"] == "passed" for a in s["acceptanceStatus"]),
                    len(s["testCases"]),
                    len(s["defects"]),
                    s["status"],
                ]
                for s in matrix
            ],
        ),
        "## 5. Defect summary",
        f"Found this cycle: **{defects['found']}** · Open or awaiting verification: **{len(open_defects)}**"
        f" · Reopened: {defects['reopened']} · Mean time to fix: "
        f"{'—' if defects['mttrHours'] is None else defects['mttrHours']} h",
        _table(
            ["Severity", "S1 blocker", "S2 major", "S3 minor", "S4 trivial"],
            [["Open", open_by_severity["S1"], open_by_severity["S2"], open_by_severity["S3"], open_by_severity["S4"]]],
        ),
        known_issues,
        "## 6. Exit criteria",
        _table(
            ["Criterion", "Actual", "Met"],
            [
                [
                    f"{c['name']}{' (release-blocking)' if c['critical'] else ''}",
                    c["actual"],
                    "✅ Yes" if c["met"] else "❌ No",
                ]
                for c in data["checks"]
            ],
        ),
        "## 7. Risks and quality notes",
        "\n".join(risks),
        "## 8. Sign-off",
        _table(
            ["Role", "Name", "Decision", "Date"],
            [[role, "", "", ""] for role in ("QA lead", "Engineering lead", "Product owner")],
        ),
    ]
    return "\n\n".join(blocks)


def rtm_csv(db: Database) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow(["Story", "Story title", "Acceptance criterion", "Criterion", "Test cases", "Status"])
    for story in rtm(db):
        for criterion in story["acceptanceStatus"]:
            writer.writerow(
                [
                    story["id"],
                    story["title"],
                    criterion["id"],
                    criterion["text"],
                    " ".join(criterion["testCases"]),
                    criterion["status"],
                ]
            )
    return buffer.getvalue()
