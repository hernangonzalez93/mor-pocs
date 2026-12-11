from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CountryIn(BaseModel):
    name: str | None = None
    flag: str | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    enabled: bool | None = None
    duty_percent: Decimal | None = Field(default=None, ge=0)
    tax_name: str | None = None
    tax_percent: Decimal | None = Field(default=None, ge=0)
    tax_on_duty: bool | None = None
    mor_fee_percent: Decimal | None = Field(default=None, ge=0)
    fixed_fee_per_item: Decimal | None = Field(default=None, ge=0)
    fx_markup_percent: Decimal | None = Field(default=None, ge=0)
    price_ending: str | None = Field(default=None, pattern=r"^(\d{1,4}(\.\d{1,2})?)?$")

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class CountryCreate(CountryIn):
    code: str = Field(min_length=2, max_length=2)
    name: str
    currency: str = Field(min_length=3, max_length=3)


class SimulateIn(BaseModel):
    duty_percent: Decimal | None = Field(default=None, ge=0)
    tax_percent: Decimal | None = Field(default=None, ge=0)
    tax_on_duty: bool | None = None
    mor_fee_percent: Decimal | None = Field(default=None, ge=0)
    fixed_fee_per_item: Decimal | None = Field(default=None, ge=0)
    fx_markup_percent: Decimal | None = Field(default=None, ge=0)
    price_ending: str | None = Field(default=None, pattern=r"^(\d{1,4}(\.\d{1,2})?)?$")
    fx_per_usd: Decimal | None = Field(default=None, gt=0)


class DutyRuleIn(BaseModel):
    duty_percent: Decimal = Field(ge=0)


class FxRateIn(BaseModel):
    per_usd: Decimal = Field(gt=0)
    locked: bool = True


class PromotionIn(BaseModel):
    name: str
    code: str | None = None
    kind: Literal["percent", "fixed"]
    value: Decimal = Field(gt=0)
    currency: str | None = None
    scope: Literal["all", "category", "sku"] = "all"
    scope_value: str | None = None
    countries: list[str] | None = None
    merchant_id: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    active: bool = True
    priority: int = 0
    stackable: bool = False

    @field_validator("code")
    @classmethod
    def _code(cls, v: str | None) -> str | None:
        v = (v or "").strip().upper()
        return v or None

    @field_validator("countries")
    @classmethod
    def _countries(cls, v: list[str] | None) -> list[str] | None:
        v = [c.strip().upper() for c in (v or []) if c.strip()]
        return v or None


class MerchantIn(BaseModel):
    name: str | None = None
    catalog_adapter: str | None = None
    catalog_url: str | None = None
    sync_enabled: bool | None = None
    sync_interval_seconds: int | None = Field(default=None, ge=5)


class QuoteItem(BaseModel):
    sku: str | None = None
    product_id: int | None = None
    quantity: int = Field(default=1, ge=1, le=99)


class QuoteIn(BaseModel):
    country: str
    items: list[QuoteItem] = Field(min_length=1)
    coupon: str | None = None
    merchant_id: str | None = None
