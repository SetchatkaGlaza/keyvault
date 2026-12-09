# Слайды Kwork (docs/kwork, 1320×880) и превью GitHub (docs/github, 1280×640) из скриншотов.
# Скриншоты: SHOTS_DIR (PNG из screenshots.py) или docs/screenshots (WebP) как запасной вариант.
import asyncio
import base64
import io
import os
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
SH = Path(os.environ.get("SHOTS_DIR", "/var/tmp/shots/d3"))
FONTS = ROOT / "docs/assets/fonts"


def font(w, f):
    b = base64.b64encode((FONTS / f).read_bytes()).decode()
    return f"@font-face{{font-family:M;font-weight:{w};src:url(data:font/ttf;base64,{b})}}"


FONTCSS = "".join(font(w, f) for w, f in [(400, "Manrope-Regular.ttf"), (600, "Manrope-SemiBold.ttf"),
                                          (700, "Manrope-Bold.ttf"), (800, "Manrope-ExtraBold.ttf")])


def shot(name):
    p = SH / f"{name}.png"
    return p if p.exists() else ROOT / f"docs/screenshots/{name}.webp"


def img(name, crop=None, width=None, q=88):
    """crop — в CSS-пикселях десктопа (ширина 1440), для телефонов — в пикселях файла."""
    im = Image.open(shot(name)).convert("RGB")
    if crop:
        sx = im.width / 1440 if name[:2] in ("a_", "s_") or name == "d_panel" else 1
        im = im.crop(tuple(round(c * sx) for c in crop))
    if width and im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


CSS = FONTCSS + """
*{box-sizing:border-box;margin:0;padding:0}
body{width:1320px;height:880px;font-family:M,sans-serif;color:#10151f;overflow:hidden;background:#f5f3ee;-webkit-font-smoothing:antialiased}
.s{position:relative;width:1320px;height:880px;overflow:hidden;padding:54px 60px}
.light{background:radial-gradient(900px 600px at 92% 0%,#fbf1dc 0%,#f5f3ee 60%)}
.dark{background:radial-gradient(1100px 700px at 88% 0%,#2b3550 0%,#141a27 55%,#0c1018 100%);color:#fff}
.kick{display:inline-flex;align-items:center;gap:10px;font-weight:800;font-size:16px;letter-spacing:.09em;text-transform:uppercase;color:#b07613}
.dark .kick{color:#e3a93b}
.kick i{width:30px;height:3px;background:currentColor;border-radius:2px}
h1{font-size:58px;line-height:1.05;font-weight:800;letter-spacing:-.02em;margin:16px 0 0}
h1 em,h2 em{font-style:normal;color:#e3a93b}
.light h2 em{color:#b07613}
h2{font-size:42px;line-height:1.1;font-weight:800;letter-spacing:-.02em;margin:12px 0 0}
.lead{font-size:21px;line-height:1.45;color:#5d6270;margin-top:14px}
.dark .lead{color:#c9cfdb}
.phone{display:block;border-radius:40px;box-shadow:0 30px 70px rgba(10,15,30,.35),0 0 0 1px rgba(0,0,0,.06)}
.cap{font-size:16px;font-weight:700;margin-top:14px;text-align:center}
.cap span{display:block;font-weight:500;color:#6b6f78;font-size:14.5px;margin-top:3px}
.dark .cap span{color:#b8bfcc}
.frame{background:#fff;border-radius:14px;box-shadow:0 30px 80px rgba(10,15,30,.28),0 0 0 1px rgba(0,0,0,.06);overflow:hidden}
.frame .bar{height:26px;background:#ebe7de;display:flex;align-items:center;gap:7px;padding:0 14px}
.frame .bar i{width:10px;height:10px;border-radius:50%;background:#d3ccbf}
.frame img{display:block;width:100%}
.chips{display:flex;flex-wrap:wrap;gap:10px;margin-top:24px}
.chip{font-weight:700;font-size:16.5px;padding:9px 16px;border-radius:999px;background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.2)}
.light .chip{background:#fff;border:1px solid #e5e0d6}
.card{background:#fff;border:1px solid #e5e0d6;border-radius:16px;padding:16px 18px;box-shadow:0 6px 24px rgba(20,25,40,.06)}
.card b{display:block;font-size:19px;margin-bottom:5px}
.card p{font-size:17px;line-height:1.45;color:#5d6270}
.dcard{background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.14);border-radius:16px;padding:18px 20px}
.dcard b{display:block;font-size:20px;margin-bottom:6px}.dcard p{font-size:16.5px;line-height:1.5;color:#c9cfdb}
.ul{list-style:none;margin-top:22px;display:flex;flex-direction:column;gap:14px}
.ul li{font-size:19px;line-height:1.4;padding-left:34px;position:relative}
.ul li:before{content:'';position:absolute;left:0;top:5px;width:20px;height:20px;border-radius:50%;background:#c4861b;box-shadow:inset 0 0 0 6px #fbf1dc}
.dark .ul li:before{background:#e3a93b;box-shadow:inset 0 0 0 6px #2b3550}
.foot{position:absolute;left:60px;bottom:24px;font-size:14px;color:#9a9ca3;font-weight:600}
.arrow{font-size:40px;font-weight:800;color:#c4861b;align-self:center}
.num{font-size:64px;font-weight:800;line-height:1;color:#e3a93b;letter-spacing:-.02em}
.box{border-radius:14px;padding:14px 16px;font-size:16px;line-height:1.4;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.16)}
.box b{display:block;font-size:17.5px;margin-bottom:4px;color:#fff}
.box p{color:#c9cfdb}
.box.gold{border-color:#e3a93b;background:rgba(227,169,59,.12)}
.box.red{border-color:#e07a68;background:rgba(224,122,104,.12)}
.box.green{border-color:#5cc3a8;background:rgba(92,195,168,.12)}
.down{text-align:center;color:#e3a93b;font-weight:800;font-size:22px;line-height:1;margin:5px 0}
code{font-family:ui-monospace,Menlo,monospace;font-size:.9em;background:rgba(255,255,255,.1);padding:1px 6px;border-radius:6px}
"""


