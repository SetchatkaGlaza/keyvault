"""Заказы: создание, оплата, выдача, возврат, замена ключа.

Все источники оплаты (витрина + ЮKassa, Telegram Stars, WooCommerce, маркетплейс) сходятся сюда:
источник создаёт заказ с уникальной парой (source, external_id) и вызывает mark_paid → fulfill.
Повторный вебхук ничего не меняет: заказ уже не в статусе created, выдача уже есть.

Уведомления не отправляются прямо из транзакции: в той же транзакции создаётся задание (outbox),
его выполнит воркер jobs.py. Если письмо или бот упадут, ключ всё равно выдан и задание повторится.
"""
from __future__ import annotations

import json
import secrets
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import stock, vault
from .config import get_settings
from .db import Audit, Delivery, Item, Job, Key, Order, Product, is_pg, now, session

FINAL = {"refunded"}
QUIET = {"stress"}  # нагрузочный тест: без писем и алертов


class OrderError(Exception):
    pass


def order_url(o: Order) -> str:
    return f"{get_settings().public_url.rstrip('/')}/o/{o.token}"


def link_alive(o: Order) -> bool:
    base = o.paid_at or o.created_at
    return now() - base < timedelta(days=get_settings().order_link_days)


async def audit(s, action: str, *, actor: str = "система", order_id: int | None = None, key_id: int | None = None,
                product_id: int | None = None, ip: str = "", ua: str = "", detail: str = "") -> None:
    s.add(Audit(action=action, actor=actor[:80], order_id=order_id, key_id=key_id, product_id=product_id, ip=ip[:64],
                ua=ua[:200], detail=detail[:400]))


def job(s, kind: str, order_id: int | None = None, *, item_id: int | None = None, delay: float = 0,
        max_attempts: int = 6, **payload) -> Job:
    j = Job(kind=kind, order_id=order_id, item_id=item_id, payload=payload, max_attempts=max_attempts,
            next_run_at=now() + timedelta(seconds=delay))
    s.add(j)
    return j


# ---------------------------------------------------------------- создание

async def find(s, source: str, external_id: str) -> Order | None:
    return (await s.execute(select(Order).where(Order.source == source, Order.external_id == external_id))).scalar_one_or_none()


async def create(s, *, source: str, external_id: str, lines: list[tuple[Product, int, str]], email: str = "",
                 tg_user_id: int | None = None, tg_name: str = "", currency: str = "RUB", amount: int | None = None,
                 meta: dict | None = None) -> tuple[Order, bool]:
    """Создаёт заказ. Если такой (source, external_id) уже есть — возвращает его и False."""
    old = await find(s, source, external_id)
    if old:
        return old, False
    token = secrets.token_urlsafe(24)
    if amount is None:
        amount = sum((p.stars if currency == "XTR" else p.price) * q for p, q, _ in lines)
    o = Order(number="tmp-" + token[:10], source=source, external_id=external_id, email=email.strip().lower()[:160],
              tg_user_id=tg_user_id, tg_name=tg_name[:120], currency=currency, amount=amount, token=token,
              meta=meta or {})
    for p, q, acc in lines:
        o.items.append(Item(product_id=p.id, qty=q, price=p.stars if currency == "XTR" else p.price, account=acc[:160]))
    s.add(o)
    try:
        async with s.begin_nested():
            await s.flush()
    except IntegrityError:  # параллельный вебхук успел первым
        old = await find(s, source, external_id)
        if old:
            return old, False
        raise
    o.number = f"KV-{10000 + o.id}"
    await audit(s, "order_created", order_id=o.id, detail=f"{source} · {external_id}")
    return o, True


async def load(s, order_id: int, lock: bool = False) -> Order:
    q = select(Order).where(Order.id == order_id)
    if lock and is_pg():
        q = q.with_for_update()
    o = (await s.execute(q.execution_options(populate_existing=True))).scalar_one()
    return o


