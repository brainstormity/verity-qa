// ShopLite client script: progressive enhancement for cart actions and the order history.
(function () {
  'use strict';
  const HEADERS = { 'Content-Type': 'application/json', 'X-Requested-With': 'shoplite-web' };
  const money = (n) => '$' + Number(n).toFixed(2);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  let toastTimer;

  function toast(text, kind) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = text;
    el.className = 'toast show ' + (kind || 'success');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (el.className = 'toast'), 3500);
  }

  function setBadge(count) {
    const badge = document.querySelector('[data-testid="cart-count"]');
    if (!badge) return;
    badge.textContent = String(count);
    badge.setAttribute('aria-label', count + ' items in cart');
  }

  async function api(method, url, body) {
    const res = await fetch(url, { method, headers: HEADERS, body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin' });
    if (res.status === 401) {
      location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
      throw new Error('auth');
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || 'Something went wrong. Please try again.');
    return data;
  }

  function renderTotals(c) {
    const box = document.getElementById('totals');
    if (!box) return;
    box.innerHTML =
      '<dl class="totals" data-testid="totals">' +
      '<div><dt>Subtotal</dt><dd data-testid="subtotal">' + money(c.subtotal) + '</dd></div>' +
      (c.discount ? '<div><dt>Discount (' + esc(c.promo) + ')</dt><dd data-testid="discount">−' + money(c.discount) + '</dd></div>' : '') +
      '<div><dt>Shipping</dt><dd data-testid="shipping">' + (c.shipping ? money(c.shipping) : 'Free') + '</dd></div>' +
      '<div><dt>Tax (8%)</dt><dd data-testid="tax">' + money(c.tax) + '</dd></div>' +
      '<div class="grand"><dt>Total</dt><dd data-testid="total">' + money(c.total) + '</dd></div></dl>';
    setBadge(c.itemCount);
    for (const item of c.items) {
      const row = document.querySelector('[data-testid="cart-line"][data-product-id="' + item.productId + '"]');
      if (row) row.querySelector('[data-testid="line-total"]').textContent = money(item.lineTotal);
    }
  }

  document.addEventListener('click', async (e) => {
    const add = e.target.closest('[data-add]');
    if (add) {
      const qtySel = add.dataset.qtyFrom ? document.querySelector(add.dataset.qtyFrom) : null;
      const qty = qtySel ? Number(qtySel.value) : 1;
      const label = add.innerHTML;
      add.disabled = true;
      add.textContent = 'Adding…';
      try {
        const cart = await api('POST', '/api/cart/items', { productId: add.dataset.add, qty });
        setBadge(cart.itemCount);
        const item = cart.items.find((i) => i.productId === add.dataset.add);
        toast('Added ' + (item ? item.name : 'item') + ' to cart');
      } catch (err) {
        if (err.message !== 'auth') toast(err.message, 'error');
      } finally {
        add.disabled = false;
        add.innerHTML = label;
      }
      return;
    }
    const rm = e.target.closest('[data-remove]');
    if (rm) {
      try {
        const cart = await api('DELETE', '/api/cart/items/' + rm.dataset.remove);
        if (!cart.items.length) return location.reload();
        rm.closest('tr').remove();
        renderTotals(cart);
        toast('Item removed');
      } catch (err) {
        if (err.message !== 'auth') toast(err.message, 'error');
      }
    }
  });

  document.addEventListener('change', async (e) => {
    const input = e.target.closest('[data-qty]');
    if (!input) return;
    const previous = input.defaultValue;
    try {
      const cart = await api('PATCH', '/api/cart/items/' + input.dataset.qty, { qty: Number(input.value) });
      input.defaultValue = input.value;
      renderTotals(cart);
    } catch (err) {
      input.value = previous;
      if (err.message !== 'auth') toast(err.message, 'error');
    }
  });

  async function loadOrders() {
    const box = document.getElementById('orders');
    if (!box) return;
    box.innerHTML = '<p class="muted" data-testid="orders-loading">Loading your orders…</p>';
    try {
      const res = await fetch('/api/orders', { headers: HEADERS, credentials: 'same-origin' });
      if (!res.ok) throw new Error(String(res.status));
      const data = await res.json();
      if (!data.items.length) {
        box.innerHTML = '<div class="empty" data-testid="orders-empty"><p>You have no orders yet.</p><a class="btn" href="/">Start shopping</a></div>';
        return;
      }
      box.innerHTML =
        '<ul class="orders">' +
        data.items
          .map(
            (o) =>
              '<li data-testid="order-row"><strong>' + esc(o.id) + '</strong> · ' + new Date(o.createdAt).toLocaleDateString() + ' · ' +
              o.items.reduce((s, i) => s + i.qty, 0) + ' items · <span data-testid="order-row-total">' + money(o.total) + '</span></li>',
          )
          .join('') +
        '</ul>';
    } catch {
      box.innerHTML =
        '<div class="flash error" role="alert" data-testid="orders-error">We couldn\u2019t load your orders. <button type="button" class="link" id="retry-orders">Try again</button></div>';
      document.getElementById('retry-orders').addEventListener('click', loadOrders);
    }
  }

  document.addEventListener('DOMContentLoaded', loadOrders);
})();