def page(body, cls="light"):
    return f"<!doctype html><html><head><meta charset=utf-8><style>{CSS}</style></head><body><div class='s {cls}'>{body}</div></body></html>"


def phone(name, h=640, extra=""):
    return f"<img class='phone' src='{img(name, width=900)}' style='height:{h}px;{extra}'>"


def frame(name, crop=None, style="", width=1600):
    return f"<div class='frame' style='{style}'><div class='bar'><i></i><i></i><i></i></div><img src='{img(name, crop, width)}'></div>"


def icon(kind, size=34):
    """Иконка типа выдачи из web/public/brand (сгенерирована), data URI для set_content."""
    data = base64.b64encode((ROOT / f"web/public/brand/ic-{kind}-128.png").read_bytes()).decode()
    return (f"<img src='data:image/png;base64,{data}' style='width:{size}px;height:{size}px;border-radius:9px;"
            f"vertical-align:-10px;margin-right:10px'>")


FOOT = "<div class='foot'>Ключница · демо: товары, ключи и покупатели вымышлены</div>"
S = {}

S["01_cover"] = page(f"""
<div style='display:grid;grid-template-columns:560px 1fr;height:100%'>
 <div style='padding-top:60px'>
  <div class='kick'><i></i>Автовыдача цифровых товаров</div>
  <h1>Ключи, подписки и файлы — <em>сразу после оплаты</em></h1>
  <p class='lead'>Оплата приходит вебхуком — ключ берётся со склада в одной транзакции и открывается на странице заказа. Письмо и Telegram-бот дублируют.</p>
  <div class='chips'><span class='chip'>ЮKassa</span><span class='chip'>WooCommerce</span><span class='chip'>Telegram Stars</span><span class='chip'>маркетплейс</span><span class='chip'>API партнёра</span></div>
 </div>
 <div style='position:relative'>
  {frame('s_order', (330, 30, 1110, 820), 'position:absolute;left:30px;top:30px;width:560px;transform:rotate(-1.5deg)')}
  {phone('d_bot_key', 560, 'position:absolute;left:400px;top:230px;transform:rotate(3deg)')}
 </div>
</div>""", "dark")

