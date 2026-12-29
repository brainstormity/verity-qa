# Architecture

```
                         ┌──────────────────────────── Verity dashboard (Node 22 / Express 5) ────────────────────────────┐
 Browser (React UI) ───► │  REST + SSE API                                                                                │
                         │   ├─ qa.ts         loads + validates qa/*.yaml  ─────────────► SQLite (node:sqlite)            │
                         │   ├─ runner.ts     queue → spawns `playwright test` ──┐          stories, test_cases, runs,     │
                         │   ├─ defects.ts    results → defects (signatures,     │          results, defects, events,      │
                         │   │                lifecycle, evidence)               │          manual_results, explorer,      │
                         │   ├─ metrics.ts    RTM, coverage, flaky, faults       │          settings, ai_log               │
                         │   ├─ reports.ts    execution + closure reports        │                                         │
                         │   ├─ ai.ts         design, spec gen, triage ──────────┼──────► Anthropic API                    │
                         │   ├─ explorer.ts   agent loop on Chromium ────────────┤                                         │
                         │   ├─ linear.ts     GraphQL sync ──────────────────────┼──────► Linear API                       │
                         │   └─ hub.ts        live events (SSE)                  │                                         │
                         └───────────────────────────────────────────────────────┼─────────────────────────────────────────┘
                                                                                 ▼
                         Playwright Test (tests/)  ── custom reporter ──► data/runs/<id>/{results.json, html/, junit.xml, artifacts/}
                                │
                                ▼  HTTP (browser + API)
                         ShopLite (apps/shop) ── /__test/reset, /__faults  (test hooks)
```

## Run lifecycle

1. `POST /api/runs` validates the suite and queues the run (one at a time; the rest wait).
2. The runner snapshots the active faults, then spawns `playwright test` with `RUN_DIR=data/runs/<id>` in its own process group (so it can be cancelled cleanly).
3. Output lines are streamed over SSE; `@@VERITY` lines from the custom reporter drive the progress bar.
4. On exit, `results.json` is stored as rows in `results`, and run stats are updated.
5. `processRun` applies the defect rules (create, count, reopen, verify, passing-since) inside one transaction and emits events, which Linear uses for auto-sync.
6. Old runs beyond `KEEP_RUNS` are pruned; defects keep copies of their evidence.

## Data model (main tables)

| Table | Key columns |
|---|---|
| `stories` | id, epic, title, priority, story, acceptance (JSON), linear_* |
| `test_cases` | id, story_id, covers, type, priority, automation, steps (JSON), source (repo/ai/rules/manual), status (active/draft), linear_* |
| `runs` | id, suite, grep, projects, status, counts, duration, faults (JSON) |
| `results` | run_id, test identity, project, test_case_ids, outcome, error, steps, attachments, defect_id |
| `defects` | id, title, severity, status, signature, test_key, evidence, occurrences, passing_since_run, triage, faults, linear_* |
| `defect_events` | defect_id, type, from → to, note, actor (automation/user/developer/linear/ai) |
| `manual_results` | test_case_id, pass/fail/blocked, notes, tester |
| `explorer_sessions` | charter, mode, steps, findings |

Migrations are append-only SQL scripts applied by `PRAGMA user_version`.

## Live updates

`hub.ts` is a small pub/sub. Run logs and progress go to `run:<id>` channels, explorer steps to `explorer:<id>`, and a single `activity` channel tells open pages to refetch (debounced) when something relevant changes.

## Sample application (ShopLite)

Server-rendered pages (catalog, product, cart, checkout, confirmation) plus a client-rendered order history (for loading, error and empty states) and a bearer-token JSON API with an OpenAPI description. Money is held in integer cents. Test hooks reset data and toggle nine faults, each documented with the requirement it breaks and the test cases that must catch it.

## Security model

LAN or trusted network by default. Optional HTTP Basic auth (`DASHBOARD_PASSWORD`). A CSRF guard requires an `X-Verity` header on state-changing calls. Secrets stay in `.env`. The explorer may only navigate within the AUT origin. Saved specs must carry the case tag and the fixture import.
