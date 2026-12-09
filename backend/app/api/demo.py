"""API пульта демо: состояние двойников, демо-ящик, режимы сбоя партнёра, нагрузочный тест, сброс.

Доступно только при DEMO_MODE=true. В боевом режиме роутер не подключается.
"""
from __future__ import annotations

import asyncio
import secrets
import time
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from .. import jobs, orders, stock
from ..config import get_settings
from ..db import Audit, Delivery, Item, Job, Key, Mail, Order, Product, Batch, now, session
from ..twins import partner as twin_partner
from ..twins import yookassa as twin_yk
from .deps import iso

router = APIRouter(prefix="/api/demo", tags=["демо"])


@router.get("/overview")
async def overview():
    st = get_settings()
    async with session() as s:
        mails = list((await s.execute(select(Mail).order_by(Mail.id.desc()).limit(30))).scalars())
        pending = (await s.execute(select(func.count()).select_from(Job).where(Job.status == "pending"))).scalar_one()
    return {"twins": st.twins(), "partner": await twin_partner.emu_state(), "jobs_pending": pending,
            "mails": [{"id": m.id, "to": m.to, "subject": m.subject, "at": iso(m.created_at), "order_id": m.order_id,
                       "status": m.status} for m in mails]}


@router.get("/mail/{mid}", response_class=HTMLResponse)
async def mail_html(mid: int):
    async with session() as s:
        m = await s.get(Mail, mid)
    if not m:
        raise HTTPException(404)
    return HTMLResponse(m.html)


class Mode(BaseModel):
    mode: str


@router.post("/partner-mode")
async def partner_mode(body: Mode):
    return await twin_partner.emu_mode({"mode": body.mode})


@router.post("/fast-forward")
async def fast_forward():
    """Не ждать паузу между повторами: все отложенные задания — на выполнение сейчас."""
    async with session() as s:
        r = await s.execute(update(Job).where(Job.status == "pending").values(next_run_at=now() - timedelta(seconds=1)))
        await s.commit()
    jobs.wake()
    return {"jobs": r.rowcount}


@router.post("/yookassa-resend/{oid}")
async def yookassa_resend(oid: int):
    """Касса повторяет уведомление (как при таймауте) — второй ключ выдан не будет."""
    async with session() as s:
        o = await s.get(Order, oid)
    if not o or o.source != "shop" or not o.payment_id:
        raise HTTPException(404, "у заказа нет платежа ЮKassa")
    if not get_settings().yookassa_is_twin:
        raise HTTPException(409, "повтор уведомления доступен только с двойником ЮKassa")
    return await twin_yk.resend(o.payment_id)


class Stress(BaseModel):
    orders: int = Field(50, ge=2, le=200)
    keys: int = Field(10, ge=1, le=200)
    duplicates: int = Field(10, ge=0, le=100)


@router.post("/stress")
async def stress(body: Stress):
    """N параллельных оплат на K ключей + повторные вебхуки. Проверяем: ни один ключ не выдан дважды."""
    run = secrets.token_hex(3)
    async with session() as s:
        p = Product(sku=f"STRESS-{run}", title=f"Нагрузочный тест {run}", kind="key", price=1, active=False, sort=999)
        s.add(p)
        await s.flush()
        await stock.import_keys(s, p, "\n".join(f"TEST-{run}-{i:04d}" for i in range(body.keys)), filename="stress")
        ids = []
        for i in range(body.orders):
            o, _ = await orders.create(s, source="stress", external_id=f"{run}-{i}", lines=[(p, 1, "")])
            ids.append(o.id)
        await s.commit()
        pid = p.id
    t0 = time.perf_counter()
    calls = ids + ids[: body.duplicates]  # первые заказы получают повторное «уведомление» параллельно с первым
    res = await asyncio.gather(*(orders.mark_paid(oid, actor="стресс-тест") for oid in calls), return_exceptions=True)
    ms = int((time.perf_counter() - t0) * 1000)
    errors = [repr(r) for r in res if isinstance(r, Exception)]
    async with session() as s:
        key_ids = list((await s.execute(select(Delivery.key_id).join(Item).where(Item.product_id == pid))).scalars())
        statuses = dict((await s.execute(select(Order.status, func.count()).where(Order.id.in_(ids))
                                         .group_by(Order.status))).all())
        free = await stock.free_count(s, pid)
        # подчищаем тестовые данные
        item_ids = select(Item.id).where(Item.product_id == pid)
        await s.execute(delete(Delivery).where(Delivery.item_id.in_(item_ids)))
        await s.execute(delete(Job).where(Job.order_id.in_(ids)))
        await s.execute(delete(Audit).where(Audit.order_id.in_(ids)))
        await s.execute(delete(Item).where(Item.product_id == pid))
        await s.execute(delete(Key).where(Key.product_id == pid))
        await s.execute(delete(Order).where(Order.id.in_(ids)))
        await s.execute(delete(Batch).where(Batch.product_id == pid))
        await s.execute(delete(Product).where(Product.id == pid))
        await s.commit()
    return {"db": "PostgreSQL · FOR UPDATE SKIP LOCKED" if _pg() else "SQLite · BEGIN IMMEDIATE",
            "orders": body.orders, "keys": body.keys, "duplicate_webhooks": body.duplicates, "ms": ms,
            "issued": len(key_ids), "unique_keys": len(set(key_ids)), "double_issued": len(key_ids) - len(set(key_ids)),
            "delivered": statuses.get("delivered", 0), "waiting": statuses.get("waiting", 0), "left_free": free,
            "paid_calls_ok": sum(1 for r in res if r is True), "paid_calls_duplicate": sum(1 for r in res if r is False),
            "errors": errors[:5]}


def _pg() -> bool:
    from ..db import is_pg
    return is_pg()
