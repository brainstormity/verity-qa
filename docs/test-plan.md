# Test plan: ShopLite 1.0

| | |
|---|---|
| Product | ShopLite web store and JSON API |
| Release | 1.0 |
| Strategy | [test-strategy.md](test-strategy.md) |
| Requirements | [`qa/requirements.yaml`](../qa/requirements.yaml), 12 stories, 39 acceptance criteria |
| Test cases | [`qa/test-cases.yaml`](../qa/test-cases.yaml), 57 cases (54 automated, 3 manual) |

## 1. Scope

**In scope**

| Area | Stories |
|---|---|
| Accounts: login, registration, logout, lockout | US-01 |
| Catalog: search, filter, sort | US-02 |
| Cart: add, change, remove, totals, tax, shipping | US-03, US-04 |
| Promotions | US-05 |
| Checkout validation and payment | US-06, US-07 |
| Order history and orders API | US-08 |
| Accessibility (WCAG 2.2 AA) | US-09 |
| Performance budgets | US-10 |
| Security basics | US-11 |
| Visual consistency (desktop and mobile) | US-12 |

**Out of scope**: load testing at production scale, real payment-provider integration (sandbox numbers only), email delivery, browsers other than Chromium in the default run (Firefox and WebKit run as an optional smoke).

## 2. Approach

- Automated regression with Playwright across three projects: `api`, `chromium` (desktop 1280×800) and `mobile` (Pixel 7 emulation).
- Smoke on every change; full regression nightly and before release.
- Manual: screen-reader walkthrough (TC-084), real-device iOS Safari smoke (TC-122), exploratory charter (TC-121, assisted by the AI explorer).
- Defects logged automatically from failures and synced to Linear; fixes verified by automated re-test.

## 3. Schedule (one release cycle)

| Phase | Activities | Output |
|---|---|---|
| Analysis | Review stories, write acceptance criteria, identify risks | `requirements.yaml` |
| Design | Write and review test cases; AI-assisted gap analysis | `test-cases.yaml`, drafts approved |
| Automation | Page objects, specs, data; `qa:validate` green | Suite in `tests/` |
| Execution | Smoke → full regression → manual cases → exploratory | Runs, defects |
| Fix and re-test | Developers fix; automated re-test verifies | Defects Verified/Closed |
| Closure | Evaluate exit criteria, write the closure report, sign off | Closure report |

## 4. Roles

| Role | Responsibility |
|---|---|
| QA engineer | Test design, automation, execution, triage, reporting |
| Developer | Fix defects, move them to Done in Linear, unit tests |
| Product owner | Acceptance criteria, priority calls, release sign-off |

## 5. Deliverables

Test strategy, this plan, requirements and test cases, the automated suite, run history with evidence, the defect log, the traceability matrix (CSV), execution reports per run and the test closure report.

## 6. Entry and exit criteria

As defined in the [strategy](test-strategy.md#7-entry-and-exit-criteria) and evaluated by the closure report.

## 7. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Flaky UI tests erode trust | Ignored failures | Retries to detect, flaky score, API seeding, web-first assertions |
| Visual baselines differ across OS/fonts | False failures | Baselines per platform, generated in the CI container |
| Test data collisions in parallel runs | Random failures | One fresh customer per test, reset before each run |
| Requirements change mid-cycle | Stale tests | YAML in git, `qa:validate`, traceability matrix highlights uncovered criteria |
| AI output is wrong | Bad tests or misleading triage | AI output is always a draft or a suggestion, reviewed by a person; rule-based fallback; reasoning attached |

## 8. Environment

ShopLite at `BASE_URL` with test hooks enabled (data reset, fault injection), Python 3.11, Playwright Chromium. Shared instance on the team test server; CI uses the official Playwright Python container.
