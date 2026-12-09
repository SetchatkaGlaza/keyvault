"""API витрины и страницы заказа.

Страница заказа /o/<token> — единственное место, где покупатель видит ключ. Токен — 32 случайных символа
(192 бита), ссылка живёт order_link_days дней. Ключ открывается кнопкой «Показать»: первый показ
фиксируется (время, IP, браузер) — это аргумент в споре «ключ не приходил» и основание для возврата ключа
на склад, если покупатель его так и не открыл.
"""
from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import orders, stock, storage
from ..config import get_settings
from ..db import Key, Order, Product, now, session
from ..http import ApiError
from ..integrations import yookassa
from .deps import client_ip, iso

router = APIRouter(prefix="/api", tags=["витрина"])
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")
STATUS_RU = {"created": "Ожидает оплаты", "paid": "Оплачен, выдаём", "delivered": "Выдан", "waiting": "Ждёт поступления",
             "manual": "Выдаёт менеджер", "refunded": "Возвращён"}


def product_card(p: Product, free: int | None) -> dict:
    return {"id": p.id, "sku": p.sku, "title": p.title, "subtitle": p.subtitle, "category": p.category, "kind": p.kind,
            "price": p.price, "old_price": p.old_price, "stars": p.stars, "description": p.description,
            "cover": p.cover, "ask_account": p.ask_account, "file_name": p.file_name, "file_size": p.file_size,
            "in_stock": True if p.kind != "key" else (free or 0) > 0,
            "stock_hint": None if p.kind != "key" else ("много" if (free or 0) >= 20 else free)}


@router.get("/catalog")
async def catalog():
    async with session() as s:
        prods = list((await s.execute(select(Product).where(Product.active).order_by(Product.sort, Product.id))).scalars())
        summary = await stock.stock_summary(s)
    st = get_settings()
    return {"shop": st.shop_name, "bot": st.bot_username, "max_qty": st.max_qty,
            "products": [product_card(p, summary.get(p.id, {}).get("free", 0)) for p in prods]}


class Line(BaseModel):
    sku: str
    qty: int = Field(1, ge=1)
    account: str = ""


class Checkout(BaseModel):
    email: str
    items: list[Line] = Field(min_length=1, max_length=10)


@router.post("/checkout")
async def checkout(body: Checkout, request: Request):
    st = get_settings()
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Проверьте e-mail — на него придёт ссылка на заказ")
    async with session() as s:
        lines = []
        for ln in body.items:
            p = (await s.execute(select(Product).where(Product.sku == ln.sku, Product.active))).scalar_one_or_none()
            if not p:
                raise HTTPException(422, f"Товар {ln.sku} недоступен")
            if ln.qty > st.max_qty:
                raise HTTPException(422, f"Не больше {st.max_qty} шт. одного товара в заказе")
            acc = ln.account.strip().lower()
            if p.ask_account:
                if not EMAIL_RE.match(acc):
                    raise HTTPException(422, f"Укажите e-mail аккаунта для «{p.title}»")
                if ln.qty != 1:
                    raise HTTPException(422, f"«{p.title}» активируется на один аккаунт — количество 1")
            lines.append((p, ln.qty, acc))
        o, _ = await orders.create(s, source="shop", external_id="chk-" + uuid.uuid4().hex, lines=lines, email=email,
                                   meta={"ip": client_ip(request), "ua": request.headers.get("user-agent", "")[:200]})
        await s.commit()
    async with session() as s:  # перечитываем заказ с товарами — для чека 54-ФЗ
        o = await orders.load(s, o.id)
    try:
        pay = await yookassa.create_payment(o)
    except ApiError as e:
        raise HTTPException(502, f"Касса недоступна, попробуйте через минуту ({e})") from e
    async with session() as s:
        o = await orders.load(s, o.id)
        o.payment_id, o.pay_url = pay["id"], pay["confirmation"]["confirmation_url"]
        await s.commit()
    return {"number": o.number, "token": o.token, "pay_url": o.pay_url}


# ---------------------------------------------------------------- страница заказа

