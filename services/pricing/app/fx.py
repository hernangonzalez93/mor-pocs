"""Tipos de cambio: proveedores intercambiables + conversión vía USD como pivote."""
from __future__ import annotations

import logging
from decimal import Decimal
from typing import Callable, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import current_actor
from .db import utcnow
from .models import FxRate

log = logging.getLogger("pricing.fx")

# Valores de demostración (unidades por 1 USD). No usar en producción.
STATIC_RATES = {
    "USD": "1", "CLP": "940", "MXN": "18.20", "BRL": "5.40", "COP": "4000",
    "PEN": "3.75", "EUR": "0.92", "GBP": "0.79",
}


class FxProvider(Protocol):
    key: str

    def fetch(self) -> dict[str, Decimal]: ...


class StaticFxProvider:
    key = "static"

    def fetch(self) -> dict[str, Decimal]:
        return {k: Decimal(v) for k, v in STATIC_RATES.items()}


class OpenErApiProvider:
    """Tasas reales públicas (https://open.er-api.com), sin API key."""
    key = "open_er_api"

    def fetch(self) -> dict[str, Decimal]:
        r = httpx.get("https://open.er-api.com/v6/latest/USD", timeout=10)
        r.raise_for_status()
        return {k: Decimal(str(v)) for k, v in r.json()["rates"].items()}


PROVIDERS: dict[str, FxProvider] = {p.key: p for p in (StaticFxProvider(), OpenErApiProvider())}


def refresh_rates(db: Session, provider_key: str) -> dict:
    """Actualiza las monedas existentes que no estén bloqueadas (manuales)."""
    provider = PROVIDERS[provider_key]
    fetched = provider.fetch()
    token = current_actor.set(f"system:fx({provider_key})")
    updated = []
    try:
        for row in db.scalars(select(FxRate)):
            if row.locked or row.currency not in fetched:
                continue
            new = fetched[row.currency]
            if row.per_usd != new or row.source != provider_key:
                row.per_usd = new
                row.source = provider_key
                row.updated_at = utcnow()
                updated.append(row.currency)
        db.commit()
    finally:
        current_actor.reset(token)
    return {"provider": provider_key, "updated": updated}


class MissingRate(LookupError):
    pass


def converter(db: Session) -> Callable[[Decimal, str, str], Decimal]:
    rates = {r.currency: r.per_usd for r in db.scalars(select(FxRate))}

    def convert(amount: Decimal, src: str, dst: str) -> Decimal:
        if src == dst:
            return amount
        try:
            return amount / rates[src] * rates[dst]
        except KeyError as exc:
            raise MissingRate(f"No hay tipo de cambio para {exc.args[0]}") from exc

    return convert
