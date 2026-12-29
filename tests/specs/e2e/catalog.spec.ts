import { test, expect } from '../../fixtures/index.ts';
import { PRODUCTS } from '../../data/shop.ts';

test.describe('Catalog search and filters', { tag: '@US-02' }, () => {
  test('search by keyword', { tag: ['@TC-010', '@smoke', '@mobile', '@P1'] }, async ({ catalog }) => {
    await catalog.goto();
    await catalog.searchFor('headphones');
    const names = await catalog.names();
    expect(names.length).toBeGreaterThan(0);
    for (const name of names) expect(name.toLowerCase()).toContain('headphones');
    await expect(catalog.resultCount).toHaveText(`${names.length} products for "headphones"`);
  });

  test('search ignores letter case', { tag: ['@TC-011', '@P2'] }, async ({ catalog }) => {
    await catalog.goto('?q=headphones');
    const lower = await catalog.names();
    await catalog.goto('?q=HEADPHONES');
    const upper = await catalog.names();
    expect(upper, 'uppercase search should return the same products').toEqual(lower);
  });

  test('a search with no matches shows the empty state', { tag: ['@TC-012', '@P3'] }, async ({ catalog, page }) => {
    await catalog.goto();
    await catalog.searchFor('zzqxv-nothing');
    await expect(catalog.emptyState).toContainText('No products match "zzqxv-nothing"');
    await expect(catalog.cards).toHaveCount(0);
    await page.getByRole('link', { name: 'Clear filters' }).click();
    await expect(catalog.cards).toHaveCount(16);
  });

  test('filter by category', { tag: ['@TC-013', '@P2'] }, async ({ catalog }) => {
    await catalog.goto();
    await catalog.category.selectOption('Wearables');
    await catalog.apply.click();
    await expect(catalog.cards).toHaveCount(4);
    for (const cat of await catalog.cards.locator('.cat').allInnerTexts()) expect(cat).toBe('Wearables');
  });

  for (const { option, label, direction } of [
    { option: 'price-asc', label: 'Price: low to high', direction: 1 },
    { option: 'price-desc', label: 'Price: high to low', direction: -1 },
  ]) {
    test(`sort by ${label}`, { tag: ['@TC-014', '@P2'] }, async ({ catalog }) => {
      await catalog.goto();
      await catalog.sort.selectOption(option);
      await catalog.apply.click();
      const prices = await catalog.pricesCents();
      const sorted = [...prices].sort((a, b) => (a - b) * direction);
      expect(prices).toEqual(sorted);
    });
  }
});

test.describe('Add to cart', { tag: '@US-03' }, () => {
  test('add a product from the catalog', { tag: ['@TC-020', '@smoke', '@P1'] }, async ({ authedPage, catalog }) => {
    void authedPage;
    await catalog.goto();
    await catalog.expectCartCount(0);
    await catalog.addButton(PRODUCTS.headphones.name).click();
    await catalog.expectCartCount(1);
    await expect(catalog.toast).toHaveText(`Added ${PRODUCTS.headphones.name} to cart`);
  });

  test('add a chosen quantity from the product page', { tag: ['@TC-021', '@P2'] }, async ({ authedPage, productPage, customer }) => {
    void authedPage;
    await productPage.goto(PRODUCTS.speaker.id);
    await expect(productPage.heading).toHaveText(PRODUCTS.speaker.name);
    await productPage.qty.selectOption('3');
    await productPage.add.click();
    await productPage.expectCartCount(3);
    const cart = await customer.api.cart();
    expect(cart.items).toEqual([expect.objectContaining({ productId: PRODUCTS.speaker.id, qty: 3 })]);
  });

  test('out-of-stock products cannot be added', { tag: ['@TC-022', '@P2'] }, async ({ catalog, productPage }) => {
    await catalog.goto();
    const card = catalog.card(PRODUCTS.ring.name);
    await expect(card.getByRole('button')).toHaveAccessibleName(`Out of stock (${PRODUCTS.ring.name})`);
    await expect(card.getByRole('button')).toBeDisabled();
    await productPage.goto(PRODUCTS.ring.id);
    await expect(productPage.stock).toHaveText('Out of stock');
  });

  test('guests are sent to log in when adding to the cart', { tag: ['@TC-023', '@P2'] }, async ({ catalog, page }) => {
    await catalog.goto();
    await catalog.addButton(PRODUCTS.lamp.name).click();
    await expect(page).toHaveURL(/\/login\?next=%2F/);
  });
});
