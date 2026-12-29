import assert from 'node:assert/strict';
import { beforeEach, describe, it } from 'node:test';
import { initFaults, setFault } from './faults.ts';
import { checkPromo, computeTotals } from './pricing.ts';
import { store } from './store.ts';
import { luhnValid, validateCheckout } from './validation.ts';

describe('pricing (integer cents)', () => {
  beforeEach(() => {
    initFaults('');
    store.reset();
  });

  it('computes line totals, tax and shipping to the cent', () => {
    const t = computeTotals({ lines: [{ productId: 'p01', qty: 2 }, { productId: 'p14', qty: 3 }], promo: null });
    assert.equal(t.subtotalCents, 25998 + 3897);
    assert.equal(t.taxCents, Math.round(29895 * 0.08));
    assert.equal(t.shippingCents, 0);
  });

  it('charges shipping below $50 after discounts', () => {
    const t = computeTotals({ lines: [{ productId: 'p09', qty: 1 }, { productId: 'p14', qty: 1 }], promo: 'SAVE10' });
    assert.equal(t.discountCents, 530);
    assert.equal(t.shippingCents, 599);
  });

  it('validates promo codes and their limits', () => {
    assert.equal(checkPromo('EXPIRED20', 10000).ok, false);
    assert.equal(checkPromo('WELCOME5', 2499).ok, false);
    assert.equal(checkPromo('welcome5', 2500).ok, true);
  });

  it('fault injection changes behaviour only while switched on', () => {
    setFault('cart-total-rounding', true);
    assert.equal(computeTotals({ lines: [{ productId: 'p01', qty: 1 }], promo: null }).subtotalCents, 12900);
    setFault('cart-total-rounding', false);
    assert.equal(computeTotals({ lines: [{ productId: 'p01', qty: 1 }], promo: null }).subtotalCents, 12999);
  });
});

describe('checkout validation', () => {
  const valid = { fullName: 'A B', email: 'a@b.co', address: '1 Main St', city: 'Austin', zip: '78701', cardNumber: '4242 4242 4242 4242', expiry: '12/40', cvc: '123' };
  const now = new Date('2026-06-15');

  it('accepts a valid form', () => assert.deepEqual(validateCheckout(valid, now), {}));

  it('implements the Luhn check', () => {
    assert.ok(luhnValid('4242424242424242'));
    assert.ok(!luhnValid('4242424242424241'));
  });

  it('rejects bad ZIP codes, expired cards and malformed expiry', () => {
    assert.ok(validateCheckout({ ...valid, zip: '1234' }, now).zip);
    assert.ok(validateCheckout({ ...valid, expiry: '05/26' }, now).expiry);
    assert.equal(validateCheckout({ ...valid, expiry: '06/26' }, now).expiry, undefined, 'a card is valid through the end of its expiry month');
    assert.ok(validateCheckout({ ...valid, expiry: '13/30' }, now).expiry);
  });
});
