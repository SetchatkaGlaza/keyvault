import { useEffect, useState } from "react";
import { api, post } from "../shared/api";
import { KIND, SOURCE, STATUS, dt, dtSec, money } from "../shared/fmt";
import { Page, go, usePoll } from "./Admin";
import type { AOrder, OrderDetail } from "./types";

export function Orders({ id, initialStatus }: { id: number | null; initialStatus: string }) {
  const [status, setStatus] = useState(initialStatus);
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [qq, setQq] = useState("");
  useEffect(() => { setStatus(initialStatus); }, [initialStatus]);
  useEffect(() => { const t = setTimeout(() => setQq(q), 300); return () => clearTimeout(t); }, [q]);
  const [d] = usePoll<{ orders: AOrder[] }>(`/api/admin/orders?status=${status}&source=${source}&q=${encodeURIComponent(qq)}&limit=200`, 4000);

  return (
    <Page title="Заказы" sub="Все источники в одной ленте. Неоплаченные скрыты — их видно по фильтру «Ждёт оплату».">
      <div className="filters">
        <input className="kv-input" placeholder="Номер, e-mail, имя в Telegram, ID во внешней системе" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="kv-input" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Все статусы</option>
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v.ru}</option>)}
        </select>
        <select className="kv-input" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">Все источники</option>
          {Object.entries(SOURCE).slice(0, 4).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <div className="a-card flush">
        <table className="tbl">
          <thead><tr><th>Заказ</th><th>Оплачен</th><th>Источник</th><th>Покупатель</th><th>Товары</th><th className="r">Сумма</th><th>Статус</th></tr></thead>
          <tbody>
            {d?.orders.map((o) => (
              <tr key={o.id} className={id === o.id ? "sel" : ""} onClick={() => go(`orders/${o.id}`)}>
                <td className="nowrap"><b>{o.number}</b></td>
                <td className="muted nowrap">{dt(o.paid_at ?? o.created_at)}</td>
                <td><span className={`src s-${o.source}`}>{o.source_ru}</span></td>
                <td className="ell">{o.email || o.tg_name || "—"}</td>
                <td className="ell">{o.items.map((i) => `${i.title}${i.qty > 1 ? ` ×${i.qty}` : ""}`).join(", ")}</td>
                <td className="r nowrap">{money(o.amount, o.currency)}</td>
                <td><span className={`pill ${STATUS[o.status]?.tone ?? "muted"}`}>{o.status_ru}</span></td>
              </tr>
            ))}
            {d && d.orders.length === 0 && <tr><td colSpan={7} className="muted empty-row">Ничего не найдено</td></tr>}
          </tbody>
        </table>
        {!d && <div className="a-loading"><span className="spin" /></div>}
      </div>
      {id && <OrderDrawer id={id} onClose={() => go("orders")} />}
    </Page>
  );
}

export const ACTION_RU: Record<string, string> = {
  order_created: "Заказ создан", paid: "Оплата подтверждена", key_issued: "Ключ выдан", api_issued: "Доступ от партнёра получен", file_issued: "Файл выдан",
  delivered: "Заказ выдан", waiting: "Нет ключей — в очередь", manual: "В ручную обработку", revealed: "Покупатель открыл ключ", revealed_again: "Ключ открыт повторно",
  admin_revealed: "Ключ показан менеджеру", refunded: "Возврат", key_returned: "Ключ вернулся на склад", key_burned: "Ключ списан", key_replaced: "Ключ заменён",
  resent: "Уведомления отправлены повторно", manual_issue: "Выдано вручную", partner_retry: "Повтор запроса партнёру", downloaded: "Файл скачан",
  file_uploaded: "Файл товара загружен", job_failed: "Задание не выполнено", keys_imported: "Загружена партия ключей", payment_canceled: "Платёж отменён",
  product_updated: "Товар изменён", product_created: "Товар создан", refund_money: "Деньги возвращены",
};

function OrderDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const [o, reload, err] = usePoll<OrderDetail>(`/api/admin/orders/${id}`, 3000);
  const [msg, setMsg] = useState<{ ok: boolean; t: string } | null>(null);
  const [shown, setShown] = useState<Record<number, string>>({});
  const [manual, setManual] = useState<{ item: number; text: string } | null>(null);
  const [hook, setHook] = useState<number | null>(null);

  useEffect(() => { setMsg(null); setShown({}); setManual(null); }, [id]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [onClose]);

  const act = async (f: () => Promise<unknown>, ok: (r: never) => string) => {
    setMsg(null);
    try { const r = await f(); setMsg({ ok: true, t: ok(r as never) }); reload(); } catch (e) { setMsg({ ok: false, t: (e as Error).message }); }
  };

  return (
    <div className="drawer-bg" onClick={onClose}>
      <aside className="a-drawer" onClick={(e) => e.stopPropagation()}>
        {!o ? <div className="a-loading">{err || <span className="spin" />}</div> : (
          <>
            <div className="dr-head">
              <div>
                <div className="muted tiny">{o.source_ru}{o.external_id && ` · ${o.external_id}`}</div>
                <h2>{o.number} <span className={`pill ${STATUS[o.status]?.tone ?? "muted"}`}>{o.status_ru}</span></h2>
                <div className="muted">{o.email || "—"}{o.tg_name && ` · ${o.tg_name} (Telegram)`} · {money(o.amount, o.currency)}</div>
              </div>
              <button className="x-btn" onClick={onClose} aria-label="Закрыть">✕</button>
            </div>

            <div className="dr-actions">
              {o.status === "manual" && <button className="kv-btn sm brass" onClick={() => act(() => post(`/api/admin/orders/${o.id}/retry-partner`), (r: { retried: number }) => `Запрос партнёру повторён: ${r.retried}`)}>Повторить у партнёра</button>}
              {o.status === "waiting" && <button className="kv-btn sm brass" onClick={() => act(() => post(`/api/admin/orders/${o.id}/fulfill`), (r: { status: string }) => `Статус: ${STATUS[r.status]?.ru ?? r.status}`)}>Выдать со склада</button>}
              {["delivered", "waiting", "refunded"].includes(o.status) && <button className="kv-btn sm ghost" onClick={() => act(() => post(`/api/admin/orders/${o.id}/resend`), () => "Письмо и сообщение поставлены в отправку")}>Отправить повторно</button>}
              {o.url && <a className="kv-btn sm ghost" href={o.url.replace(/^https?:\/\/[^/]+/, "")} target="_blank">Страница покупателя ↗</a>}
              {o.source === "shop" && o.status !== "refunded" && <button className="kv-btn sm ghost" onClick={() => act(() => post(`/api/demo/yookassa-resend/${o.id}`), (r: { shop_response?: { result?: string } }) => `Касса повторила уведомление → ${r.shop_response?.result ?? "ок"}`)}>Повторить вебхук кассы</button>}
              {["delivered", "waiting", "manual"].includes(o.status) && (
                <button className="kv-btn sm danger" onClick={() => {
                  const reason = prompt("Причина возврата (попадёт в журнал заказа):", "по просьбе покупателя");
                  if (reason !== null) act(() => post(`/api/admin/orders/${o.id}/refund`, { reason }), (r: { returned_to_stock: number; burned: number; money: string }) => `${r.money}. На склад: ${r.returned_to_stock}, списано открытых: ${r.burned}`);
                }}>Вернуть деньги</button>
              )}
            </div>
            {msg && <div className={msg.ok ? "ok-box" : "err-box"}>{msg.t}</div>}
            {o.note && <div className="note">Комментарий: {o.note}</div>}

            <h3>Товары и выдачи</h3>
            {o.items.map((it) => {
              const dels = o.deliveries.filter((d) => d.item_id === it.id);
              const left = it.qty - it.issued;
              return (
                <div className="dr-item" key={it.id}>
                  <div className="dr-item-h"><b>{it.title}{it.qty > 1 && ` × ${it.qty}`}</b><span className="muted">{KIND[it.kind].label}{it.account && ` · аккаунт ${it.account}`} · {money(it.price, o.currency)}</span></div>
                  {dels.map((d) => (
                    <div className={`dr-del st-${d.status}`} key={d.id}>
                      <code>{shown[d.id] ?? (d.hint || (d.kind === "file" ? "файл" : "данные доступа"))}</code>
                      <span className="tiny muted">
                        {({ issued: "выдан", burned: "списан", returned: "возвращён" } as Record<string, string>)[d.status] ?? d.status}
                        {d.revealed_at ? ` · открыт ${dt(d.revealed_at)}${d.reveal_count > 1 ? ` (${d.reveal_count}×)` : ""}` : d.kind !== "file" ? " · не открыт" : ""}
                        {d.kind === "file" && ` · скачан ${d.downloads}×`}
                      </span>
                      <span className="dr-del-a">
                        {d.kind !== "file" && shown[d.id] === undefined && <button onClick={async () => { const r = await post<{ value: string }>(`/api/admin/deliveries/${d.id}/reveal`); setShown((s) => ({ ...s, [d.id]: r.value })); reload(); }}>показать</button>}
                        {d.kind === "key" && d.status === "issued" && o.status !== "refunded" && <button onClick={() => {
                          const reason = prompt("Почему меняем ключ? (старый будет списан)", "ключ уже активирован");
                          if (reason !== null) act(() => post(`/api/admin/deliveries/${d.id}/replace`, { reason }), () => "Ключ заменён, покупатель получит уведомление");
                        }}>заменить</button>}
                      </span>
                    </div>
                  ))}
                  {left > 0 && o.status !== "refunded" && o.status !== "created" && (
                    manual?.item === it.id ? (
                      <div className="manual">
                        <textarea className="kv-input" rows={3} placeholder={it.kind === "key" ? "Ключ" : "Данные доступа: логин, код, ссылка…"} value={manual.text} onChange={(e) => setManual({ item: it.id, text: e.target.value })} />
                        <div className="row">
                          <button className="kv-btn sm" onClick={() => act(() => post(`/api/admin/items/${it.id}/manual`, { content: manual.text }), () => "Выдано вручную, покупатель уведомлён").then(() => setManual(null))}>Выдать</button>
                          <button className="kv-btn sm ghost" onClick={() => setManual(null)}>Отмена</button>
                        </div>
                      </div>
                    ) : <div className="dr-pending">Не выдано: {left} <button className="link-btn" onClick={() => setManual({ item: it.id, text: "" })}>выдать вручную</button></div>
                  )}
                </div>
              );
            })}

            <h3>Уведомления и фоновые задания</h3>
            <div className="mini-tbl">
              {o.jobs.map((j) => (
                <div key={j.id}><span className={`dot ${j.status}`} /><b>{JOB_RU[j.kind] ?? j.kind}</b><span className="muted">{({ done: "готово", pending: "в очереди", running: "выполняется", failed: "ошибка" } as Record<string, string>)[j.status] ?? j.status}{j.attempts > 1 ? ` · попыток ${j.attempts}/${j.max}` : ""}</span>{j.last_error && <span className="err-t">{j.last_error}</span>}</div>
              ))}
              {o.mails.map((m) => <div key={`m${m.id}`}><span className="dot done" /><b>Письмо</b><span className="muted">«{m.subject}» → {m.to}</span><a href={`/api/demo/mail/${m.id}`} target="_blank">открыть</a></div>)}
            </div>

            {o.webhooks.length > 0 && <>
              <h3>Входящие уведомления</h3>
              <div className="mini-tbl">
                {o.webhooks.map((h) => (
                  <div key={h.id} className="clickable" onClick={() => setHook(hook === h.id ? null : h.id)}>
                    <span className={`dot ${h.result === "processed" ? "done" : h.result === "duplicate" ? "pending" : "failed"}`} />
                    <b>{h.source} · {h.event}</b><span className="muted">{dtSec(h.at)} · {SIG_RU[h.signature] ?? h.signature} · {RESULT_RU[h.result] ?? h.result}</span><span className="muted">{h.detail}</span>
                  </div>
                ))}
              </div>
            </>}

            <h3>Журнал заказа</h3>
            <ol className="timeline">
              {o.audit.map((a, i) => (
                <li key={i}><span className="muted nowrap">{dtSec(a.at)}</span><b>{ACTION_RU[a.action] ?? a.action}</b><span className="muted">{a.actor}{a.detail && ` · ${a.detail}`}{a.ip && ` · ${a.ip}`}</span></li>
              ))}
            </ol>
          </>
        )}
      </aside>
    </div>
  );
}

export const JOB_RU: Record<string, string> = { partner: "Партнёрский API", email: "Письмо", tg: "Сообщение в Telegram", woo_note: "Заметка в WooCommerce", market_ack: "Отметка доставки на маркетплейсе", alert: "Алерт менеджеру" };
export const SIG_RU: Record<string, string> = { ok: "подпись верна", bad: "подпись неверна", api: "сверено по API", none: "без подписи", redirect: "переход покупателя" };
export const RESULT_RU: Record<string, string> = { processed: "принят", duplicate: "дубль", rejected: "отклонён", ignored: "пропущен", error: "ошибка" };

export function Json({ v }: { v: unknown }) {
  return <pre className="json">{JSON.stringify(v, null, 2)}</pre>;
}
export { api };
