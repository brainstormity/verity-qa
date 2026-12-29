import { isOn } from './faults.ts';
import { type Cart, store } from './store.ts';

export const TAX_RATE = 0.08;
export const FREE_SHIPPING_THRESHOLD_CENTS = 5000;
export const SHIPPING_CENTS = 599;
export const MAX_QTY = 10;

export interface Promo {
  code: string;
  kind: 'percent' | 'fixed';
  value: number;
  minSubtotalCents: number;
  expired: boolean;
}

export const PROMOS: Promo[] = [
  { code: 'SAVE10', kind: 'percent', value: 10, minSubtotalCents: 0, expired: false },
  { code: 'WELCOME5', kind: 'fixed', value: 500, minSubtotalCents: 2500, expired: false },
  { code: 'EXPIRED20', kind: 'percent', value: 20, minSubtotalCents: 0, expired: true },
];

export type PromoCheck = { ok: true; promo: Promo } | { ok: false; error: string };

export function checkPromo(code: string, subtotalCents: number): PromoCheck {
  const promo = PROMOS.find((p) => p.code === code.trim().toUpperCase());
  if (!promo) return { ok: false, error: 'This promo code is not valid.' };
  if (promo.expired && !isOn('promo-expired-accepted')) return { ok: false, error: 'This promo code has expired.' };
  if (subtotalCents < promo.minSubtotalCents) {
    return { ok: false, error: `This code needs a subtotal of at least ${money(promo.minSubtotalCents)}.` };
  }
  return { ok: true, promo };
}

export interface Totals {
  lines: { productId: string; name: string; qty: number; unitCents: number; lineCents: number }[];
  itemCount: number;
  subtotalCents: number;
  discountCents: number;
  shippingCents: number;
  taxCents: number;
  totalCents: number;
  promo: string | null;
}

export function lineCents(unitCents: number, qty: number): number {
  // Fault: drops the cents of the unit price before multiplying.
  if (isOn('cart-total-rounding')) return Math.floor(unitCents / 100) * 100 * qty;
  return unitCents * qty;
}

export function computeTotals(cart: Cart): Totals {
  const lines = cart.lines
    .map((l) => {
      const p = store.products.get(l.productId);
      if (!p) return null;
      return { productId: p.id, name: p.name, qty: l.qty, unitCents: p.priceCents, lineCents: lineCents(p.priceCents, l.qty) };
    })
    .filter((l): l is NonNullable<typeof l> => l !== null);

  const subtotalCents = lines.reduce((s, l) => s + l.lineCents, 0);
  let discountCents = 0;
  let promo: string | null = null;
  if (cart.promo) {
    const check = checkPromo(cart.promo, subtotalCents);
    if (check.ok) {
      promo = check.promo.code;
      discountCents =
        check.promo.kind === 'percent' ? Math.round((subtotalCents * check.promo.value) / 100) : Math.min(check.promo.value, subtotalCents);
    }
  }
  const afterDiscount = subtotalCents - discountCents;
  const shippingCents = lines.length === 0 || afterDiscount >= FREE_SHIPPING_THRESHOLD_CENTS ? 0 : SHIPPING_CENTS;
  const taxCents = Math.round(afterDiscount * TAX_RATE);
  return {
    lines,
    itemCount: lines.reduce((s, l) => s + l.qty, 0),
    subtotalCents,
    discountCents,
    shippingCents,
    taxCents,
    totalCents: afterDiscount + shippingCents + taxCents,
    promo,
  };
}

export function money(cents: number): string {
  return `$${(cents / 100).toFixed(2)}`;
}
