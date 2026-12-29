import { aiEnabled, claude } from '../../../lib/ai/anthropic.ts';
import { config } from './config.ts';
import { type Db, json, now } from './db.ts';
import { defectKey, OPEN_STATUSES } from './defects.ts';
import { flakyTests, latestByTestCase, rtm } from './metrics.ts';
import { getTestCases } from './qa.ts';
import { logAiUsage } from './ai.ts';

export interface ExitCriteria {
  minPassRate: number;
  requireP1Pass: boolean;
  maxOpenS1: number;
  maxOpenS2: number;
  minRequirementCoverage: number;
  maxFlakyRate: number;
}

export const DEFAULT_EXIT_CRITERIA: ExitCriteria = {
  minPassRate: 95,
  requireP1Pass: true,
  maxOpenS1: 0,
  maxOpenS2: 0,
  minRequirementCoverage: 100,
  maxFlakyRate: 5,
};

const pct = (a: number, b: number) => (b ? Math.round((a / b) * 1000) / 10 : 0);
const esc = (s: unknown) => String(s ?? '').replace(/\|/g, '\\|').replace(/\n/g, ' ');
const date = (iso: unknown) => (iso ? new Date(String(iso)).toISOString().replace('T', ' ').slice(0, 16) + ' UTC' : '—');

// ------------------------------------------------------------------ markdown -> HTML (for the subset we generate)
function inline(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');
}

