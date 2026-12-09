"""KeyVault — автовыдача ключей и цифровых товаров после оплаты.

Один процесс: API витрины и админки, вебхуки оплат, воркер заданий, Telegram-бот и — в демо — двойники
внешних сервисов (Telegram Bot API, ЮKassa, WooCommerce, маркетплейс, партнёрский API, S3).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from . import bot, db, jobs, seed
from .api import admin as admin_api
from .api import demo as demo_api
from .api import hooks as hooks_api
from .api import shop as shop_api
from .config import BASE, get_settings
from .twins import market as twin_market
from .twins import partner as twin_partner
from .twins import s3 as twin_s3
from .twins import store as twin_store
from .twins import telegram as twin_tg
from .twins import woo as twin_woo
from .twins import yookassa as twin_yk

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("keyvault")
_tasks: list[asyncio.Task] = []
seed_state = {"status": "idle", "error": ""}
_ready = asyncio.Event()


async def wait_ready(timeout: float = 30) -> bool:
    """Двойники живут в этом же приложении: ждём, пока сервер начнёт отвечать, прежде чем ходить к ним."""
    url = get_settings().internal_url + "/api/health?light=1"
    async with httpx.AsyncClient(timeout=2) as c:
        for _ in range(int(timeout * 4)):
            try:
                if (await c.get(url)).status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.25)
    return False


async def seed_then_work(force: bool = False) -> None:
    """Сначала демо-данные (если база пуста), потом воркер заданий — чтобы история не рассылала письма."""
    try:
        if get_settings().demo_mode and (force or await seed.is_empty()):
            if not await wait_ready():
                raise RuntimeError("приложение не ответило на /api/health")
            seed_state["status"] = "running"
            await seed.run()
        seed_state["status"] = "done"
    except Exception as e:  # pragma: no cover
        log.exception("демо-данные не загрузились")
        seed_state.update(status="error", error=str(e))
    _ready.set()


async def worker_loop() -> None:
    await _ready.wait()
    while True:
        try:
            await jobs.loop()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("воркер заданий упал, перезапуск через 3 с")
            await asyncio.sleep(3)


async def bot_loop() -> None:
    """Поллинг бота; при сбое — запись в журнал и перезапуск через 5 секунд."""
    while True:
        try:
            await bot.run_polling()
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("бот: ошибка поллинга, перезапуск через 5 с")
            await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    await db.init_db()
    if s.app_env == "prod":
        if not s.admin_token:
            log.warning("APP_ENV=prod без ADMIN_TOKEN: админка закрыта, пока не задан токен")
        if not s.vault_keys.strip() or not s.vault_pepper:
            # ключи, зашифрованные демо-ключом из открытого кода, — то же, что открытым текстом; не стартуем
            raise RuntimeError("APP_ENV=prod: задайте VAULT_KEYS и VAULT_PEPPER (python -m app.cli gen-key)")
    _ready.clear()
    _tasks.append(asyncio.create_task(seed_then_work(), name="seed"))
    _tasks.append(asyncio.create_task(worker_loop(), name="jobs"))
    _tasks.append(asyncio.create_task(bot_loop(), name="bot"))
    yield
    for t in _tasks:
        t.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
    await bot.close_bot()
    await db.reset_engine()


app = FastAPI(title="KeyVault — автовыдача цифровых товаров", version="1.0.0", lifespan=lifespan,
              description="Витрина, страница заказа, вебхуки оплат (ЮKassa, WooCommerce, маркетплейс), админка.")
app.include_router(shop_api.router)
app.include_router(hooks_api.router)
app.include_router(admin_api.router)
if get_settings().demo_mode:
    app.include_router(demo_api.router)
for r in (twin_tg.router, twin_yk.router, twin_woo.router, twin_market.router, twin_partner.router, twin_s3.router):
    app.include_router(r)


@app.get("/api/health")
async def health(light: int = 0):
    st = get_settings()
    if light:
        return {"ok": True, "demo": st.demo_mode}
    async with db.session() as s:
        await s.execute(text("SELECT 1"))
    return {"ok": True, "db": db.engine().dialect.name, "seed": seed_state["status"], "twins": st.twins(),
            "demo": st.demo_mode}


@app.post("/api/demo/reset")
async def demo_reset():
    """Сбросить демо: база, файлы, чаты и состояния двойников — и загрузить заново."""
    s = get_settings()
    if not s.demo_mode:
        raise HTTPException(404)
    if seed_state["status"] == "running":
        raise HTTPException(409, "демо-данные уже загружаются")
    _ready.clear()
    seed_state["status"] = "running"
    async with db.engine().begin() as conn:
        await conn.run_sync(db.Base.metadata.drop_all)
    await db.init_db()
    if s.s3_is_twin:
        shutil.rmtree(s.data_dir / "s3", ignore_errors=True)
    twin_store.reset_all()
    if s.bot_is_twin:
        twin_tg.state.reset()
    asyncio.create_task(seed_then_work(force=True))
    return {"ok": True}


@app.exception_handler(httpx.HTTPError)
async def upstream_error(_: Request, e: httpx.HTTPError):
    return JSONResponse({"detail": f"внешний сервис недоступен: {type(e).__name__}"}, 502)


# ---------- фронтенд: собранный web/ (/ — витрина, /o/<token> — заказ, /demo/ — пульт, /admin/ — админка)

STATIC = BASE / "static"
if STATIC.exists():
    if (STATIC / "assets").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    def _page(name: str) -> FileResponse:
        return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    async def root():
        return _page("index.html")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith(("api/", "twin/", "assets/")):
            raise HTTPException(404)
        f = (STATIC / path).resolve()
        if path and f.is_file() and STATIC.resolve() in f.parents:
            return FileResponse(f)
        if path.startswith("o/") or path.startswith("p/") or path in ("cart", "checkout"):
            return _page("index.html")
        if path == "admin" or path.startswith("admin/"):
            return _page("admin/index.html")
        if get_settings().demo_mode and (path == "demo" or path.startswith("demo/")):
            return _page("demo/index.html")
        raise HTTPException(404)
else:
    @app.get("/", include_in_schema=False)
    async def root_api():
        return RedirectResponse("/docs")
