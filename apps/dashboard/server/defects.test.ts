import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { Db } from './db.ts';
import { expectedReceived, normalizeError, processRun, type ResultRecord, setStatus, severityFor, signatureFor, summarizeError } from './defects.ts';

function freshDb() {
  const db = new Db(':memory:');
  db.run(
    `INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, steps, source, status, created_at)
     VALUES('TC-030','Line totals are correct','US-04','["AC-04.1"]','functional','P1','automated','[{"action":"Add items","expected":"Totals match"}]','repo','active','now')`,
  );
  return db;
}

function result(over: Partial<ResultRecord> = {}): ResultRecord {
  return {
    key: 'chromium::abc',
    title: 'line totals and subtotal are correct to the cent',
    titlePath: [],
    file: 'e2e/cart.spec.ts',
    line: 10,
    project: 'chromium',
    tags: ['@TC-030', '@US-04', '@critical', '@P1'],
    testCaseIds: ['TC-030'],
    storyIds: ['US-04'],
    outcome: 'failed',
    durationMs: 1200,
    retries: 1,
    error: { message: 'Error: expect(locator).toHaveText(expected) failed\nExpected: "$259.98"\nReceived: "$258.00"\nTimeout: 5000ms' },
    steps: ['seed cart', 'open cart'],
    attachments: [],
    annotations: [],
    ...over,
  };
}

const status = (db: Db, id: number) => db.get<{ status: string }>('SELECT status FROM defects WHERE id = ?', id)!.status;
const addRun = (db: Db) => Number(db.run(`INSERT INTO runs(label, status, started_at) VALUES('t','failed','now')`).lastInsertRowid);

describe('error normalisation and signatures', () => {
  it('ignores timings, order ids, random emails and ports', () => {
    const a = normalizeError('Timeout 5000ms waiting for ORD-1001 for qa+1a2b3c4d@shop.test on :5300');
    const b = normalizeError('Timeout 7300ms waiting for ORD-2077 for qa+ffee0011@shop.test on :5399');
    assert.equal(a, b);
  });

  it('gives the same failure the same signature and a different failure a different one', () => {
    assert.equal(signatureFor(result()), signatureFor(result({ project: 'mobile', durationMs: 99 })));
    assert.notEqual(signatureFor(result()), signatureFor(result({ error: { message: 'Error: something else' } })));
  });

  it('extracts expected and received values', () => {
    assert.deepEqual(expectedReceived('Expected: "a"\nReceived: "b"'), { expected: '"a"', received: '"b"' });
    assert.equal(summarizeError('Expected: "a"\nReceived: "b"'), 'expected "a", got "b"');
  });

  it('summarises axe violations by rule', () => {
    assert.match(summarizeError('axe violations\n+ "label (critical): Form elements must have labels — 1 element(s)"'), /^label \(critical\): Form elements must have labels/);
  });

  it('maps tags to severity', () => {
    assert.equal(severityFor(['@critical', '@P1']), 'S1');
    assert.equal(severityFor(['@P1']), 'S2');
    assert.equal(severityFor(['@P2']), 'S3');
    assert.equal(severityFor(['@P3']), 'S4');
    assert.equal(severityFor(['@P3'], 'security'), 'S3');
  });
});

describe('processRun lifecycle', () => {
  it('logs a new defect with severity, expected/actual and triage', () => {
    const db = freshDb();
    const s = processRun(db, addRun(db), [result()], ['cart-total-rounding'], 'http://shop');
    assert.equal(s.created.length, 1);
    const d = db.get<Record<string, string>>('SELECT * FROM defects WHERE id = ?', s.created[0])!;
    assert.equal(d.status, 'New');
    assert.equal(d.severity, 'S1');
    assert.equal(d.expected, '"$259.98"');
    assert.equal(d.actual, '"$258.00"');
    assert.equal(JSON.parse(d.triage).category, 'product-bug');
    assert.deepEqual(JSON.parse(d.faults), ['cart-total-rounding']);
  });

  it('counts a repeat failure as an occurrence, not a new defect', () => {
    const db = freshDb();
    const first = processRun(db, addRun(db), [result()], [], '').created[0];
    const second = processRun(db, addRun(db), [result()], [], '');
    assert.deepEqual(second.created, []);
    assert.deepEqual(second.occurrences, [first]);
    assert.equal(db.get<{ occurrences: number }>('SELECT occurrences FROM defects WHERE id = ?', first)!.occurrences, 2);
  });

  it('verifies a fixed defect when the re-test passes, and reopens it when it fails again', () => {
    const db = freshDb();
    const id = processRun(db, addRun(db), [result()], [], '').created[0];
    setStatus(db, id, 'Fixed', 'fix deployed', 'developer');
    const pass = processRun(db, addRun(db), [result({ outcome: 'passed', error: null })], [], '');
    assert.deepEqual(pass.verified, [id]);
    assert.equal(status(db, id), 'Verified');
    const again = processRun(db, addRun(db), [result()], [], '');
    assert.deepEqual(again.reopened, [id]);
    assert.equal(status(db, id), 'Reopened');
    assert.equal(db.get<{ reopen_count: number }>('SELECT reopen_count FROM defects WHERE id = ?', id)!.reopen_count, 1);
  });

  it('marks an open defect as "passing since" without changing its status', () => {
    const db = freshDb();
    const id = processRun(db, addRun(db), [result()], [], '').created[0];
    const run = addRun(db);
    const s = processRun(db, run, [result({ outcome: 'passed', error: null })], [], '');
    assert.deepEqual(s.passingOpen, [id]);
    assert.equal(status(db, id), 'New');
    assert.equal(db.get<{ passing_since_run: number }>('SELECT passing_since_run FROM defects WHERE id = ?', id)!.passing_since_run, run);
  });

  it('does not verify when the same test still fails on another project', () => {
    const db = freshDb();
    const id = processRun(db, addRun(db), [result()], [], '').created[0];
    setStatus(db, id, 'Fixed', 'fix', 'developer');
    processRun(db, addRun(db), [result({ outcome: 'passed', error: null }), result({ project: 'mobile', key: 'mobile::abc' })], [], '');
    assert.equal(status(db, id), 'Reopened');
  });

  it('reports flaky tests without logging defects', () => {
    const db = freshDb();
    const s = processRun(db, addRun(db), [result({ outcome: 'flaky' })], [], '');
    assert.deepEqual(s.created, []);
    assert.equal(s.flaky.length, 1);
  });

  it('enforces workflow transitions for people but not for automation', () => {
    const db = freshDb();
    const id = processRun(db, addRun(db), [result()], [], '').created[0];
    assert.throws(() => setStatus(db, id, 'Closed', 'skip ahead', 'user'), /Cannot move/);
    setStatus(db, id, 'Closed', 'override', 'automation', false);
    assert.equal(status(db, id), 'Closed');
  });
});
