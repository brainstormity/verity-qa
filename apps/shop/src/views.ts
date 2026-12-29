import { isOn } from './faults.ts';
import { MAX_QTY, money, type Totals } from './pricing.ts';
import type { Order, Product, User } from './store.ts';

export function esc(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

interface LayoutOpts {
  title: string;
  user?: User | null;
  cartCount?: number;
  flash?: { kind: 'success' | 'error'; text: string } | null;
  body: string;
}

export function layout({ title, user, cartCount = 0, flash, body }: LayoutOpts): string {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)} · ShopLite</title>
<link rel="stylesheet" href="/static/styles.css">
<script src="/static/app.js" defer></script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top">
  <a class="brand" href="/">ShopLite</a>
  <nav aria-label="Main">
    <a href="/">Catalog</a>
    <a href="/orders">Orders</a>
    <a href="/cart" class="cart-link">Cart <span class="badge" data-testid="cart-count" aria-label="${cartCount} items in cart">${cartCount}</span></a>
    ${
      user
        ? `<span class="hello" data-testid="user-greeting">Hi, ${esc(user.name.split(' ')[0])}</span>
           <form method="post" action="/logout" class="inline"><button type="submit" class="link">Log out</button></form>`
        : `<a href="/login">Log in</a>`
    }
  </nav>
</header>
<main id="main">
${flash ? `<div class="flash ${flash.kind}" role="${flash.kind === 'error' ? 'alert' : 'status'}" data-testid="flash">${esc(flash.text)}</div>` : ''}
${body}
</main>
<div id="toast" class="toast" role="status" aria-live="polite" data-testid="toast"></div>
<footer class="foot">ShopLite · sample store used as the application under test · prices in USD</footer>
</body>
</html>`;
}

const SORTS: [string, string][] = [
  ['featured', 'Featured'],
  ['price-asc', 'Price: low to high'],
  ['price-desc', 'Price: high to low'],
  ['name-asc', 'Name: A to Z'],
  ['rating', 'Top rated'],
];

export function catalogPage(products: Product[], q: string, category: string, sort: string, categories: string[]): string {
  const cards = products
    .map(
      (p) => `<li><article class="card" data-testid="product-card" data-product-id="${p.id}">
  <h2><a href="/products/${p.id}">${esc(p.name)}</a></h2>
  <p class="cat">${esc(p.category)}</p>
  <p class="rating" aria-label="Rated ${p.rating} out of 5">★ ${p.rating.toFixed(1)}</p>
  <p class="price" data-testid="price">${money(p.priceCents)}</p>
  ${
    p.stock > 0
      ? `<button type="button" class="btn" data-add="${p.id}">Add to cart<span class="sr-only"> (${esc(p.name)})</span></button>`
      : `<button type="button" class="btn" disabled>Out of stock<span class="sr-only"> (${esc(p.name)})</span></button>`
  }
</article></li>`,
    )
    .join('\n');
  return `<h1>Catalog</h1>
<form role="search" method="get" action="/" class="filters" aria-label="Filter products">
  <div class="field"><label for="q">Search products</label><input id="q" name="q" type="search" value="${esc(q)}" maxlength="80"></div>
  <div class="field"><label for="category">Category</label><select id="category" name="category">
    <option value="">All categories</option>
    ${categories.map((c) => `<option value="${esc(c)}"${c === category ? ' selected' : ''}>${esc(c)}</option>`).join('')}
  </select></div>
  <div class="field"><label for="sort">Sort by</label><select id="sort" name="sort">
    ${SORTS.map(([v, l]) => `<option value="${v}"${v === sort ? ' selected' : ''}>${l}</option>`).join('')}
  </select></div>
  <button type="submit" class="btn">Apply</button>
</form>
<p class="muted" data-testid="result-count">${products.length} ${products.length === 1 ? 'product' : 'products'}${q ? ` for "${esc(q)}"` : ''}</p>
${
  products.length
    ? `<ul class="grid" aria-label="Products">${cards}</ul>`
    : `<div class="empty" role="status" data-testid="empty-results"><p>No products match "${esc(q)}".</p><a href="/">Clear filters</a></div>`
}`;
}

export function productPage(p: Product): string {
  const stockText = p.stock === 0 ? 'Out of stock' : p.stock <= 5 ? `Only ${p.stock} left` : 'In stock';
  const maxQty = Math.min(MAX_QTY, p.stock);
  return `<nav aria-label="Breadcrumb" class="crumbs"><a href="/">Catalog</a> › <a href="/?category=${encodeURIComponent(p.category)}">${esc(p.category)}</a></nav>
