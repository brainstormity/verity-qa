import { test, expect } from '../../fixtures/index.ts';
import { DEMO, newIdentity } from '../../data/shop.ts';

test.describe('Accounts', { tag: '@US-01' }, () => {
  test('log in with valid credentials', { tag: ['@TC-001', '@smoke', '@mobile', '@P1'] }, async ({ loginPage, page }) => {
    await test.step('open the login page', () => loginPage.goto());
    await test.step('submit valid credentials', () => loginPage.login(DEMO.customer.email, DEMO.customer.password));
    await test.step('greeted by name on the catalog', async () => {
      await expect(page).toHaveURL('/');
      await expect(loginPage.greeting).toHaveText(`Hi, ${DEMO.customer.firstName}`);
      await expect(loginPage.flash).toContainText('Welcome back');
    });
  });

  test('login rejects a wrong password', { tag: ['@TC-002', '@P1'] }, async ({ loginPage, page }) => {
    await loginPage.goto();
    await loginPage.login(DEMO.customer.email, 'wrong-password-1');
    await expect(loginPage.error).toHaveText('Invalid email or password.');
    await expect(page).toHaveURL(/\/login/);
    await expect(loginPage.greeting).toBeHidden();
  });

  test('a locked account cannot log in', { tag: ['@TC-003', '@P2'] }, async ({ loginPage }) => {
    await loginPage.goto();
    await loginPage.login(DEMO.locked.email, DEMO.locked.password);
    await expect(loginPage.error).toHaveText('This account is locked. Contact support.');
  });

  test('register a new account', { tag: ['@TC-004', '@P1'] }, async ({ registerPage, page }) => {
    const user = newIdentity('reg');
    await registerPage.goto();
    await registerPage.register(user.name, user.email, user.password);
    await expect(page).toHaveURL('/');
    await expect(registerPage.flash).toHaveText('Your account is ready.');
    await expect(registerPage.greeting).toHaveText('Hi, Test');
  });

  const invalidRegistrations = [
    { why: 'short password', name: 'Sam Short', email: 'ok@example.com', password: 'abc12', field: 'password' as const },
    { why: 'password without a number', name: 'Nina Number', email: 'ok@example.com', password: 'abcdefghij', field: 'password' as const },
    { why: 'malformed email', name: 'Ed Email', email: 'not-an-email', password: 'Secret123', field: 'email' as const },
    { why: 'empty name', name: '', email: 'ok@example.com', password: 'Secret123', field: 'name' as const },
  ];
  for (const row of invalidRegistrations) {
    test(`registration rejects ${row.why}`, { tag: ['@TC-005', '@P2'] }, async ({ registerPage, page }) => {
      await registerPage.goto();
      await registerPage.register(row.name, row.email, row.password);
      await expect(registerPage.fieldError(row.field)).toBeVisible();
      await expect(page.getByLabel(row.field === 'name' ? 'Full name' : row.field === 'email' ? 'Email' : 'Password')).toHaveAttribute(
        'aria-invalid',
        'true',
      );
      await expect(registerPage.greeting).toBeHidden();
    });
  }

  test('logging out ends the session', { tag: ['@TC-006', '@P2'] }, async ({ authedPage, catalog, page }) => {
    await catalog.goto();
    await expect(catalog.greeting).toBeVisible();
    await catalog.logoutButton.click();
    await expect(catalog.flash).toHaveText('You have been logged out.');
    await page.goto('/cart');
    await expect(page).toHaveURL(/\/login\?next=%2Fcart/);
    void authedPage;
  });
});
