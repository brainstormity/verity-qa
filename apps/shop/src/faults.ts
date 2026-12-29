/**
 * Fault injection registry.
 *
 * Each fault is a deliberate, switchable product defect. They exist so the test
 * suite can be proven effective: switch a fault on and the suite must catch it
 * (a red result and a logged defect); switch it off ("the fix ships") and the
 * re-test must pass, which verifies and closes the defect.
 */
export interface Fault {
  id: string;
  area: string;
  title: string;
  description: string;
  /** Requirement the fault breaks, used for traceability in docs and the dashboard. */
  breaks: string;
  /** Test cases expected to fail while the fault is on (the fault-detection matrix). */
  detectedBy: string[];
}

export const FAULTS: Fault[] = [
  {
    id: 'cart-total-rounding',
    area: 'Cart',
    title: 'Line totals drop the cents',
    description: 'Line totals use the whole-dollar part of the unit price, so $19.99 x 2 shows $38.00.',
    breaks: 'US-04',
    detectedBy: ['TC-030', 'TC-031', 'TC-034', 'TC-040', 'TC-120'],
  },
  {
    id: 'search-case-sensitive',
    area: 'Catalog',
    title: 'Search is case-sensitive',
    description: 'Searching "HEADPHONES" finds nothing although "Headphones" exists.',
    breaks: 'US-02',
    detectedBy: ['TC-011'],
  },
  {
    id: 'promo-expired-accepted',
    area: 'Cart',
    title: 'Expired promo codes are accepted',
    description: 'EXPIRED20 applies a 20% discount instead of being rejected.',
    breaks: 'US-05',
    detectedBy: ['TC-042'],
  },
  {
    id: 'zip-accepts-4-digits',
    area: 'Checkout',
    title: 'ZIP validation accepts 4 digits',
    description: 'A 4-digit ZIP passes validation; orders ship to incomplete addresses.',
    breaks: 'US-06',
    detectedBy: ['TC-052'],
  },
  {
    id: 'email-label-missing',
    area: 'Accessibility',
    title: 'Checkout email field has no label',
    description: 'The email input loses its <label>, so screen readers announce an unnamed field.',
    breaks: 'US-09',
    detectedBy: ['TC-082'],
  },
  {
    id: 'slow-catalog',
    area: 'Performance',
    title: 'Catalog responds slowly',
    description: 'The catalog page waits 2.5 s before responding, breaking the load-time budget.',
    breaks: 'US-10',
    detectedBy: ['TC-090'],
  },
  {
    id: 'flaky-cart-badge',
    area: 'Catalog',
    title: 'Cart badge sometimes updates late',
    description: 'About one time in three the cart badge updates 6 s after "Add to cart" (a race condition).',
    breaks: 'US-03',
    detectedBy: ['TC-020', 'TC-021', 'TC-050'],
  },
  {
    id: 'orders-api-missing-total',
    area: 'API',
    title: 'Order API omits the total',
    description: 'POST /api/orders returns an order without the "total" field, breaking the API contract.',
    breaks: 'US-08',
    detectedBy: ['TC-074', 'TC-070'],
  },
  {
    id: 'qty-limit-bypass',
    area: 'Cart',
    title: 'Quantity limit not enforced',
    description: 'The cart accepts quantities above the maximum of 10 per line.',
    breaks: 'US-04',
    detectedBy: ['TC-032'],
  },
];

const active = new Set<string>();

export function initFaults(spec: string | undefined): void {
  active.clear();
  for (const id of (spec ?? '').split(',').map((s) => s.trim()).filter(Boolean)) {
    if (FAULTS.some((f) => f.id === id)) active.add(id);
  }
}

export function isOn(id: string): boolean {
  return active.has(id);
}

export function setFault(id: string, on: boolean): boolean {
  if (!FAULTS.some((f) => f.id === id)) return false;
  if (on) active.add(id);
  else active.delete(id);
  return true;
}

export function listFaults() {
  return FAULTS.map((f) => ({ ...f, enabled: active.has(f.id) }));
}
