/** Minimal OpenAPI 3.1 description of the ShopLite JSON API. */
const money = { type: 'number', minimum: 0 };
const product = {
  type: 'object',
  required: ['id', 'name', 'category', 'price', 'stock', 'inStock', 'rating', 'description'],
  properties: {
    id: { type: 'string' },
    name: { type: 'string' },
    category: { type: 'string' },
    price: money,
    stock: { type: 'integer' },
    inStock: { type: 'boolean' },
    rating: { type: 'number' },
    description: { type: 'string' },
  },
};
const line = {
  type: 'object',
  required: ['productId', 'name', 'qty', 'unitPrice', 'lineTotal'],
  properties: { productId: { type: 'string' }, name: { type: 'string' }, qty: { type: 'integer' }, unitPrice: money, lineTotal: money },
};
const cart = {
  type: 'object',
  required: ['items', 'itemCount', 'subtotal', 'discount', 'shipping', 'tax', 'total', 'promo'],
  properties: {
    items: { type: 'array', items: line },
    itemCount: { type: 'integer' },
    subtotal: money,
    discount: money,
    shipping: money,
    tax: money,
    total: money,
    promo: { type: ['string', 'null'] },
  },
};
const order = {
  type: 'object',
  required: ['id', 'createdAt', 'status', 'items', 'subtotal', 'discount', 'shipping', 'tax', 'total', 'shipTo', 'cardLast4'],
  properties: { ...cart.properties, id: { type: 'string', pattern: '^ORD-\\d+$' }, createdAt: { type: 'string', format: 'date-time' }, status: { const: 'confirmed' } },
};
const bearer = [{ bearer: [] }];

export const openapi = {
  openapi: '3.1.0',
  info: { title: 'ShopLite API', version: '1.0.0' },
  components: { securitySchemes: { bearer: { type: 'http', scheme: 'bearer' } }, schemas: { product, cart, order } },
  paths: {
    '/api/auth/login': { post: { summary: 'Log in and receive a bearer token', responses: { 200: {}, 401: {}, 423: {} } } },
    '/api/users': { post: { summary: 'Register a customer', responses: { 201: {}, 400: {}, 409: {} } } },
    '/api/products': { get: { summary: 'Search and filter products', parameters: [{ name: 'q', in: 'query' }, { name: 'category', in: 'query' }, { name: 'sort', in: 'query' }], responses: { 200: {} } } },
    '/api/products/{id}': { get: { summary: 'Get one product', responses: { 200: {}, 404: {} } } },
    '/api/cart': { get: { security: bearer, summary: 'Current cart with totals', responses: { 200: {}, 401: {} } } },
    '/api/cart/items': { post: { security: bearer, summary: 'Add a product', responses: { 201: {}, 400: {}, 404: {}, 409: {} } } },
    '/api/cart/items/{productId}': {
      patch: { security: bearer, summary: 'Change quantity (1-10)', responses: { 200: {}, 400: {}, 404: {} } },
      delete: { security: bearer, summary: 'Remove a line', responses: { 200: {}, 404: {} } },
    },
    '/api/cart/promo': {
      post: { security: bearer, summary: 'Apply a promo code', responses: { 200: {}, 400: {} } },
      delete: { security: bearer, summary: 'Remove the promo code', responses: { 200: {} } },
    },
    '/api/orders': {
      get: { security: bearer, summary: 'Order history', responses: { 200: {} } },
      post: { security: bearer, summary: 'Place an order from the cart', responses: { 201: {}, 400: {}, 402: {}, 409: {} } },
    },
    '/api/orders/{id}': { get: { security: bearer, summary: 'One order', responses: { 200: {}, 404: {} } } },
  },
};
