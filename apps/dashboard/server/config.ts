import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

/** Loads ROOT/.env into process.env without overriding variables that are already set. */
function loadDotEnv() {
  const file = path.join(ROOT, '.env');
  if (!fs.existsSync(file)) return;
  for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
    const m = /^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/.exec(line);
    if (!m || line.trim().startsWith('#')) continue;
    const value = m[2].replace(/^(['"])(.*)\1$/, '$2');
    if (process.env[m[1]] === undefined) process.env[m[1]] = value;
  }
}
loadDotEnv();

const env = (k: string, d = '') => process.env[k] ?? d;

export const config = {
  port: Number(env('DASHBOARD_PORT', '5310')),
  host: env('HOST', '127.0.0.1'),
  publicUrl: env('PUBLIC_URL', `http://${env('HOST', '127.0.0.1')}:${env('DASHBOARD_PORT', '5310')}`),
  baseUrl: env('BASE_URL', 'http://127.0.0.1:5300'),
  dataDir: path.resolve(ROOT, env('DATA_DIR', 'data')),
  qaDir: path.join(ROOT, 'qa'),
  testsDir: path.join(ROOT, 'tests'),
  webDist: path.join(ROOT, 'apps', 'dashboard', 'web', 'dist'),
  keepRuns: Number(env('KEEP_RUNS', '40')),
  linear: {
    apiKey: env('LINEAR_API_KEY'),
    teamKey: env('LINEAR_TEAM_KEY'),
    autoSync: env('LINEAR_AUTO_SYNC', '1') === '1',
  },
};

export const paths = {
  db: path.join(config.dataDir, 'verity.db'),
  runs: path.join(config.dataDir, 'runs'),
  evidence: path.join(config.dataDir, 'evidence'),
  explorer: path.join(config.dataDir, 'explorer'),
  generatedSpecs: path.join(config.testsDir, 'specs', 'generated'),
};

for (const dir of [config.dataDir, paths.runs, paths.evidence, paths.explorer]) fs.mkdirSync(dir, { recursive: true });
