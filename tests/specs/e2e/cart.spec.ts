import { test, expect } from '../../fixtures/index.ts';
import { fmt, PRODUCTS } from '../../data/shop.ts';

const TAX = 0.08;

test.describe('Cart', { tag: '@US-04' }, () => {
  test('line totals and subtotal are correct to the cent', { tag: ['@TC-030', '@critical', '@P1'] }, async ({ authedPage, customer, cart }) => {
    void authedPage;
    await test.step('seed 2 x headphones and 3 x cable through the API', () =>
      customer.api.seedCart({ [PRODUCTS.headphones.id]: 2, [PRODUCTS.cable.id]: 3 }),
    );
    await cart.goto();
    await test.step('each line total is unit price x quantity', async () => {
      await expect(cart.lineTotal(PRODUCTS.headphones.name)).toHaveText(fmt(PRODUCTS.headphones.cents * 2));
      await expect(cart.lineTotal(PRODUCTS.cable.name)).toHaveText(fmt(PRODUCTS.cable.cents * 3));
    });
    await test.step('subtotal is the sum of line totals', async () => {
      await expect(cart.subtotal).toHaveText(fmt(PRODUCTS.headphones.cents * 2 + PRODUCTS.cable.cents * 3));
    });
  });

  test('changing a quantity recalculates totals', { tag: ['@TC-031', '@P1'] }, async ({ authedPage, customer, cart, page }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.lamp.id]: 1 });
    await cart.goto();
    let reloaded = false;
    page.on('framenavigated', () => (reloaded = true));
    await cart.setQty(PRODUCTS.lamp.name, 4);
    const sub = PRODUCTS.lamp.cents * 4;
    await expect(cart.lineTotal(PRODUCTS.lamp.name)).toHaveText(fmt(sub));
    await expect(cart.subtotal).toHaveText(fmt(sub));
    await expect(cart.total).toHaveText(fmt(sub + Math.round(sub * TAX)));
    await cart.expectCartCount(4);
    expect(reloaded, 'totals should update without a page reload').toBe(false);
  });

  test('quantity is limited to 10 per line', { tag: ['@TC-032', '@P2'] }, async ({ authedPage, customer, cart }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.cable.id]: 2 });
    await cart.goto();
    await cart.setQty(PRODUCTS.cable.name, 11);
    await expect(cart.toast).toHaveText('You can buy at most 10 of each item.');
    await expect(cart.qtyInput(PRODUCTS.cable.name)).toHaveValue('2');
    const res = await customer.api.setQty(PRODUCTS.cable.id, 11);
    expect(res.status()).toBe(400);
  });

  test('removing the last item shows the empty cart', { tag: ['@TC-033', '@P3'] }, async ({ authedPage, customer, cart }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.bulbs.id]: 1 });
    await cart.goto();
    await cart.remove(PRODUCTS.bulbs.name);
    await expect(cart.emptyState).toContainText('Your cart is empty.');
    await cart.expectCartCount(0);
  });

  // Boundary value analysis around the $50.00 free-shipping threshold.
  // The rule applies to the subtotal after discounts, so a promo can push a cart back under the threshold.
  for (const { label, items, promo, shipping } of [
    { label: '$49.99, one cent below', items: { [PRODUCTS.speaker.id]: 1 }, promo: null, shipping: '$5.99' },
    { label: '$51.96, above', items: { [PRODUCTS.cable.id]: 4 }, promo: null, shipping: 'Free' },
    { label: '$52.98 with SAVE10 ($47.68 after discount)', items: { [PRODUCTS.lamp.id]: 1, [PRODUCTS.cable.id]: 1 }, promo: 'SAVE10', shipping: '$5.99' },
  ]) {
    test(`shipping for a subtotal of ${label}`, { tag: ['@TC-034', '@P2'] }, async ({ authedPage, customer, cart }) => {
      void authedPage;
      await customer.api.seedCart(items);
      if (promo) expect((await customer.api.applyPromo(promo)).ok()).toBeTruthy();
      await cart.goto();
      await expect(cart.shipping).toHaveText(shipping);
    });
  }

  test('tax is 8% of the discounted subtotal', { tag: ['@TC-035', '@P2'] }, async ({ authedPage, customer, cart }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.headphones.id]: 1 });
    await cart.goto();
    await cart.usePromo('SAVE10');
    const subtotal = await cart.cents(cart.subtotal);
    const discount = await cart.cents(cart.discount);
    expect(await cart.cents(cart.tax)).toBe(Math.round((subtotal - discount) * TAX));
  });
});

test.describe('Promo codes', { tag: '@US-05' }, () => {
  test.beforeEach(async ({ authedPage, customer }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.earbuds.id]: 1 });
  });

  test('SAVE10 takes 10% off', { tag: ['@TC-040', '@P2'] }, async ({ cart }) => {
    await cart.goto();
    await cart.usePromo('save10');
    await expect(cart.flash).toHaveText('Promo code SAVE10 applied.');
    await expect(cart.discount).toHaveText(`−${fmt(Math.round(PRODUCTS.earbuds.cents * 0.1))}`);
  });

  test('unknown promo codes are refused', { tag: ['@TC-041', '@P3'] }, async ({ cart }) => {
    await cart.goto();
    await cart.usePromo('NOPE123');
    await expect(cart.flash).toHaveText('This promo code is not valid.');
    await expect(cart.discount).toHaveCount(0);
  });

  test('expired promo codes are refused', { tag: ['@TC-042', '@P1'] }, async ({ cart }) => {
    await cart.goto();
    await cart.usePromo('EXPIRED20');
    await expect(cart.flash).toHaveText('This promo code has expired.');
    await expect(cart.discount).toHaveCount(0);
  });
});
