import AxeBuilder from '@axe-core/playwright';
import type { Page, TestInfo } from '@playwright/test';
import { test, expect } from '../../fixtures/index.ts';
import { PRODUCTS } from '../../data/shop.ts';

/** Runs axe-core with WCAG 2.x A/AA rules, attaches the full report and returns blocking violations. */
async function audit(page: Page, testInfo: TestInfo) {
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
  await testInfo.attach('axe-results.json', { body: JSON.stringify(results.violations, null, 2), contentType: 'application/json' });
  const blocking = results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  return blocking.map((v) => `${v.id} (${v.impact}): ${v.help} — ${v.nodes.length} element(s): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
}

test.describe('Accessibility', { tag: ['@US-09', '@a11y'] }, () => {
  test('catalog has no serious accessibility violations', { tag: ['@TC-080', '@P1'] }, async ({ catalog, page }, testInfo) => {
    await catalog.goto();
    expect(await audit(page, testInfo)).toEqual([]);
  });

  test('cart has no serious accessibility violations', { tag: ['@TC-081', '@P1'] }, async ({ authedPage, customer, cart, page }, testInfo) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.headphones.id]: 1, [PRODUCTS.cable.id]: 2 });
    await cart.goto();
    expect(await audit(page, testInfo)).toEqual([]);
  });

  test('checkout has no serious accessibility violations', { tag: ['@TC-082', '@P1'] }, async ({ authedPage, customer, checkout, page }, testInfo) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.lamp.id]: 1 });
    await checkout.goto();
    expect(await audit(page, testInfo), 'axe violations').toEqual([]);
    await test.step('every form field has an accessible name', async () => {
      for (const name of ['Full name', 'Email', 'Street address', 'City', 'ZIP code', 'Card number', 'Expiry (MM/YY)', 'CVC']) {
        await expect(page.getByRole('textbox', { name, exact: true }), `field "${name}"`).toBeVisible();
      }
    });
  });

  test('skip link moves focus to the main content', { tag: ['@TC-083', '@P3'] }, async ({ catalog, page }) => {
    await catalog.goto();
    await page.keyboard.press('Tab');
    const skip = page.getByRole('link', { name: 'Skip to content' });
    await expect(skip).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/#main$/);
  });
});
