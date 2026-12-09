"""Telegram-бот магазина (aiogram 3): каталог, оплата звёздами, выдача ключа кнопкой, алерты менеджеру.

Покупка в боте: товар → счёт в Telegram Stars (sendInvoice) → pre_checkout_query (проверяем, что заказ ещё
не оплачен и ключи есть на складе) → successful_payment → выдача. Ключ приходит не текстом сразу, а под
кнопкой «Показать ключ»: показ журналируется, а при возврате видно, открывал ли покупатель ключ.

Один и тот же код работает с настоящим Telegram и с двойником Bot API — меняется только адрес сервера.
"""
from __future__ import annotations

import asyncio
import html
import logging
import secrets

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import Command, CommandStart
from aiogram.types import (BufferedInputFile, BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice,
                           Message, PreCheckoutQuery)
from sqlalchemy import select

from . import orders, stock
from .config import BASE, get_settings
from .db import Order, Product, session

log = logging.getLogger("bot")
router = Router()
_bot: Bot | None = None
KIND_RU = {"key": "ключ активации", "api": "подписка через партнёра", "file": "файл"}


def get_bot() -> Bot:
    global _bot
    if _bot is None:
        s = get_settings()
        api = TelegramAPIServer.from_base(s.effective_api_base)
        _bot = Bot(s.effective_bot_token, session=AiohttpSession(api=api))
    return _bot


async def close_bot() -> None:
    global _bot
    if _bot is not None:
        await _bot.session.close()
        _bot = None


