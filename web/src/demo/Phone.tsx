import { useCallback, useEffect, useRef, useState } from "react";
import { safeHtml } from "../shared/html";

export type Persona = { id: number; first_name: string; last_name: string; username: string; role: string; hint: string; stars: number };
type Btn = { text: string; callback_data?: string; url?: string; pay?: boolean };
type Invoice = { title: string; description: string; total_amount: number; slug: string; photo_url?: string };
type Photo = { file_id: string; url: string };
type Msg = {
  message_id: number; date: number; from?: { id: number; is_bot: boolean; first_name: string }; chat: { id: number };
  text?: string; caption?: string; reply_markup?: { inline_keyboard?: Btn[][] }; invoice?: Invoice; photo?: Photo[];
  successful_payment?: { total_amount: number }; refunded_payment?: { total_amount: number }; edited?: boolean;
};
type Chat = { chat: { id: number; type: string; title?: string; first_name?: string }; messages: Msg[] };
type State = { chats: Chat[]; stars: number; toasts: { text: string; at: number; alert?: boolean }[]; now: number };

const ADMIN_CHAT = -1001000000077;
const BOT_NAME = "Ключница · магазин";
/** Картинки бота приходят абсолютными адресами PUBLIC_URL; в демо открываем их с этого же стенда. */
const localUrl = (u: string) => { try { const x = new URL(u, location.origin); return x.pathname + x.search; } catch { return u; } };
const time = (d: number) => new Date(d * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

export function Phone({ personas, uid, setUid }: { personas: Persona[]; uid: number; setUid: (n: number) => void }) {
  const [st, setSt] = useState<State | null>(null);
  const home = (id: number) => (personas.find((x) => x.id === id)?.role === "admin" ? ADMIN_CHAT : id);
  const [chatId, setChatId] = useState<number | null>(() => home(uid));
  const [toast, setToast] = useState("");
  const [inv, setInv] = useState<Invoice | null>(null);
  const [paying, setPaying] = useState<"" | "wait" | "fail">("");
  const [payErr, setPayErr] = useState("");
  const lastToast = useRef(Date.now() / 1000);
  const p = personas.find((x) => x.id === uid);

  const flash = (t: string) => { setToast(t); setTimeout(() => setToast((c) => (c === t ? "" : c)), 2800); };
  const poll = useCallback(async () => {
    try {
      const r = await fetch(`/twin/tg/_emu/state?user_id=${uid}&since=${lastToast.current}`);
      if (!r.ok) return;
      const d: State = await r.json();
      setSt(d);
      if (d.toasts.length) {
        lastToast.current = Math.max(...d.toasts.map((t) => t.at));
        flash(d.toasts[d.toasts.length - 1].text);
      }
    } catch { /* сервер перезапускается */ }
  }, [uid]);
  useEffect(() => {
    lastToast.current = Date.now() / 1000;
    setChatId(home(uid));
    setSt(null);
    poll();
    const t = setInterval(poll, 1200);
    return () => clearInterval(t);
  }, [poll]); // eslint-disable-line react-hooks/exhaustive-deps

  const pay = async () => {
    if (!inv) return;
    setPaying("wait");
    const r = await fetch("/twin/tg/_emu/pay", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: uid, slug: inv.slug }) }).then((x) => x.json());
    poll();
    if (r.status === "paid") { flash(`Оплачено ${inv.total_amount} ⭐`); setInv(null); setPaying(""); }
    else { setPaying("fail"); setPayErr(r.error || "Платёж не прошёл"); }
  };

  const chats = st?.chats ?? [];
  const cur = chats.find((c) => c.chat.id === chatId);
  if (!p) return null;

  return (
    <div className="phone-col">
      <div className="phone-top">
        <select value={uid} onChange={(e) => setUid(Number(e.target.value))} aria-label="Персонаж">
          {personas.map((x) => <option key={x.id} value={x.id}>{x.first_name} {x.last_name} — {x.hint}</option>)}
        </select>
      </div>
      <div className="phone">
        <div className="notch" />
        <div className="status-bar"><span>9:41</span><span>⭐ {st?.stars ?? p.stars}</span></div>
        {!cur ? (
          <ChatList chats={chats} me={p} onOpen={setChatId} />
        ) : (
          <ChatView chat={cur} me={p} onBack={() => setChatId(null)}
                    onInvoice={(i) => { setPayErr(""); setPaying(""); setInv(i); }}
                    onSend={async (text) => {
                      await fetch("/twin/tg/_emu/send", { method: "POST", headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ user_id: uid, chat_id: cur.chat.id, text }) });
                      setTimeout(poll, 300);
                    }}
                    onCallback={async (m, data) => {
                      await fetch("/twin/tg/_emu/callback", { method: "POST", headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ user_id: uid, chat_id: cur.chat.id, message_id: m.message_id, data }) });
                      setTimeout(poll, 400);
                    }} />
        )}
        {inv && (
          <div className="sheet-bg" onClick={() => paying !== "wait" && setInv(null)}>
            <div className="stars-sheet" onClick={(e) => e.stopPropagation()}>
              <div className="ss-head"><span>Подтвердите покупку</span><button onClick={() => setInv(null)} disabled={paying === "wait"}>✕</button></div>
              <div className="ss-star">⭐</div>
              <b className="ss-title">{inv.title}</b>
              <p className="ss-desc">{inv.description}</p>
              <div className="ss-bal">Баланс: <b>{st?.stars ?? 0} ⭐</b></div>
              {paying === "fail" && <div className="ss-err">{payErr}</div>}
              <button className="ss-pay" onClick={pay} disabled={paying === "wait"}>
                {paying === "wait" ? "Бот подтверждает заказ…" : `Подтвердить и оплатить ⭐ ${inv.total_amount}`}
              </button>
              <p className="ss-note">Двойник Telegram: бот получает pre_checkout_query (проверка склада) и successful_payment — как в настоящем Telegram.</p>
            </div>
          </div>
        )}
        {toast && <div className="ph-toast">{toast}</div>}
      </div>
    </div>
  );
}

