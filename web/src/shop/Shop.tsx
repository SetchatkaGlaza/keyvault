import { useEffect, useMemo, useState } from "react";
import { api, post } from "../shared/api";
import { Cover } from "../shared/Cover";
import { KIND, bytes, money, plural } from "../shared/fmt";
import { Logo } from "./Logo";
import type { Catalog, Line, Product } from "./types";

const CATS: [string, string][] = [["", "Все"], ["games", "Игры"], ["software", "Программы"], ["subscriptions", "Подписки"], ["files", "Файлы"]];
const load = <T,>(k: string, d: T): T => { try { return JSON.parse(localStorage.getItem(k) || "") as T; } catch { return d; } };

export type MyOrder = { number: string; token: string; at: string; total: number };

export function Shop() {
  const [cat, setCat] = useState<Catalog | null>(null);
  const [err, setErr] = useState("");
  const [filter, setFilter] = useState("");
  const [cart, setCart] = useState<Line[]>(() => load("kv_cart", []));
  const [open, setOpen] = useState<Product | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [mine] = useState<MyOrder[]>(() => load("kv_orders", []));

  useEffect(() => {
    api<Catalog>("/api/catalog").then((c) => {
      setCat(c);
      const m = location.pathname.match(/^\/p\/([A-Z0-9-]+)/i);
      if (m) setOpen(c.products.find((p) => p.sku.toLowerCase() === m[1].toLowerCase()) ?? null);
    }).catch((e) => setErr(e.message));
  }, []);
  useEffect(() => { localStorage.setItem("kv_cart", JSON.stringify(cart)); }, [cart]);

  const bySku = useMemo(() => new Map(cat?.products.map((p) => [p.sku, p]) ?? []), [cat]);
  const lines = cart.filter((l) => bySku.has(l.sku));
  const count = lines.reduce((s, l) => s + l.qty, 0);
  const max = cat?.max_qty ?? 5;

  const add = (p: Product) => {
    setCart((c) => {
      const ex = c.find((l) => l.sku === p.sku);
      if (ex) return c.map((l) => (l.sku === p.sku ? { ...l, qty: Math.min(max, l.qty + (p.ask_account ? 0 : 1)) } : l));
      return [...c, { sku: p.sku, qty: 1, account: "" }];
    });
    setOpen(null);
    setDrawer(true);
  };

  const shown = cat?.products.filter((p) => !filter || p.category === filter) ?? [];

  return (
    <div className="shop">
      <header className="top">
        <div className="wrap top-in">
          <Logo name={cat?.shop} />
          <nav className="top-nav">
            {mine.length > 0 && <a href={`/o/${mine[0].token}`}>Последний заказ {mine[0].number}</a>}
            <button className="cart-btn" onClick={() => setDrawer(true)} aria-label="Корзина">
              <svg viewBox="0 0 24 24" width="20" height="20"><path d="M3 4h2l2.4 11.2a2 2 0 002 1.6h7.7a2 2 0 002-1.5L21 8H6.2" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /><circle cx="10" cy="20" r="1.5" fill="currentColor" /><circle cx="17" cy="20" r="1.5" fill="currentColor" /></svg>
              Корзина{count > 0 && <b>{count}</b>}
            </button>
          </nav>
        </div>
      </header>

      <section className="hero">
        <div className="wrap hero-in">
          <div>
            <h1>Ключи, подписки и файлы — <em>сразу после оплаты</em></h1>
            <p>Оплатили — и через секунду ключ уже на странице заказа. Ссылка на неё приходит письмом, а покупку в Telegram дублирует бот. Без ожидания менеджера, ночью и в выходные.</p>
            <div className="hero-chips">
              <span><img src="/brand/ic-key-128.png" alt="" />Ключи со склада</span><span><img src="/brand/ic-api-128.png" alt="" />Активация у партнёра</span><span><img src="/brand/ic-file-128.png" alt="" />Файлы по личной ссылке</span>
            </div>
          </div>
          <ol className="how">
            <li><b>1</b><div><strong>Оплата</strong><span>ЮKassa, Telegram Stars, WooCommerce или маркетплейс</span></div></li>
            <li><b>2</b><div><strong>Выдача за секунды</strong><span>ключ берётся со склада в одной транзакции — один ключ никогда не уйдёт двоим</span></div></li>
            <li><b>3</b><div><strong>Страница заказа</strong><span>ключ открывается по кнопке, письмо и бот дублируют ссылку</span></div></li>
          </ol>
        </div>
      </section>

      <main className="wrap">
        <div className="cats">
          {CATS.map(([k, v]) => <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{v}</button>)}
        </div>
        {err && <div className="err-box">Не удалось загрузить каталог: {err}</div>}
        {!cat && !err && <div className="loading"><span className="spin" /> Загружаем каталог…</div>}
        <div className="grid">
          {shown.map((p) => <Card key={p.id} p={p} onOpen={() => setOpen(p)} onAdd={() => add(p)} />)}
        </div>
      </main>

      <footer className="foot">
        <div className="wrap foot-in">
          <div><Logo name={cat?.shop} /><p className="muted">Демо-магазин портфолио: оплата идёт через двойник ЮKassa с тем же API, деньги не списываются.</p></div>
          <div className="foot-links"><a href="/demo/">Пульт демо: бот, почта, сбои партнёра</a><a href="/admin/">Админка магазина</a></div>
        </div>
      </footer>

      {open && <ProductModal p={open} onClose={() => setOpen(null)} onAdd={() => add(open)} />}
      {drawer && cat && <Cart cat={cat} lines={lines} setCart={setCart} onClose={() => setDrawer(false)} />}
    </div>
  );
}

