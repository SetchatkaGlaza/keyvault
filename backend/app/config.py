"""Настройки из переменных окружения (.env).

Без ключей всё работает на двойниках: Telegram Bot API (с оплатой звёздами), ЮKassa, WooCommerce,
маркетплейс ключей, партнёрский API подписок, S3 и почта поднимаются внутри того же процесса и говорят
по тем же HTTP-протоколам, что и настоящие. Боевой сервис включается ключом — код не меняется.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE = Path(__file__).resolve().parent.parent  # backend/

TWIN_BOT_TOKEN = "7100000001:TWIN-kluchnitsa-demo-token-000000000"
# Ключ шифрования склада для демо. В проде задайте свой: python -m app.cli gen-key
DEMO_VAULT_KEY = "ZGVtby1rZXl2YXVsdC1rZXktZG8tbm90LXVzZS0wMDA="


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BASE.parent / ".env", BASE / ".env"), extra="ignore")

    app_env: str = "dev"
    demo_mode: bool = True
    shop_name: str = "Ключница"
    public_url: str = "http://localhost:8000"      # адрес витрины: ссылки в письмах, return_url оплаты
    internal_url: str = "http://127.0.0.1:8000"    # адрес приложения для запросов к своим двойникам
    database_url: str = f"sqlite+aiosqlite:///{BASE / 'data' / 'app.db'}"
    data_dir: Path = BASE / "data"
    admin_token: str = ""                           # пароль админки; пусто в демо — вход кнопкой

    # --- склад ---
    vault_keys: str = ""        # ключи Fernet через запятую: первый шифрует, остальные только читают (ротация)
    vault_pepper: str = ""      # секрет для отпечатков ключей (поиск дублей); не меняется при ротации
    low_stock_default: int = 10
    order_link_days: int = 30   # сколько живёт секретная ссылка на страницу заказа
    max_qty: int = 5            # максимум единиц одного товара в заказе с витрины
    partner_backoff: str = "5,15,60,300,900"  # паузы между попытками партнёрского API, секунды
    file_link_minutes: int = 60                 # срок подписанной ссылки на скачивание файла

    # --- ЮKassa ---
    yookassa_shop_id: str = ""
    yookassa_secret_key: str = ""
    yookassa_api: str = "https://api.yookassa.ru"
    yookassa_check_ip: bool = True  # проверять, что уведомление пришло с IP ЮKassa (в проде)

    # --- WooCommerce ---
    woo_url: str = ""               # https://shop.example.ru — пусто: двойник магазина WordPress
    woo_consumer_key: str = ""
    woo_consumer_secret: str = ""
    woo_webhook_secret: str = ""    # секрет вебхука из WooCommerce → Настройки → Дополнительно → Вебхуки

    # --- маркетплейс (схема Digiseller: уникальный код) ---
    market_api: str = ""            # https://api.digiseller.com — пусто: двойник
    market_seller_id: str = ""
    market_api_key: str = ""

    # --- партнёрский API подписок ---
    partner_api: str = ""           # пусто: двойник
    partner_token: str = ""

    # --- Telegram ---
    bot_token: str = ""
    bot_username: str = "kluchnitsa_shop_bot"
    telegram_api_base: str = ""
    admin_chat_id: int = 0          # куда слать алерты склада и ручной обработки; 0 в демо — группа двойника

    # --- почта ---
    smtp_host: str = ""             # пусто: письма копятся в демо-ящике
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Ключница <shop@example.ru>"
    smtp_tls: bool = True

    # --- S3 для файловых товаров ---
    s3_endpoint: str = ""
    s3_region: str = "ru-1"
    s3_bucket: str = "keyvault"
    s3_access_key: str = "twin-access"
    s3_secret_key: str = "twin-secret"

    # ---------------------------------------------------------------- производные
    @property
    def bot_is_twin(self) -> bool:
        return not self.bot_token

    @property
    def effective_bot_token(self) -> str:
        return self.bot_token or TWIN_BOT_TOKEN

    @property
    def effective_api_base(self) -> str:
        if self.telegram_api_base:
            return self.telegram_api_base.rstrip("/")
        if self.bot_is_twin:
            return self.internal_url + "/twin/tg"
        return "https://api.telegram.org"

    @property
    def yookassa_is_twin(self) -> bool:
        return not (self.yookassa_shop_id and self.yookassa_secret_key)

    @property
    def yookassa_creds(self) -> tuple[str, str, str]:
        if self.yookassa_is_twin:
            from .twins.yookassa import SECRET, SHOP_ID
            return SHOP_ID, SECRET, self.internal_url + "/twin/yookassa"
        return self.yookassa_shop_id, self.yookassa_secret_key, self.yookassa_api.rstrip("/")

    @property
    def woo_is_twin(self) -> bool:
        return not self.woo_url

    @property
    def woo_creds(self) -> tuple[str, str, str, str]:
        if self.woo_is_twin:
            from .twins.woo import CK, CS, WEBHOOK_SECRET
            return self.internal_url + "/twin/woo", CK, CS, WEBHOOK_SECRET
        return self.woo_url.rstrip("/"), self.woo_consumer_key, self.woo_consumer_secret, self.woo_webhook_secret

    @property
    def market_is_twin(self) -> bool:
        return not self.market_api

    @property
    def market_creds(self) -> tuple[str, str, str]:
        if self.market_is_twin:
            from .twins.market import API_KEY, SELLER_ID
            return self.internal_url + "/twin/market", SELLER_ID, API_KEY
        return self.market_api.rstrip("/"), self.market_seller_id, self.market_api_key

    @property
    def partner_is_twin(self) -> bool:
        return not self.partner_api

    @property
    def partner_creds(self) -> tuple[str, str]:
        if self.partner_is_twin:
            from .twins.partner import TOKEN
            return self.internal_url + "/twin/partner", TOKEN
        return self.partner_api.rstrip("/"), self.partner_token

    @property
    def smtp_is_twin(self) -> bool:
        return not self.smtp_host

    @property
    def s3_is_twin(self) -> bool:
        return not self.s3_endpoint

    @property
    def effective_s3_endpoint(self) -> str:
        return (self.s3_endpoint or self.internal_url + "/twin/s3").rstrip("/")

    @property
    def vault_key_list(self) -> list[str]:
        keys = [k.strip() for k in self.vault_keys.split(",") if k.strip()]
        return keys or [DEMO_VAULT_KEY]

    @property
    def effective_pepper(self) -> bytes:
        return (self.vault_pepper or "demo-pepper-keyvault").encode()

    @property
    def backoff(self) -> list[int]:
        return [int(x) for x in self.partner_backoff.split(",") if x.strip().isdigit()] or [5]

    def twins(self) -> dict[str, bool]:
        return {"telegram": self.bot_is_twin, "yookassa": self.yookassa_is_twin, "woocommerce": self.woo_is_twin,
                "market": self.market_is_twin, "partner": self.partner_is_twin, "smtp": self.smtp_is_twin,
                "s3": self.s3_is_twin, "vault_demo_key": not self.vault_keys.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
