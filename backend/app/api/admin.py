"""API админки: сводка, товары и склад, заказы и действия по ним, журналы."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from .. import orders, refunds, stock, storage
from ..config import get_settings
from ..db import (Audit, Batch, Delivery, Item, Job, Key, Mail, Order, Product, WebhookEvent, now, session)
from .deps import admin_name, iso
from .shop import STATUS_RU

router = APIRouter(prefix="/api/admin", tags=["админка"])
SOURCE_RU = {"shop": "Витрина · ЮKassa", "telegram": "Telegram Stars", "woo": "WooCommerce", "market": "Маркетплейс"}
MAX_UPLOAD = 5 * 1024 * 1024


@router.get("/me")
async def me(who: str = Depends(admin_name)):
    return {"name": who}


# ---------------------------------------------------------------- сводка

@router.get("/summary")
async def summary(_: str = Depends(admin_name)):
    day0 = now().replace(hour=0, minute=0, second=0, microsecond=0)
    since = day0 - timedelta(days=13)
    async with session() as s:
        paid = list((await s.execute(select(Order).where(Order.paid_at.is_not(None), Order.paid_at >= since))).scalars())
        by_status = dict((await s.execute(select(Order.status, func.count()).group_by(Order.status))).all())
        prods = list((await s.execute(select(Product).order_by(Product.sort, Product.id))).scalars())
        st = await stock.stock_summary(s)
        hooks = list((await s.execute(select(WebhookEvent.result, func.count())
                                      .where(WebhookEvent.created_at >= now() - timedelta(days=1))
                                      .group_by(WebhookEvent.result))).all())
        failed_jobs = (await s.execute(select(func.count()).select_from(Job).where(Job.status == "failed"))).scalar_one()
    days = [(day0 - timedelta(days=13 - i)) for i in range(14)]
    chart = []
    for d in days:
        row = {"date": d.date().isoformat()}
        for src in SOURCE_RU:
            row[src] = sum(o.amount for o in paid if o.currency == "RUB" and o.source == src
                           and d <= o.paid_at < d + timedelta(days=1))
        row["telegram_stars"] = sum(o.amount for o in paid if o.currency == "XTR" and d <= o.paid_at < d + timedelta(days=1))
        chart.append(row)
    today = [o for o in paid if o.paid_at >= day0 and o.status != "refunded"]
    speed = sorted((o.delivered_at - o.paid_at).total_seconds() for o in paid if o.delivered_at and o.paid_at)
    low = [{"id": p.id, "title": p.title, "free": st.get(p.id, {}).get("free", 0), "threshold": p.low_stock}
           for p in prods if p.kind == "key" and p.active and st.get(p.id, {}).get("free", 0) < p.low_stock]
    return {"today": {"orders": len(today), "revenue": sum(o.amount for o in today if o.currency == "RUB"),
                      "stars": sum(o.amount for o in today if o.currency == "XTR")},
            "statuses": by_status, "manual": by_status.get("manual", 0), "waiting": by_status.get("waiting", 0),
            "speed_median": speed[len(speed) // 2] if speed else None,
            "speed_p95": speed[int(len(speed) * 0.95)] if speed else None,
            "chart": chart, "low_stock": low, "webhooks_24h": dict(hooks), "failed_jobs": failed_jobs}


# ---------------------------------------------------------------- товары и склад

def product_row(p: Product, c: dict) -> dict:
    return {"id": p.id, "sku": p.sku, "title": p.title, "subtitle": p.subtitle, "category": p.category, "kind": p.kind,
            "price": p.price, "stars": p.stars, "low_stock": p.low_stock, "active": p.active, "cover": p.cover,
            "partner_plan": p.partner_plan, "ask_account": p.ask_account, "market_id": p.market_id,
            "file_name": p.file_name, "file_size": p.file_size, "instruction": p.instruction,
            "free": c.get("free", 0), "issued": c.get("issued", 0), "burned": c.get("burned", 0)}


@router.get("/products")
async def products(_: str = Depends(admin_name)):
    async with session() as s:
        st = await stock.stock_summary(s)
        rows = list((await s.execute(select(Product).order_by(Product.sort, Product.id))).scalars())
        sold = dict((await s.execute(select(Item.product_id, func.sum(Item.qty)).join(Order)
                                     .where(Order.status.in_(("delivered", "paid", "waiting", "manual")))
                                     .group_by(Item.product_id))).all())
    return {"products": [product_row(p, st.get(p.id, {})) | {"sold": int(sold.get(p.id) or 0)} for p in rows]}


SKU_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,39}$")
CATEGORIES = ("games", "software", "subscriptions", "files")
COVERS = ("star", "star-dlx", "shield", "office", "gift", "vpn", "cloud", "presets", "finmodel")


class ProductPatch(BaseModel):
    title: str | None = None
    subtitle: str | None = None
    description: str | None = None
    instruction: str | None = None
    category: str | None = None
    cover: str | None = None
    price: int | None = None
    old_price: int | None = None
    stars: int | None = None
    low_stock: int | None = None
    active: bool | None = None
    partner_plan: str | None = None
    ask_account: bool | None = None
    market_id: int | None = None


class ProductCreate(ProductPatch):
    sku: str
    title: str
    kind: str
    price: int


async def _check_product(s, data: dict, kind: str, pid: int = 0) -> None:
    """Общие проверки для создания и правки. Ошибки — 422/409 с понятным текстом для формы."""
    for k in ("price", "old_price", "stars", "low_stock", "market_id"):
        if data.get(k) is not None and data[k] < 0:
            raise HTTPException(422, "значения не могут быть отрицательными")
    if data.get("price") is not None and not 1 <= data["price"] <= 1_000_000:
        raise HTTPException(422, "цена — от 1 до 1 000 000 ₽")
    if "title" in data and not (data["title"] or "").strip():
        raise HTTPException(422, "укажите название")
    if data.get("category") and data["category"] not in CATEGORIES:
        raise HTTPException(422, f"категория — одна из: {', '.join(CATEGORIES)}")
    if data.get("cover") and data["cover"] not in COVERS:
        raise HTTPException(422, "неизвестная обложка")
    if kind == "api" and "partner_plan" in data and not (data["partner_plan"] or "").strip():
        raise HTTPException(422, "для товара через партнёра нужен план (тариф) у партнёра")
    if data.get("market_id"):
        other = (await s.execute(select(Product.sku).where(Product.market_id == data["market_id"],
                                                           Product.id != pid))).scalar_one_or_none()
        if other:
            raise HTTPException(409, f"ID на маркетплейсе уже привязан к {other}")


@router.post("/products")
async def create_product(body: ProductCreate, who: str = Depends(admin_name)):
    data = body.model_dump(exclude_none=True)
    data["sku"] = data["sku"].strip().upper()
    if not SKU_RE.match(data["sku"]):
        raise HTTPException(422, "артикул: латиница, цифры, дефис и подчёркивание, 2–40 символов")
    if data["kind"] not in ("key", "api", "file"):
        raise HTTPException(422, "тип выдачи: key, api или file")
    if data["kind"] == "api":
        data.setdefault("partner_plan", "")
    async with session(immediate=True) as s:
        await _check_product(s, data, data["kind"])
        if (await s.execute(select(Product.id).where(Product.sku == data["sku"]))).scalar_one_or_none():
            raise HTTPException(409, f"товар с артикулом {data['sku']} уже есть")
        data.setdefault("cover", {"key": "star", "api": "cloud", "file": "presets"}[data["kind"]])
        data.setdefault("category", {"key": "software", "api": "subscriptions", "file": "files"}[data["kind"]])
        data.setdefault("low_stock", get_settings().low_stock_default)
        data.setdefault("active", False)  # новый товар скрыт, пока не загружены ключи или файл
        data["sort"] = ((await s.execute(select(func.max(Product.sort)))).scalar() or 0) + 1
        p = Product(**{k: (v.strip() if isinstance(v, str) else v) for k, v in data.items()})
        s.add(p)
        await s.flush()
        await orders.audit(s, "product_created", actor=who, product_id=p.id, detail=f"{p.sku} · {p.title}")
        await s.commit()
        return product_row(p, {})


@router.patch("/products/{pid}")
async def patch_product(pid: int, body: ProductPatch, who: str = Depends(admin_name)):
    async with session(immediate=True) as s:
        p = await s.get(Product, pid)
        if not p:
            raise HTTPException(404)
        changes = body.model_dump(exclude_none=True)
        await _check_product(s, changes, p.kind, pid)
        for k, v in changes.items():
            setattr(p, k, v.strip() if isinstance(v, str) else v)
        await orders.audit(s, "product_updated", actor=who, product_id=p.id, detail=", ".join(changes))
        await s.commit()
        return product_row(p, (await stock.stock_summary(s)).get(p.id, {}))


@router.post("/products/{pid}/keys")
async def upload_keys(pid: int, who: str = Depends(admin_name), file: UploadFile | None = File(None),
                      text: str = Form(""), supplier: str = Form(""), cost: int = Form(0)):
    """Загрузка партии: CSV/TXT-файл или текст (по ключу в строке). Дубли и мусор отбрасываются."""
    raw: bytes | str = text
    name = "вставка из буфера"
    if file is not None and file.filename:
        raw = await file.read(MAX_UPLOAD + 1)
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(413, "файл больше 5 МБ — разбейте партию")
        name = file.filename
    if not raw or not (raw.strip() if isinstance(raw, str) else raw.strip()):
        raise HTTPException(422, "пустая партия")
    async with session(immediate=True) as s:
        p = await s.get(Product, pid)
        if not p or p.kind != "key":
            raise HTTPException(404, "склад ключей есть только у товаров с типом «ключ»")
        b = await stock.import_keys(s, p, raw, filename=name, supplier=supplier, cost=cost, actor=who)
        await orders.audit(s, "keys_imported", actor=who, product_id=p.id,
                           detail=f"{name}: +{b.added}, дублей {b.duplicates}, мусора {b.invalid}")
        await s.commit()
        res = {"batch_id": b.id, "added": b.added, "duplicates": b.duplicates, "invalid": b.invalid}
    res["delivered_waiting"] = await orders.retry_waiting(pid) if res["added"] else 0
    return res


@router.post("/products/{pid}/file")
async def upload_file(pid: int, file: UploadFile = File(...), who: str = Depends(admin_name)):
    data = await file.read(50 * 1024 * 1024 + 1)
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "файл больше 50 МБ")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", file.filename or "file")[-80:]
    async with session() as s:
        p = await s.get(Product, pid)
        if not p or p.kind != "file":
            raise HTTPException(404, "файл можно загрузить только товару с типом «файл»")
        sku = p.sku
    key = f"products/{sku.lower()}/{now().strftime('%Y%m%d%H%M%S')}-{safe}"
    await storage.put_bytes(key, data, file.content_type or "application/octet-stream")  # без открытой транзакции
    async with session() as s:
        p = await s.get(Product, pid)
        old = p.file_key
        p.file_key, p.file_name, p.file_size = key, file.filename or safe, len(data)
        await orders.audit(s, "file_uploaded", actor=who, product_id=p.id, detail=f"{p.file_name} · {len(data)} Б")
        await s.commit()
    if old:
        try:
            await storage.delete(old)
        except Exception:  # noqa: BLE001 — старый файл не критичен
            pass
    return {"file_name": p.file_name, "file_size": p.file_size}


COVER_MAGIC = ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"RIFF", "webp"))


def cover_dir():
    d = get_settings().data_dir / "covers"
    d.mkdir(parents=True, exist_ok=True)
    return d


@router.post("/products/{pid}/cover")
async def upload_cover(pid: int, file: UploadFile = File(...), who: str = Depends(admin_name)):
    """Своя обложка товара: JPEG, PNG или WebP до 5 МБ. Хранится на диске рядом с базой и раздаётся публично."""
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "обложка больше 5 МБ")
    ext = next((e for magic, e in COVER_MAGIC if data.startswith(magic)), None)
    if ext == "webp" and data[8:12] != b"WEBP":
        ext = None
    if not ext:
        raise HTTPException(422, "обложка — картинка JPEG, PNG или WebP")
    name = f"{pid}-{hashlib.sha256(data).hexdigest()[:12]}.{ext}"
    async with session() as s:
        p = await s.get(Product, pid)
        if not p:
            raise HTTPException(404)
        (cover_dir() / name).write_bytes(data)
        old, p.cover = p.cover, f"/api/media/covers/{name}"
        await orders.audit(s, "cover_uploaded", actor=who, product_id=p.id, detail=f"{file.filename or name} · {len(data)} Б")
        await s.commit()
        row = product_row(p, (await stock.stock_summary(s)).get(p.id, {}))
    if old.startswith("/api/media/covers/") and old != p.cover:
        (cover_dir() / old.rsplit("/", 1)[1]).unlink(missing_ok=True)
    return row


@router.get("/products/{pid}/keys")
async def product_keys(pid: int, status: str = "", limit: int = 200, _: str = Depends(admin_name)):
    async with session() as s:
        q = select(Key, Order.number).outerjoin(Order, Order.id == Key.order_id).where(Key.product_id == pid)
        if status:
            q = q.where(Key.status == status)
        rows = (await s.execute(q.order_by(Key.id.desc()).limit(min(limit, 1000)))).all()
        batches = list((await s.execute(select(Batch).where(Batch.product_id == pid).order_by(Batch.id.desc()))).scalars())
    return {"keys": [{"id": k.id, "hint": k.hint, "status": k.status, "order": num, "batch_id": k.batch_id,
                      "added_at": iso(k.added_at), "issued_at": iso(k.issued_at)} for k, num in rows],
            "batches": [{"id": b.id, "filename": b.filename, "supplier": b.supplier, "cost": b.cost, "added": b.added,
                         "duplicates": b.duplicates, "invalid": b.invalid, "actor": b.actor, "created_at": iso(b.created_at)}
                        for b in batches]}


@router.post("/keys/{kid}/burn")
async def burn_key(kid: int, who: str = Depends(admin_name)):
    async with session(immediate=True) as s:
        k = await s.get(Key, kid)
        if not k or k.status != "free":
            raise HTTPException(409, "списать можно только свободный ключ")
        k.status = "burned"
        await orders.audit(s, "key_burned", actor=who, key_id=k.id, product_id=k.product_id, detail=k.hint)
        await s.commit()
    return {"ok": True}


# ---------------------------------------------------------------- заказы

@router.get("/orders")
async def list_orders(status: str = "", source: str = "", q: str = "", limit: int = 100,
                      _: str = Depends(admin_name)):
    async with session() as s:
        qq = select(Order).where(Order.status != "created") if status != "created" else select(Order)
        if status:
            qq = qq.where(Order.status == status)
        if source:
            qq = qq.where(Order.source == source)
        if q.strip():
            like = f"%{q.strip().lower()}%"
            qq = qq.where(or_(func.lower(Order.number).like(like), Order.email.like(like),
                              Order.external_id.like(like), func.lower(Order.tg_name).like(like)))
        rows = list((await s.execute(qq.order_by(Order.id.desc()).limit(min(limit, 500)))).scalars())
    return {"orders": [orders.public(o) | {"status_ru": STATUS_RU.get(o.status, o.status),
                                          "source_ru": SOURCE_RU.get(o.source, o.source)} for o in rows]}


@router.get("/orders/{oid}")
async def order_detail(oid: int, _: str = Depends(admin_name)):
    async with session() as s:
        o = await s.get(Order, oid)
        if not o:
            raise HTTPException(404)
        dels = []
        for it in o.items:
            for d in it.deliveries:
                k = await s.get(Key, d.key_id) if d.key_id else None
                dels.append({"id": d.id, "item_id": it.id, "title": it.product.title, "kind": d.kind,
                             "hint": k.hint if k else ("файл" if d.kind == "file" else "текст выдачи"),
                             "status": d.status, "revealed_at": iso(d.revealed_at), "reveal_count": d.reveal_count,
                             "downloads": d.downloads, "created_at": iso(d.created_at)})
        jobs = list((await s.execute(select(Job).where(Job.order_id == oid).order_by(Job.id))).scalars())
        audit = list((await s.execute(select(Audit).where(Audit.order_id == oid).order_by(Audit.id))).scalars())
        hooks = list((await s.execute(select(WebhookEvent).where(WebhookEvent.order_id == oid).order_by(WebhookEvent.id))).scalars())
        mails = list((await s.execute(select(Mail).where(Mail.order_id == oid).order_by(Mail.id))).scalars())
        return orders.public(o) | {
            "status_ru": STATUS_RU.get(o.status, o.status), "source_ru": SOURCE_RU.get(o.source, o.source),
            "url": orders.order_url(o), "meta": o.meta, "deliveries": dels,
            "jobs": [{"id": j.id, "kind": j.kind, "status": j.status, "attempts": j.attempts, "max": j.max_attempts,
                      "next_run_at": iso(j.next_run_at), "last_error": j.last_error, "payload": j.payload} for j in jobs],
            "audit": [{"at": iso(a.at), "actor": a.actor, "action": a.action, "detail": a.detail, "ip": a.ip}
                      for a in audit],
            "webhooks": [{"id": h.id, "at": iso(h.created_at), "source": h.source, "event": h.event, "result": h.result,
                          "signature": h.signature, "detail": h.detail} for h in hooks],
            "mails": [{"id": m.id, "subject": m.subject, "to": m.to, "status": m.status, "at": iso(m.created_at)}
                      for m in mails]}


class Reason(BaseModel):
    reason: str = ""


class Content(BaseModel):
    content: str


@router.post("/orders/{oid}/refund")
async def refund(oid: int, body: Reason, who: str = Depends(admin_name)):
    try:
        return await refunds.refund(oid, who, body.reason)
    except (refunds.RefundError, orders.OrderError) as e:
        raise HTTPException(409, str(e)) from None


@router.post("/orders/{oid}/resend")
async def resend(oid: int, who: str = Depends(admin_name)):
    async with session() as s:
        o = await s.get(Order, oid)
        if not o or o.status not in ("delivered", "waiting", "refunded"):
            raise HTTPException(409, "отправить повторно можно выданный, ожидающий или возвращённый заказ")
        orders.notify(s, o, o.status)
        await orders.audit(s, "resent", actor=who, order_id=o.id)
        await s.commit()
    return {"ok": True}


@router.post("/orders/{oid}/fulfill")
async def refulfill(oid: int, who: str = Depends(admin_name)):
    status = await orders.fulfill(oid)
    return {"status": status}


@router.post("/orders/{oid}/retry-partner")
async def retry_partner(oid: int, who: str = Depends(admin_name)):
    n = await orders.retry_partner(oid, who)
    if not n:
        raise HTTPException(409, "нет проваленных заданий партнёра")
    return {"retried": n}


@router.post("/deliveries/{did}/replace")
async def replace(did: int, body: Reason, who: str = Depends(admin_name)):
    try:
        new_id = await orders.replace_key(did, who, body.reason)
    except orders.OrderError as e:
        raise HTTPException(409, str(e)) from None
    return {"delivery_id": new_id}


@router.post("/deliveries/{did}/reveal")
async def admin_reveal(did: int, who: str = Depends(admin_name)):
    """Показ ключа менеджеру (например, чтобы продиктовать в поддержке) — тоже в журнал."""
    async with session() as s:
        d = await s.get(Delivery, did)
        if not d:
            raise HTTPException(404)
        k = await s.get(Key, d.key_id) if d.key_id else None
        it = await s.get(Item, d.item_id)
        await orders.audit(s, "admin_revealed", actor=who, order_id=it.order_id, key_id=d.key_id,
                           detail=k.hint if k else d.kind)
        await s.commit()
        return {"value": orders.content_of(d, k)}


@router.post("/items/{iid}/manual")
async def manual(iid: int, body: Content, who: str = Depends(admin_name)):
    if not body.content.strip():
        raise HTTPException(422, "пустая выдача")
    try:
        await orders.manual_issue(iid, body.content, who)
    except orders.OrderError as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}


# ---------------------------------------------------------------- журналы

@router.get("/webhooks")
async def webhooks(source: str = "", result: str = "", limit: int = 100, _: str = Depends(admin_name)):
    async with session() as s:
        q = select(WebhookEvent)
        if source:
            q = q.where(WebhookEvent.source == source)
        if result:
            q = q.where(WebhookEvent.result == result)
        rows = list((await s.execute(q.order_by(WebhookEvent.id.desc()).limit(min(limit, 500)))).scalars())
    return {"events": [{"id": h.id, "at": iso(h.created_at), "source": h.source, "event": h.event,
                        "external_id": h.external_id, "signature": h.signature, "result": h.result,
                        "http_status": h.http_status, "detail": h.detail, "order_id": h.order_id, "ip": h.ip, "ms": h.ms,
                        "body": h.body} for h in rows]}


@router.get("/jobs")
async def jobs(status: str = "", _: str = Depends(admin_name)):
    async with session() as s:
        q = select(Job, Order.number).outerjoin(Order, Order.id == Job.order_id)
        if status:
            q = q.where(Job.status == status)
        rows = (await s.execute(q.order_by(Job.id.desc()).limit(200))).all()
    return {"jobs": [{"id": j.id, "kind": j.kind, "order_id": j.order_id, "order": num, "status": j.status,
                      "attempts": j.attempts, "max": j.max_attempts, "next_run_at": iso(j.next_run_at),
                      "last_error": j.last_error, "created_at": iso(j.created_at)} for j, num in rows]}


@router.get("/audit")
async def audit_log(action: str = "", limit: int = 200, _: str = Depends(admin_name)):
    async with session() as s:
        q = select(Audit, Order.number).outerjoin(Order, Order.id == Audit.order_id)
        if action:
            q = q.where(Audit.action == action)
        rows = (await s.execute(q.order_by(Audit.id.desc()).limit(min(limit, 1000)))).all()
    return {"audit": [{"id": a.id, "at": iso(a.at), "actor": a.actor, "action": a.action, "order": num,
                       "order_id": a.order_id, "detail": a.detail, "ip": a.ip, "ua": a.ua} for a, num in rows]}


@router.get("/export/deliveries.csv")
async def export_deliveries(_: str = Depends(admin_name)):
    """Журнал выдач для бухгалтерии и споров: без самих ключей, только маски."""
    async with session() as s:
        rows = (await s.execute(
            select(Delivery, Item, Order, Product, Key).join(Item, Item.id == Delivery.item_id)
            .join(Order, Order.id == Item.order_id).join(Product, Product.id == Item.product_id)
            .outerjoin(Key, Key.id == Delivery.key_id).order_by(Delivery.id))).all()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Выдача", "Заказ", "Источник", "Покупатель", "Товар", "Тип", "Маска ключа", "Статус", "Выдан",
                "Первый показ", "Показов", "Скачиваний"])
    for d, it, o, p, k in rows:
        w.writerow([d.id, o.number, SOURCE_RU.get(o.source, o.source), o.email or o.tg_name, p.title, d.kind,
                    k.hint if k else "", d.status, iso(d.created_at), iso(d.revealed_at) or "", d.reveal_count, d.downloads])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=deliveries.csv"})
