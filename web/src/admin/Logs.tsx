import { Fragment, useState } from "react";
import { dtSec } from "../shared/fmt";
import { Page, go, usePoll } from "./Admin";
import { ACTION_RU, JOB_RU, Json, RESULT_RU, SIG_RU } from "./Orders";
import type { AAudit, AHook, AJob } from "./types";

const SRC_RU: Record<string, string> = { yookassa: "ЮKassa", woo: "WooCommerce", market: "Маркетплейс", telegram: "Telegram" };

export function Webhooks() {
  const [source, setSource] = useState("");
  const [result, setResult] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [d] = usePoll<{ events: AHook[] }>(`/api/admin/webhooks?source=${source}&result=${result}&limit=200`, 4000);
  return (
    <Page title="Вебхуки" sub="Каждое входящее уведомление: проверка подписи, результат, время обработки и тело запроса.">
      <div className="filters">
        <select className="kv-input" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">Все источники</option>{Object.entries(SRC_RU).slice(0, 3).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select className="kv-input" value={result} onChange={(e) => setResult(e.target.value)}>
          <option value="">Любой результат</option>{Object.entries(RESULT_RU).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <div className="a-card flush">
        <table className="tbl">
          <thead><tr><th>Время</th><th>Источник</th><th>Событие</th><th>Проверка</th><th>Результат</th><th className="r">HTTP</th><th className="r">мс</th><th>Детали</th></tr></thead>
          <tbody>
            {d?.events.map((h) => (
              <Fragment key={h.id}>
                <tr onClick={() => setOpen(open === h.id ? null : h.id)} className={open === h.id ? "sel" : ""}>
                  <td className="nowrap muted">{dtSec(h.at)}</td>
                  <td>{SRC_RU[h.source] ?? h.source}</td>
                  <td className="mono small">{h.event}</td>
                  <td><span className={`sig s-${h.signature}`}>{SIG_RU[h.signature] ?? h.signature}</span></td>
                  <td><span className={`pill ${h.result === "processed" ? "ok" : h.result === "duplicate" ? "wait" : h.result === "ignored" ? "muted" : "bad"}`}>{RESULT_RU[h.result] ?? h.result}</span></td>
                  <td className="r mono">{h.http_status}</td>
                  <td className="r mono">{h.ms}</td>
                  <td className="ell">{h.order_id ? <a href={`#/orders/${h.order_id}`} onClick={(e) => { e.stopPropagation(); go(`orders/${h.order_id}`); }}>заказ</a> : null} {h.detail}</td>
                </tr>
                {open === h.id && <tr className="body-row"><td colSpan={8}><div className="muted tiny">IP {h.ip || "—"} · внешний ID {h.external_id || "—"}</div><Json v={h.body} /></td></tr>}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  );
}

export function Jobs() {
  const [status, setStatus] = useState("");
  const [d] = usePoll<{ jobs: AJob[] }>(`/api/admin/jobs?status=${status}`, 3000);
  return (
    <Page title="Задания" sub="Очередь исходящих действий (outbox): письма, сообщения бота, партнёрский API, заметки в WooCommerce, отметки на маркетплейсе. Ошибка — повтор с паузой.">
      <div className="filters">
        <select className="kv-input" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Все</option><option value="pending">В очереди</option><option value="running">Выполняются</option><option value="done">Готово</option><option value="failed">С ошибкой</option>
        </select>
      </div>
      <div className="a-card flush">
        <table className="tbl">
          <thead><tr><th>#</th><th>Задание</th><th>Заказ</th><th>Статус</th><th className="r">Попытки</th><th>Следующий запуск</th><th>Последняя ошибка</th></tr></thead>
          <tbody>
            {d?.jobs.map((j) => (
              <tr key={j.id} onClick={() => j.order_id && go(`orders/${j.order_id}`)}>
                <td className="muted mono">{j.id}</td>
                <td>{JOB_RU[j.kind] ?? j.kind}</td>
                <td>{j.order ?? "—"}</td>
                <td><span className={`pill ${({ done: "ok", pending: "wait", running: "wait", failed: "bad" } as Record<string, string>)[j.status] ?? "muted"}`}>{({ done: "готово", pending: "в очереди", running: "выполняется", failed: "ошибка" } as Record<string, string>)[j.status] ?? j.status}</span></td>
                <td className="r mono">{j.attempts}/{j.max}</td>
                <td className="muted nowrap">{j.status === "pending" ? dtSec(j.next_run_at) : "—"}</td>
                <td className="ell err-t">{j.last_error}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  );
}

export function Audit() {
  const [d] = usePoll<{ audit: AAudit[] }>("/api/admin/audit?limit=300", 5000);
  return (
    <Page title="Журнал" sub="Кто и когда выдал, показал, заменил или вернул ключ. Записи не редактируются.">
      <div className="a-card flush">
        <table className="tbl">
          <thead><tr><th>Время</th><th>Кто</th><th>Действие</th><th>Заказ</th><th>Детали</th><th>IP</th></tr></thead>
          <tbody>
            {d?.audit.map((a) => (
              <tr key={a.id} onClick={() => a.order_id && go(`orders/${a.order_id}`)}>
                <td className="nowrap muted">{dtSec(a.at)}</td>
                <td>{a.actor}</td>
                <td>{ACTION_RU[a.action] ?? a.action}</td>
                <td>{a.order ?? "—"}</td>
                <td className="ell">{a.detail}</td>
                <td className="mono small muted">{a.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  );
}
