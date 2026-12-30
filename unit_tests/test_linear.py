"""Linear mapping, client and sync against a fake GraphQL transport."""

import json

import httpx
import pytest

from verity.db import Database
from verity.linear import (
    LinearClient,
    LinearError,
    LinearSync,
    defect_description,
    state_for_status,
    status_from_linear,
)

STATES = [
    {"id": "s1", "name": "Backlog", "type": "backlog", "position": 0},
    {"id": "s2", "name": "Todo", "type": "unstarted", "position": 1},
    {"id": "s3", "name": "In Progress", "type": "started", "position": 2},
    {"id": "s4", "name": "In Review", "type": "started", "position": 3},
    {"id": "s5", "name": "Done", "type": "completed", "position": 4},
    {"id": "s6", "name": "Canceled", "type": "canceled", "position": 5},
]
ALL_LABELS = [{"id": n, "name": n, "team": None} for n in ("User Story", "Test Case", "Bug", "Verity QA")]


class FakeLinear:
    """A fake GraphQL endpoint that records every call."""

    def __init__(self, labels=ALL_LABELS, issue_states=(), error=None):
        self.labels = labels
        self.issue_states = list(issue_states)
        self.error = error
        self.calls: list[dict] = []
        self.issues = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query, variables = body["query"], body["variables"]
        self.calls.append({"query": query, "variables": variables, "auth": request.headers["authorization"]})
        if self.error:
            return httpx.Response(200, json={"errors": [{"message": self.error}]})
        return httpx.Response(200, json={"data": self._data(query)})

    def _data(self, query: str) -> dict:
        if "viewer" in query:
            return {"viewer": {"id": "1", "name": "Q", "email": "q@x"}}
        if "teams(" in query:
            return {"teams": {"nodes": [{"id": "team1", "key": "QA", "name": "QA", "states": {"nodes": STATES}}]}}
        if "issueLabels" in query:
            return {"issueLabels": {"nodes": self.labels}}
        if "issueLabelCreate" in query:
            return {"issueLabelCreate": {"success": True, "issueLabel": {"id": "l-new"}}}
        if "issueCreate" in query:
            self.issues += 1
            issue = {
                "id": f"iss{self.issues}",
                "identifier": f"QA-{6 + self.issues}",
                "url": "https://linear.app/x/issue",
                "state": {"name": "Todo"},
            }
            return {"issueCreate": {"success": True, "issue": issue}}
        if "issues(" in query:
            return {"issues": {"nodes": self.issue_states}}
        return {"ok": {"success": True}}

    def inputs(self, mutation: str) -> list[dict]:
        return [c["variables"]["input"] for c in self.calls if mutation in c["query"]]


def client(fake: FakeLinear, key: str = "lin_api_x") -> LinearClient:
    return LinearClient(key, transport=httpx.MockTransport(fake))


def sync(db: Database, fake: FakeLinear) -> LinearSync:
    return LinearSync(db, client(fake), "QA", public_url="http://host")


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "verity.db")
    yield database
    database.close()


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ("New", "Todo"),
        ("In Progress", "In Progress"),
        ("Fixed", "In Review"),
        ("Verified", "Done"),
        ("Rejected", "Canceled"),
    ],
)
def test_defect_statuses_map_to_workflow_states(status, state):
    assert state_for_status(STATES, status)["name"] == state


def test_developer_changes_become_local_transitions():
    assert status_from_linear("completed", "Open") == "Fixed"
    assert status_from_linear("canceled", "New") == "Rejected"
    assert status_from_linear("started", "New") == "In Progress"
    assert status_from_linear("completed", "Verified") is None, "QA-owned states are not overridden"


def test_personal_keys_are_sent_as_is_and_oauth_tokens_as_bearer():
    fake = FakeLinear()
    client(fake, "lin_api_abc").viewer()
    client(fake, "oauth-token").viewer()
    assert [c["auth"] for c in fake.calls] == ["lin_api_abc", "Bearer oauth-token"]


def test_graphql_errors_surface():
    with pytest.raises(LinearError, match="Linear: Authentication required"):
        client(FakeLinear(error="Authentication required")).viewer()


