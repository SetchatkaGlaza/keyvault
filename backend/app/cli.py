"""Служебные команды.

  python -m app.cli gen-key        новый ключ шифрования склада (VAULT_KEYS) и секрет отпечатков (VAULT_PEPPER)
  python -m app.cli rotate         перешифровать склад и выдачи первым ключом из VAULT_KEYS
  python -m app.cli stock          остатки по товарам

Ротация ключа шифрования без простоя:
  1. python -m app.cli gen-key → допишите новый ключ ПЕРВЫМ: VAULT_KEYS=новый,старый; перезапустите.
     Теперь новое шифруется новым ключом, а старое по-прежнему читается.
  2. python -m app.cli rotate → всё перешифровано новым ключом.
  3. Уберите старый ключ из VAULT_KEYS и перезапустите.
"""
from __future__ import annotations

import asyncio
import secrets
import sys

from sqlalchemy import select

from . import stock, vault
from .db import Delivery, Key, Product, init_db, reset_engine, session


async def rotate() -> tuple[int, int]:
    keys = deliveries = 0
    async with session() as s:
        for k in (await s.execute(select(Key))).scalars():
            k.secret = vault.rotate(k.secret)
            keys += 1
        for d in (await s.execute(select(Delivery).where(Delivery.content.is_not(None)))).scalars():
            d.content = vault.rotate(d.content)
            deliveries += 1
        await s.commit()
    return keys, deliveries


async def show_stock() -> None:
    async with session() as s:
        summary = await stock.stock_summary(s)
        for p in (await s.execute(select(Product).order_by(Product.sort, Product.id))).scalars():
            if p.kind != "key":
                continue
            c = summary.get(p.id, {})
            print(f"{p.sku:<14} свободно {c.get('free', 0):>5}  выдано {c.get('issued', 0):>5}  списано {c.get('burned', 0):>4}"
                  f"  {p.title}")


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "gen-key":
        print(f"VAULT_KEYS={vault.new_key()}")
        print(f"VAULT_PEPPER={secrets.token_urlsafe(32)}")
        print("# Сохраните оба значения в .env и в менеджере паролей. Потеря VAULT_KEYS = потеря склада.")
        return 0
    if cmd in ("rotate", "stock"):
        async def run():
            await init_db()
            try:
                if cmd == "rotate":
                    k, d = await rotate()
                    print(f"перешифровано: ключей {k}, выдач {d}")
                else:
                    await show_stock()
            finally:
                await reset_engine()
        asyncio.run(run())
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
