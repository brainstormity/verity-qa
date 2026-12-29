#!/usr/bin/env python3
"""Validates the QA model so it can gate CI.

Checks qa/requirements.yaml and qa/test-cases.yaml (schema, ids, links, coverage) and that
every automated test case has a Python test under tests/specs tagged with its id.
Exits 1 on errors.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from verity.errors import VerityError  # noqa: E402
from verity.qa import CaseDef, QaIssues, read_qa_files, validate_qa  # noqa: E402

CASE_ID = re.compile(r"TC-\d{3}")


def tagged_case_ids(specs_dir: Path) -> tuple[set[str], list[str]]:
    """Collects the string literals naming a test case in any spec, plus errors for unparsable files."""
    ids: set[str] = set()
    errors: list[str] = []
    for path in sorted(specs_dir.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        except SyntaxError as error:
            errors.append(f"{path}:{error.lineno}: {error.msg}")
            continue
        ids.update(
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and CASE_ID.fullmatch(node.value)
        )
    return ids, errors


def check_automation(cases: list[CaseDef], specs_dir: Path) -> QaIssues:
    tagged, errors = tagged_case_ids(specs_dir)
    errors += [
        f"{case.id}: marked automated but no test is tagged {case.id}"
        for case in cases
        if case.automation == "automated" and case.id not in tagged
    ]
    defined = {case.id for case in cases}
    warnings = [f"{i}: used as a tag but not defined in qa/test-cases.yaml" for i in sorted(tagged - defined)]
    return QaIssues(errors, warnings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--qa-dir", type=Path, default=ROOT / "qa")
    parser.add_argument("--specs-dir", type=Path, default=ROOT / "tests" / "specs")
    args = parser.parse_args(argv)
    try:
        stories, cases = read_qa_files(args.qa_dir)
    except VerityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    model = validate_qa(stories, cases)
    automation = check_automation(cases, args.specs_dir)
    errors = model.errors + automation.errors

    criteria = sum(len(s.acceptance) for s in stories)
    automated = sum(c.automation == "automated" for c in cases)
    print(
        f"Stories: {len(stories)} · acceptance criteria: {criteria} · test cases: {len(cases)} ({automated} automated)"
    )
    for warning in model.warnings + automation.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    for message in errors:
        print(f"error: {message}", file=sys.stderr)
    print(f"✗ {len(errors)} error(s)" if errors else "✓ QA model is consistent")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
