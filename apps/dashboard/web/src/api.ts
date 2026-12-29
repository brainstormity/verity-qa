/** Typed fetch wrapper for the dashboard API. */
export class ApiError extends Error {}

export async function api<T = unknown>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const res = await fetch(path, {
    method: init?.method ?? (init?.body ? 'POST' : 'GET'),
    headers: { 'X-Verity': '1', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) },
    body: init?.body ? JSON.stringify(init.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError((data as { error?: string }).error ?? `Request failed (${res.status})`);
  return data as T;
}

export interface Meta {
  version: string;
  publicUrl: string;
  shop: { url: string; reachable: boolean; testHooks: boolean };
  ai: { enabled: boolean; model: string; usage: { calls: number; input: number; output: number } };
  linear: { configured: boolean; autoSync: boolean; teamKey: string | null; lastError: string | null };
  qa: { errors: string[]; warnings: string[] };
  suites: Record<string, { label: string; description: string; projects?: string[] }>;
  statuses: string[];
  transitions: Record<string, string[]>;
  severities: string[];
  activeRun: { id: number; progress: { done: number; total: number } } | null;
}

export interface Run {
  id: number;
  label: string;
  suite: string;
  grep: string | null;
  projects: string[] | string;
  status: string;
  trigger: string;
  started_at: string;
  finished_at: string | null;
  total: number;
  passed: number;
  failed: number;
  flaky: number;
  skipped: number;
  duration_ms: number;
  faults: string[] | string;
  error: string | null;
}

export interface Result {
  id: number;
  key: string;
  title: string;
  title_path: string[];
  file: string;
  line: number;
  project: string;
  test_case_ids: string[];
  story_ids: string[];
  tags: string[];
  outcome: 'passed' | 'failed' | 'flaky' | 'skipped';
  duration_ms: number;
  retries: number;
  error_message: string | null;
  error_location: string | null;
  steps: string[];
  attachments: { name: string; contentType: string; path: string }[];
  annotations: { type: string; description?: string }[];
  defect_id: number | null;
}

export interface Triage {
  category: string;
  confidence: number;
  summary: string;
  rootCause: string;
  suggestedFix: string;
  mode: 'rules' | 'ai';
  model?: string;
  duplicateOf?: string | null;
  suggestedSeverity?: string;
}

export interface Defect {
  id: number;
  key: string;
  title: string;
  severity: string;
  priority: string;
  status: string;
  test_case_id: string | null;
  story_id: string | null;
  test_title: string | null;
  project: string | null;
  environment: string | null;
  steps: string[];
  expected: string | null;
  actual: string | null;
  error: string | null;
  evidence: { name: string; contentType: string; path: string; runId?: number }[];
  occurrences: number;
  first_run_id: number | null;
  last_run_id: number | null;
  last_seen_at: string | null;
  passing_since_run: number | null;
  triage: Triage | null;
  source: string;
  created_at: string;
  updated_at: string;
  reopen_count: number;
  linear_identifier: string | null;
  linear_url: string | null;
  linear_state: string | null;
  transitions: string[];
  events: { id: number; at: string; type: string; from_status: string | null; to_status: string | null; note: string; actor: string }[];
  results: { id: number; run_id: number; project: string; outcome: string; duration_ms: number }[];
}

export interface CaseLatest {
  status: string;
  runId?: number | null;
  at?: string | null;
  source?: string | null;
}

export interface TestCase {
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
  linear_identifier: string | null;
  linear_url: string | null;
  latest: CaseLatest;
}

export interface StoryRtm {
  id: string;
  epic: string;
  title: string;
  priority: string;
  story: string;
  status: string;
  linear_identifier: string | null;
  linear_url: string | null;
  acceptanceStatus: { id: string; text: string; testCases: string[]; status: string }[];
  testCases: (TestCase & { status: string })[];
  defects: { id: number; severity: string; status: string; title: string }[];
}
