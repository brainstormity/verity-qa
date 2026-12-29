# AI features

All AI calls go through [`verity/llm.py`](../verity/llm.py): one httpx request to the Anthropic Messages API, explicit timeouts, a tolerant JSON parser (`parse_json_loose`), and token usage logged to the `ai_log` table (shown under Integrations). The model is set with `AI_MODEL` (default `claude-sonnet-5-6`). Sampling parameters are only sent when a caller asks for them, because newer models reject them.

**Design principle: AI suggests, people and deterministic checks decide.** Every AI output is a draft, a suggestion or an extra oracle, never the only thing standing between a bug and a release. Every feature has a rule-based fallback, so the platform works fully without a key.

## 1. Test design (`verity/ai.py → generate_test_cases`)

- **Input**: the story, its acceptance criteria, a short description of the app, and the titles of existing cases (to avoid duplicates).
- **Output**: 3–6 new cases as JSON, validated with pydantic (title, type, priority, preconditions, covered criteria, steps) and saved as **drafts** that a person approves or discards.
- **Fallback** (`rule_based_cases`): one case per criterion parsed from Given/When/Then, plus boundary cases when a criterion contains a limit ("at least", "1-10", "$50.00").

## 2. Spec generation (`generate_spec`)

- **Context sent**: the real `conftest.py`, page objects, API client, schemas, test data and an example spec, plus the instruction to use only what is shown and never guess response shapes.
- **Output**: a complete pytest module tagged with `@pytest.mark.tags("TC-xxx", …, "generated")`, shown in an editor. *Save to suite* writes `tests/specs/generated/test_tc_xxx.py` after checking that it parses as Python and carries the case tag. Code fences in the reply are stripped, including an unterminated one from a truncated answer.
- **Observed**: a generated spec for a cart case failed with the rounding fault on and passed with it off, so it tested the right thing. Context quality matters more than the prompt: without the API client and schemas the model guesses response shapes.
- **Fallback** (`template_spec`): a skeleton with one `step()` per test step that calls `pytest.skip` until someone implements it, so an unfinished spec never passes by accident.

## 3. Failure triage (`ai_triage`)

- **Input**: the requirement and its criteria, the test case, the error, the executed steps, about 30 lines of test code around the failure, the **failure screenshot** (vision) and the list of other open defects.
- **Output**: category (product-bug / test-issue / environment / flaky), confidence, a better title, root cause, suggested fix, suggested severity and a possible duplicate. Stored on the defect and added to its history.
- **Observed**: on the checkout accessibility failure it confirmed the missing form label from the screenshot.
- **Fallback**: pattern rules (`verity/triage.py`) run on every new defect.

## 4. Exploratory agent (`verity/explorer.py`)

An observe → decide → act loop on a real Chromium browser, on its own thread:

- **Observe**: URL, ARIA snapshot (`locator.aria_snapshot()`), screenshot, and the steps and findings so far
- **Decide**: the model returns `{thought, action, finding}` (validated with pydantic); actions are click / fill / select / press / navigate / done, addressed by role, accessible name or label (the same way a user or the test suite would)
- **Act**: Playwright executes it with short timeouts; navigation outside the AUT is refused
- **Oracles** that need no AI: HTTP 5xx, uncaught page errors and console errors become findings automatically
- Every step is screenshotted and the session is traced (`trace.zip`); each finding can be logged as a defect with the step's screenshot as evidence
- Findings are de-duplicated: the agent is told what it already reported, and near-identical titles are dropped (`similar_title`)
- **Fallback**: a seeded "monkey" that clicks and types hostile inputs (very long strings, unicode, injection payloads, negative numbers) while the oracles watch

## 5. Vision assertions (`tests/ai_assert.py`)

```python
expect_ai(page, 'The cart contains exactly one line, "Aurora Wireless Headphones" at $129.99, '
                "and the order summary shows a tax line and a total that is larger than the subtotal.")
```

It returns a verdict (`pass`, `confidence`, `reasoning`), attaches the screenshot and verdict to the report, and fails below a confidence threshold (0.7 by default). It's useful where the DOM doesn't tell the story (canvas, charts, PDFs, "does this look like an error?"). It supplements deterministic assertions and never replaces them. The test skips without a key.

## 6. Closure summary

It writes the executive summary of the closure report from the computed data, naming the open defects and the conditions for release. The numbers themselves are always computed, never generated.

## Cost and privacy

- A full triage is one call with a screenshot (roughly 3–5k input tokens). An explorer step is one call. Usage per feature is visible under Integrations.
- Only test data and screenshots of the test environment are sent. Do not point the explorer at production data you can't share with the provider.
- The key stays on the server (`.env`); the browser never receives it.

## Limitations

- Model output varies between runs; that is why outputs are drafts and suggestions.
- The explorer is limited to 3–25 steps per session and one session at a time.
- Vision assertions are slower and costlier than DOM assertions; use them sparingly.