S["02_flow"] = page(f"""
<div class='kick'><i></i>Покупателю</div>
<h2>Корзина → оплата → ключ <em>за секунду</em></h2>
<div style='display:grid;grid-template-columns:300px 30px 1fr 30px 390px;gap:8px;margin-top:30px;align-items:start'>
 <div>{frame('s_cart', (999, 0, 1440, 900), '', 900)}<div class='cap'>Корзина<span>e-mail для ссылки, аккаунт для подписки</span></div></div>
 <div class='arrow' style='margin-top:200px'>→</div>
 <div>{frame('s_pay', (290, 80, 1150, 620), '', 1200)}<div class='cap'>Оплата в кассе<span>ЮKassa: карта, СБП, SberPay</span></div>
   <div class='card' style='margin-top:24px'><b>Через 0,1–2 секунды</b><p>Касса шлёт вебхук, сервер сверяет платёж по API и выдаёт товар. Ждать менеджера не нужно — ночью и в выходные тоже.</p></div></div>
 <div class='arrow' style='margin-top:200px'>→</div>
 <div>{frame('s_order', (330, 80, 1110, 760), '', 1000)}<div class='cap'>Страница заказа<span>ключ по кнопке «Показать», ссылка на 30 дней</span></div></div>
</div>{FOOT}""")

S["03_types"] = page(f"""
<div style='display:grid;grid-template-columns:1fr 560px;gap:50px;height:100%'>
 <div>
  <div class='kick'><i></i>Три типа выдачи</div>
  <h2>Ключ, доступ через партнёра или файл</h2>
  <div style='display:flex;flex-direction:column;gap:14px;margin-top:28px'>
   <div class='card'><b>{icon('key')}Ключ со склада</b><p>Игры, программы, подарочные карты. Первый свободный ключ берётся транзакционно — один ключ не уйдёт двоим. Нет ключей — заказ встаёт в очередь и выдаётся, как только загрузите партию.</p></div>
   <div class='card'><b>{icon('api')}Активация у партнёра по API</b><p>VPN, облако, подписки. Запрос к поставщику с повторами и ключом идемпотентности. Партнёр не ответил — заказ уходит в «ручную обработку», менеджеру приходит алерт.</p></div>
   <div class='card'><b>{icon('file')}Файл по личной ссылке</b><p>Шаблоны, пресеты, курсы. Файл в S3, ссылка подписана и живёт 60 минут — переслать её «в паблик» бесполезно.</p></div>
  </div>
 </div>
 <div style='position:relative'>{phone('m_order', 760, 'position:absolute;right:40px;top:6px')}</div>
</div>{FOOT}""")

S["04_sources"] = page(f"""
<div class='kick'><i></i>Откуда приходит оплата</div>
<h2>Четыре источника — <em>одна логика выдачи</em></h2>
<div style='display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:28px'>
 <div class='dcard'><b>ЮKassa</b><p>Вебхук <code>payment.succeeded</code>, платёж перепроверяется запросом к API кассы. Чек 54-ФЗ.</p></div>
 <div class='dcard'><b>WooCommerce</b><p>Вебхук заказа с HMAC-подписью. После выдачи — заметка покупателю и статус «Выполнен».</p></div>
 <div class='dcard'><b>Telegram Stars</b><p>Счёт в боте, проверка склада до списания звёзд, ключ — сразу в чат.</p></div>
 <div class='dcard'><b>Маркетплейс</b><p>Покупатель приходит с уникальным кодом (схема Digiseller). Код сверяется по API, доставка отмечается.</p></div>
</div>
{frame('a_webhooks', (230, 0, 1440, 470), 'margin-top:26px;width:1200px')}
""", "dark")

