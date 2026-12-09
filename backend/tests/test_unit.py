"""Юнит-тесты без сервера: шифрование, отпечатки, разбор партий, подписи вебхуков и ссылок."""
import base64
import hashlib
import hmac
import os
from datetime import UTC, datetime, timedelta

os.environ.setdefault("DATA_DIR", "/tmp/keyvault-unit")

from cryptography.fernet import Fernet  # noqa: E402

from app import storage, vault  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.integrations import market, woo  # noqa: E402
from app.stock import parse_keys  # noqa: E402


def test_encrypt_roundtrip_and_ciphertext_differs():
    a, b = vault.encrypt("QWERTY-ZXCV"), vault.encrypt("QWERTY-ZXCV")
    assert a != b                      # случайный IV: одинаковые ключи не видны по шифротексту
    assert b"QWERTY" not in a and b"QWERTY" not in base64.urlsafe_b64decode(a)
    assert vault.decrypt(a) == "QWERTY-ZXCV"


def test_rotation_reads_old_and_writes_new(monkeypatch):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    st = get_settings()
    monkeypatch.setattr(st, "vault_keys", old)
    vault.reset_cache()
    token = vault.encrypt("SECRET-1")
    monkeypatch.setattr(st, "vault_keys", f"{new},{old}")
    vault.reset_cache()
    assert vault.decrypt(token) == "SECRET-1"
    rotated = vault.rotate(token)
    monkeypatch.setattr(st, "vault_keys", new)
    vault.reset_cache()
    assert vault.decrypt(rotated) == "SECRET-1"
    vault.reset_cache()


def test_fingerprint_normalizes_case_spaces_dashes():
    assert vault.fingerprint("abcd-efgh ijkl") == vault.fingerprint("ABCDEFGH_IJKL")
    assert vault.fingerprint("ABCD-EFGH") != vault.fingerprint("ABCD-EFGX")


def test_mask_hides_middle():
    m = vault.mask("ABCDE-FGHIJ-KLMNO")
    assert m.startswith("ABCD") and m.endswith("LMNO") and "FGHIJ" not in m


def test_parse_txt_and_csv_with_header():
    keys, bad = parse_keys("AAAA-1111\n\nBBBB-2222\n x \n")
    assert keys == ["AAAA-1111", "BBBB-2222"] and bad == 1
    keys, bad = parse_keys("STAR-1111-2222\nSTАR-3333-4444\nмусор\n")  # во второй строке кириллическая «А»
    assert keys == ["STAR-1111-2222"] and bad == 2
    keys, bad = parse_keys("key;comment\nCCCC-3333;партия 1\nDDDD-4444;партия 1\n")
    assert keys == ["CCCC-3333", "DDDD-4444"]


def test_woo_signature():
    body = b'{"id": 1}'
    secret = get_settings().woo_creds[3]
    sig = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    assert woo.verify(body, sig)
    assert not woo.verify(body + b" ", sig)
    assert not woo.verify(body, None)


def test_market_code_from_duplicated_param():
    assert market.clean_code(["", "abcdef0123456789"]) == "ABCDEF0123456789"
    assert market.clean_code(["", "short"]) is None


def test_presign_verify_and_expiry():
    st = get_settings()
    t = datetime.now(UTC)
    url = storage.presign("GET", "products/x.zip", 60, endpoint="http://s3.local", at=t)
    path, qs = url.split("http://s3.local")[1].split("?")
    q = dict(p.split("=", 1) for p in qs.split("&"))
    from urllib.parse import unquote
    q = {k: unquote(v) for k, v in q.items()}
    assert storage.verify("GET", path, q, "s3.local", st.s3_secret_key, st.s3_region, st.s3_access_key, now=t) is None
    assert storage.verify("GET", path, q, "s3.local", st.s3_secret_key, st.s3_region, st.s3_access_key,
                          now=t + timedelta(seconds=120)).startswith("AccessDenied")
    assert storage.verify("PUT", path, q, "s3.local", st.s3_secret_key, st.s3_region, st.s3_access_key, now=t)
