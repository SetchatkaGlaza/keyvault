"""Модель данных. SQLite по умолчанию, PostgreSQL — через DATABASE_URL."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy import (JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint, event)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .config import get_settings


def now() -> datetime:
    """UTC без tzinfo: одинаково в SQLite и PostgreSQL."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON}


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), unique=True)          # артикул: по нему сопоставляются WooCommerce и маркетплейс
    title: Mapped[str] = mapped_column(String(120))
    subtitle: Mapped[str] = mapped_column(String(160), default="")
    category: Mapped[str] = mapped_column(String(32), default="")      # games | software | subscriptions | files
    kind: Mapped[str] = mapped_column(String(8))                       # key | api | file
    price: Mapped[int] = mapped_column(Integer)                        # ₽
    old_price: Mapped[int] = mapped_column(Integer, default=0)
    stars: Mapped[int] = mapped_column(Integer, default=0)             # цена в Telegram Stars (0 — не продаётся в боте)
    description: Mapped[str] = mapped_column(Text, default="")
    instruction: Mapped[str] = mapped_column(Text, default="")         # как активировать: уходит вместе с ключом
    low_stock: Mapped[int] = mapped_column(Integer, default=10)        # порог алерта «осталось мало»
    partner_plan: Mapped[str] = mapped_column(String(40), default="")  # для kind=api: тариф у партнёра
    ask_account: Mapped[bool] = mapped_column(Boolean, default=False)  # для kind=api: спросить email аккаунта
    file_key: Mapped[str] = mapped_column(String(200), default="")     # для kind=file: объект в S3
    file_name: Mapped[str] = mapped_column(String(120), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    market_id: Mapped[int] = mapped_column(Integer, default=0)         # id товара на маркетплейсе (id_goods)
    cover: Mapped[str] = mapped_column(String(120), default="")        # картинка обложки
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    alert_sent: Mapped[bool] = mapped_column(Boolean, default=False)   # алерт об остатке уже отправлен
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Batch(Base):
    """Партия ключей, загруженная одним файлом."""
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    filename: Mapped[str] = mapped_column(String(200), default="")
    supplier: Mapped[str] = mapped_column(String(120), default="")
    cost: Mapped[int] = mapped_column(Integer, default=0)              # закупочная цена за ключ, ₽
    added: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    invalid: Mapped[int] = mapped_column(Integer, default=0)
    actor: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Key(Base):
    __tablename__ = "keys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id"))
    secret: Mapped[bytes] = mapped_column(LargeBinary)                 # Fernet-токен: AES-128-CBC + HMAC-SHA256
    fingerprint: Mapped[str] = mapped_column(String(64))               # HMAC ключа: поиск дублей без расшифровки
    hint: Mapped[str] = mapped_column(String(24), default="")          # маска для админки: ABCD-•••-WXYZ
    # free → issued (→ free при возврате, если не показан) | burned (показан и возвращён / брак)
    status: Mapped[str] = mapped_column(String(8), default="free")
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    added_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime)

    __table_args__ = (UniqueConstraint("product_id", "fingerprint", name="uq_key_fingerprint"),
                      Index("ix_keys_pick", "product_id", "status", "id"))


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(16), unique=True)       # KV-10042 — видит покупатель
    source: Mapped[str] = mapped_column(String(10), index=True)        # shop | telegram | woo | market
    external_id: Mapped[str] = mapped_column(String(80))               # id платежа / заказа / inv в источнике
    # created → paid → delivered | partial | waiting | manual;  любой оплаченный → refunded
    status: Mapped[str] = mapped_column(String(10), default="created", index=True)
    email: Mapped[str] = mapped_column(String(160), default="")
    tg_user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    tg_name: Mapped[str] = mapped_column(String(120), default="")
    amount: Mapped[int] = mapped_column(Integer, default=0)            # в валюте заказа (₽ или ⭐)
    currency: Mapped[str] = mapped_column(String(4), default="RUB")    # RUB | XTR
    token: Mapped[str] = mapped_column(String(64), unique=True)        # секрет страницы заказа /o/<token>
    payment_id: Mapped[str] = mapped_column(String(80), default="")    # id платежа ЮKassa / charge_id Stars
    pay_url: Mapped[str] = mapped_column(String(400), default="")
    note: Mapped[str] = mapped_column(String(400), default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)             # данные источника: ip, user_agent, inv, woo order key…
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime)

    items: Mapped[list[Item]] = relationship(lazy="selectin", cascade="all, delete-orphan", back_populates="order",
                                             order_by="Item.id")

    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_order_source_ext"),)


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    qty: Mapped[int] = mapped_column(Integer, default=1)
    price: Mapped[int] = mapped_column(Integer, default=0)
    account: Mapped[str] = mapped_column(String(160), default="")      # email аккаунта для активации у партнёра

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship(lazy="joined")
    deliveries: Mapped[list[Delivery]] = relationship(lazy="selectin", order_by="Delivery.id", back_populates="item")


