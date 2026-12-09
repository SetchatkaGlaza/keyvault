import { useCallback, useEffect, useState } from "react";
import { api, post } from "../shared/api";
import { dt } from "../shared/fmt";
import { Phone, type Persona } from "./Phone";

type Overview = {
  twins: Record<string, boolean>;
  partner: { mode: string; modes: string[]; log: { at: string; key: string; status: number; note: string }[]; activations: number };
  jobs_pending: number;
  mails: { id: number; to: string; subject: string; at: string; order_id: number | null; status: string }[];
};
type Stress = {
  db: string; orders: number; keys: number; duplicate_webhooks: number; ms: number; issued: number; unique_keys: number;
  double_issued: number; delivered: number; waiting: number; left_free: number; paid_calls_ok: number; paid_calls_duplicate: number; errors: string[];
};
type Hook = { status: number; response: string };

const MODES: Record<string, [string, string]> = {
  ok: ["Работает", "активация с первой попытки"],
  flaky: ["Сбоит", "первые 2 запроса — 503, потом успех: видно повторы с паузой"],
  slow: ["Тормозит", "ответ за 12 с — клиент обрывает по таймауту 8 с и повторяет"],
  down: ["Лежит", "все ответы 503 → после последней попытки заказ уходит в ручную обработку"],
  reject: ["Отказ", "422 «аккаунт не найден» — повторять бессмысленно, сразу в ручную"],
};
const TWINS: Record<string, string> = {
  telegram: "Telegram", yookassa: "ЮKassa", woocommerce: "WooCommerce", market: "Маркетплейс", partner: "Партнёрский API",
  smtp: "Почта", s3: "S3", vault_demo_key: "Демо-ключ шифрования",
};
const WOO = [["STAR-STD", "Звёздный рубеж"], ["SHIELD-1Y", "Щит Про"], ["VPN-30", "VPN «Сеть+»"], ["PRESETS-NL", "Пресеты"]];
const MARKET = [[3810021, "Звёздный рубеж: Deluxe"], [3810022, "Подарочная карта 1000"], [3810023, "ОфисЛайт Pro (нет на складе)"]];

export function Demo() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [uid, setUid] = useState(5000001);
  const [mail, setMail] = useState<number | null>(null);

  const refresh = useCallback(() => api<Overview>("/api/demo/overview").then(setOv).catch(() => {}), []);
  useEffect(() => {
    api<{ personas: Persona[] }>("/twin/tg/_emu/personas").then((d) => setPersonas(d.personas));
    refresh();
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [refresh]);

  const twinsOff = ov ? Object.entries(ov.twins).filter(([, v]) => !v).map(([k]) => TWINS[k] ?? k) : [];

  return (
    <div className="demo">
      <header className="d-top">
        <a className="d-logo" href="/"><img src="/brand/logo-64.png" alt="" /> Ключница <em>пульт демо</em></a>
        <div className="d-twins">
          {ov && Object.entries(ov.twins).map(([k, v]) => <span key={k} className={v ? "tw" : "tw real"} title={v ? "двойник" : "настоящий сервис"}>{TWINS[k] ?? k}</span>)}
        </div>
        <nav><a href="/" target="_blank">Витрина ↗</a><a href="/admin/" target="_blank">Админка ↗</a></nav>
      </header>
      {twinsOff.length > 0 && <div className="d-real">Подключены настоящие сервисы: {twinsOff.join(", ")}. Кнопки пульта для них не работают.</div>}

      <div className="d-grid">
        <section className="d-col">
          <h2>Откуда приходит оплата</h2>
          <ShopCard />
          <WooCard />
          <MarketCard />
          <PartnerCard ov={ov} onChange={refresh} />
          <StressCard />
          <ResetCard />
        </section>

        <section className="d-col phone-wrap">
          <h2>Telegram-бот <span className="muted">@kluchnitsa_shop_bot</span></h2>
          {personas.length > 0 && <Phone personas={personas} uid={uid} setUid={setUid} />}
          <p className="d-hint">Покупатель: /start → товар → «Купить» → счёт в звёздах. Ключ откроется кнопкой «Показать ключ». Вера — менеджер: в группе ей приходят алерты склада и ручной обработки.</p>
        </section>

        <section className="d-col">
          <h2>Почта покупателей <span className="muted">{ov ? ov.mails.length : ""}</span></h2>
          <div className="mailbox">
            {ov?.mails.length === 0 && <div className="d-empty">Писем пока нет — оплатите заказ в витрине.</div>}
            {ov?.mails.map((m) => (
              <button key={m.id} className={`mail${mail === m.id ? " on" : ""}`} onClick={() => setMail(m.id)}>
                <div className="mail-top"><b>{m.to}</b><span>{dt(m.at, false)}</span></div>
                <div className="mail-subj">{m.subject}</div>
              </button>
            ))}
          </div>
          {mail && (
            <div className="mail-view">
              <div className="mail-bar"><span>Письмо #{mail}</span><button onClick={() => setMail(null)}>✕</button></div>
              <iframe title="Письмо" src={`/api/demo/mail/${mail}`} sandbox="allow-popups allow-popups-to-escape-sandbox" />
            </div>
          )}
          <p className="d-hint">Двойник SMTP: письмо со ссылкой на заказ (ключ в письмо не кладём). С SMTP_HOST в .env письма уйдут по-настоящему.</p>
        </section>
      </div>
    </div>
  );
}

