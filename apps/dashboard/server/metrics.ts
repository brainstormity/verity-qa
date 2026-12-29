import { type Db, json } from './db.ts';
import { OPEN_STATUSES } from './defects.ts';
import { getStories, getTestCases } from './qa.ts';
import type { ShopFault } from './shop.ts';

export type CaseStatus = 'passed' | 'failed' | 'flaky' | 'skipped' | 'blocked' | 'not-run';

export interface CaseResult {
  status: CaseStatus;
  runId: number | null;
  at: string | null;
  source: 'automation' | 'manual' | null;
  note?: string | null;
}

interface ResultLite {
  run_id: number;
  test_case_ids: string;
  outcome: string;
  title: string;
  key: string;
  started_at: string;
}

const FINISHED = `('passed','failed')`;

function recentResults(db: Db, runLimit = 40, sinceRunId = 0): ResultLite[] {
  return db.all<ResultLite>(
    `SELECT r.run_id, r.test_case_ids, r.outcome, r.title, r.key, ru.started_at FROM results r JOIN runs ru ON ru.id = r.run_id
     WHERE ru.status IN ${FINISHED} AND ru.id >= ? AND ru.id IN (SELECT id FROM runs WHERE status IN ${FINISHED} ORDER BY id DESC LIMIT ?)
     ORDER BY r.run_id DESC`,
    sinceRunId,
    runLimit,
  );
}

/** Latest status of every test case: the most recent run that executed it, or the latest manual execution. */
export function latestByTestCase(db: Db, sinceRunId = 0): Map<string, CaseResult> {
  const out = new Map<string, CaseResult>();
  const outcomes = new Map<string, { runId: number; at: string; list: string[] }>();
  for (const r of recentResults(db, 40, sinceRunId)) {
    for (const tc of json<string[]>(r.test_case_ids, [])) {
      const cur = outcomes.get(tc);
      if (!cur) outcomes.set(tc, { runId: r.run_id, at: r.started_at, list: [r.outcome] });
      else if (cur.runId === r.run_id) cur.list.push(r.outcome);
    }
  }
  for (const [tc, o] of outcomes) {
    const status: CaseStatus = o.list.includes('failed')
      ? 'failed'
      : o.list.includes('flaky')
        ? 'flaky'
        : o.list.every((x) => x === 'skipped')
          ? 'skipped'
          : 'passed';
    out.set(tc, { status, runId: o.runId, at: o.at, source: 'automation' });
  }
  const manual = db.all<{ test_case_id: string; status: string; created_at: string; notes: string }>(
    `SELECT m.* FROM manual_results m JOIN (SELECT test_case_id, MAX(id) id FROM manual_results GROUP BY test_case_id) x ON x.id = m.id`,
  );
  for (const m of manual) {
    const map: Record<string, CaseStatus> = { pass: 'passed', fail: 'failed', blocked: 'blocked' };
    out.set(m.test_case_id, { status: map[m.status] ?? 'not-run', runId: null, at: m.created_at, source: 'manual', note: m.notes });
  }
  return out;
}

export function flakyTests(db: Db, runs = 15) {
  const rows = recentResults(db, runs).reverse(); // oldest first
  const byId = new Map<string, { title: string; tc: string | null; flaky: number; flips: number; last: string | null; runs: number }>();
  for (const r of rows) {
    const tc = json<string[]>(r.test_case_ids, [])[0] ?? null;
    const id = `${tc ?? 'untracked'}::${r.title}`;
    const cur = byId.get(id) ?? { title: r.title, tc, flaky: 0, flips: 0, last: null, runs: 0 };
    cur.runs++;
    if (r.outcome === 'flaky') cur.flaky++;
    const pf = r.outcome === 'failed' ? 'F' : r.outcome === 'skipped' ? null : 'P';
    if (pf && cur.last && pf !== cur.last) cur.flips++;
    if (pf) cur.last = pf;
    byId.set(id, cur);
  }
  return [...byId.entries()]
    .filter(([, v]) => v.flaky > 0 || v.flips >= 2)
    .map(([identity, v]) => ({ identity, title: v.title, testCaseId: v.tc, flakyCount: v.flaky, flips: v.flips, runs: v.runs, score: Math.min(100, Math.round(((v.flaky + v.flips) / v.runs) * 100)) }))
    .sort((a, b) => b.score - a.score);
}

export function rtm(db: Db, sinceRunId = 0) {
  const latest = latestByTestCase(db, sinceRunId);
  const cases = getTestCases(db, false);
  const openDefects = db.all<{ id: number; story_id: string; test_case_id: string; severity: string; status: string; title: string }>(
    `SELECT id, story_id, test_case_id, severity, status, title FROM defects WHERE status IN (${OPEN_STATUSES.map(() => '?').join(',')}) OR status = 'Fixed'`,
    ...OPEN_STATUSES,
  );
  return getStories(db).map((s) => {
    const storyCases = cases.filter((c) => c.story_id === s.id);
    const withStatus = storyCases.map((c) => ({ id: c.id, title: c.title, type: c.type, priority: c.priority, automation: c.automation, covers: c.covers, ...(latest.get(c.id) ?? { status: 'not-run' as CaseStatus, runId: null, at: null, source: null }) }));
    const acceptance = s.acceptance.map((ac) => {
      const covering = withStatus.filter((c) => c.covers.includes(ac.id));
      const status: CaseStatus | 'uncovered' = !covering.length
        ? 'uncovered'
        : covering.some((c) => c.status === 'failed')
          ? 'failed'
          : covering.every((c) => c.status === 'passed' || c.status === 'flaky')
            ? 'passed'
            : 'not-run';
      return { ...ac, testCases: covering.map((c) => c.id), status };
    });
    const defects = openDefects.filter((d) => d.story_id === s.id);
    const status = acceptance.some((a) => a.status === 'failed') ? 'failed' : acceptance.every((a) => a.status === 'passed') ? 'passed' : acceptance.some((a) => a.status === 'uncovered') ? 'partial' : 'not-run';
    return { ...s, testCases: withStatus, acceptanceStatus: acceptance, defects, status };
  });
}