S["05_bot"] = page(f"""
<div class='kick'><i></i>Telegram-бот</div>
<h2>Покупка в боте и алерты менеджеру</h2>
<div style='display:flex;gap:26px;justify-content:center;margin-top:26px'>
 <div>{phone('d_bot_card', 580)}<div class='cap'>Карточка товара<span>обложка, наличие, цена в звёздах</span></div></div>
 <div>{phone('d_bot_invoice', 580)}<div class='cap'>Оплата Stars<span>склад проверяется до списания</span></div></div>
 <div>{phone('d_bot_key', 580)}<div class='cap'>Ключ в чате<span>по кнопке, с инструкцией</span></div></div>
 <div>{phone('d_bot_admin', 580)}<div class='cap'>Группа менеджеров<span>«ключи заканчиваются», сбои</span></div></div>
</div>{FOOT}""")

S["06_stock"] = page(f"""
<div style='display:grid;grid-template-columns:330px 1fr;gap:30px;height:100%'>
 <div style='padding-top:10px'>
  <div class='kick'><i></i>Склад ключей</div>
  <h2 style='font-size:38px'>Остатки, партии и алерты</h2>
  <ul class='ul' style='gap:12px'>
   <li style='font-size:17.5px'>Загрузка CSV или вставкой, с поставщиком и закупочной ценой</li>
   <li style='font-size:17.5px'>Ключи <b>зашифрованы</b> в базе (Fernet), в админке видна только маска</li>
   <li style='font-size:17.5px'>Дубли отсекаются даже с другим регистром и дефисами; кириллица вместо латиницы — в брак</li>
   <li style='font-size:17.5px'>«Осталось меньше N» — алерт в Telegram</li>
   <li style='font-size:17.5px'>Ждущие заказы получают ключи из новой партии сами</li>
  </ul>
 </div>
 <div style='position:relative'>
  {frame('a_stock', (230, 0, 1440, 560), 'position:absolute;left:0;top:10px;width:700px')}
  {frame('a_upload', (796, 0, 1440, 860), 'position:absolute;right:-10px;top:150px;width:460px')}
 </div>
</div>""")

S["07_log"] = page(f"""
<div style='display:grid;grid-template-columns:1fr 330px;gap:30px;height:100%'>
 <div style='position:relative'>
  {frame('a_order', (796, 0, 1440, 900), 'position:absolute;left:0;top:0;width:540px')}
  {frame('a_jobs', (230, 0, 1000, 520), 'position:absolute;left:330px;top:330px;width:560px')}
 </div>
 <div style='padding-top:10px'>
  <div class='kick'><i></i>Журнал</div>
  <h2 style='font-size:38px'>Каждый шаг заказа на виду</h2>
  <ul class='ul' style='gap:12px'>
   <li style='font-size:17.5px'>Вебхуки с проверкой подписи и телом запроса</li>
   <li style='font-size:17.5px'>Когда покупатель открыл ключ и скачал файл</li>
   <li style='font-size:17.5px'>Письма, бот и партнёр — фоновые задания с повторами</li>
   <li style='font-size:17.5px'>Отправить повторно, заменить ключ, выдать вручную, вернуть деньги</li>
   <li style='font-size:17.5px'>Возврат: неоткрытый ключ — обратно на склад</li>
  </ul>
 </div>
</div>""")

