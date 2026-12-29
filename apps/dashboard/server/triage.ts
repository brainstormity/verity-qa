/**
 * Failure triage without AI: deterministic rules that classify a failure as a
 * likely product bug, test issue, environment problem or flaky test.
 * The AI triage (ai.ts) refines this with the screenshot, code and requirement.
 */
export type TriageCategory = 'product-bug' | 'test-issue' | 'environment' | 'flaky';

export interface Triage {
  category: TriageCategory;
  confidence: number;
  summary: string;
  rootCause: string;
  suggestedFix: string;
  mode: 'rules' | 'ai';
  model?: string;
  duplicateOf?: string | null;
  suggestedSeverity?: string;
}

export function heuristicTriage(input: { message: string; retries: number; outcome: string; title: string }): Triage {
  const m = input.message.replace(/\x1b\[[0-9;]*m/g, '');
  const rule = (category: TriageCategory, confidence: number, rootCause: string, suggestedFix: string): Triage => ({
    category,
    confidence,
    summary: `${input.title}: ${rootCause}`,
    rootCause,
    suggestedFix,
    mode: 'rules',
  });

  if (input.outcome === 'flaky') {
    return rule('flaky', 0.8, 'The test failed and then passed on retry, which points to timing or shared state.', 'Look for races (async UI updates, animations, shared data) and replace fixed waits with web-first assertions.');
  }
  if (/ECONNREFUSED|ERR_CONNECTION|net::ERR|getaddrinfo|socket hang up|503 Service Unavailable/i.test(m)) {
    return rule('environment', 0.85, 'The application or a dependency was unreachable during the test.', 'Check that the application under test is running and healthy, then re-run.');
  }
  if (/axe|accessib|violations/i.test(m) || /\(serious\)|\(critical\)/.test(m)) {
    return rule('product-bug', 0.85, 'An accessibility rule is violated on the page.', 'Fix the markup reported by axe-core (labels, names, contrast) and re-run the audit.');
  }
  if (/contract violations|schema|invalid_type|Required/i.test(m)) {
    return rule('product-bug', 0.85, 'The API response no longer matches its published contract.', 'Restore the missing or mistyped fields, or version the API if the change is intentional.');
  }
  if (/toHaveScreenshot|Screenshot comparison failed|pixels .* different/i.test(m)) {
    return rule('product-bug', 0.55, 'The page looks different from its approved visual baseline.', 'Review the diff image: fix the regression, or update the baseline if the change was intended.');
  }
  if (/strict mode violation/i.test(m)) {
    return rule('test-issue', 0.75, 'The locator matched more than one element.', 'Make the locator more specific (role + name, or scope it to a container).');
  }
  if (/Timeout|timed out|exceeded/i.test(m) && /waiting for (locator|getBy)/i.test(m) && !/Expected/.test(m)) {
    return rule(
      input.retries > 0 ? 'flaky' : 'test-issue',
      0.55,
      'An element the test needed never appeared, so either the UI changed or it loaded too slowly.',
      'Open the trace: if the element was renamed, update the page object; if it appeared late, investigate performance.',
    );
  }
  if (/budget|ttfb|load \(ms\)|latency/i.test(m)) {
    return rule('product-bug', 0.7, 'A performance budget was exceeded.', 'Profile the slow endpoint or page and compare with the previous release.');
  }
  if (/Expected|toEqual|toBe|toHaveText|toContainText|toHaveValue|toHaveCount/i.test(m)) {
    return rule('product-bug', 0.75, 'The application returned a different value than the requirement specifies.', 'Compare expected and received values with the acceptance criterion and fix the calculation or behaviour.');
  }
  return rule('test-issue', 0.4, 'The failure does not match a known pattern.', 'Inspect the trace and error context to decide whether the product or the test is at fault.');
}
