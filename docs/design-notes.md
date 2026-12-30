# Design notes

The reasoning behind the main decisions, written as questions and answers.

### Why Python, pytest and Playwright?
pytest is the standard Python test runner: fixtures give clean dependency injection and isolation, `parametrize` makes data-driven tests trivial, and its plugin API made it possible to add projects, tag-based selection, evidence capture and a machine-readable result file without forking anything. Playwright brings auto-waiting and web-first assertions (which remove most timing flakiness), Chromium/Firefox/WebKit plus device emulation from one API, network interception and tracing with a time-travel viewer. Cypress runs inside the browser (single tab, single origin, JavaScript only). Selenium needs more plumbing (explicit waits, a grid, reporting) for the same result. Using Python for the dashboard and the sample app too keeps the whole system in one language and one toolchain.

### What did Python Playwright not provide, and how was it filled?
- **Projects** (run the same tests on desktop, mobile and API): the plugin parametrises browser tests per project and filters by tags.
- **Screenshot assertions**: implemented with Pillow (per-channel tolerance, max differing-pixel ratio, diff image on failure).
- **Tags and `--grep`**: a `tags` marker plus a plugin option with Playwright's semantics; tags also become pytest markers for `-m`.
- **Flaky detection**: pytest-rerunfailures retries; the plugin combines the attempts and reports "failed then passed" as flaky with the first error.
- **axe-core**: vendored and injected directly, instead of depending on a third-party wrapper.

### Why are requirements and test cases YAML files instead of rows in a tool?
They are versioned with the code, reviewed in pull requests, diffable, and validated in CI (`scripts/validate_qa.py`). The dashboard and Linear are *views* of them. Dashboard-created drafts and manual cases live in the database until they are promoted.

### How is traceability guaranteed?
Each automated case id is a tag on its test (`@pytest.mark.tags("TC-030", …)`). The plugin writes them into `results.json` as `testCaseIds`/`storyIds`, results roll up to acceptance criteria, and `validate_qa.py` fails if a case is marked automated without a tagged test, or warns if a tag references an unknown case.

### How do you keep UI tests fast and stable?
Arrange through the API (seed carts, place orders), and assert through the UI only what the test is about. Each test gets its own fresh user, so there is no shared state and tests run fully in parallel with pytest-xdist. Locators use roles and labels, there are no fixed sleeps, and data is reset before every run.

### How does the plugin work with parallel workers?
With pytest-xdist the tests run in worker processes, but the result file and progress lines must come from one place. Each worker records its attempts (steps, attachments, error) and sends the history to the controller attached to the teardown report; the controller merges attempts, decides the final outcome and writes `results.json`. The same code path runs without xdist, so behaviour doesn't change with `-n`.

### How is flakiness handled?
Retries exist to **detect** flakiness, not to hide it. A test that passes on retry is reported as *flaky*, never as passed, gets no defect, and is ranked by a flaky score (flaky results plus pass/fail flips over the last 15 runs). The `flaky-cart-badge` fault simulates a real race condition: it shows up as flaky, and when it fails on every attempt it becomes a defect, which is correct because it is a real bug.

### How do you avoid duplicate defects?
A signature over the test identity and the normalised error. Volatile parts (durations, order ids, random emails, ports, hex ids, and Playwright's call log, whose retry counts change between runs) are stripped, so the same bug always maps to the same defect, and recurrences add occurrences. One test failing on desktop and mobile gives one defect listing both projects. AI triage additionally flags likely duplicates among open defects.

### How do you know the tests actually catch bugs?
Fault injection, a feature-level form of mutation testing. Each deliberate fault declares the test cases that must fail while it is active. The fault-detection matrix shows, per fault, whether the suite caught it in the last run with the fault on, and the score is the share caught. A green suite with a low score means the tests are not checking enough.

### Why integer cents in the sample app?
Floating-point money produces errors such as 0.1 + 0.2 ≠ 0.3. All amounts are integers in cents and formatted at the edge. The tests assert exact strings, so a rounding regression (one of the faults) is caught to the cent.

### Why does the checkout page object use `input[name="email"]` for one field?
The field's accessible name is the subject of an accessibility test (TC-082). If every functional checkout test also located it by label, one labelling regression would fail a dozen tests and spawn a cascade of defects with the same root cause. Isolating the concern gives one precise defect.

### Why a server-rendered dashboard instead of a single-page app?
Every action is a plain HTML form (POST, then redirect), so the UI needs no build step, works without JavaScript for everything except live streams, and is easy to test. Server-Sent Events cover the live parts (run console, progress, explorer steps, refresh on activity) with a few lines of JS. The same services back a JSON API for automation.

### Severity vs priority?
Severity is the impact on the product (S1 blocker … S4 trivial). Priority is the urgency to fix (P1 … P3). Automatic severity comes from risk tags; people can override both.

### What makes a release decision objective here?
Exit criteria evaluated automatically from data: pass rate, P1 pass, open S1/S2, requirement coverage and flaky rate. Two criteria are release-blocking. The result is GO, GO WITH KNOWN RISKS (only non-blocking misses, listed as risks) or NO-GO.

### Where does AI help, and where is it kept out?
It helps where judgement or breadth is needed: proposing test cases, drafting specs, triaging failures from screenshots, exploring like a curious user, and summarising a report. It is kept out of pass/fail decisions for scripted checks, metrics and exit criteria, which are deterministic. AI output is always reviewable and every feature has a rule-based fallback.

### How would this scale to a larger product or team?
- Spread the suite across CI machines (pytest-xdist across hosts, or one job per project/suite) and merge the JUnit/JSON results.
- Move storage from SQLite to Postgres (the SQL is standard) and put artefacts in object storage.
- Add authentication (SSO) in front of the dashboard, and run the runner as a separate worker pool fed by a queue.
- Multiple applications: one `qa/` folder and page-object package per product, selected by `BASE_URL` and config.
- Add contract tests between services and consumer-driven contracts where several teams own APIs.

### How do you test the test platform itself?
105 unit tests (pytest) cover the defect engine (signatures, lifecycle, multi-project verification, flaky handling, transition rules), triage rules, the runner (argument building, streaming, ingestion, cancellation, nightly schedule), the web layer (every page renders, CSRF, password, path traversal), Linear mapping and sync against a fake GraphQL transport, report rendering and recommendations, the QA model validator, AI helpers and the sample app's pricing and validation. Ruff lints the whole repository, and type hints are used throughout.
