"""Общее для API: вход в админку, IP клиента, форматирование."""
from __future__ import annotations

import hmac
from datetime import datetime

from fastapi import Header, HTTPException, Request

from ..config import get_settings


def admin_name(authorization: str = Header(default=""), x_admin: str = Header(default="")) -> str:
    s = get_settings()
    token = authorization.removeprefix("Bearer ").strip()
    if s.admin_token:
        if not token or not hmac.compare_digest(token, s.admin_token):
            raise HTTPException(401, "Нужен вход в админку")
        return (x_admin or "менеджер")[:40]
    if not s.demo_mode:
        raise HTTPException(503, "Задайте ADMIN_TOKEN в .env, чтобы включить админку")
    return "Вера (демо)"


def client_ip(request: Request) -> str:
    """IP клиента. За обратным прокси (nginx, Caddy) — первый адрес из X-Forwarded-For."""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""


def iso(d: datetime | None) -> str | None:
    return d.isoformat() + "Z" if d else None
