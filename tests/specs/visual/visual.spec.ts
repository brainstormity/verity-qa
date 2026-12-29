import { test, expect } from '../../fixtures/index.ts';
import { PRODUCTS } from '../../data/shop.ts';

/**
 * Visual regression. Baselines live in specs/__screenshots__/<platform>/<project>/.
 * Update them deliberately with `npm run test:visual:update` after an approved UI change.
 */
test.describe('Visual consistency', { tag: ['@US-12', '@visual'] }, () => {
  test('catalog visual baseline', { tag: ['@TC-110', '@P3'] }, async ({ catalog, page }) => {
    await catalog.goto();
    await expect(page.locator('form.filters')).toHaveScreenshot('catalog-filters.png');
    await expect(catalog.card(PRODUCTS.headphones.name)).toHaveScreenshot('product-card.png');
  });

  test('login page visual baseline', { tag: ['@TC-111', '@P3'] }, async ({ loginPage, page }) => {
    await loginPage.goto();
    await expect(page.locator('section.narrow')).toHaveScreenshot('login-card.png');
  });

  test('cart layout on a phone', { tag: ['@TC-112', '@mobile-only', '@P3'] }, async ({ authedPage, customer, cart, page }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.headphones.id]: 1, [PRODUCTS.cable.id]: 2 });
    await cart.goto();
    await expect(page.locator('main')).toHaveScreenshot('cart-mobile.png', { mask: [page.getByTestId('user-greeting')] });
  });
});
