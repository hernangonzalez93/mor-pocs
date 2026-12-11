"""Cliente del servicio de Pricing (POC 1). El checkout nunca calcula precios: los pide."""
from __future__ import annotations

import time

import httpx

from .config import settings


class PricingError(Exception):
    def __init__(self, status: int, detail):
        super().__init__(str(detail))
        self.status = status
        self.detail = detail


_cache: dict[str, tuple[float, object]] = {}


def _request(method: str, path: str, **kw):
    try:
        r = httpx.request(method, settings.pricing_url + path, timeout=10, **kw)
    except httpx.HTTPError as exc:
        raise PricingError(503, f"Servicio de precios no disponible: {exc}") from exc
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        raise PricingError(r.status_code, detail)
    return r.json()


def quote(merchant_id: str, country: str, items: list[dict], coupon: str | None) -> dict:
    return _request("POST", "/api/quote", json={
        "merchant_id": merchant_id, "country": country, "coupon": coupon,
        "items": [{"sku": i["sku"], "quantity": i["quantity"]} for i in items],
    })


def sellable_countries() -> list[dict]:
    """Países habilitados en Pricing (cache de 30 s)."""
    hit = _cache.get("countries")
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1]  # type: ignore[return-value]
    data = _request("GET", "/api/storefront/countries")
    _cache["countries"] = (time.monotonic(), data)
    return data