async def _by_token(s, token: str) -> Order:
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token):
        raise HTTPException(404, "Заказ не найден")
    o = (await s.execute(select(Order).where(Order.token == token))).scalar_one_or_none()
    if not o:
        raise HTTPException(404, "Заказ не найден")
    if not orders.link_alive(o):
        raise HTTPException(410, f"Ссылка на заказ устарела (живёт {get_settings().order_link_days} дней). "
                                 "Напишите в поддержку — пришлём новую.")
    return o


async def buyer_view(s, o: Order) -> dict:
    items = []
    for it in o.items:
        dels = []
        for d in it.deliveries:
            if d.status != "issued":
                continue
            hint = ""
            if d.key_id:
                k = await s.get(Key, d.key_id)
                hint = k.hint if k else ""
            dels.append({"id": d.id, "kind": d.kind, "hint": hint, "revealed": d.revealed_at is not None,
                         "revealed_at": iso(d.revealed_at), "downloads": d.downloads})
        p = it.product
        items.append({"id": it.id, "title": p.title, "subtitle": p.subtitle, "kind": p.kind, "qty": it.qty,
                      "price": it.price, "account": it.account, "instruction": p.instruction, "cover": p.cover,
                      "file_name": p.file_name, "file_size": p.file_size, "deliveries": dels,
                      "pending": max(it.qty - len(dels), 0)})
    st = get_settings()
    return {"number": o.number, "status": o.status, "status_ru": STATUS_RU.get(o.status, o.status), "source": o.source,
            "email": o.email, "amount": o.amount, "currency": o.currency, "created_at": iso(o.created_at),
            "paid_at": iso(o.paid_at), "delivered_at": iso(o.delivered_at), "pay_url": o.pay_url if o.status == "created" else "",
            "items": items, "bot": st.bot_username, "shop": st.shop_name,
            "seconds": round((o.delivered_at - o.paid_at).total_seconds(), 1) if o.delivered_at and o.paid_at else None}


@router.get("/o/{token}")
async def order_page(token: str):
    async with session() as s:
        return await buyer_view(s, await _by_token(s, token))


@router.post("/o/{token}/check")
async def order_check(token: str):
    """Возврат с оплаты раньше уведомления: сверяем платёж с кассой сами (тот же путь, что и вебхук)."""
    async with session() as s:
        o = await _by_token(s, token)
    if o.status == "created" and o.source == "shop" and o.payment_id:
        from .hooks import apply_yookassa
        try:
            await apply_yookassa(o.payment_id, via="return")
        except ApiError:
            pass
    async with session() as s:
        return await buyer_view(s, await _by_token(s, token))


@router.post("/o/{token}/reveal/{delivery_id}")
async def order_reveal(token: str, delivery_id: int, request: Request):
    async with session() as s:
        o = await _by_token(s, token)
        try:
            value = await orders.reveal(s, o, delivery_id, ip=client_ip(request),
                                        ua=request.headers.get("user-agent", ""))
        except orders.OrderError as e:
            raise HTTPException(404, str(e)) from None
        await s.commit()
    return {"value": value}


@router.get("/o/{token}/download/{delivery_id}")
async def order_download(token: str, delivery_id: int, request: Request):
    async with session() as s:
        o = await _by_token(s, token)
        d = next((d for it in o.items for d in it.deliveries if d.id == delivery_id), None)
        if not d or d.kind != "file" or d.status != "issued":
            raise HTTPException(404, "Файл недоступен")
        p = next(it.product for it in o.items if it.id == d.item_id)
        if not p.file_key:
            raise HTTPException(404, "Файл товара ещё не загружен — напишите в поддержку")
        d.downloads += 1
        if d.revealed_at is None:
            d.revealed_at = now()
        d.reveal_count += 1
        await orders.audit(s, "downloaded", actor="покупатель", order_id=o.id, product_id=p.id, ip=client_ip(request),
                           ua=request.headers.get("user-agent", ""), detail=f"{p.file_name} · #{d.downloads}")
        await s.commit()
    url = storage.download_url(p.file_key, p.file_name or "file", request.headers.get("host", ""))
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})


@router.get("/media/covers/{name}", include_in_schema=False)
async def cover_file(name: str):
    """Обложки, загруженные в админке. Имя содержит хеш содержимого, поэтому кешируем навсегда."""
    if not re.fullmatch(r"\d+-[0-9a-f]{12}\.(jpg|png|webp)", name):
        raise HTTPException(404)
    f = get_settings().data_dir / "covers" / name
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"})
