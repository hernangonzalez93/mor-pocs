"""Puente entre la base de datos y el motor de precios (que es puro)."""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import utcnow
from .engine import CountryRules, ItemInput, PricingContext, PromotionRule, compute_unit, quote_lines
from .fx import MissingRate, converter
from .models import AuditLog, Country, DutyRule, Product, Promotion


def load_rules(db: Session, code: str) -> CountryRules:
    country = db.get(Country, code.upper())
    if country is None or not country.enabled:
        raise HTTPException(404, f"País {code} no disponible")
    overrides = {r.category: r.duty_percent
                 for r in db.scalars(select(DutyRule).where(DutyRule.country_code == country.code))}
    return CountryRules(
        code=country.code, currency=country.currency, duty_percent=country.duty_percent,
        tax_percent=country.tax_percent, tax_name=country.tax_name, tax_on_duty=country.tax_on_duty,
        mor_fee_percent=country.mor_fee_percent, fixed_fee_per_item=country.fixed_fee_per_item,
        fx_markup_percent=country.fx_markup_percent, duty_overrides=overrides,
        price_ending=country.price_ending or None,
    )


def _promo_is_live(p: Promotion, now: datetime, country: str, merchant_id: str | None) -> bool:
    return (
        p.active
        and (p.starts_at is None or p.starts_at <= now)
        and (p.ends_at is None or now < p.ends_at)
        and (not p.countries or country in [c.upper() for c in p.countries])
        and (p.merchant_id is None or merchant_id is None or p.merchant_id == merchant_id)
    )


def load_promotions(db: Session, country: str, merchant_id: str | None, coupon: str | None):
    """Devuelve (promociones aplicables, info del cupón)."""
    now = utcnow()
    coupon_norm = (coupon or "").strip().upper() or None
    rules, coupon_info = [], None
    if coupon_norm:
        coupon_info = {"code": coupon_norm, "status": "invalid", "promotion": None}
    for p in db.scalars(select(Promotion)):
        if p.code and (not coupon_norm or p.code.upper() != coupon_norm):
            continue
        if not _promo_is_live(p, now, country, merchant_id):
            continue
        if p.code:
            coupon_info = {"code": coupon_norm, "status": "valid", "promotion": p.name}
        rules.append(PromotionRule(
            id=p.id, name=p.name, kind=p.kind, value=p.value, scope=p.scope, scope_value=p.scope_value,
            code=p.code, currency=p.currency, priority=p.priority, stackable=p.stackable,
        ))
    return rules, coupon_info


def context_for(db: Session, country: str, merchant_id: str | None, coupon: str | None):
    rules = load_rules(db, country)
    promos, coupon_info = load_promotions(db, rules.code, merchant_id, coupon)
    return PricingContext(rules=rules, fx=converter(db), promotions=promos), coupon_info


def to_item(p: Product) -> ItemInput:
    return ItemInput(sku=p.sku, name=p.name, unit_price=p.base_price, currency=p.currency,
                     category=p.category, product_id=p.id)


def _finish_coupon(coupon_info: dict | None, used: bool) -> dict | None:
    if coupon_info and coupon_info["status"] == "valid" and not used:
        coupon_info["status"] = "not_applicable"
    return coupon_info


def price_catalog(db: Session, country: str, coupon: str | None, merchant_id: str | None) -> dict:
    ctx, coupon_info = context_for(db, country, merchant_id, coupon)
    q = select(Product).where(Product.active.is_(True)).order_by(Product.id)
    if merchant_id:
        q = q.where(Product.merchant_id == merchant_id)
    products, coupon_used = [], False
    try:
        for p in db.scalars(q):
            unit = compute_unit(to_item(p), ctx)
            coupon_used |= any(pr["code"] for pr in unit.promotions)
            products.append({
                "id": p.id, "merchant_id": p.merchant_id, "sku": p.sku, "name": p.name,
                "description": p.description, "category": p.category, "image_url": p.image_url,
                "base_price": p.base_price, "base_currency": p.currency, "price": unit.to_dict(),
            })
    except MissingRate as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"country": ctx.rules.code, "currency": ctx.rules.currency, "tax_name": ctx.rules.tax_name,
            "coupon": _finish_coupon(coupon_info, coupon_used), "products": products}


