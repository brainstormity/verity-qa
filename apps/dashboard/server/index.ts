import express, { type NextFunction, type Request, type Response } from 'express';
import fs from 'node:fs';
import path from 'node:path';
import { aiStatus, aiTriage, generateSpec, generateTestCases, saveSpec } from './ai.ts';
import { config, paths } from './config.ts';
import { Db, json, now } from './db.ts';
import { addEvent, createDefect, defectKey, getDefect, listDefects, OPEN_STATUSES, SEVERITIES, setStatus, STATUSES, TRANSITIONS, type DefectStatus } from './defects.ts';
import { getSession, listSessions, startExplorer, type ExplorerFinding } from './explorer.ts';
import { hub } from './hub.ts';
import { createLinearSync } from './linear.ts';
import { faultMatrix, flakyTests, latestByTestCase, overview, rtm } from './metrics.ts';
import { getStories, getTestCases, nextTestCaseId, syncQa } from './qa.ts';
import { closureReport, DEFAULT_EXIT_CRITERIA, executionReport, mdToHtml, rtmCsv } from './reports.ts';
import { activeRun, cancelRun, recoverRuns, runDir, runLog, startRun, startScheduler, SUITES } from './runner.ts';
import { listShopFaults, setShopFault, shopHealth } from './shop.ts';

const db = new Db(paths.db);
const qaIssues = syncQa(db, config.qaDir);
recoverRuns(db);
startScheduler(db);
const linear = createLinearSync(db);
linear.attach();

const app = express();
app.disable('x-powered-by');
app.use(express.json({ limit: '2mb' }));

/** Optional HTTP Basic auth for the whole dashboard (set DASHBOARD_PASSWORD; any user name). */
const password = process.env.DASHBOARD_PASSWORD;
if (password) {
  app.use((req, res, next) => {
    const [, b64] = (req.headers.authorization ?? '').split(' ');
    const pass = b64 ? Buffer.from(b64, 'base64').toString().split(':').slice(1).join(':') : '';
    if (pass === password) return next();
    res.setHeader('WWW-Authenticate', 'Basic realm="Verity"').status(401).send('Authentication required');
  });
}

/** CSRF guard: state-changing API calls must carry a custom header, which a cross-site form or image cannot send. */
app.use('/api', (req, res, next) => {
  if (['GET', 'HEAD', 'OPTIONS'].includes(req.method) || req.headers['x-verity'] === '1') return next();
  res.status(403).json({ error: 'Missing X-Verity header' });
});

type Handler = (req: Request, res: Response) => unknown;
const h = (fn: Handler) => (req: Request, res: Response, next: NextFunction) => Promise.resolve(fn(req, res)).catch(next);
const id = (req: Request) => Number(req.params.id);

// ------------------------------------------------------------------ meta & overview
app.get('/api/meta', h(async (_req, res) => {
  res.json({
    version: '1.0.0',
    publicUrl: config.publicUrl,
    shop: { url: config.baseUrl, ...(await shopHealth()) },
    ai: aiStatus(db),
    linear: { configured: linear.configured, autoSync: config.linear.autoSync, teamKey: config.linear.teamKey || null, lastError: linear.lastError },
    qa: qaIssues,
    suites: SUITES,
    statuses: STATUSES,
    transitions: TRANSITIONS,
    severities: SEVERITIES,
    activeRun: activeRun(),
  });
}));

app.get('/api/overview', h((_req, res) => res.json({ ...overview(db), activeRun: activeRun() })));
app.get('/api/events', (_req, res) => hub.stream(res, 'activity'));

// ------------------------------------------------------------------ requirements & test cases
app.get('/api/stories', h((_req, res) => res.json(rtm(db))));

app.post('/api/qa/reload', h((_req, res) => res.json(syncQa(db, config.qaDir))));

app.post('/api/stories/:id/generate-tests', h(async (req, res) => res.json(await generateTestCases(db, String(req.params.id)))));

app.get('/api/test-cases', h((_req, res) => {
  const latest = latestByTestCase(db);
  res.json(getTestCases(db).map((c) => ({ ...c, latest: latest.get(c.id) ?? { status: 'not-run' } })));
}));