S["08_reliability"] = page("""
<div class='kick'><i></i>Надёжность</div>
<h2>Двойной вебхук, гонка, сбой партнёра — <em>без потерь</em></h2>
<div style='display:grid;grid-template-columns:560px 1fr;gap:44px;margin-top:26px'>
 <div>
  <div class='box'><b>1. Вебхук пришёл</b><p>Проверяем подпись или перепроверяем платёж по API источника. Подделка отклоняется и остаётся в журнале.</p></div>
  <div class='down'>↓</div>
  <div class='box gold'><b>2. Идемпотентность</b><p>Уникальный индекс <code>(источник, id платежа)</code>. Повтор уведомления — ответ 200, второй выдачи нет.</p></div>
  <div class='down'>↓</div>
  <div class='box gold'><b>3. Выдача в одной транзакции</b><p><code>SELECT … FOR UPDATE SKIP LOCKED</code> — параллельные оплаты не ждут друг друга и не получают один ключ.</p></div>
  <div class='down'>↓</div>
  <div class='box'><b>4. Очередь заданий (outbox)</b><p>Письмо, бот, партнёр, отметки в магазине — строго после коммита. Партнёру — повторы через 5 с → 15 с → 1 мин → 5 → 15 мин.</p></div>
  <div class='down'>↓</div>
  <div class='box red'><b>5. Не вышло — к человеку</b><p>Попытки кончились — «ручная обработка» и алерт. Деньги не теряются, клиент видит понятный статус.</p></div>
 </div>
 <div>
  <div class='box green' style='padding:22px 24px'>
   <b style='font-size:20px'>Нагрузочный тест на PostgreSQL</b>
   <p style='margin-top:6px'>200 одновременных оплат на склад из 50 ключей плюс 40 повторных вебхуков:</p>
   <div style='display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:18px'>
    <div><div class='num'>0</div><p>ключей выдано дважды</p></div>
    <div><div class='num'>50</div><p>выдано, 150 — в очередь</p></div>
    <div><div class='num'>40</div><p>дублей отсеяно</p></div>
    <div><div class='num'>2 с</div><p>на весь прогон</p></div>
   </div>
  </div>
  <div class='dcard' style='margin-top:18px'><b>Ещё</b><p>Ключи шифруются в базе, ссылки на заказ личные и с ограниченным сроком, на файл — 60 минут. Возврат денег из админки. Покрыто автотестами: двойной вебхук, отказ карты, сбой партнёра, гонка, возврат.</p></div>
 </div>
</div>""", "dark")