def admin_chat() -> int:
    s = get_settings()
    if s.admin_chat_id:
        return s.admin_chat_id
    if s.bot_is_twin:
        from .twins.telegram import ADMIN_CHAT_ID
        return ADMIN_CHAT_ID
    return 0


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    """Кнопки: ('текст', 'cb:данные') или ('текст', 'https://…')."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t, url=d) if d.startswith("http") else InlineKeyboardButton(text=t, callback_data=d)
        for t, d in row] for row in rows])


def _esc(t: str) -> str:
    return html.escape(t or "", quote=False)


async def _safe(coro):
    try:
        return await coro
    except Exception as e:  # уведомление не должно ронять основную операцию
        log.warning("Telegram: %s", e)
        return None


# ---------------------------------------------------------------- каталог

async def _catalog() -> list[Product]:
    async with session() as s:
        return list((await s.execute(select(Product).where(Product.active, Product.stars > 0)
                                     .order_by(Product.sort, Product.id))).scalars())


@router.message(CommandStart())
async def cmd_start(m: Message):
    st = get_settings()
    items = await _catalog()
    rows = [[(f"{p.title} · {p.stars} ⭐", f"p:{p.id}")] for p in items]
    rows.append([("🧾 Мои заказы", "my")])
    await m.answer(f"🔑 <b>{_esc(st.shop_name)}</b> — ключи для игр и программ, подписки и файлы.\n\n"
                   "Оплата звёздами Telegram, выдача сразу после оплаты, круглосуточно. Выберите товар:",
                   parse_mode="HTML", reply_markup=kb(rows))


def cover_file(p: Product):
    """JPEG-обложка для Telegram: встроенная — из собранного фронтенда, своя — из DATA_DIR/covers."""
    if p.cover.startswith("/api/media/covers/"):
        f = get_settings().data_dir / "covers" / p.cover.rsplit("/", 1)[1]
    else:
        f = BASE / "static" / "covers" / f"{p.cover}.jpg"
    return f if f.is_file() else None


def cover_url(p: Product) -> str:
    """Картинка для счёта: Telegram скачивает её сам, поэтому нужен публичный https-адрес (у двойника — любой)."""
    st = get_settings()
    if not cover_file(p) or not (st.bot_is_twin or st.public_url.startswith("https://")):
        return ""
    path = p.cover if p.cover.startswith("/api/media/covers/") else f"/covers/{p.cover}.jpg"
    return st.public_url.rstrip("/") + path


@router.callback_query(F.data.startswith("p:"))
async def cb_product(c: CallbackQuery):
    pid = int(c.data[2:])
    async with session() as s:
        p = await s.get(Product, pid)
        left = await stock.free_count(s, pid) if p and p.kind == "key" else None
    if not p or not p.active or p.stars <= 0:
        await c.answer("Товар недоступен", show_alert=True)
        return
    avail = "" if left is None else ("\n✅ В наличии" if left > 0 else "\n⏳ Нет в наличии — после оплаты выдадим, как только пополним склад")
    text = f"<b>{_esc(p.title)}</b>\n{_esc(p.subtitle)}\n\nТип: {KIND_RU[p.kind]}{avail}\n\n{_esc(p.description)[:600]}"
    markup = kb([[(f"Купить за {p.stars} ⭐", f"buy:{p.id}")], [("← Каталог", "cat")]])
    f = cover_file(p)
    if f:  # подпись к фото — до 1024 символов, описание обрезано до 600
        await c.message.answer_photo(BufferedInputFile(f.read_bytes(), f.name), caption=text, parse_mode="HTML",
                                     reply_markup=markup)
    else:
        await c.message.answer(text, parse_mode="HTML", reply_markup=markup)
    await c.answer()


@router.callback_query(F.data == "cat")
async def cb_catalog(c: CallbackQuery):
    await cmd_start(c.message)
    await c.answer()


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy(c: CallbackQuery):
    pid = int(c.data[4:])
    async with session() as s:
        p = await s.get(Product, pid)
        if not p or not p.active or p.stars <= 0:
            await c.answer("Товар недоступен", show_alert=True)
            return
        payload = "kv:" + secrets.token_hex(10)
        u = c.from_user
        o, _ = await orders.create(s, source="telegram", external_id=payload, lines=[(p, 1, "")], tg_user_id=u.id,
                                   tg_name=(u.full_name or u.username or "")[:120], currency="XTR",
                                   meta={"username": u.username or ""})
        await s.commit()
    await get_bot().send_invoice(
        chat_id=c.from_user.id, title=p.title[:32], description=f"{p.subtitle or KIND_RU[p.kind]} · заказ {o.number}"[:255],
        payload=payload, currency="XTR", prices=[LabeledPrice(label=p.title[:32], amount=p.stars)],
        **({"photo_url": url, "photo_width": 800, "photo_height": 500} if (url := cover_url(p)) else {}))
    await c.answer()


@router.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery):
    """У Telegram 10 секунд на ответ. Проверяем заказ и наличие — чтобы не брать звёзды за то, чего нет."""
    async with session() as s:
        o = await orders.find(s, "telegram", q.invoice_payload)
        err = None
        if not o or o.tg_user_id != q.from_user.id:
            err = "Счёт не найден — оформите покупку заново"
        elif o.status != "created":
            err = "Этот счёт уже оплачен"
        elif q.currency != "XTR" or q.total_amount != o.amount:
            err = "Сумма счёта изменилась — оформите покупку заново"
        else:
            for it in o.items:
                if it.product.kind == "key" and await stock.free_count(s, it.product_id) < it.qty:
                    err = "Товар только что закончился. Звёзды не списаны — загляните чуть позже"
    await q.answer(ok=err is None, error_message=err)


@router.message(F.successful_payment)
async def on_paid(m: Message):
    sp = m.successful_payment
    async with session() as s:
        o = await orders.find(s, "telegram", sp.invoice_payload)
    if not o:
        log.error("оплата без заказа: %s", sp.invoice_payload)
        return
    await orders.mark_paid(o.id, payment_id=sp.telegram_payment_charge_id, actor=f"tg:{m.from_user.id}",
                           detail=f"{sp.total_amount} ⭐")
    # сообщение с выдачей отправит задание tg из outbox (так же, как для заказов с витрины)


@router.message(Command("orders"))
async def cmd_orders(m: Message):
    await _my_orders(m.chat.id, m.from_user.id)


@router.callback_query(F.data == "my")
async def cb_my(c: CallbackQuery):
    await _my_orders(c.message.chat.id, c.from_user.id)
    await c.answer()


async def _my_orders(chat_id: int, uid: int):
    async with session() as s:
        rows = list((await s.execute(select(Order).where(Order.tg_user_id == uid, Order.status != "created")
                                     .order_by(Order.id.desc()).limit(8))).scalars())
    if not rows:
        await get_bot().send_message(chat_id, "Заказов пока нет. /start — каталог")
        return
    ru = {"delivered": "✅ выдан", "waiting": "⏳ ждёт поступления", "paid": "⚙️ выдаётся", "manual": "🛠 у менеджера",
          "refunded": "↩️ возвращён"}
    text = "🧾 <b>Ваши заказы</b>\n\n" + "\n".join(
        f"{o.number} · {', '.join(_esc(it.product.title) for it in o.items)} · {ru.get(o.status, o.status)}" for o in rows)
    await get_bot().send_message(chat_id, text, parse_mode="HTML",
                                 reply_markup=kb([[(f"Открыть {o.number}", orders.order_url(o))] for o in rows[:5]]))


# ---------------------------------------------------------------- выдача

TITLES = {"delivered": "✅ Заказ {n} готов", "waiting": "⏳ Заказ {n} оплачен",
          "refunded": "↩️ Заказ {n}: возврат", "replaced": "🔁 Заказ {n}: ключ заменён"}


async def send_order(o: Order, template: str) -> None:
    """Сообщение покупателю о заказе (вызывается заданием outbox; ошибка → повтор задания)."""
    lines = [f"<b>{TITLES[template].format(n=o.number)}</b>"]
    rows: list[list[tuple[str, str]]] = []
    if template == "waiting":
        lines.append("Товар закончился на складе прямо сейчас. Ключ придёт сюда автоматически, как только пополним склад.")
    elif template == "refunded":
        lines.append("Оплата возвращена." + (" Звёзды уже на балансе." if o.currency == "XTR" else ""))
    else:
        for it in o.items:
            for d in it.deliveries:
                if d.status != "issued":
                    continue
                label = it.product.title[:40]
                if d.kind in ("key", "api", "manual"):
                    rows.append([(f"🔑 Показать: {label}", f"rv:{o.id}:{d.id}")])
                elif d.kind == "file":
                    rows.append([(f"⬇️ Скачать: {label}", orders.order_url(o))])
        lines.append("Нажмите кнопку, чтобы открыть ключ. Всё также есть на странице заказа.")
    rows.append([("Страница заказа", orders.order_url(o))])
    await get_bot().send_message(o.tg_user_id, "\n".join(lines), parse_mode="HTML", reply_markup=kb(rows))


@router.callback_query(F.data.startswith("rv:"))
async def cb_reveal(c: CallbackQuery):
    _, oid, did = c.data.split(":")
    async with session() as s:
        o = await s.get(Order, int(oid))
        if not o or o.tg_user_id != c.from_user.id:
            await c.answer("Это не ваш заказ", show_alert=True)
            return
        try:
            value = await orders.reveal(s, o, int(did), actor=f"tg:{c.from_user.id}", ua="telegram")
        except orders.OrderError:
            await c.answer("Ключ больше недоступен (возврат или замена)", show_alert=True)
            return
        product = next(it.product for it in o.items for d in it.deliveries if d.id == int(did))
        await s.commit()
    instr = f"\n\n<i>{_esc(product.instruction)}</i>" if product.instruction else ""
    await c.message.answer(f"<b>{_esc(product.title)}</b>\n<code>{_esc(value)}</code>{instr}", parse_mode="HTML")
    await c.answer()


async def alert(text: str) -> None:
    chat = admin_chat()
    if chat:
        await get_bot().send_message(chat, text, parse_mode="HTML")


async def refund_stars(o: Order) -> None:
    await get_bot().refund_star_payment(user_id=o.tg_user_id, telegram_payment_charge_id=o.payment_id)


# ---------------------------------------------------------------- запуск

async def setup_bot() -> None:
    bot = get_bot()
    await _safe(bot.set_my_commands([BotCommand(command="start", description="Каталог"),
                                     BotCommand(command="orders", description="Мои заказы")]))


_dp: Dispatcher | None = None


def dispatcher() -> Dispatcher:
    global _dp
    if _dp is None:  # роутер подключается к диспетчеру один раз — иначе перезапуск поллинга падает
        _dp = Dispatcher()
        _dp.include_router(router)
    return _dp


async def run_polling() -> None:
    dp = dispatcher()
    bot = get_bot()
    for attempt in range(30):  # двойник поднимается вместе с приложением — ждём, пока ответит
        try:
            await bot.get_me()
            break
        except Exception:
            await asyncio.sleep(0.5 if attempt < 10 else 2)
    await bot.delete_webhook(drop_pending_updates=False)
    await setup_bot()
    await dp.start_polling(bot, handle_signals=False, polling_timeout=20,
                           allowed_updates=["message", "callback_query", "pre_checkout_query"])