function Stock({ p }: { p: Product }) {
  if (p.kind === "api") return <span className="stock ok">Активация автоматически</span>;
  if (p.kind === "file") return <span className="stock ok">Скачивание сразу · {bytes(p.file_size)}</span>;
  if (!p.in_stock) return <span className="stock warn">Под заказ — выдадим, как придёт партия</span>;
  if (p.stock_hint === "много") return <span className="stock ok">В наличии</span>;
  const n = Number(p.stock_hint);
  return <span className="stock low">Осталось {n} {plural(n, "ключ", "ключа", "ключей")}</span>;
}

function Card({ p, onOpen, onAdd }: { p: Product; onOpen: () => void; onAdd: () => void }) {
  return (
    <article className="card">
      <button className="card-cover" onClick={onOpen} aria-label={p.title}>
        <Cover cover={p.cover} title={p.title} />
        <span className={`kind k-${p.kind}`}>{KIND[p.kind].short}</span>
      </button>
      <div className="card-body">
        <h3><button onClick={onOpen}>{p.title}</button></h3>
        <div className="sub">{p.subtitle}</div>
        <Stock p={p} />
        <div className="card-foot">
          <div className="price">{money(p.price)}{p.old_price > p.price && <s>{money(p.old_price)}</s>}</div>
          <button className="kv-btn sm" onClick={onAdd}>В корзину</button>
        </div>
      </div>
    </article>
  );
}

