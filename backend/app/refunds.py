"""Возврат: сначала деньги через API источника, потом склад и статусы (orders.refund_local).

Порядок важен: если касса отказала, ключи и статус не трогаем — менеджер видит ошибку и решает, что делать.
Повтор безопасен: у ЮKassa ключ идемпотентности kv-refund-<номер заказа>, у звёзд повтор вернёт
CHARGE_ALREADY_REFUNDED, который считаем успехом.

WooCommerce и маркетплейс: деньги возвращает их собственный платёжный модуль (у Woo — кнопка «Возврат»
в заказе, у маркетплейса — арбитраж). KeyVault возвращает ключ на склад и ставит заказу в Woo «Возвращён».
"""
from __future__ import annotations

from sqlalchemy import select

from . import bot, orders
from .db import Order, session
from .http import ApiError
from .integrations import yookassa


class RefundError(Exception):
    pass


async def refund(order_id: int, actor: str, reason: str = "") -> dict:
    async with session() as s:
        o = (await s.execute(select(Order).where(Order.id == order_id))).scalar_one_or_none()
    if not o:
        raise RefundError("заказ не найден")
    if o.status == "refunded":
        raise RefundError("заказ уже возвращён")
    if o.status == "created":
        raise RefundError("заказ не оплачен — возвращать нечего")
    money = "вне KeyVault"
    try:
        if o.source == "shop":
            r = await yookassa.refund(o)
            money = f"ЮKassa: возврат {r.get('amount', {}).get('value')} ₽, статус {r.get('status')}"
        elif o.source == "telegram":
            try:
                await bot.refund_stars(o)
            except Exception as e:  # noqa: BLE001
                if "ALREADY_REFUNDED" not in str(e):
                    raise ApiError(f"Telegram: {e}", retry=False) from e
            money = f"Telegram Stars: {o.amount} ⭐ возвращены на баланс"
        elif o.source == "woo":
            money = "WooCommerce: деньги возвращает платёжный модуль сайта, заказ отмечен «Возвращён»"
        elif o.source == "market":
            money = "Маркетплейс: деньги возвращает площадка (арбитраж)"
    except ApiError as e:
        raise RefundError(str(e)) from e
    res = await orders.refund_local(order_id, actor, reason)
    async with session() as s:
        await orders.audit(s, "refund_money", actor=actor, order_id=order_id, detail=money)
        await s.commit()
    return res | {"money": money}
