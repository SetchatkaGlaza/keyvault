"""Партнёрский API подписок: активация с ключом идемпотентности.

Ключ идемпотентности = номер заказа + позиция + номер единицы. Если ответ потерялся (таймаут), повтор с тем же
ключом вернёт уже созданную подписку, а не купит вторую за наш счёт.
"""
from __future__ import annotations

import httpx

from ..config import get_settings
from ..http import ApiError, client, raise_for


async def activate(plan: str, account: str, order_ref: str, idem: str) -> dict:
    base, token = get_settings().partner_creds
    try:
        async with client(timeout=8) as c:
            r = await c.post(f"{base}/v1/activations", json={"plan": plan, "account": account, "order_ref": order_ref},
                             headers={"Authorization": f"Bearer {token}", "Idempotency-Key": idem})
    except httpx.TimeoutException as e:
        raise ApiError("Партнёр не ответил за 8 с (таймаут)") from e
    except httpx.HTTPError as e:
        raise ApiError(f"Партнёр недоступен: {type(e).__name__}") from e
    raise_for(r, "Партнёр")
    return r.json()


def render(res: dict) -> str:
    """Текст выдачи покупателю из ответа партнёра."""
    lines = [res.get("title", "Подписка"), f"Действует до {res.get('expires_at', '—')}"]
    if res.get("activation_code"):
        lines.insert(1, f"Код активации: {res['activation_code']}")
    if res.get("config_url"):
        lines.append(f"Подключение: {res['config_url']}")
    if res.get("account"):
        lines.insert(1, f"Активирована на аккаунт {res['account']}")
    return "\n".join(lines)
