import fs from 'node:fs';
import path from 'node:path';
import { aiEnabled, aiModel, claude, claudeJson, type ClaudeUsage } from '../../../lib/ai/anthropic.ts';
import { config, paths, ROOT } from './config.ts';
import { type Db, json, now } from './db.ts';
import { addEvent, defectKey, OPEN_STATUSES } from './defects.ts';
import { getStories, getTestCases, nextTestCaseId, type StoryRow } from './qa.ts';
import type { Triage } from './triage.ts';

export function logAiUsage(db: Db, feature: string, model: string, usage: ClaudeUsage) {
  db.run('INSERT INTO ai_log(at, feature, model, input_tokens, output_tokens) VALUES(?,?,?,?,?)', now(), feature, model, usage.inputTokens, usage.outputTokens);
}

export function aiStatus(db: Db) {
  const usage = db.get<{ calls: number; input: number; output: number }>('SELECT COUNT(*) calls, COALESCE(SUM(input_tokens),0) input, COALESCE(SUM(output_tokens),0) output FROM ai_log');
  return { enabled: aiEnabled(), model: aiModel(), usage };
}

const APP_CONTEXT =
  'ShopLite is a web store: catalog with search/category/sort, product pages, cart (quantity 1-10, promo codes SAVE10/WELCOME5/EXPIRED20, ' +
  '8% tax, free shipping from $50), checkout with shipping + card validation (Luhn, MM/YY expiry, 5-digit ZIP), order history, and a JSON API with bearer tokens.';

// ------------------------------------------------------------------ test design
export interface DraftCase {
  title: string;
  type: string;
  priority: string;
  preconditions?: string;
  covers: string[];
  steps: { action: string; expected: string }[];
}

/** Rule-based test design: one positive case per acceptance criterion, plus boundary cases where the criterion contains a limit. */
export function ruleBasedCases(story: StoryRow): DraftCase[] {
  const out: DraftCase[] = [];
  for (const ac of story.acceptance) {
    const parts = /Given (.+?),\s*when (.+?),\s*then (.+)$/i.exec(ac.text);
    const steps = parts
      ? [
          { action: `Arrange: ${parts[1]}`, expected: 'The precondition holds' },
          { action: `Act: ${parts[2]}`, expected: parts[3].replace(/\.$/, '') },
        ]
      : [{ action: `Exercise the behaviour: ${ac.text}`, expected: 'Behaviour matches the acceptance criterion' }];
    out.push({ title: `Verify ${ac.id}: ${ac.text.slice(0, 70)}${ac.text.length > 70 ? '…' : ''}`, type: 'functional', priority: story.priority, covers: [ac.id], steps });
    const limit = /(\$?\d+(?:\.\d+)?)\s*(%|digits|characters|ms|s\b)?/.exec(ac.text);
    if (limit && /(least|most|under|exactly|or more|limited|free when|budget|\d+-\d+)/i.test(ac.text)) {
      out.push({
        title: `Boundary values for ${ac.id} around ${limit[0].trim()}`,
        type: 'negative',
        priority: 'P2',
        covers: [ac.id],
        steps: [
          { action: `Test just below ${limit[0].trim()}`, expected: 'Handled as specified below the limit' },
          { action: `Test exactly at ${limit[0].trim()}`, expected: 'Handled as specified at the limit' },
          { action: `Test just above ${limit[0].trim()}`, expected: 'Handled as specified above the limit' },
        ],
      });
    }
  }
  return out;
}

export async function generateTestCases(db: Db, storyId: string): Promise<{ mode: 'ai' | 'rules'; ids: string[] }> {
  const story = getStories(db).find((s) => s.id === storyId);
  if (!story) throw new Error(`Story ${storyId} not found`);
  const existing = getTestCases(db).filter((c) => c.story_id === storyId);
  let drafts: DraftCase[];
  let mode: 'ai' | 'rules' = 'rules';
  if (aiEnabled()) {
    const { data, usage, model } = await claudeJson<{ cases: DraftCase[] }>({
      system: 'You are a senior QA engineer designing test cases with equivalence partitioning, boundary value analysis, negative testing and risk-based prioritisation.',
      prompt:
        `${APP_CONTEXT}\n\nUser story ${story.id}: ${story.title}\n${story.story}\nAcceptance criteria:\n${story.acceptance.map((a) => `- ${a.id}: ${a.text}`).join('\n')}\n\n` +
        `Existing test cases (do not duplicate):\n${existing.map((c) => `- ${c.id}: ${c.title}`).join('\n') || '(none)'}\n\n` +
        'Propose 3 to 6 NEW test cases that close gaps (edge cases, negative paths, boundaries, accessibility or security angles). ' +
        'Return {"cases":[{"title","type":"functional|negative|api|accessibility|performance|security|visual","priority":"P1|P2|P3","preconditions","covers":["AC-xx.y"],"steps":[{"action","expected"}]}]}',
      maxTokens: 2500,
    });
    logAiUsage(db, 'test-design', model, usage);
    drafts = data.cases;
    mode = 'ai';
  } else {
    drafts = ruleBasedCases(story);
  }
  const ids: string[] = [];
  db.tx(() => {
    for (const d of drafts) {
      const id = nextTestCaseId(db);
      db.run(
        `INSERT INTO test_cases(id, title, story_id, covers, type, priority, automation, preconditions, steps, source, status, created_at)
         VALUES(?,?,?,?,?,?, 'manual', ?, ?, ?, 'draft', ?)`,
        id, d.title, storyId, JSON.stringify(d.covers ?? []), d.type ?? 'functional', d.priority ?? 'P2', d.preconditions ?? null, JSON.stringify(d.steps ?? []), mode, now(),
      );
      ids.push(id);
    }
  });
  return { mode, ids };
}

