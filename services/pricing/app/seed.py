"""Datos iniciales de demostración. Las tasas e impuestos son APROXIMADOS, solo para el POC."""
from decimal import Decimal as D

from sqlalchemy.orm import Session

from .audit import current_actor
from .config import settings
from .fx import STATIC_RATES
from .models import Country, DutyRule, FxRate, Merchant, Promotion

COUNTRIES = [
    # code, name, flag, currency, duty%, tax name, tax%, tax_on_duty, fee%, fixed fee, fx markup%
    ("US", "Estados Unidos", "🇺🇸", "USD", "0", "Sales tax", "0", False, "3.5", "0", "0"),
    ("CL", "Chile", "🇨🇱", "CLP", "6", "IVA", "19", True, "4", "500", "1.5"),
    ("MX", "México", "🇲🇽", "MXN", "15", "IVA", "16", True, "4", "10", "1.5"),
    ("BR", "Brasil", "🇧🇷", "BRL", "20", "ICMS", "17", True, "4.5", "3", "2"),
    ("CO", "Colombia", "🇨🇴", "COP", "10", "IVA", "19", True, "4", "2000", "1.5"),
    ("PE", "Perú", "🇵🇪", "PEN", "4", "IGV", "18", True, "4", "2", "1.5"),
    ("ES", "España", "🇪🇸", "EUR", "4", "IVA", "21", True, "3.5", "0.5", "1"),
    ("GB", "Reino Unido", "🇬🇧", "GBP", "4", "VAT", "20", True, "3.5", "0.5", "1"),
]

DUTY_RULES = [
    ("CL", "electronics", "0"), ("MX", "apparel", "20"), ("MX", "footwear", "25"),
    ("BR", "electronics", "25"), ("ES", "apparel", "12"), ("GB", "footwear", "8"),
]


# Terminaciones de precio habituales en cada mercado (precio psicológico).
PRICE_ENDINGS = {"US": "0.99", "CL": "990", "MX": "9.00", "BR": "0.90", "CO": "900",
                 "PE": "0.90", "ES": "0.95", "GB": "0.99"}


def backfill(db: Session) -> None:
    """Completa valores de funciones nuevas en bases ya existentes (solo donde están vacíos)."""
    token = current_actor.set("system:migration")
    try:
        for code, ending in PRICE_ENDINGS.items():
            c = db.get(Country, code)
            if c is not None and c.price_ending is None:
                c.price_ending = ending
        db.commit()
    finally:
        current_actor.reset(token)


def seed(db: Session) -> None:
    if db.get(Merchant, "andes-outdoor"):
        return
    token = current_actor.set("system:seed")
    try:
        for code, name, flag, cur, duty, tax_name, tax, on_duty, fee, fixed, markup in COUNTRIES:
            db.add(Country(code=code, name=name, flag=flag, currency=cur, duty_percent=D(duty),
                           tax_name=tax_name, tax_percent=D(tax), tax_on_duty=on_duty,
                           mor_fee_percent=D(fee), fixed_fee_per_item=D(fixed), fx_markup_percent=D(markup)))
        db.flush()
        for country, category, duty in DUTY_RULES:
            db.add(DutyRule(country_code=country, category=category, duty_percent=D(duty)))
        for cur, rate in STATIC_RATES.items():
            db.add(FxRate(currency=cur, per_usd=D(rate), source="static"))
        db.add(Merchant(id="andes-outdoor", name="Andes Outdoor", base_currency="USD",
                        catalog_adapter="jsonld_html", catalog_url=settings.merchant_catalog_url,
                        sync_enabled=True, sync_interval_seconds=30, webhook_secret="whsec_catalog_andes"))
        db.add(Promotion(name="Temporada de montaña: 10% en ropa", kind="percent", value=D("10"),
                         scope="category", scope_value="apparel", priority=1))
        db.add(Promotion(name="Cupón bienvenida 15%", code="BIENVENIDO15", kind="percent", value=D("15"),
                         scope="all", priority=2))
        db.add(Promotion(name="US$ 20 off en carpas (solo Chile y Perú)", kind="fixed", value=D("20"),
                         currency="USD", scope="category", scope_value="equipment", countries=["CL", "PE"],
                         stackable=True, priority=0))
        db.commit()
    finally:
        current_actor.reset(token)
