"""The defect engine: signatures, severity and the automated lifecycle."""

import pytest

from verity.db import Database
from verity.defects import (
    AUTOMATED_STEPS_MARKER,
    Attachment,
    ResultRecord,
    expected_received,
    get_defect,
    normalize_error,
    process_run,
    set_status,
    severity_for,
    signature_for,
    summarize_error,
)
from verity.errors import VerityError

FAILURE = (
    'Error: expect(locator).toHaveText(expected) failed\nExpected: "$259.98"\nReceived: "$258.00"\nTimeout: 5000ms'
)


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "verity.db")
    database.run(
        """INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, steps, source, status,
             created_at) VALUES('TC-030','Line totals are correct','US-04','["AC-04.1"]','functional','P1',
             'automated','[{"action":"Add items","expected":"Totals match"}]','repo','active','now')"""
    )
    yield database
    database.close()


def result(**over) -> ResultRecord:
    fields = {
        "key": "chromium::abc",
        "title": "line totals and subtotal are correct to the cent",
        "file": "specs/e2e/test_cart.py",
        "line": 10,
        "project": "chromium",
        "tags": ["@TC-030", "@US-04", "@critical", "@P1"],
        "testCaseIds": ["TC-030"],
        "storyIds": ["US-04"],
        "outcome": "failed",
        "durationMs": 1200,
        "retries": 1,
        "error": {"message": FAILURE},
        "steps": ["seed cart", "open cart"],
    }
    return ResultRecord.model_validate({**fields, **over})


def passed(**over) -> ResultRecord:
    return result(outcome="passed", error=None, **over)


class Engine:
    """Runs results through the engine the way the runner does."""

    def __init__(self, db: Database, data_dir):
        self.db = db
        self.data_dir = data_dir

    def run(self, *results: ResultRecord, faults: list[str] | None = None):
        run_id = self.db.insert("INSERT INTO runs(label, status, started_at) VALUES('t','failed','now')")
        return run_id, process_run(self.db, run_id, list(results), faults or [], "http://shop", self.data_dir)

    def status(self, defect_id: int) -> str:
        return get_defect(self.db, defect_id)["status"]


@pytest.fixture
def engine(db, tmp_path):
    return Engine(db, tmp_path)


# ------------------------------------------------------------------ signatures and summaries
def test_normalisation_ignores_timings_order_ids_random_emails_and_ports():
    first = normalize_error("Timeout 5000ms waiting for ORD-1001 for qa+1a2b3c4d@shop.test on :5300")
    second = normalize_error("Timeout 7300ms waiting for ORD-2077 for qa+ffee0011@shop.test on :5399")
    assert first == second


def test_normalisation_ignores_the_playwright_call_log():
    head = 'Locator expected to have text \'1\'\nExpected: "1"\nReceived: "0"\nCall log:\n  - Expect "to_have_text"\n'
    first = normalize_error(head + '    13 × locator resolved to <span>0</span>')
    second = normalize_error(head + '    14 × locator resolved to <span>0</span>')
    assert first == second
    assert "Received" in first


def test_same_failure_has_one_signature_and_a_different_failure_another():
    assert signature_for(result()) == signature_for(result(project="mobile", durationMs=99))
    assert signature_for(result()) != signature_for(result(error={"message": "Error: something else"}))


def test_expected_and_received_values_are_extracted():
    message = 'Expected: "a"\nReceived: "b"'
    assert expected_received(message) == ('"a"', '"b"')
    assert summarize_error(message) == 'expected "a", got "b"'


def test_axe_violations_are_summarised_by_rule():
    message = 'axe violations\n+ "label (critical): Form elements must have labels — 1 element(s)"'
    assert summarize_error(message).startswith("label (critical): Form elements must have labels")


def test_timeouts_name_what_was_being_waited_for():
    message = 'TimeoutError: Locator.click: Timeout 5000ms exceeded.\nCall log:\n  - waiting for get_by_role("button")'
    assert summarize_error(message) == 'timed out waiting for get_by_role("button")'


@pytest.mark.parametrize(
    ("tags", "case_type", "severity"),
    [
        (["@critical", "@P1"], None, "S1"),
        (["@P1"], None, "S2"),
        (["@P2"], None, "S3"),
        (["@P3"], None, "S4"),
        (["@P3"], "security", "S3"),
    ],
)
def test_tags_map_to_severity(tags, case_type, severity):
    assert severity_for(tags, case_type) == severity


