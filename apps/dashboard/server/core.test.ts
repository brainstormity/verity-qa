import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { parseJsonLoose } from '../../../lib/ai/anthropic.ts';
import { ruleBasedCases, stripFences } from './ai.ts';
import { Db } from './db.ts';
import { similarTitle } from './explorer.ts';
import { flakyTests, latestByTestCase } from './metrics.ts';
import { readQaFiles, validateQa } from './qa.ts';
import { config } from './config.ts';
import { closureReport, mdToHtml } from './reports.ts';
import { heuristicTriage } from './triage.ts';

describe('QA model', () => {
  it('the repository requirements and test cases are valid and fully linked', () => {
    const { stories, cases } = readQaFiles(config.qaDir);
    const issues = validateQa(stories, cases);
    assert.deepEqual(issues.errors, []);
    assert.ok(stories.length >= 10 && cases.length >= 50);
  });

  it('detects duplicate ids, unknown links and uncovered criteria', () => {
    const story = { id: 'US-01', epic: 'E', title: 'T', priority: 'P1' as const, story: 's', acceptance: [{ id: 'AC-01.1', text: 'criterion one' }, { id: 'AC-01.2', text: 'criterion two' }] };
    const tc = { id: 'TC-001', title: 't', story: 'US-01', covers: ['AC-01.1'], type: 'functional' as const, priority: 'P1' as const, automation: 'automated' as const, steps: [{ action: 'a', expected: 'b' }] };
    const r = validateQa([story], [tc, { ...tc }, { ...tc, id: 'TC-002', story: 'US-99', covers: ['AC-09.9'] }]);
    assert.ok(r.errors.some((e) => e.includes('duplicate')));
    assert.ok(r.errors.some((e) => e.includes('unknown story US-99')));
    assert.ok(r.errors.some((e) => e.includes('AC-09.9')));
    assert.ok(r.warnings.some((w) => w.startsWith('AC-01.2')));
  });
});

describe('heuristic triage', () => {
  const t = (message: string, outcome = 'failed', retries = 0) => heuristicTriage({ message, outcome, retries, title: 'x' }).category;
  it('classifies common failure shapes', () => {
    assert.equal(t('Error: connect ECONNREFUSED 127.0.0.1:5300'), 'environment');
    assert.equal(t('Expected: "$1.00"\nReceived: "$2.00"'), 'product-bug');
    assert.equal(t('strict mode violation: getByRole resolved to 2 elements'), 'test-issue');
    assert.equal(t('anything', 'flaky'), 'flaky');
    assert.equal(t('contract violations: total: Required'), 'product-bug');
  });
});

describe('AI helpers', () => {
  it('parses JSON from fenced or chatty model replies', () => {
    assert.deepEqual(parseJsonLoose('Sure! ```json\n{"a": [1, "}"]}\n``` done'), { a: [1, '}'] });
    assert.deepEqual(parseJsonLoose('result: {"ok": true} thanks'), { ok: true });
  });

  it('strips code fences, including an unterminated one', () => {
    assert.equal(stripFences('```ts\nconst a = 1;\n```'), 'const a = 1;\n');
    assert.equal(stripFences('```typescript\nconst b = 2;'), 'const b = 2;\n');
  });

  it('derives test cases and boundary cases from acceptance criteria without AI', () => {
    const cases = ruleBasedCases({
      id: 'US-04', epic: 'Cart', title: 'Cart', priority: 'P1', story: '', linear_id: null, linear_identifier: null, linear_url: null,
      acceptance: [{ id: 'AC-04.3', text: 'Quantity is limited to 1-10 per line.' }, { id: 'AC-01.2', text: 'Given a wrong password, when I log in, then I see an error.' }],
    });
    assert.ok(cases.some((c) => c.title.startsWith('Boundary values for AC-04.3')));
    const gwt = cases.find((c) => c.covers[0] === 'AC-01.2')!;
    assert.equal(gwt.steps[1].expected, 'I see an error');
  });

  it('treats rephrased explorer findings as duplicates', () => {
    assert.ok(similarTitle('Checkout email field has no label', 'Email field on checkout has no label'));
    assert.ok(!similarTitle('Checkout email field has no label', 'Cart total is wrong after promo'));
  });
});

describe('metrics', () => {
  function seed() {
    const db = new Db(':memory:');
    const outcomes = ['passed', 'failed', 'passed', 'failed', 'passed'];
    outcomes.forEach((o, i) => {
      db.run(`INSERT INTO runs(id, label, status, started_at, total, passed, failed) VALUES(?, 'r', 'failed', ?, 1, 0, 0)`, i + 1, `2026-01-0${i + 1}`);
      db.run(`INSERT INTO results(run_id, key, title, test_case_ids, outcome) VALUES(?, 'k', 'search', '["TC-010"]', ?)`, i + 1, o);
    });
    return db;
  }

  it('flags tests that flip between pass and fail as flaky', () => {
    const f = flakyTests(seed());
    assert.equal(f[0].testCaseId, 'TC-010');
    assert.equal(f[0].flips, 4);
  });

  it('uses the latest run for automated status and the latest manual record when present', () => {
    const db = seed();
    assert.equal(latestByTestCase(db).get('TC-010')?.status, 'passed');
    db.run(`INSERT INTO manual_results(test_case_id, status, created_at) VALUES('TC-084','blocked','now')`);
    assert.equal(latestByTestCase(db).get('TC-084')?.status, 'blocked');
  });
});

describe('reports', () => {
  it('renders tables, headings and escapes HTML', () => {
    const html = mdToHtml('# Title\n\n| A | B |\n|---|---|\n| <x> | **y** |', 'T');
    assert.match(html, /<h1>Title<\/h1>/);
    assert.match(html, /<td>&lt;x&gt;<\/td><td><strong>y<\/strong><\/td>/);
  });

  it('recommends NO-GO while a release-blocking criterion fails', async () => {
    const db = new Db(':memory:');
    db.run(`INSERT INTO stories(id, title, priority, acceptance) VALUES('US-01','Login','P1','[{"id":"AC-01.1","text":"login works"}]')`);
    db.run(`INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, steps, status) VALUES('TC-001','login','US-01','["AC-01.1"]','functional','P1','automated','[]','active')`);
    db.run(`INSERT INTO runs(id, label, status, started_at, finished_at, total, passed, failed, flaky, skipped) VALUES(1,'r','failed','2026-01-01','2026-01-01',1,0,1,0,0)`);
    db.run(`INSERT INTO results(run_id, key, title, test_case_ids, outcome) VALUES(1,'k','login','["TC-001"]','failed')`);
    const { data, md } = await closureReport(db, { lastRuns: 5 });
    assert.equal(data.recommendation, 'NO-GO');
    assert.equal(data.execution.failed, 1);
    assert.match(md, /Exit criteria/);
  });
});
