import express, { type NextFunction, type Request, type Response } from 'express';
import { randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { initFaults, isOn, listFaults, setFault } from './faults.ts';
import { checkPromo, computeTotals, MAX_QTY } from './pricing.ts';
import { DEMO_PASSWORD, type Order, type Product, store, type User, verifyPassword } from './store.ts';
import { DECLINE_CARD, validateCheckout, validateRegistration } from './validation.ts';
import * as v from './views.ts';
import { openapi } from './openapi.ts';

const PORT = Number(process.env.SHOP_PORT ?? 5300);
const HOST = process.env.HOST ?? '127.0.0.1';
const TEST_HOOKS = process.env.SHOP_TEST_HOOKS === '1';
initFaults(process.env.SHOP_FAULTS);

// ---------------------------------------------------------------- sessions
interface Session {
  userId: string | null;
  flash: { kind: 'success' | 'error'; text: string } | null;
}
const sessions = new Map<string, Session>();
const apiTokens = new Map<string, string>(); // token -> userId

function cookies(req: Request): Record<string, string> {
  return Object.fromEntries(
    (req.headers.cookie ?? '')
      .split(';')
      .map((c) => c.trim().split('='))
      .filter((p) => p.length === 2)
      .map(([k, val]) => [k, decodeURIComponent(val)]),
  );
}

function session(req: Request, res: Response): Session {
  let sid = cookies(req).sid;
  let s = sid ? sessions.get(sid) : undefined;
  if (!s) {
    sid = randomBytes(18).toString('base64url');
    s = { userId: null, flash: null };
    sessions.set(sid, s);
    res.setHeader('Set-Cookie', `sid=${sid}; Path=/; HttpOnly; SameSite=Lax`);
  }
  return s;
}

function currentUser(req: Request, res: Response): User | null {
  const auth = req.headers.authorization;
  if (auth?.startsWith('Bearer ')) {
    const uid = apiTokens.get(auth.slice(7));
    return uid ? (store.users.get(uid) ?? null) : null;
  }
  const s = session(req, res);
  return s.userId ? (store.users.get(s.userId) ?? null) : null;
}

function issueToken(user: User): string {
  const token = randomBytes(24).toString('base64url');
  apiTokens.set(token, user.id);
  return token;
}

function takeFlash(req: Request, res: Response) {
  const s = session(req, res);
  const f = s.flash;
  s.flash = null;
  return f;
}

function render(req: Request, res: Response, title: string, body: string, status = 200) {
  const user = currentUser(req, res);
  const cartCount = user ? computeTotals(store.cart(user.id)).itemCount : 0;
  res.status(status).type('html').send(v.layout({ title, user, cartCount, flash: takeFlash(req, res), body }));
}

function requireLogin(req: Request, res: Response): User | null {
  const user = currentUser(req, res);
  if (!user) {
    res.redirect(`/login?next=${encodeURIComponent(req.originalUrl)}`);
    return null;
  }
  return user;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- catalog logic
function queryProducts(q: string, category: string, sort: string): Product[] {
  const needle = q.trim();
  let items = [...store.products.values()];
  if (needle) {
    items = items.filter((p) => {
      const hay = `${p.name} ${p.description} ${p.category}`;
      return isOn('search-case-sensitive') ? hay.includes(needle) : hay.toLowerCase().includes(needle.toLowerCase());
    });
  }
  if (category) items = items.filter((p) => p.category === category);
  const sorters: Record<string, (a: Product, b: Product) => number> = {
    'price-asc': (a, b) => a.priceCents - b.priceCents,
    'price-desc': (a, b) => b.priceCents - a.priceCents,
    'name-asc': (a, b) => a.name.localeCompare(b.name),
    rating: (a, b) => b.rating - a.rating,
  };
  if (sorters[sort]) items.sort(sorters[sort]);
  return items;
}

const productJson = (p: Product) => ({
  id: p.id,
  name: p.name,
  category: p.category,
  price: p.priceCents / 100,
  stock: p.stock,
  inStock: p.stock > 0,
  rating: p.rating,
  description: p.description,
});

function cartJson(userId: string) {
  const t = computeTotals(store.cart(userId));
  return {
    items: t.lines.map((l) => ({ productId: l.productId, name: l.name, qty: l.qty, unitPrice: l.unitCents / 100, lineTotal: l.lineCents / 100 })),
    itemCount: t.itemCount,
    subtotal: t.subtotalCents / 100,
    discount: t.discountCents / 100,
    shipping: t.shippingCents / 100,
    tax: t.taxCents / 100,
    total: t.totalCents / 100,
    promo: t.promo,
  };
}

function orderJson(o: Order) {
  return {
    id: o.id,
    createdAt: o.createdAt,
    status: o.status,
    items: o.lines.map((l) => ({ productId: l.productId, name: l.name, qty: l.qty, unitPrice: l.unitCents / 100, lineTotal: l.lineCents / 100 })),
    subtotal: o.subtotalCents / 100,
    discount: o.discountCents / 100,
    shipping: o.shippingCents / 100,
    tax: o.taxCents / 100,
    total: o.totalCents / 100,
    promo: o.promo,
    shipTo: o.shipTo,
    cardLast4: o.cardLast4,
  };
}

type CartResult = { ok: true } | { ok: false; status: number; error: string };

function addToCart(userId: string, productId: string, qty: number): CartResult {
  const p = store.products.get(productId);
  if (!p) return { ok: false, status: 404, error: 'Product not found.' };
  if (!Number.isInteger(qty) || qty < 1) return { ok: false, status: 400, error: 'Quantity must be a whole number of at least 1.' };
  if (p.stock === 0) return { ok: false, status: 409, error: 'This product is out of stock.' };
  const cart = store.cart(userId);
  const line = cart.lines.find((l) => l.productId === productId);
  const next = (line?.qty ?? 0) + qty;
  if (next > MAX_QTY && !isOn('qty-limit-bypass')) return { ok: false, status: 400, error: `You can buy at most ${MAX_QTY} of each item.` };
  if (next > p.stock) return { ok: false, status: 409, error: `Only ${p.stock} in stock.` };
  if (line) line.qty = next;
  else cart.lines.push({ productId, qty });
  return { ok: true };
}

function setQty(userId: string, productId: string, qty: number): CartResult {
  const cart = store.cart(userId);
  const line = cart.lines.find((l) => l.productId === productId);
  if (!line) return { ok: false, status: 404, error: 'This item is not in your cart.' };
  const p = store.products.get(productId)!;
  if (!Number.isInteger(qty) || qty < 1) return { ok: false, status: 400, error: 'Quantity must be a whole number of at least 1.' };
  if (qty > MAX_QTY && !isOn('qty-limit-bypass')) return { ok: false, status: 400, error: `You can buy at most ${MAX_QTY} of each item.` };
  if (qty > p.stock) return { ok: false, status: 409, error: `Only ${p.stock} in stock.` };
  line.qty = qty;
  return { ok: true };
}

type OrderResult = { ok: true; order: Order } | { ok: false; status: number; errors: Record<string, string> };

function placeOrder(user: User, body: Record<string, string>): OrderResult {
  const cart = store.cart(user.id);
  if (!cart.lines.length) return { ok: false, status: 409, errors: { cart: 'Your cart is empty.' } };
  const errors = validateCheckout(body);
  if (Object.keys(errors).length) return { ok: false, status: 400, errors };
  const card = String(body.cardNumber).replace(/[\s-]/g, '');
  if (card === DECLINE_CARD) return { ok: false, status: 402, errors: { payment: 'Your card was declined. Try another card.' } };
  const t = computeTotals(cart);
  const order: Order = {
    id: store.nextOrderId(),
    userId: user.id,
    createdAt: new Date().toISOString(),
    lines: t.lines,
    subtotalCents: t.subtotalCents,
    discountCents: t.discountCents,
    shippingCents: t.shippingCents,
    taxCents: t.taxCents,
    totalCents: t.totalCents,
    promo: t.promo,
    shipTo: {
      fullName: body.fullName.trim(),
      email: body.email.trim(),
      address: body.address.trim(),
      city: body.city.trim(),
      zip: body.zip.trim(),
    },
    cardLast4: card.slice(-4),
    status: 'confirmed',
  };
  for (const l of t.lines) store.products.get(l.productId)!.stock -= l.qty;
  store.orders.set(order.id, order);
  store.carts.set(user.id, { lines: [], promo: null });
  return { ok: true, order };
}

// ---------------------------------------------------------------- app
export const app = express();
app.disable('x-powered-by');
app.use(express.urlencoded({ extended: false }));
app.use(express.json());
app.use((_req, res, next) => {
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'same-origin');
  next();
});
const here = path.dirname(fileURLToPath(import.meta.url));
app.use('/static', express.static(path.join(here, '..', 'public'), { maxAge: 0 }));

// ---- pages
app.get('/', async (req, res) => {
  if (isOn('slow-catalog')) await sleep(2500);
  const q = String(req.query.q ?? '');
  const category = String(req.query.category ?? '');
  const sort = String(req.query.sort ?? 'featured');
  render(req, res, 'Catalog', v.catalogPage(queryProducts(q, category, sort), q, category, sort, store.categories()));
});

app.get('/products/:id', (req, res) => {
  const p = store.products.get(req.params.id);
  if (!p) return render(req, res, 'Not found', v.notFoundPage(), 404);
  render(req, res, p.name, v.productPage(p));
});

app.get('/login', (req, res) => {
  if (currentUser(req, res)) return res.redirect('/');
  render(req, res, 'Log in', v.loginPage(null, '', String(req.query.next ?? '/')));
});

app.post('/login', (req, res) => {
  const email = String(req.body.email ?? '');
  const password = String(req.body.password ?? '');
  const next = String(req.body.next ?? '/');
  const safeNext = next.startsWith('/') && !next.startsWith('//') ? next : '/';
  const user = store.userByEmail(email);
  if (!email || !password) return render(req, res, 'Log in', v.loginPage('Enter your email and password.', email, safeNext), 400);
  if (!user || !verifyPassword(password, user.passwordHash)) {
    return render(req, res, 'Log in', v.loginPage('Invalid email or password.', email, safeNext), 401);
  }
  if (user.locked) return render(req, res, 'Log in', v.loginPage('This account is locked. Contact support.', email, safeNext), 423);
  const s = session(req, res);
  s.userId = user.id;
  s.flash = { kind: 'success', text: `Welcome back, ${user.name.split(' ')[0]}!` };
  res.redirect(safeNext);
});

app.get('/register', (req, res) => render(req, res, 'Create an account', v.registerPage({}, {})));

app.post('/register', (req, res) => {
  const { name = '', email = '', password = '' } = req.body as Record<string, string>;
  const errors = validateRegistration(name, email, password);
  if (!errors.email && store.userByEmail(email)) errors.email = 'An account with this email already exists.';
  if (Object.keys(errors).length) return render(req, res, 'Create an account', v.registerPage(errors, { name, email }), 400);
  const user = store.createUser(name, email, password);
  const s = session(req, res);
  s.userId = user.id;
  s.flash = { kind: 'success', text: 'Your account is ready.' };
  res.redirect('/');
});

app.post('/logout', (req, res) => {
  const s = session(req, res);
  s.userId = null;
  s.flash = { kind: 'success', text: 'You have been logged out.' };
  res.redirect('/');
});

app.get('/cart', (req, res) => {
  const user = requireLogin(req, res);
  if (!user) return;
  const cart = store.cart(user.id);
  render(req, res, 'Cart', v.cartPage(computeTotals(cart), cart.promo ?? ''));
});

app.post('/cart/promo', (req, res) => {
  const user = requireLogin(req, res);
  if (!user) return;
  const cart = store.cart(user.id);
  const code = String(req.body.code ?? '').trim();
  const s = session(req, res);
  if (!code) {
    cart.promo = null;
    s.flash = { kind: 'success', text: 'Promo code removed.' };
  } else {
    const check = checkPromo(code, computeTotals({ ...cart, promo: null }).subtotalCents);
    if (check.ok) {
      cart.promo = check.promo.code;
      s.flash = { kind: 'success', text: `Promo code ${check.promo.code} applied.` };
    } else {
      s.flash = { kind: 'error', text: check.error };
    }
  }
  res.redirect('/cart');
});

app.get('/checkout', (req, res) => {
  const user = requireLogin(req, res);
  if (!user) return;
  const cart = store.cart(user.id);
  if (!cart.lines.length) return res.redirect('/cart');
  render(req, res, 'Checkout', v.checkoutPage(computeTotals(cart), {}, { fullName: user.name, email: user.email }));
});

app.post('/checkout', (req, res) => {
  const user = requireLogin(req, res);
  if (!user) return;
  const result = placeOrder(user, req.body);
  if (!result.ok) {
    if (result.errors.cart) return res.redirect('/cart');
    return render(req, res, 'Checkout', v.checkoutPage(computeTotals(store.cart(user.id)), result.errors, req.body), result.status);
  }
  res.redirect(`/orders/${result.order.id}/confirmation`);
});

app.get('/orders', (req, res) => {
  if (!requireLogin(req, res)) return;
  render(req, res, 'Orders', v.ordersPage());
});

app.get('/orders/:id/confirmation', (req, res) => {
  const user = requireLogin(req, res);
  if (!user) return;
  const o = store.orders.get(req.params.id);
  if (!o || o.userId !== user.id) return render(req, res, 'Not found', v.notFoundPage(), 404);
  render(req, res, 'Order confirmed', v.confirmationPage(o));
});

// ---- JSON API
const api = express.Router();

function apiUser(req: Request, res: Response): User | null {
  const user = currentUser(req, res);
  if (!user) {
    res.status(401).json({ error: 'Authentication required.' });
    return null;
  }
  return user;
}

api.get('/health', (_req, res) => res.json({ status: 'ok', faults: listFaults().filter((f) => f.enabled).map((f) => f.id) }));
api.get('/openapi.json', (_req, res) => res.json(openapi));

api.post('/auth/login', (req, res) => {
  const { email = '', password = '' } = (req.body ?? {}) as Record<string, string>;
  const user = store.userByEmail(String(email));
  if (!user || !verifyPassword(String(password), user.passwordHash)) return res.status(401).json({ error: 'Invalid email or password.' });
  if (user.locked) return res.status(423).json({ error: 'This account is locked.' });
  res.json({ token: issueToken(user), user: { id: user.id, name: user.name, email: user.email, role: user.role } });
});

api.post('/users', (req, res) => {
  const { name = '', email = '', password = '' } = (req.body ?? {}) as Record<string, string>;
  const errors = validateRegistration(String(name), String(email), String(password));
  if (Object.keys(errors).length) return res.status(400).json({ errors });
  if (store.userByEmail(String(email))) return res.status(409).json({ error: 'An account with this email already exists.' });
  const user = store.createUser(String(name), String(email), String(password));
  res.status(201).json({ token: issueToken(user), user: { id: user.id, name: user.name, email: user.email, role: user.role } });
});

api.get('/products', async (req, res) => {
  const items = queryProducts(String(req.query.q ?? ''), String(req.query.category ?? ''), String(req.query.sort ?? 'featured'));
  res.json({ items: items.map(productJson), total: items.length });
});

api.get('/products/:id', (req, res) => {
  const p = store.products.get(req.params.id);
  if (!p) return res.status(404).json({ error: 'Product not found.' });
  res.json(productJson(p));
});

api.get('/cart', (req, res) => {
  const user = apiUser(req, res);
  if (user) res.json(cartJson(user.id));
});

api.post('/cart/items', async (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  // Fault: a race in the web client path; roughly one call in three answers 6 s late.
  if (isOn('flaky-cart-badge') && req.headers['x-requested-with'] === 'shoplite-web' && Math.random() < 0.34) await sleep(6000);
  const { productId, qty = 1 } = (req.body ?? {}) as { productId?: string; qty?: number };
  const r = addToCart(user.id, String(productId ?? ''), Number(qty));
  if (!r.ok) return res.status(r.status).json({ error: r.error });
  res.status(201).json(cartJson(user.id));
});

api.patch('/cart/items/:productId', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  const r = setQty(user.id, req.params.productId, Number((req.body ?? {}).qty));
  if (!r.ok) return res.status(r.status).json({ error: r.error });
  res.json(cartJson(user.id));
});

