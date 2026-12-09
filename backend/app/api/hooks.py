"""Входящие уведомления об оплате: ЮKassa, WooCommerce, маркетплейс (уникальный код).

Правила для всех источников:
• каждое уведомление пишется в журнал (источник, подпись, результат, время обработки) — видно в админке;
• подлинность: ЮKassa — IP + перечитывание платежа через API; WooCommerce — HMAC-подпись тела;
  маркетплейс — код проверяется запросом к API площадки с нашим токеном;
• идемпотентность: заказ уникален по (источник, внешний id), повтор → 200 «уже обработан», второй ключ не выдаётся;
• 5xx отвечаем только когда хотим повтор от источника (например, касса временно недоступна).
"""
from __future__ import annotations

import html
import json
import time

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select

from .. import orders
from ..db import Order, Product, WebhookEvent, session
from ..http import ApiError
from ..integrations import market, woo, yookassa
from .deps import client_ip

router = APIRouter(prefix="/api/hooks", tags=["вебхуки"])


async def log_event(source: str, *, event: str = "", external_id: str = "", signature: str = "", result: str = "",
                    http_status: int = 200, detail: str = "", body: dict | None = None, order_id: int | None = None,
                    ip: str = "", started: float = 0) -> None:
    async with session() as s:
        s.add(WebhookEvent(source=source, event=event[:60], external_id=str(external_id)[:80], signature=signature,
                           result=result, http_status=http_status, detail=detail[:400], body=body or {},
                           order_id=order_id, ip=ip[:64], ms=int((time.perf_counter() - started) * 1000) if started else 0))
        await s.commit()


# ---------------------------------------------------------------- ЮKassa

async def apply_yookassa(payment_id: str, via: str = "webhook") -> tuple[str, str, int | None]:
    """Перечитать платёж в кассе и применить. Возвращает (result, detail, order_id)."""
    data = await yookassa.fetch(payment_id)
    number = (data.get("metadata") or {}).get("order", "")
    async with session() as s:
        o = (await s.execute(select(Order).where(Order.number == number, Order.source == "shop"))).scalar_one_or_none()
    if not o:
        return "ignored", f"заказ {number or '—'} не найден", None
    if o.payment_id and o.payment_id != data["id"]:
        return "rejected", "платёж не принадлежит заказу", o.id
    status = data.get("status")
    if status == "succeeded":
        if str((data.get("amount") or {}).get("value")) != f"{o.amount:.2f}":
            return "rejected", f"сумма {data.get('amount')} не совпадает с заказом {o.amount}", o.id
        ok = await orders.mark_paid(o.id, payment_id=data["id"], actor=f"ЮKassa ({via})",
                                    detail=f"{o.amount} ₽ · {(data.get('payment_method') or {}).get('title', '')}")
        return ("processed", "оплачен, выдача запущена", o.id) if ok else ("duplicate", "уже обработан ранее", o.id)
    if status == "canceled":
        reason = (data.get("cancellation_details") or {}).get("reason", "")
        async with session() as s:
            await orders.audit(s, "payment_canceled", actor="ЮKassa", order_id=o.id, detail=reason)
            await s.commit()
        return "processed", f"платёж отменён: {reason}", o.id
    return "ignored", f"статус {status}", o.id


