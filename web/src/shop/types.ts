import type { Kind } from "../shared/fmt";

export type Product = {
  id: number; sku: string; title: string; subtitle: string; category: string; kind: Kind; price: number; old_price: number;
  stars: number; description: string; cover: string; ask_account: boolean; file_name: string; file_size: number;
  in_stock: boolean; stock_hint: string | number | null;
};
export type Catalog = { shop: string; bot: string; max_qty: number; products: Product[] };
export type Line = { sku: string; qty: number; account: string };

export type BuyerDelivery = { id: number; kind: Kind; hint: string; revealed: boolean; revealed_at: string | null; downloads: number };
export type BuyerItem = {
  id: number; title: string; subtitle: string; kind: Kind; qty: number; price: number; account: string; instruction: string;
  cover: string; file_name: string; file_size: number; deliveries: BuyerDelivery[]; pending: number;
};
export type BuyerOrder = {
  number: string; status: string; status_ru: string; source: string; email: string; amount: number; currency: string;
  created_at: string; paid_at: string | null; delivered_at: string | null; pay_url: string; items: BuyerItem[];
  bot: string; shop: string; seconds: number | null;
};
