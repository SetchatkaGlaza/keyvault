"""Живые сценарии: все источники оплаты, идемпотентность, гонка за ключи, сбои партнёра, возвраты."""
import time

from .conftest import wait_status


def pay_shop(client, items, email="buyer@example.ru", card="5555 5555 5555 4477"):
    r = client.post("/api/checkout", json={"email": email, "items": items})
    assert r.status_code == 200, r.text
    d = r.json()
    pid = d["pay_url"].rsplit("/", 1)[1]
    client.post(f"/twin/yookassa/checkout/{pid}", data={"action": "pay", "card": card})
    return d


def product(client, sku):
    return next(p for p in client.get("/api/admin/products").json()["products"] if p["sku"] == sku)


def test_catalog_has_three_kinds(client):
    kinds = {p["kind"] for p in client.get("/api/catalog").json()["products"]}
    assert kinds == {"key", "api", "file"}


def test_shop_flow_reveal_and_duplicate_webhook(client):
    before = product(client, "STAR-STD")["free"]
    d = pay_shop(client, [{"sku": "STAR-STD", "qty": 2}, {"sku": "PRESETS-NL"}])
    o = wait_status(client, d["token"], {"delivered"})
    assert o["status"] == "delivered"
    keys = [x for it in o["items"] for x in it["deliveries"] if x["kind"] == "key"]
    assert len(keys) == 2 and all("•" in k["hint"] for k in keys)
    value = client.post(f"/api/o/{d['token']}/reveal/{keys[0]['id']}").json()["value"]
    assert value[:4] == keys[0]["hint"][:4]
    oid = int(d["number"].split("-")[1]) - 10000
    r = client.post(f"/api/demo/yookassa-resend/{oid}").json()
    assert r["shop_response"]["result"] == "duplicate"
    assert product(client, "STAR-STD")["free"] == before - 2
    detail = client.get(f"/api/admin/orders/{oid}").json()
    assert any(a["action"] == "revealed" for a in detail["audit"])


def test_file_download_signed_and_private(client):
    d = pay_shop(client, [{"sku": "FINMODEL"}])
    o = wait_status(client, d["token"], {"delivered"})
    did = o["items"][0]["deliveries"][0]["id"]
    r = client.get(f"/api/o/{d['token']}/download/{did}", follow_redirects=False)
    assert r.status_code == 302 and "X-Amz-Signature" in r.headers["location"]
    f = client.get(r.headers["location"])
    assert f.status_code == 200 and f.content[:2] == b"PK"
    assert client.get(r.headers["location"].split("?")[0]).status_code == 403


def test_declined_card_no_delivery(client):
    d = pay_shop(client, [{"sku": "STAR-STD"}], card="4111 1111 1111 0002")
    time.sleep(1)
    assert client.get(f"/api/o/{d['token']}").json()["status"] == "created"


def test_amount_and_email_validation(client):
    assert client.post("/api/checkout", json={"email": "bad", "items": [{"sku": "STAR-STD"}]}).status_code == 422
    r = client.post("/api/checkout", json={"email": "a@b.ru", "items": [{"sku": "CLOUD-1TB"}]})
    assert r.status_code == 422  # нужен e-mail аккаунта


def test_woo_signed_webhook_duplicate_and_tampered(client):
    w = client.post("/twin/woo/_emu/order", json={"sku": "SHIELD-1Y", "qty": 2}).json()
    assert w["webhook"]["status"] == 200 and "processed" in w["webhook"]["response"]
    again = client.post(f"/twin/woo/_emu/redeliver/{w['order']}").json()
    assert "duplicate" in again["response"]
    bad = client.post("/twin/woo/_emu/order", json={"sku": "STAR-STD", "tamper": True}).json()
    assert bad["webhook"]["status"] == 401
    for _ in range(30):
        st = client.get(f"/twin/woo/wp-json/wc/v3/orders/{w['order']}",
                        auth=("ck_twin_8f3a2b1c9d0e", "cs_twin_5e6f7a8b9c0d")).json()
        if st["status"] == "completed":
            break
        time.sleep(0.3)
    assert st["status"] == "completed"
    assert any("/o/" in n["note"] for n in st["_notes"])