api.delete('/cart/items/:productId', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  const cart = store.cart(user.id);
  const before = cart.lines.length;
  cart.lines = cart.lines.filter((l) => l.productId !== req.params.productId);
  if (cart.lines.length === before) return res.status(404).json({ error: 'This item is not in your cart.' });
  res.json(cartJson(user.id));
});

api.post('/cart/promo', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  const cart = store.cart(user.id);
  const check = checkPromo(String((req.body ?? {}).code ?? ''), computeTotals({ ...cart, promo: null }).subtotalCents);
  if (!check.ok) return res.status(400).json({ error: check.error });
  cart.promo = check.promo.code;
  res.json(cartJson(user.id));
});

api.delete('/cart/promo', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  store.cart(user.id).promo = null;
  res.json(cartJson(user.id));
});

api.post('/orders', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  const r = placeOrder(user, (req.body ?? {}) as Record<string, string>);
  if (!r.ok) return res.status(r.status).json({ errors: r.errors });
  const body: Record<string, unknown> = orderJson(r.order);
  if (isOn('orders-api-missing-total')) delete body.total;
  res.status(201).json(body);
});

api.get('/orders', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  const items = [...store.orders.values()].filter((o) => o.userId === user.id).reverse().map(orderJson);
  res.json({ items, total: items.length });
});

