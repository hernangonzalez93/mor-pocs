"""Modelo de datos del POC de Pricing.

Cada clase es una tabla. Las marcadas con __audited__ = False no generan registros
de auditoría; los campos en __audit_exclude__ se ignoran (ruido o secretos).
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow

Percent = Numeric(9, 4)
Money = Numeric(14, 4)


class Merchant(Base):
    __tablename__ = "merchants"
    __audit_exclude__ = {"last_sync_at", "last_sync_status", "webhook_secret"}

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    base_currency: Mapped[str] = mapped_column(String(3))
    catalog_adapter: Mapped[str] = mapped_column(String(50))  # ver catalog/adapters.py
    catalog_url: Mapped[str] = mapped_column(String(500))
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_interval_seconds: Mapped[int] = mapped_column(Integer, default=30)
    webhook_secret: Mapped[str] = mapped_column(String(200))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(500), nullable=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("merchant_id", "sku"),)
    __audit_exclude__ = {"last_seen_at"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    sku: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    base_price: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Country(Base):
    """Configuración fiscal y comercial por país de destino."""
    __tablename__ = "countries"

    code: Mapped[str] = mapped_column(String(2), primary_key=True)  # ISO 3166-1 alpha-2
    name: Mapped[str] = mapped_column(String(100))
    flag: Mapped[str] = mapped_column(String(16), default="")
    currency: Mapped[str] = mapped_column(String(3))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    duty_percent: Mapped[Decimal] = mapped_column(Percent, default=0)       # arancel por defecto
    tax_name: Mapped[str] = mapped_column(String(30), default="VAT")
    tax_percent: Mapped[Decimal] = mapped_column(Percent, default=0)        # IVA / VAT / GST
    tax_on_duty: Mapped[bool] = mapped_column(Boolean, default=True)        # el impuesto se calcula sobre valor + arancel
    mor_fee_percent: Mapped[Decimal] = mapped_column(Percent, default=0)    # comisión del MoR
    fixed_fee_per_item: Mapped[Decimal] = mapped_column(Money, default=0)   # en moneda local
    fx_markup_percent: Mapped[Decimal] = mapped_column(Percent, default=0)  # spread cambiario
    price_ending: Mapped[str | None] = mapped_column(String(10), nullable=True)  # precio "atractivo": 990, 0.99...


class DutyRule(Base):
    """Arancel específico por categoría (sobrescribe el del país)."""
    __tablename__ = "duty_rules"
    __table_args__ = (UniqueConstraint("country_code", "category"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    country_code: Mapped[str] = mapped_column(ForeignKey("countries.code", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(100))
    duty_percent: Mapped[Decimal] = mapped_column(Percent)


class FxRate(Base):
    """Unidades de la moneda por 1 USD (USD es la moneda pivote)."""
    __tablename__ = "fx_rates"
    __audit_exclude__ = {"updated_at"}

    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    per_usd: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    source: Mapped[str] = mapped_column(String(50), default="static")
    locked: Mapped[bool] = mapped_column(Boolean, default=False)  # True = manual, el proveedor no lo pisa
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Promotion(Base):
    __tablename__ = "promotions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True)  # None = automática
    kind: Mapped[str] = mapped_column(String(20))      # percent | fixed
    value: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)  # solo para "fixed"
    scope: Mapped[str] = mapped_column(String(20), default="all")  # all | category | sku
    scope_value: Mapped[str | None] = mapped_column(String(100), nullable=True)
    countries: Mapped[list | None] = mapped_column(JSON, nullable=True)  # None = todos
    merchant_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    stackable: Mapped[bool] = mapped_column(Boolean, default=False)


class SyncRun(Base):
    __tablename__ = "sync_runs"
    __audited__ = False

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(64))
    trigger: Mapped[str] = mapped_column(String(20))  # schedule | manual | webhook
    status: Mapped[str] = mapped_column(String(20))   # running | success | error
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AuditLog(Base):
    """Registro general de cambios: lo llena audit.py automáticamente."""
    __tablename__ = "audit_log"
    __audited__ = False

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(50), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    action: Mapped[str] = mapped_column(String(10))  # create | update | delete
    changes: Mapped[dict] = mapped_column(JSON)
