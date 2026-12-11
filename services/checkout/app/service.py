"""Lógica del checkout: sesiones, recotización al cambiar de país, validación y pagos."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
import uuid
from datetime import date, timedelta
from decimal import Decimal

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import pricing_client
from .audit import jsonable
from .config import settings
from .db import utcnow
from .models import (CheckoutSession, CountryCheckoutConfig, CountryPaymentMethod, MerchantAccount, Payment,
                     PaymentMethod)
from .payments import InvalidPaymentDetails, provider_for
from .seed import DEFAULT_THEME

log = logging.getLogger("checkout")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
ADDRESS_FIELDS = ("full_name", "line1", "line2", "city", "region", "postal_code")


# ------------------------------------------------------------------ configuración por país

def country_config(db: Session, code: str) -> CountryCheckoutConfig:
    cfg = db.get(CountryCheckoutConfig, code.upper())
    if cfg is None:
        raise HTTPException(422, {"message": f"El checkout no está disponible para {code}", "field": "country"})
    return cfg


def available_countries(db: Session) -> list[dict]:
    configured = {c.country for c in db.scalars(select(CountryCheckoutConfig))}
    return [c for c in pricing_client.sellable_countries() if c["code"] in configured]


def payment_methods_for(db: Session, merchant: MerchantAccount, country: str) -> list[dict]:
    """Intersección: métodos que existen en el país ∩ métodos que el merchant quiere ofrecer."""
    in_country = set(db.scalars(select(CountryPaymentMethod.method_code).where(CountryPaymentMethod.country == country)))
    methods = {m.code: m for m in db.scalars(select(PaymentMethod).where(PaymentMethod.enabled.is_(True)))}
    return [
        {"code": m.code, "name": m.name, "kind": m.kind, "icon": m.icon, "description": m.description}
        for code in merchant.enabled_methods
        if code in in_country and (m := methods.get(code))
    ]


def form_schema(cfg: CountryCheckoutConfig, merchant: MerchantAccount) -> dict:
    fields = []
    if merchant.collect_shipping:
        fields = [
            {"name": "full_name", "label": "Nombre completo", "required": True},
            {"name": "line1", "label": "Dirección", "required": True, "placeholder": "Calle y número"},
            {"name": "line2", "label": "Depto, oficina", "required": False},
            {"name": "city", "label": "Ciudad", "required": True},
            {"name": "region", "label": cfg.region_label, "required": cfg.region_required, "options": cfg.regions},
            {"name": "postal_code", "label": cfg.postal_label, "required": cfg.postal_required,
             "pattern": cfg.postal_pattern, "placeholder": cfg.postal_example},
        ]
    return {
        "country": cfg.country,
        "phone": {"prefix": cfg.phone_prefix, "required": merchant.require_phone, "min_digits": cfg.phone_digits_min,
                  "max_digits": cfg.phone_digits_max, "placeholder": cfg.phone_example},
        "tax_id": ({"label": cfg.tax_id_label, "required": cfg.tax_id_required, "pattern": cfg.tax_id_pattern,
                    "help": cfg.tax_id_help} if cfg.tax_id_label else None),
        "shipping_fields": fields,
    }


# ------------------------------------------------------------------ sesiones

def theme_for(merchant: MerchantAccount, override: dict | None) -> dict:
    theme = {**DEFAULT_THEME, "display_name": merchant.name, **(merchant.theme or {})}
    theme.update({k: v for k, v in (override or {}).items() if k in DEFAULT_THEME and v not in (None, "")})
    return theme


def _requote(session: CheckoutSession) -> None:
    try:
        q = pricing_client.quote(session.merchant_id, session.country, session.items, session.coupon)
    except pricing_client.PricingError as exc:
        raise HTTPException(exc.status if exc.status < 500 else 502, exc.detail) from exc
    session.quote = jsonable_tree(q)
    session.currency = q["currency"]
    session.total = Decimal(str(q["totals"]["total"]))


def jsonable_tree(value):
    """El quote llega como JSON; nos aseguramos de que todo sea serializable."""
    return json.loads(json.dumps(value, default=jsonable))


def create_session(db: Session, merchant: MerchantAccount, data: dict) -> CheckoutSession:
    country = (data.get("country") or "US").upper()
    country_config(db, country)
    s = CheckoutSession(
        id=f"cs_{uuid.uuid4().hex[:20]}", merchant_id=merchant.id, status="open",
        integration=data.get("integration") or "api",
        items=[{"sku": i["sku"], "quantity": i["quantity"]} for i in data["items"]],
        country=country, coupon=(data.get("coupon") or None),
        customer=data.get("customer") or {}, shipping_address=data.get("shipping_address") or {},
        theme_override=data.get("appearance") or {},
        success_url=data.get("success_url") or merchant.default_success_url,
        cancel_url=data.get("cancel_url") or merchant.default_cancel_url,
        meta=data.get("metadata") or {}, expires_at=utcnow() + timedelta(minutes=settings.session_ttl_minutes),
    )
    _requote(s)
    db.add(s)
    db.commit()
    return s


def get_session(db: Session, session_id: str) -> CheckoutSession:
    s = db.get(CheckoutSession, session_id)
    if s is None:
        raise HTTPException(404, "Sesión no encontrada")
    if s.status == "open" and utcnow() > s.expires_at:
        s.status = "expired"
        db.commit()
    return s


def _require_open(s: CheckoutSession) -> None:
    if s.status != "open":
        raise HTTPException(409, {"code": f"session_{s.status}", "message": f"La sesión está en estado '{s.status}'"})


def update_session(db: Session, s: CheckoutSession, merchant: MerchantAccount, data: dict) -> dict:
    """Actualiza la sesión. Si cambia el país: nueva moneda, impuestos, formulario y métodos de pago."""
    _require_open(s)
    changes = {}
    requote = False
    if data.get("country") and data["country"].upper() != s.country:
        new_country = data["country"].upper()
        country_config(db, new_country)
        changes["country"] = {"from": s.country, "to": new_country, "currency_from": s.currency}
        s.country = new_country
        # región y código postal dependen del país: se limpian
        s.shipping_address = {k: v for k, v in (s.shipping_address or {}).items() if k not in ("region", "postal_code")}
        requote = True
    if "coupon" in data:
        coupon = (data["coupon"] or "").strip() or None
        if coupon != s.coupon:
            s.coupon = coupon
            requote = True
    if data.get("customer") is not None:
        s.customer = {**(s.customer or {}), **{k: v for k, v in data["customer"].items() if v is not None}}
    if data.get("shipping_address") is not None:
        s.shipping_address = {**(s.shipping_address or {}),
                              **{k: v for k, v in data["shipping_address"].items() if k in ADDRESS_FIELDS}}
    if requote:
        _requote(s)
    methods = [m["code"] for m in payment_methods_for(db, merchant, s.country)]
    if data.get("payment_method") is not None:
        if data["payment_method"] not in methods:
            raise HTTPException(422, {"message": "Método de pago no disponible", "field": "payment_method"})
        s.payment_method = data["payment_method"]
    if s.payment_method and s.payment_method not in methods:
        changes["payment_method_reset"] = s.payment_method
        s.payment_method = None
    if "country" in changes:
        changes["country"]["currency_to"] = s.currency
    db.commit()
    return changes


def _digits(v: str | None) -> str:
    return re.sub(r"\D", "", v or "")


def validate(s: CheckoutSession, cfg: CountryCheckoutConfig, merchant: MerchantAccount, methods: list[str]) -> dict:
    errors: dict[str, str] = {}
    c, a = s.customer or {}, s.shipping_address or {}
    if not EMAIL_RE.match(c.get("email") or ""):
        errors["email"] = "Ingresa un email válido"
    phone = _digits(c.get("phone"))
    prefix = _digits(cfg.phone_prefix)
    if phone.startswith(prefix) and len(phone) > cfg.phone_digits_max:
        phone = phone[len(prefix):]
    if phone or merchant.require_phone:
        if not cfg.phone_digits_min <= len(phone) <= cfg.phone_digits_max:
            n = (f"{cfg.phone_digits_min}" if cfg.phone_digits_min == cfg.phone_digits_max
                 else f"{cfg.phone_digits_min} a {cfg.phone_digits_max}")
            errors["phone"] = f"El teléfono debe tener {n} dígitos (sin {cfg.phone_prefix})"
    if cfg.tax_id_label:
        tax_id = (c.get("tax_id") or "").strip()
        if cfg.tax_id_required and not tax_id:
            errors["tax_id"] = f"{cfg.tax_id_label} es obligatorio"
        elif tax_id and cfg.tax_id_pattern and not re.match(cfg.tax_id_pattern, tax_id):
            errors["tax_id"] = f"{cfg.tax_id_label} con formato inválido"
    if merchant.collect_shipping:
        for f in ("full_name", "line1", "city"):
            if not (a.get(f) or "").strip():
                errors[f] = "Campo obligatorio"
        region = (a.get("region") or "").strip()
        if cfg.region_required and not region:
            errors["region"] = f"Selecciona {cfg.region_label.lower()}"
        elif region and cfg.regions and region not in cfg.regions:
            errors["region"] = f"{cfg.region_label} no válida para este país"
        postal = (a.get("postal_code") or "").strip()
        if cfg.postal_required and not postal:
            errors["postal_code"] = f"{cfg.postal_label} es obligatorio"
        elif postal and cfg.postal_pattern and not re.match(cfg.postal_pattern, postal):
            errors["postal_code"] = f"{cfg.postal_label} inválido (ej. {cfg.postal_example})"
    if s.payment_method not in methods:
        errors["payment_method"] = "Elige un método de pago"
    return errors


def confirm(db: Session, s: CheckoutSession, merchant: MerchantAccount, data: dict) -> tuple[int, dict]:
    _require_open(s)
    patch = {k: data.get(k) for k in ("customer", "shipping_address", "payment_method") if data.get(k) is not None}
    if patch:
        update_session(db, s, merchant, patch)
    cfg = country_config(db, s.country)
    methods = payment_methods_for(db, merchant, s.country)
    errors = validate(s, cfg, merchant, [m["code"] for m in methods])
    if errors:
        raise HTTPException(422, {"code": "validation_error", "message": "Revisa los datos marcados", "errors": errors})

    # El precio puede haber cambiado desde que el comprador lo vio (catálogo, FX, promo).
    displayed = s.total
    _requote(s)
    db.commit()
    expected = data.get("expected_total")
    if expected is not None and Decimal(str(expected)) != s.total:
        raise HTTPException(409, {"code": "price_changed", "previous_total": str(displayed), "new_total": str(s.total),
                                  "currency": s.currency, "message": "El precio cambió. Revisa el nuevo total y confirma."})

    method = next(m for m in methods if m["code"] == s.payment_method)
    provider = provider_for(method)
    try:
        result = provider.charge(amount=s.total, currency=s.currency, method=method,
                                 details=data.get("payment_details") or {}, session_id=s.id)
    except InvalidPaymentDetails as exc:
        raise HTTPException(422, {"code": "invalid_payment_details", "message": "Revisa los datos de pago",
                                  "errors": exc.errors}) from exc
    payment = Payment(id=f"pay_{uuid.uuid4().hex[:16]}", session_id=s.id, method=method["code"], provider=provider.key,
                      amount=s.total, currency=s.currency, status=result.status, provider_ref=result.provider_ref,
                      details={**result.details, **({"next_action": result.next_action} if result.next_action else {})},
                      failure_reason=result.message if result.status == "declined" else None)
    db.add(payment)
    if result.status == "approved":
        _complete(s, payment)
    elif result.status == "pending":
        s.status = "pending_payment"
    db.commit()
    if s.status == "completed":
        send_webhook(db, merchant, s, payment)
    code = 402 if result.status == "declined" else 200
    return code, {"status": result.status, "message": result.message, "payment": payment_view(payment)}


def _complete(s: CheckoutSession, payment: Payment) -> None:
    s.status = "completed"
    s.completed_at = utcnow()
    payment.status = "approved"


def simulate_payment_received(db: Session, payment_id: str) -> CheckoutSession:
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(404, "Pago no encontrado")
    s = db.get(CheckoutSession, payment.session_id)
    if payment.status != "pending" or s.status != "pending_payment":
        raise HTTPException(409, "El pago no está pendiente")
    _complete(s, payment)
    db.commit()
    send_webhook(db, db.get(MerchantAccount, s.merchant_id), s, payment)
    return s


def payment_view(p: Payment | None) -> dict | None:
    if p is None:
        return None
    return {"id": p.id, "method": p.method, "status": p.status, "amount": p.amount, "currency": p.currency,
            "provider": p.provider, "provider_ref": p.provider_ref, "details": p.details,
            "failure_reason": p.failure_reason, "created_at": p.created_at}


def _add_business_days(start: date, days: int) -> date:
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days -= 1
    return d


def delivery_estimate(cfg: CountryCheckoutConfig | None) -> dict | None:
    if not cfg or cfg.delivery_min_days is None:
        return None
    today = utcnow().date()
    return {"min_days": cfg.delivery_min_days, "max_days": cfg.delivery_max_days,
            "from": _add_business_days(today, cfg.delivery_min_days),
            "to": _add_business_days(today, cfg.delivery_max_days or cfg.delivery_min_days)}


def approx_in_usd(s: CheckoutSession) -> dict | None:
    """Equivalente referencial en la moneda del merchant (para compradores que piensan en dólares)."""
    lines = (s.quote or {}).get("lines") or []
    if not lines or s.currency == "USD":
        return None
    fx = lines[0]["unit"]["details"].get("fx") or {}
    rate = Decimal(str(fx.get("base_rate") or 0))
    if not rate or fx.get("from") != "USD":
        return None
    return {"currency": "USD", "amount": (s.total / rate).quantize(Decimal("0.01"))}


def session_view(db: Session, s: CheckoutSession) -> dict:
    merchant = db.get(MerchantAccount, s.merchant_id)
    cfg = db.get(CountryCheckoutConfig, s.country)
    last_payment = db.scalars(select(Payment).where(Payment.session_id == s.id).order_by(Payment.created_at.desc())).first()
    q = s.quote or {}
    return {
        "id": s.id, "object": "checkout.session", "status": s.status, "integration": s.integration,
        "merchant": {"id": merchant.id, "name": merchant.name},
        "country": s.country, "currency": s.currency, "total": s.total, "coupon": q.get("coupon"),
        "items": s.items,
        "lines": [{"sku": ln["sku"], "name": ln["name"], "quantity": ln["quantity"],
                   "unit_total": ln["unit"]["unit_total"], "total": ln["totals"]["total"],
                   "promotions": [p["name"] for p in ln["unit"]["promotions"]]} for ln in q.get("lines", [])],
        "totals": q.get("totals"), "tax_name": q.get("tax_name"),
        "customer": s.customer, "shipping_address": s.shipping_address,
        "payment_method": s.payment_method,
        "payment_methods": payment_methods_for(db, merchant, s.country),
        "form": form_schema(cfg, merchant) if cfg else None,
        "countries": available_countries(db),
        "theme": theme_for(merchant, s.theme_override),
        "delivery": delivery_estimate(cfg),
        "approx": approx_in_usd(s),
        "urls": {"hosted": f"{settings.public_url}/c/{s.id}", "embed": f"{settings.public_url}/c/{s.id}?embed=1",
                 "success": s.success_url, "cancel": s.cancel_url},
        "last_payment": payment_view(last_payment),
        "created_at": s.created_at, "expires_at": s.expires_at, "completed_at": s.completed_at,
    }


# ------------------------------------------------------------------ webhooks al merchant

def send_webhook(db: Session, merchant: MerchantAccount, s: CheckoutSession, payment: Payment) -> None:
    if not merchant.webhook_url:
        return
    q = s.quote or {}
    event = {
        "id": f"evt_{uuid.uuid4().hex[:16]}", "type": "checkout.session.completed", "created_at": utcnow().isoformat(),
        "data": {
            "session_id": s.id, "merchant_id": s.merchant_id, "country": s.country, "currency": s.currency,
            "total": str(s.total), "totals": q.get("totals"),
            "items": [{"sku": ln["sku"], "name": ln["name"], "quantity": ln["quantity"]} for ln in q.get("lines", [])],
            "customer": s.customer, "shipping_address": s.shipping_address,
            "payment": {"id": payment.id, "method": payment.method, "provider_ref": payment.provider_ref},
        },
    }
    body = json.dumps(event, default=jsonable).encode()
    signature = "sha256=" + hmac.new((merchant.webhook_secret or "").encode(), body, hashlib.sha256).hexdigest()
    url = merchant.webhook_url

    def _send() -> None:
        try:
            r = httpx.post(url, content=body, timeout=5,
                           headers={"Content-Type": "application/json", "X-MoR-Signature": signature})
            log.info("Webhook %s -> %s %s", event["type"], url, r.status_code)
        except httpx.HTTPError as exc:  # en producción: reintentos con backoff + cola
            log.warning("Webhook falló: %s", exc)

    threading.Thread(target=_send, daemon=True).start()
