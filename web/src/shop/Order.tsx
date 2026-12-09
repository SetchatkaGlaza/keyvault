import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, post } from "../shared/api";
import { Cover } from "../shared/Cover";
import { KIND, STATUS, bytes, dt, money, splitLinks } from "../shared/fmt";
import { Logo } from "./Logo";
import type { BuyerDelivery, BuyerItem, BuyerOrder } from "./types";

const POLL: Record<string, number> = { created: 2000, paid: 1000, waiting: 4000, manual: 5000 };

export function OrderPage({ token }: { token: string }) {
  const [o, setO] = useState<BuyerOrder | null>(null);
  const [err, setErr] = useState<{ code: number; msg: string } | null>(null);
  const [demo, setDemo] = useState(false);
  const checked = useRef(false);

  const load = useCallback(async () => {
    try {
      let d = await api<BuyerOrder>(`/api/o/${token}`);
      if (d.status === "created" && !checked.current) {
        checked.current = true; // вернулись с оплаты раньше уведомления — сверяем платёж с кассой
        d = await post<BuyerOrder>(`/api/o/${token}/check`);
      }
      setO(d);
      setErr(null);
    } catch (e) {
      setErr({ code: e instanceof ApiError ? e.status : 0, msg: (e as Error).message });
    }
  }, [token]);

  useEffect(() => { load(); api<{ demo: boolean }>("/api/health?light=1").then((h) => setDemo(!!h.demo)).catch(() => {}); }, [load]);
  useEffect(() => {
    const ms = o ? POLL[o.status] : 0;
    if (!ms) return;
    const t = setTimeout(load, ms);
    return () => clearTimeout(t);
  }, [o, load]);

  if (err && !o) {
    return (
      <Shell>
        <div className="o-card center">
          <h1>{err.code === 410 ? "Ссылка устарела" : err.code === 404 ? "Заказ не найден" : "Не удалось открыть заказ"}</h1>
          <p className="muted">{err.msg}</p>
          <a className="kv-btn" href="/">В магазин</a>
        </div>
      </Shell>
    );
  }
  if (!o) return <Shell><div className="loading"><span className="spin" /> Открываем заказ…</div></Shell>;

  const st = STATUS[o.status] ?? { ru: o.status_ru, tone: "muted" as const };
  return (
    <Shell shop={o.shop}>
      <div className="o-head">
        <div>
          <div className="muted small">Заказ от {dt(o.created_at)}</div>
          <h1>{o.number}</h1>
        </div>
        <span className={`pill ${st.tone} big`}>{st.ru}</span>
      </div>

      <Steps o={o} />

      {o.status === "created" && (
        <div className="o-card notice">
          <div><b>Ждём подтверждение оплаты.</b> Как только касса пришлёт уведомление, товар появится здесь — страницу обновлять не нужно.</div>
          {o.pay_url && <a className="kv-btn brass" href={o.pay_url}>Перейти к оплате</a>}
        </div>
      )}
      {o.status === "refunded" && <div className="o-card notice muted-n"><b>Заказ возвращён.</b> Деньги ушли на карту или баланс, с которого была оплата. Неоткрытые ключи вернулись на склад.</div>}

      {o.items.map((it) => <Item key={it.id} it={it} status={o.status} token={token} onChange={load} />)}

      <div className="o-meta">
        <div><span className="muted">Сумма</span><b>{money(o.amount, o.currency)}</b></div>
        <div><span className="muted">Оплата</span><b>{({ shop: "ЮKassa", telegram: "Telegram Stars", woo: "WooCommerce", market: "Маркетплейс" } as Record<string, string>)[o.source] ?? o.source}</b></div>
        {o.email && <div className="wide"><span className="muted">Письмо</span><b>{o.email}</b></div>}
        {o.seconds != null && <div><span className="muted">Выдача</span><b>за {String(o.seconds).replace(".", ",")} с</b></div>}
      </div>

      <div className="o-tg">
        <span className="tg-ic">✈</span>
        <div>Сохраните эту ссылку — она действует 30 дней. Покупки из Telegram бот <b>@{o.bot}</b> дублирует в чат.{demo && <> В демо его можно открыть на <a href="/demo/">пульте</a>.</>}</div>
      </div>
    </Shell>
  );
}

function Shell({ children, shop }: { children: React.ReactNode; shop?: string }) {
  return (
    <div className="order-page">
      <header className="top"><div className="wrap top-in"><Logo name={shop} /><nav className="top-nav"><a href="/">Каталог</a></nav></div></header>
      <main className="wrap narrow">{children}</main>
    </div>
  );
}

function Steps({ o }: { o: BuyerOrder }) {
  const done = (s: string) => ({ created: 0, paid: 1, waiting: 1, manual: 1, delivered: 2, refunded: 2 } as Record<string, number>)[s] ?? 0;
  const n = done(o.status);
  const third = o.status === "waiting" ? "Ждёт поступления" : o.status === "manual" ? "Оператор подключает" : o.status === "refunded" ? "Возвращён" : "Выдан";
  const steps = [["Заказ создан", o.created_at], ["Оплачен", o.paid_at], [third, o.delivered_at]] as const;
  return (
    <ol className="steps">
      {steps.map(([t, at], i) => (
        <li key={t} className={i < n || (i === n && i === 2) ? "done" : i === n ? "cur" : ""}>
          <i>{i < n || (i === 2 && n === 2) ? "✓" : i + 1}</i>
          <div><b>{t}</b><span>{at ? dt(at, true) : i === n && o.status === "paid" ? "выдаём…" : ""}</span></div>
        </li>
      ))}
    </ol>
  );
}

