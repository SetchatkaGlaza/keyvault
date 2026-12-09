"""Скриншоты для README и слайдов. Сервер на :8000 со свежими демо-данными (rm -rf DATA_DIR перед запуском).
Сначала через API наполняем журнал живыми событиями (дубли и подделки вебхуков, сбои партнёра), потом снимаем интерфейс.
Десктоп 1440×900 (DPR 2), телефон — элемент .phone в пульте."""
import asyncio
import os
import time

import httpx
from playwright.async_api import async_playwright

B = "http://localhost:8000"
OUT = os.environ.get("SHOTS_DIR", "/var/tmp/shots/d3")
os.makedirs(OUT, exist_ok=True)


def prepare():
    c = httpx.Client(base_url=B, timeout=60)
    # WooCommerce: заказ, повтор того же вебхука, подделка подписи
    w = c.post("/twin/woo/_emu/order", json={"sku": "SHIELD-1Y", "qty": 2, "name": "Ольга", "email": "olga.v@example.ru"}).json()
    c.post(f"/twin/woo/_emu/redeliver/{w['order']}")
    c.post("/twin/woo/_emu/order", json={"sku": "STAR-STD", "tamper": True})
    c.post("/twin/woo/_emu/order", json={"sku": "PRESETS-NL", "name": "Марина", "email": "marina.f@example.ru"})
    # маркетплейс: покупка, повторный переход, мусорный код
    for g, mail in ((3810021, "gleb@example.ru"), (3810022, "irina.k@example.ru")):
        m = c.post("/twin/market/_emu/buy", json={"id_goods": g, "email": mail}).json()
        path = m["redirect"].split("://", 1)[1].split("/", 1)[1]
        c.get("/" + path, follow_redirects=False)
        c.get("/" + path, follow_redirects=False)
    c.get("/api/hooks/market?uniquecode=ZZZZ0000ZZZZ0000")
    # партнёр сбоит: VPN через витрину, выдача с третьей попытки
    c.post("/api/demo/partner-mode", json={"mode": "flaky"})
    d = c.post("/api/checkout", json={"email": "timur@example.ru", "items": [{"sku": "VPN-30"}]}).json()
    c.post(f"/twin/yookassa/checkout/{d['pay_url'].rsplit('/', 1)[1]}", data={"action": "pay", "card": "2200 7000 1234 5678"})
    for _ in range(40):
        if c.get(f"/api/o/{d['token']}").json()["status"] == "delivered":
            break
        time.sleep(0.5)
    c.post("/api/demo/partner-mode", json={"mode": "ok"})
    # повтор уведомления кассы → дубль
    oid = int(d["number"].split("-")[1]) - 10000
    c.post(f"/api/demo/yookassa-resend/{oid}")
    return c


# дождаться картинок: <img> и <image> внутри SVG-обложек (у них нет .complete — грузим те же адреса и ждём)
IMG_JS = """async () => {
  const urls = new Set([...document.querySelectorAll('img')].map(i => i.currentSrc || i.src)
    .concat([...document.querySelectorAll('image')].map(i => i.getAttribute('href'))));
  await Promise.all([...urls].filter(Boolean).map(u => new Promise(r => { const im = new Image(); im.onload = im.onerror = () => r(); im.src = u; })));
}"""


