"""Письма покупателю. Без SMTP письмо попадает в демо-ящик (таблица mail), с SMTP — уходит и тоже журналируется.

Сам ключ в письмо не кладём: в письме ссылка на страницу заказа, где ключ открывается кнопкой
«Показать» (показ журналируется). Так почтовый ящик, пересланное письмо или превью в уведомлениях
не раскрывают ключ, а при возврате видно, смотрел ли покупатель ключ.
"""
from __future__ import annotations

import html
from email.message import EmailMessage

from .config import get_settings
from .db import Mail, Order
from .orders import order_url

SUBJECTS = {
    "delivered": "Заказ {n}: ваш товар готов",
    "waiting": "Заказ {n} оплачен — товар пришлём в ближайшее время",
    "refunded": "Заказ {n}: деньги возвращены",
    "replaced": "Заказ {n}: ключ заменён",
}

LEADS = {
    "delivered": "Оплата прошла, товар уже ждёт вас на странице заказа. Ключи открываются кнопкой «Показать».",
    "waiting": "Оплата прошла, но этот товар закончился на складе прямо сейчас. Мы уже пополняем склад — "
               "как только ключ появится, он автоматически придёт сюда же, на почту и в Telegram.",
    "refunded": "Мы вернули деньги за заказ. Срок зачисления зависит от банка, обычно 1–5 рабочих дней.",
    "replaced": "Мы заменили ключ по вашему обращению. Новый ключ — на странице заказа, старый больше не действует.",
}


def _n(v: int) -> str:
    """1290 → «1 290» (неразрывный пробел, как принято в рублях)."""
    return f"{v:,}".replace(",", "\u00a0")


def render(o: Order, template: str) -> tuple[str, str, str]:
    st = get_settings()
    subject = SUBJECTS[template].format(n=o.number)
    url = order_url(o)
    rows = "".join(
        f"<tr><td style='padding:10px 0;border-top:1px solid #eceef3'>{html.escape(it.product.title)}"
        f"{' × ' + str(it.qty) if it.qty > 1 else ''}<div style='color:#7a8094;font-size:12px'>"
        f"{ {'key': 'ключ активации', 'api': 'подписка', 'file': 'файл для скачивания'}[it.product.kind] }</div></td>"
        f"<td style='padding:10px 0;border-top:1px solid #eceef3;text-align:right;white-space:nowrap'>"
        f"{_n(it.price * it.qty)} {'⭐' if o.currency == 'XTR' else '₽'}</td></tr>"
        for it in o.items)
    button = "" if template == "refunded" else (
        f"<p style='margin:22px 0'><a href='{url}' style='background:#1d4ed8;color:#fff;text-decoration:none;"
        "padding:13px 22px;border-radius:10px;font-weight:700;display:inline-block'>Открыть заказ</a></p>"
        f"<p style='color:#7a8094;font-size:12px'>Ссылка личная, не пересылайте её. Действует {st.order_link_days} дней.</p>")
    body = f"""<div style="font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:520px;margin:auto;padding:24px;color:#151826">
<div style="font-weight:800;font-size:20px;margin-bottom:18px"><img src="{st.public_url.rstrip('/')}/brand/logo-64.png" width="28" height="28" alt="" style="vertical-align:-6px;border-radius:7px;margin-right:6px">{html.escape(st.shop_name)}</div>
<h2 style="font-size:20px;margin:0 0 10px">{html.escape(subject)}</h2>
<p style="line-height:1.5">{LEADS[template]}</p>
<table style="width:100%;border-collapse:collapse;font-size:14px">{rows}
<tr><td style="padding:10px 0;border-top:2px solid #151826"><b>Итого</b></td><td style="padding:10px 0;border-top:2px solid #151826;text-align:right">
<b>{_n(o.amount)} {'⭐' if o.currency == 'XTR' else '₽'}</b></td></tr></table>{button}
<p style="color:#7a8094;font-size:12px;margin-top:26px">Если ключ не активируется — ответьте на это письмо, заменим.</p></div>"""
    text = f"{subject}\n\n{LEADS[template]}\n\n" + ("" if template == "refunded" else f"Заказ: {url}\n")
    return subject, body, text


async def send_order(s, o: Order, template: str) -> Mail:
    subject, body, text = render(o, template)
    return await send(s, o.email, subject, body, text, order_id=o.id)


async def send(s, to: str, subject: str, body: str, text: str = "", order_id: int | None = None) -> Mail:
    st = get_settings()
    rec = Mail(to=to, subject=subject[:200], html=body, text=text, order_id=order_id, status="demo")
    if not st.smtp_is_twin:
        import aiosmtplib

        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = st.smtp_from, to, subject
        msg.set_content(text or "Откройте письмо в программе с поддержкой HTML.")
        msg.add_alternative(body, subtype="html")
        # ошибка SMTP пробрасывается: задание outbox повторит отправку
        await aiosmtplib.send(msg, hostname=st.smtp_host, port=st.smtp_port, username=st.smtp_user or None,
                              password=st.smtp_password or None, use_tls=st.smtp_tls and st.smtp_port == 465,
                              start_tls=st.smtp_tls and st.smtp_port == 587, timeout=20)
        rec.status = "sent"
    s.add(rec)
    return rec
