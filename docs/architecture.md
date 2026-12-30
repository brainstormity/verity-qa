# Architecture

```
                         ┌──────────────────────── Verity QA dashboard (Python · FastAPI · uvicorn) ─────────────────────────┐
 Browser (Jinja2 pages ─►│  HTML pages + JSON API (/api) + SSE                                                            │
  + a little JS)         │   ├─ qa.py         loads + validates qa/*.yaml  ─────────────► SQLite (stdlib sqlite3)         │
                         │   ├─ runner.py     queue → spawns `python -m pytest` ──┐         stories, test_cases, runs,     │
                         │   ├─ defects.py    results → defects (signatures,      │         results, defects,              │
                         │   │                lifecycle, evidence)                │         defect_events, manual_results, │
                         │   ├─ metrics.py    RTM, coverage, flaky, faults        │         explorer_sessions, settings,   │
                         │   ├─ reports.py    execution + closure reports         │         ai_log                         │
                         │   ├─ ai.py         design, spec gen, triage ───────────┼─────► Anthropic API (llm.py)           │
                         │   ├─ explorer.py   agent loop on Chromium ─────────────┤                                        │
                         │   ├─ linear.py     GraphQL sync ───────────────────────┼─────► Linear API                       │
                         │   ├─ services.py   actions shared by pages and API     │                                        │
                         │   └─ events.py     live events (SSE hub)               │                                        │
                         └────────────────────────────────────────────────────────┼────────────────────────────────────────┘
                                                                                  ▼
                         pytest + Playwright (tests/) ── verity_plugin ──► data/runs/<id>/{results.json, html/, junit.xml, artifacts/}
                                │
                                ▼  HTTP (browser + API)
                         ShopLite (verity_shop, FastAPI) ── /__test/reset, /__faults  (test hooks)
```

## Run lifecycle

1. `POST /api/runs` (or the form on *Test runs*) validates the suite and queues the run. One run executes at a time; the rest wait.
2. The runner thread snapshots the active faults, then spawns `python -m pytest tests … ` with `RUN_DIR=data/runs/<id>` in a new session (process group), so a cancel stops pytest, its xdist workers and their browsers together.
3. A reader thread streams output lines over SSE; the `@@VERITY` lines from the plugin drive the progress bar.
4. On exit, `results.json` is validated with pydantic and stored as rows in `results`, and the run stats are updated.
5. `process_run` applies the defect rules (create, count, reopen, verify, passing-since) inside one transaction. Domain events fire after the commit; Linear consumes them on its own thread for auto-sync.
6. Old runs beyond `KEEP_RUNS` are pruned; defects keep copies of their evidence.

## Concurrency

FastAPI serves requests; long-lived work runs on daemon threads started and stopped by the application lifespan: the run queue, the explorer, the Linear worker (push queue + 2-minute pull) and the nightly scheduler. The SQLite connection is shared behind a re-entrant lock, with WAL mode for concurrent readers.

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
| `settings`, `ai_log` | exit criteria and schedule; AI calls with token usage |

Migrations are append-only SQL scripts applied by `PRAGMA user_version`.

## Live updates

`events.py` is a small pub/sub hub. Run logs and progress go to `run:<id>` channels, explorer steps to `explorer:<id>`, and refresh-worthy events are mirrored to one `activity` channel. Pages mark regions with `data-live`, and a few lines of JS re-fetch them (debounced) when activity arrives. A run stream sends a snapshot of the log and progress on connect, so nothing is lost or duplicated.

## Sample application (ShopLite)

FastAPI with Jinja2 templates: server-rendered pages (catalog, product, cart, checkout, confirmation) plus a client-rendered order history (for loading, error and empty states) and a bearer-token JSON API with an OpenAPI description. Money is held in integer cents. Business rules receive their dependencies explicitly (store, fault registry), so `create_app()` builds an isolated shop for unit tests. Test hooks reset data and toggle nine faults, each documented with the requirement it breaks and the test cases that must catch it.

## Security model

LAN or trusted network by default. Optional HTTP Basic auth (`DASHBOARD_PASSWORD`) covers everything. HTML forms use a double-submit CSRF token; JSON writes require an `X-Verity: 1` header. `/files` serves only run, evidence and explorer artefacts, with path-traversal checks, and HTML attachments other than the test report are sandboxed with a CSP. Secrets stay in `.env`. The explorer may only navigate within the AUT origin. Saved specs must parse as Python and carry the case tag.
