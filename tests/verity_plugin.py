"""The Verity pytest plugin.

* ``--project`` / ``--grep`` / ``--grep-invert`` with Playwright's semantics
* ``@pytest.mark.tags(...)`` for test-case, story and suite tags
* per-attempt recording (errors, steps, evidence) that survives reruns and xdist
* results.json, progress lines, JUnit and HTML reports in ``RUN_DIR``
"""
from __future__ import annotations

import base64
import hashlib
import inspect
import os
import re
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pytest_html import extras

from tests.support import errors, recorder
from tests.support.reporting import RunReporter
from tests.support.settings import SPECS_DIR, TESTS_DIR, retries, run_dir

BROWSER_PROJECTS = ("chromium", "mobile", "firefox", "webkit")
CROSS_BROWSER_PROJECTS = ("firefox", "webkit")
DEFAULT_PROJECTS = ("api", "chromium", "mobile")


@dataclass
class TestMeta:
    """What the reports need to know about one selected test."""

    __test__ = False  # not a test class

    project: str
    title: str
    title_path: list[str]
    tags: list[str]
    key: str
    file: str
    line: int


META = pytest.StashKey[TestMeta]()
HISTORY = pytest.StashKey[list[recorder.Attempt]]()


# ------------------------------------------------------------------ configuration


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("verity")
    group.addoption("--project", action="append", default=[], help="api, chromium, mobile, firefox or webkit")
    group.addoption("--grep", help="only tests whose title and tags match this regular expression")
    group.addoption("--grep-invert", help="skip tests whose title and tags match this regular expression")
    group.addoption("--update-snapshots", action="store_true", help="rewrite the visual baselines")


def _is_worker(config: pytest.Config) -> bool:
    return hasattr(config, "workerinput")


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> None:
    workers = int(os.environ.get("WORKERS") or 0)
    if workers > 1 and config.option.numprocesses is None and not _is_worker(config):
        config.option.numprocesses = workers


def selected_projects(config: pytest.Config) -> tuple[str, ...]:
    cross_browser = os.environ.get("CROSS_BROWSER") == "1"
    available = DEFAULT_PROJECTS + (CROSS_BROWSER_PROJECTS if cross_browser else ())
    wanted = tuple(config.getoption("project")) or available
    if unknown := set(wanted) - set(available):
        raise pytest.UsageError(
            f"Unknown project(s): {', '.join(sorted(unknown))}. Available: {', '.join(available)}"
            " (firefox and webkit need CROSS_BROWSER=1)."
        )
    return wanted


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "tags(*names): test-case, story and suite tags, without the @")
    selected_projects(config)
    if config.option.tbstyle == "auto":
        # Long tracebacks print function arguments, which could put secrets (API keys) into reports.
        config.option.tbstyle = "short"
    if config.option.reruns is None:
        config.option.reruns = retries()
    if not config.option.collectonly:
        out = run_dir()
        config.option.xmlpath = config.option.xmlpath or str(out / "junit.xml")
        if not config.option.htmlpath:
            config.option.htmlpath = str(out / "html" / "index.html")
            config.option.self_contained_html = True
    if not _is_worker(config):
        config.pluginmanager.register(RunReporter(config), "verity-reporter")


