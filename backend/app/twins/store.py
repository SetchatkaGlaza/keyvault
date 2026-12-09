"""Хранилище состояния двойников: JSON-файл на двойника в DATA_DIR/twins/.

Двойники — это «чужие» сервисы (касса, магазин WordPress, маркетплейс, партнёр), поэтому их данные
не лежат в базе магазина: ровно как в жизни, магазин видит их только через HTTP.
"""
from __future__ import annotations

import json
import threading

from ..config import get_settings

_lock = threading.Lock()
_cache: dict[str, dict] = {}


def _path(name: str):
    d = get_settings().data_dir / "twins"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}.json"


def load(name: str, default: dict | None = None) -> dict:
    with _lock:
        if name not in _cache:
            p = _path(name)
            _cache[name] = json.loads(p.read_text("utf-8")) if p.exists() else (default or {})
        return _cache[name]


def save(name: str) -> None:
    with _lock:
        p = _path(name)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(_cache.get(name, {}), ensure_ascii=False), "utf-8")
        tmp.replace(p)


def reset_all() -> None:
    with _lock:
        _cache.clear()
        d = get_settings().data_dir / "twins"
        if d.exists():
            for f in d.glob("*.json"):
                f.unlink()
