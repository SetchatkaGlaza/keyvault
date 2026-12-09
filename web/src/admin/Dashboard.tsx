import { STATUS, SOURCE, money, num } from "../shared/fmt";
import { Page, usePoll } from "./Admin";
import type { Summary } from "./types";

const SRC: [keyof Summary["chart"][number], string, string][] = [["shop", "Витрина · ЮKassa", "#10151f"], ["woo", "WooCommerce", "#7f54b3"], ["market", "Маркетплейс", "#2f62c9"]];

export function Dashboard() {
  const [s] = usePoll<Summary>("/api/admin/summary", 5000);
  if (!s) return <Page title="Сводка"><div className="a-loading"><span className="spin" /></div></Page>;
  const hooks = s.webhooks_24h;
  return (
    <Page title="Сводка" sub="Продажи, скорость выдачи и всё, что требует внимания">
      <div className="kpis">
        <Kpi label="Заказов сегодня" value={num(s.today.orders)} />
        <Kpi label="Выручка сегодня" value={money(s.today.revenue)} sub={s.today.stars ? `+ ${num(s.today.stars)} ⭐` : undefined} />
        <Kpi label="Выдача: медиана" value={s.speed_median != null ? `${String(s.speed_median).replace(".", ",")} с` : "—"} sub={s.speed_p95 != null ? `95% заказов — быстрее ${String(s.speed_p95).replace(".", ",")} с` : undefined} />
        <Kpi label="Ручная обработка" value={num(s.manual)} tone={s.manual ? "bad" : "ok"} href="#/orders?status=manual" />
        <Kpi label="Ждут поступления" value={num(s.waiting)} tone={s.waiting ? "warn" : "ok"} href="#/orders?status=waiting" />
        <Kpi label="Вебхуки за 24 ч" value={num((hooks.processed ?? 0) + (hooks.duplicate ?? 0) + (hooks.rejected ?? 0))}
             sub={`${hooks.processed ?? 0} принято · ${hooks.duplicate ?? 0} дублей · ${hooks.rejected ?? 0} отклонено`} href="#/webhooks" />
      </div>

      <div className="a-two">
        <section className="a-card">
          <div className="a-card-h"><b>Выручка за 14 дней, ₽</b><div className="legend">{SRC.map(([k, t, c]) => <span key={k}><i style={{ background: c }} />{t}</span>)}</div></div>
          <Chart data={s.chart} />
        </section>
        <section className="a-card">
          <div className="a-card-h"><b>Склад: заканчивается</b><a href="#/stock">весь склад →</a></div>
          {s.low_stock.length === 0 && <div className="muted">Всё в норме.</div>}
          {s.low_stock.map((l) => (
            <a className="low" key={l.id} href={`#/stock/${l.id}`}>
              <div><b>{l.title}</b><span className={l.free === 0 ? "bad" : "warn"}>{l.free === 0 ? "закончился" : `осталось ${l.free}`}</span></div>
              <div className="bar"><i style={{ width: `${Math.min(100, (l.free / Math.max(l.threshold, 1)) * 100)}%` }} className={l.free === 0 ? "bad" : "warn"} /></div>
              <span className="muted tiny">порог алерта — {l.threshold}</span>
            </a>
          ))}
          <div className="a-card-h mt"><b>Заказы по статусам</b></div>
          <div className="stat-list">
            {Object.entries(s.statuses).map(([k, v]) => (
              <a key={k} href={`#/orders?status=${k}`}><span className={`pill ${STATUS[k]?.tone ?? "muted"}`}>{STATUS[k]?.ru ?? k}</span><b>{num(v)}</b></a>
            ))}
          </div>
          {s.failed_jobs > 0 && <a className="alert-line" href="#/jobs">⚠ Заданий с ошибкой: {s.failed_jobs} — посмотреть</a>}
        </section>
      </div>
      <p className="muted tiny">Источники: {Object.values(SOURCE).slice(0, 4).join(" · ")}. Оплаты звёздами (⭐ над столбцом) считаются отдельно от рублей.</p>
    </Page>
  );
}

function Kpi({ label, value, sub, tone, href }: { label: string; value: string; sub?: string; tone?: "ok" | "warn" | "bad"; href?: string }) {
  const body = <><span className="k-label">{label}</span><b className={tone ? `t-${tone}` : ""}>{value}</b>{sub && <span className="k-sub">{sub}</span>}</>;
  return href ? <a className="kpi" href={href}>{body}</a> : <div className="kpi">{body}</div>;
}

function Chart({ data }: { data: Summary["chart"] }) {
  const W = 640, H = 220, P = 28;
  const tot = data.map((d) => SRC.reduce((s, [k]) => s + (d[k] as number), 0));
  const raw = Math.max(1000, ...tot);
  const mag = 10 ** Math.floor(Math.log10(raw / 4));
  const stepV = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((v) => v * 4 >= raw) ?? mag * 10;
  const max = stepV * 4;
  const step = (W - P) / data.length;
  const bw = Math.max(8, step * 0.62);
  const ticks = [0, 1, 2, 3, 4].map((i) => i * stepV);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H + 24}`} role="img" aria-label="Выручка по дням">
      {ticks.map((t) => {
        const y = H - (t / max) * (H - 10);
        return <g key={t}><line x1={P} x2={W} y1={y} y2={y} stroke="#ece8df" /><text x={P - 4} y={y + 4} fontSize="10" textAnchor="end" fill="#8a8e96">{t >= 1000 ? `${String(t / 1000).replace(".", ",")}к` : t}</text></g>;
      })}
      {data.map((d, i) => {
        let y = H;
        const x = P + i * step + (step - bw) / 2;
        return (
          <g key={d.date}>
            <title>{`${d.date}: ${money(tot[i])}${d.telegram_stars ? ` + ${d.telegram_stars} ⭐` : ""}`}</title>
            {SRC.map(([k, , c]) => {
              const h = ((d[k] as number) / max) * (H - 10);
              y -= h;
              return h > 0 ? <rect key={k} x={x} y={y} width={bw} height={h} fill={c} rx="2" /> : null;
            })}
            {d.telegram_stars > 0 && <text x={x + bw / 2} y={y - 4} fontSize="10" textAnchor="middle">⭐</text>}
            <text x={x + bw / 2} y={H + 16} fontSize="10" textAnchor="middle" fill="#8a8e96">{d.date.slice(8)}</text>
          </g>
        );
      })}
    </svg>
  );
}
