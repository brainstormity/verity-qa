import { z } from 'zod';

/** API contract schemas, mirroring apps/shop/src/openapi.ts. Used by API contract tests. */
const money = z.number().nonnegative();

export const ProductSchema = z.object({
  id: z.string().regex(/^p\d+$/),
  name: z.string().min(1),
  category: z.string().min(1),
  price: money,
  stock: z.number().int().nonnegative(),
  inStock: z.boolean(),
  rating: z.number().min(0).max(5),
  description: z.string(),
});

export const ProductListSchema = z.object({ items: z.array(ProductSchema), total: z.number().int() });

export const CartLineSchema = z.object({
  productId: z.string(),
  name: z.string(),
  qty: z.number().int().min(1),
  unitPrice: money,
  lineTotal: money,
});

export const CartSchema = z.object({
  items: z.array(CartLineSchema),
  itemCount: z.number().int().nonnegative(),
  subtotal: money,
  discount: money,
  shipping: money,
  tax: money,
  total: money,
  promo: z.string().nullable(),
});

export const OrderSchema = z.object({
  id: z.string().regex(/^ORD-\d+$/),
  createdAt: z.iso.datetime(),
  status: z.literal('confirmed'),
  items: z.array(CartLineSchema).min(1),
  subtotal: money,
  discount: money,
  shipping: money,
  tax: money,
  total: money,
  promo: z.string().nullable(),
  shipTo: z.object({ fullName: z.string(), email: z.string(), address: z.string(), city: z.string(), zip: z.string() }),
  cardLast4: z.string().length(4),
});

export const AuthSchema = z.object({
  token: z.string().min(20),
  user: z.object({ id: z.string(), name: z.string(), email: z.string(), role: z.enum(['customer', 'admin']) }),
});

export type Product = z.infer<typeof ProductSchema>;
export type Cart = z.infer<typeof CartSchema>;
export type Order = z.infer<typeof OrderSchema>;

/** Readable contract failure: lists every path that broke the schema. */
export function contractErrors(schema: z.ZodType, data: unknown): string[] {
  const r = schema.safeParse(data);
  return r.success ? [] : r.error.issues.map((i) => `${i.path.join('.') || '(root)'}: ${i.message}`);
}
