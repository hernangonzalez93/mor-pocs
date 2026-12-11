"""Proveedores de pago (simulados).

En producción cada método se enruta a un PSP real (Adyen, dLocal, Stripe, Mercado Pago,
EBANX...). Aquí todos son simulados pero respetan la misma interfaz, por lo que
reemplazar uno por un PSP real es implementar `charge` en una clase nueva y
registrarla en ROUTING.

Tarjetas de prueba:
    4242 4242 4242 4242  aprobada
    4000 0000 0000 0002  rechazada (genérica)
    4000 0000 0000 9995  rechazada (fondos insuficientes)
"""
from __future__ import annotations

import random
import re
import string
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Protocol


@dataclass
class PaymentResult:
    status: str  # approved | declined | pending
    provider_ref: str | None = None
    message: str = ""
    details: dict = field(default_factory=dict)
    next_action: dict | None = None


class PaymentProvider(Protocol):
    key: str

    def charge(self, *, amount: Decimal, currency: str, method: dict, details: dict, session_id: str) -> PaymentResult: ...


class InvalidPaymentDetails(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("Datos de pago inválidos")
        self.errors = errors


def _ref(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def luhn_ok(number: str) -> bool:
    digits = [int(d) for d in number][::-1]
    total = sum(digits[0::2]) + sum(sum(divmod(d * 2, 10)) for d in digits[1::2])
    return total % 10 == 0


def card_brand(number: str) -> str:
    if number.startswith("4"):
        return "visa"
    if re.match(r"^(5[1-5]|2[2-7])", number):
        return "mastercard"
    if re.match(r"^3[47]", number):
        return "amex"
    return "card"


class MockCardProvider:
    key = "mock_card_psp"
    DECLINES = {"4000000000000002": "Tarjeta rechazada por el banco emisor",
                "4000000000009995": "Fondos insuficientes"}

    def charge(self, *, amount, currency, method, details, session_id) -> PaymentResult:
        number = re.sub(r"\D", "", str(details.get("card_number", "")))
        exp = str(details.get("expiry", "")).strip()
        cvc = re.sub(r"\D", "", str(details.get("cvc", "")))
        errors = {}
        if not (12 <= len(number) <= 19) or not luhn_ok(number):
            errors["card_number"] = "Número de tarjeta inválido"
        m = re.match(r"^(\d{2})\s*/\s*(\d{2})$", exp)
        if not m or not 1 <= int(m.group(1)) <= 12:
            errors["expiry"] = "Usa el formato MM/AA"
        else:
            now = datetime.now(timezone.utc)
            year, month = 2000 + int(m.group(2)), int(m.group(1))
            if (year, month) < (now.year, now.month):
                errors["expiry"] = "La tarjeta está vencida"
        if len(cvc) not in (3, 4):
            errors["cvc"] = "CVC inválido"
        if not str(details.get("holder", "")).strip():
            errors["holder"] = "Indica el nombre del titular"
        if errors:
            raise InvalidPaymentDetails(errors)
        safe = {"brand": card_brand(number), "last4": number[-4:]}  # nunca guardamos el PAN
        if number in self.DECLINES:
            return PaymentResult("declined", _ref("ch"), self.DECLINES[number], safe)
        return PaymentResult("approved", _ref("ch"), "Pago aprobado", safe)


class MockAlternativeProvider:
    """Wallets, redirecciones bancarias, transferencias, QR y vouchers en efectivo."""
    key = "mock_apm_psp"

    def charge(self, *, amount, currency, method, details, session_id) -> PaymentResult:
        kind = method["kind"]
        if kind in ("wallet", "bank_redirect"):
            return PaymentResult("approved", _ref("apm"), f"Pago aprobado con {method['name']}", {"method": method["code"]})
        code = "".join(random.choices(string.digits, k=14))
        if kind == "instant_qr":
            action = {"type": "qr", "payload": f"00020126{code}5204000053039865802BR5913MOR-POC-DEMO",
                      "instructions": "Escanea el QR desde la app de tu banco. El pago se confirma en segundos."}
        elif kind == "bank_transfer":
            action = {"type": "bank_transfer", "clabe": f"6461801{code[:11]}", "reference": code[:7],
                      "instructions": "Transfiere el monto exacto a la CLABE indicada usando la referencia."}
        else:
            action = {"type": "voucher", "reference": code,
                      "instructions": f"Presenta este código en un punto de pago {method['name']}. Vence en 72 h."}
        return PaymentResult("pending", _ref("apm"), "Esperando pago", {"method": method["code"]}, action)


_CARD = MockCardProvider()
_APM = MockAlternativeProvider()
ROUTING: dict[str, PaymentProvider] = {"card": _CARD}  # por tipo de método; el resto va a _APM


def provider_for(method: dict) -> PaymentProvider:
    return ROUTING.get(method["kind"], _APM)
