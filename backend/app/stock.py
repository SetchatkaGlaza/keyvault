"""Склад ключей: загрузка партий, остатки, атомарная выдача.

Выдача — главное место, где магазины ключей теряют деньги: два параллельных вебхука могут выдать один ключ
двум покупателям. Здесь это исключено:
- PostgreSQL: SELECT … FOR UPDATE SKIP LOCKED — параллельные транзакции берут разные строки и не ждут друг друга;
- SQLite: транзакция выдачи открывается BEGIN IMMEDIATE — запись сериализуется на уровне базы.
"""
from __future__ import annotations

import csv
import io
import re

from sqlalchemy import func, select, update

from . import vault
from .db import Batch, Key, Product, is_pg, now

# только печатный ASCII: кириллическая «А» или «С» вместо латинской — частая опечатка, такой ключ не активируется
KEY_RE = re.compile(r"^[\x21-\x7E][\x20-\x7E]{2,498}[\x21-\x7E]$")
HEADER_WORDS = {"key", "code", "ключ", "код", "serial", "license", "лицензия", "pin"}


def parse_keys(raw: bytes | str) -> tuple[list[str], int]:
    """Ключи из TXT (по одному в строке) или CSV (колонка key/code/ключ, иначе первая).

    Возвращает (ключи, число отброшенных строк). Пустые строки и заголовок не считаются ошибками.
    """
    text = raw.decode("utf-8-sig", "replace") if isinstance(raw, bytes) else raw
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], 0
    sample = "\n".join(lines[:5])
    keys: list[str] = []
    bad = 0
    is_csv = any(d in lines[0] for d in (";", ",", "\t"))  # ключи с запятой — редкость; такой файл грузите как CSV
    if is_csv:
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO("\n".join(lines)), dialect))
        col = 0
        if rows and any(c.strip().lower() in HEADER_WORDS for c in rows[0]):
            head = [c.strip().lower() for c in rows[0]]
            col = next(i for i, c in enumerate(head) if c in HEADER_WORDS)
            rows = rows[1:]
        for r in rows:
            v = r[col].strip() if len(r) > col else ""
            if v and KEY_RE.match(v):
                keys.append(v)
            else:
                bad += 1
    else:
        first = lines[0].strip().lower()
        if first in HEADER_WORDS:
            lines = lines[1:]
        for ln in lines:
            v = ln.strip()
            if KEY_RE.match(v):
                keys.append(v)
            else:
                bad += 1
    return keys, bad


async def import_keys(s, product: Product, raw: bytes | str, *, filename: str = "", supplier: str = "",
                      cost: int = 0, actor: str = "") -> Batch:
    """Загружает партию. Дубли (в файле и уже на складе, включая выданные) отбрасываются по отпечатку."""
    keys, bad = parse_keys(raw)
    existing = set((await s.execute(select(Key.fingerprint).where(Key.product_id == product.id))).scalars())
    batch = Batch(product_id=product.id, filename=filename[:200], supplier=supplier[:120], cost=cost, actor=actor,
                  invalid=bad)
    s.add(batch)
    await s.flush()
    added = dup = 0
    for k in keys:
        fp = vault.fingerprint(k)
        if fp in existing:
            dup += 1
            continue
        existing.add(fp)
        s.add(Key(product_id=product.id, batch_id=batch.id, secret=vault.encrypt(k), fingerprint=fp, hint=vault.mask(k)))
        added += 1
    batch.added, batch.duplicates = added, dup
    if added and product.alert_sent and await free_count(s, product.id) >= product.low_stock:
        product.alert_sent = False  # склад пополнен — следующий алерт снова разрешён
    await s.flush()
    return batch


async def free_count(s, product_id: int) -> int:
    return (await s.execute(select(func.count()).select_from(Key)
                            .where(Key.product_id == product_id, Key.status == "free"))).scalar_one()


async def stock_summary(s) -> dict[int, dict[str, int]]:
    rows = (await s.execute(select(Key.product_id, Key.status, func.count()).group_by(Key.product_id, Key.status))).all()
    out: dict[int, dict[str, int]] = {}
    for pid, st, n in rows:
        out.setdefault(pid, {"free": 0, "issued": 0, "burned": 0})[st] = n
    return out


async def take(s, product_id: int, n: int, order_id: int) -> list[Key]:
    """Забирает до n свободных ключей под заказ. Вызывать внутри транзакции выдачи (session(immediate=True))."""
    if n <= 0:
        return []
    q = (select(Key).where(Key.product_id == product_id, Key.status == "free").order_by(Key.id).limit(n))
    if is_pg():
        q = q.with_for_update(skip_locked=True)
    keys = list((await s.execute(q)).scalars())
    if keys:
        await s.execute(update(Key).where(Key.id.in_([k.id for k in keys]))
                        .values(status="issued", order_id=order_id, issued_at=now()))
        for k in keys:
            k.status, k.order_id = "issued", order_id
    return keys
