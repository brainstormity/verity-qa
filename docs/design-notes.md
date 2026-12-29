# Design notes

The reasoning behind the main decisions, written as questions and answers.

### Why Playwright rather than Selenium or Cypress?
Auto-waiting and web-first assertions remove most timing flakiness. It runs Chromium, Firefox and WebKit plus device emulation from one API, and it has first-class API testing (`request`), network interception, tracing with a time-travel viewer, visual comparison and parallel workers out of the box. Cypress runs inside the browser (single tab, single origin, no real multi-browser parallelism without paid services). Selenium needs more plumbing (waits, grid, reporting) for the same result.

### Why are requirements and test cases YAML files instead of rows in a tool?
They are versioned with the code, reviewed in pull requests, diffable, and validated in CI (`qa:validate`). The dashboard and Linear are *views* of them. Dashboard-created drafts and manual cases live in the database until they are promoted.

### How is traceability guaranteed?
Each automated case id is a Playwright tag. The reporter parses tags into `testCaseIds`/`storyIds`, results roll up to acceptance criteria, and `qa:validate` fails if a case is marked automated without a tagged test, or if a tag references an unknown case.

### How do you keep UI tests fast and stable?
Arrange through the API (seed carts, place orders), and assert through the UI only what the test is about. Each test gets its own fresh user, so there is no shared state and tests run fully in parallel. Locators use roles and labels, there are no fixed sleeps, and data is reset before every run.

### How is flakiness handled?
Retries exist to **detect** flakiness, not to hide it. A test that passes on retry is reported as *flaky*, never as passed, gets no defect, and is ranked by a flaky score (flaky results plus pass/fail flips over the last 15 runs). The `flaky-cart-badge` fault simulates a real race condition: it shows up as flaky, and when it fails on both attempts it becomes a defect, which is correct because it is a real bug.

### How do you avoid duplicate defects?
A signature over the test identity and the normalised error. Volatile parts (durations, order ids, random emails, ports, hex ids) are stripped, so the same bug always maps to the same defect, and recurrences add occurrences. One test failing on desktop and mobile gives one defect listing both projects. AI triage additionally flags likely duplicates among open defects.

### How do you know the tests actually catch bugs?
Fault injection, a feature-level form of mutation testing. Each deliberate fault declares the test cases that must fail while it is active. The fault-detection matrix shows, per fault, whether the suite caught it in the last run with the fault on, and the score is the share caught. A green suite with a low score means the tests are not checking enough.

### Why integer cents in the sample app?
Floating-point money produces errors such as 0.1 + 0.2 ≠ 0.3. All amounts are integers in cents and formatted at the edge. The tests assert exact strings, so a rounding regression (one of the faults) is caught to the cent.

### Why does the checkout page object use `input[name="email"]` for one field?
The field's accessible name is the subject of an accessibility test (TC-082). If every functional checkout test also located it by label, one labelling regression would fail a dozen tests and spawn a cascade of defects with the same root cause. Isolating the concern gives one precise defect.

### Severity vs priority?
Severity is the impact on the product (S1 blocker … S4 trivial). Priority is the urgency to fix (P1 … P3). Automatic severity comes from risk tags; people can override both.

### What makes a release decision objective here?
Exit criteria evaluated automatically from data: pass rate, P1 pass, open S1/S2, requirement coverage and flaky rate. Two criteria are release-blocking. The result is GO, GO WITH KNOWN RISKS (only non-blocking misses, listed as risks) or NO-GO.

### Where does AI help, and where is it kept out?
It helps where judgement or breadth is needed: proposing test cases, drafting specs, triaging failures from screenshots, exploring like a curious user, and summarising a report. It is kept out of pass/fail decisions for scripted checks, metrics and exit criteria, which are deterministic. AI output is always reviewable and every feature has a rule-based fallback.

### How would this scale to a larger product or team?
- Shard the suite across CI machines (the template already uses 3 shards with merged blob reports).
- Move storage from SQLite to Postgres (the SQL is standard) and put artefacts in object storage.
- Add authentication (SSO) in front of the dashboard, and run the runner as a separate worker pool fed by a queue.
- Multiple applications: one `qa/` folder and page-object package per product, selected by `BASE_URL` and config.
- Add contract tests between services and consumer-driven contracts where several teams own APIs.

### How do you test the test platform itself?
37 unit tests cover the defect engine (signatures, lifecycle, multi-project verification, flaky handling, transition rules), triage rules, Linear mapping and sync against a fake GraphQL endpoint, report rendering and recommendations, the QA model validator, AI helpers and the sample app's pricing and validation. TypeScript strict mode covers the whole repository.
