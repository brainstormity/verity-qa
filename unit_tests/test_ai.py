"""AI-backed features with a stubbed model: parsing, validation, usage logging and failure handling."""

import pytest

from verity import ai, reports
from verity.db import Database
from verity.llm import Reply, Usage
from verity.qa import get_test_cases

REPLY = Reply(text="", model="stub-model", usage=Usage(10, 5))


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stub")
    database = Database(tmp_path / "verity.db")
    database.run(
        "INSERT INTO stories(id, title, priority, story, acceptance) VALUES('US-04','Cart','P1','s',?)",
        '[{"id":"AC-04.1","text":"totals add up"}]',
    )
    yield database
    database.close()


def test_model_designed_cases_are_validated_and_stored_as_drafts(db, monkeypatch):
    cases = [
        {
            "title": "Zero quantity",
            "type": "made-up",
            "priority": "P9",
            "covers": ["AC-04.1"],
            "steps": [{"action": "Set 0", "expected": "Rejected"}],
        }
    ]
    monkeypatch.setattr(ai, "claude_json", lambda *args, **kwargs: ({"cases": cases}, REPLY))
    assert ai.generate_test_cases(db, "US-04") == {"mode": "ai", "ids": ["TC-201"]}
    [draft] = get_test_cases(db)
    assert (draft["status"], draft["source"], draft["type"], draft["priority"]) == ("draft", "ai", "functional", "P2")
    assert ai.ai_status(db)["usage"] == {"calls": 1, "input": 10, "output": 5}


@pytest.mark.parametrize("answer", [{"nope": []}, {"cases": [{"steps": []}]}, []])
def test_an_unusable_reply_is_reported_and_nothing_is_stored(db, monkeypatch, answer):
    monkeypatch.setattr(ai, "claude_json", lambda *args, **kwargs: (answer, REPLY))
    with pytest.raises(ai.AiError):
        ai.generate_test_cases(db, "US-04")
    assert get_test_cases(db) == []


def test_the_closure_report_survives_a_model_outage(db, monkeypatch):
    db.run("INSERT INTO runs(id, label, status, started_at) VALUES(1,'r','passed','2026-01-01')")

    def down(*args, **kwargs):
        raise RuntimeError("overloaded")

    monkeypatch.setattr(reports, "claude", down)
    report = reports.closure_report(db, base_url="http://shop", ai=True)
    assert report.data["executiveSummary"] == "(AI summary unavailable: overloaded)"

    monkeypatch.setattr(reports, "claude", lambda *args, **kwargs: Reply("Ship it.", "stub-model"))
    assert "Ship it." in reports.closure_report(db, base_url="http://shop", ai=True).markdown