app.get('/api/test-cases/:id', h((req, res) => {
  const tc = getTestCases(db).find((c) => c.id === req.params.id);
  if (!tc) return res.status(404).json({ error: 'Test case not found' });
  const history = db
    .all<Record<string, unknown>>(
      `SELECT r.id, r.run_id, r.title, r.project, r.outcome, r.duration_ms, r.error_message, r.defect_id, ru.started_at
       FROM results r JOIN runs ru ON ru.id = r.run_id WHERE r.test_case_ids LIKE ? ORDER BY r.id DESC LIMIT 60`,
      `%"${tc.id}"%`,
    )
    .map((r) => ({ ...r, error_message: String(r.error_message ?? '').split('\n')[0] }));
  const specFile = path.join(paths.generatedSpecs, `${tc.id}.spec.ts`);
  res.json({
    ...tc,
    story: getStories(db).find((s) => s.id === tc.story_id) ?? null,
    latest: latestByTestCase(db).get(tc.id) ?? { status: 'not-run' },
    history,
    manual: db.all('SELECT * FROM manual_results WHERE test_case_id = ? ORDER BY id DESC LIMIT 20', tc.id),
    defects: db.all('SELECT id, title, status, severity FROM defects WHERE test_case_id = ? ORDER BY id DESC', tc.id).map((d) => ({ ...d, key: defectKey(Number(d.id)) })),
    generatedSpec: fs.existsSync(specFile) ? fs.readFileSync(specFile, 'utf8') : null,
  });
}));

app.post('/api/test-cases', h((req, res) => {
  const b = req.body as Record<string, unknown>;
  if (!b.title || !b.story_id) return res.status(400).json({ error: 'title and story_id are required' });
  const tcId = nextTestCaseId(db);
  db.run(
    `INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, preconditions, steps, source, status, created_at)
     VALUES(?,?,?,?,?,?,?,?,?, 'manual', 'active', ?)`,
    tcId, b.title, b.story_id, JSON.stringify(b.covers ?? []), b.type ?? 'functional', b.priority ?? 'P2', b.automation ?? 'manual',
    b.preconditions ?? null, JSON.stringify(b.steps ?? []), now(),
  );
  res.status(201).json({ id: tcId });
}));

app.patch('/api/test-cases/:id', h((req, res) => {
  const tc = db.get<{ source: string }>('SELECT source FROM test_cases WHERE id = ?', req.params.id);
  if (!tc) return res.status(404).json({ error: 'Test case not found' });
  if (tc.source === 'repo') return res.status(400).json({ error: 'Repository test cases are edited in qa/test-cases.yaml' });
  const b = req.body as Record<string, unknown>;
  for (const field of ['title', 'type', 'priority', 'automation', 'preconditions', 'status'] as const) {
    if (b[field] !== undefined) db.run(`UPDATE test_cases SET ${field} = ? WHERE id = ?`, b[field], req.params.id);
  }
  if (b.steps) db.run('UPDATE test_cases SET steps = ? WHERE id = ?', JSON.stringify(b.steps), req.params.id);
  res.json({ ok: true });
}));

app.delete('/api/test-cases/:id', h((req, res) => {
  const r = db.run(`DELETE FROM test_cases WHERE id = ? AND source != 'repo'`, req.params.id);
  res.status(r.changes ? 200 : 400).json(r.changes ? { ok: true } : { error: 'Only dashboard-created test cases can be deleted' });
}));

app.post('/api/test-cases/:id/manual-result', h((req, res) => {
  const { status, notes, tester } = req.body as Record<string, string>;
  if (!['pass', 'fail', 'blocked'].includes(status)) return res.status(400).json({ error: 'status must be pass, fail or blocked' });
  db.run('INSERT INTO manual_results(test_case_id, status, notes, tester, created_at) VALUES(?,?,?,?,?)', req.params.id, status, notes ?? null, tester || 'QA', now());
  hub.publish('activity', 'manual-result', null);
  res.status(201).json({ ok: true });
}));

