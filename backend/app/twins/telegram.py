"""Двойник Telegram Bot API.

Бот (aiogram) подключается к нему как к api.telegram.org — меняется только адрес сервера.
Реализованы методы, которые использует бот магазина: getMe, getUpdates (long polling), sendMessage, sendPhoto,
editMessageText/Caption/ReplyMarkup, deleteMessage, answerCallbackQuery, setMyCommands, sendInvoice,
createInvoiceLink, answerPreCheckoutQuery, refundStarPayment.

Поверх — эмулятор для браузера (/twin/tg/_emu/*): персонажи, чаты, нажатие кнопок, оплата счёта
звёздами (pre_checkout_query → successful_payment). Состояние хранится в data/tg_twin.json.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from ..config import TWIN_BOT_TOKEN, get_settings

router = APIRouter(prefix="/twin/tg", include_in_schema=False)

BOT_ID = int(TWIN_BOT_TOKEN.split(":")[0])
ADMIN_CHAT_ID = -1001000000077
START_STARS = 1500

PERSONAS = [
    {"id": 5000001, "first_name": "Денис", "last_name": "Орлов", "username": "denis_plays", "role": "buyer",
     "hint": "покупатель, берёт игры"},
    {"id": 5000002, "first_name": "Ксения", "last_name": "Лебедева", "username": "ksu_photo", "role": "buyer",
     "hint": "покупатель, фотограф"},
    {"id": 5000009, "first_name": "Вера", "last_name": "Миронова", "username": "vera_kv", "role": "admin",
     "hint": "менеджер магазина: алерты склада"},
]
PERSONA_IDS = {p["id"] for p in PERSONAS}


class TwinState:
    def __init__(self) -> None:
        self.users: dict[int, dict] = {}
        self.chats: dict[int, dict] = {}
        self.messages: dict[int, list[dict]] = {}
        self.updates: list[dict] = []
        self.next_update = 1
        self.next_msg: dict[int, int] = {}
        self.invoices: dict[str, dict] = {}
        self.pre_checkout: dict[str, dict] = {}
        self.stars: dict[int, int] = {}
        self.toasts: dict[int, list[dict]] = {}
        self.cond = asyncio.Condition()
        self.commands: list[dict] = []
        self.menu_button: dict | None = None
        self.loaded = False

    # ---------- хранение
    @property
    def path(self) -> Path:
        return get_settings().data_dir / "tg_twin.json"

    def load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        if self.path.exists():
            d = json.loads(self.path.read_text("utf-8"))
            self.users = {int(k): v for k, v in d["users"].items()}
            self.chats = {int(k): v for k, v in d["chats"].items()}
            self.messages = {int(k): v for k, v in d["messages"].items()}
            self.next_msg = {int(k): v for k, v in d["next_msg"].items()}
            self.invoices = d.get("invoices", {})
            self.stars = {int(k): v for k, v in d.get("stars", {}).items()}
            self.commands = d.get("commands", [])
            self.next_update = d.get("next_update", 1)
        self.seed()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        d = {"users": self.users, "chats": self.chats, "messages": self.messages, "next_msg": self.next_msg,
             "invoices": self.invoices, "stars": self.stars, "commands": self.commands, "next_update": self.next_update}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def seed(self) -> None:
        s = get_settings()
        self.users.setdefault(BOT_ID, {"id": BOT_ID, "is_bot": True, "first_name": "Ключница · ключи и подписки",
                                       "username": s.bot_username})
        for p in PERSONAS:
            u = {k: p[k] for k in ("id", "first_name", "last_name", "username")}
            u.update(is_bot=False, language_code="ru")
            self.users[p["id"]] = u
            self.chats.setdefault(p["id"], {"id": p["id"], "type": "private", "first_name": p["first_name"],
                                            "last_name": p["last_name"], "username": p["username"]})
            self.stars.setdefault(p["id"], START_STARS)
        self.chats.setdefault(ADMIN_CHAT_ID, {"id": ADMIN_CHAT_ID, "type": "supergroup", "title": "Ключница · склад и алерты"})

    def reset(self) -> None:
        self.__init__()
        self.loaded = True
        self.seed()
        self.save()

    # ---------- сообщения и апдейты
    def add_message(self, chat_id: int, sender: dict, **fields) -> dict:
        n = self.next_msg.get(chat_id, 0) + 1
        self.next_msg[chat_id] = n
        msg = {"message_id": n, "date": int(time.time()), "chat": self.chats[chat_id], "from": sender, **fields}
        self.messages.setdefault(chat_id, []).append(msg)
        self.messages[chat_id] = self.messages[chat_id][-200:]
        return msg

    def find(self, chat_id: int, message_id: int) -> dict:
        for m in self.messages.get(chat_id, []):
            if m["message_id"] == message_id:
                return m
        raise TgError(400, "Bad Request: message to edit not found")

    async def push(self, update: dict) -> None:
        async with self.cond:
            update["update_id"] = self.next_update
            self.next_update += 1
            self.updates.append(update)
            self.cond.notify_all()


class TgError(Exception):
    def __init__(self, code: int, description: str):
        self.code, self.description = code, description


state = TwinState()


def bot_user() -> dict:
    return state.users[BOT_ID]


# ---------------------------------------------------------------- Bot API

async def _params(request: Request) -> dict:
    ctype = request.headers.get("content-type", "")
    if "multipart/form-data" in ctype or "application/x-www-form-urlencoded" in ctype:
        form = await request.form()
        out: dict = {}
        for k, v in form.multi_items():
            if hasattr(v, "read"):
                out[k] = {"__file__": await v.read(), "filename": v.filename}
            else:
                out[k] = v
        # вложенные объекты aiogram передаёт строкой JSON
        for k in ("reply_markup", "prices", "commands", "menu_button", "link_preview_options", "entities"):
            if isinstance(out.get(k), str):
                try:
                    out[k] = json.loads(out[k])
                except ValueError:
                    pass
        return out
    if "application/json" in ctype:
        return await request.json()
    return dict(request.query_params)


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _markup(p: dict):
    rm = p.get("reply_markup")
    return rm if isinstance(rm, dict) and rm.get("inline_keyboard") else None


def _store_file(data: bytes, filename: str | None) -> str:
    fid = secrets.token_hex(8)
    d = get_settings().data_dir / "tg_files"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{fid}.jpg").write_bytes(data)
    return fid


@router.api_route("/bot{token}/{method}", methods=["GET", "POST"])
async def bot_api(token: str, method: str, request: Request):
    state.load()
    if token != TWIN_BOT_TOKEN:
        return JSONResponse({"ok": False, "error_code": 401, "description": "Unauthorized"}, 401)
    p = await _params(request)
    try:
        result = await METHODS[method](p) if method in METHODS else None
        if method not in METHODS:
            raise TgError(404, f"Not Found: method {method} не реализован в двойнике")
    except TgError as e:
        return JSONResponse({"ok": False, "error_code": e.code, "description": e.description}, e.code)
    return {"ok": True, "result": result}


async def m_get_me(p):
    return bot_user() | {"can_join_groups": True, "can_read_all_group_messages": False, "supports_inline_queries": False, "can_connect_to_business": False, "has_main_web_app": True,
            "needs_inline_query_location": False, "has_topics_enabled": False, "allows_users_to_create_topics": False,
            "has_topic_sidebar": False, "can_manage_bots": False, "supports_join_request_queries": False, "supports_guest_queries": False}


async def m_true(p):
    return True


async def m_set_commands(p):
    state.commands = p.get("commands") or []
    state.save()
    return True


async def m_set_menu(p):
    state.menu_button = p.get("menu_button")
    return True


async def m_get_updates(p):
    offset = _int(p.get("offset"))
    timeout = min(_int(p.get("timeout"), 0), 25)
    limit = _int(p.get("limit"), 100) or 100
    async with state.cond:
        if offset:
            state.updates = [u for u in state.updates if u["update_id"] >= offset]
        if not state.updates and timeout:
            try:
                await asyncio.wait_for(state.cond.wait(), timeout)
            except TimeoutError:
                pass
        return state.updates[:limit]


def _chat(p) -> int:
    cid = _int(p.get("chat_id"))
    if cid not in state.chats:
        raise TgError(400, "Bad Request: chat not found")
    return cid


async def m_send_message(p):
    cid = _chat(p)
    msg = state.add_message(cid, bot_user(), text=p.get("text", ""), **({"reply_markup": _markup(p)} if _markup(p) else {}))
    state.save()
    return msg


async def m_send_photo(p):
    cid = _chat(p)
    ph = p.get("photo")
    if isinstance(ph, str) and ph.startswith("attach://"):  # так aiogram шлёт файл: photo=attach://<поле> + само поле
        ph = p.get(ph.removeprefix("attach://"))
    if isinstance(ph, dict) and "__file__" in ph:
        fid = _store_file(ph["__file__"], ph.get("filename"))
        url = f"/twin/tg/_emu/file/{fid}"
    elif isinstance(ph, str):
        fid, url = secrets.token_hex(8), ph
    else:
        raise TgError(400, "Bad Request: there is no photo in the request")
    sizes = [{"file_id": fid, "file_unique_id": fid[:8], "width": 1280, "height": 1280, "url": url}]
    msg = state.add_message(cid, bot_user(), photo=sizes, caption=p.get("caption", ""),
                            **({"reply_markup": _markup(p)} if _markup(p) else {}))
    state.save()
    return msg


async def m_edit_text(p):
    m = state.find(_chat(p), _int(p.get("message_id")))
    m["text"] = p.get("text", "")
    m["edit_date"] = int(time.time())
    m["reply_markup"] = _markup(p)
    state.save()
    return m


async def m_edit_caption(p):
    m = state.find(_chat(p), _int(p.get("message_id")))
    m["caption"] = p.get("caption", "")
    m["edit_date"] = int(time.time())
    m["reply_markup"] = _markup(p)
    state.save()
    return m


async def m_edit_markup(p):
    m = state.find(_chat(p), _int(p.get("message_id")))
    m["reply_markup"] = _markup(p)
    m["edit_date"] = int(time.time())
    state.save()
    return m


async def m_delete(p):
    cid = _chat(p)
    mid = _int(p.get("message_id"))
    state.messages[cid] = [m for m in state.messages.get(cid, []) if m["message_id"] != mid]
    state.save()
    return True


async def m_answer_callback(p):
    cq = p.get("callback_query_id", "")
    uid = _int(cq.split(":")[0]) if ":" in cq else 0
    if p.get("text"):
        state.toasts.setdefault(uid, []).append({"text": p["text"], "alert": str(p.get("show_alert")).lower() == "true",
                                                 "at": time.time()})
    return True


async def m_create_invoice_link(p):
    if p.get("currency") != "XTR":
        raise TgError(400, "Bad Request: двойник принимает только Telegram Stars (currency=XTR)")
    prices = p.get("prices") or []
    total = sum(_int(x.get("amount")) for x in prices)
    if total <= 0:
        raise TgError(400, "Bad Request: CURRENCY_TOTAL_AMOUNT_INVALID")
    slug = secrets.token_urlsafe(9).replace("-", "a").replace("_", "b")
    state.invoices[slug] = {"slug": slug, "title": p.get("title", ""), "description": p.get("description", ""),
                            "payload": p.get("payload", ""), "currency": "XTR", "total_amount": total,
                            "prices": prices, "status": "pending", "created": int(time.time()),
                            "photo_url": p.get("photo_url", "")}
    state.save()
    return f"https://t.me/${slug}"


async def m_send_invoice(p):
    """Счёт сообщением в чате: у Telegram под ним кнопка «Оплатить N ⭐»."""
    cid = _chat(p)
    link = await m_create_invoice_link(p)
    slug = link.rsplit("$", 1)[-1]
    inv = state.invoices[slug]
    msg = state.add_message(cid, bot_user(), invoice={"title": inv["title"], "description": inv["description"],
                                                      "currency": "XTR", "total_amount": inv["total_amount"],
                                                      "start_parameter": p.get("start_parameter", ""), "slug": slug,
                                                      "photo_url": inv["photo_url"]},
                            reply_markup=_markup(p))
    state.save()
    return msg


async def m_answer_pre_checkout(p):
    q = state.pre_checkout.get(str(p.get("pre_checkout_query_id")))
    if not q:
        raise TgError(400, "Bad Request: QUERY_ID_INVALID")
    q["ok"] = str(p.get("ok")).lower() == "true"
    q["error_message"] = p.get("error_message", "")
    q["event"].set()
    return True


async def m_refund(p):
    uid = _int(p.get("user_id"))
    charge = p.get("telegram_payment_charge_id", "")
    inv = next((i for i in state.invoices.values() if i.get("charge_id") == charge), None)
    if not inv:
        raise TgError(400, "Bad Request: CHARGE_NOT_FOUND")
    if inv.get("refunded"):
        raise TgError(400, "Bad Request: CHARGE_ALREADY_REFUNDED")
    inv["refunded"] = True
    state.stars[uid] = state.stars.get(uid, 0) + inv["total_amount"]
    state.add_message(uid, {"id": 777000, "is_bot": False, "first_name": "Telegram"},
                      text=f"↩️ Возврат {inv['total_amount']} ⭐ за «{inv['title']}»", service=True)
    state.save()
    return True


METHODS = {
    "getMe": m_get_me, "logOut": m_true, "close": m_true, "deleteWebhook": m_true, "setWebhook": m_true,
    "getUpdates": m_get_updates, "sendMessage": m_send_message, "sendPhoto": m_send_photo,
    "editMessageText": m_edit_text, "editMessageCaption": m_edit_caption, "editMessageReplyMarkup": m_edit_markup,
    "deleteMessage": m_delete, "answerCallbackQuery": m_answer_callback, "setMyCommands": m_set_commands,
    "setChatMenuButton": m_set_menu, "setMyDescription": m_true, "setMyShortDescription": m_true,
    "createInvoiceLink": m_create_invoice_link, "sendInvoice": m_send_invoice, "answerPreCheckoutQuery": m_answer_pre_checkout,
    "refundStarPayment": m_refund,
}


# ---------------------------------------------------------------- эмулятор

def _require_twin():
    if not get_settings().bot_is_twin:
        raise HTTPException(404, "эмулятор доступен только с двойником Bot API")


def _persona(uid: int) -> dict:
    p = next((p for p in PERSONAS if p["id"] == uid), None)
    if not p:
        raise HTTPException(404, "нет такого персонажа")
    return p


@router.get("/_emu/personas")
async def emu_personas():
    _require_twin()
    state.load()
    return {"personas": [p | {"stars": state.stars.get(p["id"], 0)} for p in PERSONAS],
            "bot": bot_user(), "admin_chat": state.chats[ADMIN_CHAT_ID]}


@router.get("/_emu/state")
async def emu_state(user_id: int, since: float = 0):
    _require_twin()
    state.load()
    p = _persona(user_id)
    chats = [{"chat": state.chats[user_id], "messages": state.messages.get(user_id, [])[-60:]}]
    if p["role"] == "admin":
        chats.append({"chat": state.chats[ADMIN_CHAT_ID], "messages": state.messages.get(ADMIN_CHAT_ID, [])[-60:]})
    toasts = [t for t in state.toasts.get(user_id, []) if t["at"] > since]
    return {"chats": chats, "stars": state.stars.get(user_id, 0), "toasts": toasts, "now": time.time(),
            "commands": state.commands}


@router.post("/_emu/send")
async def emu_send(body: dict):
    _require_twin()
    state.load()
    uid, text = int(body["user_id"]), str(body.get("text", "")).strip()[:4096]
    cid = int(body.get("chat_id") or uid)
    if not text:
        raise HTTPException(422, "пустое сообщение")
    if cid != uid and cid != ADMIN_CHAT_ID:
        raise HTTPException(403, "чужой чат")
    sender = state.users[uid]
    extra = {}
    if text.startswith("/"):
        extra["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    msg = state.add_message(cid, sender, text=text, **extra)
    state.save()
    await state.push({"message": msg})
    return {"ok": True}


@router.post("/_emu/callback")
async def emu_callback(body: dict):
    _require_twin()
    state.load()
    uid, cid, mid = int(body["user_id"]), int(body["chat_id"]), int(body["message_id"])
    msg = state.find(cid, mid)
    cq = {"id": f"{uid}:{secrets.token_hex(6)}", "from": state.users[uid], "message": msg,
          "chat_instance": str(9_000_000_000 + abs(cid)), "data": str(body["data"])}
    await state.push({"callback_query": cq})
    return {"ok": True}


@router.get("/_emu/invoice/{slug}")
async def emu_invoice(slug: str):
    _require_twin()
    state.load()
    inv = state.invoices.get(slug)
    if not inv:
        raise HTTPException(404, "счёт не найден")
    return {k: v for k, v in inv.items() if k not in ("payload",)}


@router.post("/_emu/pay")
async def emu_pay(body: dict):
    """Оплата счёта звёздами: pre_checkout_query → ответ бота → successful_payment."""
    _require_twin()
    state.load()
    uid, slug = int(body["user_id"]), str(body["slug"])
    inv = state.invoices.get(slug)
    if not inv:
        raise HTTPException(404, "счёт не найден")
    if inv["status"] == "paid":
        return {"status": "paid"}
    if state.stars.get(uid, 0) < inv["total_amount"]:
        return {"status": "failed", "error": "Недостаточно звёзд на балансе"}
    qid = str(int(time.time() * 1000)) + secrets.token_hex(3)
    ev = asyncio.Event()
    state.pre_checkout[qid] = {"event": ev}
    await state.push({"pre_checkout_query": {"id": qid, "from": state.users[uid], "currency": "XTR",
                                             "total_amount": inv["total_amount"], "invoice_payload": inv["payload"]}})
    try:
        await asyncio.wait_for(ev.wait(), 10)  # у настоящего Telegram — 10 секунд на ответ
    except TimeoutError:
        return {"status": "failed", "error": "Бот не ответил на pre_checkout_query за 10 секунд"}
    q = state.pre_checkout.pop(qid)
    if not q["ok"]:
        return {"status": "failed", "error": q["error_message"] or "Платёж отклонён ботом"}
    charge = "stxTWIN" + secrets.token_hex(12)
    state.stars[uid] -= inv["total_amount"]
    inv.update(status="paid", charge_id=charge, paid_by=uid)
    sp = {"currency": "XTR", "total_amount": inv["total_amount"], "invoice_payload": inv["payload"],
          "telegram_payment_charge_id": charge, "provider_payment_charge_id": ""}
    msg = state.add_message(uid, state.users[uid], successful_payment=sp)
    state.save()
    await state.push({"message": msg})
    return {"status": "paid"}


@router.get("/_emu/file/{fid}")
async def emu_file(fid: str):
    p = get_settings().data_dir / "tg_files" / f"{fid}.jpg"
    if not fid.isalnum() or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg")


@router.post("/_emu/reset")
async def emu_reset():
    _require_twin()
    state.reset()
    return {"ok": True}