api.get('/orders/:id', (req, res) => {
  const user = apiUser(req, res);
  if (!user) return;
  const o = store.orders.get(req.params.id);
  if (!o || o.userId !== user.id) return res.status(404).json({ error: 'Order not found.' });
  res.json(orderJson(o));
});

app.use('/api', api);

// ---- test hooks: reset data and drive fault injection. Off unless SHOP_TEST_HOOKS=1.
if (TEST_HOOKS) {
  app.post('/__test/reset', (_req, res) => {
    store.reset();
    sessions.clear();
    apiTokens.clear();
    res.json({ ok: true, demoPassword: DEMO_PASSWORD });
  });
  app.get('/__faults', (_req, res) => res.json({ faults: listFaults() }));
  app.put('/__faults/:id', (req, res) => {
    if (!setFault(req.params.id, Boolean((req.body ?? {}).enabled))) return res.status(404).json({ error: 'Unknown fault.' });
    res.json({ faults: listFaults() });
  });
}

app.use('/api', (_req, res) => res.status(404).json({ error: 'Not found.' }));
app.use((req, res) => render(req, res, 'Not found', v.notFoundPage(), 404));
app.use((err: Error, req: Request, res: Response, _next: NextFunction) => {
  console.error(err);
  if (req.path.startsWith('/api')) return res.status(500).json({ error: 'Internal error.' });
  res.status(500).type('text').send('Internal error');
});

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  app.listen(PORT, HOST, () => {
    const on = listFaults().filter((f) => f.enabled).map((f) => f.id);
    console.log(`ShopLite listening on http://${HOST}:${PORT} · test hooks ${TEST_HOOKS ? 'on' : 'off'} · faults: ${on.join(', ') || 'none'}`);
  });
}
