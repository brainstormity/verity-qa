# AI features

All AI calls go through [`lib/ai/anthropic.ts`](../lib/ai/anthropic.ts): one `fetch` to the Anthropic Messages API, explicit timeouts, a tolerant JSON parser, and token usage logged to the `ai_log` table (shown under Integrations). The model is set with `AI_MODEL` (default `claude-sonnet-5-6`).

**Design principle: AI suggests, people and deterministic checks decide.** Every AI output is a draft, a suggestion or an extra oracle, never the only thing standing between a bug and a release. Every feature has a rule-based fallback, so the platform works fully without a key.

## 1. Test design (`apps/dashboard/server/ai.ts → generateTestCases`)

- **Input**: the story, its acceptance criteria, a short description of the app, and the titles of existing cases (to avoid duplicates).
- **Output**: 3–6 new cases as JSON (title, type, priority, preconditions, covered criteria, steps), saved as **drafts** that a person approves or discards.
- **Fallback**: one case per criterion parsed from Given/When/Then, plus boundary cases when a criterion contains a limit ("at least", "1-10", "$50.00").
- **Observed**: for the checkout story it proposed API-level validation bypass, accessible error messages, trimming of whitespace-only input and card-data exposure. Those are real gaps a reviewer would want.

## 2. Spec generation (`generateSpec`)

- **Context sent**: the real fixtures, page objects, test data, API client, schemas and an example spec, plus the instruction to use only APIs shown and never guess response shapes.
- **Output**: a complete TypeScript spec tagged with the case id and `@generated`, shown in an editor. *Save to suite* writes `tests/specs/generated/TC-xxx.spec.ts` after checking the tag and the fixture import.
- **Observed**: without the API client in context the model guessed an `orders` key that doesn't exist. With it, the generated test passed on its first run. Context quality matters more than the prompt.
- **Fallback**: a skeleton with one `test.step` per step and TODOs.

## 3. Failure triage (`aiTriage`)

- **Input**: the requirement and its criteria, the test case, the error, the executed steps, about 30 lines of test code around the failure, the **failure screenshot** (vision) and the list of other open defects.
- **Output**: category (product-bug / test-issue / environment / flaky), confidence, a better title, root cause, suggested fix, suggested severity and a possible duplicate. Stored on the defect and added to its history.
- **Observed**: on the checkout accessibility failure it confirmed the missing label from the screenshot, and also noticed in the same screenshot that a $39.99 item showed a $39.00 line total, a separate pricing bug.
- **Fallback**: pattern rules (`triage.ts`) run on every new defect.

## 4. Exploratory agent (`explorer.ts`)

An observe → decide → act loop on a real Chromium browser:

- **Observe**: URL, ARIA snapshot (`locator.ariaSnapshot()`), screenshot, and the steps and findings so far
- **Decide**: the model returns `{thought, action, finding}`; actions are click / fill / select / press / navigate / done, addressed by role, accessible name or label (the same way a user or the test suite would)
- **Act**: Playwright executes it with short timeouts; navigation outside the AUT is refused
- **Oracles** that need no AI: HTTP 5xx, uncaught exceptions and console errors become findings automatically
- Every step is screenshotted and the session is traced (`trace.zip`); each finding can be logged as a defect with the step's screenshot as evidence
- Findings are de-duplicated: the agent is told what it already reported, and near-identical titles are dropped
- **Fallback**: a seeded "monkey" that clicks and types hostile inputs (very long strings, unicode, injection payloads, negative numbers) while the oracles watch
- **Observed**: given a checkout charter, it filled unicode names and long addresses, then reported on its own that the email field had no label, which was one of the injected faults

## 5. Vision assertions (`tests/ai/expectAI.ts`)

```ts
await expectAI(page, testInfo, 'The cart contains exactly one line, "Aurora Wireless Headphones" at $129.99, and the total is larger than the subtotal');
```

It returns `{pass, confidence, reasoning}`, attaches the screenshot and verdict to the report, and fails below a confidence threshold. It's useful where the DOM doesn't tell the story (canvas, charts, PDFs, "does this look like an error?"). It supplements deterministic assertions and never replaces them. The test skips without a key.

## 6. Closure summary

It writes the executive summary of the closure report from the computed data, naming the open defects and the conditions for release. The numbers themselves are always computed, never generated.

## Cost and privacy

- A full triage is one call with a screenshot (roughly 3–5k input tokens). An explorer step is one call. A 6-step session plus triage, test design, spec generation and a summary used about 36k tokens in total during development.
- Only test data and screenshots of the test environment are sent. Do not point the explorer at production data you can't share with the provider.
- The key stays on the server (`.env`); the browser never receives it.

## Limitations

- Model output varies between runs; that is why outputs are drafts and suggestions.
- The explorer is limited to 25 steps per session and one session at a time.
- Vision assertions are slower and costlier than DOM assertions; use them sparingly.