<article class="product" data-product-id="${p.id}">
  <h1>${esc(p.name)}</h1>
  <p class="price big" data-testid="price">${money(p.priceCents)}</p>
  <p class="stock" data-testid="stock">${stockText}</p>
  <p>${esc(p.description)}</p>
  ${
    p.stock > 0
      ? `<div class="buy">
    <label for="qty">Quantity</label>
    <select id="qty">${Array.from({ length: maxQty }, (_, i) => `<option>${i + 1}</option>`).join('')}</select>
    <button type="button" class="btn" data-add="${p.id}" data-qty-from="#qty">Add to cart</button>
  </div>`
      : `<button type="button" class="btn" disabled>Out of stock</button>`
  }
</article>`;
}

export function loginPage(error: string | null, email: string, next: string): string {
  return `<section class="narrow">
<h1>Log in</h1>
${error ? `<div class="flash error" role="alert" data-testid="login-error">${esc(error)}</div>` : ''}
<form method="post" action="/login" novalidate>
  <input type="hidden" name="next" value="${esc(next)}">
  <div class="field"><label for="email">Email</label><input id="email" name="email" type="email" autocomplete="username" value="${esc(email)}" required></div>
  <div class="field"><label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required></div>
  <button type="submit" class="btn wide">Log in</button>
</form>
<p class="muted">New here? <a href="/register">Create an account</a></p>
</section>`;
}

export function registerPage(errors: Record<string, string>, values: Record<string, string>): string {
  const f = (id: string, label: string, type: string, auto: string) => `<div class="field">
  <label for="${id}">${label}</label>
  <input id="${id}" name="${id}" type="${type}" autocomplete="${auto}" value="${type === 'password' ? '' : esc(values[id])}"
    ${errors[id] ? `aria-invalid="true" aria-describedby="${id}-error"` : ''}>
  ${errors[id] ? `<p class="error" id="${id}-error">${esc(errors[id])}</p>` : ''}
</div>`;
  return `<section class="narrow">
<h1>Create an account</h1>
${errors.form ? `<div class="flash error" role="alert">${esc(errors.form)}</div>` : ''}
<form method="post" action="/register" novalidate>
  ${f('name', 'Full name', 'text', 'name')}
  ${f('email', 'Email', 'email', 'email')}
  ${f('password', 'Password', 'password', 'new-password')}
  <p class="hint">At least 8 characters, including a number.</p>
  <button type="submit" class="btn wide">Create account</button>
</form>
</section>`;
}

export function totalsBlock(t: Totals): string {
  return `<dl class="totals" data-testid="totals">
  <div><dt>Subtotal</dt><dd data-testid="subtotal">${money(t.subtotalCents)}</dd></div>
  ${t.discountCents ? `<div><dt>Discount (${esc(t.promo)})</dt><dd data-testid="discount">−${money(t.discountCents)}</dd></div>` : ''}
  <div><dt>Shipping</dt><dd data-testid="shipping">${t.shippingCents ? money(t.shippingCents) : 'Free'}</dd></div>
  <div><dt>Tax (8%)</dt><dd data-testid="tax">${money(t.taxCents)}</dd></div>
  <div class="grand"><dt>Total</dt><dd data-testid="total">${money(t.totalCents)}</dd></div>
</dl>`;
}

export function cartPage(t: Totals, promoInput: string): string {
  if (!t.lines.length) {
    return `<h1>Your cart</h1><div class="empty" data-testid="cart-empty"><p>Your cart is empty.</p><a class="btn" href="/">Browse the catalog</a></div>`;
  }
  const rows = t.lines
    .map(
      (l) => `<tr data-testid="cart-line" data-product-id="${l.productId}">
  <th scope="row"><a href="/products/${l.productId}">${esc(l.name)}</a></th>
  <td data-testid="unit-price">${money(l.unitCents)}</td>
  <td><label class="sr-only" for="qty-${l.productId}">Quantity for ${esc(l.name)}</label>
    <input id="qty-${l.productId}" class="qty" type="number" min="1" max="${MAX_QTY}" value="${l.qty}" data-qty="${l.productId}"></td>
  <td data-testid="line-total">${money(l.lineCents)}</td>
  <td><button type="button" class="link danger" data-remove="${l.productId}" aria-label="Remove ${esc(l.name)}">Remove</button></td>
