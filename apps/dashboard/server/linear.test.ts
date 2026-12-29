import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { Db } from './db.ts';
import { defectDescription, LinearClient, LinearSync, stateForStatus, statusFromLinear } from './linear.ts';

const STATES = [
  { id: 's1', name: 'Backlog', type: 'backlog', position: 0 },
  { id: 's2', name: 'Todo', type: 'unstarted', position: 1 },
  { id: 's3', name: 'In Progress', type: 'started', position: 2 },
  { id: 's4', name: 'In Review', type: 'started', position: 3 },
  { id: 's5', name: 'Done', type: 'completed', position: 4 },
  { id: 's6', name: 'Canceled', type: 'canceled', position: 5 },
];

/** Fake Linear GraphQL endpoint that records every call. */
function fakeFetch(handler: (query: string, vars: Record<string, unknown>) => unknown) {
  const calls: { query: string; vars: Record<string, unknown>; auth: string }[] = [];
  const impl = (async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    calls.push({ query: body.query, vars: body.variables, auth: (init.headers as Record<string, string>).Authorization });
    return new Response(JSON.stringify(handler(body.query, body.variables)), { status: 200 });
  }) as unknown as typeof fetch;
  return { impl, calls };
}

describe('Linear status mapping', () => {
  it('maps local defect statuses to workflow states', () => {
    assert.equal(stateForStatus(STATES, 'New')?.name, 'Todo');
    assert.equal(stateForStatus(STATES, 'In Progress')?.name, 'In Progress');
    assert.equal(stateForStatus(STATES, 'Fixed')?.name, 'In Review');
    assert.equal(stateForStatus(STATES, 'Verified')?.name, 'Done');
    assert.equal(stateForStatus(STATES, 'Rejected')?.name, 'Canceled');
  });

  it('turns developer changes in Linear into local transitions', () => {
    assert.equal(statusFromLinear('completed', 'Open'), 'Fixed');
    assert.equal(statusFromLinear('canceled', 'New'), 'Rejected');
    assert.equal(statusFromLinear('started', 'New'), 'In Progress');
    assert.equal(statusFromLinear('completed', 'Verified'), null, 'QA-owned states are not overridden');
  });
});

describe('LinearClient', () => {
  it('sends personal API keys as-is and OAuth tokens as Bearer', async () => {
    const f = fakeFetch(() => ({ data: { viewer: { id: '1', name: 'Q', email: 'q@x' } } }));
    await new LinearClient('lin_api_abc', f.impl).viewer();
    await new LinearClient('oauth-token', f.impl).viewer();
    assert.equal(f.calls[0].auth, 'lin_api_abc');
    assert.equal(f.calls[1].auth, 'Bearer oauth-token');
  });

  it('surfaces GraphQL errors', async () => {
    const f = fakeFetch(() => ({ errors: [{ message: 'Authentication required' }] }));
    await assert.rejects(new LinearClient('lin_api_x', f.impl).viewer(), /Linear: Authentication required/);
  });
});

describe('LinearSync.pushDefect', () => {
  it('creates a bug with priority from severity, the right state and a link to the story', async () => {
    const db = new Db(':memory:');
    db.run(`INSERT INTO stories(id, title, acceptance, linear_id) VALUES('US-04','Cart','[]','story-issue')`);
    db.run(
      `INSERT INTO defects(title, severity, status, story_id, test_case_id, steps, evidence, created_at, updated_at, source, first_run_id)
       VALUES('Totals wrong','S1','New','US-04','TC-030','["Add items"]','[]','now','now','automation',1)`,
    );
    const f = fakeFetch((q) => {
      if (q.includes('teams(')) return { data: { teams: { nodes: [{ id: 'team1', key: 'QA', name: 'QA', states: { nodes: STATES } }] } } };
      if (q.includes('issueLabels')) return { data: { issueLabels: { nodes: [{ id: 'l-bug', name: 'Bug', team: null }] } } };
      if (q.includes('issueLabelCreate')) return { data: { issueLabelCreate: { success: true, issueLabel: { id: 'l-new' } } } };
      if (q.includes('issueCreate')) return { data: { issueCreate: { success: true, issue: { id: 'iss1', identifier: 'QA-7', url: 'https://linear.app/x/QA-7', state: { name: 'Todo' } } } } };
      return { data: { issueRelationCreate: { success: true } } };
    });
    const sync = new LinearSync(db, new LinearClient('lin_api_x', f.impl), 'QA');
    await sync.pushDefect(1);
    const create = f.calls.find((c) => c.query.includes('issueCreate'))!;
    const input = create.vars.input as Record<string, unknown>;
    assert.equal(input.priority, 1);
    assert.equal(input.stateId, 's2');
    assert.match(String(input.title), /^\[DEF-001\] Totals wrong/);
    assert.ok((input.labelIds as string[]).includes('l-bug'));
    assert.ok(f.calls.some((c) => c.query.includes('issueRelationCreate') && (c.vars.input as Record<string, string>).relatedIssueId === 'story-issue'));
    assert.equal(db.get<{ linear_identifier: string }>('SELECT linear_identifier FROM defects WHERE id = 1')!.linear_identifier, 'QA-7');
  });

  it('pulls a Done state back as Fixed', async () => {
    const db = new Db(':memory:');
    db.run(`INSERT INTO defects(title, severity, status, linear_id, created_at, updated_at) VALUES('x','S3','Open','iss1','now','now')`);
    const f = fakeFetch((q) => {
      if (q.includes('teams(')) return { data: { teams: { nodes: [{ id: 't', key: 'QA', name: 'QA', states: { nodes: STATES } }] } } };
      if (q.includes('issueLabels')) return { data: { issueLabels: { nodes: ['User Story', 'Test Case', 'Bug', 'Verity'].map((n) => ({ id: n, name: n, team: null })) } } };
      return { data: { issues: { nodes: [{ id: 'iss1', identifier: 'QA-1', state: { name: 'Done', type: 'completed' } }] } } };
    });
    const changed = await new LinearSync(db, new LinearClient('lin_api_x', f.impl), 'QA').pull();
    assert.equal(changed, 1);
    assert.equal(db.get<{ status: string }>('SELECT status FROM defects WHERE id = 1')!.status, 'Fixed');
  });

  it('renders a readable issue description', () => {
    const md = defectDescription({ id: 3, severity: 'S2', source: 'automation', first_run_id: 4, steps: '["Open cart","— Automated steps executed —","click"]', expected: 'A', actual: 'B', evidence: '[{"name":"screenshot","path":"evidence/DEF-003/a.png"}]' }, 'http://host');
    assert.match(md, /\*\*DEF-003\*\*/);
    assert.match(md, /1\. Open cart/);
    assert.match(md, /\[screenshot\]\(http:\/\/host\/files\/evidence\/DEF-003\/a\.png\)/);
  });
});
