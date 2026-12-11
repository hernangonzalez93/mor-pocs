from decimal import ROUND_HALF_UP, Decimal

# Monedas que en la práctica se cobran sin decimales.
ZERO_DECIMAL_CURRENCIES = {"CLP", "COP", "JPY", "KRW", "PYG", "ISK", "VND", "HUF"}


def decimals_for(currency: str) -> int:
    return 0 if currency.upper() in ZERO_DECIMAL_CURRENCIES else 2


def money(amount: Decimal, currency: str) -> Decimal:
    quantum = Decimal(1).scaleb(-decimals_for(currency))
    return Decimal(amount).quantize(quantum, rounding=ROUND_HALF_UP)
