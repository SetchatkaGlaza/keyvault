"""Шифрование склада.

Ключи хранятся Fernet-токенами (AES-128-CBC + HMAC-SHA256, случайный IV на каждое значение).
MultiFernet даёт ротацию: первый ключ из VAULT_KEYS шифрует, остальные только расшифровывают;
`python -m app.cli rotate` перешифровывает склад новым ключом.

Дубли при загрузке ищутся по отпечатку HMAC-SHA256(pepper, нормализованный ключ) — без расшифровки склада.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from .config import get_settings


@lru_cache
def _mf() -> MultiFernet:
    return MultiFernet([Fernet(k) for k in get_settings().vault_key_list])


def reset_cache() -> None:
    _mf.cache_clear()


def encrypt(value: str) -> bytes:
    return _mf().encrypt(value.encode())


def decrypt(token: bytes) -> str:
    try:
        return _mf().decrypt(token).decode()
    except InvalidToken as e:  # pragma: no cover — ключ шифрования потерян или подменён
        raise RuntimeError("не удалось расшифровать: проверьте VAULT_KEYS") from e


def rotate(token: bytes) -> bytes:
    return _mf().rotate(token)


def normalize(key: str) -> str:
    """Для отпечатка: регистр и разделители не важны — «abcd-efgh» и «ABCD EFGH» считаются одним ключом."""
    return re.sub(r"[\s\-_]", "", key).upper()


def fingerprint(key: str) -> str:
    return hmac.new(get_settings().effective_pepper, normalize(key).encode(), hashlib.sha256).hexdigest()


def mask(key: str) -> str:
    """Подсказка для админки: видно начало и конец, середина скрыта."""
    k = key.strip()
    if len(k) <= 8:
        return k[:2] + "•" * max(len(k) - 2, 3)
    return f"{k[:4]}-•••-{k[-4:]}"


def new_key() -> str:
    return Fernet.generate_key().decode()
