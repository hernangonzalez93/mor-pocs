"""Motor de precios: funciones puras, sin base de datos (fácil de testear y extender).

El precio final se arma como una línea de montaje: cada "paso" (PricingStep) toma la
línea y le agrega algo. Orden por defecto:

    1. PromotionStep  descuentos sobre el precio del merchant (moneda de origen)
    2. FxStep         conversión a la moneda del país destino (+ spread)
    3. DutyStep       arancel (por categoría o el del país)
    4. TaxStep        impuesto al consumo (IVA/VAT), opcionalmente sobre valor + arancel
    5. FeeStep        comisión del MoR (%) + fee fijo por ítem

Para agregar un concepto nuevo (p. ej. eco-tasa, seguro, redondeo psicológico) basta
con escribir una clase con `name` y `apply(line, ctx)` e insertarla en la lista.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Callable, Protocol

from .rounding import money

ZERO = Decimal("0")
HUNDRED = Decimal("100")

FxFn = Callable[[Decimal, str, str], Decimal]  # (monto, desde, hacia) -> monto convertido


@dataclass(frozen=True)
class CountryRules:
    code: str
    currency: str
    duty_percent: Decimal = ZERO
    tax_percent: Decimal = ZERO
    tax_name: str = "VAT"
    tax_on_duty: bool = True
    mor_fee_percent: Decimal = ZERO
    fixed_fee_per_item: Decimal = ZERO
    fx_markup_percent: Decimal = ZERO
    duty_overrides: dict[str, Decimal] = field(default_factory=dict)
    price_ending: str | None = None  # "0.99", "990", "9.00"... None/"" = sin terminación

    def duty_percent_for(self, category: str | None) -> Decimal:
        return self.duty_overrides.get(category or "", self.duty_percent)


@dataclass(frozen=True)
class ItemInput:
    sku: str
    name: str
    unit_price: Decimal
    currency: str
    category: str | None = None
    product_id: int | None = None


@dataclass(frozen=True)
class PromotionRule:
    id: int
    name: str
    kind: str  # percent | fixed
    value: Decimal
    scope: str = "all"  # all | category | sku
    scope_value: str | None = None
    code: str | None = None
    currency: str | None = None
    priority: int = 0
    stackable: bool = False

    def matches(self, item: ItemInput) -> bool:
        if self.scope == "all":
            return True
        if self.scope == "category":
            return (item.category or "").lower() == (self.scope_value or "").lower()
        if self.scope == "sku":
            return item.sku == self.scope_value
        return False


@dataclass
class PricingContext:
    rules: CountryRules
    fx: FxFn
    promotions: list[PromotionRule] = field(default_factory=list)


@dataclass
class LineState:
    item: ItemInput
    working_price: Decimal  # moneda del merchant, después de descuentos
    discount_origin: Decimal = ZERO
    fx_rate: Decimal = ZERO
    list_goods: Decimal = ZERO  # valor convertido SIN descuentos
    goods: Decimal = ZERO       # valor convertido CON descuentos
    duty: Decimal = ZERO
    tax: Decimal = ZERO
    fees: Decimal = ZERO
    extras: dict[str, Decimal] = field(default_factory=dict)  # conceptos de pasos personalizados
    applied_promotions: list[dict] = field(default_factory=list)
    details: dict = field(default_factory=dict)


class PricingStep(Protocol):
    name: str

    def apply(self, line: LineState, ctx: PricingContext) -> None: ...


class PromotionStep:
    """Aplica la mejor promoción no acumulable + todas las acumulables."""
    name = "promotions"

    def apply(self, line: LineState, ctx: PricingContext) -> None:
        price = line.working_price
        candidates = []
        for promo in ctx.promotions:
            if not promo.matches(line.item):
                continue
            if promo.kind == "percent":
                amount = price * promo.value / HUNDRED
            elif promo.kind == "fixed":
                amount = ctx.fx(promo.value, promo.currency or line.item.currency, line.item.currency)
            else:
                continue
            candidates.append((promo, min(amount, price)))
        if not candidates:
            return
        exclusive = [c for c in candidates if not c[0].stackable]
        chosen = [c for c in candidates if c[0].stackable]
        if exclusive:
            chosen.append(max(exclusive, key=lambda c: (c[1], c[0].priority)))
        chosen.sort(key=lambda c: -c[0].priority)
        total = ZERO
        for promo, amount in chosen:
            amount = min(amount, price - total)
            if amount <= 0:
                continue
            total += amount
            line.applied_promotions.append({
                "id": promo.id, "name": promo.name, "code": promo.code,
                "kind": promo.kind, "value": promo.value, "amount_origin": amount,
            })
        line.discount_origin = total
        line.working_price = price - total


class FxStep:
    name = "fx"

    def apply(self, line: LineState, ctx: PricingContext) -> None:
        dest = ctx.rules.currency
        base_rate = ctx.fx(Decimal(1), line.item.currency, dest)
        rate = base_rate * (Decimal(1) + ctx.rules.fx_markup_percent / HUNDRED)
        line.fx_rate = rate
        line.list_goods = line.item.unit_price * rate
        line.goods = line.working_price * rate
        line.details["fx"] = {"from": line.item.currency, "to": dest, "base_rate": base_rate,
                              "markup_percent": ctx.rules.fx_markup_percent, "rate": rate}


class DutyStep:
    name = "duty"

    def apply(self, line: LineState, ctx: PricingContext) -> None:
        pct = ctx.rules.duty_percent_for(line.item.category)
        line.duty = line.goods * pct / HUNDRED
        line.details["duty_percent"] = pct


class TaxStep:
    name = "tax"

    def apply(self, line: LineState, ctx: PricingContext) -> None:
        base = line.goods + (line.duty if ctx.rules.tax_on_duty else ZERO)
        line.tax = base * ctx.rules.tax_percent / HUNDRED
        line.details["tax"] = {"name": ctx.rules.tax_name, "percent": ctx.rules.tax_percent,
                               "on_duty": ctx.rules.tax_on_duty}


class FeeStep:
    name = "fees"

    def apply(self, line: LineState, ctx: PricingContext) -> None:
        subtotal = line.goods + line.duty + line.tax
        line.fees = subtotal * ctx.rules.mor_fee_percent / HUNDRED + ctx.rules.fixed_fee_per_item
        line.details["fees"] = {"percent": ctx.rules.mor_fee_percent, "fixed": ctx.rules.fixed_fee_per_item}


def charm_price(total: Decimal, ending: str) -> Decimal:
    """Sube el total al próximo precio "atractivo" con la terminación indicada.

    "990"  -> 135.565 => 135.990     (múltiplos de 1.000 + 990)
    "0.99" -> 875.04  => 875.99      (múltiplos de 1 + 0,99)
    "9.00" -> 2.893,4 => 2.899,00    (múltiplos de 10 + 9)
    Siempre redondea hacia arriba: nunca reduce el ingreso del MoR.
    """
    ending = ending.strip()
    int_part = ending.split(".")[0]
    modulus = Decimal(1) if int_part.strip("0") == "" and "." in ending else Decimal(10) ** len(int_part)
    end = Decimal(ending)
    steps = ((total - end) / modulus).to_integral_value(rounding="ROUND_CEILING")
    return max(steps, ZERO) * modulus + end


class PriceEndingStep:
    """Precio psicológico local: la diferencia se muestra como 'ajuste de precio'."""
    name = "price_ending"

    def apply(self, line: LineState, ctx: PricingContext) -> None:
        if not ctx.rules.price_ending:
            return
        cur = ctx.rules.currency
        parts = [line.goods, line.duty, line.tax, line.fees, *line.extras.values()]
        current = sum((money(p, cur) for p in parts), ZERO)
        target = charm_price(current, ctx.rules.price_ending)
        if target > current:
            line.extras["rounding"] = target - current
        line.details["price_ending"] = ctx.rules.price_ending


DEFAULT_STEPS: list[PricingStep] = [PromotionStep(), FxStep(), DutyStep(), TaxStep(), FeeStep(), PriceEndingStep()]


@dataclass(frozen=True)
class UnitPrice:
    currency: str
    unit_total: Decimal       # lo que paga el comprador por 1 unidad (todo incluido)
    list_price: Decimal       # mismo cálculo sin promociones (para mostrar "antes")
    goods: Decimal
    discount: Decimal         # descuento sobre el valor de la mercadería, en moneda destino
    duty: Decimal
    tax: Decimal
    fees: Decimal
    extras: dict[str, Decimal]
    fx_rate: Decimal
    promotions: list[dict]
    details: dict

    @property
    def savings(self) -> Decimal:
        return self.list_price - self.unit_total

    def to_dict(self) -> dict:
        return {
            "currency": self.currency, "unit_total": self.unit_total, "list_price": self.list_price,
            "savings": self.savings, "fx_rate": self.fx_rate,
            "breakdown": {"goods": self.goods, "discount": self.discount, "duty": self.duty,
                          "tax": self.tax, "fees": self.fees, **self.extras},
            "promotions": self.promotions, "details": self.details,
        }


def _run(item: ItemInput, ctx: PricingContext, steps: list[PricingStep]) -> LineState:
    line = LineState(item=item, working_price=item.unit_price)
    for step in steps:
        step.apply(line, ctx)
    return line


def compute_unit(item: ItemInput, ctx: PricingContext, steps: list[PricingStep] | None = None) -> UnitPrice:
    steps = steps or DEFAULT_STEPS
    cur = ctx.rules.currency
    line = _run(item, ctx, steps)
    base = _run(item, replace(ctx, promotions=[]), steps) if ctx.promotions else line

    def total(state: LineState) -> Decimal:
        parts = [state.goods, state.duty, state.tax, state.fees, *state.extras.values()]
        return sum((money(p, cur) for p in parts), ZERO)

    goods = money(line.goods, cur)
    promos = [{**p, "amount": money(p["amount_origin"] * line.fx_rate, cur)} for p in line.applied_promotions]
    return UnitPrice(
        currency=cur,
        unit_total=total(line),
        list_price=total(base),
        goods=goods,
        discount=money(line.list_goods, cur) - goods,
        duty=money(line.duty, cur),
        tax=money(line.tax, cur),
        fees=money(line.fees, cur),
        extras={k: money(v, cur) for k, v in line.extras.items()},
        fx_rate=line.fx_rate,
        promotions=promos,
        details=line.details,
    )


def quote_lines(items: list[tuple[ItemInput, int]], ctx: PricingContext,
                steps: list[PricingStep] | None = None) -> dict:
    """Cotiza un carrito. Cada línea = precio unitario redondeado x cantidad (suma exacta)."""
    cur = ctx.rules.currency
    lines = []
    keys = ["goods", "discount", "duty", "tax", "fees"]
    totals = {k: ZERO for k in keys}
    totals["total"] = ZERO
    totals["list_total"] = ZERO
    for item, qty in items:
        unit = compute_unit(item, ctx, steps)
        line_totals = {k: getattr(unit, k) * qty for k in keys}
        for k, v in unit.extras.items():
            line_totals[k] = v * qty
            totals.setdefault(k, ZERO)
        line_totals["total"] = unit.unit_total * qty
        line_totals["list_total"] = unit.list_price * qty
        for k, v in line_totals.items():
            totals[k] += v
        lines.append({
            "sku": item.sku, "product_id": item.product_id, "name": item.name, "category": item.category,
            "quantity": qty, "unit": unit.to_dict(), "totals": line_totals,
        })
    totals["savings"] = totals["list_total"] - totals["total"]
    return {"currency": cur, "lines": lines, "totals": totals}
