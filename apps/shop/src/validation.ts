import { isOn } from './faults.ts';

export type FieldErrors = Record<string, string>;

export function luhnValid(digits: string): boolean {
  let sum = 0;
  let double = false;
  for (let i = digits.length - 1; i >= 0; i--) {
    let d = Number(digits[i]);
    if (double) {
      d *= 2;
      if (d > 9) d -= 9;
    }
    sum += d;
    double = !double;
  }
  return digits.length >= 12 && sum % 10 === 0;
}

/** Test card that always declines, mirroring how real payment sandboxes work. */
export const DECLINE_CARD = '4000000000000002';

export interface CheckoutInput {
  fullName?: string;
  email?: string;
  address?: string;
  city?: string;
  zip?: string;
  cardNumber?: string;
  expiry?: string;
  cvc?: string;
}

export function validateCheckout(input: CheckoutInput, now = new Date()): FieldErrors {
  const errors: FieldErrors = {};
  const v = (k: keyof CheckoutInput) => (input[k] ?? '').toString().trim();

  if (v('fullName').length < 2) errors.fullName = 'Enter your full name.';
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v('email'))) errors.email = 'Enter a valid email address.';
  if (v('address').length < 5) errors.address = 'Enter a street address.';
  if (v('city').length < 2) errors.city = 'Enter a city.';
  const zipRule = isOn('zip-accepts-4-digits') ? /^\d{4,5}$/ : /^\d{5}$/;
  if (!zipRule.test(v('zip'))) errors.zip = 'ZIP code must be 5 digits.';

  const card = v('cardNumber').replace(/[\s-]/g, '');
  if (!/^\d{12,19}$/.test(card) || !luhnValid(card)) errors.cardNumber = 'Enter a valid card number.';

  const m = /^(\d{2})\s*\/\s*(\d{2})$/.exec(v('expiry'));
  if (!m) errors.expiry = 'Use the format MM/YY.';
  else {
    const month = Number(m[1]);
    const year = 2000 + Number(m[2]);
    const endOfMonth = new Date(year, month, 1);
    if (month < 1 || month > 12) errors.expiry = 'Use the format MM/YY.';
    else if (endOfMonth <= now) errors.expiry = 'This card has expired.';
  }
  if (!/^\d{3,4}$/.test(v('cvc'))) errors.cvc = 'CVC must be 3 or 4 digits.';
  return errors;
}

export function validateRegistration(name: string, email: string, password: string): FieldErrors {
  const errors: FieldErrors = {};
  if (name.trim().length < 2) errors.name = 'Enter your name.';
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim())) errors.email = 'Enter a valid email address.';
  if (password.length < 8 || !/\d/.test(password)) errors.password = 'Password needs at least 8 characters and one number.';
  return errors;
}
