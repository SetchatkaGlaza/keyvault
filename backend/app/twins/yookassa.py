"""Двойник ЮKassa API v3: платежи, возвраты, страница оплаты, уведомления.

Форматы как у настоящей кассы (https://yookassa.ru/developers/api): Basic-авторизация shopId:secretKey,
обязательный Idempotence-Key, тот же ключ — тот же платёж. Уведомление payment.succeeded уходит на адрес
магазина; магазин ему не верит на слово и перечитывает платёж через GET /v3/payments/{id}.

Карты на странице оплаты: любая — успех, номер на …0002 — отказ банка. Кнопка «Повторить уведомление» есть
только у двойника: так проверяется, что повтор не выдаёт второй ключ.
"""
from __future__ import annotations

import asyncio
import base64
import html
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import httpx
from fastapi import APIRouter, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..config import get_settings
from . import store

router = APIRouter(prefix="/twin/yookassa", include_in_schema=False)
SHOP_ID, SECRET = "506070", "test_kv_demo_secret"
NAME = "yookassa"


def _db() -> dict:
    return store.load(NAME, {"payments": {}, "idem": {}, "refunds": {}})


def _err(code: int, text: str, param: str | None = None, kind: str | None = None):
    body = {"type": "error", "id": str(uuid.uuid4()),
            "code": kind or ("invalid_request" if code == 400 else "invalid_credentials" if code == 401 else "not_found"),
            "description": text}
    if param:
        body["parameter"] = param
    return JSONResponse(body, status_code=code)


def _auth_ok(authorization: str | None) -> bool:
    if not authorization or not authorization.lower().startswith("basic "):
        return False
    try:
        user, pwd = base64.b64decode(authorization[6:]).decode().split(":", 1)
    except Exception:
        return False
    return user == SHOP_ID and pwd == SECRET


def _iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


@router.post("/v3/payments")
async def create_payment(request: Request, idempotence_key: str | None = Header(None, alias="Idempotence-Key"),
                         authorization: str | None = Header(None)):
    if not _auth_ok(authorization):
        return _err(401, "Login and password are incorrect")
    if not idempotence_key:
        return _err(400, "Idempotence key is missing", "Idempotence-Key")
    db = _db()
    if idempotence_key in db["idem"]:
        return _public(db["payments"][db["idem"][idempotence_key]])
    body = await request.json()
    amount = body.get("amount") or {}
    try:
        value = Decimal(str(amount.get("value")))
        assert value > 0
    except Exception:
        return _err(400, "Invalid amount", "amount.value")
    receipt = body.get("receipt")
    if receipt:
        cust = receipt.get("customer") or {}
        if not cust.get("email") and not cust.get("phone"):
            return _err(400, "Receipt customer contact is missing", "receipt.customer")
        total = sum(Decimal(str(i["amount"]["value"])) * Decimal(str(i["quantity"])) for i in receipt.get("items", []))
        if total != value:
            return _err(400, "Sum of receipt items doesn't match payment amount", "receipt.items")
    pid = f"{uuid.uuid4().hex[:8]}-000f-5000-{uuid.uuid4().hex[:4]}-{uuid.uuid4().hex[:12]}"
    st = get_settings()
    conf = body.get("confirmation") or {}
    d = {"id": pid, "status": "pending", "paid": False,
         "amount": {"value": f"{value:.2f}", "currency": amount.get("currency", "RUB")},
         "confirmation": {"type": "redirect", "confirmation_url": f"{st.public_url.rstrip('/')}/twin/yookassa/checkout/{pid}",
                          "return_url": conf.get("return_url", st.public_url)},
         "created_at": _iso(), "description": body.get("description", ""), "metadata": body.get("metadata") or {},
         "recipient": {"account_id": SHOP_ID, "gateway_id": "2000002"}, "refundable": False, "test": True,
         "_receipt": receipt or {}}
    db["payments"][pid] = d
    db["idem"][idempotence_key] = pid
    store.save(NAME)
    return _public(d)


@router.get("/v3/payments/{pid}")
async def get_payment(pid: str, authorization: str | None = Header(None)):
    if not _auth_ok(authorization):
        return _err(401, "Login and password are incorrect")
    d = _db()["payments"].get(pid)
    if not d:
        return _err(404, "Payment not found")
    return _public(d)


