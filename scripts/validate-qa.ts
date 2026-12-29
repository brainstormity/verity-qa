import { config } from '../apps/dashboard/server/config.ts';
import { readQaFiles, validateQa } from '../apps/dashboard/server/qa.ts';

/**
 * Validates qa/requirements.yaml and qa/test-cases.yaml (schema, ids, links, coverage)
 * and checks that every automated test case has a Playwright test tagged with its id.
 * Exit code 1 on errors, so it can gate CI.
 */
import fs from 'node:fs';
import path from 'node:path';

const { stories, cases } = readQaFiles(config.qaDir);
const { errors, warnings } = validateQa(stories, cases);

const specs: string[] = [];
const walk = (dir: string) => {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p);
    else if (e.name.endsWith('.spec.ts')) specs.push(fs.readFileSync(p, 'utf8'));
  }
};
walk(path.join(config.testsDir, 'specs'));
const source = specs.join('\n');
for (const c of cases.filter((x) => x.automation === 'automated')) {
  if (!source.includes(`'@${c.id}'`)) errors.push(`${c.id}: marked automated but no spec is tagged @${c.id}`);
}
const tagged = new Set([...source.matchAll(/'@(TC-\d{3})'/g)].map((m) => m[1]));
for (const id of tagged) if (!cases.some((c) => c.id === id)) warnings.push(`${id}: used as a tag but not defined in qa/test-cases.yaml`);

console.log(`Stories: ${stories.length} · acceptance criteria: ${stories.reduce((s, x) => s + x.acceptance.length, 0)} · test cases: ${cases.length} (${cases.filter((c) => c.automation === 'automated').length} automated)`);
for (const w of warnings) console.warn(`warning: ${w}`);
for (const e of errors) console.error(`error: ${e}`);
console.log(errors.length ? `✗ ${errors.length} error(s)` : '✓ QA model is consistent');
process.exit(errors.length ? 1 : 0);
