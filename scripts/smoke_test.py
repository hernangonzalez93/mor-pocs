"""Prueba de punta a punta de ambos POC contra los contenedores levantados.

Uso:  python scripts/smoke_test.py
Solo usa la librería estándar. Deja el catálogo del merchant como estaba al terminar.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

MERCHANT = "http://localhost:7001"
PRICING = "http://localhost:7002"
CHECKOUT = "http://localhost:7003"
MCP = "http://localhost:7005/mcp"
SK = {"Authorization": "Bearer sk_test_andes"}

passed = failed = 0


def call(method: str, url: str, body=None, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", "X-Actor": "smoke-test", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode(errors="replace")


def check(name: str, cond: bool, info="") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✅ {name}")
    else:
        failed += 1
        print(f"  ❌ {name}  {info}")


def section(title: str) -> None:
    print(f"\n▶ {title}")


# ---------------------------------------------------------------------------- POC 1
section("POC 1 · Pricing")
_, cl = call("GET", f"{PRICING}/api/catalog?country=CL")
_, mx = call("GET", f"{PRICING}/api/catalog?country=MX")
check("catálogo en CLP y MXN", cl["currency"] == "CLP" and mx["currency"] == "MXN")
jacket_cl = next(p for p in cl["products"] if p["sku"] == "AO-JKT-001")
b = jacket_cl["price"]["breakdown"]
total = sum(float(v) for k, v in b.items() if k != "discount")
check("precio final = producto + arancel + impuesto + fees + ajuste", abs(total - float(jacket_cl["price"]["unit_total"])) < 0.01)
check("precio atractivo: en Chile todos terminan en 990",
      all(int(float(p["price"]["unit_total"])) % 1000 == 990 for p in cl["products"]))
_, us = call("GET", f"{PRICING}/api/catalog?country=US")
check("precio atractivo: en EE.UU. terminan en .99", all(f'{float(p["price"]["unit_total"]):.2f}'.endswith(".99") for p in us["products"]))
_, simr = call("POST", f"{PRICING}/api/admin/countries/BR/simulate", {"fx_per_usd": 5.94})
check("simulador: dólar +10% sube todos los precios en BR sin guardar",
      all(float(p["diff"]) > 0 for p in simr["products"]) and float(simr["summary"]["total_diff_pct"]) > 5)
_, br_after = call("GET", f"{PRICING}/api/admin/fx")
check("simulador no modifica la configuración real", next(r for r in br_after["rates"] if r["currency"] == "BRL")["per_usd"] in ("5.40000000", 5.4, "5.4"))
check("promoción automática (10% ropa) aplicada", any("ropa" in p["name"] for p in jacket_cl["price"]["promotions"]))

_, withc = call("GET", f"{PRICING}/api/catalog?country=CL&coupon=bienvenido15")
check("cupón BIENVENIDO15 válido", withc["coupon"]["status"] == "valid")
_, bad = call("GET", f"{PRICING}/api/catalog?country=CL&coupon=NOEXISTE")
check("cupón inexistente rechazado", bad["coupon"]["status"] == "invalid")

before = float(jacket_cl["price"]["unit_total"])
call("PUT", f"{PRICING}/api/admin/countries/CL", {"tax_percent": 25})
_, cl2 = call("GET", f"{PRICING}/api/catalog?country=CL")
after = float(next(p for p in cl2["products"] if p["sku"] == "AO-JKT-001")["price"]["unit_total"])
call("PUT", f"{PRICING}/api/admin/countries/CL", {"tax_percent": 19})
check("cambiar impuesto del país recalcula el precio", after > before, f"{before} -> {after}")

_, original = call("GET", f"{MERCHANT}/api/products")
orig_price = next(p for p in original if p["sku"] == "AO-BPK-003")["price"]
new_price = round(float(orig_price) + 7.5, 2)
call("PATCH", f"{MERCHANT}/api/products/AO-BPK-003", {"price": new_price})
_, run = call("POST", f"{PRICING}/api/admin/merchants/andes-outdoor/sync")
check("sync detecta cambio de precio del merchant",
      any(c["sku"] == "AO-BPK-003" for c in run["summary"]["price_changes"]), run.get("summary"))
_, trends = call("GET", f"{PRICING}/api/price-trends")
bpk = next(p for p in cl["products"] if p["sku"] == "AO-BPK-003")
check("historial de precios registra la subida", float(trends[str(bpk["id"])]["last_change_pct"] or 0) > 0)
_, audit = call("GET", f"{PRICING}/api/admin/audit?entity=products&limit=5")
check("auditoría registra el cambio con actor del sync",
      any("base_price" in a["changes"] and a["actor"].startswith("system:catalog-sync") for a in audit))

call("PUT", f"{MERCHANT}/api/settings", {"notify_on_change": True})
call("PATCH", f"{MERCHANT}/api/products/AO-BPK-003", {"price": float(orig_price)})
time.sleep(3)
_, runs = call("GET", f"{PRICING}/api/admin/merchants/andes-outdoor/sync-runs?limit=3")
call("PUT", f"{MERCHANT}/api/settings", {"notify_on_change": False})
check("webhook push del merchant dispara sync", any(r["trigger"] == "webhook" and r["status"] == "success" for r in runs))

status, promo = call("POST", f"{PRICING}/api/admin/promotions",
                     {"name": "Smoke 5%", "code": "SMOKE5", "kind": "percent", "value": 5, "countries": ["ES"]})
_, es = call("GET", f"{PRICING}/api/catalog?country=ES&coupon=SMOKE5")
_, pe = call("GET", f"{PRICING}/api/catalog?country=PE&coupon=SMOKE5")
call("DELETE", f"{PRICING}/api/admin/promotions/{promo['id']}")
check("promoción por país: aplica en ES y no en PE",
      es["coupon"]["status"] == "valid" and pe["coupon"]["status"] == "invalid")

# ---------------------------------------------------------------------------- POC 2
section("POC 2 · Checkout")
items = [{"sku": "AO-JKT-001", "quantity": 1}, {"sku": "AO-GPS-004", "quantity": 1}]
_, s = call("POST", f"{CHECKOUT}/api/v1/sessions", {"items": items, "country": "CL"}, SK)
sid = s["id"]
check("sesión creada en CLP con URLs hosted/embed", s["currency"] == "CLP" and s["hosted_url"] and s["embed_url"])
check("métodos CL = país ∩ merchant (sin MACH)", [m["code"] for m in s["payment_methods"]] == ["card", "paypal", "webpay"],
      [m["code"] for m in s["payment_methods"]])
_, q = call("POST", f"{PRICING}/api/quote", {"country": "CL", "items": items, "merchant_id": "andes-outdoor"})
check("total del checkout = cotización de Pricing", float(q["totals"]["total"]) == float(s["total"]))
check("checkout muestra fecha de entrega y equivalente en USD",
      s["delivery"] and s["delivery"]["from"] <= s["delivery"]["to"] and s["approx"]["currency"] == "USD")

_, s2 = call("PATCH", f"{CHECKOUT}/api/v1/sessions/{sid}", {"country": "BR"})
check("cambio de país → BRL, Pix/Boleto, CPF obligatorio",
      s2["currency"] == "BRL" and "pix" in [m["code"] for m in s2["payment_methods"]] and s2["form"]["tax_id"]["required"])

st, err = call("POST", f"{CHECKOUT}/api/v1/sessions/{sid}/confirm",
               {"payment_method": "card", "customer": {"email": "x"}, "shipping_address": {"region": "ZZ"}})
check("validación por país (422 con errores por campo)", st == 422 and {"email", "tax_id", "region"} <= set(err["detail"]["errors"]))

buyer = {"customer": {"email": "ana@example.com", "phone": "11987654321", "tax_id": "123.456.789-09"},
         "shipping_address": {"full_name": "Ana Souza", "line1": "Av. Paulista 1000", "city": "São Paulo",
                              "region": "SP", "postal_code": "01310-100"}}
st, r = call("POST", f"{CHECKOUT}/api/v1/sessions/{sid}/confirm", {**buyer, "payment_method": "card", "expected_total": "1",
             "payment_details": {"card_number": "4242424242424242", "expiry": "12/30", "cvc": "123", "holder": "Ana"}})
check("protección ante cambio de precio (409 price_changed)", st == 409 and r["detail"]["code"] == "price_changed")

card = {"card_number": "4000 0000 0000 0002", "expiry": "12/30", "cvc": "123", "holder": "Ana"}
st, r = call("POST", f"{CHECKOUT}/api/v1/sessions/{sid}/confirm", {**buyer, "payment_method": "card", "payment_details": card})
check("tarjeta rechazada → 402 y la sesión sigue abierta", st == 402 and r["session"]["status"] == "open")

card["card_number"] = "4242 4242 4242 4242"
st, r = call("POST", f"{CHECKOUT}/api/v1/sessions/{sid}/confirm", {**buyer, "payment_method": "card", "payment_details": card})
check("tarjeta aprobada → sesión completada, solo last4 guardado",
      st == 200 and r["session"]["status"] == "completed" and r["payment"]["details"] == {"brand": "visa", "last4": "4242"})
time.sleep(2)
_, orders = call("GET", f"{MERCHANT}/api/orders")
check("merchant recibe webhook firmado con la orden", any(o["data"]["session_id"] == sid for o in orders))

_, mxs = call("POST", f"{CHECKOUT}/api/v1/sessions", {"items": items, "country": "MX"}, SK)
mx_buyer = {"customer": {"email": "luis@example.com", "phone": "5512345678"},
            "shipping_address": {"full_name": "Luis", "line1": "Reforma 1", "city": "CDMX", "region": "Ciudad de México",
                                 "postal_code": "06600"}}
st, r = call("POST", f"{CHECKOUT}/api/v1/sessions/{mxs['id']}/confirm", {**mx_buyer, "payment_method": "oxxo"})
check("OXXO → pago pendiente con voucher", r["status"] == "pending" and r["payment"]["details"]["next_action"]["type"] == "voucher")
_, done = call("POST", f"{CHECKOUT}/api/v1/payments/{r['payment']['id']}/simulate-complete")
check("voucher pagado → sesión completada", done["status"] == "completed")

st, _ = call("POST", f"{CHECKOUT}/api/v1/sessions", {"items": items}, {"Authorization": "Bearer pk_test_andes",
                                                                          "Origin": "https://evil.example"})
check("publishable key bloqueada desde origen no permitido", st == 403)
st, _ = call("GET", f"{CHECKOUT}/api/v1/sessions", headers={"Authorization": "Bearer pk_test_andes"})
check("listar sesiones exige secret key", st == 403)

# ---------------------------------------------------------------------------- MCP
section("POC 2 · MCP")
try:
    headers = {"Accept": "application/json, text/event-stream"}

    def mcp(method, params, rid):
        req = urllib.request.Request(MCP, method="POST", headers={"Content-Type": "application/json", **headers},
                                     data=json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode())
        with urllib.request.urlopen(req, timeout=20) as resp:
            text = resp.read().decode()
        for line in text.splitlines():  # respuesta SSE: "data: {...}"
            if line.startswith("data:"):
                return json.loads(line[5:])
        return json.loads(text)

    init = mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "smoke", "version": "0"}}, 1)
    tools = mcp("tools/list", {}, 2)
    names = {t["name"] for t in tools["result"]["tools"]}
    check("MCP expone herramientas de checkout", {"search_catalog", "create_checkout", "change_checkout_country"} <= names, names)
    res = mcp("tools/call", {"name": "create_checkout", "arguments": {"country": "PE", "items": [{"sku": "AO-TNT-005", "quantity": 1}]}}, 3)
    payload = json.loads(res["result"]["content"][0]["text"])
    check("MCP create_checkout devuelve link de pago en PEN", payload["currency"] == "PEN" and "/c/cs_" in payload["payment_link"])
except Exception as exc:  # noqa: BLE001
    check("MCP disponible", False, repr(exc))

print(f"\nResultado: {passed} OK, {failed} fallidas")
sys.exit(1 if failed else 0)