// ------------------------------------------------------------------ spec generation
export async function generateSpec(db: Db, testCaseId: string): Promise<{ mode: 'ai' | 'template'; code: string }> {
  const tc = getTestCases(db).find((c) => c.id === testCaseId);
  if (!tc) throw new Error(`Test case ${testCaseId} not found`);
  const header = `import { test, expect } from '../../fixtures/index.ts';\nimport { PRODUCTS } from '../../data/shop.ts';\n`;
  if (!aiEnabled()) {
    const steps = tc.steps
      .map((s, i) => `  await test.step(${JSON.stringify(`${i + 1}. ${s.action}`)}, async () => {\n    // Expected: ${s.expected}\n    // TODO: implement with the page objects in tests/pages/index.ts\n  });`)
      .join('\n\n');
    return {
      mode: 'template',
      code: `${header}\ntest(${JSON.stringify(tc.title)}, { tag: ['@${tc.id}', '@${tc.story_id}', '@generated', '@${tc.priority}'] }, async ({ authedPage, customer, catalog, cart, checkout }) => {\n  void authedPage; void customer; void catalog; void cart; void checkout; void PRODUCTS; void expect;\n${steps}\n});\n`,
    };
  }
  const read = (p: string, max = 9000) => fs.readFileSync(path.join(config.testsDir, p), 'utf8').slice(0, max);
  const out = await claude({
    system:
      'You write production-quality Playwright Test code in TypeScript. Use only the fixtures and page objects provided, web-first assertions, test.step for readability, ' +
      'and no fixed waits. Output a single TypeScript file and nothing else.',
    prompt:
      `${APP_CONTEXT}\n\nFixtures (tests/fixtures/index.ts):\n${read('fixtures/index.ts')}\n\nPage objects (tests/pages/index.ts):\n${read('pages/index.ts')}\n\n` +
      `Test data (tests/data/shop.ts):\n${read('data/shop.ts')}\n\nAPI client (tests/api/ShopApi.ts, available as customer.api):\n${read('api/ShopApi.ts')}\n\n` +
      `API response schemas (tests/api/schemas.ts):\n${read('api/schemas.ts')}\n\nExample spec:\n${read('specs/e2e/cart.spec.ts', 3000)}\n\n` +
      'Use only APIs shown above; never guess response shapes. ' +
      `Write tests/specs/generated/${tc.id}.spec.ts implementing this test case. Import from '../../fixtures/index.ts' and '../../data/...'. ` +
      `Tag the test with ['@${tc.id}', '@${tc.story_id}', '@generated', '@${tc.priority}'].\n\nTest case ${tc.id}: ${tc.title}\nType: ${tc.type}\n` +
      `Preconditions: ${tc.preconditions ?? 'none'}\nSteps:\n${tc.steps.map((s, i) => `${i + 1}. ${s.action} → expected: ${s.expected}`).join('\n')}`,
    maxTokens: 6000,
  });
  logAiUsage(db, 'spec-generation', out.model, out.usage);
  return { mode: 'ai', code: stripFences(out.text) };
}

/** Removes Markdown code fences (including an unterminated opening fence from a truncated reply). */
export function stripFences(text: string): string {
  const fenced = /```(?:ts|typescript)?[^\n]*\n([\s\S]*?)```/.exec(text);
  if (fenced) return fenced[1].trim() + '\n';
  return text.replace(/^\s*```[^\n]*\n/, '').replace(/\n```\s*$/, '').trim() + '\n';
}

