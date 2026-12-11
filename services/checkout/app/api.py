"""API REST del checkout (v1). Es la base de todas las integraciones:
hosted page, iframe, widget JS y MCP consumen exactamente estos endpoints."""
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import service
from .db import get_db
from .models import (AuditLog, CheckoutSession, CountryCheckoutConfig, CountryPaymentMethod, MerchantAccount,
                     PaymentMethod)
from .seed import DEFAULT_THEME

router = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ esquemas

class Item(BaseModel):
    sku: str
    quantity: int = Field(default=1, ge=1, le=99)


class Customer(BaseModel):
    email: str | None = None
    phone: str | None = None
    name: str | None = None
    tax_id: str | None = None


class Address(BaseModel):
    full_name: str | None = None
    line1: str | None = None
    line2: str | None = None
    city: str | None = None
    region: str | None = None
    postal_code: str | None = None


class Appearance(BaseModel):
    primary_color: str | None = None
    background_color: str | None = None
    text_color: str | None = None
    border_radius: int | None = Field(default=None, ge=0, le=32)
    font_family: str | None = None
    logo_url: str | None = None
    display_name: str | None = None
    button_label: str | None = None
    layout: Literal["one_column", "two_columns"] | None = None


class SessionCreate(BaseModel):
    items: list[Item] = Field(min_length=1)
    country: str | None = None
    coupon: str | None = None
    customer: Customer | None = None
    shipping_address: Address | None = None
    appearance: Appearance | None = None
    success_url: str | None = None
    cancel_url: str | None = None
    integration: Literal["api", "hosted", "iframe", "widget", "mcp", "preview"] = "api"
    metadata: dict | None = None


class SessionUpdate(BaseModel):
    country: str | None = None
    coupon: str | None = None
    customer: Customer | None = None
    shipping_address: Address | None = None
    payment_method: str | None = None


class SessionConfirm(BaseModel):
    payment_method: str | None = None
    payment_details: dict | None = None
    customer: Customer | None = None
    shipping_address: Address | None = None
    expected_total: str | None = None


class MerchantSettings(BaseModel):
    theme: Appearance | None = None
    enabled_methods: list[str] | None = None
    require_phone: bool | None = None
    collect_shipping: bool | None = None
    allowed_origins: list[str] | None = None
    webhook_url: str | None = None
    default_success_url: str | None = None
    default_cancel_url: str | None = None


class CountryFormIn(BaseModel):
    phone_prefix: str | None = None
    phone_digits_min: int | None = None
    phone_digits_max: int | None = None
    postal_label: str | None = None
    postal_pattern: str | None = None
    postal_required: bool | None = None
    region_label: str | None = None
    regions: list[str] | None = None
    region_required: bool | None = None
    tax_id_label: str | None = None
    tax_id_pattern: str | None = None
    tax_id_required: bool | None = None
    delivery_min_days: int | None = Field(default=None, ge=0)
    delivery_max_days: int | None = Field(default=None, ge=0)
    payment_methods: list[str] | None = None


def _dump(model: BaseModel | None) -> dict | None:
    return model.model_dump(exclude_none=True) if model else None


# ------------------------------------------------------------------ autenticación

def merchant_auth(allow_publishable: bool):
    """Bearer sk_... (servidor) o pk_... (navegador, solo crear sesiones y desde orígenes permitidos)."""
    def dep(authorization: str = Header(default=""), origin: str | None = Header(default=None),
            db: Session = Depends(get_db)) -> MerchantAccount:
        key = authorization.removeprefix("Bearer ").strip()
        m = db.scalars(select(MerchantAccount).where(
            or_(MerchantAccount.secret_key == key, MerchantAccount.publishable_key == key))).first() if key else None
        if m is None:
            raise HTTPException(401, "API key inválida")
        if key == m.publishable_key:
            if not allow_publishable:
                raise HTTPException(403, "Esta operación requiere la secret key (sk_...)")
            if origin and m.allowed_origins and origin not in m.allowed_origins:
                raise HTTPException(403, f"Origen {origin} no permitido para la publishable key")
        return m
    return dep


def _session_and_merchant(db: Session, session_id: str):
    s = service.get_session(db, session_id)
    return s, db.get(MerchantAccount, s.merchant_id)


# ------------------------------------------------------------------ sesiones

