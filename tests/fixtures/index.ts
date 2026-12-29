import { test as base, expect, type Page } from '@playwright/test';
import { ShopApi } from '../api/ShopApi.ts';
import { AuthSchema } from '../api/schemas.ts';
import { newIdentity } from '../data/shop.ts';
import { CartPage, CatalogPage, CheckoutPage, ConfirmationPage, LoginPage, OrdersPage, ProductPage, RegisterPage } from '../pages/index.ts';

export interface Customer {
  name: string;
  email: string;
  password: string;
  token: string;
  /** API client authenticated as this customer. */
  api: ShopApi;
}

interface Fixtures {
  api: ShopApi;
  customer: Customer;
  /** A page already signed in as `customer` (logged in through the form endpoint, no UI clicks). */
  authedPage: Page;
  loginPage: LoginPage;
  registerPage: RegisterPage;
  catalog: CatalogPage;
  productPage: ProductPage;
  cart: CartPage;
  checkout: CheckoutPage;
  confirmation: ConfirmationPage;
  orders: OrdersPage;
}

/**
 * Custom fixtures.
 * Each test gets its own freshly registered customer, so tests are independent,
 * can run in parallel and never depend on another test's leftovers.
 * Page objects bind to `authedPage` when a test asks for it, otherwise to `page`.
 */
export const test = base.extend<Fixtures>({
  api: async ({ request }, use) => {
    await use(new ShopApi(request));
  },

  customer: async ({ api }, use) => {
    const id = newIdentity();
    const res = await api.register(id.name, id.email, id.password);
    expect(res.status(), 'customer registration').toBe(201);
    const { token } = AuthSchema.parse(await res.json());
    await use({ ...id, token, api: api.withToken(token) });
  },

  authedPage: async ({ page, customer }, use) => {
    const res = await page.request.post('/login', { form: { email: customer.email, password: customer.password, next: '/' } });
    expect(res.ok(), 'form login').toBeTruthy();
    await use(page);
  },

  loginPage: async ({ page }, use) => use(new LoginPage(page)),
  registerPage: async ({ page }, use) => use(new RegisterPage(page)),
  catalog: async ({ page }, use) => use(new CatalogPage(page)),
  productPage: async ({ page }, use) => use(new ProductPage(page)),
  cart: async ({ page }, use) => use(new CartPage(page)),
  checkout: async ({ page }, use) => use(new CheckoutPage(page)),
  confirmation: async ({ page }, use) => use(new ConfirmationPage(page)),
  orders: async ({ page }, use) => use(new OrdersPage(page)),
});

export { expect };