async def main():
    c = prepare()
    async with async_playwright() as p:
        br = await p.chromium.launch(args=["--disable-dev-shm-usage", "--lang=ru-RU"])
        ctx = await br.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="ru-RU",
                                   timezone_id="Europe/Moscow")
        pg = await ctx.new_page()
        pg.on("pageerror", lambda e: print("PAGEERROR", e))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

        async def shot(name, el=None, wait=700, full=False):
            await pg.evaluate(IMG_JS)
            await pg.wait_for_timeout(wait)
            if el is not None:
                await el.screenshot(path=f"{OUT}/{name}.png")
            else:
                await pg.screenshot(path=f"{OUT}/{name}.png", full_page=full)
            print("ok", name)

        # ---------------- витрина
        await pg.goto(B + "/")
        await pg.wait_for_selector("article.card")
        await shot("s_shop", wait=1200)
        await pg.mouse.wheel(0, 560)
        await shot("s_grid", wait=600)
        await pg.mouse.wheel(0, -2000)
        await pg.locator("article.card", has_text="Deluxe").locator(".card-cover").click()
        await shot("s_product")
        await pg.locator(".modal-box .kv-btn.brass").click()
        await pg.locator(".drawer").wait_for()
        await pg.locator(".modal.side").click(position={"x": 200, "y": 300})
        await pg.locator("article.card", has_text="Облако").locator("button.kv-btn").click()
        await pg.locator(".drawer").wait_for()
        await pg.locator(".modal.side").click(position={"x": 200, "y": 300})
        await pg.locator("article.card", has_text="Финмодель").locator("button.kv-btn").click()
        await pg.locator(".line input").fill("anna.cloud@example.ru")
        await pg.locator(".checkout input[type=email]").fill("anna.s@example.ru")
        await shot("s_cart")
        await pg.locator(".checkout .kv-btn.brass").click()
        await pg.wait_for_url("**/twin/yookassa/checkout/**")
        await pg.locator("input[name=card]").fill("2200 7000 1234 5678")
        await shot("s_pay")
        await pg.locator("button", has_text="Заплатить").click()
        await pg.wait_for_url("**/o/**")
        await pg.locator(".pill.ok").wait_for(timeout=20000)
        await pg.wait_for_timeout(500)
        await shot("s_order_before")
        while await pg.locator(".del .kv-btn", has_text="Показать").count():
            await pg.locator(".del .kv-btn", has_text="Показать").first.click()
            await pg.wait_for_timeout(500)
        await shot("s_order", full=True)
        order_url = pg.url

        # ожидающий заказ (нет ключей) и ручная обработка — из демо-данных
        orders = c.get("/api/admin/orders", params={"status": "waiting"}).json()["orders"]
        if orders:
            u = c.get(f"/api/admin/orders/{orders[-1]['id']}").json()["url"]
            await pg.goto(B + "/" + u.split("://", 1)[1].split("/", 1)[1])
            await pg.locator(".pend").wait_for()
            await shot("s_order_waiting")
        manual = c.get("/api/admin/orders", params={"status": "manual"}).json()["orders"]
        if manual:
            u = c.get(f"/api/admin/orders/{manual[0]['id']}").json()["url"]
            await pg.goto(B + "/" + u.split("://", 1)[1].split("/", 1)[1])
            await pg.locator(".pend").wait_for()
            await shot("s_order_manual")

        # мобильная страница заказа
        mob = await br.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3, locale="ru-RU",
                                   timezone_id="Europe/Moscow", is_mobile=True, has_touch=True)
        mp = await mob.new_page()
        await mp.goto(order_url)
        await mp.locator(".pill.ok").wait_for()
        while await mp.locator(".del .kv-btn", has_text="Показать").count():
            await mp.locator(".del .kv-btn", has_text="Показать").first.click()
            await mp.wait_for_timeout(500)
        await mp.evaluate(IMG_JS)
        await mp.wait_for_timeout(800)
        await mp.screenshot(path=f"{OUT}/m_order.png")
        await mp.goto(B + "/")
        await mp.wait_for_selector("article.card")
        await mp.evaluate(IMG_JS)
        await mp.wait_for_timeout(800)
        await mp.screenshot(path=f"{OUT}/m_shop.png")
        print("ok mobile")
        await mob.close()

        # ---------------- пульт: бот
        await pg.goto(B + "/demo/")
        phone = pg.locator(".phone")
        await phone.wait_for()
        await pg.wait_for_timeout(1500)
        await phone.locator(".tg-start button").click()
        await phone.locator(".tg-kb button", has_text="Звёздный рубеж · ").wait_for()
        await pg.wait_for_timeout(600)
        await shot("d_bot_menu", phone)
        await phone.locator(".tg-kb button", has_text="Звёздный рубеж · ").last.click()
        await phone.locator(".tg-kb button", has_text="Купить").last.wait_for()
        await phone.locator(".tg-photo").last.wait_for()
        await shot("d_bot_card", phone, wait=1200)
        await phone.locator(".tg-kb button", has_text="Купить").last.click()
        await phone.locator(".tg-kb button.pay").last.wait_for()
        await pg.wait_for_timeout(500)
        await phone.locator(".tg-kb button.pay").last.click()
        await phone.locator(".stars-sheet").wait_for()
        await shot("d_bot_invoice", phone)
        await phone.locator(".ss-pay").click()
        await phone.locator(".tg-kb button", has_text="Показать").last.wait_for(timeout=15000)
        await pg.wait_for_timeout(800)
        await phone.locator(".tg-kb button", has_text="Показать").last.click()
        await pg.wait_for_timeout(1800)
        await shot("d_bot_key", phone)
        # менеджер: алерты
        await pg.locator(".phone-top select").select_option("5000009")
        await pg.wait_for_timeout(2200)
        await shot("d_bot_admin", phone)
        await pg.locator(".phone-top select").select_option("5000001")
        await pg.wait_for_timeout(1500)

        # пульт целиком + письмо + гонка
        await pg.locator(".mail").first.click()
        await pg.wait_for_timeout(1500)
        await shot("d_panel")
        await shot("d_mail", pg.locator(".mail-view"))
        await pg.locator(".d-card", has_text="Гонка за ключи").locator("button", has_text="Запустить").click()
        await pg.locator(".stress .big").wait_for(timeout=60000)
        await pg.locator(".d-card", has_text="Гонка за ключи").scroll_into_view_if_needed()
        await shot("d_stress", pg.locator(".d-card", has_text="Гонка за ключи"))
        await pg.locator(".d-card", has_text="Партнёрский API").scroll_into_view_if_needed()
        await shot("d_partner", pg.locator(".d-card", has_text="Партнёрский API"))
        await pg.locator(".d-card", has_text="WooCommerce").locator("button", has_text="Оплатить заказ").click()
        await pg.locator(".hook").wait_for()
        await pg.locator(".d-card", has_text="WooCommerce").locator("button", has_text="Повторить вебхук").click()
        await pg.wait_for_timeout(1200)
        await shot("d_woo", pg.locator(".d-card", has_text="WooCommerce"))

        # ---------------- админка
        await pg.goto(B + "/admin/")
        await pg.locator(".kpi").first.wait_for()
        await shot("a_dash", wait=1500)
        await pg.goto(B + "/admin/#/orders")
        await pg.locator(".tbl tbody tr").first.wait_for()
        await shot("a_orders", wait=1000)
        oid = c.get("/api/admin/orders", params={"q": "anna.s@"}).json()["orders"][0]["id"]
        await pg.goto(B + f"/admin/#/orders/{oid}")
        await pg.locator(".a-drawer .dr-item").first.wait_for()
        await shot("a_order", wait=1200)
        m = c.get("/api/admin/orders", params={"status": "manual"}).json()["orders"]
        if m:
            await pg.goto(B + f"/admin/#/orders/{m[0]['id']}")
            await pg.locator(".a-drawer .dr-item").first.wait_for()
            await shot("a_manual", wait=1200)
        await pg.goto(B + "/admin/#/stock")
        await pg.locator(".tbl tbody tr").first.wait_for()
        await shot("a_stock", wait=1000)
        pid = next(x["id"] for x in c.get("/api/admin/products").json()["products"] if x["sku"] == "OFFICE-PRO")
        await pg.goto(B + f"/admin/#/stock/{pid}")
        await pg.locator(".a-drawer textarea.mono").fill("OFFIC-7Q2KD-M4X8P-R2W9L\nOFFIC-C3J8N-T6V1B-H5Z4Q\noffic 7q2kd m4x8p r2w9l\nмусор")
        await pg.locator(".a-drawer input.kv-input.sm").first.fill("Дистрибьютор «Код+»")
        await pg.locator(".a-drawer .kv-btn.brass", has_text="Загрузить").click()
        await pg.locator(".a-drawer .ok-box").wait_for()
        await shot("a_upload", wait=1500)
        pid_dlx = next(x["id"] for x in c.get("/api/admin/products").json()["products"] if x["sku"] == "STAR-DLX")
        await pg.goto(B + f"/admin/#/stock/{pid_dlx}")
        await pg.locator(".a-drawer .cover-pick").scroll_into_view_if_needed()
        await shot("a_cover", wait=1200)
        await pg.goto(B + "/admin/#/stock")
        await pg.locator(".tbl tbody tr").first.wait_for()
        await pg.locator("button", has_text="Новый товар").click()
        await pg.locator(".kind-pick").wait_for()
        await pg.locator(".kind-pick button").nth(1).click()
        await pg.locator(".form-grid input").nth(0).fill("KINO-90")
        await pg.locator(".form-grid input").nth(1).fill("Онлайн-кинотеатр «Экран» · 90 дней")
        await pg.locator(".form-grid input").nth(3).fill("690")
        await pg.locator(".form-grid input").nth(5).fill("kino-90")
        await shot("a_new_product", wait=800)
        await pg.goto(B + "/admin/#/webhooks")
        await pg.locator(".tbl tbody tr").first.wait_for()
        await pg.wait_for_timeout(800)
        await shot("a_webhooks", wait=300)
        row = pg.locator(".tbl tbody tr", has_text="WooCommerce").filter(has_text="дубль").first
        if await row.count():
            await row.click()
        await shot("a_webhook_body", wait=800)
        await pg.goto(B + "/admin/#/jobs")
        await pg.locator(".tbl tbody tr").first.wait_for()
        await shot("a_jobs", wait=800)
        await pg.goto(B + "/admin/#/audit")
        await pg.locator(".tbl tbody tr").first.wait_for()
        await shot("a_audit", wait=800)
        await br.close()


asyncio.run(main())
