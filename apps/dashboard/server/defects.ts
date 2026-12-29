import { createHash } from 'node:crypto';
import { EventEmitter } from 'node:events';
import fs from 'node:fs';
import path from 'node:path';
import { config, paths } from './config.ts';
import { type Db, json, now } from './db.ts';
import { getTestCases } from './qa.ts';
import { heuristicTriage } from './triage.ts';

/** The defect workflow. Automation moves defects too: a failing re-test reopens, a passing re-test verifies. */
export const STATUSES = ['New', 'Open', 'In Progress', 'Fixed', 'Verified', 'Closed', 'Reopened', 'Rejected', 'Duplicate'] as const;
export type DefectStatus = (typeof STATUSES)[number];
export const OPEN_STATUSES: DefectStatus[] = ['New', 'Open', 'In Progress', 'Reopened'];
export const TRANSITIONS: Record<DefectStatus, DefectStatus[]> = {
  New: ['Open', 'In Progress', 'Fixed', 'Rejected', 'Duplicate'],
  Open: ['In Progress', 'Fixed', 'Rejected', 'Duplicate'],
  'In Progress': ['Fixed', 'Open'],
  Fixed: ['Verified', 'Reopened'],
  Verified: ['Closed', 'Reopened'],
  Closed: ['Reopened'],
  Reopened: ['In Progress', 'Fixed', 'Rejected'],
  Rejected: ['Reopened'],
  Duplicate: ['Reopened'],
};
export const SEVERITIES = ['S1', 'S2', 'S3', 'S4'] as const;

export const defectKey = (id: number) => `DEF-${String(id).padStart(3, '0')}`;

/** Emits 'created' and 'status' events so integrations (Linear) can react. */
export const defectBus = new EventEmitter();

export interface ResultRecord {
  key: string;
  title: string;
  titlePath: string[];
  file: string;
  line: number;
  project: string;
  tags: string[];
  testCaseIds: string[];
  storyIds: string[];
  outcome: 'passed' | 'failed' | 'flaky' | 'skipped';
  durationMs: number;
  retries: number;
  error: { message: string; stack?: string; snippet?: string; location?: string } | null;
  steps: string[];
  attachments: { name: string; contentType: string; path: string }[];
  annotations: { type: string; description?: string }[];
}

/** Removes run-specific noise (timings, ids, random emails, ANSI) so the same bug always gets the same signature. */
export function normalizeError(message: string): string {
  return message
    .replace(/\x1b\[[0-9;]*m/g, '')
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l && !/^(Call log|at |- |\d+ \||>)/.test(l))
    .slice(0, 4)
    .join(' | ')
    .replace(/\b\d+(\.\d+)?\s?ms\b/g, '<ms>')
    .replace(/ORD-\d+/g, 'ORD-<n>')
    .replace(/qa\+[0-9a-f]+@/g, 'qa+<id>@')
    .replace(/\b[0-9a-f]{8,}\b/g, '<hex>')
    .replace(/:\d{4,5}\b/g, ':<port>')
    .replace(/\s+/g, ' ')
    .slice(0, 300);
}

export const testIdentity = (r: Pick<ResultRecord, 'testCaseIds' | 'title'>) => `${r.testCaseIds[0] ?? 'untracked'}::${r.title}`;

export function signatureFor(r: ResultRecord): string {
  return createHash('sha1').update(`${testIdentity(r)}|${normalizeError(r.error?.message ?? '')}`).digest('hex').slice(0, 16);
}

export function severityFor(tags: string[], type?: string): (typeof SEVERITIES)[number] {
  if (tags.includes('@critical')) return 'S1';
  if (tags.includes('@P1')) return 'S2';
  if (tags.includes('@P2') || type === 'security') return 'S3';
  return 'S4';
}