function Card({ title, tag, children }: { title: string; tag?: string; children: React.ReactNode }) {
  return <div className="d-card"><div className="d-card-h"><b>{title}</b>{tag && <span>{tag}</span>}</div>{children}</div>;
}

function HookResult({ r }: { r: Hook | null }) {
  if (!r) return null;
  let txt = r.response;
  try { const j = JSON.parse(r.response); txt = j.result ?? j.detail ?? r.response; } catch { /* как есть */ }
  return <div className={`hook ${r.status < 300 ? (txt === "duplicate" ? "dup" : "ok") : "bad"}`}>HTTP {r.status} · {txt}</div>;
}

function ShopCard() {
  return (
    <Card title="Своя витрина" tag="ЮKassa">
      <p>Каталог → корзина → оплата на странице кассы → возврат на страницу заказа. Ключ уже там.</p>
      <div className="row"><a className="kv-btn sm brass" href="/" target="_blank">Открыть витрину ↗</a></div>
      <p className="tiny">Карта: любая — успех, номер на …0002 — отказ. Повтор уведомления кассы — кнопка в карточке заказа в админке.</p>
    </Card>
  );
}

function WooCard() {
  const [sku, setSku] = useState("STAR-STD");
  const [last, setLast] = useState<{ order: number; url: string } | null>(null);
  const [res, setRes] = useState<Hook | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (f: () => Promise<Hook>) => { setBusy(true); try { setRes(await f()); } catch (e) { setRes({ status: 0, response: (e as Error).message }); } setBusy(false); };
  return (
    <Card title="Магазин на WooCommerce" tag="вебхук order.updated">
      <p>Покупатель платит в WordPress, магазин шлёт подписанный вебхук. После выдачи — заметка покупателю и статус «Выполнен».</p>
      <div className="row">
        <select value={sku} onChange={(e) => setSku(e.target.value)}>{WOO.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <button className="kv-btn sm" disabled={busy} onClick={() => run(async () => { const r = await post<{ order: number; url: string; webhook: Hook }>("/twin/woo/_emu/order", { sku }); setLast(r); return r.webhook; })}>Оплатить заказ</button>
      </div>
      <div className="row">
        <button className="kv-btn sm ghost" disabled={busy || !last} onClick={() => run(() => post<Hook>(`/twin/woo/_emu/redeliver/${last!.order}`))}>Повторить вебхук</button>
        <button className="kv-btn sm ghost" disabled={busy} onClick={() => run(async () => (await post<{ webhook: Hook }>("/twin/woo/_emu/order", { sku, tamper: true })).webhook)}>Подделать подпись</button>
      </div>
      <HookResult r={res} />
      {last && <a className="tiny link" href={last.url} target="_blank">Заказ №{last.order} в WooCommerce ↗</a>}
    </Card>
  );
}

function MarketCard() {
  const [g, setG] = useState(3810021);
  const [r, setR] = useState<{ code: string; inv: number; redirect: string } | null>(null);
  return (
    <Card title="Маркетплейс цифровых товаров" tag="уникальный код">
      <p>Как на Digiseller: покупатель возвращается к продавцу с кодом, мы сверяем его по API, отмечаем доставку и выдаём ключ. Один счёт — одна выдача.</p>
      <div className="row">
        <select value={g} onChange={(e) => setG(Number(e.target.value))}>{MARKET.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <button className="kv-btn sm" onClick={async () => setR(await post("/twin/market/_emu/buy", { id_goods: g }))}>Купить</button>
      </div>
      {r && (
        <div className="mk">
          <div>Счёт <b>{r.inv}</b>, код <code>{r.code}</code></div>
          <a className="kv-btn sm brass" href={r.redirect} target="_blank">Перейти к продавцу ↗</a>
          <span className="tiny">Повторный переход по той же ссылке откроет тот же заказ — второго ключа не будет.</span>
        </div>
      )}
      <a className="tiny link" href="/twin/market/" target="_blank">Витрина маркетплейса ↗</a>
    </Card>
  );
}

function PartnerCard({ ov, onChange }: { ov: Overview | null; onChange: () => void }) {
  const mode = ov?.partner.mode ?? "ok";
  const [ff, setFf] = useState("");
  return (
    <Card title="Партнёрский API подписок" tag={`активаций: ${ov?.partner.activations ?? 0}`}>
      <p>VPN и облако выдаются через API партнёра: повторы с нарастающей паузой, ключ идемпотентности на каждую единицу — двойной активации не будет.</p>
      <div className="modes">
        {Object.entries(MODES).map(([k, [t]]) => (
          <button key={k} className={mode === k ? `on m-${k}` : ""} onClick={async () => { await post("/api/demo/partner-mode", { mode: k }); onChange(); }}>{t}</button>
        ))}
      </div>
      <div className="tiny">{MODES[mode]?.[1]}</div>
      <div className="row">
        <a className="kv-btn sm ghost" href="/p/VPN-30" target="_blank">Купить VPN ↗</a>
        <button className="kv-btn sm ghost" onClick={async () => { const r = await post<{ jobs: number }>("/api/demo/fast-forward"); setFf(`Запущено заданий: ${r.jobs}`); setTimeout(() => setFf(""), 2500); onChange(); }}>Не ждать паузу{ov?.jobs_pending ? ` (${ov.jobs_pending})` : ""}</button>
        {ff && <span className="tiny">{ff}</span>}
      </div>
      <div className="plog">
        {(ov?.partner.log ?? []).slice(0, 6).map((l, i) => (
          <div key={i}><span className="muted">{l.at}</span><b className={l.status < 300 ? "ok" : "bad"}>{l.status || "—"}</b><span>{l.note}</span></div>
        ))}
      </div>
    </Card>
  );
}

function StressCard() {
  const [n, setN] = useState({ orders: 100, keys: 30, duplicates: 20 });
  const [r, setR] = useState<Stress | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  return (
    <Card title="Гонка за ключи" tag="нагрузочный тест">
      <p>Одновременные оплаты на маленький склад плюс повторные уведомления. Проверяем: ни один ключ не ушёл двоим, лишние заказы — в очередь.</p>
      <div className="row nums">
        <label>Оплат<input type="number" min={1} max={200} value={n.orders} onChange={(e) => setN({ ...n, orders: +e.target.value })} /></label>
        <label>Ключей<input type="number" min={1} max={200} value={n.keys} onChange={(e) => setN({ ...n, keys: +e.target.value })} /></label>
        <label>Дублей<input type="number" min={0} max={200} value={n.duplicates} onChange={(e) => setN({ ...n, duplicates: +e.target.value })} /></label>
        <button className="kv-btn sm" disabled={busy} onClick={async () => { setBusy(true); setErr(""); try { setR(await post<Stress>("/api/demo/stress", n)); } catch (e) { setErr((e as Error).message); } setBusy(false); }}>{busy ? <span className="spin" /> : "Запустить"}</button>
      </div>
      {err && <div className="err-box">{err}</div>}
      {r && (
        <div className="stress">
          <div className={`big ${r.double_issued === 0 ? "ok" : "bad"}`}><b>{r.double_issued}</b><span>ключей выдано дважды</span></div>
          <div className="kv"><span>Выдано</span><b>{r.issued} из {r.keys}</b></div>
          <div className="kv"><span>Уникальных</span><b>{r.unique_keys}</b></div>
          <div className="kv"><span>В очереди</span><b>{r.waiting}</b></div>
          <div className="kv"><span>Дубли отсеяны</span><b>{r.paid_calls_duplicate}</b></div>
          <div className="kv"><span>Время</span><b>{(r.ms / 1000).toFixed(2).replace(".", ",")} с</b></div>
          <div className="tiny wide">{r.db}</div>
        </div>
      )}
    </Card>
  );
}

function ResetCard() {
  const [busy, setBusy] = useState(false);
  return (
    <Card title="Начать заново">
      <div className="row">
        <button className="kv-btn sm danger" disabled={busy} onClick={async () => {
          if (!confirm("Сбросить базу, чаты и почту и загрузить демо-данные заново?")) return;
          setBusy(true); await post("/api/demo/reset"); location.reload();
        }}>{busy ? <span className="spin" /> : "Сбросить демо"}</button>
        <span className="tiny">База, склад, чаты бота, письма и состояния двойников.</span>
      </div>
    </Card>
  );
}
