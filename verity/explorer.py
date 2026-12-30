"""Exploratory testing agent: observe -> decide -> act over a real browser.

* observe: URL, accessibility tree (ARIA snapshot), screenshot
* decide:  a model picks the next action toward the charter and reports suspected bugs
           (without a key, a seeded "monkey" picks actions and feeds hostile inputs)
* act:     Playwright performs the action by role or label, as a user would

Deterministic oracles (5xx responses, uncaught exceptions, console errors) raise findings
in both modes. The agent never leaves the application's origin; every step is screenshotted
and the whole session is traced.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import random
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import BrowserContext, ConsoleMessage, Page, Request, Response, Route, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, ValidationError

from .ai import ask, log_ai_usage
from .config import Config
from .db import Database, Row
from .errors import NotFoundError, VerityError
from .events import Hub
from .llm import Image, ai_enabled, claude_json
from .util import load_json, now_iso

log = logging.getLogger(__name__)

HOSTILE_INPUTS = [
    "",
    "   ",
    "a" * 260,
    "<script>alert(1)</script>",
    "Zoë Ñandú 😀",
    "-1",
    "0",
    "99999999999",
    "' OR 1=1 --",
    "12a45",
    "4242 4242 4242 4242",
]
ACTION_TIMEOUT_MS = 4000

# Lists visible, interactable controls with their accessible names.
CANDIDATES_SCRIPT = r"""(() => {
  const out = [];
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
  };
  const controls = 'a[href], button:not([disabled]), input:not([type=hidden]), select';
  for (const el of Array.from(document.querySelectorAll(controls))) {
    if (!visible(el)) continue;
    const text = (el.getAttribute('aria-label') || el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    const id = el.getAttribute('id');
    const lab = id ? document.querySelector('label[for="' + id + '"]') : null;
    const label = lab ? lab.textContent.trim() : undefined;
    if (el.tagName === 'A') {
      const href = el.getAttribute('href') || '';
      if (href.startsWith('http') && !href.startsWith(location.origin)) continue;
      out.push({ kind: 'click', role: 'link', name: text });
    } else if (el.tagName === 'BUTTON') out.push({ kind: 'click', role: 'button', name: text });
    else if (el.tagName === 'SELECT') out.push({ kind: 'select', role: 'combobox', name: label || '', label });
    else out.push({ kind: 'fill', role: 'textbox', name: label || el.getAttribute('name') || '', label });
  }
  return out.filter((c) => c.name);
})()"""


class Action(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)

    type: str = "done"
    role: str | None = None
    name: str | None = None
    label: str | None = None
    value: str | None = None
    key: str | None = None
    url: str | None = None


class AiFinding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str
    severity: str = "S3"
    description: str = ""
    expected: str | None = None
    actual: str | None = None


def similar_title(a: str, b: str) -> bool:
    """Two findings are the same when their titles share most words (the agent rephrases what it reported)."""

    def words(title: str) -> set[str]:
        return {w for w in re.sub(r"[^a-z0-9 ]", " ", title.lower()).split() if len(w) > 2}

    first, second = words(a), words(b)
    if not first or not second:
        return False
    return len(first & second) / min(len(first), len(second)) >= 0.6


def list_sessions(db: Database) -> list[Row]:
    return db.all(
        "SELECT id, charter, mode, status, started_at, finished_at, max_steps, summary "
        "FROM explorer_sessions ORDER BY id DESC LIMIT 30"
    )


def get_session(db: Database, session_id: int) -> Row:
    row = db.get("SELECT * FROM explorer_sessions WHERE id = ?", session_id)
    if not row:
        raise NotFoundError("Session not found")
    return {**row, "steps": load_json(row["steps"], []), "findings": load_json(row["findings"], [])}


def _origin(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return parts.scheme, parts.netloc


def _perform(page: Page, action: Action, base_url: str) -> str:
    """Executes one action and describes what happened."""
    target = action.label or action.name or ""
    match action.type:
        case "click":
            role = action.role or "button"
            page.get_by_role(role, name=action.name).first.click(timeout=ACTION_TIMEOUT_MS)
            return f'clicked {role} "{action.name}"'
        case "fill":
            field = page.get_by_label(target).or_(page.get_by_role("textbox", name=action.name or target)).first
            field.fill(action.value or "", timeout=ACTION_TIMEOUT_MS)
            return f'typed {json.dumps((action.value or "")[:40], ensure_ascii=False)} into "{target}"'
        case "select":
            field = page.get_by_label(target).first
            options = field.locator("option").all_inner_texts()
            if not options:
                raise ValueError(f'"{target}" has no options')
            choice = action.value if action.value in options else options[min(1, len(options) - 1)]
            field.select_option(label=choice, timeout=ACTION_TIMEOUT_MS)
            return f'selected "{choice}" in "{target}"'
        case "press":
            page.keyboard.press(action.key or "Enter")
            return f"pressed {action.key or 'Enter'}"
        case "navigate":
            url = urljoin(base_url, action.url or "/")
            if _origin(url) != _origin(base_url):
                raise ValueError("Navigation outside the application under test is not allowed")
            page.goto(url, timeout=ACTION_TIMEOUT_MS)
            parts = urlsplit(url)
            return f"navigated to {parts.path}{f'?{parts.query}' if parts.query else ''}"
        case _:
            raise ValueError(f"unknown action type {action.type!r}")


class _Session:
    """State of one exploratory session, running on its own thread."""

    def __init__(self, explorer: Explorer, session_id: int, charter: str, max_steps: int, signed_in: bool, mode: str):
        self.db = explorer.db
        self.hub = explorer.hub
        self.config = explorer.config
        self.stopping = explorer.stopping
        self.id = session_id
        self.charter = charter
        self.max_steps = max_steps
        self.signed_in = signed_in
        self.mode = mode
        self.directory = self.config.explorer_dir / str(session_id)
        self.steps: list[dict[str, Any]] = []
        self.findings: list[dict[str, Any]] = []
        self.pending: list[dict[str, Any]] = []
        self.seen: set[str] = set()
        self.random = random.Random(session_id * 7919)

    # ---------------------------------------------------------------- oracles
    def _oracle(self, title: str, severity: str, description: str, oracle: str) -> None:
        if title not in self.seen:
            self.seen.add(title)
            self.pending.append({"title": title, "severity": severity, "description": description, "oracle": oracle})

    def _on_console(self, message: ConsoleMessage) -> None:
        if message.type == "error":
            self._oracle(f"Console error: {message.text[:100]}", "S3", message.text, "console-error")

    def _on_page_error(self, error: PlaywrightError) -> None:
        self._oracle(f"Uncaught exception: {error.message[:100]}", "S2", error.stack or error.message, "page-error")

    def _on_response(self, response: Response) -> None:
        if response.status >= 500:
            self._oracle(
                f"Server error {response.status} on {urlsplit(response.url).path}",
                "S2",
                f"{response.request.method} {response.url} returned {response.status}",
                "server-error",
            )

    def _guard(self, route: Route, request: Request) -> None:
        if request.is_navigation_request() and _origin(request.url) != _origin(self.config.base_url):
            route.fulfill(status=204)  # stay on the current page
        else:
            route.continue_()

    # ---------------------------------------------------------------- loop
    def _relative(self, path: Path) -> str:
        return path.relative_to(self.config.data_dir).as_posix()

    def _sign_in(self, context: BrowserContext) -> None:
        email = f"explorer+{self.id}-{int(time.time() * 1000)}@shop.test"
        context.request.post("/api/users", data={"name": "Explorer Agent", "email": email, "password": "Explore123"})
        context.request.post("/login", form={"email": email, "password": "Explore123", "next": "/"})

    def run(self) -> str:
        self.directory.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(base_url=self.config.base_url, viewport={"width": 1280, "height": 800})
                context.tracing.start(screenshots=True, snapshots=True)
                context.route("**/*", self._guard)
                page = context.new_page()
                page.on("console", self._on_console)
                page.on("pageerror", self._on_page_error)
                page.on("response", self._on_response)
                try:
                    if self.signed_in:
                        self._sign_in(context)
                    page.goto("/")
                    for index in range(1, self.max_steps + 1):
                        if self.stopping.is_set() or self._step(page, index) == "done":
                            break
                finally:
                    context.tracing.stop(path=self.directory / "trace.zip")
            finally:
                browser.close()
        from_ai = sum(f["oracle"] == "ai" for f in self.findings)
        return (
            f"{len(self.steps)} steps, {len(self.findings)} finding(s) "
            f"({from_ai} from AI judgement, {len(self.findings) - from_ai} from automatic oracles)."
        )

    def _step(self, page: Page, index: int) -> str:
        shot = self.directory / f"step-{index:02d}.jpg"
        page.screenshot(path=shot, type="jpeg", quality=60)
        finding: AiFinding | None = None
        if self.mode == "ai":
            thought, action, finding = self._decide_with_model(page, index, shot)
        else:
            thought, action = self._decide_randomly(page)

        ok = True
        if action.type == "done":
            outcome = "agent finished the charter"
        else:
            try:
                outcome = _perform(page, action, self.config.base_url)
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            except (PlaywrightError, ValueError) as error:
                ok = False
                outcome = f"could not {action.type}: {str(error).splitlines()[0][:120]}"

        step = {
            "index": index,
            "url": page.url,
            "thought": thought,
            "action": action.model_dump(exclude_none=True),
            "outcome": outcome,
            "ok": ok,
            "screenshot": self._relative(shot),
        }
        self.steps.append(step)
        self.hub.publish(f"explorer:{self.id}", "step", step)
        if finding and not any(similar_title(f["title"], finding.title) for f in self.findings):
            severity = finding.severity if finding.severity in ("S1", "S2", "S3", "S4") else "S3"
            self.pending.append({**finding.model_dump(exclude_none=True), "severity": severity, "oracle": "ai"})
        self._flush_findings(index, self._relative(shot))
        return action.type

    def _flush_findings(self, index: int, screenshot: str) -> None:
        pending, self.pending = self.pending, []
        for found in pending:
            entry = {**found, "step": index, "screenshot": screenshot}
            self.findings.append(entry)
            self.hub.publish(f"explorer:{self.id}", "finding", entry)
        self.db.run(
            "UPDATE explorer_sessions SET steps = ?, findings = ? WHERE id = ?",
            json.dumps(self.steps),
            json.dumps(self.findings),
            self.id,
        )

    # ---------------------------------------------------------------- decisions
    def _decide_with_model(self, page: Page, index: int, shot: Path) -> tuple[str, Action, AiFinding | None]:
        try:
            snapshot = page.locator("body").aria_snapshot(timeout=ACTION_TIMEOUT_MS)[:6000]
        except PlaywrightError:
            snapshot = ""
        history = "\n".join(
            f"{s['index']}. {s['outcome']}{'' if s['ok'] else ' (failed)'} → {urlsplit(s['url']).path}"
            for s in self.steps[-8:]
        )
        reported = "\n".join(f"- {f['title']}" for f in self.findings)
        data, reply = ask(
            claude_json,
            f"Charter: {self.charter}\nStep {index} of {self.max_steps}. Current URL: {page.url}\n\n"
            f"Recent steps:\n{history or '(none yet)'}\n\n"
            f"Already reported (do not report again):\n{reported or '(nothing yet)'}\n\n"
            f"Accessibility snapshot of the page:\n{snapshot}\n\n"
            'Return {"thought":"short reasoning","action":{"type":"click|fill|select|press|navigate|done",'
            '"role":"button|link|checkbox|...","name":"accessible name","label":"field label for fill/select",'
            '"value":"text","key":"Enter","url":"/path"},"finding":null or {"title","severity":"S1|S2|S3|S4",'
            '"description","expected","actual"}}',
            system="You are an expert exploratory tester driving a browser. Pursue the charter, prefer unusual but "
            "realistic inputs, check that what you see matches what a careful user expects, and report concrete "
            "bugs only when the screen shows wrong behaviour. Never leave the site.",
            images=[Image(base64.b64encode(shot.read_bytes()).decode(), "image/jpeg")],
            max_tokens=700,
        )
        log_ai_usage(self.db, "explorer", reply)
        if not isinstance(data, dict):
            return "The model did not return a decision", Action(type="invalid"), None
        try:
            action = Action.model_validate(data.get("action") or {})
        except ValidationError:
            action = Action(type="invalid")
        try:
            finding = AiFinding.model_validate(data["finding"]) if data.get("finding") else None
        except ValidationError:
            finding = None
        return str(data.get("thought") or ""), action, finding

    def _decide_randomly(self, page: Page) -> tuple[str, Action]:
        options = page.evaluate(CANDIDATES_SCRIPT)
        if not options:
            return "Monkey step: nothing to interact with, go home", Action(type="navigate", url="/")
        pick = self.random.choice(options)
        if pick["kind"] == "fill":
            action = Action(
                type="fill",
                label=pick.get("label") or pick["name"],
                name=pick["name"],
                value=self.random.choice(HOSTILE_INPUTS),
            )
        elif pick["kind"] == "select":
            action = Action(type="select", label=pick.get("label") or pick["name"])
        else:
            action = Action(type="click", role=pick["role"], name=pick["name"])
        thought = f"Monkey step: {action.type} on a random visible control"
        if action.type == "fill" and self.random.random() < 0.5:
            with contextlib.suppress(PlaywrightError, ValueError):  # the submit still exercises the form
                _perform(page, action, self.config.base_url)
            return f"{thought} then submit", Action(type="press", key="Enter")
        return thought, action


class Explorer:
    """Starts sessions, one at a time, on a background thread."""

    def __init__(self, db: Database, hub: Hub, config: Config) -> None:
        self.db = db
        self.hub = hub
        self.config = config
        self.stopping = threading.Event()
        self._busy = threading.Lock()
        self._thread: threading.Thread | None = None

    def recover(self) -> None:
        self.db.run(
            "UPDATE explorer_sessions SET status = 'error', error = 'Dashboard restarted during the session', "
            "finished_at = ? WHERE status = 'running'",
            now_iso(),
        )

    def stop(self) -> None:
        self.stopping.set()
        if self._thread:
            self._thread.join(timeout=20)

    def start(self, charter: str, max_steps: int = 10, signed_in: bool = True) -> int:
        charter = charter.strip()
        if not charter:
            raise VerityError("A charter is required")
        if not self._busy.acquire(blocking=False):
            raise VerityError("An exploratory session is already running")
        max_steps = max(3, min(max_steps, 25))
        mode = "ai" if ai_enabled() else "heuristic"
        session_id = self.db.insert(
            "INSERT INTO explorer_sessions(charter, mode, status, started_at, max_steps) VALUES(?,?, 'running', ?, ?)",
            charter,
            mode,
            now_iso(),
            max_steps,
        )
        session = _Session(self, session_id, charter, max_steps, signed_in, mode)
        self._thread = threading.Thread(target=self._run, args=(session,), name="explorer", daemon=True)
        self._thread.start()
        return session_id

    def _run(self, session: _Session) -> None:
        channel = f"explorer:{session.id}"
        try:
            summary = session.run()
            self.db.run(
                "UPDATE explorer_sessions SET status = 'done', finished_at = ?, summary = ? WHERE id = ?",
                now_iso(),
                summary,
                session.id,
            )
            done = {"status": "done", "summary": summary}
        except Exception as error:  # report any failure on the session instead of losing it with the thread
            log.exception("exploratory session %s failed", session.id)
            self.db.run(
                "UPDATE explorer_sessions SET status = 'error', error = ?, finished_at = ? WHERE id = ?",
                str(error),
                now_iso(),
                session.id,
            )
            done = {"status": "error", "error": str(error)}
        finally:
            self._busy.release()
        self.hub.publish(channel, "done", done)