class Delivery(Base):
    """Одна выданная единица: ключ со склада, результат партнёрского API или файл."""
    __tablename__ = "deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    key_id: Mapped[int | None] = mapped_column(ForeignKey("keys.id"))
    content: Mapped[bytes | None] = mapped_column(LargeBinary)          # зашифрованный ответ партнёра / ручная выдача
    status: Mapped[str] = mapped_column(String(10), default="issued")   # issued | returned | burned
    revealed_at: Mapped[datetime | None] = mapped_column(DateTime)       # первый показ покупателю
    reveal_count: Mapped[int] = mapped_column(Integer, default=0)
    downloads: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    item: Mapped[Item] = relationship(back_populates="deliveries")


class Job(Base):
    """Очередь фоновых задач (outbox): партнёрский API, письма, сообщения бота, заметки WooCommerce, алерты."""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), index=True)
    item_id: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(8), default="pending", index=True)  # pending | running | done | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=6)
    next_run_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_error: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    done_at: Mapped[datetime | None] = mapped_column(DateTime)

    __table_args__ = (Index("ix_jobs_due", "status", "next_run_at"),)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(10), index=True)
    event: Mapped[str] = mapped_column(String(60), default="")
    external_id: Mapped[str] = mapped_column(String(80), default="")
    signature: Mapped[str] = mapped_column(String(12), default="")     # ok | bad | none | api (сверено через API)
    result: Mapped[str] = mapped_column(String(12), default="")        # processed | duplicate | ignored | rejected | error
    http_status: Mapped[int] = mapped_column(Integer, default=200)
    detail: Mapped[str] = mapped_column(String(400), default="")
    body: Mapped[dict] = mapped_column(JSON, default=dict)
    order_id: Mapped[int | None] = mapped_column(Integer, index=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    actor: Mapped[str] = mapped_column(String(80), default="")          # покупатель | система | admin-имя | бот
    action: Mapped[str] = mapped_column(String(32))
    order_id: Mapped[int | None] = mapped_column(Integer, index=True)
    product_id: Mapped[int | None] = mapped_column(Integer)
    key_id: Mapped[int | None] = mapped_column(Integer)
    ip: Mapped[str] = mapped_column(String(64), default="")
    ua: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(String(400), default="")


class Mail(Base):
    """Отправленные письма. С SMTP_HOST — журнал, без него — демо-ящик."""
    __tablename__ = "mail"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    to: Mapped[str] = mapped_column(String(160), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    html: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, default="")
    order_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="sent")    # sent | failed | demo
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


# ---------------------------------------------------------------- engine

_engine = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def engine():
    global _engine, _sessionmaker
    if _engine is None:
        s = get_settings()
        url = s.database_url
        kw: dict = {}
        if url.startswith("sqlite"):
            s.data_dir.mkdir(parents=True, exist_ok=True)
            kw["connect_args"] = {"timeout": 30}
        else:
            kw.update(pool_size=20, max_overflow=20, pool_pre_ping=True)
        _engine = create_async_engine(url, **kw)
        if url.startswith("sqlite"):
            @event.listens_for(_engine.sync_engine, "connect")
            def _pragmas(conn, _):
                conn.isolation_level = None  # транзакциями управляем сами: BEGIN IMMEDIATE при выдаче
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()

            @event.listens_for(_engine.sync_engine, "begin")
            def _begin(conn):
                # SQLite в режиме WAL: транзакция, которая сначала читает, а потом пишет, получает «database is
                # locked» сразу (снимок устарел), busy_timeout не помогает. Поэтому каждая транзакция берёт
                # блокировку записи в начале (BEGIN IMMEDIATE) и ждёт её до busy_timeout. Для магазина на
                # SQLite это дешёвая сериализация; в PostgreSQL этого нет — там строки блокирует FOR UPDATE.
                conn.exec_driver_sql("BEGIN" if conn.get_execution_options().get("deferred") else "BEGIN IMMEDIATE")
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def is_pg() -> bool:
    return engine().dialect.name == "postgresql"


@asynccontextmanager
async def session(immediate: bool = False):
    """Сессия БД. immediate=True — «эта транзакция выдаёт ключи»: в PostgreSQL блокировки строк ставит сам код
    (FOR UPDATE / SKIP LOCKED), в SQLite каждая транзакция и так начинается с BEGIN IMMEDIATE (см. engine())."""
    engine()
    assert _sessionmaker is not None
    async with _sessionmaker() as s:
        yield s


async def init_db():
    async with engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def reset_engine():
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
