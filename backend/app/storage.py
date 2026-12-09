"""S3-хранилище файловых товаров: приватный бакет и подписанные ссылки (AWS Signature V4, без boto3).

Файл товара (архив пресетов, шаблон Excel) лежит в приватном бакете. Покупатель получает не постоянную
ссылку, а подписанную на file_link_minutes минут, с именем файла в response-content-disposition.
Подходит любое S3-совместимое хранилище: Selectel, Yandex Object Storage, MinIO, AWS.
Без настроек работает двойник S3 внутри приложения — он проверяет ту же подпись и срок.
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

import httpx

from .config import get_settings


def _h(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def signing_key(secret: str, date: str, region: str, service: str = "s3") -> bytes:
    return _h(_h(_h(_h(("AWS4" + secret).encode(), date), region), service), "aws4_request")


def canonical_query(params: dict[str, str]) -> str:
    return "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted(params.items()))


def string_to_sign(method: str, path: str, params: dict[str, str], host: str, amz_date: str, scope: str) -> str:
    creq = "\n".join([method, quote(path, safe="/-_.~"), canonical_query(params),
                      f"host:{host}\n", "host", "UNSIGNED-PAYLOAD"])
    return "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(creq.encode()).hexdigest()])


def presign(method: str, key: str, expires: int = 900, *, endpoint: str | None = None, host: str | None = None,
            at: datetime | None = None, extra: dict[str, str] | None = None) -> str:
    """Подписанная ссылка в path-style: {endpoint}/{bucket}/{key}?X-Amz-…

    host — заголовок Host, под который подписываем (если отличается от endpoint: двойник за прокси).
    extra — дополнительные параметры, входящие в подпись (response-content-disposition и т. п.).
    """
    s = get_settings()
    ep = (endpoint or s.effective_s3_endpoint).rstrip("/")
    u = urlsplit(ep if "://" in ep else "http://x" + ep)
    sign_host = host or u.netloc
    path = f"{u.path}/{s.s3_bucket}/{key}"
    t = at or datetime.now(UTC)
    amz_date, date = t.strftime("%Y%m%dT%H%M%SZ"), t.strftime("%Y%m%d")
    scope = f"{date}/{s.s3_region}/s3/aws4_request"
    params = {"X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Credential": f"{s.s3_access_key}/{scope}",
              "X-Amz-Date": amz_date, "X-Amz-Expires": str(expires), "X-Amz-SignedHeaders": "host", **(extra or {})}
    sts = string_to_sign(method, path, params, sign_host, amz_date, scope)
    params["X-Amz-Signature"] = hmac.new(signing_key(s.s3_secret_key, date, s.s3_region),
                                         sts.encode(), hashlib.sha256).hexdigest()
    qs = canonical_query(params)
    if "://" not in ep:  # относительный endpoint (двойник для браузера)
        return f"{quote(path, safe='/-_.~')}?{qs}"
    return f"{u.scheme}://{u.netloc}{quote(path, safe='/-_.~')}?{qs}"


def verify(method: str, path: str, query: dict[str, str], host: str, secret: str, region: str,
           access_key: str, now: datetime | None = None) -> str | None:
    """Проверка presigned-запроса (для двойника S3). None — подпись верна, иначе текст ошибки."""
    try:
        sig = query["X-Amz-Signature"]
        amz_date = query["X-Amz-Date"]
        expires = int(query["X-Amz-Expires"])
        cred = query["X-Amz-Credential"]
    except (KeyError, ValueError):
        return "AccessDenied: нет параметров подписи"
    if not cred.startswith(access_key + "/"):
        return "InvalidAccessKeyId"
    t = datetime.strptime(amz_date, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    if ((now or datetime.now(UTC)) - t).total_seconds() > expires:
        return "AccessDenied: Request has expired"
    date = amz_date[:8]
    scope = cred.split("/", 1)[1]
    params = {k: v for k, v in query.items() if k != "X-Amz-Signature"}
    sts = string_to_sign(method, path, params, host, amz_date, scope)
    want = hmac.new(signing_key(secret, date, region), sts.encode(), hashlib.sha256).hexdigest()
    return None if hmac.compare_digest(want, sig) else "SignatureDoesNotMatch"


def download_url(key: str, filename: str, request_host: str) -> str:
    """Ссылка на скачивание для покупателя. Двойник — относительная, под Host того же запроса."""
    s = get_settings()
    extra = {"response-content-disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    expires = s.file_link_minutes * 60
    if s.s3_is_twin:
        return presign("GET", key, expires, endpoint="/twin/s3", host=request_host, extra=extra)
    return presign("GET", key, expires, extra=extra)


async def put_bytes(key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.put(presign("PUT", key, 300), content=data, headers={"Content-Type": content_type})
        r.raise_for_status()


async def exists(key: str) -> bool:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(presign("GET", key, 300), headers={"Range": "bytes=0-0"})
        return r.status_code in (200, 206)


async def delete(key: str) -> None:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.delete(presign("DELETE", key, 300))
        if r.status_code not in (200, 204, 404):
            r.raise_for_status()
