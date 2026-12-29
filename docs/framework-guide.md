# Framework guide

How the pytest + Playwright framework in `tests/` is built, and how to extend it.

## Structure

```
tests/
  conftest.py            fixtures: http, api, customer, authed_page, page objects, snapshot
  verity_plugin.py       the pytest plugin (options, projects, tags, grep, evidence, results)
  support/
    settings.py          BASE_URL, RUN_DIR, retries, timeouts from the environment
    browser.py           driver, browser, context and page fixtures per project (video, trace, screenshot)
    recorder.py          step() context manager, @action decorator, attachments, annotations
    errors.py            normalises failures to Expected/Received lines
    reporting.py         session start (health check + reset), results.json, progress events
    a11y.py              axe-core injection and assertion
    visual.py            screenshot comparison with Pillow
    checks.py            failure helper, soft assertions
  pages/                 page objects (base, accounts, catalog, cart, checkout, orders)
  api_client.py          typed API client (also used to arrange UI tests)
  schemas.py             pydantic contract models + contract_errors()
  data/                  test data, boundaries, equivalence classes
  ai_assert.py           expect_ai() vision assertion
  specs/<type>/test_*.py
  specs/__snapshots__/<platform>/<project>/*.png
  vendor/axe.min.js
```

## The plugin (`verity_plugin.py`)

pytest has no notion of Playwright "projects", tag-based selection or a dashboard-friendly result file, so a plugin adds them:

| Option | Behaviour |
|---|---|
| `--project NAME` (repeatable) | `api` (tests in `specs/api`, no browser), `chromium` (desktop 1280×800), `mobile` (Pixel 7, only tests tagged `mobile`/`mobile-only`), `firefox`/`webkit` (smoke only, with `CROSS_BROWSER=1`). Default: api, chromium, mobile. Browser tests are parametrised per project, e.g. `test_line_totals[chromium]` |
| `--grep REGEX` / `--grep-invert REGEX` | Playwright semantics: the regex is searched in `"<title> @tag @tag …"` |
| `--update-snapshots` | Rewrites visual baselines |

The plugin also:

- turns `@pytest.mark.tags(...)` into `@TC-030`-style tags and adds each as a pytest marker (so `-m "smoke and not mobile"` works)
- uses the docstring as the test title (with `{param}` placeholders filled from `parametrize`)
- records each attempt (steps, attachments, error) in the worker and sends the history to the controller on the teardown report, so it works the same with and without **pytest-xdist**
- combines attempts with **pytest-rerunfailures**: failed then passed = **flaky**, with the first error kept
- writes `RUN_DIR/results.json`, prints `@@VERITY {...}` progress lines, and adds evidence to the pytest-html report
- keeps tracebacks short (`--tb=short`) so function arguments, which could hold secrets, never reach a report

The dashboard runs exactly this: `python -m pytest tests [paths] [--project …] [--grep=…] [-n WORKERS]`.

## Fixtures

```python
@pytest.mark.tags("US-04")
@pytest.mark.usefixtures("authed_page")
class TestCart:
    @pytest.mark.tags("TC-030", "critical", "P1")
    def test_line_totals(self, customer: Customer, cart: CartPage) -> None:
        """line totals and subtotal are correct to the cent"""
        with step("seed 2 x headphones and 3 x cable through the API"):
            customer.api.seed_cart({HEADPHONES.id: 2, CABLE.id: 3})     # arrange through the API
        cart.goto()                                                      # act in the UI
        with step("each line total is unit price x quantity"):
            expect(cart.line_total(HEADPHONES.name)).to_have_text(fmt(HEADPHONES.cents * 2))
```

| Fixture | What it gives the test |
|---|---|
| `http`, `api` | A cookie-isolated `httpx.Client` and an anonymous `ShopApi` |
| `customer` | A freshly registered user (`.identity`) with an authenticated API client (`.api`) |
| `page`, `context` | Playwright objects for the current project, with video and tracing on |
| `authed_page` | `page` already signed in as `customer` (form POST through `page.request`, which shares cookies with the browser context) |
| `login_page`, `catalog`, `cart`, `checkout`, `orders`, … | Page objects bound to `page` |
| `snapshot` | Visual baselines of this platform and project: `snapshot.match(locator, "name")` |