/** Pulls "Expected"/"Received" out of a Playwright assertion error when present. */
export function expectedReceived(message: string): { expected?: string; received?: string } {
  const clean = message.replace(/\x1b\[[0-9;]*m/g, '');
  const exp = /Expected(?: string| pattern| value)?:\s*(.+)/.exec(clean)?.[1]?.trim();
  const rec = /Received(?: string| value)?:\s*(.+)/.exec(clean)?.[1]?.trim();
  return { expected: exp, received: rec };
}

export function summarizeError(message: string): string {
  const axe = /"?([a-z0-9-]+) \((serious|critical)\): ([^—"\n]+)/.exec(message);
  if (axe) return `${axe[1]} (${axe[2]}): ${axe[3].trim()}`.slice(0, 120);
  const { expected, received } = expectedReceived(message);
  if (expected && received) return `expected ${expected.slice(0, 60)}, got ${received.slice(0, 60)}`;
  const clean = message.replace(/\x1b\[[0-9;]*m/g, '');
  const waiting = /waiting for (.+)/.exec(clean)?.[1];
  if (/Timeout|timed out/i.test(clean) && waiting) return `timed out waiting for ${waiting.slice(0, 90)}`;
  return clean.split('\n').find((l) => l.trim())?.replace(/^Error:\s*/, '').slice(0, 110) ?? 'test failed';
}

function copyEvidence(defectId: number, runId: number, attachments: ResultRecord['attachments']) {
  const dir = path.join(paths.evidence, defectKey(defectId), `run-${runId}`);
  const out: { name: string; contentType: string; path: string; runId: number }[] = [];
  for (const a of attachments) {
    if (!fs.existsSync(a.path)) continue;
    fs.mkdirSync(dir, { recursive: true });
    const target = path.join(dir, path.basename(a.path));
    fs.copyFileSync(a.path, target);
    out.push({ name: a.name, contentType: a.contentType, path: path.relative(config.dataDir, target), runId });
  }
  return out;
}

export function addEvent(db: Db, defectId: number, type: string, note: string, actor: string, from?: string | null, to?: string | null) {
  db.run('INSERT INTO defect_events(defect_id, at, type, from_status, to_status, note, actor) VALUES(?,?,?,?,?,?,?)', defectId, now(), type, from ?? null, to ?? null, note, actor);
}

export function setStatus(db: Db, id: number, to: DefectStatus, note: string, actor: string, enforce = true): void {
  const d = db.get<{ status: DefectStatus }>('SELECT status FROM defects WHERE id = ?', id);
  if (!d) throw new Error(`Defect ${id} not found`);
  if (d.status === to) return;
  if (enforce && !TRANSITIONS[d.status].includes(to)) throw new Error(`Cannot move ${defectKey(id)} from ${d.status} to ${to}`);
  const extra = to === 'Fixed' ? ', fixed_at = ?' : to === 'Closed' ? ', closed_at = ?' : '';
  const params: unknown[] = [to, now()];
  if (extra) params.push(now());
  db.run(`UPDATE defects SET status = ?, updated_at = ?${extra}${to === 'Reopened' ? ', reopen_count = reopen_count + 1, passing_since_run = NULL' : ''} WHERE id = ?`, ...params, id);
  addEvent(db, id, 'status', note, actor, d.status, to);
  defectBus.emit('status', { id, from: d.status, to, note, actor });
}

export interface ProcessSummary {
  created: number[];
  occurrences: number[];
  reopened: number[];
  verified: number[];
  passingOpen: number[];
  flaky: string[];
}

/**
 * Turns a run's results into defect changes:
 *  - new failure signature  -> new defect (with evidence and heuristic triage)
 *  - known open signature   -> occurrence count +1
 *  - fixed/closed signature -> Reopened
 *  - test now passing       -> Fixed defects become Verified; open ones are marked "passing since"
 *  - flaky (passed on retry)-> reported as flaky, no defect
 */
