"""Двойник маркетплейса цифровых товаров по схеме Digiseller (Plati.market и др.): «уникальный код».

Сценарий как в жизни:
1. Покупатель платит на маркетплейсе; тот перенаправляет его на адрес продавца ?uniquecode=XXXXXXXXXXXXXXXX.
2. Продавец получает токен: POST /api/apilogin {seller_id, timestamp, sign=sha256(api_key+timestamp)}.
3. Проверяет код: GET /api/purchases/unique-code/{code}?token=… → inv (номер счёта), id_goods, email, cnt_goods,
   amount и unique_code_state (1 — не проверен, 5 — проверен, но не доставлен, 2/3 — доставлен).
4. По inv заказ создаётся один раз: повторный переход по той же ссылке открывает тот же заказ.
"""
from __future__ import annotations

import hashlib
import html
import secrets
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..config import get_settings
from . import store

router = APIRouter(prefix="/twin/market", include_in_schema=False)
NAME = "market"
SELLER_ID, API_KEY = "771234", "TWINMARKETAPIKEY0042"
MARKET = "Игромаркет"

# Товары продавца на маркетплейсе: id_goods ↔ market_id у товара в KeyVault
GOODS = [
    {"id": 3810021, "name": "Звёздный рубеж: Deluxe Edition", "price": 1990, "sku": "STAR-DLX"},
    {"id": 3810022, "name": "Подарочная карта 1000 ₽", "price": 1050, "sku": "GIFT-1000"},
    {"id": 3810023, "name": "Офисный пакет Pro (бессрочная лицензия)", "price": 3990, "sku": "OFFICE-PRO"},
]


def _db() -> dict:
    return store.load(NAME, {"purchases": {}, "tokens": {}, "next_inv": 98117301})


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _ret(code: int, desc: str, http: int = 200):
    return JSONResponse({"retval": code, "retdesc": desc, "desc": desc}, status_code=http)


@router.post("/api/apilogin")
async def apilogin(body: dict):
    try:
        seller, ts, sign = str(body["seller_id"]), str(body["timestamp"]), str(body["sign"]).lower()
    except KeyError:
        return _ret(-1, "Неверный запрос")
    if seller != SELLER_ID or sign != hashlib.sha256((API_KEY + ts).encode()).hexdigest():
        return _ret(-2, "Неверная подпись или продавец")
    if abs(time.time() - int(ts)) > 300:
        return _ret(-3, "Устаревший timestamp")
    token = secrets.token_hex(16)
    valid = datetime.now() + timedelta(hours=2)
    db = _db()
    db["tokens"] = {t: v for t, v in db["tokens"].items() if v > _now()} | {token: valid.strftime("%Y-%m-%dT%H:%M:%S")}
    store.save(NAME)
    return {"retval": 0, "desc": "", "token": token, "seller_id": int(SELLER_ID),
            "valid_thru": valid.strftime("%Y-%m-%dT%H:%M:%S.000")}


@router.get("/api/purchases/unique-code/{code}")
async def check_code(code: str, token: str = ""):
    db = _db()
    if db["tokens"].get(token, "") < _now():
        return _ret(-10, "Токен недействителен", 401)
    p = db["purchases"].get(code.upper())
    if not p:
        return _ret(1, "Уникальный код не найден")
    st = p["unique_code_state"]
    if st["state"] == 1:
        st.update(state=5, date_check=_now())
        store.save(NAME)
    return {"retval": 0, "retdesc": "", **{k: v for k, v in p.items() if not k.startswith("_")}}


@router.put("/api/purchases/unique-code/{code}/deliver")
async def mark_delivered(code: str, token: str = ""):
    """Отметить товар доставленным (state 2). У Digiseller подтверждение доставки — отдельная операция."""
    db = _db()
    if db["tokens"].get(token, "") < _now():
        return _ret(-10, "Токен недействителен", 401)
    p = db["purchases"].get(code.upper())
    if not p:
        return _ret(1, "Уникальный код не найден")
    if p["unique_code_state"]["state"] in (1, 5):
        p["unique_code_state"].update(state=2, date_delivery=_now())
        store.save(NAME)
    return {"retval": 0, "retdesc": ""}