function Item({ it, status, token, onChange }: { it: BuyerItem; status: string; token: string; onChange: () => void }) {
  return (
    <section className="o-card item">
      <div className="item-head">
        <Cover cover={it.cover} className="item-cover" />
        <div>
          <span className={`kind inline k-${it.kind}`}>{KIND[it.kind].label}</span>
          <h2>{it.title}{it.qty > 1 && <span className="muted"> × {it.qty}</span>}</h2>
          <div className="sub">{it.subtitle}{it.account && <> · аккаунт <b>{it.account}</b></>}</div>
        </div>
      </div>
      <div className="dels">
        {it.deliveries.map((d, i) => <Delivery key={d.id} d={d} it={it} n={it.deliveries.length > 1 ? i + 1 : 0} token={token} onChange={onChange} />)}
        {it.pending > 0 && status !== "created" && status !== "refunded" && <Pending kind={it.kind} status={status} n={it.pending} />}
      </div>
      {it.deliveries.length > 0 && it.instruction && <div className="instr"><b>Как активировать</b><p>{it.instruction}</p></div>}
    </section>
  );
}

function Pending({ kind, status, n }: { kind: string; status: string; n: number }) {
  if (status === "waiting") {
    return <div className="pend warn"><span className="spin" /><div><b>Ключ закончился на складе — заказ в очереди.</b> Выдадим автоматически, как только поступит партия. Письмо придёт само{n > 1 ? ` (ещё ${n} шт.)` : ""}.</div></div>;
  }
  if (status === "manual") {
    return <div className="pend bad"><div><b>Сервис партнёра не ответил.</b> Мы повторили запрос несколько раз и передали заказ оператору — он уже получил уведомление и подключит вручную. Деньги в безопасности.</div></div>;
  }
  return <div className="pend"><span className="spin" /><div>{kind === "api" ? "Активируем подписку у партнёра…" : "Выдаём…"}</div></div>;
}

function Delivery({ d, it, n, token, onChange }: { d: BuyerDelivery; it: BuyerItem; n: number; token: string; onChange: () => void }) {
  const [value, setValue] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState("");

  const reveal = async () => {
    setBusy(true); setErr("");
    try {
      const r = await post<{ value: string }>(`/api/o/${token}/reveal/${d.id}`);
      setValue(r.value);
      if (!d.revealed) onChange();
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const copy = async () => {
    if (!value) return;
    try { await navigator.clipboard.writeText(value); } catch { /* без https буфер может быть недоступен */ }
    setCopied(true); setTimeout(() => setCopied(false), 1500);
  };

  if (d.kind === "file") {
    return (
      <div className="del file">
        <div className="file-ic">⬇</div>
        <div className="del-main"><b>{it.file_name}</b><span className="muted">{bytes(it.file_size)} · личная ссылка действует 60 минут после нажатия{d.downloads ? ` · скачано ${d.downloads}×` : ""}</span></div>
        <a className="kv-btn brass" href={`/api/o/${token}/download/${d.id}`} onClick={() => setTimeout(onChange, 1500)}>Скачать</a>
      </div>
    );
  }

  return (
    <div className={`del ${d.kind}`}>
      {value === null ? (
        <>
          <div className="del-main">
            <span className="muted small">{d.kind === "key" ? `Ключ${n ? ` №${n}` : ""}` : "Данные доступа"}</span>
            <code className="masked">{d.kind === "key" ? d.hint : "•••• •••• ••••"}</code>
            {d.revealed && <span className="muted small">открыт {dt(d.revealed_at)}</span>}
          </div>
          <button className="kv-btn" onClick={reveal} disabled={busy}>{busy ? <span className="spin" /> : d.kind === "key" ? "Показать ключ" : "Показать доступ"}</button>
        </>
      ) : (
        <>
          <div className="del-main">
            <span className="muted small">{d.kind === "key" ? `Ключ${n ? ` №${n}` : ""}` : "Подписка активирована"}</span>
            {d.kind === "key" ? <code className="value">{value}</code> : (
              <pre className="value pre">{splitLinks(value).map((p, i) => (p.href ? <a key={i} href={p.href} target="_blank" rel="noopener noreferrer">{p.t}</a> : <span key={i}>{p.t}</span>))}</pre>
            )}
          </div>
          <button className="kv-btn ghost" onClick={copy}>{copied ? "Скопировано ✓" : "Копировать"}</button>
        </>
      )}
      {err && <div className="err-box">{err}</div>}
      {value === null && !d.revealed && d.kind === "key" && <div className="del-note">Ключ скрыт до нажатия: пока он не открыт, при отмене заказа его можно вернуть на склад. Первый показ записывается в журнал.</div>}
    </div>
  );
}