# ------------------------------------------------------------------ selection


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Every spec runs once per project it could belong to; collection then narrows that down."""
    path = metafunc.definition.path
    if "project" in metafunc.fixturenames and path.is_relative_to(SPECS_DIR):
        candidates = ("api",) if path.is_relative_to(SPECS_DIR / "api") else BROWSER_PROJECTS
        metafunc.parametrize("project", candidates, indirect=True)


def _project_accepts(project: str, tags: list[str]) -> bool:
    match project:
        case "chromium":
            return "@mobile-only" not in tags
        case "mobile":
            return "@mobile" in tags or "@mobile-only" in tags
        case "firefox" | "webkit":
            return "@smoke" in tags and "@visual" not in tags
        case _:
            return True


def _doc_title(obj: object, fallback: str) -> str:
    doc = inspect.getdoc(obj)
    return doc.splitlines()[0].removesuffix(".") if doc else fallback


def _title(item: pytest.Function, params: dict[str, Any]) -> str:
    """Docstring first line (``{param}`` placeholders filled in), else the function name in words."""
    fallback = item.originalname.removeprefix("test_").replace("_", " ")
    title = _doc_title(item.function, fallback)
    if params and "{" in title:
        try:
            return title.format(**params)
        except (KeyError, IndexError, ValueError, AttributeError):
            return title  # braces that are not placeholders
    if params:
        return f"{title} [{', '.join(map(str, params.values()))}]"
    return title


def _describe(item: pytest.Function) -> TestMeta:
    params = dict(item.callspec.params)
    project = params.pop("project")
    names: list[str] = []
    # iter_markers() yields the closest marker first; class and module tags should lead.
    for marker in reversed(list(item.iter_markers("tags"))):
        names += [f"@{name.lstrip('@')}" for name in marker.args]
    tags = list(dict.fromkeys(names))
    title = _title(item, params)
    file = item.path.relative_to(TESTS_DIR).as_posix()
    groups = [_doc_title(node.obj, node.name) for node in item.listchain() if isinstance(node, pytest.Class)]
    node_id, bracket, ids = item.nodeid.partition("[")
    others = re.sub(rf"^{project}(-|$)", "", ids.removesuffix("]"))  # the project id comes first
    stable_id = f"{node_id}[{others}]" if bracket and others else node_id
    return TestMeta(
        project=project,
        title=title,
        title_path=[project, file, *groups, title],
        tags=tags,
        key=f"{project}::{stable_id}",
        file=file,
        line=(item.location[1] or 0) + 1,
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    projects = selected_projects(config)
    grep = config.getoption("grep")
    grep_invert = config.getoption("grep_invert")
    selected: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    registered: set[str] = set()
    for item in items:
        if not (isinstance(item, pytest.Function) and item.path.is_relative_to(SPECS_DIR)):
            selected.append(item)
            continue
        meta = _describe(item)
        haystack = " ".join([meta.title, *meta.tags])
        if (
            meta.project not in projects
            or not _project_accepts(meta.project, meta.tags)
            or (grep and not re.search(grep, haystack))
            or (grep_invert and re.search(grep_invert, haystack))
        ):
            deselected.append(item)
            continue
        for tag in meta.tags:
            name = re.sub(r"\W", "_", tag[1:]).lower()
            if name not in registered:
                config.addinivalue_line("markers", f"{name}: tag {tag}")
                registered.add(name)
            item.add_marker(getattr(pytest.mark, name))
        item.stash[META] = meta
        selected.append(item)
    items[:] = selected
    if deselected:
        config.hook.pytest_deselected(items=deselected)


# ------------------------------------------------------------------ recording


def _artifacts_dir(meta: TestMeta, attempt: int) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", meta.title).strip("-").lower()[:60]
    digest = hashlib.sha1(meta.key.encode()).hexdigest()[:8]
    return f"{meta.project}-{slug}-{digest}/attempt-{attempt + 1}"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, None, None]:
    if meta := item.stash.get(META, None):
        number = len(item.stash.setdefault(HISTORY, []))
        recorder.start(recorder.Attempt(number, run_dir() / "artifacts" / _artifacts_dir(meta, number)))
    return (yield)


@pytest.hookimpl(tryfirst=True)
def pytest_assertrepr_compare(op: str, left: object, right: object) -> None:
    """Remembers the operands of a failing ``assert``; returns None so pytest still explains it."""
    if attempt := recorder.current():
        attempt.comparison = (op, left, right)


def _record(meta: TestMeta, history: list[recorder.Attempt]) -> dict[str, Any]:
    """The results.json record for a test, given all of its attempts so far."""
    last = history[-1]
    first_failure = next((a for a in history if a.status == "failed"), None)
    flaky = last.status == "passed" and first_failure is not None
    # A flaky test keeps the evidence of its first failure so the cause stays visible.
    evidence = first_failure if flaky and first_failure else last
    return {
        "key": meta.key,
        "title": meta.title,
        "titlePath": meta.title_path,
        "file": meta.file,
        "line": meta.line,
        "project": meta.project,
        "tags": meta.tags,
        "testCaseIds": [t[1:] for t in meta.tags if re.fullmatch(r"@TC-\d+", t)],
        "storyIds": [t[1:] for t in meta.tags if re.fullmatch(r"@US-\d+", t)],
        "outcome": "flaky" if flaky else last.status,
        "durationMs": round(sum(a.duration_s for a in history) * 1000),
        "retries": len(history) - 1,
        "error": evidence.error,
        "steps": evidence.step_titles(),
        "attachments": evidence.attachments,
        "annotations": last.annotations,
    }


def _attach_to_html(report: pytest.TestReport, record: dict[str, Any]) -> None:
    """Embeds screenshots in the self-contained pytest-html report."""
    images = [
        extras.png(base64.b64encode(Path(a["path"]).read_bytes()).decode(), a["name"])
        for a in record["attachments"]
        if a["contentType"] == "image/png"
    ]
    report.extras = [*getattr(report, "extras", []), *images]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    meta = item.stash.get(META, None)
    attempt = recorder.current()
    if meta is None or attempt is None:
        return report
    attempt.duration_s += report.duration
    if report.skipped:
        attempt.status = "skipped"
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        recorder.annotate("skip", reason.removeprefix("Skipped: "))
    elif report.failed and call.excinfo and attempt.error is None:
        attempt.status = "failed"
        attempt.error = errors.describe(call.excinfo, attempt.comparison, report.longreprtext)
    if report.when == "teardown":
        history = item.stash[HISTORY]
        history.append(attempt)
        # A plain dict on the report travels from an xdist worker to the controller.
        report.verity = _record(meta, history)
        _attach_to_html(report, report.verity)
    return report