Session start (once, in the controller): fail fast with a clear message if `BASE_URL/api/health` is down, then reset the AUT's data through `POST /__test/reset`.

## Locators

Order of preference:

1. `get_by_role(role, name=...)`: what users and screen readers perceive
2. `get_by_label(label)` for form fields
3. `get_by_test_id(id)` for values with no role (prices, totals, badges)

One deliberate exception: the checkout email field is targeted by `input[name="email"]`, because its accessible name is the subject of the accessibility test TC-082. Without that, one labelling bug would fail every checkout test and produce a cascade of duplicate defects.

## Tags

| Tag | Meaning |
|---|---|
| `TC-030` | Test case id, the link to `qa/test-cases.yaml` (required for automated cases) |
| `US-04` | Story id (usually on the class) |
| `smoke` | Part of the smoke suite |
| `critical` | Business-critical: severity S1 if it fails |
| `P1` `P2` `P3` | Priority, which drives defect severity |
| `mobile` / `mobile-only` | Also run on, or run only on, the mobile project |
| `a11y` `visual` `perf` `security` `api` `ai` | Suite selection |

Tags on a class or module (`pytestmark`) are merged with the test's own.

## Steps and evidence

- `with step("…"):` blocks (like Playwright's `test.step`) and page-object methods decorated with `@action("Log in as {email}")` are recorded as the steps that ran. They become "steps to reproduce" on defects.
- On failure: a full-page screenshot, the video and the Playwright trace (screenshots, DOM snapshots, sources) are saved under `RUN_DIR/artifacts/<test>/<attempt>/` and attached.
- Tests can attach anything with `recorder.attach(name, body, content_type)` (axe results, AI verdicts, visual diffs).

## Assertions and waiting

- Web-first assertions (`to_have_text`, `to_be_visible`, `to_have_url`) retry until the timeout (5 s); there is no `time.sleep`.
- `SoftAssertions` collect several independent checks (performance budgets) and fail once with all of them.
- Assertion messages read like bug reports (`assert navigations == [], "totals should update without a page reload"`).
- `errors.py` reshapes every failure into `Expected:` / `Received:` lines, from Playwright `expect` messages and from pytest's assertion comparison. The defect engine reads them for its expected/actual fields.

## Network control

```python
page.route(ORDERS_API, fail_first)          # first call returns 500, the retry succeeds
page.route(ORDERS_API, held.append)         # keep the request pending to assert the loading state
```

Used for error, retry and loading states (TC-072, TC-073): states that are hard to reach against a real backend.

## Contract tests

`contract_errors(Order, body)` returns a list such as `total: Field required`. Asserting it equals `[]` gives a readable diff of exactly which fields broke. The models mirror the AUT's OpenAPI document (`/api/openapi.json`) and are strict: no type coercion, so a price sent as `"12.99"` instead of a number is a contract break. Extra fields are allowed, since adding a field is a compatible change.

## Accessibility

`assert_accessible(page)` injects the vendored axe-core, runs the WCAG 2.0, 2.1 and 2.2 A/AA rules and fails on serious or critical violations. The message lists one line per rule (`label (critical): Form elements must have labels — 1 element(s): #email`), and the full axe result is attached.

## Visual tests

Python Playwright has no built-in screenshot assertion, so `support/visual.py` implements one: element screenshots with animations disabled and the caret hidden, compared with Pillow (per-channel tolerance, at most 1% of pixels may differ). On a mismatch the expected, actual and diff images are attached. Baselines live per platform and project; a missing baseline is created on the first run. After an approved UI change: `python -m pytest tests --grep=@visual --update-snapshots`.

## Adding a test

1. Add or update the case in `qa/test-cases.yaml` (`automation: automated`).
2. Add page-object methods if the page is new.
3. Write the test in `tests/specs/<type>/test_*.py`, tagged with `TC-xxx`, `US-xx` and the priority.
4. `python scripts/validate_qa.py && python -m pytest tests --grep=@TC-xxx`.
5. Or let the dashboard draft it: *Test case → Generate spec → review → Save to suite* (saved as `tests/specs/generated/test_tc_xxx.py`).