S["09_features"] = page("""
<style>.f9 .dcard{padding:22px 24px}.f9 .dcard b{font-size:22px;margin-bottom:8px}.f9 .dcard p{font-size:18px}</style>
<div class='kick'><i></i>Что вы получите</div>
<h2>Автовыдача под ваш магазин</h2>
<div class='f9' style='display:grid;grid-template-columns:1fr 1fr 1fr;gap:18px;margin-top:36px'>
 <div class='dcard'><b>Витрина и страница заказа</b><p>Каталог, корзина, оплата, ключ по кнопке. Или только выдача — к вашему WooCommerce, Tilda, маркетплейсу.</p></div>
 <div class='dcard'><b>Склад и партнёры</b><p>Ключи из CSV, остатки, алерты, очередь ожидания. Подписки через API поставщика с повторами.</p></div>
 <div class='dcard'><b>Каналы выдачи</b><p>Страница заказа, письмо со ссылкой, Telegram-бот с оплатой звёздами и уведомления менеджерам.</p></div>
 <div class='dcard'><b>Админка</b><p>Сводка, заказы, склад, вебхуки, задания, журнал. Возврат, замена ключа, ручная выдача, CSV-выгрузка.</p></div>
 <div class='dcard'><b>Демо без ключей</b><p>Двойники кассы, WooCommerce, маркетплейса, Telegram и партнёра. Боевой режим включается ключами в .env.</p></div>
 <div class='dcard'><b>Запуск и код</b><p>Docker одной командой, PostgreSQL, автотесты, инструкции по кассе, вебхукам, боту и серверу.</p></div>
</div>
<div style='display:grid;grid-template-columns:repeat(4,1fr);margin-top:40px;border:1px solid rgba(255,255,255,.16);border-radius:16px;overflow:hidden'>
 <div style='padding:14px 20px;border-right:1px solid rgba(255,255,255,.16)'><div style='color:#e3a93b;font-weight:800;font-size:14px'>ШАГ 1</div><div style='font-size:20px;font-weight:700;margin-top:4px'>Товары и типы выдачи</div></div>
 <div style='padding:14px 20px;border-right:1px solid rgba(255,255,255,.16)'><div style='color:#e3a93b;font-weight:800;font-size:14px'>ШАГ 2</div><div style='font-size:20px;font-weight:700;margin-top:4px'>Подключаем оплату</div></div>
 <div style='padding:14px 20px;border-right:1px solid rgba(255,255,255,.16)'><div style='color:#e3a93b;font-weight:800;font-size:14px'>ШАГ 3</div><div style='font-size:20px;font-weight:700;margin-top:4px'>Бот, почта, партнёр</div></div>
 <div style='padding:14px 20px'><div style='color:#e3a93b;font-weight:800;font-size:14px'>ШАГ 4</div><div style='font-size:20px;font-weight:700;margin-top:4px'>Тест и запуск</div></div>
</div>
<div style='margin-top:34px;font-size:20px;line-height:1.5;color:#c9cfdb'><b style='color:#fff'>Подходит для:</b> ключи игр и софта · подарочные карты · VPN и подписки · шаблоны и пресеты · онлайн-курсы · доступы к сервисам</div>
<div class='chips' style='margin-top:26px'><span class='chip'>FastAPI</span><span class='chip'>PostgreSQL</span><span class='chip'>SKIP LOCKED</span><span class='chip'>Fernet</span><span class='chip'>aiogram 3</span><span class='chip'>React 19</span><span class='chip'>S3</span><span class='chip'>Docker</span></div>
""", "dark")

SOCIAL = page(f"""
<div style='display:grid;grid-template-columns:600px 1fr;height:100%'>
 <div style='padding-top:30px'><div class='kick'><i></i>KeyVault · Ключница</div>
 <h1 style='font-size:46px'>Автовыдача ключей, подписок и файлов после оплаты</h1>
 <p class='lead' style='font-size:19px'>FastAPI + PostgreSQL SKIP LOCKED + Fernet. ЮKassa, WooCommerce, Telegram Stars, маркетплейс, API партнёра. Демо без ключей.</p></div>
 <div style='position:relative'>
  {frame('s_order', (330, 30, 1110, 820), 'position:absolute;left:-20px;top:20px;width:440px;transform:rotate(-1.5deg)')}
  {phone('d_bot_key', 460, 'position:absolute;left:300px;top:120px;transform:rotate(3deg)')}
 </div>
</div>""", "dark").replace("width:1320px;height:880px", "width:1280px;height:640px")


async def main():
    only = os.environ.get("ONLY")
    async with async_playwright() as p:
        br = await p.chromium.launch(args=["--disable-dev-shm-usage"])
        ctx = await br.new_context(viewport={"width": 1320, "height": 880}, device_scale_factor=1)
        pg = await ctx.new_page()
        for name, h in S.items():
            if only and only not in name:
                continue
            await pg.set_content(h)
            await pg.wait_for_timeout(300)
            png = await pg.screenshot()
            Image.open(io.BytesIO(png)).convert("RGB").save(ROOT / f"docs/kwork/{name}.jpg", quality=88, optimize=True)
            print("ok", name)
        await pg.set_viewport_size({"width": 1280, "height": 640})
        await pg.set_content(SOCIAL)
        await pg.wait_for_timeout(300)
        Image.open(io.BytesIO(await pg.screenshot())).convert("RGB").save(ROOT / "docs/github/social-preview.jpg", quality=88)
        print("ok social")
        await br.close()

asyncio.run(main())