@router.post("/sessions", status_code=201, tags=["sessions"])
def create_session(body: SessionCreate, db: Session = Depends(get_db),
                   merchant: MerchantAccount = Depends(merchant_auth(allow_publishable=True))) -> dict:
    """Crea una sesión de checkout. Devuelve URLs para hosted page e iframe."""
    data = body.model_dump()
    data["customer"] = _dump(body.customer)
    data["shipping_address"] = _dump(body.shipping_address)
    data["appearance"] = _dump(body.appearance)
    s = service.create_session(db, merchant, data)
    view = service.session_view(db, s)
    return {**view, "hosted_url": view["urls"]["hosted"], "embed_url": view["urls"]["embed"]}


@router.get("/sessions", tags=["sessions"])
def list_sessions(limit: int = Query(default=50, le=200), db: Session = Depends(get_db),
                  merchant: MerchantAccount = Depends(merchant_auth(allow_publishable=False))) -> list[dict]:
    q = (select(CheckoutSession).where(CheckoutSession.merchant_id == merchant.id)
         .order_by(CheckoutSession.created_at.desc()).limit(limit))
    return [{"id": s.id, "status": s.status, "integration": s.integration, "country": s.country,
             "currency": s.currency, "total": s.total, "email": (s.customer or {}).get("email"),
             "payment_method": s.payment_method, "created_at": s.created_at, "completed_at": s.completed_at}
            for s in db.scalars(q)]


@router.get("/sessions/{session_id}", tags=["sessions"])
def get_session(session_id: str, db: Session = Depends(get_db)) -> dict:
    """El id de sesión funciona como credencial de cliente (como un client_secret)."""
    return service.session_view(db, service.get_session(db, session_id))


@router.patch("/sessions/{session_id}", tags=["sessions"])
def update_session(session_id: str, body: SessionUpdate, db: Session = Depends(get_db)) -> dict:
    """Cambia país, cupón, datos del cliente o método. Al cambiar de país se recalcula todo."""
    s, merchant = _session_and_merchant(db, session_id)
    data = body.model_dump(exclude_unset=True)
    if body.customer is not None:
        data["customer"] = _dump(body.customer)
    if body.shipping_address is not None:
        data["shipping_address"] = _dump(body.shipping_address)
    changes = service.update_session(db, s, merchant, data)
    return {**service.session_view(db, s), "changes": changes}


@router.post("/sessions/{session_id}/confirm", tags=["sessions"])
def confirm_session(session_id: str, body: SessionConfirm, db: Session = Depends(get_db)):
    s, merchant = _session_and_merchant(db, session_id)
    data = body.model_dump()
    data["customer"] = _dump(body.customer)
    data["shipping_address"] = _dump(body.shipping_address)
    code, result = service.confirm(db, s, merchant, data)
    payload = {**result, "session": service.session_view(db, s)}
    return JSONResponse(status_code=code, content=_jsonable(payload))


@router.post("/sessions/{session_id}/cancel", tags=["sessions"])
def cancel_session(session_id: str, db: Session = Depends(get_db)) -> dict:
    s = service.get_session(db, session_id)
    if s.status != "open":
        raise HTTPException(409, f"No se puede cancelar una sesión en estado {s.status}")
    s.status = "canceled"
    db.commit()
    return service.session_view(db, s)


@router.post("/payments/{payment_id}/simulate-complete", tags=["sessions"])
def simulate_complete(payment_id: str, db: Session = Depends(get_db)) -> dict:
    """SOLO DEMO: simula que el comprador pagó el voucher / QR / transferencia."""
    return service.session_view(db, service.simulate_payment_received(db, payment_id))


def _jsonable(value):
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(value)


# ------------------------------------------------------------------ catálogos de configuración

@router.get("/countries", tags=["config"])
def countries(db: Session = Depends(get_db)) -> list[dict]:
    return service.available_countries(db)


@router.get("/countries/{code}/form", tags=["config"])
def country_form(code: str, db: Session = Depends(get_db),
                 merchant: MerchantAccount = Depends(merchant_auth(allow_publishable=True))) -> dict:
    cfg = service.country_config(db, code)
    return {**service.form_schema(cfg, merchant), "payment_methods": service.payment_methods_for(db, merchant, cfg.country)}


