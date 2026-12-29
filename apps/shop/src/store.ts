import { randomBytes, scryptSync, timingSafeEqual } from 'node:crypto';

/** All money is held in integer cents to avoid floating-point rounding errors. */
export interface Product {
  id: string;
  name: string;
  category: string;
  priceCents: number;
  stock: number;
  rating: number;
  description: string;
}

export interface User {
  id: string;
  name: string;
  email: string;
  passwordHash: string;
  locked: boolean;
  role: 'customer' | 'admin';
}

export interface CartLine {
  productId: string;
  qty: number;
}

export interface Cart {
  lines: CartLine[];
  promo: string | null;
}

export interface Address {
  fullName: string;
  email: string;
  address: string;
  city: string;
  zip: string;
}

export interface Order {
  id: string;
  userId: string;
  createdAt: string;
  lines: { productId: string; name: string; qty: number; unitCents: number; lineCents: number }[];
  subtotalCents: number;
  discountCents: number;
  shippingCents: number;
  taxCents: number;
  totalCents: number;
  promo: string | null;
  shipTo: Address;
  cardLast4: string;
  status: 'confirmed';
}

const SEED_PRODUCTS: Product[] = [
  { id: 'p01', name: 'Aurora Wireless Headphones', category: 'Audio', priceCents: 12999, stock: 25, rating: 4.6, description: 'Over-ear headphones with active noise cancelling and 40-hour battery life.' },
  { id: 'p02', name: 'Pulse Bluetooth Speaker', category: 'Audio', priceCents: 4999, stock: 40, rating: 4.3, description: 'Portable waterproof speaker with deep bass and a 12-hour battery.' },
  { id: 'p03', name: 'Echo Earbuds', category: 'Audio', priceCents: 7999, stock: 60, rating: 4.1, description: 'True wireless earbuds with a pocket-sized charging case.' },
  { id: 'p04', name: 'Studio Monitor Headphones', category: 'Audio', priceCents: 19999, stock: 8, rating: 4.8, description: 'Flat-response wired headphones for mixing and mastering.' },
  { id: 'p05', name: 'Stride Fitness Band', category: 'Wearables', priceCents: 5999, stock: 35, rating: 4.0, description: 'Tracks steps, heart rate and sleep with a 7-day battery.' },
  { id: 'p06', name: 'Orbit Smartwatch', category: 'Wearables', priceCents: 24999, stock: 15, rating: 4.5, description: 'AMOLED smartwatch with GPS, contactless payments and LTE.' },
  { id: 'p07', name: 'Trail GPS Watch', category: 'Wearables', priceCents: 32999, stock: 5, rating: 4.7, description: 'Rugged outdoor watch with topographic maps and solar charging.' },
  { id: 'p08', name: 'Halo Smart Ring', category: 'Wearables', priceCents: 29999, stock: 0, rating: 4.2, description: 'Titanium ring that tracks recovery and sleep quality.' },
  { id: 'p09', name: 'Lumen Desk Lamp', category: 'Home', priceCents: 3999, stock: 50, rating: 4.4, description: 'Dimmable LED desk lamp with adjustable colour temperature.' },
  { id: 'p10', name: 'Breeze Air Purifier', category: 'Home', priceCents: 14999, stock: 12, rating: 4.3, description: 'HEPA purifier for rooms up to 40 m², whisper-quiet at night.' },
  { id: 'p11', name: 'Nest Thermostat Mini', category: 'Home', priceCents: 8999, stock: 22, rating: 3.9, description: 'Learns your schedule and cuts heating costs automatically.' },
  { id: 'p12', name: 'Glow Smart Bulb (2-pack)', category: 'Home', priceCents: 1999, stock: 120, rating: 4.1, description: 'Colour smart bulbs that work with voice assistants.' },
  { id: 'p13', name: 'Volt USB-C Charger 65W', category: 'Accessories', priceCents: 3499, stock: 80, rating: 4.6, description: 'Compact GaN charger that powers a laptop and a phone at once.' },
  { id: 'p14', name: 'Braided USB-C Cable', category: 'Accessories', priceCents: 1299, stock: 200, rating: 4.5, description: 'Two-metre braided cable rated for 100 W charging.' },
  { id: 'p15', name: 'Shield Laptop Sleeve', category: 'Accessories', priceCents: 2999, stock: 45, rating: 4.2, description: 'Water-resistant padded sleeve for 13-14 inch laptops.' },
  { id: 'p16', name: 'Pocket Power Bank', category: 'Accessories', priceCents: 4499, stock: 30, rating: 4.0, description: '10,000 mAh power bank with fast charging in both directions.' },
];

export function hashPassword(password: string): string {
  const salt = randomBytes(16).toString('hex');
  return `${salt}:${scryptSync(password, salt, 32).toString('hex')}`;
}

export function verifyPassword(password: string, stored: string): boolean {
  const [salt, hash] = stored.split(':');
  const candidate = scryptSync(password, salt, 32);
  return timingSafeEqual(candidate, Buffer.from(hash, 'hex'));
}

/** Fixed demo accounts, documented in the README and used by the test suite. */
export const DEMO_PASSWORD = 'Passw0rd!';
const SEED_USERS: Omit<User, 'passwordHash'>[] = [
  { id: 'u1', name: 'Alex Customer', email: 'customer@shop.test', locked: false, role: 'customer' },
  { id: 'u2', name: 'Lee Locked', email: 'locked@shop.test', locked: true, role: 'customer' },
  { id: 'u3', name: 'Ada Admin', email: 'admin@shop.test', locked: false, role: 'admin' },
];

class Store {
  products = new Map<string, Product>();
  users = new Map<string, User>();
  carts = new Map<string, Cart>();
  orders = new Map<string, Order>();
  private orderSeq = 1000;
  private userSeq = 100;
  private seededHash = hashPassword(DEMO_PASSWORD);

  constructor() {
    this.reset();
  }

  reset(): void {
    this.products = new Map(SEED_PRODUCTS.map((p) => [p.id, { ...p }]));
    this.users = new Map(SEED_USERS.map((u) => [u.id, { ...u, passwordHash: this.seededHash }]));
    this.carts.clear();
    this.orders.clear();
    this.orderSeq = 1000;
  }

  userByEmail(email: string): User | undefined {
    const e = email.trim().toLowerCase();
    return [...this.users.values()].find((u) => u.email === e);
  }

  createUser(name: string, email: string, password: string): User {
    const user: User = {
      id: `u${++this.userSeq}`,
      name: name.trim(),
      email: email.trim().toLowerCase(),
      passwordHash: hashPassword(password),
      locked: false,
      role: 'customer',
    };
    this.users.set(user.id, user);
    return user;
  }

  cart(userId: string): Cart {
    let cart = this.carts.get(userId);
    if (!cart) {
      cart = { lines: [], promo: null };
      this.carts.set(userId, cart);
    }
    return cart;
  }

  nextOrderId(): string {
    return `ORD-${++this.orderSeq}`;
  }

  categories(): string[] {
    return [...new Set([...this.products.values()].map((p) => p.category))].sort();
  }
}

export const store = new Store();
