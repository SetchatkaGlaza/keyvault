"""Двойник магазина на WordPress + WooCommerce.

Как в жизни: у заказчика уже есть сайт на WooCommerce, товары с артикулами (SKU). После оплаты WooCommerce
шлёт вебхук order.updated на KeyVault: тело — заказ в формате REST API v3, подпись в заголовке
X-WC-Webhook-Signature = base64(HMAC-SHA256(тело, секрет вебхука)). KeyVault выдаёт ключи и через REST API
(/wp-json/wc/v3, Basic-авторизация consumer key / secret) пишет покупателю заметку со ссылкой на ключи
и переводит заказ в «Выполнен».

Страницы двойника: /twin/woo/ — витрина «чужого» сайта, /twin/woo/order/<id> — «Мой аккаунт → Заказ».
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import secrets
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..config import get_settings
from . import store

router = APIRouter(prefix="/twin/woo", include_in_schema=False)
NAME = "woo"
CK, CS = "ck_twin_8f3a2b1c9d0e", "cs_twin_5e6f7a8b9c0d"
WEBHOOK_SECRET = "whsec-twin-woo-7c1d"
SITE = "Байт · софт и игры"

# Каталог «чужого» сайта: свои id и цены, общий с KeyVault только артикул (SKU)
CATALOG = [
    {"id": 101, "sku": "STAR-STD", "name": "Звёздный рубеж — ключ активации", "price": 1290},
    {"id": 102, "sku": "SHIELD-1Y", "name": "Антивирус «Щит Про», 1 год, 2 устройства", "price": 1490},
    {"id": 103, "sku": "VPN-30", "name": "VPN «Сеть+» на 30 дней", "price": 299},
    {"id": 104, "sku": "PRESETS-NL", "name": "Пресеты «Северный свет» (40 шт.)", "price": 590},
]


def _db() -> dict:
    return store.load(NAME, {"orders": {}, "next": 3201, "deliveries": []})


def _iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _auth_ok(authorization: str | None, request: Request) -> bool:
    q = request.query_params
    if q.get("consumer_key") == CK and q.get("consumer_secret") == CS:
        return True
    if not authorization or not authorization.lower().startswith("basic "):
        return False
    try:
        return base64.b64decode(authorization[6:]).decode() == f"{CK}:{CS}"
    except Exception:
        return False


def _err(code: int, wc_code: str, msg: str):
    return JSONResponse({"code": wc_code, "message": msg, "data": {"status": code}}, status_code=code)


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


async def fire(order: dict, *, topic: str = "order.updated", tamper: bool = False) -> dict:
    """Отправить вебхук, как WooCommerce: тело — заказ, подпись — HMAC тела."""
    st = get_settings()
    body = json.dumps({k: v for k, v in order.items() if not k.startswith("_")}, ensure_ascii=False).encode()
    sig = sign(body) if not tamper else sign(body, "wrong-secret")
    delivery = secrets.randbelow(10 ** 6)
    headers = {"Content-Type": "application/json", "X-WC-Webhook-Source": f"{st.public_url.rstrip('/')}/twin/woo/",
               "X-WC-Webhook-Topic": topic, "X-WC-Webhook-Resource": topic.split(".")[0],
               "X-WC-Webhook-Event": topic.split(".")[1], "X-WC-Webhook-Signature": sig, "X-WC-Webhook-ID": "7",
               "X-WC-Webhook-Delivery-ID": str(delivery), "User-Agent": "WooCommerce/10.3 Hookshot (WordPress/6.9)"}
    res: dict = {"delivery_id": delivery}
    async with httpx.AsyncClient(timeout=15) as c:
        try:
            r = await c.post(f"{st.internal_url}/api/hooks/woo", content=body, headers=headers)
            res |= {"status": r.status_code, "response": r.text[:300]}
        except httpx.HTTPError as e:
            res |= {"status": 0, "response": type(e).__name__}
    db = _db()
    db["deliveries"] = (db["deliveries"] + [{"at": _iso(), "order": order["id"], "topic": topic,
                                             "status": res["status"], "tamper": tamper}])[-50:]
    store.save(NAME)
    return res


# ---------------------------------------------------------------- REST API (то, что вызывает KeyVault)

@router.get("/wp-json/wc/v3/orders/{oid}")
async def get_order(oid: int, request: Request, authorization: str | None = Header(None)):
    if not _auth_ok(authorization, request):
        return _err(401, "woocommerce_rest_cannot_view", "Sorry, you cannot view this resource.")
    o = _db()["orders"].get(str(oid))
    if not o:
        return _err(404, "woocommerce_rest_shop_order_invalid_id", "Invalid ID.")
    return o


@router.put("/wp-json/wc/v3/orders/{oid}")
async def update_order(oid: int, request: Request, authorization: str | None = Header(None)):
    if not _auth_ok(authorization, request):
        return _err(401, "woocommerce_rest_cannot_edit", "Sorry, you are not allowed to edit this resource.")
    db = _db()
    o = db["orders"].get(str(oid))
    if not o:
        return _err(404, "woocommerce_rest_shop_order_invalid_id", "Invalid ID.")
    body = await request.json()
    if body.get("status") in ("completed", "refunded", "processing", "cancelled", "on-hold"):
        o["status"] = body["status"]
        o["date_modified"] = _iso()
        if body["status"] == "completed":
            o["date_completed"] = _iso()
    store.save(NAME)
    return o


@router.post("/wp-json/wc/v3/orders/{oid}/notes")
async def add_note(oid: int, request: Request, authorization: str | None = Header(None)):
    if not _auth_ok(authorization, request):
        return _err(401, "woocommerce_rest_cannot_create", "Sorry, you are not allowed to create resources.")
    db = _db()
    o = db["orders"].get(str(oid))
    if not o:
        return _err(404, "woocommerce_rest_shop_order_invalid_id", "Invalid ID.")
    body = await request.json()
    note = {"id": len(o.setdefault("_notes", [])) + 1, "author": "KeyVault", "date_created": _iso(),
            "note": str(body.get("note", ""))[:2000], "customer_note": bool(body.get("customer_note"))}
    o["_notes"].append(note)
    store.save(NAME)
    return JSONResponse(note, status_code=201)


# ---------------------------------------------------------------- страницы «чужого» сайта

CSS = """*{box-sizing:border-box}body{margin:0;font:15px/1.5 Georgia,'Times New Roman',serif;background:#f7f5f2;color:#222}
header{background:#1f2a44;color:#fff;padding:18px 32px;display:flex;justify-content:space-between;align-items:center}
header b{font-size:22px;letter-spacing:.02em}header span{font:12px system-ui;background:#ffffff22;padding:4px 10px;border-radius:99px}
nav{background:#fff;border-bottom:1px solid #e5e1da;padding:10px 32px;font:14px system-ui;color:#555}
main{max-width:980px;margin:28px auto;padding:0 20px}h1{font-weight:normal;font-size:28px;margin:0 0 18px}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:18px}.p{background:#fff;border:1px solid #e5e1da;padding:16px}
.p .img{height:120px;background:linear-gradient(135deg,#dfe6f3,#c7d3ea);display:grid;place-items:center;font:700 13px system-ui;color:#1f2a44;margin-bottom:12px}
.p h3{font-size:16px;font-weight:normal;margin:0 0 6px;min-height:48px}.price{font:700 18px system-ui;color:#1f2a44}
.sku{font:12px system-ui;color:#888}button,.btn{background:#7f54b3;color:#fff;border:0;padding:10px 16px;font:600 14px system-ui;cursor:pointer;display:inline-block;text-decoration:none;margin-top:10px}
form.co{background:#fff;border:1px solid #e5e1da;padding:22px;max-width:520px}label{display:block;font:13px system-ui;color:#555;margin:12px 0 4px}
input,select{width:100%;padding:10px;border:1px solid #ccc;font:15px system-ui}table{width:100%;border-collapse:collapse;background:#fff}
td,th{border:1px solid #e5e1da;padding:10px;text-align:left;font:14px system-ui}.note{background:#f0ebf8;border-left:4px solid #7f54b3;padding:12px 14px;margin:10px 0;font:14px system-ui}
.st{display:inline-block;padding:3px 10px;font:600 12px system-ui;border-radius:3px}.st-processing{background:#c6e1c6;color:#5b841b}.st-completed{background:#c8d7e1;color:#2e4453}.st-refunded{background:#eee;color:#777}
.demo{font:12px system-ui;color:#7a5600;background:#fff4d6;padding:8px 12px;margin-bottom:18px}
"""


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang=ru><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)} — {SITE}</title><style>{CSS}</style></head><body><header><b>{SITE}</b>"
            f"<span>WordPress + WooCommerce · двойник</span></header><nav>Главная · Каталог · Мой аккаунт · Корзина</nav>"
            f"<main>{body}</main></body></html>")


@router.get("/", response_class=HTMLResponse)
async def shop():
    cards = "".join(
        f"<div class=p><div class=img>{html.escape(p['sku'])}</div><h3>{html.escape(p['name'])}</h3>"
        f"<div class=price>{p['price']:,} ₽".replace(",", " ") + f"</div><div class=sku>Артикул: {p['sku']}</div>"
        f"<a class=btn href='/twin/woo/checkout/{p['id']}'>Купить</a></div>" for p in CATALOG)
    return _page("Каталог", "<div class=demo>Это двойник чужого сайта на WooCommerce. Ключи для него выдаёт KeyVault: "
                 "после оплаты WooCommerce шлёт подписанный вебхук, а KeyVault пишет покупателю заметку со ссылкой.</div>"
                 f"<h1>Цифровые товары</h1><div class=grid>{cards}</div>")


@router.get("/checkout/{pid}", response_class=HTMLResponse)
async def checkout(pid: int):
    p = next((x for x in CATALOG if x["id"] == pid), None)
    if not p:
        raise HTTPException(404)
    return _page("Оформление заказа", f"<h1>Оформление заказа</h1><form class=co method=post>"
                 f"<p><b>{html.escape(p['name'])}</b><br>{p['price']} ₽</p>"
                 "<label>Количество</label><select name=qty><option>1</option><option>2</option><option>3</option></select>"
                 "<label>Имя</label><input name=name value='Ольга'>"
                 "<label>E-mail</label><input name=email value='olga@example.ru'>"
                 "<label>Оплата</label><select><option>Банковская карта (тестовый шлюз)</option></select>"
                 "<button>Оплатить заказ</button></form>")


@router.post("/checkout/{pid}")
async def checkout_submit(pid: int, qty: int = Form(1), name: str = Form(""), email: str = Form("")):
    p = next((x for x in CATALOG if x["id"] == pid), None)
    if not p:
        raise HTTPException(404)
    o = await create_paid_order(p, max(1, min(qty, 3)), name or "Покупатель", email or "buyer@example.ru")
    asyncio.create_task(fire(o))
    return RedirectResponse(f"/twin/woo/order/{o['id']}?key={o['order_key']}", status_code=303)


async def create_paid_order(p: dict, qty: int, name: str, email: str) -> dict:
    db = _db()
    oid = db["next"]
    db["next"] += 1
    total = p["price"] * qty
    o = {"id": oid, "parent_id": 0, "number": str(oid), "order_key": "wc_order_" + secrets.token_hex(6),
         "created_via": "checkout", "status": "processing", "currency": "RUB", "date_created": _iso(),
         "date_modified": _iso(), "date_paid": _iso(), "total": f"{total:.2f}", "customer_id": 0,
         "billing": {"first_name": name, "last_name": "", "email": email, "phone": ""},
         "payment_method": "card_gateway", "payment_method_title": "Банковская карта",
         "transaction_id": "tx_" + secrets.token_hex(5),
         "line_items": [{"id": oid * 10 + 1, "name": p["name"], "product_id": p["id"], "variation_id": 0,
                         "quantity": qty, "subtotal": f"{total:.2f}", "total": f"{total:.2f}", "sku": p["sku"],
                         "price": p["price"]}],
         "_notes": []}
    db["orders"][str(oid)] = o
    store.save(NAME)
    return o


@router.get("/order/{oid}", response_class=HTMLResponse)
async def order_page(oid: int, key: str = ""):
    o = _db()["orders"].get(str(oid))
    if not o or o["order_key"] != key:
        raise HTTPException(404, "Заказ не найден")
    li = o["line_items"][0]
    notes = "".join(f"<div class=note><small>{n['date_created'].replace('T', ' ')}</small><br>{_linkify(n['note'])}</div>"
                    for n in o["_notes"] if n["customer_note"]) or "<p style='font:14px system-ui;color:#888'>Заметок пока нет — обновите страницу через пару секунд.</p>"
    st_name = {"processing": "Обработка", "completed": "Выполнен", "refunded": "Возвращён"}.get(o["status"], o["status"])
    return _page(f"Заказ №{oid}", f"<h1>Заказ №{oid}</h1><p>Статус: <span class='st st-{o['status']}'>{st_name}</span></p>"
                 f"<table><tr><th>Товар</th><th>Кол-во</th><th>Сумма</th></tr><tr><td>{html.escape(li['name'])}<br>"
                 f"<span class=sku>Артикул: {li['sku']}</span></td><td>{li['quantity']}</td><td>{li['total'].replace('.00', '')} ₽</td></tr></table>"
                 f"<h2 style='font-weight:normal;margin-top:26px'>Заметки к заказу</h2>{notes}"
                 "<script>setTimeout(()=>{if(!document.querySelector('.note'))location.reload()},2500)</script>")


def _linkify(text: str) -> str:
    out = html.escape(text)
    import re
    return re.sub(r"(https?://[^\s<]+)", r"<a href='\1'>\1</a>", out).replace("\n", "<br>")


@router.get("/_emu/state")
async def emu_state():
    db = _db()
    return {"orders": [{k: v for k, v in o.items() if k != "_notes"} | {"notes": len(o.get("_notes", []))}
                       for o in list(db["orders"].values())[-20:]][::-1], "deliveries": db["deliveries"][::-1]}


@router.post("/_emu/order")
async def emu_order(body: dict):
    """Для пульта демо: оформить и оплатить заказ одной кнопкой (tamper=true — с неверной подписью)."""
    p = next((x for x in CATALOG if x["sku"] == body.get("sku", "STAR-STD")), CATALOG[0])
    o = await create_paid_order(p, int(body.get("qty", 1)), body.get("name", "Ольга"), body.get("email", "olga@example.ru"))
    res = await fire(o, tamper=bool(body.get("tamper")))
    return {"order": o["id"], "url": f"/twin/woo/order/{o['id']}?key={o['order_key']}", "webhook": res}


@router.post("/_emu/redeliver/{oid}")
async def emu_redeliver(oid: int):
    o = _db()["orders"].get(str(oid))
    if not o:
        raise HTTPException(404)
    return await fire(o)