def test_push_creates_a_bug_with_priority_state_and_story_link(db):
    db.run("INSERT INTO stories(id, title, acceptance, linear_id) VALUES('US-04','Cart','[]','story-issue')")
    db.run(
        """INSERT INTO defects(title, severity, status, story_id, test_case_id, steps, evidence, created_at,
             updated_at, source, first_run_id)
           VALUES('Totals wrong','S1','New','US-04','TC-030','["Add items"]','[]','now','now','automation',1)"""
    )
    fake = FakeLinear(labels=[{"id": "l-bug", "name": "Bug", "team": None}])
    sync(db, fake).push_defect(1)

    [issue] = fake.inputs("issueCreate(")
    assert (issue["priority"], issue["stateId"]) == (1, "s2")
    assert issue["title"] == "[DEF-001] Totals wrong"
    assert "l-bug" in issue["labelIds"]
    [relation] = fake.inputs("issueRelationCreate")
    assert relation["relatedIssueId"] == "story-issue"
    assert db.get("SELECT linear_identifier FROM defects WHERE id = 1")["linear_identifier"] == "QA-7"


def test_stories_and_test_cases_sync_as_parent_and_sub_issues(db):
    db.run(
        """INSERT INTO stories(id, epic, title, priority, story, acceptance)
           VALUES('US-04','Cart','Cart','P1','As a shopper…','[{"id":"AC-04.1","text":"totals add up"}]')"""
    )
    db.run(
        """INSERT INTO test_cases(id, title, story_id, type, priority, automation, steps, status)
           VALUES('TC-030','Totals','US-04','functional','P1','automated','[{"action":"a|b","expected":"c"}]','active')"""
    )
    fake = FakeLinear()
    service = sync(db, fake)
    assert (service.sync_stories(), service.sync_test_cases()) == (1, 1)

    story, case = fake.inputs("issueCreate(")
    assert story["title"] == "[US-04] Cart"
    assert case["parentId"] == "iss1"
    assert "| 1 | a\\|b | c |" in case["description"]

    service.sync_stories()  # a second sync updates instead of duplicating
    assert len(fake.inputs("issueCreate(")) == 2
    assert any("issueUpdate" in c["query"] for c in fake.calls)


def test_pull_turns_a_done_state_into_fixed(db):
    db.run(
        "INSERT INTO defects(title, severity, status, linear_id, created_at, updated_at) "
        "VALUES('x','S3','Open','iss1','now','now')"
    )
    done = {"id": "iss1", "identifier": "QA-1", "state": {"name": "Done", "type": "completed"}}
    assert sync(db, FakeLinear(issue_states=[done])).pull() == 1
    assert db.get("SELECT status FROM defects WHERE id = 1")["status"] == "Fixed"


def test_local_status_changes_are_mirrored_and_commented_but_not_echoed(db):
    db.run(
        "INSERT INTO defects(title, severity, status, linear_id, created_at, updated_at) "
        "VALUES('x','S3','Verified','iss1','now','now')"
    )
    fake = FakeLinear()
    service = sync(db, fake)
    change = {"id": 1, "from": "Fixed", "to": "Verified", "note": "Re-test passed", "actor": "automation"}
    service.handle_event("status", {**change, "actor": "linear"})
    assert fake.calls == []

    service.handle_event("status", change)
    assert fake.inputs("commentCreate") == [
        {"issueId": "iss1", "body": "Verity QA: **Fixed → Verified** — Re-test passed"}
    ]
    assert any(c["variables"] == {"id": "iss1", "input": {"stateId": "s5"}} for c in fake.calls)


def test_issue_description_is_readable():
    markdown = defect_description(
        {
            "id": 3,
            "severity": "S2",
            "source": "automation",
            "first_run_id": 4,
            "steps": '["Open cart","— Automated steps executed —","click"]',
            "expected": "A",
            "actual": "B",
            "evidence": '[{"name":"screenshot","path":"evidence/DEF-003/a.png"}]',
        },
        "http://host",
    )
    assert "**DEF-003**" in markdown
    assert "1. Open cart" in markdown
    assert "[screenshot](http://host/files/evidence/DEF-003/a.png)" in markdown
