"""AI assertion: asks a vision model whether a screenshot satisfies a plain-English claim.

Useful for checks that are hard to express with selectors (layout meaning, "does this look
like an error state?", copy tone). The verdict and reasoning are attached to the report so a
human can audit every AI decision.
"""
from __future__ import annotations

import base64
import json
from dataclasses import asdict

from playwright.sync_api import Page
from pydantic import BaseModel, Field

from tests.support import recorder
from tests.support.checks import failure
from verity.llm import Image, claude_json

_SYSTEM = (
    "You are a meticulous QA engineer verifying a web page screenshot. Judge only what is visible. "
    "If the claim cannot be verified from the image, the claim fails."
)


class AiVerdict(BaseModel):
    passed: bool = Field(alias="pass")
    confidence: float = Field(ge=0, le=1)
    reasoning: str


def expect_ai(page: Page, claim: str, min_confidence: float = 0.7) -> AiVerdict:
    """Fails unless the model confirms ``claim`` about the full page with enough confidence."""
    screenshot = page.screenshot(full_page=True)
    recorder.attach("ai-input.png", screenshot, "image/png")
    data, reply = claude_json(
        f'Claim to verify: "{claim}"\n\n'
        'Return {"pass": boolean, "confidence": number between 0 and 1, '
        '"reasoning": "one or two sentences citing what you see"}.',
        system=_SYSTEM,
        images=[Image(base64.b64encode(screenshot).decode())],
        max_tokens=400,
    )
    verdict = AiVerdict.model_validate(data)
    evidence = {"claim": claim, **verdict.model_dump(by_alias=True), "model": reply.model, "usage": asdict(reply.usage)}
    recorder.attach("ai-verdict.json", json.dumps(evidence, indent=2), "application/json")
    recorder.annotate(
        "ai-verdict", f"{'PASS' if verdict.passed else 'FAIL'} ({verdict.confidence}): {verdict.reasoning}"
    )
    if not (verdict.passed and verdict.confidence >= min_confidence):
        raise failure(
            f"AI check failed: {verdict.reasoning}",
            expected=f"claim confirmed with confidence >= {min_confidence}",
            received=f"pass={verdict.passed}, confidence={verdict.confidence}",
        )
    return verdict