app.post('/api/test-cases/:id/generate-spec', h(async (req, res) => res.json(await generateSpec(db, String(req.params.id)))));
app.post('/api/test-cases/:id/save-spec', h((req, res) => {
  const file = saveSpec(String(req.params.id), String((req.body as { code?: string }).code ?? ''));
  db.run(`UPDATE test_cases SET automation = 'automated' WHERE id = ? AND source != 'repo'`, req.params.id);
  res.json({ file });
}));

// ------------------------------------------------------------------ runs
app.get('/api/runs', h((_req, res) => res.json({ runs: db.all('SELECT * FROM runs ORDER BY id DESC LIMIT 60'), active: activeRun() })));

app.post('/api/runs', h((req, res) => {
  const b = req.body as { suite?: string; grep?: string; projects?: string[]; workers?: number; label?: string; fromRun?: number };
  if (b.suite === 'rerun') {
    const failed = db.all<{ test_case_ids: string; title: string }>(`SELECT test_case_ids, title FROM results WHERE run_id = ? AND outcome = 'failed'`, b.fromRun);
    const ids = [...new Set(failed.flatMap((f) => json<string[]>(f.test_case_ids, [])))];
    if (!ids.length) return res.status(400).json({ error: 'That run has no failed tests with test case ids' });
    b.grep = ids.map((x) => `@${x}\\b`).join('|');
  }
  const runId = startRun(db, { suite: b.suite ?? 'smoke', grep: b.grep, projects: b.projects, workers: b.workers, label: b.label, trigger: b.suite === 'rerun' ? 'rerun' : 'dashboard' });
  res.status(202).json({ id: runId });
}));

app.get('/api/runs/:id', h((req, res) => {
  const run = db.get<Record<string, unknown>>('SELECT * FROM runs WHERE id = ?', id(req));
  if (!run) return res.status(404).json({ error: 'Run not found' });
  const results = db.all<Record<string, unknown>>('SELECT * FROM results WHERE run_id = ? ORDER BY id', id(req)).map((r) => ({
    ...r,
    test_case_ids: json(r.test_case_ids, []),
    story_ids: json(r.story_ids, []),
    tags: json(r.tags, []),
    steps: json(r.steps, []),
    attachments: json(r.attachments, []),
    annotations: json(r.annotations, []),
    title_path: json(r.title_path, []),
  }));
  const hasHtml = fs.existsSync(path.join(runDir(id(req)), 'html', 'index.html'));
  res.json({ ...run, projects: json(run.projects, []), faults: json(run.faults, []), results, hasHtml, active: activeRun()?.id === id(req) ? activeRun() : null });
}));

app.get('/api/runs/:id/log', h((req, res) => res.json({ lines: runLog(id(req)) })));
app.get('/api/runs/:id/events', (req, res) => hub.stream(res, `run:${req.params.id}`));
app.post('/api/runs/:id/cancel', h((req, res) => res.json({ ok: cancelRun(db, id(req)) })));

// ------------------------------------------------------------------ defects
app.get('/api/defects', h((_req, res) => res.json(listDefects(db))));
app.get('/api/defects/:id', h((req, res) => {
  const d = getDefect(db, id(req));
  return d ? res.json(d) : res.status(404).json({ error: 'Defect not found' });
}));

app.post('/api/defects', h((req, res) => {
  const b = req.body as Record<string, unknown>;
  if (!b.title) return res.status(400).json({ error: 'title is required' });
  const defectId = createDefect(db, {
    title: String(b.title),
    severity: b.severity as string,
    storyId: (b.storyId as string) || null,
    testCaseId: (b.testCaseId as string) || null,
    steps: (b.steps as string[]) ?? [],
    expected: b.expected as string,
    actual: b.actual as string,
  });
  res.status(201).json({ id: defectId });
}));

