import { expect, type Locator, type Page } from '@playwright/test';
import { toCents } from '../data/shop.ts';

/**
 * Page Object Model.
 * Locators prefer user-facing roles and labels (what a user or screen reader
 * perceives) and fall back to data-testid for values with no accessible role.
 */
export class BasePage {
  readonly cartBadge: Locator;
  readonly toast: Locator;
  readonly flash: Locator;
  readonly greeting: Locator;
  readonly logoutButton: Locator;

  constructor(readonly page: Page) {
    this.cartBadge = page.getByTestId('cart-count');
    this.toast = page.getByTestId('toast');
    this.flash = page.getByTestId('flash');
    this.greeting = page.getByTestId('user-greeting');
    this.logoutButton = page.getByRole('button', { name: 'Log out' });
  }

  async expectCartCount(n: number) {
    await expect(this.cartBadge).toHaveText(String(n));
  }
}

export class LoginPage extends BasePage {
  readonly email = this.page.getByLabel('Email');
  readonly password = this.page.getByLabel('Password');
  readonly submit = this.page.getByRole('button', { name: 'Log in' });
  readonly error = this.page.getByTestId('login-error');

  async goto(next?: string) {
    await this.page.goto(next ? `/login?next=${encodeURIComponent(next)}` : '/login');
  }

  async login(email: string, password: string) {
    await this.email.fill(email);
    await this.password.fill(password);
    await this.submit.click();
  }
}

export class RegisterPage extends BasePage {
  readonly name = this.page.getByLabel('Full name');
  readonly email = this.page.getByLabel('Email');
  readonly password = this.page.getByLabel('Password');
  readonly submit = this.page.getByRole('button', { name: 'Create account' });

  async goto() {
    await this.page.goto('/register');
  }

  fieldError(field: 'name' | 'email' | 'password') {
    return this.page.locator(`#${field}-error`);
  }

  async register(name: string, email: string, password: string) {
    await this.name.fill(name);
    await this.email.fill(email);
    await this.password.fill(password);
    await this.submit.click();
  }
}

export class CatalogPage extends BasePage {
  readonly search = this.page.getByRole('searchbox', { name: 'Search products' });
  readonly category = this.page.getByLabel('Category');
  readonly sort = this.page.getByLabel('Sort by');
  readonly apply = this.page.getByRole('button', { name: 'Apply' });
  readonly cards = this.page.getByTestId('product-card');
  readonly resultCount = this.page.getByTestId('result-count');
  readonly emptyState = this.page.getByTestId('empty-results');

  async goto(query = '') {
    await this.page.goto(`/${query}`);
  }

  card(name: string) {
    return this.cards.filter({ has: this.page.getByRole('heading', { name, exact: true }) });
  }

  addButton(name: string) {
    return this.page.getByRole('button', { name: `Add to cart (${name})` });
  }

  async searchFor(term: string) {
    await this.search.fill(term);
    await this.apply.click();
  }

  async names(): Promise<string[]> {
    return this.cards.getByRole('heading').allInnerTexts();
  }

  async pricesCents(): Promise<number[]> {
    return (await this.cards.getByTestId('price').allInnerTexts()).map(toCents);
  }
}

export class ProductPage extends BasePage {
  readonly heading = this.page.getByRole('heading', { level: 1 });
  readonly qty = this.page.getByLabel('Quantity');
  readonly add = this.page.getByRole('button', { name: 'Add to cart' });
  readonly stock = this.page.getByTestId('stock');

  async goto(id: string) {
    await this.page.goto(`/products/${id}`);
  }
}

export class CartPage extends BasePage {
  readonly lines = this.page.getByTestId('cart-line');
  readonly promoInput = this.page.getByLabel('Promo code');
  readonly applyPromo = this.page.getByRole('button', { name: 'Apply' });
  readonly subtotal = this.page.getByTestId('subtotal');
  readonly discount = this.page.getByTestId('discount');
  readonly shipping = this.page.getByTestId('shipping');
  readonly tax = this.page.getByTestId('tax');
  readonly total = this.page.getByTestId('total');
  readonly emptyState = this.page.getByTestId('cart-empty');
  readonly checkout = this.page.getByRole('link', { name: 'Checkout', exact: true });

  async goto() {
    await this.page.goto('/cart');
  }

  line(name: string) {
    return this.lines.filter({ hasText: name });
  }

  lineTotal(name: string) {
    return this.line(name).getByTestId('line-total');
  }

  qtyInput(name: string) {
    return this.page.getByLabel(`Quantity for ${name}`);
  }

  async setQty(name: string, qty: number) {
    const input = this.qtyInput(name);
    await input.fill(String(qty));
    await input.press('Tab'); // commits the change event
  }

  async remove(name: string) {
    await this.page.getByRole('button', { name: `Remove ${name}` }).click();
  }

  async usePromo(code: string) {
    await this.promoInput.fill(code);
    await this.applyPromo.click();
  }

  async cents(locator: Locator): Promise<number> {
    return toCents(await locator.innerText());
  }
}

export class CheckoutPage extends BasePage {
  readonly fullName = this.page.getByLabel('Full name');
  /**
   * The email field is targeted by its form contract (name attribute) instead of its label on purpose:
   * its accessible name is asserted by the accessibility test TC-082, so a labelling regression produces
   * one focused defect instead of failing every checkout test.
   */
  readonly email = this.page.locator('input[name="email"]');
  readonly address = this.page.getByLabel('Street address');
  readonly city = this.page.getByLabel('City');
  readonly zip = this.page.getByLabel('ZIP code');
  readonly cardNumber = this.page.getByLabel('Card number');
  readonly expiry = this.page.getByLabel('Expiry (MM/YY)');
  readonly cvc = this.page.getByLabel('CVC');
  readonly placeOrder = this.page.getByRole('button', { name: /Place order/ });
  readonly errorSummary = this.page.getByTestId('error-summary');

  async goto() {
    await this.page.goto('/checkout');
  }

  fieldError(field: string) {
    return this.page.locator(`#${field}-error`);
  }

  async fill(data: Partial<Record<'fullName' | 'email' | 'address' | 'city' | 'zip' | 'cardNumber' | 'expiry' | 'cvc', string>>) {
    for (const [key, value] of Object.entries(data)) {
      await (this as unknown as Record<string, Locator>)[key].fill(value ?? '');
    }
  }
}

export class ConfirmationPage extends BasePage {
  readonly heading = this.page.getByRole('heading', { name: 'Thank you for your order!' });
  readonly orderId = this.page.getByTestId('order-id');
  readonly total = this.page.getByTestId('order-total');
}

export class OrdersPage extends BasePage {
  readonly loading = this.page.getByTestId('orders-loading');
  readonly empty = this.page.getByTestId('orders-empty');
  readonly error = this.page.getByTestId('orders-error');
  readonly rows = this.page.getByTestId('order-row');
  readonly retry = this.page.getByRole('button', { name: 'Try again' });

  async goto() {
    await this.page.goto('/orders');
  }
}
