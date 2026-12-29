import { test, expect } from '../../fixtures/index.ts';
import { AuthSchema, CartSchema, contractErrors, OrderSchema, ProductListSchema, ProductSchema } from '../../api/schemas.ts';
import { DEMO, PRODUCTS } from '../../data/shop.ts';

test.describe('Auth API', { tag: ['@US-01', '@api'] }, () => {
  test('auth API returns a token and the right error codes', { tag: ['@TC-007', '@smoke', '@P1'] }, async ({ api }) => {
    const ok = await api.login(DEMO.customer.email, DEMO.customer.password);
    expect(ok.status()).toBe(200);
    expect(contractErrors(AuthSchema, await ok.json())).toEqual([]);

    const wrong = await api.login(DEMO.customer.email, 'nope-nope-1');
    expect(wrong.status()).toBe(401);
    expect(await wrong.json()).toEqual({ error: 'Invalid email or password.' });

    const locked = await api.login(DEMO.locked.email, DEMO.locked.password);
    expect(locked.status()).toBe(423);
  });
});

test.describe('Products API', { tag: ['@US-02', '@api'] }, () => {
  test('products API search, filter and schema', { tag: ['@TC-015', '@P2'] }, async ({ api }) => {
    await test.step('full list matches the schema', async () => {
      const res = await api.products();
      expect(res.status()).toBe(200);
      const body = await res.json();
      expect(contractErrors(ProductListSchema, body)).toEqual([]);
      expect(body.total).toBe(body.items.length);
    });
    await test.step('keyword search', async () => {
      const body = await (await api.products({ q: 'usb-c' })).json();
      expect(body.items.map((p: { id: string }) => p.id).sort()).toEqual(['p13', 'p14']);
    });
    await test.step('category filter and price sort', async () => {
      const body = await (await api.products({ category: 'Home', sort: 'price-asc' })).json();
      expect(body.items.every((p: { category: string }) => p.category === 'Home')).toBe(true);
      const prices = body.items.map((p: { price: number }) => p.price);
      expect(prices).toEqual([...prices].sort((a: number, b: number) => a - b));
    });
    await test.step('single product and 404', async () => {
      const one = await api.raw('GET', `/api/products/${PRODUCTS.headphones.id}`);
      expect(contractErrors(ProductSchema, await one.json())).toEqual([]);
      expect((await api.raw('GET', '/api/products/p999')).status()).toBe(404);
    });
  });
});

test.describe('Cart API', { tag: ['@US-03', '@US-04', '@api'] }, () => {
  test('cart API validates add-to-cart requests', { tag: ['@TC-024', '@P2'] }, async ({ customer }) => {
    const unknown = await customer.api.addItem('p999', 1);
    expect(unknown.status()).toBe(404);
    const outOfStock = await customer.api.addItem(PRODUCTS.ring.id, 1);
    expect(outOfStock.status()).toBe(409);
    const zero = await customer.api.addItem(PRODUCTS.lamp.id, 0);
    expect(zero.status()).toBe(400);
    const good = await customer.api.addItem(PRODUCTS.lamp.id, 2);
    expect(good.status()).toBe(201);
    expect(contractErrors(CartSchema, await good.json())).toEqual([]);
  });

  test('cart API refuses more than 10 of an item', { tag: ['@TC-032', '@P2'] }, async ({ customer }) => {
    await customer.api.seedCart({ [PRODUCTS.cable.id]: 10 });
    const res = await customer.api.addItem(PRODUCTS.cable.id, 1);
    expect(res.status()).toBe(400);
    expect((await customer.api.cart()).items[0].qty).toBe(10);
  });

  // Boundary values for WELCOME5 (minimum subtotal $25.00): $24.99 -> refused, $25.98 -> accepted.
  test('WELCOME5 minimum subtotal', { tag: ['@TC-043', '@US-05', '@P3'] }, async ({ customer }) => {
    await customer.api.seedCart({ [PRODUCTS.cable.id]: 1 }); // $12.99
    const below = await customer.api.applyPromo('WELCOME5');
    expect(below.status()).toBe(400);
    expect((await below.json()).error).toContain('at least $25.00');
    await customer.api.seedCart({ [PRODUCTS.cable.id]: 1 }); // $25.98
    const at = await customer.api.applyPromo('WELCOME5');
    expect(at.status()).toBe(200);
    expect((await at.json()).discount).toBe(5);
  });
});

test.describe('Orders API', { tag: ['@US-08', '@api'] }, () => {
  test('orders API matches its contract', { tag: ['@TC-074', '@critical', '@P1'] }, async ({ customer }) => {
    await customer.api.seedCart({ [PRODUCTS.headphones.id]: 1, [PRODUCTS.cable.id]: 2 });
    const created = await customer.api.placeOrder();
    expect(created.status()).toBe(201);
    const order = await created.json();
    await test.step('POST /api/orders response matches the order schema', () => {
      expect(contractErrors(OrderSchema, order), 'contract violations').toEqual([]);
    });
    await test.step('totals add up', () => {
      const sum = order.items.reduce((s: number, i: { lineTotal: number }) => s + i.lineTotal, 0);
      expect(order.subtotal).toBeCloseTo(sum, 2);
      expect(order.total).toBeCloseTo(order.subtotal - order.discount + order.shipping + order.tax, 2);
    });
    await test.step('GET /api/orders/{id} returns the same order', async () => {
      const fetched = await (await customer.api.order(order.id)).json();
      expect(contractErrors(OrderSchema, fetched)).toEqual([]);
      expect(fetched.id).toBe(order.id);
    });
    await test.step('the cart is empty after ordering', async () => {
      expect((await customer.api.cart()).items).toHaveLength(0);
    });
  });

  test('orders API authorization', { tag: ['@TC-075', '@US-11', '@P1'] }, async ({ api, customer, request }) => {
    expect((await api.orders()).status(), 'no token').toBe(401);
    await customer.api.seedCart({ [PRODUCTS.lamp.id]: 1 });
    const order = await customer.api.placeOrderOk();
    const other = await api.login(DEMO.customer.email, DEMO.customer.password);
    const otherApi = api.withToken((await other.json()).token);
    expect((await otherApi.order(order.id)).status(), "another customer's order").toBe(404);
    expect((await request.get('/api/orders', { headers: { Authorization: 'Bearer forged-token' } })).status()).toBe(401);
  });

  test('empty cart cannot be ordered', { tag: ['@TC-074', '@P2'] }, async ({ customer }) => {
    const res = await customer.api.placeOrder();
    expect(res.status()).toBe(409);
  });
});

test.describe('API performance', { tag: ['@US-10', '@api', '@perf'] }, () => {
  test('products API p95 latency', { tag: ['@TC-091', '@P3'] }, async ({ api }, testInfo) => {
    const samples: number[] = [];
    for (let i = 0; i < 30; i++) {
      const t0 = performance.now();
      const res = await api.products({ q: i % 2 ? 'watch' : '' });
      expect(res.ok()).toBeTruthy();
      samples.push(performance.now() - t0);
    }
    samples.sort((a, b) => a - b);
    const p95 = samples[Math.ceil(samples.length * 0.95) - 1];
    const p50 = samples[Math.floor(samples.length / 2)];
    await testInfo.attach('latency.json', { body: JSON.stringify({ p50, p95, samples }, null, 2), contentType: 'application/json' });
    testInfo.annotations.push({ type: 'metric', description: `p50 ${p50.toFixed(1)} ms, p95 ${p95.toFixed(1)} ms` });
    expect(p95, 'p95 latency (ms)').toBeLessThan(300);
  });
});
