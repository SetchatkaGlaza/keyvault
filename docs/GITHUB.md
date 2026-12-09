# Публикация на GitHub

Репозиторий: **github.com/SetchatkaGlaza/keyvault**.

Если его ещё нет, создайте пустой:
1. github.com → **New repository**.
2. Имя `keyvault`, **Public**.
3. Без README, .gitignore и лицензии: они уже есть в архиве.
4. **Create repository**.

## 1. Залить код (Git Bash)

1. Распакуйте `D3_keyvault.zip`, например в `C:\Projects`. Получится папка `C:\Projects\keyvault`.
2. В папке `keyvault` кликните правой кнопкой → **Open Git Bash here**.
3. Вставьте команды по одной (`Shift + Insert`):

```bash
git init
git add .
git commit -m "Ключница: автовыдача ключей, подписок и файлов после оплаты"
git branch -M main
git remote add origin https://github.com/SetchatkaGlaza/keyvault.git
git push -u origin main
```

**Проверка:**
- На странице репозитория появится README со скриншотами.
- Через 5–8 минут во вкладке **Actions** CI покажет зелёную галочку по четырём задачам: backend, backend-postgres, web, docker.

## 2. Оформить страницу

**About → шестерёнка:**

- **Description:**
  ```text
  Автовыдача цифровых товаров после оплаты: ключи со склада (Fernet, SELECT … FOR UPDATE SKIP LOCKED), подписки через API партнёра с повторами, файлы по подписанной ссылке. ЮKassa, WooCommerce, Telegram Stars, маркетплейс по уникальному коду. FastAPI + React, демо на двойниках.
  ```
- **Website:** `https://setchatkaglaza.github.io/keyvault/` (после пункта 3).
- **Topics:**
  ```text
  digital-goods license-keys auto-delivery yookassa woocommerce webhooks idempotency skip-locked outbox-pattern fernet telegram-stars aiogram fastapi postgresql react typescript vite python docker
  ```
- **Save changes**.

**Картинка для ссылок:** **Settings** → **Social preview** → **Edit** → `docs/github/social-preview.jpg`.

**Закрепить в профиле:** **Customize your pins** → `keyvault` → **Save pins**.

## 3. Страница кейса (GitHub Pages)

**Settings** → **Pages** → **Deploy from a branch** → `main`, папка `/docs` → **Save**.
Через минуту страница откроется по адресу `https://setchatkaglaza.github.io/keyvault/`.

Это статическая витрина. Само приложение на GitHub Pages не работает, ему нужен сервер (см. пункт 6).

## 4. Что не попадёт в репозиторий

`.gitignore` уже настроен. Не попадут:
- `.env`;
- `backend/data/` (база, файлы товаров, состояние двойников);
- `backend/static/` (собранный фронтенд);
- `web/node_modules`, `web/dist`;
- `__pycache__`.

Перед `git push` проверьте командой `git status`, что `.env` нет в списке.

**Попадают специально:**
- `_gen/`: скрипты скриншотов, слайдов и демо-файлов, чтобы картинки можно было пересобрать;
- `docs/screenshots`, `docs/kwork`, `docs/github`: картинки для README, лендинга и портфолио.

В коде есть демо-ключ шифрования склада (`DEMO_VAULT_KEY` в `config.py`). Он нужен, чтобы демо запускалось без настройки, и защищает только вымышленные ключи. В проде (`APP_ENV=prod`) приложение без своих `VAULT_KEYS` и `VAULT_PEPPER` не стартует.

## 5. CI

`.github/workflows/ci.yml` запускается при каждом `git push`:

- **backend:** 23 теста на Python 3.13 и SQLite. Среди них живые: приложение поднимается целиком и проходит сценарии
  «витрина → ЮKassa → выдача», дубль вебхука, отказ карты, WooCommerce, маркетплейс по коду, сбой партнёра с повторами,
  очередь ожидания, возврат, Telegram Stars и гонка оплат за ключи.
- **backend-postgres:** те же тесты на PostgreSQL 17. Там выдача идёт через `SELECT … FOR UPDATE SKIP LOCKED`.
- **web:** проверка типов TypeScript, vitest, сборка Vite.
- **docker:** сборка образа.

Ключи не нужны: касса, магазин, маркетплейс, партнёр, Telegram, S3 и почта работают на двойниках.

## 6. Живое демо

Нужен VPS с Docker и поддомен с HTTPS, например `keys.ваш-домен.ru`. Порядок описан в [DEPLOY.md](DEPLOY.md).

Для публичного демо:
- оставьте `DEMO_MODE=true`: на `/demo/` будет пульт с ботом, почтой и кнопками сценариев;
- не задавайте ключи интеграций, тогда посетители работают с двойниками и ничего не тратят;
- демо сбрасывается кнопкой «Сбросить демо» или по cron: `docker compose down -v && docker compose up -d`.

**Демо с настоящей ЮKassa:** в личном кабинете ЮKassa есть тестовый магазин. Задайте его `YOOKASSA_SHOP_ID` и
`YOOKASSA_SECRET_KEY`, адрес уведомлений `https://ваш-домен/api/hooks/yookassa`. Оплата пойдёт через настоящую
страницу кассы тестовыми картами, деньги не списываются.