export function processRun(db: Db, runId: number, results: ResultRecord[], faults: string[], baseUrl: string): ProcessSummary {
  const summary: ProcessSummary = { created: [], occurrences: [], reopened: [], verified: [], passingOpen: [], flaky: [] };
  const cases = new Map(getTestCases(db).map((c) => [c.id, c]));
  const byIdentity = new Map<string, ResultRecord[]>();
  for (const r of results) {
    if (r.outcome === 'skipped') continue;
    const k = testIdentity(r);
    byIdentity.set(k, [...(byIdentity.get(k) ?? []), r]);
  }

  db.tx(() => {
    for (const [identity, group] of byIdentity) {
      const failed = group.filter((r) => r.outcome === 'failed');
      if (group.some((r) => r.outcome === 'flaky')) summary.flaky.push(identity);

      if (failed.length) {
        const r = failed[0];
        const sig = signatureFor(r);
        const projects = [...new Set(failed.map((f) => f.project))];
        const existing = db.get<{ id: number; status: DefectStatus }>(
          `SELECT id, status FROM defects WHERE signature = ? ORDER BY id DESC LIMIT 1`,
          sig,
        );
        const resultIds = db.all<{ id: number }>(`SELECT id FROM results WHERE run_id = ? AND key IN (${failed.map(() => '?').join(',')})`, runId, ...failed.map((f) => f.key));
        let defectId: number;
        if (existing) {
          defectId = existing.id;
          db.run('UPDATE defects SET occurrences = occurrences + 1, last_run_id = ?, last_seen_at = ?, updated_at = ?, passing_since_run = NULL WHERE id = ?', runId, now(), now(), defectId);
          if (['Fixed', 'Verified', 'Closed'].includes(existing.status)) {
            const evidence = copyEvidence(defectId, runId, r.attachments);
            const prev = json<unknown[]>(db.get<{ evidence: string }>('SELECT evidence FROM defects WHERE id = ?', defectId)?.evidence, []);
            db.run('UPDATE defects SET evidence = ? WHERE id = ?', JSON.stringify([...prev, ...evidence]), defectId);
            setStatus(db, defectId, 'Reopened', `Failed again in run #${runId}`, 'automation', false);
            summary.reopened.push(defectId);
          } else {
            addEvent(db, defectId, 'occurrence', `Failed again in run #${runId} (${projects.join(', ')})`, 'automation');
            summary.occurrences.push(defectId);
          }
        } else {
          const tc = cases.get(r.testCaseIds[0] ?? '');
          const er = expectedReceived(r.error?.message ?? '');
          const steps = [
            ...(tc?.preconditions ? [`Precondition: ${tc.preconditions}`] : []),
            ...(tc?.steps.map((s) => s.action) ?? []),
            ...(r.steps.length ? ['— Automated steps executed —', ...r.steps.slice(0, 25)] : []),
          ];
          const triage = heuristicTriage({ message: r.error?.message ?? '', retries: r.retries, outcome: r.outcome, title: r.title });
          const res = db.run(
            `INSERT INTO defects(title, severity, priority, status, signature, test_key, test_case_id, story_id, test_title, project, environment,
               steps, expected, actual, error, evidence, occurrences, first_run_id, last_run_id, last_seen_at, faults, triage, source, created_at, updated_at)
             VALUES(?,?,?, 'New', ?,?,?,?,?,?,?,?,?,?,?, '[]', 1, ?, ?, ?, ?, ?, 'automation', ?, ?)`,
            `${tc ? tc.title : r.title} — ${summarizeError(r.error?.message ?? '')}`.slice(0, 180),
            severityFor(r.tags, tc?.type),
            tc?.priority ?? 'P3',
            sig,
            identity,
            r.testCaseIds[0] ?? null,
            r.storyIds[0] ?? tc?.story_id ?? null,
            r.title,
            projects.join(', '),
            `ShopLite at ${baseUrl} · ${projects.join(', ')}`,
            JSON.stringify(steps),
            er.expected ?? tc?.steps.map((s) => s.expected).join(' ') ?? null,
            er.received ?? summarizeError(r.error?.message ?? ''),
            r.error?.message ?? null,
            runId,
            runId,
            now(),
            JSON.stringify(faults),
            JSON.stringify(triage),
            now(),
            now(),
          );
          defectId = Number(res.lastInsertRowid);
          db.run('UPDATE defects SET evidence = ? WHERE id = ?', JSON.stringify(copyEvidence(defectId, runId, r.attachments)), defectId);
          addEvent(db, defectId, 'created', `Logged automatically from run #${runId} (${projects.join(', ')})`, 'automation', null, 'New');
          summary.created.push(defectId);
        }
        for (const row of resultIds) db.run('UPDATE results SET defect_id = ? WHERE id = ?', defectId, row.id);
        continue;
      }

      // Every attempt of this test passed (possibly after a retry): re-test evidence for linked defects.
      const linked = db.all<{ id: number; status: DefectStatus; passing_since_run: number | null }>(
        `SELECT id, status, passing_since_run FROM defects WHERE test_key = ? AND status IN ('Fixed','New','Open','In Progress','Reopened')`,
        identity,
      );
      for (const d of linked) {
        if (d.status === 'Fixed') {
          db.run('UPDATE defects SET passing_since_run = ? WHERE id = ?', runId, d.id);
          setStatus(db, d.id, 'Verified', `Re-test passed in run #${runId}`, 'automation');
          summary.verified.push(d.id);
        } else if (!d.passing_since_run) {
          db.run('UPDATE defects SET passing_since_run = ?, updated_at = ? WHERE id = ?', runId, now(), d.id);
          addEvent(db, d.id, 'retest', `Passed in run #${runId} although not marked Fixed — ready to verify`, 'automation');
          summary.passingOpen.push(d.id);
        }
      }
    }
  });
  for (const id of summary.created) defectBus.emit('created', { id });
  return summary;
}

