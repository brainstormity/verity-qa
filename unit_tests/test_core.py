"""QA model, triage rules, AI helpers, metrics and reports."""

import pytest

from scripts.validate_qa import check_automation, tagged_case_ids
from verity.ai import rule_based_cases, save_spec, strip_fences, template_spec
from verity.config import ROOT, Config, load_dotenv, public_shop_url
from verity.db import Database
from verity.errors import VerityError
from verity.explorer import similar_title
from verity.llm import parse_json_loose
from verity.metrics import flaky_tests, latest_by_test_case
from verity.qa import CaseDef, StoryDef, read_qa_files, validate_qa
from verity.reports import closure_report, md_to_html, rtm_csv
from verity.triage import heuristic_triage


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "verity.db")
    yield database
    database.close()


# ------------------------------------------------------------------ QA model
def test_repository_requirements_and_test_cases_are_valid_and_linked():
    stories, cases = read_qa_files(ROOT / "qa")
    assert validate_qa(stories, cases).errors == []
    assert len(stories) >= 10
    assert len(cases) >= 50


def make_case(**over) -> CaseDef:
    fields = {
        "id": "TC-001",
        "title": "t",
        "story": "US-01",
        "covers": ["AC-01.1"],
        "type": "functional",
        "priority": "P1",
        "automation": "automated",
        "steps": [{"action": "a", "expected": "b"}],
    }
    return CaseDef.model_validate({**fields, **over})


def test_duplicate_ids_unknown_links_and_uncovered_criteria_are_detected():
    story = StoryDef.model_validate(
        {
            "id": "US-01",
            "epic": "E",
            "title": "T",
            "priority": "P1",
            "story": "s",
            "acceptance": [{"id": "AC-01.1", "text": "criterion one"}, {"id": "AC-01.2", "text": "criterion two"}],
        }
    )
    issues = validate_qa([story], [make_case(), make_case(), make_case(id="TC-002", story="US-99", covers=["AC-09.9"])])
    errors = "\n".join(issues.errors)
    assert "duplicate" in errors
    assert "unknown story US-99" in errors
    assert "AC-09.9" in errors
    assert any(w.startswith("AC-01.2") for w in issues.warnings)


def test_every_automated_case_needs_a_tagged_python_test(tmp_path):
    specs = tmp_path / "specs" / "api"
    specs.mkdir(parents=True)
    (specs / "test_a.py").write_text(
        'import pytest\n# "TC-002" only in a comment\n@pytest.mark.tags("TC-001", "TC-999")\ndef test_a(): pass\n'
    )
    assert tagged_case_ids(tmp_path)[0] == {"TC-001", "TC-999"}
    issues = check_automation(
        [make_case(), make_case(id="TC-002"), make_case(id="TC-003", automation="manual")], tmp_path
    )
    assert issues.errors == ["TC-002: marked automated but no test is tagged TC-002"]
    assert issues.warnings == ["TC-999: used as a tag but not defined in qa/test-cases.yaml"]


# ------------------------------------------------------------------ triage
@pytest.mark.parametrize(
    ("message", "outcome", "category"),
    [
        ("Error: connect ECONNREFUSED 127.0.0.1:5300", "failed", "environment"),
        ('Expected: "$1.00"\nReceived: "$2.00"', "failed", "product-bug"),
        ("strict mode violation: get_by_role resolved to 2 elements", "failed", "test-issue"),
        ("anything", "flaky", "flaky"),
        ("contract violations: total: Required", "failed", "product-bug"),
        ("TimeoutError: Timeout exceeded\n  - waiting for get_by_role('button')", "failed", "test-issue"),
        ("label (critical): Form elements must have labels — 1 element(s)", "failed", "product-bug"),
    ],
)
def test_common_failure_shapes_are_classified(message, outcome, category):
    assert heuristic_triage(message=message, outcome=outcome, retries=0, title="x").category == category


# ------------------------------------------------------------------ AI helpers
def test_json_is_parsed_from_fenced_or_chatty_replies():
    assert parse_json_loose('Sure! ```json\n{"a": [1, "}"]}\n``` done') == {"a": [1, "}"]}
    assert parse_json_loose('result: {"ok": true} thanks') == {"ok": True}


def test_code_fences_are_stripped_including_an_unterminated_one():
    assert strip_fences("```python\na = 1\n```") == "a = 1\n"
    assert strip_fences("```py\nb = 2") == "b = 2\n"


def test_cases_and_boundary_cases_are_derived_from_criteria_without_ai():
    cases = rule_based_cases(
        {
            "priority": "P1",
            "acceptance": [
                {"id": "AC-04.3", "text": "Quantity is limited to 1-10 per line."},
                {"id": "AC-01.2", "text": "Given a wrong password, when I log in, then I see an error."},
            ],
        }
    )
    assert any(c.title.startswith("Boundary values for AC-04.3") for c in cases)
    gwt = next(c for c in cases if c.covers == ["AC-01.2"])
    assert gwt.steps[1].expected == "I see an error"


def test_template_spec_is_valid_tagged_python_that_skips_and_can_be_saved(tmp_path):
    code = template_spec(
        {
            "id": "TC-201",
            "story_id": "US-04",
            "priority": "P2",
            "title": 'Quantity "limit" \\ check',
            "steps": [{"action": "Add 11\nitems", "expected": "Rejected"}],
        }
    )
    assert '@pytest.mark.tags("TC-201", "US-04", "generated", "P2")' in code
    assert 'with step("1. Add 11 items"):' in code
    assert "pytest.skip(" in code
    path = save_spec(tmp_path, "TC-201", code)
    assert path.endswith("specs/generated/test_tc_201.py")
    assert (tmp_path / "specs" / "generated" / "test_tc_201.py").read_text() == code