@router.post("/v3/refunds")
async def create_refund(request: Request, idempotence_key: str | None = Header(None, alias="Idempotence-Key"),
                        authorization: str | None = Header(None)):
    if not _auth_ok(authorization):
        return _err(401, "Login and password are incorrect")
    if not idempotence_key:
        return _err(400, "Idempotence key is missing", "Idempotence-Key")
    db = _db()
    if idempotence_key in db["refunds"]:
        return db["refunds"][idempotence_key]
    body = await request.json()
    p = db["payments"].get(body.get("payment_id", ""))
    if not p:
        return _err(404, "Payment not found")
    if p["status"] != "succeeded":
        return _err(400, "Payment is not succeeded", "payment_id")
    value = Decimal(str((body.get("amount") or {}).get("value", "0")))
    left = Decimal(p["amount"]["value"]) - Decimal(p.get("refunded_amount", {}).get("value", "0"))
    if value <= 0 or value > left:
        return _err(400, "Refund amount exceeds payment amount", "amount")
    p["refunded_amount"] = {"value": f"{Decimal(p.get('refunded_amount', {}).get('value', '0')) + value:.2f}",
                            "currency": "RUB"}
    if Decimal(p["refunded_amount"]["value"]) >= Decimal(p["amount"]["value"]):
        p["refundable"] = False
    r = {"id": str(uuid.uuid4()), "payment_id": p["id"], "status": "succeeded", "created_at": _iso(),
         "amount": {"value": f"{value:.2f}", "currency": "RUB"}, "description": body.get("description", "")}
    db["refunds"][idempotence_key] = r
    store.save(NAME)
    return r


async def _notify(d: dict, event: str) -> dict:
    st = get_settings()
    payload = {"type": "notification", "event": event, "object": _public(d)}
    async with httpx.AsyncClient(timeout=15) as c:
        for attempt in range(3):
            try:
                r = await c.post(f"{st.internal_url}/api/hooks/yookassa", json=payload)
                if r.status_code < 500:
                    try:
                        return {"status": r.status_code} | r.json()
                    except ValueError:
                        return {"status": r.status_code}
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1 + attempt)
    return {"error": "магазин не ответил"}


PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Оплата · двойник ЮKassa</title><style>
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f2f3f5;color:#1b1d21}}
.top{{background:#fff;border-bottom:1px solid #e3e5e8;padding:14px 24px;display:flex;justify-content:space-between;align-items:center}}
.logo{{font-weight:800;font-size:18px}}.logo b{{color:#0070f0}}.demo{{font-size:12px;background:#fff4d6;color:#7a5600;padding:4px 10px;border-radius:99px}}
.wrap{{max-width:880px;margin:32px auto;display:grid;grid-template-columns:1.2fr 1fr;gap:20px;padding:0 16px}}
.card{{background:#fff;border-radius:16px;padding:24px;box-shadow:0 1px 2px #0000000d}}
h1{{font-size:22px;margin:0 0 4px}}.muted{{color:#6b7280;font-size:13px}}
.tabs{{display:flex;gap:8px;margin:16px 0 4px}}.tab{{flex:1;text-align:center;padding:10px;border:1px solid #d6d9de;border-radius:10px;font-weight:600;font-size:14px}}
.tab.on{{border-color:#0070f0;background:#eef5ff;color:#0058c0}}
label{{display:block;font-size:13px;color:#6b7280;margin:14px 0 6px}}
input{{width:100%;padding:12px 14px;border:1px solid #d6d9de;border-radius:10px;font:inherit}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}
.pay{{width:100%;margin-top:20px;padding:14px;border:0;border-radius:10px;background:#0070f0;color:#fff;font:600 16px system-ui;cursor:pointer}}
.cancel{{background:none;border:0;color:#6b7280;margin-top:10px;width:100%;cursor:pointer;font:inherit}}
.sum{{font-size:30px;font-weight:800;margin:6px 0 14px}}.li{{display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-top:1px solid #eef0f2;font-size:14px}}
.hint{{font-size:12px;color:#6b7280;margin-top:14px;background:#f6f7f9;border-radius:10px;padding:10px 12px}}
@media(max-width:720px){{.wrap{{grid-template-columns:1fr}}}}
</style></head><body><div class="top"><div class="logo">ю<b>Kassa</b></div><span class="demo">Двойник · деньги не списываются</span></div>
<div class="wrap"><form class="card" method="post"><h1>Оплата заказа</h1><div class="muted">{shop} · платёж {pid_short}</div>
<div class="tabs"><span class="tab on">Банковская карта</span><span class="tab">СБП</span><span class="tab">SberPay</span></div>
<label>Номер карты</label><input name="card" value="5555 5555 5555 4477" inputmode="numeric" autocomplete="off">
<div class="row"><div><label>Срок</label><input value="12/30"></div><div><label>CVC</label><input value="123"></div></div>
<button class="pay" name="action" value="pay">Заплатить {amount} ₽</button>
<button class="cancel" name="action" value="cancel">Вернуться в магазин без оплаты</button>
<div class="hint">Тестовая карта: любая — успешная оплата, номер на …0002 — отказ банка.</div></form>
<div class="card"><div class="muted">К оплате</div><div class="sum">{amount} ₽</div><div>{desc}</div>{items}
<div class="hint">Чек по 54-ФЗ придёт на {receipt_to}</div></div></div></body></html>"""


@router.get("/checkout/{pid}", response_class=HTMLResponse)
async def checkout(pid: str):
    d = _db()["payments"].get(pid)
    if not d:
        raise HTTPException(404, "Платёж не найден")
    if d["status"] != "pending":
        return RedirectResponse(d["confirmation"]["return_url"], status_code=303)
    r = d.get("_receipt") or {}
    items = "".join(f"<div class='li'><span>{html.escape(i['description'])} × {i['quantity'].replace('.00', '')}</span>"
                    f"<span style='white-space:nowrap'>{i['amount']['value'].replace('.00', '')} ₽</span></div>"
                    for i in r.get("items", []))
    to = (r.get("customer") or {}).get("email") or "не передан"
    return PAGE.format(shop=html.escape(get_settings().shop_name), pid_short=pid[:8],
                       amount=d["amount"]["value"].replace(".00", ""), desc=html.escape(d["description"]),
                       items=items, receipt_to=html.escape(to))


@router.post("/checkout/{pid}")
async def checkout_submit(pid: str, action: str = Form("pay"), card: str = Form("")):
    db = _db()
    d = db["payments"].get(pid)
    if not d:
        raise HTTPException(404, "Платёж не найден")
    if d["status"] == "pending":
        if action == "pay" and not card.replace(" ", "").endswith("0002"):
            digits = card.replace(" ", "") or "5555555555554477"
            d.update(status="succeeded", paid=True, captured_at=_iso(), refundable=True,
                     payment_method={"type": "bank_card", "id": d["id"], "saved": False, "title": f"Bank card *{digits[-4:]}",
                                     "card": {"first6": digits[:6], "last4": digits[-4:], "card_type": "MasterCard"}},
                     income_amount={"value": f"{Decimal(d['amount']['value']) * Decimal('0.965'):.2f}", "currency": "RUB"})
            if d.get("_receipt"):
                d["receipt_registration"] = "succeeded"
            event = "payment.succeeded"
        else:
            reason = "insufficient_funds" if action == "pay" else "expired_on_confirmation"
            d.update(status="canceled", cancellation_details={"party": "payment_network" if action == "pay" else "merchant",
                                                               "reason": reason})
            event = "payment.canceled"
        store.save(NAME)
        await _notify(d, event)
    return RedirectResponse(d["confirmation"]["return_url"], status_code=303)


@router.post("/_emu/resend/{pid}")
async def resend(pid: str):
    """Только двойник: повторить уведомление, как касса делает при отсутствии ответа 200."""
    d = _db()["payments"].get(pid)
    if not d or d["status"] == "pending":
        raise HTTPException(400, "У платежа ещё нет итогового статуса")
    return {"ok": True, "shop_response": await _notify(d, f"payment.{d['status']}")}


@router.get("/_emu/payments")
async def emu_list():
    return {"payments": [_public(p) for p in list(_db()["payments"].values())[-50:]][::-1]}
