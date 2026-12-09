"""Общие фикстуры. Живые тесты поднимают отдельный uvicorn на свободном порту с временной базой:
приложение целиком, со всеми двойниками (Telegram, ЮKassa, WooCommerce, маркетплейс, партнёр, S3) и демо-данными.

PostgreSQL: TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost/empty_db python -m pytest
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

BACKEND = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server():
    tmp = Path(tempfile.mkdtemp(prefix="keyvault-test-"))
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "PYTHONPATH": str(BACKEND), "DEMO_MODE": "true", "DATA_DIR": str(tmp),
           "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp / 'test.db'}",
           "PUBLIC_URL": base, "INTERNAL_URL": base, "BOT_TOKEN": "", "S3_ENDPOINT": "", "ADMIN_TOKEN": "",
           "YOOKASSA_SHOP_ID": "", "WOO_URL": "", "MARKET_API": "", "PARTNER_API": "", "SMTP_HOST": "",
           "VAULT_KEYS": "", "PARTNER_BACKOFF": "1,1,1"}
    log = open(tmp / "server.log", "w")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                          "--no-access-log"], cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(240):
            try:
                if httpx.get(base + "/api/health", timeout=2).json().get("seed") == "done":
                    break
            except (httpx.HTTPError, ValueError):
                pass
            if p.poll() is not None:
                break
            time.sleep(0.5)
        else:
            pytest.fail("сервер не поднялся: " + (tmp / "server.log").read_text()[-2000:])
        if p.poll() is not None:
            pytest.fail("сервер упал: " + (tmp / "server.log").read_text()[-2000:])
        yield base
    finally:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
        log.close()


@pytest.fixture(scope="session")
def client(server):
    with httpx.Client(base_url=server, timeout=60) as c:
        yield c


def wait_status(client, token: str, want: set[str], timeout: float = 15) -> dict:
    end = time.time() + timeout
    o = {}
    while time.time() < end:
        o = client.get(f"/api/o/{token}").json()
        if o.get("status") in want:
            return o
        time.sleep(0.3)
    return o