function ProductModal({ p, onClose, onAdd }: { p: Product; onClose: () => void; onAdd: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal" onClick={onClose}>
      <div className="modal-box" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={p.title}>
        <button className="x" onClick={onClose} aria-label="Закрыть">✕</button>
        <Cover cover={p.cover} className="modal-cover" title={p.title} fit />
        <div className="modal-body">
          <span className={`kind inline k-${p.kind}`}>{KIND[p.kind].label}</span>
          <h2>{p.title}</h2>
          <div className="sub">{p.subtitle}</div>
          <p className="desc">{p.description}</p>
          <div className="deliv"><img src={`/brand/ic-${p.kind}-128.png`} alt="" /><div><b>Как получите:</b> {KIND[p.kind].how}.{p.ask_account && " Понадобится e-mail вашего аккаунта в сервисе — спросим в корзине."}</div></div>
          <Stock p={p} />
          <div className="card-foot big">
            <div className="price">{money(p.price)}{p.old_price > p.price && <s>{money(p.old_price)}</s>}</div>
            <button className="kv-btn brass" onClick={onAdd}>В корзину</button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Cart({ cat, lines, setCart, onClose }: { cat: Catalog; lines: Line[]; setCart: (f: (c: Line[]) => Line[]) => void; onClose: () => void }) {
  const [email, setEmail] = useState(() => localStorage.getItem("kv_email") || "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const by = new Map(cat.products.map((p) => [p.sku, p]));
  const total = lines.reduce((s, l) => s + (by.get(l.sku)?.price ?? 0) * l.qty, 0);
  const upd = (sku: string, f: (l: Line) => Line | null) => setCart((c) => c.map((l) => (l.sku === sku ? f(l) : l)).filter(Boolean) as Line[]);

  const pay = async () => {
    setErr("");
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) { setErr("Укажите e-mail — на него придёт ссылка на заказ"); return; }
    const noAcc = lines.find((l) => by.get(l.sku)?.ask_account && !/@/.test(l.account));
    if (noAcc) { setErr(`Для «${by.get(noAcc.sku)!.title}» нужен e-mail аккаунта в сервисе`); return; }
    setBusy(true);
    try {
      const r = await post<{ number: string; token: string; pay_url: string; amount: number }>("/api/checkout", { email: email.trim(), items: lines });
      localStorage.setItem("kv_email", email.trim());
      const mine: MyOrder[] = load("kv_orders", []);
      localStorage.setItem("kv_orders", JSON.stringify([{ number: r.number, token: r.token, at: new Date().toISOString(), total: r.amount }, ...mine].slice(0, 10)));
      localStorage.setItem("kv_cart", "[]");
      location.href = r.pay_url;
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="modal side" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label="Корзина">
        <div className="drawer-head"><h2>Корзина</h2><button className="x static" onClick={onClose} aria-label="Закрыть">✕</button></div>
        {lines.length === 0 ? (
          <div className="empty">Корзина пуста. Выберите ключ, подписку или файл — выдача сразу после оплаты.</div>
        ) : (
          <>
            <div className="lines">
              {lines.map((l) => {
                const p = by.get(l.sku)!;
                return (
                  <div className="line" key={l.sku}>
                    <Cover cover={p.cover} className="line-cover" />
                    <div className="line-main">
                      <b>{p.title}</b>
                      <span className="muted">{KIND[p.kind].label}{p.kind === "key" && !p.in_stock ? " · под заказ" : ""}</span>
                      {p.ask_account && (
                        <input className="kv-input sm" placeholder="E-mail аккаунта в сервисе" value={l.account}
                               onChange={(e) => upd(l.sku, (x) => ({ ...x, account: e.target.value }))} />
                      )}
                      <div className="qty">
                        {!p.ask_account && <>
                          <button onClick={() => upd(l.sku, (x) => (x.qty > 1 ? { ...x, qty: x.qty - 1 } : null))} aria-label="Меньше">−</button>
                          <span>{l.qty}</span>
                          <button onClick={() => upd(l.sku, (x) => ({ ...x, qty: Math.min(cat.max_qty, x.qty + 1) }))} disabled={l.qty >= cat.max_qty} aria-label="Больше">+</button>
                        </>}
                        <button className="del" onClick={() => upd(l.sku, () => null)}>Убрать</button>
                      </div>
                    </div>
                    <div className="line-sum">{money(p.price * l.qty)}</div>
                  </div>
                );
              })}
            </div>
            <div className="checkout">
              <label>E-mail для ссылки на заказ</label>
              <input className="kv-input" type="email" placeholder="you@example.ru" value={email} onChange={(e) => setEmail(e.target.value)} />
              <div className="total"><span>Итого</span><b>{money(total)}</b></div>
              {err && <div className="err-box">{err}</div>}
              <button className="kv-btn brass wide" onClick={pay} disabled={busy}>{busy ? <span className="spin" /> : `Оплатить ${money(total)} через ЮKassa`}</button>
              <p className="fine">Демо: откроется страница оплаты двойника ЮKassa. Любая карта проходит, номер на …0002 — отказ банка. Чек 54-ФЗ уходит вместе с платежом.</p>
            </div>
          </>
        )}
      </aside>
    </div>
  );
}
