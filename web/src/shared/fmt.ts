export type Kind = "key" | "api" | "file";

export const KIND: Record<Kind, { label: string; short: string; how: string }> = {
  key: { label: "Ключ активации", short: "Ключ", how: "ключ со склада — сразу после оплаты" },
  api: { label: "Подписка через партнёра", short: "Подписка", how: "активация в сервисе партнёра по API" },
  file: { label: "Файл", short: "Файл", how: "личная ссылка на скачивание" },
};

export const STATUS: Record<string, { ru: string; tone: "ok" | "wait" | "warn" | "bad" | "muted" }> = {
  created: { ru: "Ждёт оплату", tone: "muted" },
  paid: { ru: "Оплачен · выдаём", tone: "wait" },
  delivered: { ru: "Выдан", tone: "ok" },
  waiting: { ru: "Ждёт поступления", tone: "warn" },
  manual: { ru: "Ручная обработка", tone: "bad" },
  refunded: { ru: "Возвращён", tone: "muted" },
};

export const SOURCE: Record<string, string> = {
  shop: "Витрина · ЮKassa", telegram: "Telegram Stars", woo: "WooCommerce", market: "Маркетплейс", stress: "Нагрузочный тест",
};

const nf = new Intl.NumberFormat("ru-RU");
export const num = (n: number) => nf.format(n);

export function money(amount: number, currency = "RUB"): string {
  return currency === "XTR" ? `${nf.format(amount)} ⭐` : `${nf.format(amount)} ₽`;
}

export function bytes(n: number): string {
  if (!n) return "";
  if (n < 1024) return `${n} Б`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} КБ`;
  return `${(n / 1024 / 1024).toFixed(1).replace(".", ",")} МБ`;
}

export function dt(iso: string | null | undefined, withDate = true): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const t = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (!withDate) return t;
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return `сегодня ${t}`;
  return `${d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" })} ${t}`;
}

export function dtSec(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return `${d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" })} ${d.toLocaleTimeString("ru-RU")}`;
}

export function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return few;
  return many;
}

/** Превращает URL в тексте выдачи (данные доступа от партнёра) в ссылки — без innerHTML. */
export function splitLinks(text: string): { t: string; href?: string }[] {
  const out: { t: string; href?: string }[] = [];
  const re = /(https?:\/\/[^\s<>"]+|[a-z][a-z0-9+.-]*:\/\/[^\s<>"]+)/gi;
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > last) out.push({ t: text.slice(last, m.index) });
    out.push({ t: m[0], href: /^https?:/i.test(m[0]) ? m[0] : undefined });
    last = m.index! + m[0].length;
  }
  if (last < text.length) out.push({ t: text.slice(last) });
  return out;
}
