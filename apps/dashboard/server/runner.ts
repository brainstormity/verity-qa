import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { config, paths, ROOT } from './config.ts';
import { type Db, json, now } from './db.ts';
import { processRun, type ResultRecord } from './defects.ts';
import { hub } from './hub.ts';
import { activeFaults } from './shop.ts';

export interface SuiteDef {
  label: string;
  description: string;
  args: string[];
  projects?: string[];
}

/** Predefined suites map to Playwright CLI filters (tags, folders, projects). */
export const SUITES: Record<string, SuiteDef> = {
  smoke: { label: 'Smoke', description: 'Critical paths on desktop, mobile and API (tag @smoke).', args: ['--grep', '@smoke'] },
  regression: { label: 'Full regression', description: 'Every automated test on every default project.', args: [] },
  e2e: { label: 'End-to-end UI', description: 'Browser journeys in tests/specs/e2e.', args: ['specs/e2e/'], projects: ['chromium'] },
  api: { label: 'API', description: 'Contract, functional and latency tests over HTTP.', args: [], projects: ['api'] },
  a11y: { label: 'Accessibility', description: 'axe-core WCAG 2.2 AA audits and keyboard checks.', args: ['--grep', '@a11y'], projects: ['chromium'] },
  visual: { label: 'Visual regression', description: 'Screenshot comparison against approved baselines.', args: ['--grep', '@visual'] },
  performance: { label: 'Performance', description: 'Load-time and latency budgets.', args: ['--grep', '@perf'] },
  security: { label: 'Security', description: 'XSS, auth guards, open redirect, headers.', args: ['--grep', '@security'] },
  ai: { label: 'AI checks', description: 'Vision-model assertions (needs ANTHROPIC_API_KEY).', args: ['--grep', '@ai'], projects: ['chromium'] },
};

export interface StartRunInput {
  suite: string;
  grep?: string;
  projects?: string[];
  workers?: number;
  label?: string;
  trigger?: 'dashboard' | 'schedule' | 'api' | 'rerun';
}

interface Active {
  id: number;
  child: ChildProcess;
  log: string[];
  progress: { done: number; total: number };
}

const queue: { id: number; input: StartRunInput }[] = [];
let active: Active | null = null;
const LOG_CAP = 3000;

export const runDir = (id: number) => path.join(paths.runs, String(id));

export function recoverRuns(db: Db) {
  db.run(`UPDATE runs SET status = 'error', error = 'Dashboard restarted during the run', finished_at = ? WHERE status IN ('running','queued')`, now());
}

export function activeRun() {
  return active ? { id: active.id, progress: active.progress } : null;
}

export function runLog(id: number): string[] {
  if (active?.id === id) return active.log;
  const file = path.join(runDir(id), 'run.log');
  return fs.existsSync(file) ? fs.readFileSync(file, 'utf8').split('\n').slice(-LOG_CAP) : [];
}

export function buildArgs(input: StartRunInput): { args: string[]; projects: string[] } {
  const suite = SUITES[input.suite];
  const args = ['test', '-c', 'tests/playwright.config.ts'];
  let projects = input.projects?.length ? input.projects : (suite?.projects ?? []);
  if (input.suite === 'custom' || input.suite === 'rerun') {
    if (!input.grep) throw new Error('A grep pattern is required for custom runs');
  } else if (!suite) throw new Error(`Unknown suite "${input.suite}"`);
  else args.push(...suite.args);
  if (input.grep) args.push('--grep', input.grep);
  for (const p of projects) args.push('--project', p);
  projects = projects.length ? projects : ['api', 'chromium', 'mobile'];
  return { args, projects };
}

export function startRun(db: Db, input: StartRunInput): number {
  const { projects } = buildArgs(input); // validates early
  const label = input.label || (input.suite === 'custom' ? `Custom: ${input.grep}` : input.suite === 'rerun' ? 'Re-run failures' : SUITES[input.suite].label);
  const res = db.run(
    `INSERT INTO runs(label, suite, grep, projects, status, trigger, started_at) VALUES(?,?,?,?, 'queued', ?, ?)`,
    label,
    input.suite,
    input.grep ?? null,
    JSON.stringify(projects),
    input.trigger ?? 'dashboard',
    now(),
  );
  const id = Number(res.lastInsertRowid);
  queue.push({ id, input });
  hub.publish('runs', 'queued', { id });
  void pump(db);
  return id;
}

async function pump(db: Db) {
  if (active || !queue.length) return;
  const next = queue.shift()!;
  try {
    await execute(db, next.id, next.input);
  } catch (e) {
    db.run(`UPDATE runs SET status = 'error', error = ?, finished_at = ? WHERE id = ?`, String((e as Error).message), now(), next.id);
    hub.publish(`run:${next.id}`, 'done', { status: 'error' });
    active = null;
  }
  void pump(db);
}

