# Framework guide

How the Playwright framework in `tests/` is built, and how to extend it.

## Structure

```
tests/
  playwright.config.ts   projects, retries, timeouts, reporters, artefacts, snapshot paths
  global-setup.ts        fails fast if the AUT is down, resets test data
  fixtures/index.ts      test = base.extend<Fixtures>(...)
  pages/index.ts         page objects
  api/ShopApi.ts         typed API client (also used to arrange UI tests)
  api/schemas.ts         Zod contract schemas + readable contract errors
  data/                  test data, boundaries, equivalence classes
  ai/expectAI.ts         vision assertion
  reporters/verity-reporter.ts
  specs/<type>/*.spec.ts
```

## Configuration highlights (`playwright.config.ts`)

- `fullyParallel: true`, so tests are independent by design.
- `retries`: 1 locally, 2 in CI. A pass on retry is reported as **flaky**, never as a plain pass.
- `trace: 'retain-on-failure'`, `video: 'retain-on-failure'`, `screenshot: 'only-on-failure'`: full evidence for failures, nothing wasted on passes.
- `testIdAttribute: 'data-testid'`, `actionTimeout` and `navigationTimeout` set explicitly.
- `snapshotPathTemplate` keeps visual baselines per platform and project: `specs/__screenshots__/<platform>/<project>/`.
- Reporters: `list`/`dot`, `html`, `json`, `junit` and the custom Verity reporter. All output goes to `RUN_DIR`, so the dashboard keeps every run separately.
- Projects: `api` (no browser), `chromium`, `mobile` (`grep: /@mobile/`), plus `firefox` and `webkit` smoke when `CROSS_BROWSER=1`.

## Fixtures

```ts
test('line totals…', { tag: ['@TC-030', '@US-04', '@critical', '@P1'] }, async ({ authedPage, customer, cart }) => {
  await customer.api.seedCart({ p01: 2, p14: 3 });   // arrange through the API
  await cart.goto();                                  // act in the UI
  await expect(cart.lineTotal('Aurora Wireless Headphones')).toHaveText('$259.98');
});
```

| Fixture | What it gives the test |
|---|---|
| `api` | Anonymous `ShopApi` |
| `customer` | A freshly registered user with its own token and authenticated `api` |
| `authedPage` | `page` already signed in as `customer` (form POST through `page.request`, which shares cookies with the browser context) |
| `loginPage`, `catalog`, `cart`, `checkout`, … | Page objects bound to `page` |

## Locators

Order of preference:

1. `getByRole(role, { name })`: what users and screen readers perceive
2. `getByLabel(label)` for form fields
3. `getByTestId(id)` for values with no role (prices, totals, badges)

One deliberate exception: the checkout email field is targeted by `input[name="email"]`, because its accessible name is the subject of the accessibility test TC-082. Without that, one labelling bug would fail every checkout test and produce a cascade of duplicate defects.

## Tags

| Tag | Meaning |
|---|---|
| `@TC-030` | Test case id, the link to `qa/test-cases.yaml` (required for automated cases) |
| `@US-04` | Story id (also set on `describe` blocks) |
| `@smoke` | Part of the smoke suite |
| `@critical` | Business-critical: severity S1 if it fails |
| `@P1` `@P2` `@P3` | Priority, which drives defect severity |
| `@mobile` / `@mobile-only` | Also run on, or run only on, the mobile project |
| `@a11y` `@visual` `@perf` `@security` `@api` `@ai` | Suite selection |

## Assertions and waiting

- Web-first assertions (`toHaveText`, `toBeVisible`, `toHaveURL`) retry until the timeout; there is no `waitForTimeout`.
- `expect.soft` where several independent checks belong to one test (performance budgets).
- Custom messages on assertions (`expect(x, 'uppercase search should return the same products')`) so failures read like bug reports.

## Network control

```ts
await page.route('**/api/orders', (route) => route.fulfill({ status: 500, json: { error: 'boom' } }));
```

Used for error, retry and loading states (TC-072, TC-073): states that are hard to reach against a real backend.

## Contract tests

`contractErrors(OrderSchema, body)` returns a list such as `total: Required`. Asserting it equals `[]` gives a readable diff of exactly which fields broke. The schemas mirror the AUT's OpenAPI document (`/api/openapi.json`).

## Visual tests

Element-level screenshots (filters, a product card, the login card, the mobile cart) with `maxDiffPixelRatio: 0.01`, animations disabled and the caret hidden. Update baselines only after an approved change: `npm run test:visual:update`.

## The custom reporter

`reporters/verity-reporter.ts` writes `results.json`, one record per test:

- `testCaseIds` and `storyIds` parsed from tags, for traceability
- `outcome`: passed / failed / **flaky** / skipped (from `test.outcome()`)
- the first error (message, stack, snippet, location) is kept even when a retry passes
- the executed steps (`test.step` titles + top-level actions), which become "steps to reproduce"
- attachments (screenshot, video, trace, axe results, AI verdicts)

It also prints `@@VERITY {...}` progress lines that the dashboard streams live.

## Adding a test

1. Add or update the case in `qa/test-cases.yaml` (`automation: automated`).
2. Add page-object methods if the page is new.
3. Write the spec, tagged with `@TC-xxx`, `@US-xx` and the priority.
4. `npm run qa:validate && npx playwright test -c tests/playwright.config.ts --grep @TC-xxx`.
5. Or let the dashboard draft it: *Test case → Generate spec → review → Save to suite* (saved under `specs/generated/`).