function ChatList({ chats, me, onOpen }: { chats: Chat[]; me: Persona; onOpen: (id: number) => void }) {
  return (
    <div className="tg-screen">
      <div className="tg-head"><b>Чаты</b></div>
      <div className="tg-list">
        {chats.length === 0 && <div className="tg-empty">Чатов пока нет. Найдите бота @kluchnitsa_shop_bot — в демо он уже открыт: выберите покупателя и нажмите /start.</div>}
        {chats.map((c) => {
          const last = c.messages[c.messages.length - 1];
          const isBot = c.chat.id === me.id;
          return (
            <button key={c.chat.id} className="tg-row" onClick={() => onOpen(c.chat.id)}>
              <div className={`tg-ava${isBot ? " bot" : " group"}`}><img src="/brand/logo-64.png" alt="" /></div>
              <div className="tg-row-main">
                <div className="tg-row-top"><b>{isBot ? BOT_NAME : c.chat.title}</b><span>{last ? time(last.date) : ""}</span></div>
                <div className="tg-row-last">{last ? (last.invoice ? `Счёт: ${last.invoice.title}` : (last.caption || last.text || (last.successful_payment ? "⭐ Оплата" : ""))).replace(/<[^>]+>/g, "").slice(0, 60) : "Нет сообщений"}</div>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function ChatView({ chat, me, onBack, onSend, onCallback, onInvoice }: {
  chat: Chat; me: Persona; onBack: () => void; onSend: (t: string) => void; onCallback: (m: Msg, data: string) => void; onInvoice: (i: Invoice) => void;
}) {
  const [text, setText] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const isBot = chat.chat.id === me.id;
  const n = chat.messages.length;
  const lastId = chat.messages[n - 1]?.message_id;
  const lastLen = (chat.messages[n - 1]?.text ?? "").length;
  useEffect(() => { box.current?.scrollTo({ top: box.current.scrollHeight }); }, [n, lastId, lastLen]);

  const clickBtn = (m: Msg, b: Btn) => {
    if (b.pay && m.invoice) { onInvoice(m.invoice); return; }
    if (b.callback_data) onCallback(m, b.callback_data);
    else if (b.url) {
      const u = new URL(b.url, location.origin); // ссылки на страницу заказа и админку — на этом же стенде
      window.open(/^\/(o|admin|demo)\b/.test(u.pathname) ? location.origin + u.pathname + u.search + u.hash : b.url, "_blank");
    }
  };

  return (
    <div className="tg-screen chat">
      <div className="tg-head">
        <button className="tg-back" onClick={onBack} aria-label="Назад">‹</button>
        <div className={`tg-ava sm${isBot ? " bot" : " group"}`}><img src="/brand/logo-64.png" alt="" /></div>
        <div className="tg-title"><b>{isBot ? BOT_NAME : chat.chat.title}</b><span>{isBot ? "бот" : "группа · алерты магазина"}</span></div>
      </div>
      <div className="tg-msgs" ref={box}>
        {n === 0 && isBot && (
          <div className="tg-start">
            <div className="tg-ava bot"><img src="/brand/logo-64.png" alt="" /></div>
            <b>{BOT_NAME}</b>
            <p>Ключи для игр и программ, подписки и файлы. Оплата звёздами, выдача сразу после оплаты.</p>
            <button onClick={() => onSend("/start")}>Начать</button>
          </div>
        )}
        {chat.messages.map((m) => {
          const mine = m.from?.id === me.id;
          let kb = m.reply_markup?.inline_keyboard;
          if (m.invoice) {
            const payRow: Btn[] = [{ text: `Оплатить ⭐ ${m.invoice.total_amount}`, pay: true }];
            kb = kb && kb.length ? [payRow, ...kb.slice(1)] : [payRow];
          }
          return (
            <div key={m.message_id} className={`tg-msg ${mine ? "out" : "in"}`}>
              <div className="bubble">
                {m.photo && m.photo.length > 0 && <img className="tg-photo" src={localUrl(m.photo[m.photo.length - 1].url)} alt="" />}
                {m.invoice && (
                  <div className="inv">
                    {m.invoice.photo_url ? <img className="inv-img" src={localUrl(m.invoice.photo_url)} alt="" /> : <div className="inv-ic">⭐</div>}
                    <b>{m.invoice.title}</b>
                    <div className="inv-desc">{m.invoice.description}</div>
                    <div className="inv-sum">{m.invoice.total_amount} ⭐ · счёт</div>
                  </div>
                )}
                {m.successful_payment && <div className="pay-msg">⭐ Вы оплатили {m.successful_payment.total_amount} звёзд</div>}
                {m.refunded_payment && <div className="pay-msg">↩️ Возврат {m.refunded_payment.total_amount} ⭐</div>}
                {(m.text || m.caption) && <div className="tg-text" dangerouslySetInnerHTML={{ __html: safeHtml(m.text || m.caption || "") }} />}
                <span className="tg-time">{m.edited ? "изм. " : ""}{time(m.date)}</span>
              </div>
              {kb && (
                <div className="tg-kb">
                  {kb.map((row, i) => (
                    <div key={i} className="tg-kb-row">
                      {row.map((b, j) => (
                        <button key={j} className={b.pay ? "pay" : ""} onClick={() => clickBtn(m, b)}>
                          {b.text}{b.url ? <span className="kb-ic">↗</span> : null}
                        </button>
                      ))}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <form className="tg-input" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { onSend(text.trim()); setText(""); } }}>
        {isBot && <button type="button" className="menu-btn" onClick={() => onSend("/start")}>Меню</button>}
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={isBot ? "/start, /orders…" : "Сообщение"} />
        <button type="submit" className="send" aria-label="Отправить">➤</button>
      </form>
    </div>
  );
}