def buy(goods_id: int, email: str, cnt: int = 1) -> dict:
    g = next((x for x in GOODS if x["id"] == goods_id), None)
    if not g:
        raise HTTPException(404, "Товар не найден")
    db = _db()
    inv = db["next_inv"]
    db["next_inv"] += 1
    code = secrets.token_hex(8).upper()
    amount = g["price"] * cnt
    db["purchases"][code] = {
        "inv": inv, "id_goods": g["id"], "amount": amount, "type_curr": "RUR", "profit": round(amount * 0.9, 2),
        "amount_usd": round(amount / 82, 2), "date_pay": _now(), "email": email, "agent_id": 0, "agent_percent": 0,
        "unit_goods": 1, "cnt_goods": cnt, "promo_code": None, "bonus_code": None, "cart_uid": secrets.token_hex(8),
        "query_string": "", "unique_code_state": {"state": 1, "date_check": None, "date_delivery": None,
                                                 "date_confirmed": None}, "_code": code}
    store.save(NAME)
    return db["purchases"][code]


def deliver_url(code: str) -> str:
    # Реальный редирект Digiseller бывает с пустым дублем параметра — обработчик должен это переживать
    return f"{get_settings().public_url.rstrip('/')}/api/hooks/market?uniquecode=&uniquecode={code}&pay_uid={secrets.token_hex(8)}"


CSS = """*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;background:#10131a;color:#e8ebf2}
header{padding:16px 28px;background:#171c27;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #262d3d}
header b{font-size:20px;color:#5be08f}header span{font-size:12px;color:#9aa4b8;background:#232a3a;padding:4px 10px;border-radius:99px}
main{max-width:960px;margin:28px auto;padding:0 20px}.g{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.c{background:#171c27;border:1px solid #262d3d;border-radius:14px;padding:18px}.c h3{margin:0 0 4px;font-size:16px}.seller{font-size:12px;color:#9aa4b8}
.pr{font-size:22px;font-weight:800;margin:10px 0}.btn{background:#5be08f;color:#0d1a12;border:0;border-radius:10px;padding:11px 16px;font-weight:700;cursor:pointer;width:100%}
input{width:100%;padding:10px;border-radius:8px;border:1px solid #2e3648;background:#0f131b;color:#fff;margin:8px 0}
.demo{font-size:13px;color:#ffd77a;background:#2b2412;border-radius:10px;padding:10px 14px;margin-bottom:18px}
@media(max-width:720px){.g{grid-template-columns:1fr}}"""


@router.get("/", response_class=HTMLResponse)
async def market_page():
    cards = "".join(
        f"<form class=c method=post action='/twin/market/buy/{g['id']}'><h3>{html.escape(g['name'])}</h3>"
        f"<div class=seller>Продавец: Ключница · ★ 4,9 · 12 840 продаж</div><div class=pr>{g['price']} ₽</div>"
        "<input name=email value='denis@example.ru' placeholder='E-mail'><button class=btn>Оплатить</button></form>"
        for g in GOODS)
    return (f"<!doctype html><html lang=ru><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{MARKET}</title><style>{CSS}</style></head><body><header><b>{MARKET}</b><span>маркетплейс · двойник</span></header>"
            "<main><div class=demo>Двойник маркетплейса по схеме Digiseller. После «оплаты» маркетплейс перенаправит "
            "на страницу продавца с уникальным кодом, а KeyVault проверит код через API и выдаст ключ.</div>"
            f"<div class=g>{cards}</div></main></body></html>")


@router.post("/buy/{goods_id}")
async def market_buy(goods_id: int, request: Request):
    form = await request.form()
    p = buy(goods_id, str(form.get("email") or "buyer@example.ru"))
    return RedirectResponse(deliver_url(p["_code"]), status_code=303)


@router.post("/_emu/buy")
async def emu_buy(body: dict):
    """Для пульта демо: покупка без формы. Возвращает код и адрес перехода к продавцу."""
    p = buy(int(body.get("id_goods", GOODS[0]["id"])), body.get("email", "denis@example.ru"), int(body.get("cnt", 1)))
    return {"code": p["_code"], "inv": p["inv"], "redirect": deliver_url(p["_code"])}


@router.get("/_emu/state")
async def emu_state():
    return {"purchases": [{k: v for k, v in p.items()} for p in list(_db()["purchases"].values())[-20:]][::-1]}