export interface NewDefectInput {
  title: string;
  severity?: string;
  priority?: string;
  storyId?: string | null;
  testCaseId?: string | null;
  steps?: string[];
  expected?: string;
  actual?: string;
  environment?: string;
  source?: 'manual' | 'explorer';
  evidence?: { name: string; contentType: string; path: string }[];
  note?: string;
}

export function createDefect(db: Db, input: NewDefectInput, actor = 'user'): number {
  const res = db.run(
    `INSERT INTO defects(title, severity, priority, status, test_case_id, story_id, steps, expected, actual, environment, evidence, source, created_at, updated_at, last_seen_at)
     VALUES(?,?,?, 'New', ?,?,?,?,?,?,?,?,?,?,?)`,
    input.title.slice(0, 180),
    SEVERITIES.includes(input.severity as never) ? input.severity : 'S3',
    input.priority ?? 'P2',
    input.testCaseId ?? null,
    input.storyId ?? null,
    JSON.stringify(input.steps ?? []),
    input.expected ?? null,
    input.actual ?? null,
    input.environment ?? `ShopLite at ${config.baseUrl}`,
    JSON.stringify(input.evidence ?? []),
    input.source ?? 'manual',
    now(),
    now(),
    now(),
  );
  const id = Number(res.lastInsertRowid);
  addEvent(db, id, 'created', input.note ?? `Logged ${input.source === 'explorer' ? 'from an exploratory session' : 'manually'}`, actor, null, 'New');
  defectBus.emit('created', { id });
  return id;
}

export function getDefect(db: Db, id: number) {
  const d = db.get<Record<string, unknown>>('SELECT * FROM defects WHERE id = ?', id);
  if (!d) return null;
  return {
    ...d,
    key: defectKey(id),
    steps: json(d.steps, []),
    evidence: json(d.evidence, []),
    faults: json(d.faults, []),
    triage: json(d.triage, null),
    transitions: TRANSITIONS[d.status as DefectStatus] ?? [],
    events: db.all('SELECT * FROM defect_events WHERE defect_id = ? ORDER BY id', id),
    results: db.all('SELECT id, run_id, project, outcome, duration_ms FROM results WHERE defect_id = ? ORDER BY id DESC LIMIT 20', id),
  };
}

export function listDefects(db: Db) {
  return db.all<Record<string, unknown>>('SELECT * FROM defects ORDER BY id DESC').map((d) => ({
    ...d,
    key: defectKey(Number(d.id)),
    triage: json(d.triage, null),
    steps: undefined,
    error: undefined,
  }));
}
