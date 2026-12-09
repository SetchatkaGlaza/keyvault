# Запуск в продакшене

Нужен сервер с Docker (1 vCPU и 1 ГБ RAM хватает с запасом), домен и HTTPS. Касса, магазин и маркетплейс
присылают вебхуки только на публичный `https://` адрес.

## 1. Ключи шифрования склада

```bash
docker compose run --rm app python -m app.cli gen-key
```

Команда печатает `VAULT_KEYS` и `VAULT_PEPPER`. Сохраните оба значения в `.env` **и в менеджере паролей**: без
`VAULT_KEYS` ключи на складе не расшифровать, восстановить их нельзя. `VAULT_PEPPER` после первой загрузки не
меняйте, иначе перестанет работать поиск дублей.

## 2. `.env`

```env
APP_ENV=prod                      # строгий режим: без VAULT_KEYS и VAULT_PEPPER приложение не стартует
DEMO_MODE=false                   # без демо-данных и пульта /demo/
SHOP_NAME=Ключница
PUBLIC_URL=https://keys.example.ru
ADMIN_TOKEN=длинный-случайный-пароль
DATABASE_URL=postgresql+asyncpg://keyvault:пароль@db:5432/keyvault
POSTGRES_PASSWORD=пароль          # тот же пароль, что в DATABASE_URL

VAULT_KEYS=…
VAULT_PEPPER=…

# дальше — только нужные интеграции, см. docs/INTEGRATIONS.md
YOOKASSA_SHOP_ID=…
YOOKASSA_SECRET_KEY=…
BOT_TOKEN=…
ADMIN_CHAT_ID=-100…
SMTP_HOST=smtp.yandex.ru
SMTP_USER=shop@example.ru
SMTP_PASSWORD=…
SMTP_FROM=Ключница <shop@example.ru>
S3_ENDPOINT=https://s3.ru-1.storage.selcloud.ru
S3_BUCKET=keyvault-files
S3_ACCESS_KEY=…
S3_SECRET_KEY=…
```

Блок, который остался пустым, продолжает работать на двойнике. Для боевого магазина проверьте по `/api/health`, что
двойников не осталось там, где вы ждёте настоящий сервис.

## 3. Запуск

```bash
docker compose --profile prod up -d --build    # app + PostgreSQL 17
```

Без профиля `prod` поднимется только приложение на SQLite. Так можно работать на маленьком магазине, но гонку
оплат за последние ключи надёжнее всего держит PostgreSQL (`SELECT … FOR UPDATE SKIP LOCKED`).

## 4. HTTPS

Поставьте перед приложением nginx или Caddy с сертификатом. Пример для Caddy:

```
keys.example.ru {
    reverse_proxy app:8000
}
```

Приложение запущено с `--proxy-headers` и берёт IP клиента из `X-Forwarded-For`. На этом работает проверка, что
уведомление пришло с адресов ЮKassa (`YOOKASSA_CHECK_IP=true`).

## 5. Первые товары

1. Откройте `https://keys.example.ru/admin/` и войдите по `ADMIN_TOKEN`.
2. «Склад» → **+ Новый товар**: артикул (как в WooCommerce), тип выдачи, цена в рублях и звёздах.
3. Загрузите ключи (CSV или вставкой), файл или укажите план у партнёра. При желании поменяйте обложку.
4. Включите «на витрине».

## 6. Проверка

- `https://keys.example.ru/api/health`: `"ok": true`, `"db": "postgresql"`, `"demo": false`. В `twins` у
  подключённых сервисов `false`, у `vault_demo_key` тоже `false`.
- Тестовая оплата в тестовом магазине ЮKassa: ключ появляется на странице заказа, письмо приходит со ссылкой.
- Повторите уведомление из кабинета ЮKassa: в «Вебхуках» оно отмечено как дубль, второй ключ не выдан.
- Напишите боту `/start`: каталог, карточка с обложкой, счёт в звёздах.
- Опустите остаток ниже порога: в группу менеджеров приходит алерт.

## Резервные копии

- **PostgreSQL:** `pg_dump` по расписанию. Ключи в дампе зашифрованы, расшифровать их можно только с `VAULT_KEYS`.
- **Том `data`:** свои обложки товаров (`covers/`). На SQLite там же лежит и база.
- **Файлы товаров:** в S3, версионирование бакета включается в панели облака.
- **`VAULT_KEYS` и `VAULT_PEPPER`:** отдельно от дампов, в менеджере паролей.

## Ротация ключа шифрования

1. `python -m app.cli gen-key`, затем допишите новый ключ **первым**: `VAULT_KEYS=новый,старый`. Перезапустите.
   Новое шифруется новым ключом, старое читается.
2. `docker compose exec app python -m app.cli rotate` перешифрует склад и выдачи.
3. Уберите старый ключ из `VAULT_KEYS` и перезапустите.
