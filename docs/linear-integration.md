# Linear integration

[`verity/linear.py`](../verity/linear.py) talks to Linear's GraphQL API (`https://api.linear.app/graphql`) with httpx. The mapping and sync rules are unit-tested against a fake endpoint (`unit_tests/test_linear.py`, using `httpx.MockTransport`).

## Setup

1. In Linear: **Settings → Security & access → Personal API keys → New key**.
2. In `.env`:
   ```
   LINEAR_API_KEY=lin_api_...
   LINEAR_TEAM_KEY=QA          # prefix of your issue ids
   LINEAR_AUTO_SYNC=1          # create bugs automatically
   ```
3. Restart the dashboard. **Integrations** shows the connected user and team.
4. Press **Sync everything** once to create the stories and test cases.

Personal keys are sent as `Authorization: <key>`; OAuth tokens as `Authorization: Bearer <token>`.

## What is created

| Verity QA | Linear issue | Details |
|---|---|---|
| Story `US-04` | `[US-04] Review and change the cart`, label **User Story** | Story text, acceptance criteria, linked test cases, priority from P1–P3 |
| Test case `TC-030` | `[TC-030] …`, label **Test Case**, **sub-issue of its story** | Type, priority, automation, steps table, latest result and run |
| Defect `DEF-003` | `[DEF-003] …`, label **Bug** | Priority from severity (S1 → Urgent … S4 → Low), steps, expected/actual, error, triage, evidence links, link back to Verity QA, **related to the story issue** |

Labels (*User Story*, *Test Case*, *Bug*, *Verity QA*) are created on the team if they don't exist. Re-syncing updates existing issues instead of creating new ones (ids are stored locally).

## Status sync

**Verity QA → Linear** (immediately, on every status change made in Verity QA):

| Verity QA status | Linear state |
|---|---|
| New, Open, Reopened | first *unstarted* state (Todo) |
| In Progress | *started* state named "In Progress" |
| Fixed | *started* state named "In Review"/"QA"/"Test", if present |
| Verified, Closed | *completed* (Done) |
| Rejected, Duplicate | *canceled* |

A comment such as `Verity QA: Fixed → Verified — Re-test passed in run #12` is added each time.

**Linear → Verity QA** (every 2 minutes, or *Pull status changes*): only developer-side moves are applied, so QA-owned states are never overwritten.

| Linear state type | Local status | Result |
|---|---|---|
| completed (Done) | open | **Fixed**, then the next passing run verifies it |
| canceled | open | **Rejected** |
| started | New/Open | **In Progress** |

Changes that came from Linear are not echoed back, which prevents sync loops.

## Typical flow

1. A nightly run fails, so DEF-012 is created here and as QA-41 in Linear (Todo, Urgent, related to US-04).
2. A developer takes QA-41, fixes it and moves it to Done.
3. Within two minutes DEF-012 becomes Fixed here.
4. The next run passes, so DEF-012 becomes Verified and QA-41 gets a comment with the run number.
5. QA closes DEF-012, and the closure report counts it as resolved.