</tr>`,
    )
    .join('\n');
  return `<h1>Your cart</h1>
<div class="cart-layout">
<table class="cart" aria-label="Cart items">
  <thead><tr><th scope="col">Product</th><th scope="col">Price</th><th scope="col">Qty</th><th scope="col">Total</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead>
  <tbody>${rows}</tbody>
</table>
<aside class="summary" aria-label="Order summary">
  <form method="post" action="/cart/promo" class="promo">
    <label for="promo">Promo code</label>
    <div class="row"><input id="promo" name="code" value="${esc(promoInput)}" autocomplete="off"><button type="submit" class="btn secondary">Apply</button></div>
  </form>
  <div id="totals">${totalsBlock(t)}</div>
  <p class="muted small" data-testid="shipping-hint">Free shipping on orders over $50.00.</p>
  <a class="btn wide" href="/checkout" data-testid="checkout">Checkout</a>
</aside>
</div>`;
}

export function checkoutPage(t: Totals, errors: Record<string, string>, values: Record<string, string>): string {
  const field = (id: string, label: string, auto: string, extra = '') => {
    const err = errors[id];
    const hideLabel = id === 'email' && isOn('email-label-missing');
    return `<div class="field">
  ${hideLabel ? '' : `<label for="${id}">${label}</label>`}
  <input id="${id}" name="${id}" autocomplete="${auto}" value="${esc(values[id])}" ${extra}
    ${err ? `aria-invalid="true" aria-describedby="${id}-error"` : ''}>
  ${err ? `<p class="error" id="${id}-error">${esc(err)}</p>` : ''}
</div>`;
  };
  const list = Object.entries(errors).filter(([k]) => k !== 'payment');
  return `<h1>Checkout</h1>
${
  list.length || errors.payment
    ? `<div class="flash error" role="alert" data-testid="error-summary" tabindex="-1">
  <p><strong>${errors.payment ? esc(errors.payment) : `Please fix ${list.length} ${list.length === 1 ? 'problem' : 'problems'}:`}</strong></p>
  ${list.length ? `<ul>${list.map(([k, v]) => `<li><a href="#${k}">${esc(v)}</a></li>`).join('')}</ul>` : ''}
</div>`
    : ''
}
<div class="cart-layout">
<form method="post" action="/checkout" novalidate class="checkout" aria-label="Checkout">
  <fieldset><legend>Shipping</legend>
    ${field('fullName', 'Full name', 'name')}
    ${field('email', 'Email', 'email', 'type="email"')}
    ${field('address', 'Street address', 'street-address')}
    <div class="row2">${field('city', 'City', 'address-level2')}${field('zip', 'ZIP code', 'postal-code', 'inputmode="numeric"')}</div>
  </fieldset>
  <fieldset><legend>Payment</legend>
    ${field('cardNumber', 'Card number', 'cc-number', 'inputmode="numeric"')}
    <div class="row2">${field('expiry', 'Expiry (MM/YY)', 'cc-exp')}${field('cvc', 'CVC', 'cc-csc', 'inputmode="numeric"')}</div>
    <p class="hint">Test cards: 4242 4242 4242 4242 succeeds, 4000 0000 0000 0002 is declined.</p>
  </fieldset>
  <button type="submit" class="btn wide">Place order · ${money(t.totalCents)}</button>
</form>
<aside class="summary" aria-label="Order summary">${totalsBlock(t)}</aside>
</div>`;
}

export function confirmationPage(o: Order): string {
  return `<section class="narrow center">
<h1>Thank you for your order!</h1>
<p>Order number <strong data-testid="order-id">${esc(o.id)}</strong></p>
<p>Total charged <strong data-testid="order-total">${money(o.totalCents)}</strong> to card ending ${esc(o.cardLast4)}.</p>
<p>A confirmation was sent to ${esc(o.shipTo.email)}.</p>
<p><a class="btn" href="/orders">View your orders</a></p>
</section>`;
}

/** Order history is rendered client-side from /api/orders, so it has loading, error and empty states. */
export function ordersPage(): string {
  return `<h1>Your orders</h1>
<div id="orders" data-testid="orders" aria-live="polite"><p class="muted" data-testid="orders-loading">Loading your orders…</p></div>`;
}

export function notFoundPage(): string {
  return `<section class="narrow center"><h1>Page not found</h1><p><a href="/">Back to the catalog</a></p></section>`;
}
