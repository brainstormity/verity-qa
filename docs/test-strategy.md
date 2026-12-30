# Test strategy

How quality is assured for ShopLite, and the template for any application tested with Verity QA.

## 1. Objectives

- Prove every acceptance criterion with at least one test, and know at any moment which criteria are verified.
- Find defects as early and as cheaply as possible, with enough evidence that developers can fix them without asking.
- Give an objective release decision based on agreed exit criteria, not on gut feeling.
- Keep the suite trustworthy: fast, isolated, low-flake, and proven to catch real bugs.

## 2. Test levels and the test pyramid

| Level | Where | Share | What it proves |
|---|---|---|---|
| Unit | `unit_tests/` (pytest) | Many, milliseconds | Pricing rules, validation (Luhn, expiry), defect engine, triage, Linear mapping, reports |
| API / integration | `tests/specs/api` (Playwright `request`) | Medium, ~2 s total | Business rules at the service boundary, contract (schemas), authorization, latency |
| UI end-to-end | `tests/specs/e2e`, `a11y`, `visual`, `security`, `perf` | Fewer, seconds each | Real user journeys, rendering, accessibility, visual layout |
| Exploratory | AI explorer + manual charters | Session-based | What scripted tests did not think of |

Rule of thumb: assert a rule at the lowest level that can see it. The 8% tax is a unit test and an API test. The fact that the cart *shows* the right total is one UI test, not twenty.

## 3. Test types and techniques

| Type | Technique | Example |
|---|---|---|
| Functional | Requirements-based, one test per acceptance criterion | TC-001 login, TC-050 purchase end to end |
| Negative | Invalid input, error paths | TC-002 wrong password, TC-060 declined card |
| Boundary value analysis | Values just below, at and above each limit | TC-034 shipping at $49.99 / $51.96 / discount crossing $50; TC-043 WELCOME5 at $25 |
| Equivalence partitioning | One representative per class | TC-052 ZIP: too short, too long, letters, empty |
| State transition | Valid and invalid moves | Defect workflow; login → locked account |
| Contract | Schema validation of every response | TC-074 orders API vs `OrderSchema` |
| Accessibility | axe-core WCAG 2.2 AA + keyboard checks + manual screen reader | TC-080–TC-084 |
| Visual | Screenshot comparison with tolerance | TC-110–TC-112 |
| Performance | Budgets on navigation timing and API p95 | TC-090, TC-091 |
| Security | XSS, auth guards, open redirect, headers, IDOR | TC-100–TC-103, TC-075 |
| Resilience | Network mocking: errors, latency | TC-072, TC-073 |
| Exploratory | Charters, AI agent with automatic oracles | TC-121 |

## 4. Risk-based prioritisation

Priority = business impact × likelihood of failure.

- **P1** (release-blocking): money (totals, tax, payment), access (login), legal (accessibility), data exposure. Tagged `@P1`; `@critical` marks the few that would stop the business (TC-030 totals, TC-050 purchase, TC-074 orders contract).
- **P2**: important behaviour with a workaround (promo codes, filters, order history states).
- **P3**: cosmetic or low-impact (visual baselines, empty states).

The smoke suite (`@smoke`) is the P1 happy paths across desktop, mobile and API. It runs on every change and finishes in about a minute. The full regression runs nightly and before release.

## 5. Test data

- **Isolation.** Each test registers its own customer through the API, so tests never share carts or orders and run fully in parallel.
- **Known state.** `global-setup` resets the AUT's data before every run (`/__test/reset`), so catalogue stock and prices are always the documented values.
- **Synthetic only.** No production data. Card numbers are the standard sandbox numbers (4242… succeeds, 4000…0002 declines).
- **Generated where it ages.** Expiry dates are computed relative to today so tests never go stale.

## 6. Environments

| Environment | Purpose | Notes |
|---|---|---|
| Local | Developer runs, `scripts/start.sh` | Faults off or on as needed |
| CI | Every push/PR, nightly | Clean container, no faults, parallel workers |
| Test server (e.g. a Raspberry Pi) | Shared dashboard, demos, nightly runs | systemd services, LAN only |

## 7. Entry and exit criteria

**Entry** (testing starts when): the build deploys and `/api/health` answers; requirements for the cycle are in `qa/requirements.yaml`; `python scripts/validate_qa.py` passes.

**Exit** (release when), evaluated automatically in the closure report:

| Criterion | Default | Blocking |
|---|---|---|
| Pass rate of executed test cases | ≥ 95% | no |
| P1 test cases executed and passed | 100% | **yes** |
| Open S1 defects | 0 | **yes** |
| Open S2 defects | 0 | no |
| Acceptance criteria covered by tests | 100% | no |
| Flaky result rate | ≤ 5% | no |

All met → **GO**. Only non-blocking misses → **GO WITH KNOWN RISKS** (listed in the report). Any blocking miss → **NO-GO**.

## 8. Defect management

See [defect-lifecycle.md](defect-lifecycle.md). Summary: automatic logging with evidence, signature-based de-duplication, severity from risk tags, and automated verification of fixes by re-test.

## 9. Suite health

- **Flakiness** is measured, not tolerated: tests that pass on retry are reported as flaky and ranked by a flaky score. A flaky test is a bug in the test or the product and gets fixed.
- **Effectiveness** is proven with fault injection: each deliberate fault lists the tests that must catch it, and the fault-detection score shows the share caught.
- **Traceability** is enforced: `qa:validate` fails CI when a case is marked automated but has no tagged test.

## 10. Tools

pytest with Playwright for Python, pytest-xdist and pytest-rerunfailures, axe-core, pydantic, the Verity QA dashboard (runs, defects, reports), Linear (tracker), GitHub Actions (CI), and the Anthropic API for AI-assisted design, triage and exploration.
