"""Modelo de datos del POC de Checkout."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class MerchantAccount(Base):
    """Cómo quiere cada merchant su checkout: apariencia, métodos de pago, campos, webhooks."""
    __tablename__ = "merchant_accounts"
    __audit_exclude__ = {"secret_key", "webhook_secret"}

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    secret_key: Mapped[str] = mapped_column(String(100), unique=True)       # servidor a servidor
    publishable_key: Mapped[str] = mapped_column(String(100), unique=True)  # navegador (widget)
    allowed_origins: Mapped[list] = mapped_column(JSON, default=list)
    theme: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled_methods: Mapped[list] = mapped_column(JSON, default=list)  # orden = orden de despliegue
    require_phone: Mapped[bool] = mapped_column(Boolean, default=True)
    collect_shipping: Mapped[bool] = mapped_column(Boolean, default=True)
    webhook_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    webhook_secret: Mapped[str | None] = mapped_column(String(200), nullable=True)
    default_success_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    default_cancel_url: Mapped[str | None] = mapped_column(String(500), nullable=True)


class PaymentMethod(Base):
    __tablename__ = "payment_methods"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(30))  # card | wallet | bank_redirect | bank_transfer | instant_qr | cash_voucher
    icon: Mapped[str] = mapped_column(String(16), default="💳")
    description: Mapped[str] = mapped_column(String(300), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class CountryPaymentMethod(Base):
    """Qué métodos existen en cada país (lo decide el MoR; el merchant elige dentro de estos)."""
    __tablename__ = "country_payment_methods"
    __table_args__ = (UniqueConstraint("country", "method_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    country: Mapped[str] = mapped_column(String(2))
    method_code: Mapped[str] = mapped_column(ForeignKey("payment_methods.code", ondelete="CASCADE"))


class CountryCheckoutConfig(Base):
    """Formato de dirección, teléfono e identificación fiscal por país."""
    __tablename__ = "country_checkout_configs"

    country: Mapped[str] = mapped_column(String(2), primary_key=True)
    phone_prefix: Mapped[str] = mapped_column(String(6))
    phone_digits_min: Mapped[int] = mapped_column(Integer)
    phone_digits_max: Mapped[int] = mapped_column(Integer)
    phone_example: Mapped[str] = mapped_column(String(30), default="")
    postal_label: Mapped[str] = mapped_column(String(40), default="Código postal")
    postal_pattern: Mapped[str | None] = mapped_column(String(200), nullable=True)
    postal_required: Mapped[bool] = mapped_column(Boolean, default=False)
    postal_example: Mapped[str] = mapped_column(String(30), default="")
    region_label: Mapped[str] = mapped_column(String(40), default="Región")
    regions: Mapped[list | None] = mapped_column(JSON, nullable=True)  # None = texto libre
    region_required: Mapped[bool] = mapped_column(Boolean, default=True)
    tax_id_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tax_id_pattern: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tax_id_required: Mapped[bool] = mapped_column(Boolean, default=False)
    tax_id_help: Mapped[str] = mapped_column(String(200), default="")
    delivery_min_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    delivery_max_days: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CheckoutSession(Base):
    __tablename__ = "checkout_sessions"
    __audit_exclude__ = {"quote", "updated_at"}

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchant_accounts.id"))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | pending_payment | completed | canceled | expired
    integration: Mapped[str] = mapped_column(String(20), default="api")
    items: Mapped[list] = mapped_column(JSON)
    country: Mapped[str] = mapped_column(String(2))
    currency: Mapped[str] = mapped_column(String(3))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    coupon: Mapped[str | None] = mapped_column(String(50), nullable=True)
    customer: Mapped[dict] = mapped_column(JSON, default=dict)
    shipping_address: Mapped[dict] = mapped_column(JSON, default=dict)
    payment_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    quote: Mapped[dict] = mapped_column(JSON)
    theme_override: Mapped[dict] = mapped_column(JSON, default=dict)
    success_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancel_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("checkout_sessions.id"))
    method: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20))  # approved | declined | pending
    provider_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)  # nunca datos completos de tarjeta
    failure_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"
    __audited__ = False

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(50), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    action: Mapped[str] = mapped_column(String(10))
    changes: Mapped[dict] = mapped_column(JSON)
