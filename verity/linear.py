"""Linear integration (GraphQL API).

* Push: user stories become issues labelled "User Story"; test cases become their sub-issues labelled
  "Test Case" (with steps and the latest result); defects become "Bug" issues with priority from severity,
  related to the story, in the workflow state matching the defect status.
* Pull: developers work defects in Linear. Moving a bug to a completed state marks it Fixed here, which
  queues it for automated re-test; a passing re-test verifies it and the result is commented back.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from functools import partial
from typing import Any

import httpx

from .db import Database, Row
from .defects import OPEN_STATUSES, add_event, defect_key, set_status
from .errors import NotFoundError, VerityError
from .metrics import latest_by_test_case
from .qa import get_stories, get_test_cases
from .util import load_json, now_iso

log = logging.getLogger(__name__)

API_URL = "https://api.linear.app/graphql"
PULL_INTERVAL_S = 120.0
SEVERITY_TO_PRIORITY = {"S1": 1, "S2": 2, "S3": 3, "S4": 4}  # 1 urgent … 4 low
PRIORITY_TO_LINEAR = {"P1": 2, "P2": 3, "P3": 4}
LABELS = {"User Story": "#5e6ad2", "Test Case": "#26b5ce", "Bug": "#eb5757", "Verity QA": "#4f46e5"}


class LinearError(VerityError):
    status = 502


class LinearClient:
    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        # Personal API keys are sent as-is; OAuth access tokens use the Bearer scheme.
        authorization = api_key if api_key.startswith("lin_api_") else f"Bearer {api_key}"
        self._http = httpx.Client(transport=transport, timeout=15.0, headers={"Authorization": authorization})

    def gql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = self._http.post(API_URL, json={"query": query, "variables": variables or {}})
        except httpx.HTTPError as error:
            raise LinearError(f"Linear: {error}") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        if errors := body.get("errors"):
            raise LinearError(f"Linear: {'; '.join(e.get('message', '?') for e in errors)}")
        if response.is_error or not body.get("data"):
            raise LinearError(f"Linear HTTP {response.status_code}")
        return body["data"]

    def viewer(self) -> dict[str, str]:
        return self.gql("query { viewer { id name email } }")["viewer"]

    def team(self, key: str) -> dict[str, Any]:
        data = self.gql(
            "query($key: String!) { teams(filter: { key: { eq: $key } }) "
            "{ nodes { id key name states { nodes { id name type position } } } } }",
            {"key": key},
        )
        nodes = data["teams"]["nodes"]
        if not nodes:
            raise LinearError(f'Linear team with key "{key}" not found')
        return {**nodes[0], "states": sorted(nodes[0]["states"]["nodes"], key=lambda s: s["position"])}

    def ensure_labels(self, team_id: str, wanted: dict[str, str]) -> dict[str, str]:
        existing = self.gql("query { issueLabels(first: 250) { nodes { id name team { id } } } }")["issueLabels"][
            "nodes"
        ]
        ids: dict[str, str] = {}
        for name, color in wanted.items():
            found = next(
                (
                    label
                    for label in existing
                    if label["name"].lower() == name.lower()
                    and (not label.get("team") or label["team"]["id"] == team_id)
                ),
                None,
            )
            if found:
                ids[name] = found["id"]
                continue
            created = self.gql(
                "mutation($input: IssueLabelCreateInput!) { issueLabelCreate(input: $input) "
                "{ success issueLabel { id } } }",
                {"input": {"name": name, "color": color, "teamId": team_id}},
            )
            ids[name] = created["issueLabelCreate"]["issueLabel"]["id"]
        return ids

    def create_issue(self, issue: dict[str, Any]) -> dict[str, Any]:
        data = self.gql(
            "mutation($input: IssueCreateInput!) { issueCreate(input: $input) "
            "{ success issue { id identifier url state { name } } } }",
            {"input": issue},
        )
        return data["issueCreate"]["issue"]

    def update_issue(self, issue_id: str, changes: dict[str, Any]) -> None:
        self.gql(
            "mutation($id: String!, $input: IssueUpdateInput!) { issueUpdate(id: $id, input: $input) { success } }",
            {"id": issue_id, "input": changes},
        )

    def comment(self, issue_id: str, body: str) -> None:
        self.gql(
            "mutation($input: CommentCreateInput!) { commentCreate(input: $input) { success } }",
            {"input": {"issueId": issue_id, "body": body}},
        )

    def relate(self, issue_id: str, related_issue_id: str) -> None:
        self.gql(
            "mutation($input: IssueRelationCreateInput!) { issueRelationCreate(input: $input) { success } }",
            {"input": {"issueId": issue_id, "relatedIssueId": related_issue_id, "type": "related"}},
        )

    def issue_states(self, ids: list[str]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for start in range(0, len(ids), 100):
            data = self.gql(
                "query($ids: [ID!]) { issues(first: 100, filter: { id: { in: $ids } }) "
                "{ nodes { id identifier state { name type } } } }",
                {"ids": ids[start : start + 100]},
            )
            found += data["issues"]["nodes"]
        return found

    def close(self) -> None:
        self._http.close()


# ------------------------------------------------------------------ mapping helpers
def state_for_status(states: list[dict[str, Any]], status: str) -> dict[str, Any] | None:
    """Picks the Linear workflow state that best matches a local defect status."""

    def by_type(kind: str) -> list[dict[str, Any]]:
        return [s for s in states if s["type"] == kind]

    def named(pattern: str, kind: str) -> dict[str, Any] | None:
        candidates = by_type(kind)
        matching = (s for s in candidates if re.search(pattern, s["name"], re.IGNORECASE))
        return next(matching, candidates[0] if candidates else None)

    def first(kind: str) -> dict[str, Any] | None:
        return next(iter(by_type(kind)), None)

    match status:
        case "New" | "Open" | "Reopened":
            return named("todo", "unstarted") or first("backlog")
        case "In Progress":
            return named("progress", "started")
        case "Fixed":
            return named("review|qa|test", "started")
        case "Verified" | "Closed":
            return first("completed")
        case "Rejected" | "Duplicate":
            return first("canceled")
        case _:
            return None


def status_from_linear(state_type: str, current: str) -> str | None:
    """Interprets a state change made by a developer as a local status change, or none."""
    if state_type == "completed" and current in OPEN_STATUSES:
        return "Fixed"
    if state_type == "canceled" and current in OPEN_STATUSES:
        return "Rejected"
    if state_type == "started" and current in ("New", "Open"):
        return "In Progress"
    return None


def defect_description(defect: Row, public_url: str) -> str:
    steps = load_json(defect.get("steps"), [])
    evidence = load_json(defect.get("evidence"), [])
    triage = load_json(defect.get("triage"), None)
    source = defect.get("source")
    origin = f"automated run #{defect.get('first_run_id')}" if source == "automation" else str(source)
    numbered = "\n".join(s if s.startswith("—") else f"{i}. {s}" for i, s in enumerate(steps, 1))
    error = defect.get("error")
    blocks = [
        f"**{defect_key(defect['id'])}** · Severity **{defect['severity']}** · Logged by Verity QA from {origin}",
        f"**Test case:** {defect.get('test_case_id') or '—'} · **Story:** {defect.get('story_id') or '—'}"
        f" · **Environment:** {defect.get('environment') or '—'}",
        "### Steps to reproduce",
        numbered or "_See linked test case._",
        "### Expected",
        str(defect.get("expected") or "—"),
        "### Actual",
        str(defect.get("actual") or "—"),
        f"### Error\n```\n{str(error)[:1500]}\n```" if error else "",
        f"### Triage\n{triage['category']}: {triage['rootCause']}\n\nSuggested fix: {triage['suggestedFix']}"
        if triage
        else "",
        "### Evidence\n" + "\n".join(f"- [{e['name']}]({public_url}/files/{e['path']})" for e in evidence)
        if evidence
        else "",
        f"[Open in Verity QA]({public_url}/defects/{defect['id']})",
    ]
    return "\n\n".join(block for block in blocks if block)


# ------------------------------------------------------------------ sync service
class LinearSync:
    def __init__(
        self,
        db: Database,
        client: LinearClient | None,
        team_key: str,
        *,
        public_url: str,
        auto_sync: bool = True,
    ) -> None:
        self.db = db
        self.client = client
        self.team_key = team_key
        self.public_url = public_url
        self.auto_sync = auto_sync
        self.last_error: str | None = None
        self.last_sync: str | None = None
        self._team: dict[str, Any] | None = None
        self._labels: dict[str, str] = {}
        self._lock = threading.RLock()  # one push at a time, so an issue is never created twice
        self._events: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()
        self._worker: threading.Thread | None = None

    @property
    def configured(self) -> bool:
        return bool(self.client and self.team_key)

    def _ready(self) -> tuple[LinearClient, dict[str, Any], dict[str, str]]:
        if not self.client or not self.team_key:
            raise VerityError("Linear is not configured: set LINEAR_API_KEY and LINEAR_TEAM_KEY in .env")
        with self._lock:
            if self._team is None:
                team = self.client.team(self.team_key)
                self._labels = self.client.ensure_labels(team["id"], LABELS)
                self._team = team
            return self.client, self._team, self._labels

    def status(self) -> dict[str, Any]:
        if not self.configured:
            return {"configured": False}
        try:
            client, team, _ = self._ready()
            user = client.viewer()["name"]
        except LinearError as error:
            return {"configured": True, "connected": False, "error": str(error)}
        return {
            "configured": True,
            "connected": True,
            "user": user,
            "team": f"{team['name']} ({team['key']})",
            "lastSync": self.last_sync,
        }

    def _upsert_issue(
        self,
        table: str,
        row: Row,
        issue: dict[str, Any],
        label: str,
        parent_id: str | None = None,
    ) -> None:
        client, team, labels = self._ready()
        if row["linear_id"]:
            client.update_issue(row["linear_id"], issue)
            return
        created = client.create_issue(
            {
                **issue,
                "teamId": team["id"],
                "labelIds": [labels[label], labels["Verity QA"]],
                **({"parentId": parent_id} if parent_id else {}),
            }
        )
        self.db.run(
            f"UPDATE {table} SET linear_id = ?, linear_identifier = ?, linear_url = ? WHERE id = ?",
            created["id"],
            created["identifier"],
            created["url"],
            row["id"],
        )

    def sync_stories(self) -> int:
        with self._lock:
            self._ready()
            cases = get_test_cases(self.db, include_drafts=False)
            stories = get_stories(self.db)
            for story in stories:
                description = "\n".join(
                    [
                        story["story"],
                        "### Acceptance criteria",
                        *[f"- **{a['id']}** {a['text']}" for a in story["acceptance"]],
                        "### Test cases",
                        *[
                            f"- {c['id']} {c['title']} ({c['automation']})"
                            for c in cases
                            if c["story_id"] == story["id"]
                        ],
                        f"_Synced from Verity QA · {story['epic']}_",
                    ]
                )
                self._upsert_issue(
                    "stories",
                    story,
                    {
                        "title": f"[{story['id']}] {story['title']}",
                        "description": description,
                        "priority": PRIORITY_TO_LINEAR.get(story["priority"], 3),
                    },
                    "User Story",
                )
            return len(stories)

    def sync_test_cases(self) -> int:
        with self._lock:
            self._ready()
            parents = {s["id"]: s["linear_id"] for s in get_stories(self.db)}
            latest = latest_by_test_case(self.db)
            cases = get_test_cases(self.db, include_drafts=False)

            def escape(text: str) -> str:
                return text.replace("|", "\\|")

            for case in cases:
                result = latest.get(case["id"])
                outcome = "not run yet"
                if result:
                    run = f" (run #{result['runId']})" if result["runId"] else ""
                    outcome = f"{result['status']}{run} · {result['at']}"
                lines = [
                    f"**Type:** {case['type']} · **Priority:** {case['priority']}"
                    f" · **Automation:** {case['automation']}",
                    f"**Preconditions:** {case['preconditions']}" if case["preconditions"] else "",
                    "| # | Action | Expected |",
                    "|---|---|---|",
                    *[
                        f"| {i} | {escape(s['action'])} | {escape(s['expected'])} |"
                        for i, s in enumerate(case["steps"], 1)
                    ],
                    f"**Latest result:** {outcome}",
                ]
                self._upsert_issue(
                    "test_cases",
                    case,
                    {
                        "title": f"[{case['id']}] {case['title']}",
                        "description": "\n".join(filter(None, lines)),
                        "priority": PRIORITY_TO_LINEAR.get(case["priority"], 3),
                    },
                    "Test Case",
                    parent_id=parents.get(case["story_id"]),
                )
            return len(cases)

    def push_defect(self, defect_id: int) -> None:
        with self._lock:
            client, team, labels = self._ready()
            defect = self.db.get("SELECT * FROM defects WHERE id = ?", defect_id)
            if not defect:
                raise NotFoundError("Defect not found")
            state = state_for_status(team["states"], defect["status"])
            issue = {
                "title": f"[{defect_key(defect_id)}] {defect['title']}",
                "description": defect_description(defect, self.public_url),
                "priority": SEVERITY_TO_PRIORITY.get(defect["severity"], 3),
                **({"stateId": state["id"]} if state else {}),
            }
            if defect["linear_id"]:
                client.update_issue(defect["linear_id"], issue)
                return
            created = client.create_issue(
                {**issue, "teamId": team["id"], "labelIds": [labels["Bug"], labels["Verity QA"]]}
            )
            self.db.run(
                "UPDATE defects SET linear_id = ?, linear_identifier = ?, linear_url = ?, linear_state = ? "
                "WHERE id = ?",
                created["id"],
                created["identifier"],
                created["url"],
                state["name"] if state else created["state"]["name"],
                defect_id,
            )
            add_event(self.db, defect_id, "linear", f"Created Linear issue {created['identifier']}", "linear")
            story = self.db.get("SELECT linear_id FROM stories WHERE id = ?", defect["story_id"])
            if story and story["linear_id"]:
                try:
                    client.relate(created["id"], story["linear_id"])
                except LinearError:
                    log.warning("could not relate %s to its story", created["identifier"])

    def sync_defects(self) -> int:
        ids = [row["id"] for row in self.db.all("SELECT id FROM defects ORDER BY id")]
        for defect_id in ids:
            self.push_defect(defect_id)
        return len(ids)

    def pull(self) -> int:
        """Brings workflow changes developers made in Linear back into the defect lifecycle."""
        client, _, _ = self._ready()
        rows = self.db.all("SELECT id, linear_id, status FROM defects WHERE linear_id IS NOT NULL")
        by_issue = {row["linear_id"]: row for row in rows}
        changed = 0
        for issue in client.issue_states(list(by_issue)):
            row = by_issue.get(issue["id"])
            if not row:
                continue
            state = issue["state"]
            self.db.run("UPDATE defects SET linear_state = ? WHERE id = ?", state["name"], row["id"])
            if status := status_from_linear(state["type"], row["status"]):
                note = f'{issue["identifier"]} moved to "{state["name"]}" in Linear'
                set_status(self.db, row["id"], status, note, "linear", enforce=False)
                changed += 1
        self.last_sync = now_iso()
        return changed

    def sync_all(self) -> dict[str, int]:
        result = {
            "stories": self.sync_stories(),
            "testCases": self.sync_test_cases(),
            "defects": self.sync_defects(),
            "pulled": self.pull(),
        }
        self.last_sync = now_iso()
        return result

    # ---------------------------------------------------------------- auto-sync
    def handle_event(self, event: str, payload: dict[str, Any]) -> None:
        """New defects are created in Linear; status changes made here are mirrored and commented."""
        if event == "created":
            if self.auto_sync:
                self.push_defect(payload["id"])
            return
        if event != "status" or payload["actor"] == "linear":  # never echo Linear's own change back
            return
        row = self.db.get("SELECT linear_id FROM defects WHERE id = ?", payload["id"])
        if not row or not row["linear_id"]:
            return
        client, team, _ = self._ready()
        state = state_for_status(team["states"], payload["to"])
        if state:
            client.update_issue(row["linear_id"], {"stateId": state["id"]})
        client.comment(row["linear_id"], f"Verity QA: **{payload['from']} → {payload['to']}** — {payload['note']}")
        if state:
            self.db.run("UPDATE defects SET linear_state = ? WHERE id = ?", state["name"], payload["id"])

    def start(self) -> None:
        """Follows defect events and polls Linear for developer changes on a background thread."""
        if not self.configured:
            return
        self.db.subscribe(lambda event, payload: self._events.put((event, payload)))
        self._worker = threading.Thread(target=self._work, name="linear", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        if self._worker:
            self._events.put(None)
            self._worker.join(timeout=5)
        if self.client:
            self.client.close()

    def _work(self) -> None:
        next_pull = time.monotonic() + PULL_INTERVAL_S
        while True:
            try:
                item = self._events.get(timeout=max(0.0, next_pull - time.monotonic()))
                if item is None:
                    return
                task = partial(self.handle_event, *item)
            except queue.Empty:
                next_pull = time.monotonic() + PULL_INTERVAL_S
                task = self.pull
            try:
                task()
            except Exception as error:  # keep syncing; the last failure is shown in Settings
                log.warning("Linear sync failed: %s", error)
                self.last_error = str(error)
