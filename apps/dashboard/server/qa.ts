import fs from 'node:fs';
import path from 'node:path';
import YAML from 'yaml';
import { z } from 'zod';
import { type Db, json, now } from './db.ts';

/**
 * Loads requirements and test cases from qa/*.yaml (the source of truth kept in git),
 * validates them and upserts them into the database. Records created in the dashboard
 * (AI or rule-based drafts, manual cases) are kept; repo records are refreshed.
 */
export const AcceptanceSchema = z.object({ id: z.string().regex(/^AC-\d{2}\.\d+$/), text: z.string().min(5) });
export const StorySchema = z.object({
  id: z.string().regex(/^US-\d{2}$/),
  epic: z.string(),
  title: z.string(),
  priority: z.enum(['P1', 'P2', 'P3']),
  story: z.string(),
  acceptance: z.array(AcceptanceSchema).min(1),
});
export const StepSchema = z.object({ action: z.string().min(1), expected: z.string().min(1) });
export const TestCaseSchema = z.object({
  id: z.string().regex(/^TC-\d{3}$/),
  title: z.string(),
  story: z.string().regex(/^US-\d{2}$/),
  covers: z.array(z.string()).default([]),
  type: z.enum(['functional', 'negative', 'api', 'accessibility', 'performance', 'security', 'visual', 'ai', 'exploratory']),
  priority: z.enum(['P1', 'P2', 'P3']),
  automation: z.enum(['automated', 'manual']),
  preconditions: z.string().optional(),
  steps: z.array(StepSchema).min(1),
});

export type Story = z.infer<typeof StorySchema>;
export type TestCase = z.infer<typeof TestCaseSchema>;

export interface QaIssues {
  errors: string[];
  warnings: string[];
}

export function readQaFiles(qaDir: string) {
  const req = YAML.parse(fs.readFileSync(path.join(qaDir, 'requirements.yaml'), 'utf8')) as { stories: unknown[] };
  const tcs = YAML.parse(fs.readFileSync(path.join(qaDir, 'test-cases.yaml'), 'utf8')) as { cases: unknown[] };
  const stories = z.array(StorySchema).parse(req.stories);
  const cases = z.array(TestCaseSchema).parse(tcs.cases);
  return { stories, cases };
}

/** Cross-checks the QA model: unique ids, valid links, every story covered. */
export function validateQa(stories: Story[], cases: TestCase[]): QaIssues {
  const errors: string[] = [];
  const warnings: string[] = [];
  const storyIds = new Set(stories.map((s) => s.id));
  const acIds = new Set(stories.flatMap((s) => s.acceptance.map((a) => a.id)));
  const seen = new Set<string>();
  for (const c of cases) {
    if (seen.has(c.id)) errors.push(`${c.id}: duplicate test case id`);
    seen.add(c.id);
    if (!storyIds.has(c.story)) errors.push(`${c.id}: unknown story ${c.story}`);
    for (const ac of c.covers) if (!acIds.has(ac)) errors.push(`${c.id}: unknown acceptance criterion ${ac}`);
  }
  for (const s of stories) {
    if (!cases.some((c) => c.story === s.id)) warnings.push(`${s.id}: no test cases`);
    for (const ac of s.acceptance) if (!cases.some((c) => c.covers.includes(ac.id))) warnings.push(`${ac.id}: not covered by any test case`);
  }
  return { errors, warnings };
}

export function syncQa(db: Db, qaDir: string): QaIssues {
  const { stories, cases } = readQaFiles(qaDir);
  const issues = validateQa(stories, cases);
  db.tx(() => {
    for (const s of stories) {
      db.run(
        `INSERT INTO stories(id, epic, title, priority, story, acceptance) VALUES(?,?,?,?,?,?)
         ON CONFLICT(id) DO UPDATE SET epic=excluded.epic, title=excluded.title, priority=excluded.priority, story=excluded.story, acceptance=excluded.acceptance`,
        s.id, s.epic, s.title, s.priority, s.story, JSON.stringify(s.acceptance),
      );
    }
    for (const c of cases) {
      db.run(
        `INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, preconditions, steps, source, status, created_at)
         VALUES(?,?,?,?,?,?,?,?,?, 'repo', 'active', ?)
         ON CONFLICT(id) DO UPDATE SET title=excluded.title, story_id=excluded.story_id, covers=excluded.covers, type=excluded.type,
           priority=excluded.priority, automation=excluded.automation, preconditions=excluded.preconditions, steps=excluded.steps,
           source='repo', status='active'`,
        c.id, c.title, c.story, JSON.stringify(c.covers), c.type, c.priority, c.automation, c.preconditions ?? null, JSON.stringify(c.steps), now(),
      );
    }
    // Repo cases removed from YAML disappear; dashboard-created ones stay.
    const ids = cases.map((c) => c.id);
    db.run(`DELETE FROM test_cases WHERE source = 'repo' AND id NOT IN (${ids.map(() => '?').join(',')})`, ...ids);
  });
  return issues;
}

export interface StoryRow {
  id: string;
  epic: string;
  title: string;
  priority: string;
  story: string;
  acceptance: { id: string; text: string }[];
  linear_id: string | null;
  linear_identifier: string | null;
  linear_url: string | null;
}

export interface TestCaseRow {
  id: string;
  title: string;
  story_id: string;
  covers: string[];
  type: string;
  priority: string;
  automation: string;
  preconditions: string | null;
  steps: { action: string; expected: string }[];
  source: string;
  status: string;
  created_at: string;
  linear_id: string | null;
  linear_identifier: string | null;
  linear_url: string | null;
}

export function getStories(db: Db): StoryRow[] {
  return db.all<Record<string, unknown>>('SELECT * FROM stories ORDER BY id').map((r) => ({ ...r, acceptance: json(r.acceptance, []) }) as unknown as StoryRow);
}

export function getTestCases(db: Db, includeDrafts = true): TestCaseRow[] {
  return db
    .all<Record<string, unknown>>(`SELECT * FROM test_cases ${includeDrafts ? '' : "WHERE status = 'active'"} ORDER BY id`)
    .map((r) => ({ ...r, covers: json(r.covers, []), steps: json(r.steps, []) }) as unknown as TestCaseRow);
}

export function nextTestCaseId(db: Db): string {
  const ids = db.all<{ id: string }>('SELECT id FROM test_cases').map((r) => Number(r.id.slice(3)));
  return `TC-${String(Math.max(200, ...ids) + 1).padStart(3, '0')}`;
}