function execute(db: Db, id: number, input: StartRunInput): Promise<void> {
  return new Promise((resolve, reject) => {
    void (async () => {
      const dir = runDir(id);
      fs.mkdirSync(dir, { recursive: true });
      const faults = await activeFaults().catch(() => [] as string[]);
      const { args } = buildArgs(input);
      db.run(`UPDATE runs SET status = 'running', started_at = ?, faults = ? WHERE id = ?`, now(), JSON.stringify(faults), id);
      const logFile = fs.createWriteStream(path.join(dir, 'run.log'));
      const bin = path.join(ROOT, 'node_modules', '.bin', 'playwright');
      const child = spawn(bin, args, {
        cwd: ROOT,
        detached: true,
        env: {
          ...process.env,
          RUN_DIR: dir,
          BASE_URL: config.baseUrl,
          FORCE_COLOR: '0',
          CI: '',
          ...(input.workers ? { WORKERS: String(input.workers) } : {}),
        },
      });
      active = { id, child, log: [], progress: { done: 0, total: 0 } };
      const a = active;
      hub.publish(`run:${id}`, 'status', { status: 'running', command: `npx playwright ${args.join(' ')}` });
      const onData = (chunk: Buffer) => {
        for (const line of chunk.toString().split('\n')) {
          if (!line.trim()) continue;
          if (line.startsWith('@@VERITY ')) {
            try {
              const ev = JSON.parse(line.slice(9));
              if (ev.event === 'begin') a.progress.total = ev.total;
              if (ev.event === 'test') a.progress = { done: ev.done, total: ev.total };
              hub.publish(`run:${id}`, 'progress', ev);
            } catch {
              /* ignore malformed progress line */
            }
            continue;
          }
          a.log.push(line);
          if (a.log.length > LOG_CAP) a.log.shift();
          logFile.write(`${line}\n`);
          hub.publish(`run:${id}`, 'log', line);
        }
      };
      child.stdout.on('data', onData);
      child.stderr.on('data', onData);
      child.on('error', (e) => {
        logFile.end();
        active = null;
        reject(e);
      });
      child.on('close', (code) => {
        logFile.end();
        try {
          finalize(db, id, code ?? -1);
        } catch (e) {
          db.run(`UPDATE runs SET status = 'error', error = ?, finished_at = ? WHERE id = ?`, String((e as Error).message), now(), id);
        }
        active = null;
        const run = db.get<{ status: string }>('SELECT status FROM runs WHERE id = ?', id);
        hub.publish(`run:${id}`, 'done', run);
        hub.publish('runs', 'finished', { id });
        prune(db);
        resolve();
      });
    })().catch(reject);
  });
}

function finalize(db: Db, id: number, exitCode: number) {
  const current = db.get<{ status: string; faults: string }>('SELECT status, faults FROM runs WHERE id = ?', id)!;
  const file = path.join(runDir(id), 'results.json');
  if (!fs.existsSync(file)) {
    const status = current.status === 'cancelled' ? 'cancelled' : 'error';
    db.run(`UPDATE runs SET status = ?, exit_code = ?, finished_at = ?, error = COALESCE(error, 'No results were produced (see the log)') WHERE id = ?`, status, exitCode, now(), id);
    return;
  }
  const data = JSON.parse(fs.readFileSync(file, 'utf8')) as { stats: Record<string, number>; tests: ResultRecord[]; startedAt: string; finishedAt: string };
  db.tx(() => {
    for (const t of data.tests) {
      db.run(
        `INSERT INTO results(run_id, key, title, title_path, file, line, project, test_case_ids, story_ids, tags, outcome, duration_ms, retries,
           error_message, error_stack, error_location, steps, attachments, annotations) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
        id, t.key, t.title, JSON.stringify(t.titlePath), t.file, t.line, t.project, JSON.stringify(t.testCaseIds), JSON.stringify(t.storyIds),
        JSON.stringify(t.tags), t.outcome, t.durationMs, t.retries, t.error?.message ?? null, t.error?.stack ?? null, t.error?.location ?? null,
        JSON.stringify(t.steps), JSON.stringify(t.attachments.map((x) => ({ ...x, path: path.relative(config.dataDir, x.path) }))), JSON.stringify(t.annotations),
      );
    }
  });
  const s = data.stats;
  const status = current.status === 'cancelled' ? 'cancelled' : s.failed > 0 ? 'failed' : 'passed';
  db.run(
    `UPDATE runs SET status = ?, exit_code = ?, finished_at = ?, total = ?, passed = ?, failed = ?, flaky = ?, skipped = ?, duration_ms = ? WHERE id = ?`,
    status, exitCode, now(), s.total, s.passed, s.failed, s.flaky, s.skipped,
    new Date(data.finishedAt).getTime() - new Date(data.startedAt).getTime(), id,
  );
  if (status !== 'cancelled') processRun(db, id, data.tests, json(current.faults, []), config.baseUrl);
}

export function cancelRun(db: Db, id: number): boolean {
  const queued = queue.findIndex((q) => q.id === id);
  if (queued >= 0) {
    queue.splice(queued, 1);
    db.run(`UPDATE runs SET status = 'cancelled', finished_at = ? WHERE id = ?`, now(), id);
    hub.publish(`run:${id}`, 'done', { status: 'cancelled' });
    return true;
  }
  if (active?.id !== id) return false;
  db.run(`UPDATE runs SET status = 'cancelled' WHERE id = ?`, id);
  try {
    process.kill(-active.child.pid!, 'SIGTERM');
  } catch {
    active.child.kill('SIGTERM');
  }
  return true;
}

/** Keeps the newest N runs on disk; defects keep their own copies of evidence. */
function prune(db: Db) {
  const old = db.all<{ id: number }>('SELECT id FROM runs ORDER BY id DESC LIMIT -1 OFFSET ?', config.keepRuns);
  for (const r of old) {
    fs.rmSync(runDir(r.id), { recursive: true, force: true });
    db.run('DELETE FROM runs WHERE id = ?', r.id);
  }
}

/** Optional nightly regression, configured in Settings. */
export function startScheduler(db: Db) {
  setInterval(() => {
    const sched = db.setting<{ enabled: boolean; hour: number; suite: string }>('schedule', { enabled: false, hour: 2, suite: 'regression' });
    const d = new Date();
    const today = d.toISOString().slice(0, 10);
    if (!sched.enabled || d.getHours() !== sched.hour || db.setting('schedule_last', '') === today) return;
    db.setSetting('schedule_last', today);
    startRun(db, { suite: sched.suite, trigger: 'schedule', label: `Nightly ${SUITES[sched.suite]?.label ?? sched.suite}` });
  }, 60_000).unref();
}