@pytest.mark.parametrize(
    ("case_id", "code", "message"),
    [
        ("TC-201", "def test_x(): pass\n", "must be tagged"),
        ("TC-201", '@pytest.mark.tags("TC-201")\ndef test_x(:\n', "valid Python"),
        ("../evil", '@pytest.mark.tags("../evil")\n', "Invalid test case id"),
    ],
)
def test_specs_are_validated_before_saving(tmp_path, case_id, code, message):
    with pytest.raises(VerityError, match=message):
        save_spec(tmp_path, case_id, code)
    assert not list(tmp_path.rglob("*.py"))


def test_rephrased_explorer_findings_count_as_duplicates():
    assert similar_title("Checkout email field has no label", "Email field on checkout has no label")
    assert not similar_title("Checkout email field has no label", "Cart total is wrong after promo")


# ------------------------------------------------------------------ metrics
def seed_history(db: Database) -> None:
    for run_id, outcome in enumerate(["passed", "failed", "passed", "failed", "passed"], start=1):
        db.run(
            "INSERT INTO runs(id, label, status, started_at, total) VALUES(?, 'r', 'failed', ?, 1)",
            run_id,
            f"2026-01-0{run_id}",
        )
        db.run(
            "INSERT INTO results(run_id, key, title, test_case_ids, outcome) VALUES(?, 'k', 'search', ?, ?)",
            run_id,
            '["TC-010"]',
            outcome,
        )


def test_tests_that_flip_between_pass_and_fail_are_flaky(db):
    seed_history(db)
    [flaky] = flaky_tests(db)
    assert (flaky["testCaseId"], flaky["flips"], flaky["score"]) == ("TC-010", 4, 80)


def test_latest_status_uses_the_newest_run_or_the_manual_record(db):
    seed_history(db)
    assert latest_by_test_case(db)["TC-010"]["status"] == "passed"
    db.run("INSERT INTO manual_results(test_case_id, status, created_at) VALUES('TC-084','blocked','now')")
    assert latest_by_test_case(db)["TC-084"]["status"] == "blocked"


# ------------------------------------------------------------------ reports
def test_markdown_renders_tables_and_headings_and_escapes_html():
    out = md_to_html("# Title\n\n| A | B |\n|---|---|\n| <x> | **y** |\n\n[bad](javascript:alert) [ok](/files/a)", "T")
    assert "<h1>Title</h1>" in out
    assert "<td>&lt;x&gt;</td><td><strong>y</strong></td>" in out
    assert 'href="javascript' not in out
    assert '<a href="/files/a">ok</a>' in out


def test_closure_report_says_no_go_while_a_release_blocking_criterion_fails(db):
    db.run(
        "INSERT INTO stories(id, title, priority, acceptance) VALUES('US-01','Login','P1',?)",
        '[{"id":"AC-01.1","text":"login works"}]',
    )
    db.run(
        "INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, steps, status) "
        "VALUES('TC-001','login','US-01','[\"AC-01.1\"]','functional','P1','automated','[]','active')"
    )
    db.run(
        "INSERT INTO runs(id, label, status, started_at, finished_at, total, failed) "
        "VALUES(1,'r','failed','2026-01-01','2026-01-01',1,1)"
    )
    db.run(
        "INSERT INTO results(run_id, key, title, test_case_ids, outcome) VALUES(1,'k','login','[\"TC-001\"]','failed')"
    )
    report = closure_report(db, base_url="http://shop", last_runs=5)
    assert report.data["recommendation"] == "NO-GO"
    assert report.data["execution"]["failed"] == 1
    assert "Exit criteria" in report.markdown
    assert '"US-01","Login","AC-01.1","login works","TC-001","failed"' in rtm_csv(db)


def test_closure_report_needs_a_finished_run(db):
    with pytest.raises(VerityError, match="No finished runs"):
        closure_report(db, base_url="http://shop")


# ------------------------------------------------------------------ configuration
def test_dotenv_fills_gaps_without_overriding(tmp_path):
    (tmp_path / ".env").write_text("# comment\nHOST=0.0.0.0\nPUBLIC_URL=\nKEEP_RUNS='7'\n")
    env = {"HOST": "127.0.0.1"}
    load_dotenv(tmp_path / ".env", env)
    config = Config.from_env(env)
    assert (config.host, config.keep_runs, config.public_url) == ("127.0.0.1", 7, "http://127.0.0.1:5310")


def test_shop_link_uses_the_network_host_when_the_shop_is_local():
    assert public_shop_url("http://127.0.0.1:5300", "http://192.168.0.136:5310") == "http://192.168.0.136:5300"
    assert public_shop_url("http://127.0.0.1:5300", "") == "http://127.0.0.1:5300"
    assert public_shop_url("https://staging.example.com", "http://192.168.0.136:5310") == "https://staging.example.com"
    env = {"PUBLIC_URL": "http://192.168.0.136:5310", "SHOP_PUBLIC_URL": "http://shop.lan:8080/"}
    assert Config.from_env(env).shop_public_url == "http://shop.lan:8080"