def test_market_unique_code_once(client):
    m = client.post("/twin/market/_emu/buy", json={"id_goods": 3810022, "email": "d@example.ru"}).json()
    path = m["redirect"].split("127.0.0.1", 1)[1].split("/", 1)[1]
    r1 = client.get("/" + path, follow_redirects=False)
    r2 = client.get("/" + path, follow_redirects=False)
    assert r1.status_code == 303 and r1.headers["location"] == r2.headers["location"]
    token = r1.headers["location"].split("/o/")[1]
    assert wait_status(client, token, {"delivered"})["status"] == "delivered"
    assert client.get("/api/hooks/market?uniquecode=ABCDEF0123456789").status_code == 400


def test_partner_flaky_retries_then_delivers(client):
    client.post("/api/demo/partner-mode", json={"mode": "flaky"})
    try:
        d = pay_shop(client, [{"sku": "VPN-30"}])
        assert wait_status(client, d["token"], {"delivered"}, timeout=20)["status"] == "delivered"
    finally:
        client.post("/api/demo/partner-mode", json={"mode": "ok"})


def test_partner_down_goes_manual_then_retry(client):
    client.post("/api/demo/partner-mode", json={"mode": "down"})
    d = pay_shop(client, [{"sku": "CLOUD-1TB", "account": "me@cloud.example"}])
    o = wait_status(client, d["token"], {"manual"}, timeout=25)
    assert o["status"] == "manual"
    client.post("/api/demo/partner-mode", json={"mode": "ok"})
    oid = int(d["number"].split("-")[1]) - 10000
    assert client.post(f"/api/admin/orders/{oid}/retry-partner").json()["retried"] == 1
    assert wait_status(client, d["token"], {"delivered"}, timeout=20)["status"] == "delivered"


def test_waiting_then_batch_upload_delivers_fifo(client):
    p = product(client, "OFFICE-PRO")
    assert p["free"] == 0
    a = pay_shop(client, [{"sku": "OFFICE-PRO"}], email="first@example.ru")
    b = pay_shop(client, [{"sku": "OFFICE-PRO"}], email="second@example.ru")
    assert wait_status(client, a["token"], {"waiting"})["status"] == "waiting"
    assert wait_status(client, b["token"], {"waiting"})["status"] == "waiting"
    # в демо-данных уже есть заказ, ждущий этот товар с прошлого дня: он в очереди первым
    r = client.post(f"/api/admin/products/{p['id']}/keys",
                    data={"text": "OFFIC-AAAAA-11111\nOFFIC-BBBBB-22222\noffic aaaaa 11111"}).json()
    assert r["added"] == 2 and r["duplicates"] == 1 and r["delivered_waiting"] == 2
    assert client.get(f"/api/o/{a['token']}").json()["status"] == "delivered"   # первым оплатил — первым получил
    assert client.get(f"/api/o/{b['token']}").json()["status"] == "waiting"


def test_refund_returns_unrevealed_key_to_stock(client):
    before = product(client, "SHIELD-1Y")["free"]
    d = pay_shop(client, [{"sku": "SHIELD-1Y"}])
    wait_status(client, d["token"], {"delivered"})
    oid = int(d["number"].split("-")[1]) - 10000
    r = client.post(f"/api/admin/orders/{oid}/refund", json={"reason": "тест"}).json()
    assert r["returned_to_stock"] == 1 and "ЮKassa" in r["money"]
    assert product(client, "SHIELD-1Y")["free"] == before
    assert client.post(f"/api/admin/orders/{oid}/refund", json={}).status_code == 409


def test_stress_no_double_issue(client):
    r = client.post("/api/demo/stress", json={"orders": 50, "keys": 10, "duplicates": 10}).json()
    assert r["errors"] == []
    assert r["issued"] == 10 and r["unique_keys"] == 10 and r["double_issued"] == 0
    assert r["delivered"] == 10 and r["waiting"] == 40 and r["paid_calls_duplicate"] == 10


