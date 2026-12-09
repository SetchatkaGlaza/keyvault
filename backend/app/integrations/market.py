"""Маркетплейс по схеме Digiseller: токен по подписи и проверка уникального кода покупки.

Документация Digiseller: POST /api/apilogin {seller_id, timestamp, sign=sha256(api_key+timestamp)} → token;
GET /api/purchases/unique-code/{code}?token=… → данные покупки (inv, id_goods, email, cnt_goods, amount …).
Номер счёта inv сохраняем и проверяем на уникальность — так советует сама документация.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime

import httpx

from ..config import get_settings
from ..http import ApiError, client, raise_for

_token: dict = {"value": "", "until": 0.0}
CODE_RE = re.compile(r"^[A-Za-z0-9]{16}$")


def clean_code(values: list[str]) -> str | None:
    """Из ?uniquecode=&uniquecode=CODE берём первое непустое значение правильного вида."""
    for v in values:
        v = (v or "").strip()
        if CODE_RE.match(v):
            return v.upper()
    return None


async def token() -> str:
    if _token["value"] and _token["until"] > time.time() + 60:
        return _token["value"]
    base, seller, key = get_settings().market_creds
    ts = str(int(time.time()))
    sign = hashlib.sha256((key + ts).encode()).hexdigest()
    try:
        async with client() as c:
            r = await c.post(f"{base}/api/apilogin", json={"seller_id": int(seller), "timestamp": ts, "sign": sign},
                             headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise ApiError(f"Маркетплейс недоступен: {type(e).__name__}") from e
    raise_for(r, "Маркетплейс")
    j = r.json()
    if j.get("retval") != 0 or not j.get("token"):
        raise ApiError(f"Маркетплейс: вход не выполнен ({j.get('desc') or j.get('retdesc')})", retry=False)
    try:
        until = datetime.fromisoformat(str(j.get("valid_thru", ""))[:19]).timestamp()
    except ValueError:
        until = time.time() + 3600
    _token.update(value=j["token"], until=until)
    return j["token"]


async def check_code(code: str) -> dict:
    base = get_settings().market_creds[0]
    for attempt in range(2):
        t = await token()
        try:
            async with client() as c:
                r = await c.get(f"{base}/api/purchases/unique-code/{code}", params={"token": t},
                                headers={"Accept": "application/json"})
        except httpx.HTTPError as e:
            raise ApiError(f"Маркетплейс недоступен: {type(e).__name__}") from e
        if r.status_code == 401 and attempt == 0:  # токен протух раньше срока — берём новый
            _token["value"] = ""
            continue
        raise_for(r, "Маркетплейс")
        j = r.json()
        if j.get("retval") != 0:
            raise ApiError(f"Код не прошёл проверку: {j.get('retdesc') or j.get('desc')}", retry=False)
        return j
    raise ApiError("Маркетплейс: не удалось получить токен", retry=False)


async def mark_delivered(code: str) -> None:
    base = get_settings().market_creds[0]
    t = await token()
    try:
        async with client() as c:
            r = await c.put(f"{base}/api/purchases/unique-code/{code}/deliver", params={"token": t})
    except httpx.HTTPError as e:
        raise ApiError(f"Маркетплейс недоступен: {type(e).__name__}") from e
    raise_for(r, "Маркетплейс")
