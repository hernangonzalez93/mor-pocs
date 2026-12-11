"""API de administración (backoffice del MoR)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import distinct, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .catalog.adapters import ADAPTERS
from .catalog.sync import sync_merchant
from .config import settings
from .db import get_db, utcnow
from .fx import PROVIDERS, refresh_rates
from .models import AuditLog, Country, DutyRule, FxRate, Merchant, Product, Promotion, SyncRun
from .pricing_service import price_catalog, simulate
from .schemas import CountryCreate, CountryIn, DutyRuleIn, FxRateIn, MerchantIn, PromotionIn, SimulateIn

router = APIRouter(prefix="/api/admin", tags=["admin"])


def row(obj) -> dict:
    return {c.key: getattr(obj, c.key) for c in obj.__mapper__.column_attrs}


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, f"Conflicto de datos: {exc.orig}") from exc


# ------------------------------------------------------------------ países / impuestos / fees

@router.get("/countries")
def list_countries(db: Session = Depends(get_db)) -> list[dict]:
    rules = {}
    for r in db.scalars(select(DutyRule)):
        rules.setdefault(r.country_code, []).append({"category": r.category, "duty_percent": r.duty_percent})
    return [{**row(c), "duty_rules": rules.get(c.code, [])}
            for c in db.scalars(select(Country).order_by(Country.name))]


@router.post("/countries", status_code=201)
def create_country(body: CountryCreate, db: Session = Depends(get_db)) -> dict:
    code = body.code.upper()
    if db.get(Country, code):
        raise HTTPException(409, "El país ya existe")
    data = body.model_dump(exclude_none=True)
    data["code"] = code
    if not db.get(FxRate, body.currency):
        raise HTTPException(422, f"Primero agrega el tipo de cambio para {body.currency}")
    c = Country(**data)
    db.add(c)
    _commit(db)
    return row(c)


@router.put("/countries/{code}")
def update_country(code: str, body: CountryIn, db: Session = Depends(get_db)) -> dict:
    c = db.get(Country, code.upper())
    if c is None:
        raise HTTPException(404, "País no existe")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    _commit(db)
    return row(c)


@router.post("/countries/{code}/simulate")
def simulate_country(code: str, body: SimulateIn, db: Session = Depends(get_db)) -> dict:
    """Simulador '¿qué pasa si…?': no guarda nada, compara precios actuales vs. simulados."""
    data = body.model_dump(exclude_none=True)
    fx_per_usd = data.pop("fx_per_usd", None)
    if "price_ending" in data:
        data["price_ending"] = data["price_ending"] or None
    return simulate(db, code, data, fx_per_usd)


@router.put("/countries/{code}/duty-rules/{category}")
def upsert_duty_rule(code: str, category: str, body: DutyRuleIn, db: Session = Depends(get_db)) -> dict:
    code = code.upper()
    if db.get(Country, code) is None:
        raise HTTPException(404, "País no existe")
    r = db.scalars(select(DutyRule).where(DutyRule.country_code == code, DutyRule.category == category)).first()
    if r is None:
        r = DutyRule(country_code=code, category=category, duty_percent=body.duty_percent)
        db.add(r)
    else:
        r.duty_percent = body.duty_percent
    _commit(db)
    return row(r)


@router.delete("/countries/{code}/duty-rules/{category}", status_code=204)
def delete_duty_rule(code: str, category: str, db: Session = Depends(get_db)) -> None:
    r = db.scalars(select(DutyRule).where(DutyRule.country_code == code.upper(),
                                          DutyRule.category == category)).first()
    if r:
        db.delete(r)
        _commit(db)


# ------------------------------------------------------------------ tipos de cambio

@router.get("/fx")
def list_fx(db: Session = Depends(get_db)) -> dict:
    return {"provider": settings.fx_provider, "available_providers": list(PROVIDERS),
            "rates": [row(r) for r in db.scalars(select(FxRate).order_by(FxRate.currency))]}


@router.put("/fx/{currency}")
def set_fx(currency: str, body: FxRateIn, db: Session = Depends(get_db)) -> dict:
    currency = currency.upper()
    r = db.get(FxRate, currency)
    if r is None:
        r = FxRate(currency=currency, per_usd=body.per_usd, source="manual", locked=body.locked)
        db.add(r)
    else:
        r.per_usd, r.locked, r.source, r.updated_at = body.per_usd, body.locked, "manual", utcnow()
    _commit(db)
    return row(r)


@router.post("/fx/refresh")
def refresh_fx(provider: str | None = None, db: Session = Depends(get_db)) -> dict:
    key = provider or settings.fx_provider
    if key not in PROVIDERS:
        raise HTTPException(422, f"Proveedor desconocido: {key}")
    try:
        return refresh_rates(db, key)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"No se pudo obtener tasas de {key}: {exc}") from exc


# ------------------------------------------------------------------ promociones

@router.get("/promotions")
def list_promotions(db: Session = Depends(get_db)) -> list[dict]:
    return [row(p) for p in db.scalars(select(Promotion).order_by(Promotion.id))]


def _validate_promo(body: PromotionIn) -> None:
    if body.kind == "percent" and body.value > 100:
        raise HTTPException(422, "Un descuento porcentual no puede superar 100")
    if body.kind == "fixed" and not body.currency:
        raise HTTPException(422, "Un descuento fijo necesita moneda")
    if body.scope != "all" and not body.scope_value:
        raise HTTPException(422, "Indica la categoría o SKU al que aplica")
    if body.starts_at and body.ends_at and body.ends_at <= body.starts_at:
        raise HTTPException(422, "La fecha de término debe ser posterior al inicio")


@router.post("/promotions", status_code=201)
def create_promotion(body: PromotionIn, db: Session = Depends(get_db)) -> dict:
    _validate_promo(body)
    p = Promotion(**body.model_dump())
    db.add(p)
    _commit(db)
    return row(p)


@router.put("/promotions/{promo_id}")
def update_promotion(promo_id: int, body: PromotionIn, db: Session = Depends(get_db)) -> dict:
    _validate_promo(body)
    p = db.get(Promotion, promo_id)
    if p is None:
        raise HTTPException(404, "Promoción no existe")
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    _commit(db)
    return row(p)


@router.delete("/promotions/{promo_id}", status_code=204)
def delete_promotion(promo_id: int, db: Session = Depends(get_db)) -> None:
    p = db.get(Promotion, promo_id)
    if p:
        db.delete(p)
        _commit(db)


# ------------------------------------------------------------------ merchants y catálogo

@router.get("/catalog-adapters")
def catalog_adapters() -> list[dict]:
    return [{"key": a.key, "label": a.label} for a in ADAPTERS.values()]


@router.get("/merchants")
def list_merchants(db: Session = Depends(get_db)) -> list[dict]:
    out = []
    for m in db.scalars(select(Merchant)):
        d = row(m)
        d.pop("webhook_secret")
        out.append(d)
    return out


@router.put("/merchants/{merchant_id}")
def update_merchant(merchant_id: str, body: MerchantIn, db: Session = Depends(get_db)) -> dict:
    m = db.get(Merchant, merchant_id)
    if m is None:
        raise HTTPException(404, "Merchant no existe")
    data = body.model_dump(exclude_unset=True)
    if "catalog_adapter" in data and data["catalog_adapter"] not in ADAPTERS:
        raise HTTPException(422, "Adaptador desconocido")
    for k, v in data.items():
        setattr(m, k, v)
    _commit(db)
    d = row(m)
    d.pop("webhook_secret")
    return d


@router.post("/merchants/{merchant_id}/sync")
def sync_now(merchant_id: str, db: Session = Depends(get_db)) -> dict:
    try:
        run = sync_merchant(db, merchant_id, "manual")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return row(run)


@router.get("/merchants/{merchant_id}/sync-runs")
def sync_runs(merchant_id: str, limit: int = 20, db: Session = Depends(get_db)) -> list[dict]:
    q = select(SyncRun).where(SyncRun.merchant_id == merchant_id).order_by(SyncRun.id.desc()).limit(limit)
    return [row(r) for r in db.scalars(q)]


@router.get("/products")
def list_products(db: Session = Depends(get_db)) -> list[dict]:
    return [row(p) for p in db.scalars(select(Product).order_by(Product.id))]


@router.get("/categories")
def categories(db: Session = Depends(get_db)) -> list[str]:
    return [c for c in db.scalars(select(distinct(Product.category))) if c]


@router.get("/price-matrix")
def price_matrix(coupon: str | None = None, db: Session = Depends(get_db)) -> dict:
    """Precio final de cada producto en cada país habilitado (vista comparativa)."""
    countries = list(db.scalars(select(Country).where(Country.enabled.is_(True)).order_by(Country.name)))
    by_country = {c.code: price_catalog(db, c.code, coupon, None) for c in countries}
    return {"countries": [{"code": c.code, "name": c.name, "flag": c.flag, "currency": c.currency} for c in countries],
            "catalogs": by_country}


# ------------------------------------------------------------------ registro de cambios

@router.get("/audit")
def audit(entity: str | None = None, entity_id: str | None = None, actor: str | None = None,
          limit: int = Query(default=200, le=1000), db: Session = Depends(get_db)) -> list[dict]:
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if entity:
        q = q.where(AuditLog.entity == entity)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if actor:
        q = q.where(AuditLog.actor.ilike(f"%{actor}%"))
    return [row(a) for a in db.scalars(q)]