# ---------------------------------------------------------------- оплата и выдача

async def mark_paid(order_id: int, *, payment_id: str = "", actor: str = "система", detail: str = "") -> bool:
    """Отмечает оплату и выдаёт товар. Возвращает False, если заказ уже был оплачен (повтор вебхука)."""
    async with session(immediate=True) as s:
        o = await load(s, order_id, lock=True)
        if o.status != "created":
            await s.rollback()
            return False
        o.status, o.paid_at = "paid", now()
        if payment_id:
            o.payment_id = payment_id[:80]
        await audit(s, "paid", actor=actor, order_id=o.id, detail=detail or f"{o.amount} {o.currency}")
        await s.commit()
    await fulfill(order_id)
    return True


def _units_issued(it: Item) -> int:
    return sum(1 for d in it.deliveries if d.status == "issued")


async def _pending_partner(s, item_id: int) -> int:
    return (await s.execute(select(func.count()).select_from(Job).where(
        Job.kind == "partner", Job.item_id == item_id, Job.status.in_(("pending", "running"))))).scalar_one()


async def _failed_partner(s, item_id: int) -> int:
    return (await s.execute(select(func.count()).select_from(Job).where(
        Job.kind == "partner", Job.item_id == item_id, Job.status == "failed"))).scalar_one()


async def fulfill(order_id: int) -> str:
    """Выдаёт всё, что можно выдать прямо сейчас. Идемпотентна: повторный вызов не выдаст лишнего."""
    async with session(immediate=True) as s:
        o = await load(s, order_id, lock=True)
        if o.status in FINAL or o.status == "created":
            await s.rollback()
            return o.status
        before = o.status
        for it in o.items:
            need = it.qty - _units_issued(it)
            if need <= 0:
                continue
            p = it.product
            if p.kind == "key":
                keys = await stock.take(s, p.id, need, o.id)
                for k in keys:
                    s.add(Delivery(item_id=it.id, kind="key", key_id=k.id))
                    await audit(s, "key_issued", order_id=o.id, key_id=k.id, product_id=p.id, detail=k.hint)
                left = await stock.free_count(s, p.id)
                if left < p.low_stock and not p.alert_sent and o.source not in QUIET:
                    p.alert_sent = True
                    job(s, "alert", o.id, event="low_stock", product_id=p.id, left=left)
            elif p.kind == "file":
                for _ in range(need):
                    s.add(Delivery(item_id=it.id, kind="file"))
            elif p.kind == "api":
                busy = await _pending_partner(s, it.id) + await _failed_partner(s, it.id)
                for n in range(max(need - busy, 0)):
                    job(s, "partner", o.id, item_id=it.id, unit=_units_issued(it) + busy + n + 1)
        await s.flush()
        o = await load(s, order_id)
        status = await _status(s, o)
        o.status = status
        if status == "delivered" and not o.delivered_at:
            o.delivered_at = now()
        if status != before:
            await _on_status(s, o, before)
        await s.commit()
        return status


async def _status(s, o: Order) -> str:
    if o.status in FINAL:
        return o.status
    short = waiting_api = failed = False
    for it in o.items:
        if _units_issued(it) >= it.qty:
            continue
        if it.product.kind == "key":
            short = True
        elif it.product.kind == "api":
            if await _failed_partner(s, it.id):
                failed = True
            else:
                waiting_api = True
    if failed:
        return "manual"
    if short:
        return "waiting"
    if waiting_api:
        return "paid"
    return "delivered"


async def _on_status(s, o: Order, before: str) -> None:
    if o.source in QUIET:
        return
    if o.status == "delivered":
        await audit(s, "delivered", order_id=o.id, detail=f"за {(o.delivered_at - o.paid_at).total_seconds():.1f} с"
                    if o.paid_at and o.delivered_at else "")
        notify(s, o, "delivered")
    elif o.status == "waiting" and before in ("paid", "created"):
        notify(s, o, "waiting")
        job(s, "alert", o.id, event="waiting")
    elif o.status == "manual":
        job(s, "alert", o.id, event="manual")


