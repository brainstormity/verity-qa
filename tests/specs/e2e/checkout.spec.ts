import { test, expect } from '../../fixtures/index.ts';
import { CARDS, INVALID_CARDS, INVALID_ZIPS, validCheckout } from '../../data/checkout.ts';
import { PRODUCTS } from '../../data/shop.ts';

test.describe('Checkout', { tag: '@US-06' }, () => {
  test('complete a purchase end to end', { tag: ['@TC-050', '@US-07', '@smoke', '@critical', '@mobile', '@P1'] }, async ({
    authedPage,
    catalog,
    cart,
    checkout,
    confirmation,
    page,
  }) => {
    void authedPage;
    await test.step('add two products from the catalog', async () => {
      await catalog.goto();
      await catalog.addButton(PRODUCTS.headphones.name).click();
      await catalog.expectCartCount(1);
      await catalog.addButton(PRODUCTS.cable.name).click();
      await catalog.expectCartCount(2);
    });
    let cartTotal = '';
    await test.step('review the cart and continue to checkout', async () => {
      await cart.goto();
      await expect(cart.lines).toHaveCount(2);
      cartTotal = await cart.total.innerText();
      await cart.checkout.click();
      await expect(page).toHaveURL('/checkout');
      await expect(checkout.placeOrder).toContainText(cartTotal);
    });
    await test.step('enter shipping and card details and place the order', async () => {
      await checkout.fill(validCheckout());
      await checkout.placeOrder.click();
    });
    await test.step('confirmation shows the order number and the charged total', async () => {
      await expect(confirmation.heading).toBeVisible();
      await expect(confirmation.orderId).toHaveText(/^ORD-\d+$/);
      await expect(confirmation.total).toHaveText(cartTotal);
      await confirmation.expectCartCount(0);
    });
  });

  test.describe('validation', () => {
    test.beforeEach(async ({ authedPage, customer, checkout }) => {
      void authedPage;
      await customer.api.seedCart({ [PRODUCTS.lamp.id]: 1 });
      await checkout.goto();
    });

    test('empty checkout shows an error summary', { tag: ['@TC-051', '@P1'] }, async ({ checkout }) => {
      await checkout.fill({ fullName: '', email: '' });
      await checkout.placeOrder.click();
      await expect(checkout.errorSummary).toContainText('Please fix 8 problems');
      for (const field of ['fullName', 'email', 'address', 'city', 'zip', 'cardNumber', 'expiry', 'cvc']) {
        await expect(checkout.fieldError(field), `inline error for ${field}`).toBeVisible();
      }
    });

    for (const { zip, why } of INVALID_ZIPS) {
      test(`ZIP rejected when ${why}`, { tag: ['@TC-052', '@P2'] }, async ({ checkout }) => {
        await checkout.fill({ ...validCheckout(), zip });
        await checkout.placeOrder.click();
        await expect(checkout.fieldError('zip')).toHaveText('ZIP code must be 5 digits.');
        await expect(checkout.zip).toHaveAttribute('aria-invalid', 'true');
      });
    }

    for (const row of INVALID_CARDS) {
      test(`payment rejected when ${row.why}`, { tag: ['@TC-053', '@P2'] }, async ({ checkout }) => {
        await checkout.fill({ ...validCheckout(), [row.field]: row.value });
        await checkout.placeOrder.click();
        await expect(checkout.fieldError(row.field)).toHaveText(row.message);
      });
    }
  });
});

test.describe('Payment', { tag: '@US-07' }, () => {
  test('a declined card keeps the cart', { tag: ['@TC-060', '@P1'] }, async ({ authedPage, customer, checkout }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.earbuds.id]: 2 });
    await checkout.goto();
    await checkout.fill({ ...validCheckout(), cardNumber: CARDS.declined });
    await checkout.placeOrder.click();
    await expect(checkout.errorSummary).toContainText('Your card was declined.');
    const cart = await customer.api.cart();
    expect(cart.items).toEqual([expect.objectContaining({ productId: PRODUCTS.earbuds.id, qty: 2 })]);
  });

  test('charged total equals the cart total', { tag: ['@TC-061', '@P1'] }, async ({ authedPage, customer, checkout, confirmation }) => {
    void authedPage;
    const seeded = await customer.api.seedCart({ [PRODUCTS.speaker.id]: 1, [PRODUCTS.bulbs.id]: 2 });
    await checkout.goto();
    await checkout.fill(validCheckout());
    await checkout.placeOrder.click();
    await expect(confirmation.total).toHaveText(`$${seeded.total.toFixed(2)}`);
  });
});

test.describe('Order history', { tag: '@US-08' }, () => {
  test('a placed order appears in the order history', { tag: ['@TC-070', '@P2'] }, async ({ authedPage, customer, orders }) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.lamp.id]: 1 });
    const order = await customer.api.placeOrderOk();
    await orders.goto();
    await expect(orders.rows).toHaveCount(1);
    await expect(orders.rows.first()).toContainText(order.id);
    await expect(orders.rows.first().getByTestId('order-row-total')).toHaveText(`$${order.total.toFixed(2)}`);
  });

  test('order history empty state', { tag: ['@TC-071', '@P3'] }, async ({ authedPage, orders }) => {
    void authedPage;
    await orders.goto();
    await expect(orders.empty).toContainText('You have no orders yet.');
  });

  test('order history recovers from an API error', { tag: ['@TC-072', '@P2'] }, async ({ authedPage, orders, page }) => {
    void authedPage;
    let calls = 0;
    await page.route('**/api/orders', async (route) => {
      calls++;
      if (calls === 1) return route.fulfill({ status: 500, json: { error: 'boom' } });
      return route.continue();
    });
    await orders.goto();
    await expect(orders.error).toContainText('couldn’t load your orders');
    await orders.retry.click();
    await expect(orders.empty).toBeVisible();
    expect(calls).toBe(2);
  });

  test('order history shows a loading state', { tag: ['@TC-073', '@P3'] }, async ({ authedPage, orders, page }) => {
    void authedPage;
    await page.route('**/api/orders', async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue();
    });
    await orders.goto();
    await expect(orders.loading).toBeVisible();
    await expect(orders.empty).toBeVisible({ timeout: 5000 });
    await expect(orders.loading).toBeHidden();
  });
});