app.patch('/api/defects/:id', h((req, res) => {
  const b = req.body as { status?: DefectStatus; severity?: string; title?: string; note?: string };
  const defectId = id(req);
  if (b.severity && SEVERITIES.includes(b.severity as never)) {
    db.run('UPDATE defects SET severity = ?, updated_at = ? WHERE id = ?', b.severity, now(), defectId);
    addEvent(db, defectId, 'edit', `Severity set to ${b.severity}`, 'user');
  }
  if (b.title) {
    db.run('UPDATE defects SET title = ?, updated_at = ? WHERE id = ?', b.title.slice(0, 180), now(), defectId);
    addEvent(db, defectId, 'edit', 'Title updated', 'user');
  }
  if (b.status) setStatus(db, defectId, b.status, b.note || `Moved to ${b.status}`, 'user');
  else if (b.note) addEvent(db, defectId, 'comment', b.note, 'user');
  hub.publish('activity', 'defect', { id: defectId });
  res.json(getDefect(db, defectId));
}));

app.post('/api/defects/:id/triage', h(async (req, res) => res.json(await aiTriage(db, id(req)))));
app.post('/api/defects/:id/linear', h(async (req, res) => {
  await linear.pushDefect(id(req));
  res.json(getDefect(db, id(req)));
}));

// ------------------------------------------------------------------ reports
app.get('/api/reports/execution/:id', h((req, res) => {
  const md = executionReport(db, id(req));
  if (req.query.format === 'html') return res.type('html').send(mdToHtml(md, `Execution report — run ${req.params.id}`));
  if (req.query.format === 'md') return res.type('text/markdown').attachment(`execution-report-run-${req.params.id}.md`).send(md);
  res.json({ md });
}));

app.get('/api/reports/closure', h(async (req, res) => {
  const { data, md } = await closureReport(db, { lastRuns: Number(req.query.runs ?? 10), ai: req.query.ai === '1', title: req.query.title as string | undefined });
  if (req.query.format === 'html') return res.type('html').send(mdToHtml(md, data.title));
  if (req.query.format === 'md') return res.type('text/markdown').attachment('test-closure-report.md').send(md);
  res.json({ data, md });
}));

app.get('/api/reports/rtm.csv', h((_req, res) => res.type('text/csv').attachment('traceability-matrix.csv').send(rtmCsv(db))));
app.get('/api/flaky', h((_req, res) => res.json(flakyTests(db))));

// ------------------------------------------------------------------ fault injection
app.get('/api/faults', h(async (_req, res) => {
  try {
    res.json(faultMatrix(db, await listShopFaults()));
  } catch {
    res.status(503).json({ error: 'Fault injection is unavailable: start the shop with SHOP_TEST_HOOKS=1' });
  }
}));

app.put('/api/faults/:id', h(async (req, res) => {
  await setShopFault(String(req.params.id), Boolean((req.body as { enabled?: boolean }).enabled));
  res.json(faultMatrix(db, await listShopFaults()));
}));

/** Simulates a developer shipping the fix: the fault is switched off and its open defects move to Fixed, ready for re-test. */
app.post('/api/faults/:id/ship-fix', h(async (req, res) => {
  const faults = await listShopFaults();
  const fault = faults.find((f) => f.id === req.params.id);
  if (!fault) return res.status(404).json({ error: 'Unknown fault' });
  await setShopFault(fault.id, false);
  const open = db.all<{ id: number; test_case_id: string; faults: string }>(
    `SELECT id, test_case_id, faults FROM defects WHERE status IN (${OPEN_STATUSES.map(() => '?').join(',')})`,
    ...OPEN_STATUSES,
  );
  const fixed: string[] = [];
  for (const d of open) {
    if (fault.detectedBy.includes(d.test_case_id) && json<string[]>(d.faults, [fault.id]).includes(fault.id)) {
      setStatus(db, d.id, 'Fixed', `Fix deployed (${fault.title}); awaiting re-test`, 'developer', false);
      fixed.push(defectKey(d.id));
    }
  }
  res.json({ fixed, matrix: faultMatrix(db, await listShopFaults()) });
}));