export function mdToHtml(md: string, title: string): string {
  const out: string[] = [];
  const lines = md.split('\n');
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (/^#{1,3} /.test(l)) {
      const level = l.indexOf(' ');
      out.push(`<h${level}>${inline(l.slice(level + 1))}</h${level}>`);
    } else if (l.startsWith('|')) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith('|')) {
        rows.push(lines[i].slice(1, -1).split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|')));
        i++;
      }
      i--;
      const [head, , ...body] = rows;
      out.push(`<table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join('')}</tr></thead><tbody>${body.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`);
    } else if (/^- /.test(l)) {
      const items: string[] = [];
      while (i < lines.length && /^- /.test(lines[i])) items.push(`<li>${inline(lines[i++].slice(2))}</li>`);
      i--;
      out.push(`<ul>${items.join('')}</ul>`);
    } else if (l.startsWith('> ')) out.push(`<blockquote>${inline(l.slice(2))}</blockquote>`);
    else if (l.trim()) out.push(`<p>${inline(l)}</p>`);
  }
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>${inline(title)}</title><style>
body{font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1.5rem;color:#1d1d1f}
h1{border-bottom:3px solid #4f46e5;padding-bottom:.4rem}h2{margin-top:2rem;color:#312e81}
table{border-collapse:collapse;width:100%;margin:.8rem 0;font-size:13.5px}th,td{border:1px solid #d4d4d8;padding:.4rem .55rem;text-align:left;vertical-align:top}
th{background:#eef2ff}code{background:#f4f4f5;padding:0 .25rem;border-radius:3px}blockquote{border-left:4px solid #4f46e5;margin:1rem 0;padding:.4rem 1rem;background:#f5f3ff}
@media print{body{margin:0}a{color:inherit}}</style></head><body>${out.join('\n')}</body></html>`;
}

// ------------------------------------------------------------------ execution report (one run)
export function executionReport(db: Db, runId: number): string {
  const run = db.get<Record<string, unknown>>('SELECT * FROM runs WHERE id = ?', runId);
  if (!run) throw new Error(`Run ${runId} not found`);
  const results = db.all<Record<string, unknown>>('SELECT * FROM results WHERE run_id = ? ORDER BY outcome, title', runId);
  const executed = Number(run.total) - Number(run.skipped);
  const failed = results.filter((r) => r.outcome === 'failed');
  const flaky = results.filter((r) => r.outcome === 'flaky');
  const byProject = new Map<string, { p: number; f: number; k: number; s: number }>();
  for (const r of results) {
    const b = byProject.get(String(r.project)) ?? { p: 0, f: 0, k: 0, s: 0 };
    if (r.outcome === 'passed') b.p++;
    else if (r.outcome === 'failed') b.f++;
    else if (r.outcome === 'flaky') b.k++;
    else b.s++;
    byProject.set(String(r.project), b);
  }
  const md = [
    `# Test Execution Report — Run #${runId}`,
    `**Suite:** ${run.label} · **Status:** ${String(run.status).toUpperCase()} · **Started:** ${date(run.started_at)} · **Duration:** ${Math.round(Number(run.duration_ms) / 1000)} s`,
    `**Application under test:** ${config.baseUrl} · **Projects:** ${json<string[]>(run.projects, []).join(', ')} · **Trigger:** ${run.trigger}`,
    json<string[]>(run.faults, []).length ? `> Fault injection active during this run: ${json<string[]>(run.faults, []).join(', ')}` : '',
    '## Summary',
    '| Total | Passed | Failed | Flaky | Skipped | Pass rate |',
    '|---|---|---|---|---|---|',
    `| ${run.total} | ${run.passed} | ${run.failed} | ${run.flaky} | ${run.skipped} | ${pct(Number(run.passed) + Number(run.flaky), executed)}% |`,
    '## By project',
    '| Project | Passed | Failed | Flaky | Skipped |',
    '|---|---|---|---|---|',
    ...[...byProject].map(([p, b]) => `| ${p} | ${b.p} | ${b.f} | ${b.k} | ${b.s} |`),
    '## Failures',
    failed.length
      ? ['| Test case | Test | Project | Error | Defect |', '|---|---|---|---|---|', ...failed.map((r) => `| ${json<string[]>(r.test_case_ids, []).join(', ') || '—'} | ${esc(r.title)} | ${r.project} | ${esc(String(r.error_message ?? '').split('\n')[0].slice(0, 160))} | ${r.defect_id ? defectKey(Number(r.defect_id)) : '—'} |`)].join('\n')
      : 'No failures.',
    '## Flaky tests (passed on retry)',
    flaky.length ? flaky.map((r) => `- ${json<string[]>(r.test_case_ids, []).join(', ')} ${r.title} (${r.project}, ${r.retries} retr${Number(r.retries) === 1 ? 'y' : 'ies'})`).join('\n') : 'None.',
    `## Artefacts`,
    `- Playwright HTML report with traces: ${config.publicUrl}/files/runs/${runId}/html/index.html`,
    `- JUnit XML: ${config.publicUrl}/files/runs/${runId}/junit.xml`,
    `_Generated ${date(now())} by Verity._`,
  ];
  return md.filter((l) => l !== '').join('\n\n');
}

// ------------------------------------------------------------------ closure report (a test cycle)
export interface ClosureOptions {
  lastRuns?: number;
  title?: string;
  ai?: boolean;
}

export async function closureReport(db: Db, opts: ClosureOptions = {}) {
  const lastRuns = Math.max(1, Math.min(opts.lastRuns ?? 10, 40));
  const runs = db.all<Record<string, unknown>>(`SELECT * FROM runs WHERE status IN ('passed','failed') ORDER BY id DESC LIMIT ?`, lastRuns).reverse();
  if (!runs.length) throw new Error('No finished runs yet. Run a suite first.');
  const first = runs[0];
  const sinceRun = Number(first.id);
  const cycleStart = String(first.started_at);
  const criteria = { ...DEFAULT_EXIT_CRITERIA, ...db.setting<Partial<ExitCriteria>>('exit_criteria', {}) };
  const cases = getTestCases(db, false);
  const latest = latestByTestCase(db, sinceRun);
  const status = (id: string) => latest.get(id)?.status ?? 'not-run';
  const executed = cases.filter((c) => !['not-run', 'skipped'].includes(status(c.id)));
  const passed = cases.filter((c) => ['passed', 'flaky'].includes(status(c.id)));
  const failed = cases.filter((c) => status(c.id) === 'failed');
  const blocked = cases.filter((c) => status(c.id) === 'blocked');
  const p1 = cases.filter((c) => c.priority === 'P1');
  const p1Passed = p1.filter((c) => ['passed', 'flaky'].includes(status(c.id)));
  const matrix = rtm(db, sinceRun);
  const acs = matrix.flatMap((s) => s.acceptanceStatus.map((a) => ({ ...a, story: s.id })));
  const covered = acs.filter((a) => a.status !== 'uncovered');
  const verified = acs.filter((a) => a.status === 'passed');
  const defects = db.all<Record<string, unknown>>('SELECT * FROM defects WHERE created_at >= ? OR status IN (' + OPEN_STATUSES.map(() => '?').join(',') + ") OR status = 'Fixed' ORDER BY id", cycleStart, ...OPEN_STATUSES);
  const open = defects.filter((d) => (OPEN_STATUSES as string[]).includes(String(d.status)) || d.status === 'Fixed');
  const openSev = (s: string) => open.filter((d) => d.severity === s).length;
  const fixedTimes = defects.filter((d) => d.fixed_at).map((d) => (Date.parse(String(d.fixed_at)) - Date.parse(String(d.created_at))) / 3_600_000);
  const totalResults = runs.reduce((s, r) => s + Number(r.total) - Number(r.skipped), 0);
  const flakyResults = runs.reduce((s, r) => s + Number(r.flaky), 0);
  const passRate = pct(passed.length, executed.length);
  const flakyRate = pct(flakyResults, totalResults);
  const reqCoverage = pct(covered.length, acs.length);

  const checks = [
    { name: `Pass rate of executed test cases ≥ ${criteria.minPassRate}%`, actual: `${passRate}%`, met: passRate >= criteria.minPassRate, critical: false },
    { name: 'All P1 test cases executed and passed', actual: `${p1Passed.length}/${p1.length}`, met: !criteria.requireP1Pass || p1Passed.length === p1.length, critical: true },
    { name: `Open S1 (blocker) defects ≤ ${criteria.maxOpenS1}`, actual: String(openSev('S1')), met: openSev('S1') <= criteria.maxOpenS1, critical: true },
    { name: `Open S2 (major) defects ≤ ${criteria.maxOpenS2}`, actual: String(openSev('S2')), met: openSev('S2') <= criteria.maxOpenS2, critical: false },
    { name: `Acceptance criteria covered by tests ≥ ${criteria.minRequirementCoverage}%`, actual: `${reqCoverage}%`, met: reqCoverage >= criteria.minRequirementCoverage, critical: false },
    { name: `Flaky result rate ≤ ${criteria.maxFlakyRate}%`, actual: `${flakyRate}%`, met: flakyRate <= criteria.maxFlakyRate, critical: false },
  ];
  const allMet = checks.every((c) => c.met);
  const criticalMet = checks.filter((c) => c.critical).every((c) => c.met);
  const recommendation = allMet ? 'GO' : criticalMet ? 'GO WITH KNOWN RISKS' : 'NO-GO';

  const data = {
    title: opts.title || 'Test Closure Report — ShopLite',
    generatedAt: now(),
    cycle: { from: cycleStart, to: String(runs[runs.length - 1].finished_at ?? runs[runs.length - 1].started_at), runs: runs.length },
    scope: { stories: matrix.length, testCases: cases.length, automated: cases.filter((c) => c.automation === 'automated').length, manual: cases.filter((c) => c.automation === 'manual').length },
    execution: { planned: cases.length, executed: executed.length, passed: passed.length, failed: failed.length, blocked: blocked.length, notRun: cases.length - executed.length - blocked.length, passRate },
    coverage: { acceptance: acs.length, covered: covered.length, verified: verified.length, pct: reqCoverage },
    defects: { found: defects.filter((d) => String(d.created_at) >= cycleStart).length, open: open.length, openBySeverity: { S1: openSev('S1'), S2: openSev('S2'), S3: openSev('S3'), S4: openSev('S4') }, mttrHours: fixedTimes.length ? Math.round((fixedTimes.reduce((a, b) => a + b, 0) / fixedTimes.length) * 10) / 10 : null, reopened: defects.reduce((s, d) => s + Number(d.reopen_count ?? 0), 0) },
    flakyRate,
    checks,
    recommendation,
    executiveSummary: '' as string,
  };

  const typeCounts = new Map<string, number>();
  for (const c of cases) typeCounts.set(c.type, (typeCounts.get(c.type) ?? 0) + 1);

  if (opts.ai && aiEnabled()) {
    try {
      const out = await claude({
        system: 'You are a QA lead writing the executive summary of a test closure report for engineering and product leadership. Be factual, concise and specific.',
        prompt: `Write a 120-180 word executive summary (plain text, no headings) of this test cycle. Mention the recommendation, the main risks (name the open defects) and what must happen before release.\n\n${JSON.stringify({ ...data, openDefects: open.map((d) => ({ key: defectKey(Number(d.id)), title: d.title, severity: d.severity, status: d.status })) })}`,
        maxTokens: 500,
      });
      logAiUsage(db, 'closure-summary', out.model, out.usage);
      data.executiveSummary = out.text.trim();
    } catch (e) {
      data.executiveSummary = `(AI summary unavailable: ${(e as Error).message})`;
    }
  }
  if (!data.executiveSummary) {
    data.executiveSummary =
      `Across ${runs.length} run(s), ${executed.length} of ${cases.length} test cases were executed with a ${passRate}% pass rate. ` +
      `${open.length} defect(s) remain open or awaiting verification (S1: ${openSev('S1')}, S2: ${openSev('S2')}). ` +
      `${reqCoverage}% of acceptance criteria are covered by tests and ${pct(verified.length, acs.length)}% are verified by passing tests. ` +
      `Recommendation: ${recommendation}.`;
  }

  const md = [
    `# ${data.title}`,
    `**Cycle:** ${date(data.cycle.from)} → ${date(data.cycle.to)} (${runs.length} runs) · **Generated:** ${date(data.generatedAt)}`,
    `> Recommendation: **${recommendation}**`,
    '## 1. Executive summary',
    data.executiveSummary,
    '## 2. Scope',
    `- Application under test: ShopLite (${config.baseUrl})`,
    `- ${matrix.length} user stories, ${acs.length} acceptance criteria`,
    `- ${cases.length} active test cases: ${data.scope.automated} automated, ${data.scope.manual} manual`,
    `- Test types: ${[...typeCounts].map(([t, n]) => `${t} ${n}`).join(', ')}`,
    '- Out of scope: load testing at production scale, payment-provider integration (sandbox cards only)',
    '## 3. Execution summary',
    '| Planned | Executed | Passed | Failed | Blocked | Not run | Pass rate |',
    '|---|---|---|---|---|---|---|',
    `| ${cases.length} | ${executed.length} | ${passed.length} | ${failed.length} | ${blocked.length} | ${data.execution.notRun} | ${passRate}% |`,
    '### Runs in this cycle',
    '| Run | Suite | Started | Passed | Failed | Flaky | Status |',
    '|---|---|---|---|---|---|---|',
    ...runs.map((r) => `| #${r.id} | ${esc(r.label)} | ${date(r.started_at)} | ${r.passed} | ${r.failed} | ${r.flaky} | ${r.status} |`),
    '## 4. Requirement coverage (traceability)',
    '| Story | Title | Acceptance criteria | Verified | Test cases | Open defects | Status |',
    '|---|---|---|---|---|---|---|',
    ...matrix.map((s) => `| ${s.id} | ${esc(s.title)} | ${s.acceptanceStatus.length} | ${s.acceptanceStatus.filter((a) => a.status === 'passed').length} | ${s.testCases.length} | ${s.defects.length} | ${s.status} |`),
    '## 5. Defect summary',
    `Found this cycle: **${data.defects.found}** · Open or awaiting verification: **${open.length}** · Reopened: ${data.defects.reopened} · Mean time to fix: ${data.defects.mttrHours ?? '—'} h`,
    '| Severity | S1 blocker | S2 major | S3 minor | S4 trivial |',
    '|---|---|---|---|---|',
    `| Open | ${openSev('S1')} | ${openSev('S2')} | ${openSev('S3')} | ${openSev('S4')} |`,
    open.length
      ? ['### Open defects (known issues)', '| Defect | Severity | Status | Title | Story | Linear |', '|---|---|---|---|---|---|', ...open.map((d) => `| ${defectKey(Number(d.id))} | ${d.severity} | ${d.status} | ${esc(d.title)} | ${d.story_id ?? '—'} | ${d.linear_identifier ?? '—'} |`)].join('\n')
      : 'No open defects.',
    '## 6. Exit criteria',
    '| Criterion | Actual | Met |',
    '|---|---|---|',
    ...checks.map((c) => `| ${c.name}${c.critical ? ' (release-blocking)' : ''} | ${c.actual} | ${c.met ? '✅ Yes' : '❌ No'} |`),
    '## 7. Risks and quality notes',
    ...(failed.length ? [`- ${failed.length} test case(s) failing: ${failed.map((c) => c.id).join(', ')}`] : []),
    ...(flakyTests(db).length ? [`- Flaky tests to stabilise: ${flakyTests(db).map((f) => f.testCaseId ?? f.title).join(', ')}`] : []),
    ...(acs.length - covered.length ? [`- ${acs.length - covered.length} acceptance criteria without tests`] : []),
    `- Manual test cases executed: ${cases.filter((c) => c.automation === 'manual' && status(c.id) !== 'not-run').length}/${data.scope.manual}`,
    '## 8. Sign-off',
    '| Role | Name | Decision | Date |',
    '|---|---|---|---|',
    '| QA lead |  |  |  |',
    '| Engineering lead |  |  |  |',
    '| Product owner |  |  |  |',
  ];
  return { data, md: md.join('\n\n') };
}

export function rtmCsv(db: Db): string {
  const rows = [['Story', 'Story title', 'Acceptance criterion', 'Criterion', 'Test cases', 'Status']];
  for (const s of rtm(db)) for (const a of s.acceptanceStatus) rows.push([s.id, s.title, a.id, a.text, a.testCases.join(' '), a.status]);
  return rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(',')).join('\n');
}
