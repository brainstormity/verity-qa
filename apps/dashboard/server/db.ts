import { DatabaseSync } from 'node:sqlite';

/**
 * SQLite persistence via Node's built-in node:sqlite (no native add-on to compile).
 * Schema changes are append-only migrations tracked with PRAGMA user_version.
 */
const MIGRATIONS: string[] = [
  `
  CREATE TABLE stories (
    id TEXT PRIMARY KEY, epic TEXT, title TEXT NOT NULL, priority TEXT, story TEXT,
    acceptance TEXT NOT NULL DEFAULT '[]',
    linear_id TEXT, linear_identifier TEXT, linear_url TEXT
  );
  CREATE TABLE test_cases (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, story_id TEXT, covers TEXT NOT NULL DEFAULT '[]',
    type TEXT, priority TEXT, automation TEXT, preconditions TEXT, steps TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'repo', status TEXT NOT NULL DEFAULT 'active', created_at TEXT,
    linear_id TEXT, linear_identifier TEXT, linear_url TEXT
  );
  CREATE TABLE runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT, suite TEXT, grep TEXT, projects TEXT,
    status TEXT NOT NULL, trigger TEXT, started_at TEXT, finished_at TEXT,
    total INTEGER DEFAULT 0, passed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, flaky INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0, faults TEXT DEFAULT '[]', exit_code INTEGER, error TEXT
  );
  CREATE TABLE results (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    key TEXT, title TEXT, title_path TEXT, file TEXT, line INTEGER, project TEXT,
    test_case_ids TEXT, story_ids TEXT, tags TEXT, outcome TEXT, duration_ms INTEGER, retries INTEGER,
    error_message TEXT, error_stack TEXT, error_location TEXT, steps TEXT, attachments TEXT, annotations TEXT, defect_id INTEGER
  );
  CREATE INDEX results_run ON results(run_id);
  CREATE INDEX results_key ON results(key);
  CREATE TABLE manual_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT, test_case_id TEXT NOT NULL, status TEXT NOT NULL,
    notes TEXT, tester TEXT, created_at TEXT NOT NULL
  );
  CREATE TABLE defects (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, severity TEXT NOT NULL, priority TEXT,
    status TEXT NOT NULL, signature TEXT, test_key TEXT, test_case_id TEXT, story_id TEXT, test_title TEXT, project TEXT,
    environment TEXT, steps TEXT DEFAULT '[]', expected TEXT, actual TEXT, error TEXT, evidence TEXT DEFAULT '[]',
    occurrences INTEGER DEFAULT 1, first_run_id INTEGER, last_run_id INTEGER, last_seen_at TEXT, passing_since_run INTEGER,
    faults TEXT DEFAULT '[]', triage TEXT, source TEXT DEFAULT 'automation',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, fixed_at TEXT, closed_at TEXT, reopen_count INTEGER DEFAULT 0,
    linear_id TEXT, linear_identifier TEXT, linear_url TEXT, linear_state TEXT
  );
  CREATE INDEX defects_sig ON defects(signature);
  CREATE TABLE defect_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, defect_id INTEGER NOT NULL REFERENCES defects(id) ON DELETE CASCADE,
    at TEXT NOT NULL, type TEXT NOT NULL, from_status TEXT, to_status TEXT, note TEXT, actor TEXT
  );
  CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
  CREATE TABLE explorer_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, charter TEXT, mode TEXT, status TEXT, started_at TEXT, finished_at TEXT,
    max_steps INTEGER, steps TEXT DEFAULT '[]', findings TEXT DEFAULT '[]', summary TEXT, error TEXT
  );
  CREATE TABLE ai_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, feature TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER
  );
  `,
];

export type Row = Record<string, unknown>;

export class Db {
  readonly sql: DatabaseSync;

  constructor(file: string) {
    this.sql = new DatabaseSync(file);
    this.sql.exec('PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 3000;');
    this.migrate();
  }

  private migrate() {
    const version = Number((this.sql.prepare('PRAGMA user_version').get() as { user_version: number }).user_version);
    for (let v = version; v < MIGRATIONS.length; v++) {
      this.sql.exec('BEGIN');
      try {
        this.sql.exec(MIGRATIONS[v]);
        this.sql.exec(`PRAGMA user_version = ${v + 1}`);
        this.sql.exec('COMMIT');
      } catch (e) {
        this.sql.exec('ROLLBACK');
        throw e;
      }
    }
  }

  all<T = Row>(query: string, ...params: unknown[]): T[] {
    return this.sql.prepare(query).all(...(params as never[])) as T[];
  }

  get<T = Row>(query: string, ...params: unknown[]): T | undefined {
    return this.sql.prepare(query).get(...(params as never[])) as T | undefined;
  }

  run(query: string, ...params: unknown[]) {
    return this.sql.prepare(query).run(...(params as never[]));
  }

  tx<T>(fn: () => T): T {
    this.sql.exec('BEGIN');
    try {
      const out = fn();
      this.sql.exec('COMMIT');
      return out;
    } catch (e) {
      this.sql.exec('ROLLBACK');
      throw e;
    }
  }

  setting<T>(key: string, fallback: T): T {
    const row = this.get<{ value: string }>('SELECT value FROM settings WHERE key = ?', key);
    return row ? (JSON.parse(row.value) as T) : fallback;
  }

  setSetting(key: string, value: unknown) {
    this.run('INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value', key, JSON.stringify(value));
  }
}

export const json = <T>(v: unknown, fallback: T): T => {
  if (typeof v !== 'string' || !v) return fallback;
  try {
    return JSON.parse(v) as T;
  } catch {
    return fallback;
  }
};

export const now = () => new Date().toISOString();
