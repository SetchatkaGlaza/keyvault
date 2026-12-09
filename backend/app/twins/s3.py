"""Двойник S3: приватный бакет. PUT/GET/DELETE только по presigned URL с проверкой подписи SigV4 и срока.

Без подписи GET отвечает 403 — так же, как настоящий приватный бакет: файл товара нельзя скачать,
просто угадав адрес. Файлы лежат в data/s3/{bucket}/.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse

from ..config import get_settings
from ..storage import verify

router = APIRouter(prefix="/twin/s3", include_in_schema=False)

TYPES = {".zip": "application/zip", ".pdf": "application/pdf",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _path(bucket: str, key: str) -> Path:
    s = get_settings()
    if bucket != s.s3_bucket:
        raise HTTPException(404, "NoSuchBucket")
    root = (s.data_dir / "s3" / bucket).resolve()
    p = (root / key).resolve()
    if root not in p.parents:
        raise HTTPException(400, "InvalidKey")
    return p


def _check(request: Request, method: str) -> None:
    s = get_settings()
    err = verify(method, request.url.path, dict(request.query_params), request.headers.get("host", ""),
                 s.s3_secret_key, s.s3_region, s.s3_access_key)
    if err:
        raise HTTPException(403, err)


@router.put("/{bucket}/{key:path}")
async def put_object(bucket: str, key: str, request: Request):
    _check(request, "PUT")
    p = _path(bucket, key)
    body = await request.body()
    if len(body) > 50 * 1024 * 1024:
        raise HTTPException(413, "EntityTooLarge")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    return Response(status_code=200, headers={"ETag": f'"{len(body)}"'})


@router.get("/{bucket}/{key:path}")
async def get_object(bucket: str, key: str, request: Request):
    _check(request, "GET")
    p = _path(bucket, key)
    if not p.is_file():
        raise HTTPException(404, "NoSuchKey")
    headers = {"Cache-Control": "private, no-store"}
    cd = request.query_params.get("response-content-disposition")
    if cd:
        headers["Content-Disposition"] = cd
    return FileResponse(p, media_type=TYPES.get(p.suffix.lower(), "application/octet-stream"), headers=headers)


@router.delete("/{bucket}/{key:path}")
async def delete_object(bucket: str, key: str, request: Request):
    _check(request, "DELETE")
    p = _path(bucket, key)
    p.unlink(missing_ok=True)
    return Response(status_code=204)
