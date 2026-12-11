"""Adaptadores de catálogo: cómo leer el catálogo desde la web de cada merchant.

Cada merchant publica su catálogo de forma distinta. Un adaptador traduce ese formato
a una lista de CatalogItem. Para soportar un merchant nuevo (Shopify, WooCommerce,
VTEX, CSV por SFTP, scraping con selectores CSS...) se escribe una clase nueva y se
registra con @register; el resto del sistema no cambia.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

import httpx


@dataclass(frozen=True)
class CatalogItem:
    sku: str
    name: str
    price: Decimal
    currency: str
    description: str = ""
    category: str | None = None
    image_url: str | None = None
    available: bool = True


class CatalogAdapter(Protocol):
    key: str
    label: str

    def fetch(self, url: str) -> list[CatalogItem]: ...


ADAPTERS: dict[str, CatalogAdapter] = {}


def register(cls: type) -> type:
    ADAPTERS[cls.key] = cls()
    return cls


def get_adapter(key: str) -> CatalogAdapter:
    if key not in ADAPTERS:
        raise ValueError(f"Adaptador de catálogo desconocido: {key}")
    return ADAPTERS[key]


def _get(url: str) -> httpx.Response:
    r = httpx.get(url, timeout=10, follow_redirects=True, headers={"User-Agent": "MoR-CatalogSync/0.1"})
    r.raise_for_status()
    return r


@register
class JsonFeedAdapter:
    key = "json_feed"
    label = "Feed JSON ({products: [...]})"

    def fetch(self, url: str) -> list[CatalogItem]:
        data = _get(url).json()
        rows = data.get("products", []) if isinstance(data, dict) else data
        return [
            CatalogItem(
                sku=str(p["sku"]), name=p["name"], price=Decimal(str(p["price"])),
                currency=p.get("currency", "USD"), description=p.get("description", ""),
                category=p.get("category"), image_url=p.get("image_url"),
                available=bool(p.get("available", True)),
            )
            for p in rows
        ]


@register
class JsonLdHtmlAdapter:
    """Lee la página HTML del merchant y extrae los productos schema.org (JSON-LD).

    Es el formato que usan la mayoría de e-commerce para SEO, por lo que permite
    leer catálogos sin que el merchant tenga que desarrollar nada.
    """
    key = "jsonld_html"
    label = "Página HTML con JSON-LD schema.org/Product"
    _SCRIPT = re.compile(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)

    def fetch(self, url: str) -> list[CatalogItem]:
        html = _get(url).text
        products: list[dict] = []
        for block in self._SCRIPT.findall(html):
            try:
                self._collect(json.loads(block), products)
            except json.JSONDecodeError:
                continue
        items = []
        for p in products:
            offer = p.get("offers") or {}
            if isinstance(offer, list):
                offer = offer[0] if offer else {}
            if "price" not in offer or not p.get("sku"):
                continue
            image = p.get("image")
            items.append(CatalogItem(
                sku=str(p["sku"]), name=p.get("name", p["sku"]), price=Decimal(str(offer["price"])),
                currency=offer.get("priceCurrency", "USD"), description=p.get("description", ""),
                category=p.get("category"), image_url=image[0] if isinstance(image, list) else image,
                available="OutOfStock" not in str(offer.get("availability", "InStock")),
            ))
        return items

    def _collect(self, node: Any, out: list[dict]) -> None:
        if isinstance(node, list):
            for n in node:
                self._collect(n, out)
        elif isinstance(node, dict):
            types = node.get("@type")
            types = types if isinstance(types, list) else [types]
            if "Product" in types:
                out.append(node)
                return
            for value in node.values():
                if isinstance(value, (dict, list)):
                    self._collect(value, out)