// ------------------------------------------------------------------ AI explorer
app.get('/api/explorer', h((_req, res) => res.json(listSessions(db))));
app.post('/api/explorer', h((req, res) => {
  const b = req.body as { charter?: string; maxSteps?: number; signedIn?: boolean };
  if (!b.charter?.trim()) return res.status(400).json({ error: 'A charter is required' });
  res.status(202).json({ id: startExplorer(db, { charter: b.charter.trim(), maxSteps: b.maxSteps, signedIn: b.signedIn }) });
}));
app.get('/api/explorer/:id', h((req, res) => {
  const s = getSession(db, id(req));
  return s ? res.json(s) : res.status(404).json({ error: 'Session not found' });
}));
app.get('/api/explorer/:id/events', (req, res) => hub.stream(res, `explorer:${req.params.id}`));
app.post('/api/explorer/:id/findings/:index/defect', h((req, res) => {
  const s = getSession(db, id(req));
  if (!s) return res.status(404).json({ error: 'Session not found' });
  const findings = s.findings as ExplorerFinding[];
  const f = findings[Number(req.params.index)];
  if (!f) return res.status(404).json({ error: 'Finding not found' });
  if (f.defectId) return res.json({ id: f.defectId });
  const steps = (s.steps as { index: number; outcome: string }[]).filter((x) => x.index <= f.step).map((x) => x.outcome);
  const defectId = createDefect(db, {
    title: f.title,
    severity: f.severity,
    steps,
    expected: f.expected,
    actual: f.actual ?? f.description,
    source: 'explorer',
    evidence: f.screenshot ? [{ name: `explorer step ${f.step}`, contentType: 'image/jpeg', path: f.screenshot }] : [],
    note: `Logged from exploratory session #${s.id} (step ${f.step}, ${f.oracle})`,
  });
  findings[Number(req.params.index)] = { ...f, defectId };
  db.run('UPDATE explorer_sessions SET findings = ? WHERE id = ?', JSON.stringify(findings), s.id);
  res.status(201).json({ id: defectId });
}));

// ------------------------------------------------------------------ integrations & settings
app.get('/api/linear', h(async (_req, res) => res.json(await linear.status())));
app.post('/api/linear/sync', h(async (req, res) => {
  const what = (req.body as { what?: string }).what ?? 'all';
  const result =
    what === 'stories' ? { stories: await linear.syncStories() }
    : what === 'test-cases' ? { testCases: await linear.syncTestCases() }
    : what === 'defects' ? { defects: await linear.syncDefects() }
    : what === 'pull' ? { pulled: await linear.pull() }
    : await linear.syncAll();
  res.json(result);
}));

app.get('/api/settings', h((_req, res) =>
  res.json({
    exitCriteria: { ...DEFAULT_EXIT_CRITERIA, ...db.setting('exit_criteria', {}) },
    schedule: db.setting('schedule', { enabled: false, hour: 2, suite: 'regression' }),
  }),
));
app.put('/api/settings', h((req, res) => {
  const b = req.body as { exitCriteria?: object; schedule?: object };
  if (b.exitCriteria) db.setSetting('exit_criteria', b.exitCriteria);
  if (b.schedule) db.setSetting('schedule', b.schedule);
  res.json({ ok: true });
}));

// ------------------------------------------------------------------ files & SPA
app.use('/files', express.static(config.dataDir, { index: ['index.html'], fallthrough: false }));
if (fs.existsSync(config.webDist)) {
  app.use(express.static(config.webDist, { index: false }));
  app.get(/^\/(?!api\/|files\/).*/, (_req, res) => res.sendFile(path.join(config.webDist, 'index.html')));
}

app.use((err: Error, _req: Request, res: Response, _next: NextFunction) => {
  const status = /not found/i.test(err.message) ? 404 : /not configured|Cannot move|required|must|Unknown|already running/i.test(err.message) ? 400 : 500;
  if (status === 500) console.error(err);
  res.status(status).json({ error: err.message });
});

app.listen(config.port, config.host, () => {
  console.log(`Verity dashboard on http://${config.host}:${config.port} · testing ${config.baseUrl} · AI ${aiStatus(db).enabled ? 'on' : 'off'} · Linear ${linear.configured ? 'on' : 'off'}`);
  if (qaIssues.errors.length) console.warn('QA model errors:', qaIssues.errors);
});
