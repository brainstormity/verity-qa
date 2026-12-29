import { test } from '../../fixtures/index.ts';
import { expectAI } from '../../ai/expectAI.ts';
import { PRODUCTS } from '../../data/shop.ts';

test.describe('AI-assisted checks', { tag: ['@ai'] }, () => {
  test.skip(!process.env.ANTHROPIC_API_KEY, 'AI checks need ANTHROPIC_API_KEY');

  test('AI visual check of the cart summary', { tag: ['@TC-120', '@US-04', '@P3'] }, async ({ authedPage, customer, cart, page }, testInfo) => {
    void authedPage;
    await customer.api.seedCart({ [PRODUCTS.headphones.id]: 1 });
    await cart.goto();
    await expectAI(
      page,
      testInfo,
      'The cart contains exactly one line, "Aurora Wireless Headphones" at $129.99, and the order summary shows a tax line ' +
        'and a total that is larger than the subtotal.',
    );
  });
});