def notify(s, o: Order, template: str) -> None:
    """Ставит уведомления покупателю во все его каналы."""
    if o.email:
        job(s, "email", o.id, template=template)
    if o.tg_user_id:
        job(s, "tg", o.id, template=template)
    if o.source == "woo":
        job(s, "woo_note", o.id, template=template)


async def retry_waiting(product_id: int) -> int:
    """После загрузки партии: довыдать заказам, которые ждали этот товар (по очереди оплаты)."""
    async with session() as s:
        ids = list((await s.execute(
            select(Order.id).join(Item, Item.order_id == Order.id)
            .where(Order.status == "waiting", Item.product_id == product_id).order_by(Order.paid_at, Order.id))).scalars())
    done = 0
    for oid in dict.fromkeys(ids):
        if await fulfill(oid) == "delivered":
            done += 1
    return done


# ---------------------------------------------------------------- партнёрский API → выдача

async def partner_result(item_id: int, content: str) -> None:
    async with session(immediate=True) as s:
        it = (await s.execute(select(Item).where(Item.id == item_id))).scalar_one()
        s.add(Delivery(item_id=it.id, kind="api", content=vault.encrypt(content)))
        await audit(s, "api_issued", order_id=it.order_id, product_id=it.product_id)
        await s.commit()
        oid = it.order_id
    await fulfill(oid)


async def manual_issue(item_id: int, content: str, actor: str) -> None:
    async with session(immediate=True) as s:
        it = (await s.execute(select(Item).where(Item.id == item_id))).scalar_one()
        if _units_issued(it) >= it.qty:
            raise OrderError("по этой позиции всё уже выдано")
        s.add(Delivery(item_id=it.id, kind=it.product.kind if it.product.kind != "key" else "manual",
                       content=vault.encrypt(content.strip())))
        # проваленные задания партнёра больше не держат заказ в «ручной обработке»
        for j in (await s.execute(select(Job).where(Job.kind == "partner", Job.item_id == it.id,
                                                    Job.status == "failed"))).scalars():
            j.status, j.last_error = "done", (j.last_error + " · закрыто ручной выдачей")[:400]
        await audit(s, "manual_issue", actor=actor, order_id=it.order_id, product_id=it.product_id)
        await s.commit()
        oid = it.order_id
    await fulfill(oid)


async def retry_partner(order_id: int, actor: str) -> int:
    async with session() as s:
        jobs = list((await s.execute(select(Job).where(Job.order_id == order_id, Job.kind == "partner",
                                                       Job.status == "failed"))).scalars())
        for j in jobs:
            j.status, j.attempts, j.next_run_at = "pending", 0, now()
        o = await load(s, order_id)
        if jobs and o.status == "manual":
            o.status = "paid"
        await audit(s, "partner_retry", actor=actor, order_id=order_id, detail=f"заданий: {len(jobs)}")
        await s.commit()
    return len(jobs)


# ---------------------------------------------------------------- покупатель

def content_of(d: Delivery, key: Key | None) -> str:
    if d.kind == "key" and key is not None:
        return vault.decrypt(key.secret)
    if d.content:
        return vault.decrypt(d.content)
    return ""


async def reveal(s, o: Order, delivery_id: int, *, ip: str = "", ua: str = "", actor: str = "покупатель") -> str:
    d = next((d for it in o.items for d in it.deliveries if d.id == delivery_id), None)
    if not d or d.status != "issued":
        raise OrderError("нет такой выдачи")
    key = await s.get(Key, d.key_id) if d.key_id else None
    value = content_of(d, key)
    first = d.revealed_at is None
    d.reveal_count += 1
    if first:
        d.revealed_at = now()
    await audit(s, "revealed" if first else "revealed_again", actor=actor, order_id=o.id, key_id=d.key_id, ip=ip,
                ua=ua, detail=key.hint if key else d.kind)
    return value