@router.get("/payment-methods", tags=["config"])
def payment_methods(db: Session = Depends(get_db)) -> list[dict]:
    by_country: dict[str, list[str]] = {}
    for r in db.scalars(select(CountryPaymentMethod)):
        by_country.setdefault(r.method_code, []).append(r.country)
    return [{"code": m.code, "name": m.name, "kind": m.kind, "icon": m.icon, "description": m.description,
             "countries": sorted(by_country.get(m.code, []))} for m in db.scalars(select(PaymentMethod))]


# ------------------------------------------------------------------ configuración del merchant

def _merchant_view(m: MerchantAccount) -> dict:
    return {"id": m.id, "name": m.name, "publishable_key": m.publishable_key, "allowed_origins": m.allowed_origins,
            "theme": {**DEFAULT_THEME, "display_name": m.name, **(m.theme or {})}, "enabled_methods": m.enabled_methods,
            "require_phone": m.require_phone, "collect_shipping": m.collect_shipping, "webhook_url": m.webhook_url,
            "default_success_url": m.default_success_url, "default_cancel_url": m.default_cancel_url}


@router.get("/merchant", tags=["merchant"])
def get_merchant(merchant: MerchantAccount = Depends(merchant_auth(allow_publishable=False))) -> dict:
    return _merchant_view(merchant)


@router.put("/merchant", tags=["merchant"])
def update_merchant(body: MerchantSettings, db: Session = Depends(get_db),
                    merchant: MerchantAccount = Depends(merchant_auth(allow_publishable=False))) -> dict:
    m = db.merge(merchant)
    data = body.model_dump(exclude_unset=True)
    if "theme" in data and data["theme"] is not None:
        m.theme = {k: v for k, v in data.pop("theme").items() if v is not None}
    if "enabled_methods" in data:
        valid = set(db.scalars(select(PaymentMethod.code)))
        unknown = [c for c in data["enabled_methods"] or [] if c not in valid]
        if unknown:
            raise HTTPException(422, f"Métodos desconocidos: {unknown}")
    for k, v in data.items():
        setattr(m, k, v)
    db.commit()
    return _merchant_view(m)


@router.get("/audit", tags=["merchant"])
def audit(session_id: str | None = None, limit: int = Query(default=100, le=500), db: Session = Depends(get_db),
          merchant: MerchantAccount = Depends(merchant_auth(allow_publishable=False))) -> list[dict]:
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if session_id:
        q = q.where(AuditLog.entity_id == session_id)
    return [{"at": a.at, "actor": a.actor, "entity": a.entity, "entity_id": a.entity_id, "action": a.action,
             "changes": a.changes} for a in db.scalars(q)]


# ------------------------------------------------------------------ configuración del MoR por país

@router.get("/admin/countries", tags=["mor-admin"])
def admin_countries(db: Session = Depends(get_db)) -> list[dict]:
    methods: dict[str, list[str]] = {}
    for r in db.scalars(select(CountryPaymentMethod)):
        methods.setdefault(r.country, []).append(r.method_code)
    return [{c.key: getattr(cfg, c.key) for c in cfg.__mapper__.column_attrs} | {"payment_methods": methods.get(cfg.country, [])}
            for cfg in db.scalars(select(CountryCheckoutConfig).order_by(CountryCheckoutConfig.country))]


@router.put("/admin/countries/{code}", tags=["mor-admin"])
def admin_upsert_country(code: str, body: CountryFormIn, db: Session = Depends(get_db)) -> dict:
    """Agrega o modifica el formulario y los métodos de pago de un país."""
    code = code.upper()
    data = body.model_dump(exclude_unset=True)
    methods = data.pop("payment_methods", None)
    cfg = db.get(CountryCheckoutConfig, code)
    if cfg is None:
        required = ("phone_prefix", "phone_digits_min", "phone_digits_max")
        if any(k not in data for k in required):
            raise HTTPException(422, f"Para un país nuevo indica {', '.join(required)}")
        cfg = CountryCheckoutConfig(country=code, **data)
        db.add(cfg)
    else:
        for k, v in data.items():
            setattr(cfg, k, v)
    if methods is not None:
        for r in db.scalars(select(CountryPaymentMethod).where(CountryPaymentMethod.country == code)):
            db.delete(r)
        db.flush()
        for m in methods:
            db.add(CountryPaymentMethod(country=code, method_code=m))
    db.commit()
    return {"country": code, "ok": True}
