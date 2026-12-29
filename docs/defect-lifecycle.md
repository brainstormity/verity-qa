# Defect lifecycle

## Workflow

```
            ┌──────────────► Rejected / Duplicate ──┐
            │                                       │ (Reopened)
 New ──► Open ──► In Progress ──► Fixed ──► Verified ──► Closed
  │                  ▲             │  ▲        │           │
  └──────────────────┘             │  │        │           │
                                   ▼  │        ▼           ▼
                                  Reopened ◄───┴───────────┘
```

| Status | Meaning | Who moves it here |
|---|---|---|
| New | Logged, not yet reviewed | Automation, explorer, or a person |
| Open | Confirmed and triaged | QA |
| In Progress | A developer is working on it | Developer (or Linear "started") |
| Fixed | Fix deployed, waiting for re-test | Developer, Linear "Done", or *Ship fix* |
| Verified | Re-test passed | **Automation** (next passing run) or QA |
| Closed | Done | QA |
| Reopened | Failed again after Fixed/Verified/Closed | **Automation** or QA |
| Rejected / Duplicate | Not a bug, or already logged | QA |

People can only make the moves in the table above (the dashboard shows the allowed buttons). Automation may move a defect anywhere it has evidence for.

## Automation rules (applied after every run)

1. **New failure.** A failing test whose *signature* is not known creates a defect.
   - The signature is `sha1(test case + test title + normalised error)`. Normalisation strips timings, order ids, random emails, hex ids and ports, so the same bug always gets the same signature.
   - A test that fails on several projects (desktop and mobile) produces one defect listing both.
2. **Known failure.** Same signature, still open: the occurrence count goes up and an event is logged. No duplicate.
3. **Regression.** Same signature on a Fixed/Verified/Closed defect: **Reopened**, with new evidence attached.
4. **Re-test passes.** Every attempt of the linked test passed on every project:
   - Fixed → **Verified**
   - still open → marked *passing since run #N* (someone may have fixed it without telling QA)
5. **Flaky.** Failed and then passed on retry: reported as flaky, no defect. Persistent flakiness shows up in the flaky-tests list.

## What a logged defect contains

- Title: `<test case title> — <expected X, got Y>` (or the axe rule, or the element that timed out)
- Severity, priority, story, test case, environment, projects
- Steps to reproduce: the test case's steps, then the automated steps that actually ran
- Expected vs actual (taken from the assertion)
- Full error output
- Evidence copied into `data/evidence/DEF-xxx/run-N/`: screenshot, video, Playwright trace, error context, axe results
- Triage (see below), the faults active at the time, history of every change, linked results per run, and the Linear issue

## Severity vs priority

| | Severity: impact on the product | Priority: urgency to fix |
|---|---|---|
| S1 blocker / P1 | Core flow broken, money or data wrong, no workaround | Fix before release |
| S2 major / P2 | Important feature broken, workaround exists | Fix this cycle |
| S3 minor / P3 | Limited impact, cosmetic with function | Schedule |
| S4 trivial | Cosmetic | Backlog |

Automatic severity comes from the test's risk tags: `@critical` → S1, `@P1` → S2, `@P2` or security → S3, otherwise S4. QA can override it.

## Triage

Every new defect gets an immediate **rule-based triage** (product bug, test issue, environment or flaky, with a confidence, root cause and suggested fix). With an API key, **AI triage** reviews the error, the test code around the failure, the requirement, the failure screenshot and the other open defects, then suggests a better title, the severity and possible duplicates. It is always a suggestion; a person decides.

## Simulating the developer side

Each fault on the *Fault injection* page lists the test cases it breaks. *Ship fix* switches the fault off and moves that fault's open defects to **Fixed**, exactly as a developer would after deploying. The next run verifies them.
