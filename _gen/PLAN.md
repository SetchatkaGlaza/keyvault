# D3 KeyVault — рабочий план (внутренний, в репозиторий не идёт: _gen/ в .gitignore)

Выбор Валерия: смешанный цифровой магазин; оплаты ЮKassa + WooCommerce + Telegram (Stars) + маркетплейс
по схеме Digiseller (уникальный код); своя витрина + бот + письмо; React + Vite.

Бренд демо-магазина: «Ключница» (бот @kluchnitsa_shop_bot). Продукт: KeyVault.

## Товары (вымышленные)
key:  star-std «Звёздный рубеж» 1290 / 20⭐…, star-dlx Deluxe 1990 (мало, 7 шт → алерт), shield «Щит Про 1 год» 1490,
      office «ОфисЛайт» 3990 (0 шт → заказы ждут поступления), gift «Подарочная карта Арена 1000» 1050
api:  vpn «Сеть+ 30 дней» 299 (партнёр создаёт аккаунт), cloud «Облако 1 ТБ, 12 мес» 2490 (нужен email аккаунта)
file: presets «Северный свет, 40 пресетов» 590 (zip), finmodel «Финмодель кофейни» 990 (xlsx)

## Модели
Product, Key(secret_enc Fernet, fingerprint HMAC, status free|reserved|issued|burned), Batch,
Order(source shop|telegram|woo|market, external_id UNIQUE(source,external_id), status created→paid→delivered|partial|waiting_stock|manual|refunded),
Item(order line: product, qty) → Delivery(kind, key_id|content_enc|file_key, revealed_at, reveal_count),
WebhookEvent(source, event, ext_id, sig_ok, duplicate, result), Job(outbox: partner_activate, email, tg, woo_note, alert; attempts, next_run_at),
Audit(actor, action, ip, ua), Mail (двойник SMTP), Setting.

## Надёжность
- идемпотентность: UNIQUE(source, external_id) + журнал вебхуков, повтор → 200 «уже обработан»;
- выдача: PostgreSQL SELECT … FOR UPDATE SKIP LOCKED LIMIT n; SQLite — BEGIN IMMEDIATE (сериализация);
- нет ключей → waiting_stock, при загрузке партии — автодовыдача FIFO;
- партнёрский API: задания с ретраями (бэкофф), идемпотентный ключ = delivery id, после N попыток → «ручная обработка»;
- возврат: не показанный ключ → на склад, показанный → burned;
- ЮKassa: вебхук не подписан → перепроверка GET /v3/payments/{id}; Woo: X-WC-Webhook-Signature base64(HMAC-SHA256);
  маркетплейс: apilogin sha256(api_key+timestamp) → GET /api/purchases/unique-code/{code}?token=; inv уникален;
  Telegram: pre_checkout проверяет наличие, successful_payment → выдача, refundStarPayment.

## Фронт (Vite multi-page)
/ витрина (каталог, товар, оформление, /o/<token> страница заказа), /demo/ пульт (телефоны TG, почта, кнопки
источников, тест «50 заказов на 10 ключей»), /admin/ (сводка, товары и склад, заказы, ручная обработка, вебхуки,
журнал, почта, настройки).

## Двойники (/twin/*)
tg (из A3 + sendInvoice), yookassa (из B2), woo (страница магазина WP + REST notes/status), market (витрина
маркетплейса + apilogin + unique-code), partner (API подписок с режимами сбоя), s3 (из A3), почта — таблица Mail.

## Картинки (09.12)
- Сгенерированы: covers/*.webp (+ .jpg для Telegram) в web/public/covers, логотип web/public/brand/logo-{32,64,180}.png, logo-256.webp. star-dlx = кадр star.png + фиолетово-золотой грейдинг (генерация упала по лимиту).
- Cover.tsx: <image> поверх градиента; лента DELUXE — HTML/SVG. Своя обложка: POST /api/admin/products/{id}/cover → DATA_DIR/covers, раздача /api/media/covers/<id>-<sha12>.<ext>.
- Бот: карточка товара = фото + подпись; счёт XTR с photo_url (у двойника всегда, у реального — только при https PUBLIC_URL).
- Осталось: иконки трёх типов выдачи вместо эмодзи 🔑🔌📦 (hero витрины, лендинг), OG-картинка, пересъёмка скринов/слайдов. Тесты 23/23.
