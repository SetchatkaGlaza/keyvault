"""Воркер заданий (outbox): партнёрский API, письма, Telegram, заметки WooCommerce, алерты.

Задание создаётся в той же транзакции, что и выдача, поэтому не теряется: если процесс упадёт после
коммита, задание выполнится после перезапуска. Временные ошибки (сеть, 5xx, 429, таймаут) повторяются
с паузами из настроек; постоянные (4xx: «аккаунт не найден») — сразу в «ручную обработку».

Захват заданий: в PostgreSQL — SELECT … FOR UPDATE SKIP LOCKED (можно запускать несколько воркеров),
в SQLite — один воркер в процессе приложения.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select, update

from . import bot, mail, orders
from .config import get_settings
from .db import Job, Order, Product, is_pg, now, session
from .http import ApiError
from .integrations import market, partner, woo

log = logging.getLogger("jobs")
GENERIC_BACKOFF = [5, 30, 120, 600, 1800]
_wake = asyncio.Event()
_running: set[asyncio.Task] = set()
CONCURRENCY = 8


def wake() -> None:
    """Разбудить воркер сразу (после коммита нового задания), не дожидаясь следующего тика."""
    _wake.set()


async def claim(limit: int) -> list[int]:
    async with session(immediate=True) as s:
        q = (select(Job.id).where(Job.status == "pending", Job.next_run_at <= now())
             .order_by(Job.next_run_at, Job.id).limit(limit))
        if is_pg():
            q = q.with_for_update(skip_locked=True)
        ids = list((await s.execute(q)).scalars())
        if ids:
            await s.execute(update(Job).where(Job.id.in_(ids)).values(status="running"))
        await s.commit()
        return ids


async def run_job(job_id: int) -> None:
    async with session() as s:
        j = await s.get(Job, job_id)
        kind, order_id, item_id, payload, attempt = j.kind, j.order_id, j.item_id, dict(j.payload), j.attempts + 1
        j.attempts = attempt
        await s.commit()
    err: Exception | None = None
    try:
        await HANDLERS[kind](order_id, item_id, payload)
    except Exception as e:  # noqa: BLE001 — любая ошибка задания фиксируется и решается ниже
        err = e
    async with session() as s:
        j = await s.get(Job, job_id)
        if err is None:
            j.status, j.done_at, j.last_error = "done", now(), ""
            await s.commit()
            return
        retry = not isinstance(err, ApiError) or err.retry
        backoff = get_settings().backoff if kind == "partner" else GENERIC_BACKOFF
        j.last_error = f"попытка {attempt}: {err}"[:400]
        if retry and attempt < j.max_attempts:
            j.status = "pending"
            j.next_run_at = now() + timedelta(seconds=backoff[min(attempt - 1, len(backoff) - 1)])
        else:
            j.status = "failed"
        failed = j.status == "failed"
        await orders.audit(s, "job_failed" if failed else "job_retry", order_id=order_id,
                           detail=f"{kind} · {j.last_error}")
        await s.commit()
    log.warning("задание %s #%s: %s", kind, job_id, err)
    if failed and kind == "partner" and order_id:
        await orders.fulfill(order_id)   # проваленное задание партнёра переводит заказ в «ручную обработку»


async def run_safe(job_id: int) -> None:
    """Если упал сам учёт задания (БД недоступна и т. п.) — вернуть его в очередь, а не оставить «running»."""
    try:
        await run_job(job_id)
    except Exception:  # noqa: BLE001
        log.exception("задание #%s: сбой учёта, вернём в очередь", job_id)
        try:
            async with session() as s:
                await s.execute(update(Job).where(Job.id == job_id, Job.status == "running")
                                .values(status="pending", next_run_at=now() + timedelta(seconds=10)))
                await s.commit()
        except Exception:  # noqa: BLE001
            log.exception("задание #%s: не удалось вернуть в очередь — вернётся при перезапуске", job_id)


async def _order(order_id: int) -> Order:
    async with session() as s:
        return await orders.load(s, order_id)


# ---------------------------------------------------------------- обработчики

async def h_partner(order_id, item_id, payload) -> None:
    o = await _order(order_id)
    if o.status == "refunded":
        return
    it = next(i for i in o.items if i.id == item_id)
    res = await partner.activate(it.product.partner_plan, it.account or o.email, o.number,
                                 idem=f"{o.number}-{it.id}-{payload.get('unit', 1)}")
    await orders.partner_result(item_id, partner.render(res))
    wake()


async def h_email(order_id, item_id, payload) -> None:
    o = await _order(order_id)
    async with session() as s:
        await mail.send_order(s, o, payload["template"])
        await s.commit()


async def h_tg(order_id, item_id, payload) -> None:
    o = await _order(order_id)
    await bot.send_order(o, payload["template"])


async def h_woo_note(order_id, item_id, payload) -> None:
    o = await _order(order_id)
    t = payload["template"]
    url = orders.order_url(o)
    if t == "delivered":
        await woo.note_and_complete(o.external_id, f"Ваш заказ готов: ключи и файлы на странице {url}\n"
                                                   "Ссылка личная, не пересылайте её.")
    elif t == "waiting":
        await woo.note_and_complete(o.external_id, "Оплата получена. Товар закончился на складе — ключ придёт "
                                                   f"автоматически, как только пополним склад: {url}", complete=False)
    elif t == "replaced":
        await woo.note_and_complete(o.external_id, f"Ключ заменён. Новый ключ: {url}", complete=False)
    elif t == "refunded":
        await woo.mark_refunded(o.external_id, "Заказ возвращён, ключи аннулированы.")


async def h_market_ack(order_id, item_id, payload) -> None:
    await market.mark_delivered(payload["code"])


async def h_alert(order_id, item_id, payload) -> None:
    ev = payload.get("event")
    if ev == "low_stock":
        async with session() as s:
            p = await s.get(Product, payload["product_id"])
        text = (f"⚠️ <b>Склад: {p.title}</b>\nОсталось ключей: <b>{payload['left']}</b> (порог {p.low_stock}).\n"
                "Загрузите новую партию в админке → Склад.")
    else:
        o = await _order(order_id)
        what = ", ".join(it.product.title for it in o.items)
        if ev == "waiting":
            text = f"⏳ <b>{o.number} ждёт ключ</b>\n{what}\nСклад пуст — заказ выдастся сам после загрузки партии."
        elif ev == "manual":
            text = (f"🛠 <b>{o.number}: ручная обработка</b>\n{what}\nПартнёрский API не выдал подписку после всех "
                    "попыток. Админка → Ручная обработка: повторить или выдать вручную.")
        elif ev == "refund_failed":
            text = f"❗ <b>{o.number}: возврат не прошёл</b>\n{payload.get('error', '')}"
        else:
            text = f"ℹ️ {o.number}: {ev}"
    await bot.alert(text)


HANDLERS = {"partner": h_partner, "email": h_email, "tg": h_tg, "woo_note": h_woo_note, "market_ack": h_market_ack,
            "alert": h_alert}


# ---------------------------------------------------------------- цикл

async def recover() -> int:
    """После перезапуска: задания, зависшие в running (процесс упал посреди), возвращаем в очередь."""
    async with session() as s:
        r = await s.execute(update(Job).where(Job.status == "running").values(status="pending"))
        await s.commit()
        return r.rowcount or 0


async def tick() -> int:
    free = CONCURRENCY - len(_running)
    if free <= 0:
        return 0
    ids = await claim(free)
    for jid in ids:
        t = asyncio.create_task(run_safe(jid), name=f"job-{jid}")
        _running.add(t)
        t.add_done_callback(_running.discard)
    return len(ids)


async def drain(timeout: float = 30) -> None:
    """Для тестов и пульта демо: выполнить всё, что готово к запуску, и дождаться завершения."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        n = await tick()
        if _running:
            await asyncio.gather(*list(_running), return_exceptions=True)
        elif n == 0:
            return


async def loop() -> None:
    await recover()
    while True:
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("воркер заданий: ошибка цикла")
        _wake.clear()
        try:
            await asyncio.wait_for(_wake.wait(), 1.0)
        except TimeoutError:
            pass