# ------------------------------------------------------------------ lifecycle
def test_new_failure_logs_a_defect_with_severity_values_steps_and_triage(engine):
    _, summary = engine.run(result(), faults=["cart-total-rounding"])
    assert len(summary.created) == 1
    defect = get_defect(engine.db, summary.created[0])
    assert (defect["status"], defect["severity"]) == ("New", "S1")
    assert (defect["expected"], defect["actual"]) == ('"$259.98"', '"$258.00"')
    assert defect["triage"]["category"] == "product-bug"
    assert defect["faults"] == ["cart-total-rounding"]
    assert defect["steps"] == ["Add items", AUTOMATED_STEPS_MARKER, "seed cart", "open cart"]
    assert defect["title"].startswith("Line totals are correct — expected")


def test_evidence_is_copied_out_of_the_run_folder_without_name_clashes(engine, tmp_path):
    shots = []
    for project in ("chromium", "mobile"):
        folder = tmp_path / "runs" / "1" / project
        folder.mkdir(parents=True)
        (folder / "screenshot.png").write_bytes(project.encode())
        shots.append(Attachment(name="screenshot", contentType="image/png", path=str(folder / "screenshot.png")))
    _, summary = engine.run(result(attachments=shots))
    evidence = get_defect(engine.db, summary.created[0])["evidence"]
    assert [e["path"] for e in evidence] == [
        "evidence/DEF-001/run-1/screenshot.png",
        "evidence/DEF-001/run-1/screenshot-2.png",
    ]
    assert (tmp_path / evidence[1]["path"]).read_bytes() == b"mobile"


def test_a_repeat_failure_is_an_occurrence_not_a_new_defect(engine):
    first = engine.run(result())[1].created[0]
    _, second = engine.run(result())
    assert (second.created, second.occurrences) == ([], [first])
    assert get_defect(engine.db, first)["occurrences"] == 2


def test_a_fixed_defect_is_verified_by_a_passing_retest_and_reopened_by_a_new_failure(engine):
    defect_id = engine.run(result())[1].created[0]
    set_status(engine.db, defect_id, "Fixed", "fix deployed", "developer")

    _, retest = engine.run(passed())
    assert retest.verified == [defect_id]
    assert engine.status(defect_id) == "Verified"

    _, again = engine.run(result())
    assert again.reopened == [defect_id]
    defect = get_defect(engine.db, defect_id)
    assert (defect["status"], defect["reopen_count"], defect["passing_since_run"]) == ("Reopened", 1, None)


def test_an_open_defect_that_passes_is_marked_passing_since_without_changing_status(engine):
    defect_id = engine.run(result())[1].created[0]
    run_id, summary = engine.run(passed())
    assert summary.passing_open == [defect_id]
    defect = get_defect(engine.db, defect_id)
    assert (defect["status"], defect["passing_since_run"]) == ("New", run_id)


def test_no_verification_while_the_same_test_fails_on_another_project(engine):
    defect_id = engine.run(result())[1].created[0]
    set_status(engine.db, defect_id, "Fixed", "fix", "developer")
    engine.run(passed(), result(project="mobile", key="mobile::abc"))
    assert engine.status(defect_id) == "Reopened"


def test_flaky_tests_are_reported_without_logging_defects(engine):
    _, summary = engine.run(result(outcome="flaky"))
    assert summary.created == []
    assert len(summary.flaky) == 1


def test_people_follow_the_workflow_but_automation_may_override(engine):
    defect_id = engine.run(result())[1].created[0]
    with pytest.raises(VerityError, match="Cannot move"):
        set_status(engine.db, defect_id, "Closed", "skip ahead", "user")
    set_status(engine.db, defect_id, "Closed", "override", "automation", enforce=False)
    assert engine.status(defect_id) == "Closed"


def test_events_are_delivered_only_after_the_transaction_commits(engine):
    seen = []
    engine.db.subscribe(
        lambda event, payload: seen.append((event, engine.db.get("SELECT COUNT(*) n FROM defects")["n"]))
    )
    with pytest.raises(RuntimeError), engine.db.tx():
        engine.db.emit("created", {"id": 1})
        raise RuntimeError("rolled back")
    assert seen == []
    engine.run(result())
    assert seen == [("created", 1)]