@router.post("/yookassa")
async def hook_yookassa(request: Request):
    t0, ip = time.perf_counter(), client_ip(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    event, obj = body.get("event", ""), body.get("object") or {}
    pid = obj.get("id", "")
    if not yookassa.ip_allowed(ip):
        await log_event("yookassa", event=event, external_id=pid, signature="bad", result="rejected", http_status=403,
                        detail=f"IP {ip} не из списка ЮKassa", body=body, ip=ip, started=t0)
        return JSONResponse({"detail": "forbidden"}, 403)
    if body.get("type") != "notification" or not pid:
        await log_event("yookassa", event=event, signature="none", result="rejected", http_status=400,
                        detail="не похоже на уведомление ЮKassa", body=body, ip=ip, started=t0)
        return JSONResponse({"detail": "bad notification"}, 400)
    try:
        result, detail, oid = await apply_yookassa(pid)
    except ApiError as e:  # касса недоступна — отвечаем 500, ЮKassa повторит уведомление
        await log_event("yookassa", event=event, external_id=pid, signature="api", result="error", http_status=500,
                        detail=str(e), body=body, ip=ip, started=t0)
        return JSONResponse({"detail": "retry later"}, 500)
    await log_event("yookassa", event=event, external_id=pid, signature="api", result=result, detail=detail,
                    body=body, order_id=oid, ip=ip, started=t0)
    return {"ok": True, "result": result}


# ---------------------------------------------------------------- WooCommerce

@router.post("/woo")
async def hook_woo(request: Request):
    t0, ip = time.perf_counter(), client_ip(request)
    raw = await request.body()
    topic = request.headers.get("x-wc-webhook-topic", "")
    sig = request.headers.get("x-wc-webhook-signature")
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if not isinstance(body, dict):  # при создании вебхука WooCommerce шлёт ping «webhook_id=N»
        await log_event("woo", event="ping", signature="none", result="ignored", detail=raw[:100].decode(errors="replace"),
                        ip=ip, started=t0)
        return {"ok": True, "result": "ping"}
    if not woo.verify(raw, sig):
        await log_event("woo", event=topic, external_id=str(body.get("id", "")), signature="bad", result="rejected",
                        http_status=401, detail="подпись X-WC-Webhook-Signature не совпала", body=body, ip=ip, started=t0)
        return JSONResponse({"detail": "invalid signature"}, 401)
    w = woo.parse(body)
    if w["status"] not in woo.PAID_STATUSES:
        await log_event("woo", event=topic, external_id=w["id"], signature="ok", result="ignored",
                        detail=f"статус {w['status']} — ждём оплаты", body=body, ip=ip, started=t0)
        return {"ok": True, "result": "ignored"}
    # внимание: журнал пишем только после закрытия сессии — вложенная сессия в SQLite ждала бы сама себя
    dup_id = o = None
    unknown: list[str] = []
    async with session() as s:
        old = await orders.find(s, "woo", w["id"])
        if old and old.status != "created":
            dup_id = old.id
        else:
            lines = []
            for ln in w["lines"]:
                p = (await s.execute(select(Product).where(Product.sku == ln["sku"]))).scalar_one_or_none()
                if p:
                    lines.append((p, ln["qty"], w["email"] if p.ask_account else ""))
                else:
                    unknown.append(ln["sku"] or ln["name"])
            if lines:
                o, _ = await orders.create(s, source="woo", external_id=w["id"], lines=lines, email=w["email"],
                                           amount=w["total"], meta={"woo_order_key": w["order_key"], "name": w["name"],
                                                                    "unknown_skus": unknown})
                await s.commit()
    if dup_id:
        await log_event("woo", event=topic, external_id=w["id"], signature="ok", result="duplicate",
                        detail="уже обработан ранее", body=body, order_id=dup_id, ip=ip, started=t0)
        return {"ok": True, "result": "duplicate"}
    if o is None:
        await log_event("woo", event=topic, external_id=w["id"], signature="ok", result="ignored",
                        detail=f"нет цифровых товаров KeyVault (артикулы: {', '.join(unknown)})", body=body, ip=ip,
                        started=t0)
        return {"ok": True, "result": "ignored"}
    ok = await orders.mark_paid(o.id, payment_id=w["transaction_id"], actor="WooCommerce",
                                detail=f"заказ №{w['id']} на сайте · {w['total']} ₽")
    detail = "оплачен, выдача запущена" + (f" · пропущены чужие артикулы: {', '.join(unknown)}" if unknown else "")
    await log_event("woo", event=topic, external_id=w["id"], signature="ok", result="processed" if ok else "duplicate",
                    detail=detail if ok else "уже обработан ранее", body=body, order_id=o.id, ip=ip, started=t0)
    return {"ok": True, "result": "processed" if ok else "duplicate"}


# ---------------------------------------------------------------- маркетплейс (уникальный код)

def _err_page(title: str, text: str, code: int = 400) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        "<body style='font:16px system-ui;max-width:520px;margin:12vh auto;padding:0 20px;color:#151826'>"
        f"<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><p><a href='/'>На витрину</a></p></body>", status_code=code)


@router.get("/market")
async def hook_market(request: Request):
    t0, ip = time.perf_counter(), client_ip(request)
    code = market.clean_code(request.query_params.getlist("uniquecode"))
    qs = dict(request.query_params)
    if not code:
        await log_event("market", event="redirect", signature="none", result="rejected", http_status=400,
                        detail="нет уникального кода в ссылке", body=qs, ip=ip, started=t0)
        return _err_page("Код покупки не найден", "Откройте ссылку из письма маркетплейса ещё раз.")
    try:
        data = await market.check_code(code)
    except ApiError as e:
        await log_event("market", event="redirect", external_id=code, signature="bad" if not e.retry else "api",
                        result="rejected" if not e.retry else "error", http_status=400 if not e.retry else 502,
                        detail=str(e), body=qs, ip=ip, started=t0)
        if e.retry:
            return _err_page("Маркетплейс не отвечает", "Обновите страницу через минуту — заказ не потеряется.", 502)
        return _err_page("Код не прошёл проверку", "Похоже, ссылка неверна. Напишите продавцу в чат маркетплейса.")
    inv = str(data.get("inv", ""))
    old_token = old_id = o = None
    async with session() as s:
        old = await orders.find(s, "market", inv)
        if old:
            old_token, old_id = old.token, old.id
        else:
            p = (await s.execute(select(Product).where(Product.market_id == int(data.get("id_goods") or 0)))).scalar_one_or_none()
            if p:
                cnt = max(int(data.get("cnt_goods") or 1), 1)
                o, _ = await orders.create(s, source="market", external_id=inv, lines=[(p, cnt, "")],
                                           email=data.get("email") or "", amount=int(float(data.get("amount") or 0)),
                                           meta={"unique_code": code, "id_goods": data.get("id_goods"),
                                                 "date_pay": data.get("date_pay")})
                await s.commit()
    if old_token:
        await log_event("market", event="unique-code", external_id=inv, signature="api", result="duplicate",
                        detail="повторный переход — открываем тот же заказ", body=qs, order_id=old_id, ip=ip, started=t0)
        return RedirectResponse(f"/o/{old_token}", status_code=303)
    if o is None:
        await log_event("market", event="unique-code", external_id=inv, signature="api", result="ignored",
                        detail=f"товар id_goods={data.get('id_goods')} не привязан", body=data, ip=ip, started=t0)
        return _err_page("Товар не настроен", "Продавец уже получил уведомление. Напишите ему в чат маркетплейса.", 404)
    ok = await orders.mark_paid(o.id, payment_id=inv, actor="Маркетплейс", detail=f"счёт {inv} · {o.amount} ₽")
    if ok:  # отметить на площадке «товар доставлен» — заданием, с повторами
        async with session() as s:
            orders.job(s, "market_ack", o.id, code=code)
            await s.commit()
    await log_event("market", event="unique-code", external_id=inv, signature="api",
                    result="processed" if ok else "duplicate", detail=f"код {code[:4]}… проверен, выдача запущена",
                    body=data, order_id=o.id, ip=ip, started=t0)
    return RedirectResponse(f"/o/{o.token}", status_code=303)