def simulate(db: Session, country: str, overrides: dict, fx_per_usd: Decimal | None) -> dict:
    """'¿Qué pasa si…?': precios actuales vs. precios con otra configuración, sin guardar nada."""
    current_ctx, _ = context_for(db, country, None, None)
    rules = replace(current_ctx.rules, **overrides)
    base_fx, cur = current_ctx.fx, rules.currency

    def fx(amount: Decimal, src: str, dst: str) -> Decimal:
        if not fx_per_usd or src == dst:
            return base_fx(amount, src, dst)
        usd = amount if src == "USD" else (amount / fx_per_usd if src == cur else base_fx(amount, src, "USD"))
        return usd if dst == "USD" else (usd * fx_per_usd if dst == cur else base_fx(usd, "USD", dst))

    sim_ctx = PricingContext(rules=rules, fx=fx, promotions=current_ctx.promotions)
    rows = []
    sums = {k: Decimal(0) for k in ("now_total", "sim_total", "now_fees", "sim_fees", "now_tax", "sim_tax",
                                    "now_duty", "sim_duty")}
    for p in db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.id)):
        now, sim = compute_unit(to_item(p), current_ctx), compute_unit(to_item(p), sim_ctx)
        rows.append({"sku": p.sku, "name": p.name, "category": p.category, "now": now.unit_total,
                     "sim": sim.unit_total, "diff": sim.unit_total - now.unit_total,
                     "diff_pct": ((sim.unit_total - now.unit_total) / now.unit_total * 100) if now.unit_total else 0,
                     "now_breakdown": now.to_dict()["breakdown"], "sim_breakdown": sim.to_dict()["breakdown"]})
        for key, attr in (("total", "unit_total"), ("fees", "fees"), ("tax", "tax"), ("duty", "duty")):
            sums[f"now_{key}"] += getattr(now, attr)
            sums[f"sim_{key}"] += getattr(sim, attr)
    pct = (sums["sim_total"] - sums["now_total"]) / sums["now_total"] * 100 if sums["now_total"] else 0
    return {"country": rules.code, "currency": cur, "products": rows, "summary": {**sums, "total_diff_pct": pct}}


def price_trends(db: Session) -> dict:
    """Historial de precios por producto, reconstruido desde el registro de cambios."""
    points: dict[str, list] = {}
    q = select(AuditLog).where(AuditLog.entity == "products").order_by(AuditLog.id)
    for a in db.scalars(q):
        change = (a.changes or {}).get("base_price")
        if change and change[1] is not None:
            points.setdefault(a.entity_id, []).append({"at": a.at, "price": change[1]})
    out = {}
    for pid, pts in points.items():
        info = {"points": pts[-20:], "last_change_pct": None, "last_change_at": None}
        if len(pts) >= 2:
            prev, last = Decimal(pts[-2]["price"]), Decimal(pts[-1]["price"])
            info["last_change_pct"] = ((last - prev) / prev * 100).quantize(Decimal("0.1")) if prev else None
            info["last_change_at"] = pts[-1]["at"]
        out[pid] = info
    return out


def build_quote(db: Session, country: str, items: list[dict], coupon: str | None, merchant_id: str | None) -> dict:
    ctx, coupon_info = context_for(db, country, merchant_id, coupon)
    resolved, errors = [], []
    for it in items:
        q = select(Product).where(Product.active.is_(True))
        if it.get("product_id"):
            q = q.where(Product.id == it["product_id"])
        else:
            q = q.where(Product.sku == it.get("sku"))
            if merchant_id:
                q = q.where(Product.merchant_id == merchant_id)
        product = db.scalars(q).first()
        if product is None:
            errors.append({"item": it, "error": "Producto no encontrado o inactivo"})
            continue
        resolved.append((to_item(product), int(it.get("quantity", 1))))
    if errors:
        raise HTTPException(422, {"message": "Ítems inválidos", "errors": errors})
    try:
        result = quote_lines(resolved, ctx)
    except MissingRate as exc:
        raise HTTPException(422, str(exc)) from exc
    used = any(pr["code"] for line in result["lines"] for pr in line["unit"]["promotions"])
    now = utcnow()
    return {
        "quote_id": f"qt_{uuid.uuid4().hex[:16]}", "country": ctx.rules.code, "tax_name": ctx.rules.tax_name,
        "merchant_id": merchant_id, "coupon": _finish_coupon(coupon_info, used),
        "created_at": now, "expires_at": now + timedelta(minutes=settings.quote_ttl_minutes), **result,
    }
