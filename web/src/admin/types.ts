import type { Kind } from "../shared/fmt";

export type Summary = {
  today: { orders: number; revenue: number; stars: number };
  statuses: Record<string, number>; manual: number; waiting: number; speed_median: number | null; speed_p95: number | null;
  chart: { date: string; shop: number; telegram: number; woo: number; market: number; telegram_stars: number }[];
  low_stock: { id: number; title: string; free: number; threshold: number }[];
  webhooks_24h: Record<string, number>; failed_jobs: number;
};
export type AProduct = {
  id: number; sku: string; title: string; subtitle: string; category: string; kind: Kind; price: number; stars: number; low_stock: number;
  active: boolean; cover: string; partner_plan: string; ask_account: boolean; market_id: number; file_name: string; file_size: number;
  instruction: string; free: number; issued: number; burned: number; sold: number;
};
export type AKey = { id: number; hint: string; status: string; order: string | null; batch_id: number | null; added_at: string; issued_at: string | null };
export type Batch = { id: number; filename: string; supplier: string; cost: number; added: number; duplicates: number; invalid: number; actor: string; created_at: string };
export type AItem = { id: number; product_id: number; title: string; kind: Kind; sku: string; qty: number; price: number; account: string; issued: number };
export type AOrder = {
  id: number; number: string; source: string; status: string; email: string; tg_user_id: number | null; tg_name: string; amount: number;
  currency: string; created_at: string; paid_at: string | null; delivered_at: string | null; refunded_at: string | null; external_id: string;
  payment_id: string; note: string; items: AItem[]; status_ru: string; source_ru: string;
};
export type ADelivery = { id: number; item_id: number; title: string; kind: Kind; hint: string; status: string; revealed_at: string | null; reveal_count: number; downloads: number; created_at: string };
export type AJob = { id: number; kind: string; status: string; attempts: number; max: number; next_run_at: string; last_error: string; payload?: Record<string, unknown>; order?: string | null; order_id?: number | null; created_at?: string };
export type AHook = { id: number; at: string; source: string; event: string; external_id?: string; signature: string; result: string; http_status?: number; detail: string; order_id?: number | null; ip?: string; ms?: number; body?: unknown };
export type AAudit = { id?: number; at: string; actor: string; action: string; order?: string | null; order_id?: number | null; detail: string; ip: string };
export type OrderDetail = AOrder & {
  url: string; meta: Record<string, unknown>; deliveries: ADelivery[]; jobs: AJob[]; audit: AAudit[]; webhooks: AHook[];
  mails: { id: number; subject: string; to: string; status: string; at: string }[];
};
