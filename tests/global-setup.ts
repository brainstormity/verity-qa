import { request, type FullConfig } from '@playwright/test';

/**
 * Runs once before the suite:
 *  1. Fails fast with a clear message if the application under test is down.
 *  2. Resets the test data so every run starts from the same known state.
 */
export default async function globalSetup(config: FullConfig) {
  const baseURL = config.projects[0]?.use.baseURL ?? process.env.BASE_URL ?? 'http://127.0.0.1:5300';
  const ctx = await request.newContext({ baseURL });
  try {
    const health = await ctx.get('/api/health', { timeout: 10_000 }).catch(() => null);
    if (!health?.ok()) {
      throw new Error(`Application under test is not reachable at ${baseURL}. Start it with "npm run shop".`);
    }
    const reset = await ctx.post('/__test/reset');
    if (reset.status() === 404) console.warn('[setup] Test hooks are off; running against existing data.');
  } finally {
    await ctx.dispose();
  }
}
