import { chromium, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { aiEnabled, claudeJson } from '../../../lib/ai/anthropic.ts';
import { logAiUsage } from './ai.ts';
import { config, paths } from './config.ts';
import { type Db, json, now } from './db.ts';
import { hub } from './hub.ts';

/**
 * Exploratory testing agent.
 *
 * Observe → decide → act loop over a real browser:
 *   observe: URL, accessibility tree (ARIA snapshot), console errors, failed requests
 *   decide:  an LLM picks the next action toward the charter and reports suspected bugs
 *            (without a key, a seeded "monkey" picks actions and feeds hostile inputs)
 *   act:     Playwright executes the action by role/label, like a user would
 * Deterministic oracles (5xx responses, uncaught exceptions, console errors) raise
 * findings in both modes. Every step is screenshotted and the session is traced.
 */

export interface ExplorerAction {
  type: 'click' | 'fill' | 'select' | 'press' | 'navigate' | 'done';
  role?: string;
  name?: string;
  label?: string;
  value?: string;
  key?: string;
  url?: string;
}

export interface ExplorerStep {
  index: number;
  url: string;
  thought: string;
  action: ExplorerAction;
  outcome: string;
  ok: boolean;
  screenshot: string;
}

export interface ExplorerFinding {
  title: string;
  severity: 'S1' | 'S2' | 'S3' | 'S4';
  description: string;
  expected?: string;
  actual?: string;
  step: number;
  screenshot?: string;
  oracle: 'ai' | 'console-error' | 'page-error' | 'server-error';
  defectId?: number;
}

const HOSTILE_INPUTS = ['', '   ', 'a'.repeat(260), '<script>alert(1)</script>', 'Zoë Ñandú 😀', '-1', '0', '99999999999', "' OR 1=1 --", '12a45', '4242 4242 4242 4242'];

let running = 0;

/** Two findings are the same when their titles share most words (the agent rephrases what it already reported). */
export function similarTitle(a: string, b: string): boolean {
  const words = (t: string) => new Set(t.toLowerCase().replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter((w) => w.length > 2));
  const A = words(a);
  const B = words(b);
  if (!A.size || !B.size) return false;
  const shared = [...A].filter((w) => B.has(w)).length;
  return shared / Math.min(A.size, B.size) >= 0.6;
}

type AiFinding = { title: string; severity: ExplorerFinding['severity']; description: string; expected?: string; actual?: string };

function mulberry32(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Lists visible, interactable controls with their accessible names.
 * Passed to the page as a string: the TypeScript runner (esbuild) would otherwise inject helpers that do not exist in the browser.
 */
const CANDIDATES_SCRIPT = `(() => {
  const out = [];
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; };
  for (const el of Array.from(document.querySelectorAll('a[href], button:not([disabled]), input:not([type=hidden]), select'))) {
    if (!visible(el)) continue;
    const text = (el.getAttribute('aria-label') || el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 60);
    const id = el.getAttribute('id');
    const lab = id ? document.querySelector('label[for="' + id + '"]') : null;
    const label = lab ? lab.textContent.trim() : undefined;
    if (el.tagName === 'A') {
      const href = el.getAttribute('href') || '';
      if (href.startsWith('http') && !href.startsWith(location.origin)) continue;
      out.push({ kind: 'click', role: 'link', name: text });
    } else if (el.tagName === 'BUTTON') out.push({ kind: 'click', role: 'button', name: text });
    else if (el.tagName === 'SELECT') out.push({ kind: 'select', role: 'combobox', name: label || '', label });
    else out.push({ kind: 'fill', role: 'textbox', name: label || el.getAttribute('name') || '', label });
  }
  return out.filter((c) => c.name);
})()`;

async function candidates(page: Page): Promise<{ kind: string; role: string; name: string; label?: string }[]> {
  return page.evaluate(CANDIDATES_SCRIPT);
}

async function execute(page: Page, a: ExplorerAction): Promise<string> {
  const opts = { timeout: 4000 };
  switch (a.type) {
    case 'click': {
      const loc = page.getByRole((a.role as 'button') ?? 'button', { name: a.name }).first();
      await loc.click(opts);
      return `clicked ${a.role} "${a.name}"`;
    }
    case 'fill': {
      const loc = page.getByLabel(a.label ?? a.name ?? '', { exact: false }).or(page.getByRole('textbox', { name: a.name ?? a.label })).first();
      await loc.fill(a.value ?? '', opts);
      return `typed ${JSON.stringify((a.value ?? '').slice(0, 40))} into "${a.label ?? a.name}"`;
    }
    case 'select': {
      const loc = page.getByLabel(a.label ?? a.name ?? '').first();
      const values = await loc.locator('option').allInnerTexts();
      const choice = a.value && values.includes(a.value) ? a.value : values[Math.min(1, values.length - 1)];
      await loc.selectOption({ label: choice }, opts);
      return `selected "${choice}" in "${a.label ?? a.name}"`;
    }
    case 'press':
      await page.keyboard.press(a.key ?? 'Enter');
      return `pressed ${a.key ?? 'Enter'}`;
    case 'navigate': {
      const url = new URL(a.url ?? '/', config.baseUrl);
      if (url.origin !== new URL(config.baseUrl).origin) throw new Error('Navigation outside the application under test is not allowed');
      await page.goto(url.toString(), opts);
      return `navigated to ${url.pathname}${url.search}`;
    }
    default:
      return 'finished';
  }
}

export function listSessions(db: Db) {
  return db.all('SELECT id, charter, mode, status, started_at, finished_at, max_steps, summary FROM explorer_sessions ORDER BY id DESC LIMIT 30');
}

export type Session = Record<string, unknown> & { id: number; steps: ExplorerStep[]; findings: ExplorerFinding[] };

export function getSession(db: Db, id: number): Session | null {
  const s = db.get<Record<string, unknown>>('SELECT * FROM explorer_sessions WHERE id = ?', id);
  return s ? ({ ...s, id: Number(s.id), steps: json<ExplorerStep[]>(s.steps, []), findings: json<ExplorerFinding[]>(s.findings, []) } as Session) : null;
}

export function startExplorer(db: Db, input: { charter: string; maxSteps?: number; signedIn?: boolean }): number {
  if (running >= 1) throw new Error('An exploratory session is already running');
  const maxSteps = Math.max(3, Math.min(input.maxSteps ?? 10, 25));
  const mode = aiEnabled() ? 'ai' : 'heuristic';
  const res = db.run(`INSERT INTO explorer_sessions(charter, mode, status, started_at, max_steps) VALUES(?,?, 'running', ?, ?)`, input.charter, mode, now(), maxSteps);
  const id = Number(res.lastInsertRowid);
  running++;
  void explore(db, id, input.charter, maxSteps, input.signedIn ?? true, mode)
    .catch((e) => {
      db.run(`UPDATE explorer_sessions SET status = 'error', error = ?, finished_at = ? WHERE id = ?`, String((e as Error).message), now(), id);
      hub.publish(`explorer:${id}`, 'done', { status: 'error', error: String((e as Error).message) });
    })
    .finally(() => running--);
  return id;
}

async function explore(db: Db, id: number, charter: string, maxSteps: number, signedIn: boolean, mode: 'ai' | 'heuristic') {
  const dir = path.join(paths.explorer, String(id));
  fs.mkdirSync(dir, { recursive: true });
  const rel = (f: string) => path.relative(config.dataDir, f);
  const browser = await chromium.launch();
  const context = await browser.newContext({ baseURL: config.baseUrl, viewport: { width: 1280, height: 800 } });
  await context.tracing.start({ screenshots: true, snapshots: true });
  const page = await context.newPage();
  const steps: ExplorerStep[] = [];
  const findings: ExplorerFinding[] = [];
  const seen = new Set<string>();
  let pending: Omit<ExplorerFinding, 'step'>[] = [];
  const oracle = (f: Omit<ExplorerFinding, 'step'>) => {
    if (seen.has(f.title)) return;
    seen.add(f.title);
    pending.push(f);
  };
  page.on('console', (m) => m.type() === 'error' && oracle({ title: `Console error: ${m.text().slice(0, 100)}`, severity: 'S3', description: m.text(), oracle: 'console-error' }));
  page.on('pageerror', (e) => oracle({ title: `Uncaught exception: ${e.message.slice(0, 100)}`, severity: 'S2', description: e.stack ?? e.message, oracle: 'page-error' }));
  page.on('response', (r) => {
    if (r.status() >= 500) oracle({ title: `Server error ${r.status()} on ${new URL(r.url()).pathname}`, severity: 'S2', description: `${r.request().method()} ${r.url()} returned ${r.status()}`, oracle: 'server-error' });
  });

  try {
    if (signedIn) {
      const email = `explorer+${id}-${Date.now()}@shop.test`;
      await context.request.post('/api/users', { data: { name: 'Explorer Agent', email, password: 'Explore123' } });
      await context.request.post('/login', { form: { email, password: 'Explore123', next: '/' } });
    }
    await page.goto('/');
    const rand = mulberry32(id * 7919);
    for (let i = 1; i <= maxSteps; i++) {
      const shot = path.join(dir, `step-${String(i).padStart(2, '0')}.jpg`);
      await page.screenshot({ path: shot, type: 'jpeg', quality: 60 });
      let thought = '';
      let action: ExplorerAction = { type: 'done' };
      let aiFinding = null as AiFinding | null;

      if (mode === 'ai') {
        const snapshot = (await page.locator('body').ariaSnapshot().catch(() => '')).slice(0, 6000);
        const history = steps.slice(-8).map((s) => `${s.index}. ${s.outcome}${s.ok ? '' : ' (failed)'} → ${new URL(s.url).pathname}`).join('\n');
        const { data, usage, model } = await claudeJson<{ thought: string; action: ExplorerAction; finding: AiFinding | null }>({
          system:
            'You are an expert exploratory tester driving a browser. Pursue the charter, prefer unusual but realistic inputs, check that what you see matches what a careful user expects, ' +
            'and report concrete bugs only when the screen shows wrong behaviour. Never leave the site.',
          prompt:
            `Charter: ${charter}\nStep ${i} of ${maxSteps}. Current URL: ${page.url()}\n\nRecent steps:\n${history || '(none yet)'}\n\n` +
            `Already reported (do not report again):\n${findings.map((f) => `- ${f.title}`).join('\n') || '(nothing yet)'}\n\n` +
            `Accessibility snapshot of the page:\n${snapshot}\n\n` +
            'Return {"thought":"short reasoning","action":{"type":"click|fill|select|press|navigate|done","role":"button|link|checkbox|...","name":"accessible name",' +
            '"label":"field label for fill/select","value":"text","key":"Enter","url":"/path"},"finding":null or {"title","severity":"S1|S2|S3|S4","description","expected","actual"}}',
          images: [{ mediaType: 'image/jpeg', base64: fs.readFileSync(shot).toString('base64') }],
          maxTokens: 700,
        });
        logAiUsage(db, 'explorer', model, usage);
        thought = data.thought;
        action = data.action ?? { type: 'done' };
        aiFinding = data.finding;
      } else {
        const options = await candidates(page);
        const pick = options[Math.floor(rand() * options.length)];
        if (!pick) action = { type: 'navigate', url: '/' };
        else if (pick.kind === 'fill') action = { type: 'fill', label: pick.label ?? pick.name, name: pick.name, value: HOSTILE_INPUTS[Math.floor(rand() * HOSTILE_INPUTS.length)] };
        else if (pick.kind === 'select') action = { type: 'select', label: pick.label ?? pick.name };
        else action = { type: 'click', role: pick.role, name: pick.name };
        thought = `Monkey step: ${action.type} on a random visible control`;
        if (action.type === 'fill' && rand() < 0.5) {
          await execute(page, action).catch(() => undefined);
          action = { type: 'press', key: 'Enter' };
          thought += ' then submit';
        }
      }

      let outcome = '';
      let ok = true;
      if (action.type !== 'done') {
        try {
          outcome = await execute(page, action);
          await page.waitForLoadState('domcontentloaded', { timeout: 5000 }).catch(() => undefined);
        } catch (e) {
          ok = false;
          outcome = `could not ${action.type}: ${(e as Error).message.split('\n')[0].slice(0, 120)}`;
        }
      } else outcome = 'agent finished the charter';

      const step: ExplorerStep = { index: i, url: page.url(), thought, action, outcome, ok, screenshot: rel(shot) };
      steps.push(step);
      hub.publish(`explorer:${id}`, 'step', step);
      if (aiFinding?.title && !findings.some((f) => similarTitle(f.title, aiFinding!.title))) pending.push({ ...aiFinding, oracle: 'ai', screenshot: rel(shot) });
      for (const f of pending) {
        const finding: ExplorerFinding = { ...f, step: i, screenshot: f.screenshot ?? rel(shot) };
        findings.push(finding);
        hub.publish(`explorer:${id}`, 'finding', finding);
      }
      pending = [];
      db.run('UPDATE explorer_sessions SET steps = ?, findings = ? WHERE id = ?', JSON.stringify(steps), JSON.stringify(findings), id);
      if (action.type === 'done') break;
    }
  } finally {
    await context.tracing.stop({ path: path.join(dir, 'trace.zip') }).catch(() => undefined);
    await browser.close();
  }
  const summary = `${steps.length} steps, ${findings.length} finding(s) (${findings.filter((f) => f.oracle === 'ai').length} from AI judgement, ${findings.filter((f) => f.oracle !== 'ai').length} from automatic oracles).`;
  db.run(`UPDATE explorer_sessions SET status = 'done', finished_at = ?, steps = ?, findings = ?, summary = ? WHERE id = ?`, now(), JSON.stringify(steps), JSON.stringify(findings), summary, id);
  hub.publish(`explorer:${id}`, 'done', { status: 'done', summary });
}
