import { test, expect } from '../../fixtures/index.ts';

test.describe('Performance budgets', { tag: ['@US-10', '@perf'] }, () => {
  test('catalog meets its load-time budget', { tag: ['@TC-090', '@P2'] }, async ({ page }, testInfo) => {
    await page.goto('/', { waitUntil: 'load' });
    const nav = await page.evaluate(() => {
      const e = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming;
      return {
        ttfb: e.responseStart - e.requestStart,
        domContentLoaded: e.domContentLoadedEventEnd - e.startTime,
        load: e.loadEventEnd - e.startTime,
        transferKb: Math.round(e.transferSize / 1024),
      };
    });
    await testInfo.attach('navigation-timing.json', { body: JSON.stringify(nav, null, 2), contentType: 'application/json' });
    testInfo.annotations.push({ type: 'metric', description: `TTFB ${nav.ttfb.toFixed(0)} ms, load ${nav.load.toFixed(0)} ms` });
    // Soft assertions report every broken budget in one run instead of stopping at the first.
    expect.soft(nav.ttfb, 'server response time, TTFB (ms)').toBeLessThan(800);
    expect.soft(nav.load, 'page load (ms)').toBeLessThan(1500);
  });
});
