import { useRef, useState } from "react";
import { api } from "../shared/api";
import { BUILTIN_COVERS, Cover } from "../shared/Cover";
import { KIND, bytes, dt, money, num } from "../shared/fmt";
import { Page, go, usePoll } from "./Admin";
import type { AKey, AProduct, Batch } from "./types";

export function Stock({ id }: { id: number | null }) {
  const [d, reload] = usePoll<{ products: AProduct[] }>("/api/admin/products", 5000);
  const ps = d?.products.filter((p) => !p.sku.startsWith("STRESS-")) ?? [];
  const totalFree = ps.filter((p) => p.kind === "key").reduce((s, p) => s + p.free, 0);
  const cur = ps.find((p) => p.id === id) ?? null;
  const [creating, setCreating] = useState(false);
  return (
    <Page title="Склад" sub={`Ключи хранятся в базе зашифрованными (Fernet), в интерфейсе — только маски. Свободных ключей: ${num(totalFree)}.`}
      actions={<button className="kv-btn sm brass" onClick={() => setCreating(true)}>+ Новый товар</button>}>
      <div className="a-card flush">
        <table className="tbl">
          <thead><tr><th></th><th>Товар</th><th>Тип</th><th className="r">Цена</th><th style={{ width: "30%" }}>Остаток</th><th className="r">Продано</th><th>Порог алерта</th></tr></thead>
          <tbody>
            {ps.map((p) => {
              const low = p.kind === "key" && p.free < p.low_stock;
              const total = p.free + p.issued + p.burned;
              return (
                <tr key={p.id} className={id === p.id ? "sel" : ""} onClick={() => go(`stock/${p.id}`)}>
                  <td className="cov"><Cover cover={p.cover} className="tcover" /></td>
                  <td><b>{p.title}</b><div className="muted tiny">{p.sku}{!p.active && " · скрыт с витрины"}</div></td>
                  <td><span className={`kchip k-${p.kind}`}>{KIND[p.kind].short}</span></td>
                  <td className="r nowrap">{money(p.price)}{p.stars > 0 && <div className="muted tiny">{p.stars} ⭐</div>}</td>
                  <td>
                    {p.kind === "key" ? (
                      <div className="stockbar">
                        <div className="bar"><i className={p.free === 0 ? "bad" : low ? "warn" : "ok"} style={{ width: `${total ? (p.free / total) * 100 : 0}%` }} /></div>
                        <span className={p.free === 0 ? "t-bad" : low ? "t-warn" : ""}><b>{p.free}</b> своб. · {p.issued} выдано{p.burned ? ` · ${p.burned} спис.` : ""}</span>
                      </div>
                    ) : p.kind === "api" ? <span className="muted">по API партнёра · план {p.partner_plan}</span>
                      : <span className="muted">{p.file_name ? `${p.file_name} · ${bytes(p.file_size)}` : "файл не загружен"}</span>}
                  </td>
                  <td className="r">{num(p.sold)}</td>
                  <td>{p.kind === "key" ? `< ${p.low_stock}` : "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!d && <div className="a-loading"><span className="spin" /></div>}
      </div>
      {cur && <ProductDrawer key={cur.id} p={cur} onClose={() => go("stock")} onChange={reload} />}
      {creating && <NewProduct onClose={() => setCreating(false)} onCreated={(pid) => { setCreating(false); reload(); go(`stock/${pid}`); }} />}
    </Page>
  );
}

type Upload = { batch_id: number; added: number; duplicates: number; invalid: number; delivered_waiting: number };

function ProductDrawer({ p, onClose, onChange }: { p: AProduct; onClose: () => void; onChange: () => void }) {
  const [filter, setFilter] = useState("free");
  const [keys, reloadKeys] = usePoll<{ keys: AKey[]; batches: Batch[] }>(p.kind === "key" ? `/api/admin/products/${p.id}/keys?status=${filter}&limit=100` : "", 0);
  const [text, setText] = useState("");
  const [supplier, setSupplier] = useState("");
  const [cost, setCost] = useState("");
  const [res, setRes] = useState<{ ok: boolean; t: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const [edit, setEdit] = useState({ price: p.price, stars: p.stars, low_stock: p.low_stock, active: p.active, market_id: p.market_id,
    partner_plan: p.partner_plan, ask_account: p.ask_account, instruction: p.instruction });

  const upload = async () => {
    const f = file.current?.files?.[0];
    if (!f && !text.trim()) { setRes({ ok: false, t: "Вставьте ключи или выберите файл" }); return; }
    const fd = new FormData();
    if (f) fd.append("file", f); else fd.append("text", text);
    fd.append("supplier", supplier); fd.append("cost", String(Number(cost) || 0));
    setBusy(true); setRes(null);
    try {
      const r = await api<Upload>(`/api/admin/products/${p.id}/keys`, { method: "POST", body: fd });
      setRes({ ok: true, t: `Добавлено ${r.added}, дублей отброшено ${r.duplicates}, мусора ${r.invalid}.${r.delivered_waiting ? ` Сразу выдано ждавшим заказам: ${r.delivered_waiting}.` : ""}` });
      setText(""); if (file.current) file.current.value = "";
      onChange(); reloadKeys();
    } catch (e) { setRes({ ok: false, t: (e as Error).message }); }
    setBusy(false);
  };
  const uploadFile = async () => {
    const f = file.current?.files?.[0];
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    setBusy(true); setRes(null);
    try { await api(`/api/admin/products/${p.id}/file`, { method: "POST", body: fd }); setRes({ ok: true, t: `Файл «${f.name}» загружен в приватное хранилище` }); onChange(); }
    catch (e) { setRes({ ok: false, t: (e as Error).message }); }
    setBusy(false);
  };
  const coverIn = useRef<HTMLInputElement>(null);
  const setCover = async (cover: string) => {
    try { await api(`/api/admin/products/${p.id}`, { method: "PATCH", json: { cover } }); setRes({ ok: true, t: "Обложка изменена" }); onChange(); }
    catch (e) { setRes({ ok: false, t: (e as Error).message }); }
  };
  const uploadCover = async () => {
    const f = coverIn.current?.files?.[0];
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    setBusy(true); setRes(null);
    try { await api(`/api/admin/products/${p.id}/cover`, { method: "POST", body: fd }); setRes({ ok: true, t: `Обложка «${f.name}» загружена` }); onChange(); }
    catch (e) { setRes({ ok: false, t: (e as Error).message }); }
    if (coverIn.current) coverIn.current.value = "";
    setBusy(false);
  };
  const save = async () => {
    try { await api(`/api/admin/products/${p.id}`, { method: "PATCH", json: edit }); setRes({ ok: true, t: "Сохранено" }); onChange(); }
    catch (e) { setRes({ ok: false, t: (e as Error).message }); }
  };

  return (
    <div className="drawer-bg" onClick={onClose}>
      <aside className="a-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="dr-head">
          <div className="dr-prod"><Cover cover={p.cover} className="dcover" /><div><div className="muted tiny">{p.sku} · {KIND[p.kind].label}</div><h2>{p.title}</h2><div className="muted">{p.subtitle}</div></div></div>
          <button className="x-btn" onClick={onClose} aria-label="Закрыть">✕</button>
        </div>

        <div className="edit-row">
          <label>Цена, ₽<input className="kv-input" type="number" value={edit.price} onChange={(e) => setEdit({ ...edit, price: +e.target.value })} /></label>
          <label>Звёзды<input className="kv-input" type="number" value={edit.stars} onChange={(e) => setEdit({ ...edit, stars: +e.target.value })} /></label>
          {p.kind === "key" && <label>Алерт, если меньше<input className="kv-input" type="number" value={edit.low_stock} onChange={(e) => setEdit({ ...edit, low_stock: +e.target.value })} /></label>}
          <label className="chk"><input type="checkbox" checked={edit.active} onChange={(e) => setEdit({ ...edit, active: e.target.checked })} /> на витрине</label>
          <button className="kv-btn sm" onClick={save}>Сохранить</button>
        </div>
        <p className="muted tiny">Звёзды = 0 — товар не продаётся в Telegram-боте. WooCommerce сопоставляется по артикулу <code>{p.sku}</code>.</p>
        <div className="edit-row">
          {p.kind !== "api" && <label>ID на маркетплейсе<input className="kv-input" type="number" value={edit.market_id || ""} placeholder="—" onChange={(e) => setEdit({ ...edit, market_id: +e.target.value })} /></label>}
          {p.kind === "api" && <label>План у партнёра<input className="kv-input wide" value={edit.partner_plan} onChange={(e) => setEdit({ ...edit, partner_plan: e.target.value })} /></label>}
          {p.kind === "api" && <label className="chk"><input type="checkbox" checked={edit.ask_account} onChange={(e) => setEdit({ ...edit, ask_account: e.target.checked })} /> спросить e-mail аккаунта</label>}
          <label className="grow">Инструкция покупателю (уходит вместе с товаром)<textarea className="kv-input" rows={2} value={edit.instruction} onChange={(e) => setEdit({ ...edit, instruction: e.target.value })} /></label>
        </div>

        {res && <div className={res.ok ? "ok-box" : "err-box"}>{res.t}</div>}

        {p.kind === "key" && <>
          <h3>Загрузить партию</h3>
          <div className="upload">
            <textarea className="kv-input mono" rows={5} placeholder={"По ключу в строке, или CSV с колонкой key.\nДубли (в том числе с другим регистром и дефисами) отбросим."} value={text} onChange={(e) => setText(e.target.value)} />
            <div className="row">
              <input ref={file} type="file" accept=".csv,.txt,text/plain,text/csv" />
              <input className="kv-input sm" placeholder="Поставщик" value={supplier} onChange={(e) => setSupplier(e.target.value)} />
              <input className="kv-input sm num" placeholder="Закупка, ₽" value={cost} onChange={(e) => setCost(e.target.value)} />
              <button className="kv-btn sm brass" disabled={busy} onClick={upload}>{busy ? <span className="spin" /> : "Загрузить"}</button>
            </div>
          </div>

          <h3>Ключи</h3>
          <div className="seg">
            {[["free", `Свободные · ${p.free}`], ["issued", `Выданные · ${p.issued}`], ["burned", `Списанные · ${p.burned}`]].map(([k, t]) => (
              <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{t}</button>
            ))}
          </div>
          <div className="mini-tbl keys">
            {keys?.keys.map((k) => (
              <div key={k.id}>
                <code>{k.hint}</code>
                <span className="muted">{k.status === "free" ? `добавлен ${dt(k.added_at)}` : k.order ? `${k.order} · ${dt(k.issued_at)}` : dt(k.issued_at)}</span>
                {k.status === "free" && <button className="link-btn" onClick={async () => { if (confirm(`Списать ключ ${k.hint}? Он больше не будет выдаваться.`)) { await api(`/api/admin/keys/${k.id}/burn`, { method: "POST" }); reloadKeys(); onChange(); } }}>списать</button>}
              </div>
            ))}
            {keys && keys.keys.length === 0 && <div className="muted">Пусто</div>}
          </div>

          <h3>Партии</h3>
          <div className="mini-tbl">
            {keys?.batches.map((b) => (
              <div key={b.id}><b>{b.filename}</b><span className="muted">{dt(b.created_at)} · {b.supplier || "—"}{b.cost ? ` · ${money(b.cost)}/шт` : ""} · {b.actor}</span><span>+{b.added}{b.duplicates ? `, дублей ${b.duplicates}` : ""}{b.invalid ? `, мусора ${b.invalid}` : ""}</span></div>
            ))}
          </div>
        </>}

        {p.kind === "file" && <>
          <h3>Файл товара</h3>
          <p>{p.file_name ? <><b>{p.file_name}</b> · {bytes(p.file_size)}</> : "Файл не загружен"}. Хранится в приватном бакете S3; покупатель получает подписанную ссылку на 60 минут.</p>
          <div className="row"><input ref={file} type="file" /><button className="kv-btn sm brass" disabled={busy} onClick={uploadFile}>Заменить файл</button></div>
        </>}

        {p.kind === "api" && <>
          <h3>Партнёрский API</h3>
          <p>План <code>{p.partner_plan}</code>{p.ask_account && " · при покупке спрашиваем e-mail аккаунта"}. Запрос с ключом идемпотентности, повторы с нарастающей паузой (PARTNER_BACKOFF в .env); при отказе — ручная обработка и алерт менеджеру.</p>
        </>}

        <h3>Обложка</h3>
        <div className="cover-pick">
          {BUILTIN_COVERS.map((c) => (
            <button key={c} className={p.cover === c ? "on" : ""} onClick={() => setCover(c)} title={c}><Cover cover={c} /></button>
          ))}
          {p.cover.startsWith("/api/media/") && <button className="on" title="своя"><Cover cover={p.cover} /></button>}
        </div>
        <div className="row"><input ref={coverIn} type="file" accept="image/jpeg,image/png,image/webp" /><button className="kv-btn sm" disabled={busy} onClick={uploadCover}>Загрузить свою</button><span className="muted tiny">JPEG, PNG или WebP до 5 МБ, лучше 16:10</span></div>

      </aside>
    </div>
  );
}

const KINDS: [string, string, string][] = [
  ["key", "Ключ со склада", "игры, программы, подарочные карты"],
  ["api", "Через API партнёра", "подписки, VPN, доступы"],
  ["file", "Файл", "шаблоны, пресеты, курсы"],
];

function NewProduct({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const [f, setF] = useState({ sku: "", title: "", subtitle: "", kind: "key", price: "", stars: "", partner_plan: "", ask_account: false, market_id: "", instruction: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string | boolean) => setF({ ...f, [k]: v });
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      const p = await api<AProduct>("/api/admin/products", { method: "POST", json: {
        sku: f.sku, title: f.title, subtitle: f.subtitle, kind: f.kind, price: Number(f.price) || 0, stars: Number(f.stars) || 0,
        instruction: f.instruction, market_id: Number(f.market_id) || 0,
        ...(f.kind === "api" ? { partner_plan: f.partner_plan, ask_account: f.ask_account } : {}),
      } });
      onCreated(p.id);
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  return (
    <div className="drawer-bg" onClick={onClose}>
      <aside className="a-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="dr-head"><div><div className="muted tiny">Склад</div><h2>Новый товар</h2></div><button className="x-btn" onClick={onClose} aria-label="Закрыть">✕</button></div>
        <h3>Как выдаём</h3>
        <div className="kind-pick">
          {KINDS.map(([k, t, d]) => (
            <button key={k} className={f.kind === k ? "on" : ""} onClick={() => set("kind", k)}><img src={`/brand/ic-${k}-128.png`} alt="" /><b>{t}</b><span>{d}</span></button>
          ))}
        </div>
        <div className="form-grid">
          <label>Артикул<input className="kv-input" value={f.sku} placeholder="GAME-01" onChange={(e) => set("sku", e.target.value.toUpperCase())} /><span>как в WooCommerce: по нему сопоставляются заказы</span></label>
          <label>Название<input className="kv-input" value={f.title} onChange={(e) => set("title", e.target.value)} /></label>
          <label className="full">Подзаголовок<input className="kv-input" value={f.subtitle} placeholder={({ key: "Ключ активации · стандартное издание", api: "Подписка на 90 дней · активация на ваш аккаунт", file: "Шаблон Excel · 12 листов" } as Record<string, string>)[f.kind]} onChange={(e) => set("subtitle", e.target.value)} /></label>
          <label>Цена, ₽<input className="kv-input" type="number" value={f.price} onChange={(e) => set("price", e.target.value)} /></label>
          <label>Звёзды<input className="kv-input" type="number" value={f.stars} placeholder="0 — не продаётся в боте" onChange={(e) => set("stars", e.target.value)} /></label>
          {f.kind === "api" ? <>
            <label>План у партнёра<input className="kv-input" value={f.partner_plan} placeholder="vpn-30" onChange={(e) => set("partner_plan", e.target.value)} /></label>
            <label className="chk"><input type="checkbox" checked={f.ask_account} onChange={(e) => set("ask_account", e.target.checked)} /> спросить e-mail аккаунта при покупке</label>
          </> : <label>ID на маркетплейсе<input className="kv-input" type="number" value={f.market_id} placeholder="необязательно" onChange={(e) => set("market_id", e.target.value)} /></label>}
          <label className="full">Инструкция покупателю<textarea className="kv-input" rows={3} value={f.instruction} placeholder="Как активировать или чем открыть: уходит покупателю вместе с товаром" onChange={(e) => set("instruction", e.target.value)} /></label>
        </div>
        {err && <div className="err-box">{err}</div>}
        <div className="row" style={{ marginTop: 14 }}>
          <button className="kv-btn brass" disabled={busy || !f.sku || !f.title || !f.price} onClick={submit}>{busy ? <span className="spin" /> : "Создать"}</button>
          <span className="muted tiny">Товар появится скрытым. Загрузите ключи или файл и включите «на витрине».</span>
        </div>
      </aside>
    </div>
  );
}
