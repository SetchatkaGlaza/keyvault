"""ЮKassa: создание платежа для заказа с витрины, проверка уведомлений, возврат.

Уведомления ЮKassa не подписаны, поэтому им не верим на слово:
1) в проде проверяем, что запрос пришёл с IP ЮKassa (список из документации);
2) статус и сумму платежа перечитываем через GET /v3/payments/{id} с ключом магазина.
"""
from __future__ import annotations

import ipaddress
import uuid

import httpx

from ..config import get_settings
from ..db import Order
from ..http import ApiError, client, raise_for

# https://yookassa.ru/developers/using-api/webhooks#ip
YOOKASSA_NETS = [ipaddress.ip_network(n) for n in (
    "185.71.76.0/27", "185.71.77.0/27", "77.75.153.0/25", "77.75.156.11/32", "77.75.156.35/32",
    "77.75.154.128/25", "2a02:5180::/32")]


def ip_allowed(ip: str) -> bool:
    st = get_settings()
    if st.yookassa_is_twin or not st.yookassa_check_ip:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in n for n in YOOKASSA_NETS)


async def _call(method: str, path: str, *, json: dict | None = None, idem: str | None = None) -> dict:
    shop, secret, base = get_settings().yookassa_creds
    headers = {"Idempotence-Key": idem} if idem else {}
    try:
        async with client(auth=(shop, secret)) as c:
            r = await c.request(method, f"{base}/v3{path}", json=json, headers=headers)
    except httpx.HTTPError as e:
        raise ApiError(f"ЮKassa недоступна: {type(e).__name__}") from e
    raise_for(r, "ЮKassa")
    return r.json()


def receipt(o: Order) -> dict:
    """Чек по 54-ФЗ. Признак предмета расчёта и НДС выбирает бухгалтер — их можно поменять здесь."""
    return {"customer": {"email": o.email},
            "items": [{"description": it.product.title[:128], "quantity": f"{it.qty}.00",
                       "amount": {"value": f"{it.price:.2f}", "currency": "RUB"}, "vat_code": 1,
                       "payment_mode": "full_payment", "payment_subject": "commodity"} for it in o.items]}


async def create_payment(o: Order) -> dict:
    st = get_settings()
    return await _call("POST", "/payments", idem=f"kv-{o.number}", json={
        "amount": {"value": f"{o.amount:.2f}", "currency": "RUB"},
        "capture": True,
        "confirmation": {"type": "redirect", "return_url": f"{st.public_url.rstrip('/')}/o/{o.token}"},
        "description": f"{st.shop_name} · заказ {o.number}",
        "metadata": {"order": o.number},
        "receipt": receipt(o),
    })


async def fetch(payment_id: str) -> dict:
    return await _call("GET", f"/payments/{payment_id}")


async def refund(o: Order) -> dict:
    return await _call("POST", "/refunds", idem=f"kv-refund-{o.number}", json={
        "payment_id": o.payment_id, "amount": {"value": f"{o.amount:.2f}", "currency": "RUB"},
        "description": f"Возврат по заказу {o.number}"})


def new_idem() -> str:
    return uuid.uuid4().hex
