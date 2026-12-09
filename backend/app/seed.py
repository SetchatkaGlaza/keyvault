"""Демо-данные магазина «Ключница»: 9 товаров трёх типов, склад ключей, файлы и история заказов за 2 недели.

Все товары и ключи вымышленные. Ключи генерируются детерминированно (random.seed), чтобы скриншоты совпадали.
"""
from __future__ import annotations

import random
import string
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select, update

from . import orders, stock, storage
from .db import Audit, Delivery, Item, Job, Mail, Order, Product, WebhookEvent, now, session

FILES = Path(__file__).resolve().parent / "seed_files"

PRODUCTS = [
    dict(sku="STAR-STD", title="Звёздный рубеж", subtitle="Ключ активации · стандартное издание", category="games",
         kind="key", price=1290, old_price=1590, stars=750, cover="star", low_stock=10, sort=1, market_id=0,
         description="Космическая стратегия с открытым миром: 40 систем, торговля, флот и дипломатия. "
                     "Ключ для лаунчера, регион — Россия и СНГ.",
         instruction="Лаунчер → Библиотека → «Активировать продукт» → вставьте ключ. Ключ одноразовый."),
    dict(sku="STAR-DLX", title="Звёздный рубеж: Deluxe", subtitle="Ключ · игра + 2 дополнения + саундтрек",
         category="games", kind="key", price=1990, old_price=2490, stars=1150, cover="star-dlx", low_stock=10, sort=2,
         market_id=3810021,
         description="Полное издание: игра, дополнения «Туманность» и «Кузница», цифровой артбук и саундтрек.",
         instruction="Лаунчер → Библиотека → «Активировать продукт». Дополнения подтянутся автоматически."),
    dict(sku="SHIELD-1Y", title="Щит Про", subtitle="Антивирус · 1 год · 2 устройства", category="software", kind="key",
         price=1490, stars=870, cover="shield", low_stock=10, sort=3,
         description="Антивирус и защита платежей для Windows, macOS и Android. Лицензия на 12 месяцев с момента активации.",
         instruction="Установите «Щит Про» → Лицензия → «У меня есть ключ». Один ключ — два устройства."),
    dict(sku="OFFICE-PRO", title="ОфисЛайт Pro", subtitle="Бессрочная лицензия · 1 ПК", category="software", kind="key",
         price=3990, stars=2300, cover="office", low_stock=5, sort=4, market_id=3810023,
         description="Редактор документов, таблиц и презентаций, совместимый с форматами Microsoft Office.",
         instruction="ОфисЛайт → Справка → Активация → введите ключ. Нужен интернет на время активации."),
    dict(sku="GIFT-1000", title="Подарочная карта «Арена»", subtitle="Номинал 1000 ₽ · игровой магазин", category="games",
         kind="key", price=1050, stars=0, cover="gift", low_stock=10, sort=5, market_id=3810022,
         description="Пополнение кошелька игрового магазина «Арена» на 1000 ₽. Подходит в подарок: код можно переслать.",
         instruction="arena.example → Кошелёк → «Активировать карту» → введите код."),
    dict(sku="VPN-30", title="VPN «Сеть+»", subtitle="Подписка на 30 дней · до 5 устройств", category="subscriptions",
         kind="api", price=299, stars=175, cover="vpn", partner_plan="vpn-30", sort=6,
         description="Подписку создаёт партнёр по API в момент оплаты: вы получаете код активации и ссылку на настройку.",
         instruction="Скачайте приложение «Сеть+» → «Ввести код» или откройте ссылку подключения на устройстве."),
    dict(sku="CLOUD-1TB", title="Облако «Сугроб» 1 ТБ", subtitle="12 месяцев · активация на ваш аккаунт",
         category="subscriptions", kind="api", price=2490, stars=0, cover="cloud", partner_plan="cloud-1tb-12",
         ask_account=True, sort=7,
         description="Тариф подключается партнёром прямо к вашему аккаунту — укажите e-mail, на который он зарегистрирован.",
         instruction="Тариф уже активен: зайдите в облако «Сугроб» под своим аккаунтом — объём увеличится автоматически."),
    dict(sku="PRESETS-NL", title="Пресеты «Северный свет»", subtitle="40 пресетов Lightroom · ZIP", category="files",
         kind="file", price=590, stars=350, cover="presets", sort=8, file="presets_northern_light.zip",
         description="Холодные северные тона для пейзажа и портрета: 20 цветных и 20 ч/б. Lightroom Classic и mobile.",
         instruction="Lightroom: Файл → Импорт профилей и пресетов → выберите папку из архива."),
    dict(sku="FINMODEL", title="Финмодель кофейни", subtitle="Шаблон Excel · 12 месяцев", category="files", kind="file",
         price=990, stars=0, cover="finmodel", sort=9, file="finmodel_coffee.xlsx",
         description="Выручка, себестоимость, аренда, ФОТ, налог и окупаемость. Меняете допущения — всё пересчитывается.",
         instruction="Откройте в Excel, Google Таблицах или Р7. Голубые ячейки — допущения."),
]
STOCK = {"STAR-STD": 60, "STAR-DLX": 7, "SHIELD-1Y": 40, "OFFICE-PRO": 0, "GIFT-1000": 25}
MIME = {".zip": "application/zip", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def fake_key(sku: str, rnd: random.Random) -> str:
    al = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"

    def g(n):
        return "".join(rnd.choice(al) for _ in range(n))
    if sku.startswith("STAR"):
        return f"{g(5)}-{g(5)}-{g(5)}"
    if sku.startswith("SHIELD"):
        return f"SHLD-{g(4)}-{g(4)}-{g(4)}"
    if sku.startswith("OFFICE"):
        return f"{g(5)}-{g(5)}-{g(5)}-{g(5)}-{g(5)}"
    return f"ARENA-{''.join(rnd.choice(string.digits) for _ in range(4))}-{''.join(rnd.choice(string.digits) for _ in range(4))}-{g(4)}"


def keys_csv(sku: str, n: int, rnd: random.Random) -> str:
    return "key\n" + "\n".join(fake_key(sku, rnd) for _ in range(n))


HISTORY_NAMES = ["anton.k", "marina.p", "ivan.s", "olga.v", "pavel.d", "nastya.m", "egor.l", "sveta.r", "dmitry.n",
                 "yulia.t", "roman.b", "kate.z"]


async def run() -> None:
    rnd = random.Random(42)
    async with session() as s:
        if (await s.execute(select(func.count()).select_from(Product))).scalar_one():
            return
        prods: dict[str, Product] = {}
        for d in PRODUCTS:
            d = dict(d)
            fname = d.pop("file", None)
            p = Product(**d)
            s.add(p)
            await s.flush()
            if fname:
                data = (FILES / fname).read_bytes()
                key = f"products/{p.sku.lower()}/{fname}"
                await storage.put_bytes(key, data, MIME[Path(fname).suffix])
                p.file_key, p.file_name, p.file_size = key, fname, len(data)
            prods[p.sku] = p
        await s.commit()

    # история за 13 дней: продажи из всех источников (на складе после неё останутся нужные остатки)
    hist_plan = {"STAR-STD": 14, "SHIELD-1Y": 9, "GIFT-1000": 6}
    async with session() as s:
        for sku, n in STOCK.items():
            await stock.import_keys(s, prods[sku], keys_csv(sku, n + hist_plan.get(sku, 0), rnd),
                                    filename=f"{sku.lower()}_partner_2026-11.csv", supplier="Дистрибьютор «Код+»",
                                    cost=int(prods[sku].price * 0.62), actor="Вера (демо)")
        await s.commit()
    t_end = now()
    plan = ([("STAR-STD", "shop")] * 6 + [("STAR-STD", "woo")] * 4 + [("STAR-STD", "telegram")] * 4 +
            [("SHIELD-1Y", "shop")] * 5 + [("SHIELD-1Y", "woo")] * 4 + [("GIFT-1000", "shop")] * 3 +
            [("GIFT-1000", "market")] * 3 + [("PRESETS-NL", "shop")] * 5 + [("PRESETS-NL", "telegram")] * 3 +
            [("FINMODEL", "shop")] * 4 + [("VPN-30", "shop")] * 4 + [("VPN-30", "telegram")] * 2)
    rnd.shuffle(plan)
    for i, (sku, src) in enumerate(plan):
        p = prods[sku]
        when = t_end - timedelta(days=13 - (i * 13 // len(plan)), hours=rnd.randint(1, 9), minutes=rnd.randint(0, 59))
        who = HISTORY_NAMES[i % len(HISTORY_NAMES)]
        async with session() as s:
            o, _ = await orders.create(
                s, source=src, external_id=f"hist-{src}-{i}", lines=[(p, 1, "")],
                email="" if src == "telegram" else f"{who}@example.ru", currency="XTR" if src == "telegram" else "RUB",
                tg_name=who if src == "telegram" else "", meta={"demo_history": True})
            await s.commit()
        await orders.mark_paid(o.id, payment_id=f"hist-{i}", actor="история (демо)")
        if p.kind == "api":
            await orders.partner_result(
                o.items[0].id, f"VPN «Сеть+» · 30 дней\nКод активации: SETPLUS-{rnd.randint(1000, 9999)}-"
                               f"{rnd.randint(1000, 9999)}\nДействует до {(when + timedelta(days=30)).date()}")
        async with session() as s:
            await s.execute(update(Order).where(Order.id == o.id).values(
                created_at=when, paid_at=when, delivered_at=when + timedelta(seconds=rnd.choice([0.8, 1.1, 1.4, 2.3, 3.6]))))
            await s.execute(update(Audit).where(Audit.order_id == o.id).values(at=when))
            if rnd.random() < 0.8:
                await s.execute(update(Delivery).where(Delivery.item_id.in_(select(Item.id).where(Item.order_id == o.id)))
                                .values(revealed_at=when + timedelta(minutes=rnd.randint(1, 30)), reveal_count=1))
            await s.commit()

    # «живые» ситуации для админки: ожидание поставки и ручная обработка
    async with session() as s:
        o_wait, _ = await orders.create(s, source="market", external_id="98117288", lines=[(prods["OFFICE-PRO"], 1, "")],
                                        email="buhgalter@example.ru", meta={"demo_history": True})
        o_man, _ = await orders.create(s, source="shop", external_id="hist-manual", lines=[(prods["CLOUD-1TB"], 1,
                                                                                             "old-account@example.ru")],
                                       email="nikita.f@example.ru", meta={"demo_history": True})
        await s.commit()
    await orders.mark_paid(o_wait.id, payment_id="98117288", actor="история (демо)")
    await orders.mark_paid(o_man.id, payment_id="hist-manual", actor="история (демо)")
    async with session() as s:
        j = (await s.execute(select(Job).where(Job.order_id == o_man.id, Job.kind == "partner"))).scalar_one()
        j.status, j.attempts = "failed", 1
        j.last_error = "попытка 1: Партнёр: HTTP 422 · Account old-account@example.ru not found"
        await s.commit()
    await orders.fulfill(o_man.id)
    async with session() as s:
        ago = now() - timedelta(hours=3)
        for oid in (o_wait.id, o_man.id):
            await s.execute(update(Order).where(Order.id == oid).values(created_at=ago, paid_at=ago))
        # уведомления истории не рассылаем: письма и сообщения боту только для живых заказов
        await s.execute(update(Job).where(Job.status.in_(("pending", "running"))).values(status="done",
                                                                                       last_error="демо-история"))
        await s.execute(update(Product).values(alert_sent=False))
        await s.execute(Mail.__table__.delete())
        await s.execute(WebhookEvent.__table__.delete())
        await s.commit()


async def is_empty() -> bool:
    async with session() as s:
        return not (await s.execute(select(func.count()).select_from(Product))).scalar_one()

