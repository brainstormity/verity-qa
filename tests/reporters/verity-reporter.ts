import type { FullConfig, FullResult, Reporter, Suite, TestCase, TestResult, TestStep } from '@playwright/test/reporter';
import fs from 'node:fs';
import path from 'node:path';

/**
 * Verity reporter.
 *
 * Writes results.json: one record per test with its test-case and story ids
 * (from tags), final outcome (passed / failed / flaky / skipped), retries,
 * error, the steps that ran (used as "steps to reproduce" in defects) and
 * evidence (screenshot, video, trace). It also prints one machine-readable
 * progress line per finished test, which the dashboard streams live.
 */

export interface VerityTestRecord {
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

export interface VerityResults {
  startedAt: string;
  finishedAt: string;
  status: FullResult['status'];
  baseURL: string;
  projects: string[];
  stats: { total: number; passed: number; failed: number; flaky: number; skipped: number };
  tests: VerityTestRecord[];
}

const ANSI = /\x1b\[[0-9;]*m/g;
const clean = (s?: string) => (s ?? '').replace(ANSI, '');

function collectSteps(steps: TestStep[], out: string[], depth = 0) {
  for (const s of steps) {
    if (s.category === 'test.step' || (depth === 0 && (s.category === 'pw:api' || s.category === 'expect'))) {
      out.push(`${'  '.repeat(depth)}${s.title}${s.error ? '  ✗' : ''}`);
    }
    if (s.category === 'test.step') collectSteps(s.steps, out, depth + 1);
  }
}

export default class VerityReporter implements Reporter {
  private outputFile: string;
  private startedAt = new Date();
  private config!: FullConfig;
  private total = 0;
  private done = 0;
  private records = new Map<string, VerityTestRecord>();

  constructor(options: { outputFile?: string } = {}) {
    this.outputFile = options.outputFile ?? path.resolve('reports', 'results.json');
  }

  onBegin(config: FullConfig, suite: Suite) {
    this.config = config;
    this.total = suite.allTests().length;
    console.log(`@@VERITY ${JSON.stringify({ event: 'begin', total: this.total })}`);
  }

  onTestEnd(test: TestCase, result: TestResult) {
    const project = test.parent.project()?.name ?? '';
    const key = `${project}::${test.id}`;
    const outcome = test.outcome();
    const finalAttempt = result.retry === test.retries || result.status === 'passed' || result.status === 'skipped';
    const tags = [...new Set(test.tags)];
    const prev = this.records.get(key);
    const steps: string[] = [];
    collectSteps(result.steps, steps);
    const err = result.errors[0] ?? result.error;
    const record: VerityTestRecord = {
      key,
      title: test.title,
      titlePath: test.titlePath().filter(Boolean),
      file: path.relative(this.config.rootDir, test.location.file),
      line: test.location.line,
      project,
      tags,
      testCaseIds: tags.filter((t) => /^@TC-\d+$/.test(t)).map((t) => t.slice(1)),
      storyIds: tags.filter((t) => /^@US-\d+$/.test(t)).map((t) => t.slice(1)),
      outcome: outcome === 'expected' ? 'passed' : outcome === 'flaky' ? 'flaky' : outcome === 'skipped' ? 'skipped' : 'failed',
      durationMs: (prev?.durationMs ?? 0) + result.duration,
      retries: result.retry,
      // Keep the first failure's details for flaky tests so the cause stays visible.
      error: err
        ? {
            message: clean(err.message).slice(0, 4000),
            stack: clean(err.stack).slice(0, 4000),
            snippet: clean(err.snippet),
            location: err.location ? `${path.relative(this.config.rootDir, err.location.file)}:${err.location.line}` : undefined,
          }
        : (prev?.error ?? null),
      steps: steps.length ? steps : (prev?.steps ?? []),
      attachments: result.attachments
        .filter((a) => a.path)
        .map((a) => ({ name: a.name, contentType: a.contentType, path: a.path! }))
        .concat(result.status === 'passed' ? [] : []),
      annotations: test.annotations.map((a) => ({ type: a.type, description: a.description })),
    };
    if (!record.attachments.length && prev) record.attachments = prev.attachments;
    this.records.set(key, record);
    if (finalAttempt) {
      this.done++;
      console.log(
        `@@VERITY ${JSON.stringify({ event: 'test', done: this.done, total: this.total, title: test.title, project, outcome: record.outcome, ids: record.testCaseIds })}`,
      );
    }
  }

  async onEnd(result: FullResult) {
    const tests = [...this.records.values()];
    const count = (o: VerityTestRecord['outcome']) => tests.filter((t) => t.outcome === o).length;
    const out: VerityResults = {
      startedAt: this.startedAt.toISOString(),
      finishedAt: new Date().toISOString(),
      status: result.status,
      baseURL: String(this.config.projects[0]?.use.baseURL ?? ''),
      projects: [...new Set(tests.map((t) => t.project))],
      stats: { total: tests.length, passed: count('passed'), failed: count('failed'), flaky: count('flaky'), skipped: count('skipped') },
      tests,
    };
    fs.mkdirSync(path.dirname(this.outputFile), { recursive: true });
    fs.writeFileSync(this.outputFile, JSON.stringify(out, null, 2));
    console.log(`@@VERITY ${JSON.stringify({ event: 'end', status: result.status, stats: out.stats })}`);
  }

  printsToStdio() {
    return false;
  }
}
