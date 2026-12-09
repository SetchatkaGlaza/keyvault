"""WooCommerce: проверка подписи вебхука, разбор заказа, ответная заметка покупателю через REST API v3."""
from __future__ import annotations

import base64
import hashlib
import hmac

import httpx

from ..config import get_settings
from ..http import ApiError, client, raise_for

PAID_STATUSES = {"processing", "completed"}


def verify(body: bytes, signature: str | None) -> bool:
    """X-WC-Webhook-Signature = base64(HMAC-SHA256(сырое тело, секрет вебхука)). Сравнение за постоянное время."""
    secret = get_settings().woo_creds[3]
    if not signature or not secret:
        return False
    expected = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, signature.strip())


def parse(order: dict) -> dict:
    """Достаём из заказа WooCommerce то, что нужно для выдачи: позиции по артикулу, e-mail, сумму."""
    lines = [{"sku": (li.get("sku") or "").strip().upper(), "qty": int(li.get("quantity") or 1),
              "price": int(float(li.get("price") or 0)), "name": li.get("name", "")}
             for li in order.get("line_items") or []]
    return {"id": str(order.get("id", "")), "status": order.get("status", ""),
            "email": ((order.get("billing") or {}).get("email") or "").strip().lower(),
            "name": (order.get("billing") or {}).get("first_name", ""),
            "total": int(float(order.get("total") or 0)), "lines": lines,
            "order_key": order.get("order_key", ""), "transaction_id": order.get("transaction_id", "")}


async def _call(method: str, path: str, json: dict | None = None) -> dict:
    base, ck, cs, _ = get_settings().woo_creds
    try:
        async with client(auth=(ck, cs)) as c:
            r = await c.request(method, f"{base}/wp-json/wc/v3{path}", json=json)
    except httpx.HTTPError as e:
        raise ApiError(f"WooCommerce недоступен: {type(e).__name__}") from e
    raise_for(r, "WooCommerce")
    return r.json()


async def note_and_complete(woo_id: str, note: str, complete: bool = True) -> None:
    """Заметка покупателю (WooCommerce сам отправит её письмом) и статус «Выполнен»."""
    await _call("POST", f"/orders/{woo_id}/notes", {"note": note, "customer_note": True})
    if complete:
        await _call("PUT", f"/orders/{woo_id}", {"status": "completed"})


async def mark_refunded(woo_id: str, note: str) -> None:
    await _call("POST", f"/orders/{woo_id}/notes", {"note": note, "customer_note": True})
    await _call("PUT", f"/orders/{woo_id}", {"status": "refunded"})
