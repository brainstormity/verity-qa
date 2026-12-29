import { test, expect } from '../../fixtures/index.ts';
import { DEMO } from '../../data/shop.ts';

test.describe('Security basics', { tag: ['@US-11', '@security'] }, () => {
  test('search input is HTML-escaped', { tag: ['@TC-100', '@P1'] }, async ({ catalog, page }) => {
    const payload = '<img src=x onerror="window.__xss=1">';
    let dialog = false;
    page.on('dialog', (d) => {
      dialog = true;
      void d.dismiss();
    });
    await catalog.goto(`?q=${encodeURIComponent(payload)}`);
    await expect(catalog.emptyState).toContainText(payload);
    expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined();
    await expect(page.locator('main img')).toHaveCount(0);
    expect(dialog).toBe(false);
  });

  for (const path of ['/cart', '/checkout', '/orders']) {
    test(`${path} requires login`, { tag: ['@TC-101', '@P1'] }, async ({ page }) => {
      await page.goto(path);
      await expect(page).toHaveURL(`/login?next=${encodeURIComponent(path)}`);
    });
  }

  test('login does not follow external redirects', { tag: ['@TC-102', '@P2'] }, async ({ loginPage, page }) => {
    await loginPage.goto('//evil.example/phish');
    await loginPage.login(DEMO.customer.email, DEMO.customer.password);
    await expect(page).toHaveURL('/');
  });

  test('security headers are present', { tag: ['@TC-103', '@P3'] }, async ({ request }) => {
    for (const url of ['/', '/api/products']) {
      const res = await request.get(url);
      expect(res.headers()['x-content-type-options'], url).toBe('nosniff');
      expect(res.headers()['x-powered-by'], url).toBeUndefined();
    }
  });
});