# ---------------------------------------------------------------- возврат и замена

async def refund_local(order_id: int, actor: str, reason: str = "") -> dict:
    """Локальная часть возврата: склад и статусы. Деньги возвращает refunds.py через API источника."""
    async with session(immediate=True) as s:
        o = await load(s, order_id, lock=True)
        if o.status == "refunded":
            raise OrderError("заказ уже возвращён")
        back = burned = 0
        for it in o.items:
            for d in it.deliveries:
                if d.status != "issued":
                    continue
                if d.kind == "key" and d.key_id:
                    k = await s.get(Key, d.key_id)
                    if d.revealed_at is None:   # покупатель ключ не видел — можно продать снова
                        k.status, k.order_id, k.issued_at = "free", None, None
                        d.status = "returned"
                        back += 1
                    else:                       # ключ показан — продавать его снова нельзя
                        k.status = "burned"
                        d.status = "burned"
                        burned += 1
                else:
                    d.status = "returned"
        for j in (await s.execute(select(Job).where(Job.order_id == o.id, Job.kind == "partner",
                                                    Job.status.in_(("pending", "failed"))))).scalars():
            j.status, j.last_error = "done", "отменено возвратом"
        o.status, o.refunded_at = "refunded", now()
        o.note = reason[:400]
        await audit(s, "refunded", actor=actor, order_id=o.id,
                    detail=f"на склад: {back}, списано: {burned}" + (f" · {reason}" if reason else ""))
        notify(s, o, "refunded")
        await s.commit()
        return {"returned_to_stock": back, "burned": burned}


async def replace_key(delivery_id: int, actor: str, reason: str = "") -> int:
    """Покупатель сообщил, что ключ не работает: старый списываем, выдаём новый со склада."""
    async with session(immediate=True) as s:
        d = await s.get(Delivery, delivery_id)
        if not d or d.kind != "key" or d.status != "issued":
            raise OrderError("заменить можно только выданный ключ")
        it = await s.get(Item, d.item_id)
        o = await load(s, it.order_id, lock=True)
        old = await s.get(Key, d.key_id)
        keys = await stock.take(s, it.product_id, 1, o.id)
        if not keys:
            raise OrderError("на складе нет свободных ключей для замены")
        old.status, d.status = "burned", "burned"
        nd = Delivery(item_id=it.id, kind="key", key_id=keys[0].id)
        s.add(nd)
        await audit(s, "key_replaced", actor=actor, order_id=o.id, key_id=old.id,
                    detail=f"{old.hint} → {keys[0].hint}" + (f" · {reason}" if reason else ""))
        notify(s, o, "replaced")
        await s.commit()
        return nd.id


def public(o: Order, *, with_items: bool = True) -> dict:
    d = {"id": o.id, "number": o.number, "source": o.source, "status": o.status, "email": o.email,
         "tg_user_id": o.tg_user_id, "tg_name": o.tg_name, "amount": o.amount, "currency": o.currency,
         "created_at": o.created_at.isoformat() + "Z", "paid_at": o.paid_at and o.paid_at.isoformat() + "Z",
         "delivered_at": o.delivered_at and o.delivered_at.isoformat() + "Z",
         "refunded_at": o.refunded_at and o.refunded_at.isoformat() + "Z", "external_id": o.external_id,
         "payment_id": o.payment_id, "note": o.note}
    if with_items:
        d["items"] = [{"id": it.id, "product_id": it.product_id, "title": it.product.title, "kind": it.product.kind,
                       "sku": it.product.sku, "qty": it.qty, "price": it.price, "account": it.account,
                       "issued": _units_issued(it)} for it in o.items]
    return d


def dumps(v) -> str:
    return json.dumps(v, ensure_ascii=False)