def test_telegram_stars_flow_and_precheckout_stock(client):
    tw = "/twin/tg/_emu"
    uid = 5000002

    def msgs():
        return client.get(f"{tw}/state", params={"user_id": uid}).json()["chats"][0]["messages"]

    def buy(sku_title):
        client.post(f"{tw}/send", json={"user_id": uid, "text": "/start"})
        time.sleep(1)
        m = msgs()[-1]
        cb = next(b[0]["callback_data"] for b in m["reply_markup"]["inline_keyboard"] if b[0]["text"].startswith(sku_title))
        client.post(f"{tw}/callback", json={"user_id": uid, "chat_id": uid, "message_id": m["message_id"], "data": cb})
        time.sleep(1)
        m = msgs()[-1]
        client.post(f"{tw}/callback", json={"user_id": uid, "chat_id": uid, "message_id": m["message_id"],
                                            "data": m["reply_markup"]["inline_keyboard"][0][0]["callback_data"]})
        time.sleep(1)
        return msgs()[-1]["invoice"]["slug"]

    slug = buy("VPN")
    assert client.post(f"{tw}/pay", json={"user_id": uid, "slug": slug}).json()["status"] == "paid"
    for _ in range(30):
        last = msgs()[-1]
        if "готов" in last.get("text", ""):
            break
        time.sleep(0.3)
    assert "готов" in last["text"]
    # нет ключей на складе → pre_checkout отказывает, звёзды не списываются
    p = product(client, "STAR-DLX")
    keys = client.get(f"/api/admin/products/{p['id']}/keys", params={"status": "free"}).json()["keys"]
    for k in keys:
        client.post(f"/api/admin/keys/{k['id']}/burn")
    slug = buy("Звёздный рубеж: Deluxe")
    r = client.post(f"{tw}/pay", json={"user_id": uid, "slug": slug}).json()
    assert r["status"] == "failed" and "закончился" in r["error"]


def test_admin_creates_product_and_sells_it(client):
    base = {"sku": "game-x1", "title": "Новая игра", "kind": "key", "price": 990, "stars": 0}
    r = client.post("/api/admin/products", json=base)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["sku"] == "GAME-X1" and p["active"] is False and p["cover"] == "star"
    assert client.post("/api/admin/products", json=base).status_code == 409                      # артикул занят
    assert client.post("/api/admin/products", json=base | {"sku": "плохой"}).status_code == 422
    assert client.post("/api/admin/products", json=base | {"sku": "SUB-X", "kind": "api"}).status_code == 422  # нет плана
    taken = product(client, "STAR-DLX")["market_id"]
    assert client.patch(f"/api/admin/products/{p['id']}", json={"market_id": taken}).status_code == 409
    assert "GAME-X1" not in {x["sku"] for x in client.get("/api/catalog").json()["products"]}  # скрыт до ключей
    r = client.post(f"/api/admin/products/{p['id']}/keys", data={"text": "GX1-AAAA-0001\nGX1-AAAA-0002"})
    assert r.json()["added"] == 2
    assert client.patch(f"/api/admin/products/{p['id']}", json={"active": True}).status_code == 200
    assert "GAME-X1" in {x["sku"] for x in client.get("/api/catalog").json()["products"]}
    d = pay_shop(client, [{"sku": "GAME-X1"}])
    assert wait_status(client, d["token"], {"delivered"})["status"] == "delivered"
    assert product(client, "GAME-X1")["free"] == 1


def test_cover_upload_validated_and_served(client):
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    pid = product(client, "FINMODEL")["id"]
    bad = client.post(f"/api/admin/products/{pid}/cover", files={"file": ("x.png", b"<svg onload=alert(1)>", "image/png")})
    assert bad.status_code == 422                                                   # не картинка — отказ
    r = client.post(f"/api/admin/products/{pid}/cover", files={"file": ("my.png", png, "image/png")})
    assert r.status_code == 200, r.text
    url = r.json()["cover"]
    assert url.startswith("/api/media/covers/") and url.endswith(".png")
    assert product(client, "FINMODEL")["cover"] == url                              # витрина видит новую обложку
    got = client.get(url)
    assert got.status_code == 200 and got.content == png
    assert client.get("/api/media/covers/..%2Fapp.db").status_code == 404
    assert client.patch(f"/api/admin/products/{pid}", json={"cover": "../evil"}).status_code == 422
    assert client.patch(f"/api/admin/products/{pid}", json={"cover": "finmodel"}).status_code == 200
    assert client.get(url).status_code == 200    # прежний файл удаляется только при загрузке новой своей обложки