export function saveSpec(testCaseId: string, code: string): string {
  if (!/^TC-\d{3}$/.test(testCaseId)) throw new Error('Invalid test case id');
  if (!code.includes(`@${testCaseId}`)) throw new Error(`The spec must be tagged @${testCaseId} so results trace back to the test case`);
  if (!code.includes("from '../../fixtures/index.ts'")) throw new Error("The spec must import test from '../../fixtures/index.ts'");
  fs.mkdirSync(paths.generatedSpecs, { recursive: true });
  const file = path.join(paths.generatedSpecs, `${testCaseId}.spec.ts`);
  fs.writeFileSync(file, code);
  return path.relative(ROOT, file);
}

// ------------------------------------------------------------------ AI failure triage
function specSnippet(location: string | null): string {
  if (!location) return '';
  const [file, lineStr] = location.split(':');
  const line = Number(lineStr);
  for (const candidate of [path.join(config.testsDir, 'specs', file), path.join(config.testsDir, file), path.join(ROOT, file)]) {
    if (fs.existsSync(candidate)) {
      const lines = fs.readFileSync(candidate, 'utf8').split('\n');
      return lines.slice(Math.max(0, line - 25), line + 5).map((l, i) => `${Math.max(1, line - 24) + i}: ${l}`).join('\n');
    }
  }
  return '';
}

export async function aiTriage(db: Db, defectId: number): Promise<Triage> {
  const d = db.get<Record<string, unknown>>('SELECT * FROM defects WHERE id = ?', defectId);
  if (!d) throw new Error('Defect not found');
  const tc = getTestCases(db).find((c) => c.id === d.test_case_id);
  const story = getStories(db).find((s) => s.id === d.story_id);
  const latest = db.get<{ error_location: string | null }>('SELECT error_location FROM results WHERE defect_id = ? ORDER BY id DESC LIMIT 1', defectId);
  const evidence = json<{ path: string; contentType: string }[]>(d.evidence, []);
  const shot = evidence.find((e) => e.contentType === 'image/png');
  const images = [];
  if (shot) {
    const buf = fs.readFileSync(path.join(config.dataDir, shot.path));
    if (buf.length < 4_500_000) images.push({ mediaType: 'image/png' as const, base64: buf.toString('base64') });
  }
  const others = db.all<{ id: number; title: string }>(
    `SELECT id, title FROM defects WHERE id != ? AND status IN (${OPEN_STATUSES.map(() => '?').join(',')})`,
    defectId,
    ...OPEN_STATUSES,
  );
  const { data, usage, model } = await claudeJson<Omit<Triage, 'mode'>>({
    system:
      'You are a senior QA engineer triaging an automated test failure. Decide whether it is a product bug, a test issue (wrong locator, outdated expectation, bad test data), ' +
      'an environment problem, or flaky behaviour. Ground every claim in the evidence provided.',
    prompt:
      `${APP_CONTEXT}\n\nRequirement: ${story ? `${story.id} ${story.title}\n${story.acceptance.map((a) => `- ${a.id}: ${a.text}`).join('\n')}` : 'unknown'}\n\n` +
      `Test case: ${tc ? `${tc.id} ${tc.title}\n${tc.steps.map((s) => `- ${s.action} → ${s.expected}`).join('\n')}` : d.test_title}\n\n` +
      `Error:\n${String(d.error ?? d.actual ?? '').slice(0, 3000)}\n\nSteps executed:\n${json<string[]>(d.steps, []).join('\n').slice(0, 2000)}\n\n` +
      `Test code around the failure:\n${specSnippet(latest?.error_location ?? null) || '(not available)'}\n\n` +
      `Other open defects (for duplicate detection):\n${others.map((o) => `- ${defectKey(o.id)}: ${o.title}`).join('\n') || '(none)'}\n\n` +
      (images.length ? 'The screenshot taken at the moment of failure is attached.\n\n' : '') +
      'Return {"category":"product-bug|test-issue|environment|flaky","confidence":0-1,"summary":"a clear defect title under 90 characters","rootCause":"2-3 sentences",' +
      '"suggestedFix":"1-2 sentences","suggestedSeverity":"S1|S2|S3|S4","duplicateOf":"DEF-xxx or null"}',
    images,
    maxTokens: 900,
  });
  logAiUsage(db, 'triage', model, usage);
  const triage: Triage = { ...data, mode: 'ai', model };
  db.run('UPDATE defects SET triage = ?, updated_at = ? WHERE id = ?', JSON.stringify(triage), now(), defectId);
  addEvent(db, defectId, 'triage', `AI triage: ${triage.category} (${Math.round(triage.confidence * 100)}%) — ${triage.rootCause}`, 'ai');
  return triage;
}
