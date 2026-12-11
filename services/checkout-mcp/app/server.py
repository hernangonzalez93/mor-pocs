"""Integración MCP del checkout: un agente de IA (Claude, etc.) puede buscar productos,
cotizar en la moneda del comprador y generar un link de pago.

Es un adaptador delgado sobre la API REST: no tiene lógica de negocio propia.
Transporte: streamable HTTP en http://localhost:7005/mcp
"""
from __future__ import annotations

import os

from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import FileResponse, Response

CHECKOUT_URL = os.getenv("CHECKOUT_URL", "http://localhost:7003").rstrip("/")
PRICING_URL = os.getenv("PRICING_URL", "http://localhost:7002").rstrip("/")
SECRET_KEY = os.getenv("CHECKOUT_SECRET_KEY", "sk_test_andes")
MERCHANT_ID = os.getenv("MERCHANT_ID", "andes-outdoor")

mcp = FastMCP(
    "mor-checkout",
    instructions=(
        "Herramientas del Merchant of Record para vender el catálogo de Andes Outdoor en varios países. "
        "Los precios ya incluyen aranceles, impuestos y fees del país de destino. "
        "Flujo típico: list_countries -> search_catalog -> quote_cart -> create_checkout (devuelve un link de pago)."
    ),
    host="0.0.0.0",
    port=8000,
    stateless_http=True,
)


def _call(method: str, url: str, **kw) -> dict | list:
    r = httpx.request(method, url, timeout=15, **kw)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        raise ValueError(f"Error {r.status_code}: {detail}")
    return r.json()


def _auth() -> dict:
    return {"Authorization": f"Bearer {SECRET_KEY}", "X-Actor": "mcp-agent"}


@mcp.tool()
def list_countries() -> list[dict]:
    """Países a los que se puede vender, con su moneda y métodos de pago disponibles."""
    countries = _call("GET", f"{CHECKOUT_URL}/api/v1/countries")
    out = []
    for c in countries:
        form = _call("GET", f"{CHECKOUT_URL}/api/v1/countries/{c['code']}/form", headers=_auth())
        out.append({**c, "payment_methods": [m["name"] for m in form["payment_methods"]]})
    return out


@mcp.tool()
def search_catalog(country: str, query: str = "", coupon: str | None = None) -> dict:
    """Busca productos y devuelve el precio final (todo incluido) en la moneda del país.

    Args:
        country: código ISO de 2 letras del país de destino (ej. CL, MX, BR).
        query: texto a buscar en nombre o categoría (vacío = todo el catálogo).
        coupon: código de descuento opcional.
    """
    params = {"country": country, "merchant_id": MERCHANT_ID}
    if coupon:
        params["coupon"] = coupon
    data = _call("GET", f"{PRICING_URL}/api/catalog", params=params)
    q = query.lower().strip()
    products = [
        {"sku": p["sku"], "name": p["name"], "category": p["category"], "price": p["price"]["unit_total"],
         "list_price": p["price"]["list_price"], "promotions": [x["name"] for x in p["price"]["promotions"]]}
        for p in data["products"]
        if not q or q in p["name"].lower() or q in (p["category"] or "").lower()
    ]
    return {"country": data["country"], "currency": data["currency"], "coupon": data["coupon"], "products": products}


@mcp.tool()
def quote_cart(country: str, items: list[dict], coupon: str | None = None) -> dict:
    """Cotiza un carrito con desglose de aranceles, impuestos y fees.

    Args:
        country: código ISO de 2 letras.
        items: lista de {"sku": str, "quantity": int}.
        coupon: código de descuento opcional.
    """
    q = _call("POST", f"{PRICING_URL}/api/quote",
              json={"country": country, "items": items, "coupon": coupon, "merchant_id": MERCHANT_ID})
    return {"currency": q["currency"], "totals": q["totals"], "coupon": q["coupon"],
            "lines": [{"sku": ln["sku"], "name": ln["name"], "quantity": ln["quantity"], "total": ln["totals"]["total"]}
                      for ln in q["lines"]]}


@mcp.tool()
def create_checkout(country: str, items: list[dict], email: str | None = None, coupon: str | None = None) -> dict:
    """Crea una sesión de checkout y devuelve el link de pago para enviar al comprador.

    Args:
        country: código ISO de 2 letras del país de destino.
        items: lista de {"sku": str, "quantity": int}.
        email: email del comprador (opcional, se precarga en el formulario).
        coupon: código de descuento opcional.
    """
    s = _call("POST", f"{CHECKOUT_URL}/api/v1/sessions", headers=_auth(), json={
        "items": items, "country": country, "coupon": coupon, "integration": "mcp",
        "customer": {"email": email} if email else None,
    })
    return {"session_id": s["id"], "payment_link": s["hosted_url"], "total": s["total"], "currency": s["currency"],
            "payment_methods": [m["name"] for m in s["payment_methods"]], "expires_at": s["expires_at"]}


@mcp.tool()
def get_checkout_status(session_id: str) -> dict:
    """Estado de una sesión de checkout (open, pending_payment, completed, canceled, expired)."""
    s = _call("GET", f"{CHECKOUT_URL}/api/v1/sessions/{session_id}")
    return {"session_id": s["id"], "status": s["status"], "country": s["country"], "total": s["total"],
            "currency": s["currency"], "last_payment": s["last_payment"]}


@mcp.tool()
def change_checkout_country(session_id: str, country: str) -> dict:
    """Cambia el país de destino de una sesión abierta: recalcula moneda, impuestos y métodos de pago."""
    s = _call("PATCH", f"{CHECKOUT_URL}/api/v1/sessions/{session_id}", json={"country": country},
              headers={"X-Actor": "mcp-agent"})
    return {"session_id": s["id"], "country": s["country"], "currency": s["currency"], "total": s["total"],
            "payment_methods": [m["name"] for m in s["payment_methods"]], "changes": s.get("changes")}


CHAT_JS = Path(__file__).parent / "static" / "chat.js"


@mcp.custom_route("/chat.js", methods=["GET"])
async def chat_widget(request: Request) -> Response:
    """Widget de chat listo para incrustar en cualquier web: <script src="…/chat.js"></script>."""
    return FileResponse(CHAT_JS, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


def build_app():
    """App HTTP del MCP con CORS, para que un navegador (el chat de la tienda demo) pueda llamarlo.

    Los clientes de escritorio (Claude Code, Claude Desktop) no necesitan CORS; los navegadores sí.
    En producción, limitar MCP_ALLOWED_ORIGINS a los dominios propios y exigir autenticación.
    """
    from starlette.middleware.cors import CORSMiddleware

    app = mcp.streamable_http_app()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in os.getenv("MCP_ALLOWED_ORIGINS", "http://localhost:7004").split(",") if o.strip()],
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id"],
    )
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(build_app(), host="0.0.0.0", port=8000)
