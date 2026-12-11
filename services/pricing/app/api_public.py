"""API pública: la usa la tienda (comprador final) y el servicio de checkout."""
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog.sync import run_in_background
from .config import settings
from .db import get_db
from .models import Country, Merchant
from .pricing_service import build_quote, price_catalog, price_trends
from .schemas import QuoteIn

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/public-config")
def public_config() -> dict:
    return {"checkout_url": settings.checkout_public_url, "publishable_key": settings.store_publishable_key}


@router.get("/storefront/countries")
def storefront_countries(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Country).where(Country.enabled.is_(True)).order_by(Country.name))
    return [{"code": c.code, "name": c.name, "flag": c.flag, "currency": c.currency, "tax_name": c.tax_name}
            for c in rows]


@router.get("/catalog")
def catalog(country: str, coupon: str | None = None, merchant_id: str | None = None,
            db: Session = Depends(get_db)) -> dict:
    """Catálogo con precios finales (todo incluido) en la moneda del país elegido."""
    return price_catalog(db, country, coupon, merchant_id)


@router.get("/price-trends")
def trends(db: Session = Depends(get_db)) -> dict:
    """Historial de precio base por producto (id -> puntos y último cambio %)."""
    return price_trends(db)


@router.post("/quote")
def quote(body: QuoteIn, db: Session = Depends(get_db)) -> dict:
    """Cotización de un carrito: líneas, desglose y totales. La usa el checkout."""
    items = [i.model_dump() for i in body.items]
    return build_quote(db, body.country, items, body.coupon, body.merchant_id)


@router.post("/webhooks/catalog/{merchant_id}", status_code=202)
def catalog_webhook(merchant_id: str, background: BackgroundTasks, db: Session = Depends(get_db),
                    x_webhook_secret: str = Header(default="")) -> dict:
    """Push del merchant: 'mi catálogo cambió'. Dispara una sincronización inmediata."""
    merchant = db.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(404, "Merchant no existe")
    if x_webhook_secret != merchant.webhook_secret:
        raise HTTPException(401, "Secreto inválido")
    background.add_task(run_in_background, merchant_id, "webhook")
    return {"accepted": True}
