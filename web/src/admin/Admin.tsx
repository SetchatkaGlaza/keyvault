import { useEffect, useState } from "react";
import { ApiError, api } from "../shared/api";
import { Dashboard } from "./Dashboard";
import { Orders } from "./Orders";
import { Stock } from "./Stock";
import { Audit, Jobs, Webhooks } from "./Logs";

const NAV: [string, string, string][] = [
  ["", "Сводка", "◎"], ["orders", "Заказы", "▤"], ["stock", "Склад", "▦"], ["webhooks", "Вебхуки", "⇄"], ["jobs", "Задания", "↻"], ["audit", "Журнал", "≣"],
];

function useHash() {
  const [h, setH] = useState(location.hash.replace(/^#\/?/, ""));
  useEffect(() => {
    const f = () => setH(location.hash.replace(/^#\/?/, ""));
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  return h;
}
export const go = (path: string) => { location.hash = `#/${path}`; };

export function Admin() {
  const hash = useHash();
  const [me, setMe] = useState<string | null>(null);
  const [need, setNeed] = useState<"" | "login" | "off">("");
  const [path, qs = ""] = hash.split("?");
  const [section, ...rest] = path.split("/");
  const arg = rest.join("/");
  const query = new URLSearchParams(qs);

  const check = () => api<{ name: string }>("/api/admin/me").then((d) => { setMe(d.name); setNeed(""); }).catch((e) => {
    if (e instanceof ApiError && e.status === 401) setNeed("login");
    else if (e instanceof ApiError && e.status === 503) setNeed("off");
  });
  useEffect(() => { check(); }, []);

  if (need) return <Login off={need === "off"} onDone={check} />;
  if (!me) return <div className="a-loading"><span className="spin" /></div>;

  return (
    <div className="admin">
      <aside className="a-side">
        <a className="a-logo" href="#/"><img src="/brand/logo-64.png" alt="" /><div><b>Ключница</b><em>админка</em></div></a>
        <nav>
          {NAV.map(([k, t, ic]) => <a key={k} href={`#/${k}`} className={section === k ? "on" : ""}><i>{ic}</i>{t}</a>)}
        </nav>
        <div className="a-side-foot">
          <a href="/api/admin/export/deliveries.csv" onClick={(e) => { if (localStorage.getItem("kv_admin_token")) { e.preventDefault(); download(); } }}>⬇ Выгрузка выдач, CSV</a>
          <a href="/" target="_blank">Витрина ↗</a>
          <a href="/demo/" target="_blank">Пульт демо ↗</a>
          <div className="a-me">{me}{localStorage.getItem("kv_admin_token") && <button onClick={() => { localStorage.removeItem("kv_admin_token"); location.reload(); }}>выйти</button>}</div>
        </div>
      </aside>
      <main className="a-main">
        {section === "" && <Dashboard />}
        {section === "orders" && <Orders id={arg ? Number(arg) : null} initialStatus={query.get("status") ?? ""} />}
        {section === "stock" && <Stock id={arg ? Number(arg) : null} />}
        {section === "webhooks" && <Webhooks />}
        {section === "jobs" && <Jobs />}
        {section === "audit" && <Audit />}
      </main>
    </div>
  );
}

async function download() {
  const r = await fetch("/api/admin/export/deliveries.csv", { headers: { Authorization: `Bearer ${localStorage.getItem("kv_admin_token")}` } });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = "deliveries.csv";
  a.click();
}

function Login({ off, onDone }: { off: boolean; onDone: () => void }) {
  const [t, setT] = useState("");
  return (
    <div className="a-login">
      <form onSubmit={(e) => { e.preventDefault(); localStorage.setItem("kv_admin_token", t.trim()); onDone(); }}>
        <h1><img src="/brand/logo-64.png" alt="" className="login-logo" /> Ключница · админка</h1>
        {off ? <p>Админка выключена: задайте <code>ADMIN_TOKEN</code> в .env и перезапустите сервер.</p> : <>
          <p>Введите токен администратора (ADMIN_TOKEN из .env).</p>
          <input className="kv-input" type="password" value={t} onChange={(e) => setT(e.target.value)} autoFocus />
          <button className="kv-btn" type="submit">Войти</button>
        </>}
      </form>
    </div>
  );
}

export function Page({ title, sub, actions, children }: { title: string; sub?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="a-page">
      <div className="a-head"><div><h1>{title}</h1>{sub && <div className="muted">{sub}</div>}</div>{actions && <div className="a-actions">{actions}</div>}</div>
      {children}
    </div>
  );
}

export function usePoll<T>(path: string, ms = 4000): [T | null, () => void, string] {
  const [d, setD] = useState<T | null>(null);
  const [err, setErr] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    let alive = true;
    if (!path) return;
    const f = () => api<T>(path).then((x) => { if (alive) { setD(x); setErr(""); } }).catch((e) => alive && setErr(e.message));
    f();
    const t = ms ? setInterval(f, ms) : 0;
    return () => { alive = false; if (t) clearInterval(t); };
  }, [path, ms, n]);
  return [d, () => setN((x) => x + 1), err];
}