export function overview(db: Db) {
  const runs = db.all<Record<string, number | string>>(`SELECT * FROM runs WHERE status IN ${FINISHED} ORDER BY id DESC LIMIT 20`).reverse();
  const trend = runs.map((r) => ({
    id: r.id,
    label: r.label,
    at: r.started_at,
    total: r.total,
    passed: r.passed,
    failed: r.failed,
    flaky: r.flaky,
    passRate: Number(r.total) - Number(r.skipped) > 0 ? Math.round(((Number(r.passed) + Number(r.flaky)) / (Number(r.total) - Number(r.skipped))) * 1000) / 10 : 0,
    durationMs: r.duration_ms,
  }));
  const cases = getTestCases(db, false);
  const latest = latestByTestCase(db);
  const exec: Record<CaseStatus, number> = { passed: 0, failed: 0, flaky: 0, skipped: 0, blocked: 0, 'not-run': 0 };
  for (const c of cases) exec[latest.get(c.id)?.status ?? 'not-run']++;
  const matrix = rtm(db);
  const acs = matrix.flatMap((s) => s.acceptanceStatus);
  const defects = db.all<{ status: string; severity: string; created_at: string; fixed_at: string | null; reopen_count: number }>('SELECT status, severity, created_at, fixed_at, reopen_count FROM defects');
  const open = defects.filter((d) => (OPEN_STATUSES as string[]).includes(d.status));
  const byStatus: Record<string, number> = {};
  for (const d of defects) byStatus[d.status] = (byStatus[d.status] ?? 0) + 1;
  const bySeverity: Record<string, number> = { S1: 0, S2: 0, S3: 0, S4: 0 };
  for (const d of open) bySeverity[d.severity]++;
  const fixed = defects.filter((d) => d.fixed_at);
  const mttrHours = fixed.length ? fixed.reduce((s, d) => s + (Date.parse(d.fixed_at!) - Date.parse(d.created_at)), 0) / fixed.length / 3_600_000 : null;
  return {
    lastRun: db.get(`SELECT * FROM runs ORDER BY id DESC LIMIT 1`) ?? null,
    trend,
    tests: {
      total: cases.length,
      automated: cases.filter((c) => c.automation === 'automated').length,
      manual: cases.filter((c) => c.automation === 'manual').length,
      drafts: Number(db.get<{ n: number }>(`SELECT COUNT(*) n FROM test_cases WHERE status = 'draft'`)?.n ?? 0),
    },
    execution: exec,
    coverage: {
      stories: matrix.length,
      storiesPassing: matrix.filter((s) => s.status === 'passed').length,
      acceptance: acs.length,
      acceptanceCovered: acs.filter((a) => a.status !== 'uncovered').length,
      acceptancePassing: acs.filter((a) => a.status === 'passed').length,
    },
    defects: {
      total: defects.length,
      open: open.length,
      byStatus,
      openBySeverity: bySeverity,
      mttrHours: mttrHours === null ? null : Math.round(mttrHours * 10) / 10,
      reopened: defects.reduce((s, d) => s + Number(d.reopen_count), 0),
    },
    flaky: flakyTests(db).slice(0, 8),
  };
}

/** Fault-detection matrix: did the suite catch each injected fault the last time it ran with the fault on? */
export function faultMatrix(db: Db, faults: ShopFault[]) {
  const runs = db.all<{ id: number; faults: string; started_at: string }>(`SELECT id, faults, started_at FROM runs WHERE status IN ${FINISHED} ORDER BY id DESC LIMIT 40`);
  const rows = faults.map((f) => {
    for (const r of runs) {
      if (!json<string[]>(r.faults, []).includes(f.id)) continue;
      const results = db.all<{ test_case_ids: string; outcome: string }>('SELECT test_case_ids, outcome FROM results WHERE run_id = ?', r.id);
      const relevant = results.filter((x) => json<string[]>(x.test_case_ids, []).some((t) => f.detectedBy.includes(t)));
      if (!relevant.length) continue;
      const caughtBy = [
        ...new Set(
          relevant.filter((x) => x.outcome === 'failed' || x.outcome === 'flaky').flatMap((x) => json<string[]>(x.test_case_ids, []).filter((t) => f.detectedBy.includes(t))),
        ),
      ];
      return { ...f, verdict: caughtBy.length ? ('caught' as const) : ('missed' as const), runId: r.id, at: r.started_at, caughtBy };
    }
    return { ...f, verdict: 'untested' as const, runId: null, at: null, caughtBy: [] as string[] };
  });
  const tested = rows.filter((r) => r.verdict !== 'untested');
  return { faults: rows, score: tested.length ? Math.round((tested.filter((r) => r.verdict === 'caught').length / tested.length) * 100) : null };
}
