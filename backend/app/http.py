"""Общий HTTP-клиент для внешних API (и двойников — они отвечают по тем же адресам)."""
import httpx


def client(timeout: float = 20, **kw) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "KeyVault/1.0"}, **kw)


class ApiError(Exception):
    """Ошибка внешнего API. retry=True — временная (сеть, 5xx, 429), стоит повторить."""

    def __init__(self, text: str, retry: bool = True, status: int = 0):
        super().__init__(text)
        self.retry, self.status = retry, status


def raise_for(r: httpx.Response, service: str) -> None:
    if r.status_code < 400:
        return
    try:
        j = r.json()
        desc = j.get("description") or j.get("message") or j.get("error") or j.get("retdesc") or r.text
    except ValueError:
        desc = r.text
    raise ApiError(f"{service}: HTTP {r.status_code} · {str(desc)[:200]}",
                   retry=r.status_code >= 500 or r.status_code == 429, status=r.status_code)
