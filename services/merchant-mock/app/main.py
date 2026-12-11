"""Merchant simulado ("Andes Outdoor").

Representa la web propia del merchant. Expone su catálogo de dos formas:
  - GET /           página HTML con datos estructurados JSON-LD (schema.org/Product)
  - GET /feed.json  feed JSON
Incluye un panel para cambiar precios (y así probar el tracking del POC de Pricing)
y un receptor de webhooks donde llegan las órdenes pagadas en el checkout del MoR.
Todo el estado vive en memoria: reiniciar el contenedor vuelve a los valores iniciales.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import random
import threading
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:7001").rstrip("/")
PRICING_WEBHOOK_URL = os.getenv("PRICING_WEBHOOK_URL", "")
PRICING_WEBHOOK_SECRET = os.getenv("PRICING_WEBHOOK_SECRET", "")
ORDERS_WEBHOOK_SECRET = os.getenv("ORDERS_WEBHOOK_SECRET", "")

MERCHANT = {"id": "andes-outdoor", "name": "Andes Outdoor", "currency": "USD"}

CATEGORY_STYLE = {
    "apparel": ("#2563eb", "🧥"),
    "footwear": ("#9333ea", "🥾"),
    "accessories": ("#0d9488", "🎒"),
    "electronics": ("#ea580c", "⌚"),
    "equipment": ("#16a34a", "⛺"),
}

_INITIAL = [
    ("AO-JKT-001", "Chaqueta impermeable Cumbre", "Chaqueta 3 capas, costuras selladas.", "apparel", "129.00"),
    ("AO-BTS-002", "Botas de trekking Glaciar", "Botas impermeables con suela de alto agarre.", "footwear", "159.00"),
    ("AO-BPK-003", "Mochila Volcán 35L", "Mochila ligera con espaldar ventilado.", "accessories", "89.00"),
    ("AO-GPS-004", "Reloj GPS Sendero", "Reloj outdoor con GPS y 14 días de batería.", "electronics", "249.00"),
    ("AO-TNT-005", "Carpa Altiplano 2P", "Carpa de doble pared para 2 personas.", "equipment", "219.00"),
    ("AO-LMP-006", "Linterna frontal Lumen 400", "400 lúmenes, recargable por USB-C.", "electronics", "39.00"),
    ("AO-FLC-007", "Polar térmico Andes", "Polar de 300 g/m² con cierre completo.", "apparel", "69.00"),
    ("AO-BTL-008", "Botella térmica 1L", "Acero inoxidable, 24 h frío / 12 h calor.", "accessories", "29.00"),
]

LOCK = threading.Lock()
PRODUCTS: dict[str, dict] = {}
ORDERS: list[dict] = []
SETTINGS = {"notify_on_change": False}
EVENTS: list[dict] = []  # bitácora local del merchant (cambios de precio, notificaciones)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _reset() -> None:
    PRODUCTS.clear()
    for sku, name, desc, cat, price in _INITIAL:
        PRODUCTS[sku] = {
            "sku": sku, "name": name, "description": desc, "category": cat,
            "price": price, "currency": MERCHANT["currency"], "available": True,
            "image_url": f"{PUBLIC_URL}/img/{sku}.svg", "updated_at": _now(),
        }


_reset()

app = FastAPI(title="Merchant simulado - Andes Outdoor")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _log(kind: str, detail: dict) -> None:
    EVENTS.insert(0, {"at": _now(), "kind": kind, **detail})
    del EVENTS[100:]


def _notify_pricing(skus: list[str]) -> None:
    """Push opcional: avisa al MoR que el catálogo cambió (además del polling)."""
    if not (SETTINGS["notify_on_change"] and PRICING_WEBHOOK_URL):
        return

    def _send() -> None:
        try:
            r = httpx.post(
                PRICING_WEBHOOK_URL,
                json={"event": "catalog.updated", "skus": skus, "at": _now()},
                headers={"X-Webhook-Secret": PRICING_WEBHOOK_SECRET},
                timeout=5,
            )
            _log("webhook_sent", {"status": r.status_code, "skus": skus})
        except httpx.HTTPError as exc:
            _log("webhook_failed", {"error": str(exc), "skus": skus})

    threading.Thread(target=_send, daemon=True).start()


# ---------------------------------------------------------------- catálogo público

@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/feed.json")
def feed() -> dict:
    with LOCK:
        return {"merchant": MERCHANT, "generated_at": _now(), "products": list(PRODUCTS.values())}


@app.get("/img/{sku}.svg")
def image(sku: str) -> Response:
    p = PRODUCTS.get(sku)
    color, emoji = CATEGORY_STYLE.get(p["category"] if p else "", ("#64748b", "📦"))
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300" viewBox="0 0 400 300">'
        f'<rect width="400" height="300" fill="{color}" opacity="0.15"/>'
        f'<text x="200" y="185" font-size="120" text-anchor="middle">{emoji}</text></svg>'
    )
    return Response(svg, media_type="image/svg+xml")


def _jsonld() -> str:
    items = []
    for i, p in enumerate(PRODUCTS.values(), start=1):
        items.append({
            "@type": "ListItem", "position": i,
            "item": {
                "@type": "Product", "sku": p["sku"], "name": p["name"],
                "description": p["description"], "image": p["image_url"], "category": p["category"],
                "offers": {
                    "@type": "Offer", "price": p["price"], "priceCurrency": p["currency"],
                    "availability": "https://schema.org/InStock" if p["available"] else "https://schema.org/OutOfStock",
                },
            },
        })
    data = {"@context": "https://schema.org", "@type": "ItemList", "name": f"Catálogo {MERCHANT['name']}", "itemListElement": items}
    return json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/")


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    with LOCK:
        cards = "".join(
            f'<article class="card{"" if p["available"] else " off"}"><img src="{html.escape(p["image_url"])}" alt="">'
            f'<h3>{html.escape(p["name"])}</h3><p class="muted">{html.escape(p["description"])}</p>'
            f'<p class="price">US$ {html.escape(p["price"])}</p>'
            f'<p class="muted">SKU {html.escape(p["sku"])}{"" if p["available"] else " · sin stock"}</p></article>'
            for p in PRODUCTS.values()
        )
        jsonld = _jsonld()
    return PAGE.replace("{{CARDS}}", cards).replace("{{JSONLD}}", jsonld)


# ---------------------------------------------------------------- panel del merchant

class ProductPatch(BaseModel):
    price: Decimal | None = Field(default=None, gt=0)
    name: str | None = None
    available: bool | None = None


class ProductNew(BaseModel):
    sku: str
    name: str
    description: str = ""
    category: str = "accessories"
    price: Decimal = Field(gt=0)


class SettingsIn(BaseModel):
    notify_on_change: bool


def _fmt(d: Decimal) -> str:
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@app.get("/api/products")
def list_products() -> list[dict]:
    return list(PRODUCTS.values())


@app.patch("/api/products/{sku}")
def patch_product(sku: str, body: ProductPatch) -> dict:
    with LOCK:
        p = PRODUCTS.get(sku)
        if not p:
            raise HTTPException(404, "SKU no existe")
        changes = {}
        if body.price is not None and _fmt(body.price) != p["price"]:
            changes["price"] = [p["price"], _fmt(body.price)]
            p["price"] = _fmt(body.price)
        if body.name is not None and body.name != p["name"]:
            changes["name"] = [p["name"], body.name]
            p["name"] = body.name
        if body.available is not None and body.available != p["available"]:
            changes["available"] = [p["available"], body.available]
            p["available"] = body.available
        if changes:
            p["updated_at"] = _now()
            _log("product_changed", {"sku": sku, "changes": changes})
    if changes:
        _notify_pricing([sku])
    return p


@app.post("/api/products", status_code=201)
def add_product(body: ProductNew) -> dict:
    with LOCK:
        if body.sku in PRODUCTS:
            raise HTTPException(409, "SKU ya existe")
        p = {
            "sku": body.sku, "name": body.name, "description": body.description, "category": body.category,
            "price": _fmt(body.price), "currency": MERCHANT["currency"], "available": True,
            "image_url": f"{PUBLIC_URL}/img/{body.sku}.svg", "updated_at": _now(),
        }
        PRODUCTS[body.sku] = p
        _log("product_added", {"sku": body.sku})
    _notify_pricing([body.sku])
    return p


@app.post("/api/randomize")
def randomize() -> dict:
    """Cambia entre 1 y 3 precios al azar (+/- 5% a 20%) para simular actividad del merchant."""
    with LOCK:
        skus = random.sample(list(PRODUCTS), k=random.randint(1, 3))
        changed = []
        for sku in skus:
            p = PRODUCTS[sku]
            old = Decimal(p["price"])
            factor = Decimal(1) + Decimal(random.choice([-1, 1]) * random.randint(5, 20)) / 100
            p["price"] = _fmt(old * factor)
            p["updated_at"] = _now()
            changed.append({"sku": sku, "old": str(old), "new": p["price"]})
            _log("product_changed", {"sku": sku, "changes": {"price": [str(old), p["price"]]}})
    _notify_pricing([c["sku"] for c in changed])
    return {"changed": changed}


@app.post("/api/reset")
def reset() -> dict:
    with LOCK:
        _reset()
        _log("catalog_reset", {})
    _notify_pricing(list(PRODUCTS))
    return {"ok": True}


@app.get("/api/settings")
def get_settings() -> dict:
    return SETTINGS


@app.put("/api/settings")
def put_settings(body: SettingsIn) -> dict:
    SETTINGS["notify_on_change"] = body.notify_on_change
    return SETTINGS


@app.get("/api/events")
def events() -> list[dict]:
    return EVENTS


# ---------------------------------------------------------------- órdenes desde el MoR

@app.post("/webhooks/mor")
async def mor_webhook(request: Request) -> dict:
    raw = await request.body()
    expected = "sha256=" + hmac.new(ORDERS_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    signature = request.headers.get("X-MoR-Signature", "")
    if ORDERS_WEBHOOK_SECRET and not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Firma inválida")
    event = json.loads(raw)
    ORDERS.insert(0, {"received_at": _now(), **event})
    del ORDERS[200:]
    return {"received": True}


@app.get("/api/orders")
def orders() -> list[dict]:
    return ORDERS


PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Andes Outdoor · tienda del merchant</title>
<script type="application/ld+json">{{JSONLD}}</script>
<style>
 body{font-family:system-ui,sans-serif;margin:0;background:#f8fafc;color:#0f172a}
 header{background:#14532d;color:#fff;padding:16px 24px;display:flex;justify-content:space-between;align-items:center}
 main{max-width:1200px;margin:auto;padding:24px}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:16px}
 .card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:12px}.card.off{opacity:.5}
 .card img{width:100%;border-radius:8px}.card h3{margin:8px 0 4px;font-size:16px}
 .price{font-weight:700;font-size:18px;margin:6px 0}.muted{color:#64748b;font-size:13px;margin:2px 0}
 section.panel{background:#fff;border:2px dashed #f59e0b;border-radius:12px;padding:16px;margin-top:32px}
 table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:6px;border-bottom:1px solid #e2e8f0;text-align:left}
 input[type=number]{width:90px}button{cursor:pointer;padding:6px 10px;border-radius:6px;border:1px solid #cbd5e1;background:#fff}
 button.primary{background:#14532d;color:#fff;border-color:#14532d}.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
 pre{background:#0f172a;color:#e2e8f0;padding:8px;border-radius:8px;font-size:12px;max-height:240px;overflow:auto}
</style></head><body>
<header><strong>🏔️ Andes Outdoor</strong><span>Web propia del merchant (simulada)</span></header>
<main>
 <p class="muted">Esta página publica su catálogo con datos estructurados <code>schema.org/Product</code> (JSON-LD) y en <a href="/feed.json">/feed.json</a>. El MoR la lee automáticamente.</p>
 <div class="grid">{{CARDS}}</div>

 <section class="panel">
  <h2>🛠️ Panel del merchant (simulación)</h2>
  <p class="muted">Cambia precios aquí para comprobar que el MoR detecta el cambio (por polling o por webhook).</p>
  <div class="row">
   <label><input type="checkbox" id="notify"> Avisar al MoR por webhook en cada cambio (push)</label>
   <button onclick="randomize()">🎲 Cambiar precios al azar</button>
   <button onclick="resetAll()">↺ Restaurar catálogo</button>
  </div>
  <table id="tbl"><thead><tr><th>SKU</th><th>Producto</th><th>Precio USD</th><th>Disponible</th><th></th></tr></thead><tbody></tbody></table>
  <h3>Bitácora local</h3><pre id="events">-</pre>
  <h3>Órdenes recibidas desde el checkout del MoR (webhook)</h3><pre id="orders">Sin órdenes todavía</pre>
 </section>
</main>
<script>
async function api(path, opts={}) {
  const r = await fetch(path, {headers:{'Content-Type':'application/json'}, ...opts});
  if (!r.ok) throw new Error(await r.text()); return r.json();
}
async function load() {
  const [products, settings] = await Promise.all([api('/api/products'), api('/api/settings')]);
  document.getElementById('notify').checked = settings.notify_on_change;
  document.querySelector('#tbl tbody').innerHTML = products.map(p => `
    <tr><td>${p.sku}</td><td>${p.name}</td>
    <td><input type="number" step="0.01" min="0.01" value="${p.price}" id="price-${p.sku}"></td>
    <td><input type="checkbox" ${p.available?'checked':''} id="av-${p.sku}"></td>
    <td><button class="primary" onclick="save('${p.sku}')">Guardar</button></td></tr>`).join('');
}
async function save(sku) {
  await api('/api/products/'+sku, {method:'PATCH', body: JSON.stringify({
    price: document.getElementById('price-'+sku).value, available: document.getElementById('av-'+sku).checked})});
  location.reload();
}
async function randomize(){ await api('/api/randomize',{method:'POST'}); location.reload(); }
async function resetAll(){ await api('/api/reset',{method:'POST'}); location.reload(); }
document.getElementById('notify').onchange = e => api('/api/settings',{method:'PUT', body: JSON.stringify({notify_on_change: e.target.checked})});
async function poll() {
  const [ev, orders] = await Promise.all([api('/api/events'), api('/api/orders')]);
  document.getElementById('events').textContent = ev.length ? ev.map(e => JSON.stringify(e)).join('\\n') : '-';
  document.getElementById('orders').textContent = orders.length ? JSON.stringify(orders, null, 2) : 'Sin órdenes todavía';
}
load(); poll(); setInterval(poll, 4000);
</script></body></html>"""
