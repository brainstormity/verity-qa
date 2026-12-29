import { expect, type APIRequestContext, type APIResponse } from '@playwright/test';
import type { Cart, Order } from './schemas.ts';
import { validCheckout } from '../data/checkout.ts';

/**
 * Typed client for the ShopLite JSON API.
 * Used both by API tests and to arrange state quickly for UI tests
 * (seeding a cart through the API is faster and less flaky than clicking).
 */
export class ShopApi {
  constructor(
    private readonly request: APIRequestContext,
    private token?: string,
  ) {}

  withToken(token: string) {
    return new ShopApi(this.request, token);
  }

  private headers(): Record<string, string> {
    return this.token ? { Authorization: `Bearer ${this.token}` } : {};
  }

  raw(method: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT', url: string, data?: unknown): Promise<APIResponse> {
    return this.request.fetch(url, { method, data, headers: this.headers() });
  }

  private async ok<T>(res: APIResponse): Promise<T> {
    expect(res.ok(), `${res.url()} → ${res.status()} ${await res.text()}`).toBeTruthy();
    return (await res.json()) as T;
  }

  login(email: string, password: string) {
    return this.raw('POST', '/api/auth/login', { email, password });
  }

  register(name: string, email: string, password: string) {
    return this.raw('POST', '/api/users', { name, email, password });
  }

  products(params: Record<string, string> = {}) {
    const qs = new URLSearchParams(params).toString();
    return this.raw('GET', `/api/products${qs ? `?${qs}` : ''}`);
  }

  cart(): Promise<Cart> {
    return this.raw('GET', '/api/cart').then((r) => this.ok<Cart>(r));
  }

  addItem(productId: string, qty = 1) {
    return this.raw('POST', '/api/cart/items', { productId, qty });
  }

  async seedCart(items: Record<string, number>): Promise<Cart> {
    let cart: Cart | undefined;
    for (const [productId, qty] of Object.entries(items)) cart = await this.ok<Cart>(await this.addItem(productId, qty));
    return cart ?? this.cart();
  }

  setQty(productId: string, qty: number) {
    return this.raw('PATCH', `/api/cart/items/${productId}`, { qty });
  }

  applyPromo(code: string) {
    return this.raw('POST', '/api/cart/promo', { code });
  }

  placeOrder(overrides: Record<string, string> = {}) {
    return this.raw('POST', '/api/orders', { ...validCheckout(), ...overrides });
  }

  async placeOrderOk(overrides: Record<string, string> = {}): Promise<Order> {
    return this.ok<Order>(await this.placeOrder(overrides));
  }

  orders() {
    return this.raw('GET', '/api/orders');
  }

  order(id: string) {
    return this.raw('GET', `/api/orders/${id}`);
  }
}
