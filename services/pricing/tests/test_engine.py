"""Pruebas del motor de precios (no necesitan base de datos)."""
from decimal import Decimal as D

from app.engine import CountryRules, ItemInput, PricingContext, PromotionRule, compute_unit, quote_lines
from app.engine.pipeline import DEFAULT_STEPS, LineState

RATES = {"USD": D("1"), "CLP": D("940"), "EUR": D("0.92")}


def fx(amount, src, dst):
    return amount / RATES[src] * RATES[dst]


CL = CountryRules(code="CL", currency="CLP", duty_percent=D("6"), tax_percent=D("19"), tax_name="IVA",
                  tax_on_duty=True, mor_fee_percent=D("4"), fixed_fee_per_item=D("500"),
                  fx_markup_percent=D("0"), duty_overrides={"electronics": D("0")})
JACKET = ItemInput(sku="J1", name="Chaqueta", unit_price=D("100"), currency="USD", category="apparel")


def test_full_breakdown_chile():
    unit = compute_unit(JACKET, PricingContext(rules=CL, fx=fx))
    # 100 USD -> 94.000 CLP; arancel 6% = 5.640; IVA 19% sobre 99.640 = 18.931,6
    assert unit.goods == D("94000")
    assert unit.duty == D("5640")
    assert unit.tax == D("18932")
    # fee 4% de 118.571,6 = 4.742,864 + 500 fijo
    assert unit.fees == D("5243")
    assert unit.unit_total == unit.goods + unit.duty + unit.tax + unit.fees
    assert unit.unit_total == unit.list_price  # sin promociones


def test_category_duty_override():
    watch = ItemInput(sku="W1", name="Reloj", unit_price=D("100"), currency="USD", category="electronics")
    assert compute_unit(watch, PricingContext(rules=CL, fx=fx)).duty == 0


def test_tax_not_on_duty():
    rules = CountryRules(code="XX", currency="USD", duty_percent=D("10"), tax_percent=D("10"), tax_on_duty=False)
    unit = compute_unit(JACKET, PricingContext(rules=rules, fx=fx))
    assert unit.tax == D("10.00")


def test_best_exclusive_promo_plus_stackable():
    promos = [
        PromotionRule(id=1, name="10%", kind="percent", value=D("10")),
        PromotionRule(id=2, name="15% cupón", kind="percent", value=D("15"), code="X"),
        PromotionRule(id=3, name="5 USD", kind="fixed", value=D("5"), currency="USD", stackable=True),
    ]
    rules = CountryRules(code="US", currency="USD")
    unit = compute_unit(JACKET, PricingContext(rules=rules, fx=fx, promotions=promos))
    assert [p["id"] for p in unit.promotions] == [2, 3] or {p["id"] for p in unit.promotions} == {2, 3}
    assert unit.unit_total == D("80.00")
    assert unit.list_price == D("100.00")
    assert unit.savings == D("20.00")


def test_promo_scope_does_not_match_other_category():
    promo = PromotionRule(id=1, name="ropa", kind="percent", value=D("50"), scope="category", scope_value="footwear")
    unit = compute_unit(JACKET, PricingContext(rules=CountryRules(code="US", currency="USD"), fx=fx, promotions=[promo]))
    assert unit.promotions == []


def test_discount_never_negative():
    promo = PromotionRule(id=1, name="enorme", kind="fixed", value=D("500"), currency="USD")
    unit = compute_unit(JACKET, PricingContext(rules=CountryRules(code="US", currency="USD"), fx=fx, promotions=[promo]))
    assert unit.unit_total == D("0.00")


def test_fx_markup_and_eur_rounding():
    rules = CountryRules(code="ES", currency="EUR", fx_markup_percent=D("1"))
    unit = compute_unit(JACKET, PricingContext(rules=rules, fx=fx))
    assert unit.goods == D("92.92")


def test_quote_is_sum_of_lines():
    ctx = PricingContext(rules=CL, fx=fx)
    q = quote_lines([(JACKET, 2)], ctx)
    unit = compute_unit(JACKET, ctx)
    assert q["totals"]["total"] == unit.unit_total * 2
    assert q["currency"] == "CLP"


def test_charm_price_endings():
    from app.engine.pipeline import charm_price
    assert charm_price(D("135565"), "990") == D("135990")
    assert charm_price(D("135990"), "990") == D("135990")
    assert charm_price(D("875.04"), "0.99") == D("875.99")
    assert charm_price(D("2893.40"), "9.00") == D("2899.00")
    assert charm_price(D("12.10"), "0.00") == D("13.00")


def test_price_ending_step_adds_rounding_component():
    from dataclasses import replace
    rules = replace(CL, price_ending="990")
    unit = compute_unit(JACKET, PricingContext(rules=rules, fx=fx))
    assert unit.unit_total % 1000 == 990
    assert unit.extras["rounding"] > 0
    assert unit.unit_total == unit.goods + unit.duty + unit.tax + unit.fees + unit.extras["rounding"]


def test_custom_step_extends_pipeline():
    class EcoFee:
        name = "eco_fee"

        def apply(self, line: LineState, ctx: PricingContext) -> None:
            line.extras["eco_fee"] = D("100")

    unit = compute_unit(JACKET, PricingContext(rules=CL, fx=fx), steps=[*DEFAULT_STEPS, EcoFee()])
    base = compute_unit(JACKET, PricingContext(rules=CL, fx=fx))
    assert unit.unit_total == base.unit_total + 100
    assert unit.to_dict()["breakdown"]["eco_fee"] == D("100")
