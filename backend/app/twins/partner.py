"""Двойник партнёрского API подписок (VPN, облачное хранилище).

Типичный B2B-API поставщика: POST /v1/activations с Bearer-токеном и заголовком Idempotency-Key.
Тот же ключ — тот же ответ, поэтому повтор после таймаута не создаёт вторую подписку.

Режим сбоя переключается на пульте демо, чтобы показать надёжность:
  ok      — всё работает;
  flaky   — первые 2 попытки по каждому ключу отвечают 503, третья успешна (повторы с паузой спасают);
  down    — всегда 503 (после исчерпания попыток заказ уходит в «ручную обработку»);
  reject  — 422 «аккаунт не найден» (повторять бессмысленно — сразу в ручную обработку);
  slow    — ответ через 12 секунд (клиент обрывает по таймауту и повторяет).
"""
from __future__ import annotations

import asyncio
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from . import store

router = APIRouter(prefix="/twin/partner", include_in_schema=False)
NAME = "partner"
TOKEN = "pk_twin_partner_3d9a51"
MODES = ("ok", "flaky", "down", "reject", "slow")
PLANS = {"vpn-30": {"title": "VPN «Сеть+» · 30 дней", "days": 30, "type": "code"},
         "cloud-1tb-12": {"title": "Облако «Сугроб» 1 ТБ · 12 месяцев", "days": 365, "type": "account"}}


def _db() -> dict:
    return store.load(NAME, {"mode": "ok", "done": {}, "attempts": {}, "log": []})


def _log(db: dict, idem: str, status: int, note: str) -> None:
    db["log"] = (db["log"] + [{"at": datetime.now().strftime("%H:%M:%S"), "key": idem[-12:], "status": status,
                               "note": note}])[-40:]


@router.post("/v1/activations")
async def activate(request: Request, authorization: str | None = Header(None),
                   idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    if authorization != f"Bearer {TOKEN}":
        return JSONResponse({"error": "unauthorized", "message": "Invalid API token"}, status_code=401)
    if not idempotency_key:
        return JSONResponse({"error": "bad_request", "message": "Idempotency-Key header is required"}, status_code=400)
    db = _db()
    if idempotency_key in db["done"]:
        _log(db, idempotency_key, 200, "повтор — тот же ответ")
        store.save(NAME)
        return db["done"][idempotency_key]
    body = await request.json()
    plan = PLANS.get(body.get("plan", ""))
    if not plan:
        return JSONResponse({"error": "unknown_plan", "message": "Plan not found"}, status_code=422)
    n = db["attempts"][idempotency_key] = db["attempts"].get(idempotency_key, 0) + 1
    mode = db["mode"]
    if mode == "slow":
        _log(db, idempotency_key, 0, f"попытка {n}: отвечаю медленно")
        store.save(NAME)
        await asyncio.sleep(12)
    if mode == "down" or (mode == "flaky" and n <= 2):
        _log(db, idempotency_key, 503, f"попытка {n}: сервис недоступен")
        store.save(NAME)
        return JSONResponse({"error": "unavailable", "message": "Service temporarily unavailable"}, status_code=503,
                            headers={"Retry-After": "5"})
    account = str(body.get("account") or "").strip()
    if plan["type"] == "account" and (mode == "reject" or "@" not in account):
        _log(db, idempotency_key, 422, f"попытка {n}: аккаунт не найден")
        store.save(NAME)
        return JSONResponse({"error": "account_not_found", "message": f"Account {account or '—'} not found"},
                            status_code=422)
    if mode == "reject":
        _log(db, idempotency_key, 422, f"попытка {n}: отказ партнёра")
        store.save(NAME)
        return JSONResponse({"error": "rejected", "message": "Activation rejected by partner"}, status_code=422)
    expires = (datetime.now() + timedelta(days=plan["days"])).strftime("%Y-%m-%d")
    res = {"id": "act_" + secrets.token_hex(6), "status": "active", "plan": body["plan"], "title": plan["title"],
           "expires_at": expires, "order_ref": body.get("order_ref", "")}
    if plan["type"] == "code":
        res |= {"activation_code": "SETPLUS-" + "-".join(secrets.token_hex(2).upper() for _ in range(3)),
                "config_url": f"https://vpn.example/connect/{secrets.token_urlsafe(9)}"}
    else:
        res |= {"account": account}
    db["done"][idempotency_key] = res
    _log(db, idempotency_key, 200, f"попытка {n}: активировано")
    store.save(NAME)
    return res


@router.get("/_emu/state")
async def emu_state():
    db = _db()
    return {"mode": db["mode"], "modes": MODES, "log": db["log"][::-1], "activations": len(db["done"])}


@router.post("/_emu/mode")
async def emu_mode(body: dict):
    db = _db()
    if body.get("mode") in MODES:
        db["mode"] = body["mode"]
        store.save(NAME)
    return {"mode": db["mode"]}
