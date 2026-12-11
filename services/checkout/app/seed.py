"""Datos iniciales: métodos de pago por país, formatos de dirección y el merchant de ejemplo."""
from sqlalchemy.orm import Session

from .audit import current_actor
from .config import settings
from .models import CountryCheckoutConfig, CountryPaymentMethod, MerchantAccount, PaymentMethod

METHODS = [
    # code, name, kind, icon, description
    ("card", "Tarjeta de crédito o débito", "card", "💳", "Visa, Mastercard, Amex"),
    ("paypal", "PayPal", "wallet", "🅿️", "Paga con tu cuenta PayPal"),
    ("apple_pay", "Apple Pay", "wallet", "", "Paga con Face ID / Touch ID"),
    ("webpay", "Webpay", "bank_redirect", "🏦", "Débito o crédito vía Transbank"),
    ("mach", "MACH", "wallet", "📱", "Paga con tu app MACH"),
    ("oxxo", "OXXO", "cash_voucher", "🏪", "Paga en efectivo en cualquier OXXO"),
    ("spei", "SPEI", "bank_transfer", "🏦", "Transferencia bancaria inmediata"),
    ("pix", "Pix", "instant_qr", "⚡", "Pago instantáneo con QR"),
    ("boleto", "Boleto bancário", "cash_voucher", "🧾", "Paga en lotéricas o banco"),
    ("pse", "PSE", "bank_redirect", "🏦", "Débito desde tu cuenta bancaria"),
    ("nequi", "Nequi", "wallet", "📱", "Paga con tu app Nequi"),
    ("yape", "Yape", "wallet", "📱", "Paga con tu app Yape"),
    ("pagoefectivo", "PagoEfectivo", "cash_voucher", "🏪", "Paga en agentes y bancas"),
    ("bizum", "Bizum", "wallet", "📱", "Paga con tu móvil"),
]

COUNTRY_METHODS = {
    "US": ["card", "paypal", "apple_pay"],
    "CL": ["card", "webpay", "mach", "paypal"],
    "MX": ["card", "oxxo", "spei", "paypal"],
    "BR": ["card", "pix", "boleto"],
    "CO": ["card", "pse", "nequi"],
    "PE": ["card", "yape", "pagoefectivo"],
    "ES": ["card", "bizum", "paypal", "apple_pay"],
    "GB": ["card", "paypal", "apple_pay"],
}

L = lambda s: s.split("|")  # noqa: E731
COUNTRY_FORMS = [
    dict(country="CL", phone_prefix="+56", phone_digits_min=9, phone_digits_max=9, phone_example="912345678",
         postal_label="Código postal", postal_pattern=r"^\d{7}$", postal_required=False, postal_example="8320000",
         region_label="Región", regions=L("Arica y Parinacota|Tarapacá|Antofagasta|Atacama|Coquimbo|Valparaíso|Metropolitana|O'Higgins|Maule|Ñuble|Biobío|Araucanía|Los Ríos|Los Lagos|Aysén|Magallanes"),
         tax_id_label="RUT", tax_id_pattern=r"^\d{7,8}-?[\dkK]$", tax_id_required=False, tax_id_help="Opcional, para tu boleta"),
    dict(country="MX", phone_prefix="+52", phone_digits_min=10, phone_digits_max=10, phone_example="5512345678",
         postal_label="Código postal", postal_pattern=r"^\d{5}$", postal_required=True, postal_example="06600",
         region_label="Estado", regions=L("Aguascalientes|Baja California|Baja California Sur|Campeche|Chiapas|Chihuahua|Ciudad de México|Coahuila|Colima|Durango|Estado de México|Guanajuato|Guerrero|Hidalgo|Jalisco|Michoacán|Morelos|Nayarit|Nuevo León|Oaxaca|Puebla|Querétaro|Quintana Roo|San Luis Potosí|Sinaloa|Sonora|Tabasco|Tamaulipas|Tlaxcala|Veracruz|Yucatán|Zacatecas"),
         tax_id_label="RFC", tax_id_pattern=r"^[A-Za-z&Ññ]{3,4}\d{6}[A-Za-z0-9]{3}$", tax_id_required=False, tax_id_help="Opcional, para factura"),
    dict(country="BR", phone_prefix="+55", phone_digits_min=10, phone_digits_max=11, phone_example="11987654321",
         postal_label="CEP", postal_pattern=r"^\d{5}-?\d{3}$", postal_required=True, postal_example="01310-100",
         region_label="Estado (UF)", regions=L("AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO"),
         tax_id_label="CPF", tax_id_pattern=r"^\d{3}\.?\d{3}\.?\d{3}-?\d{2}$", tax_id_required=True, tax_id_help="Obligatorio para importaciones en Brasil"),
    dict(country="CO", phone_prefix="+57", phone_digits_min=10, phone_digits_max=10, phone_example="3001234567",
         postal_label="Código postal", postal_pattern=r"^\d{6}$", postal_required=False, postal_example="110111",
         region_label="Departamento", regions=L("Amazonas|Antioquia|Arauca|Atlántico|Bogotá D.C.|Bolívar|Boyacá|Caldas|Caquetá|Casanare|Cauca|Cesar|Chocó|Córdoba|Cundinamarca|Guainía|Guaviare|Huila|La Guajira|Magdalena|Meta|Nariño|Norte de Santander|Putumayo|Quindío|Risaralda|San Andrés|Santander|Sucre|Tolima|Valle del Cauca|Vaupés|Vichada"),
         tax_id_label="Cédula", tax_id_pattern=r"^\d{6,10}$", tax_id_required=False, tax_id_help="Opcional"),
    dict(country="PE", phone_prefix="+51", phone_digits_min=9, phone_digits_max=9, phone_example="987654321",
         postal_label="Código postal", postal_pattern=r"^\d{5}$", postal_required=False, postal_example="15001",
         region_label="Departamento", regions=L("Amazonas|Áncash|Apurímac|Arequipa|Ayacucho|Cajamarca|Callao|Cusco|Huancavelica|Huánuco|Ica|Junín|La Libertad|Lambayeque|Lima|Loreto|Madre de Dios|Moquegua|Pasco|Piura|Puno|San Martín|Tacna|Tumbes|Ucayali"),
         tax_id_label="DNI", tax_id_pattern=r"^\d{8}$", tax_id_required=False, tax_id_help="Opcional"),
    dict(country="ES", phone_prefix="+34", phone_digits_min=9, phone_digits_max=9, phone_example="612345678",
         postal_label="Código postal", postal_pattern=r"^\d{5}$", postal_required=True, postal_example="28013",
         region_label="Provincia", regions=None,
         tax_id_label="NIF / NIE", tax_id_pattern=r"^[XYZxyz\d]\d{7}[A-Za-z]$", tax_id_required=False, tax_id_help="Opcional"),
    dict(country="GB", phone_prefix="+44", phone_digits_min=10, phone_digits_max=10, phone_example="7911123456",
         postal_label="Postcode", postal_pattern=r"^[A-Za-z]{1,2}\d[A-Za-z\d]?\s?\d[A-Za-z]{2}$", postal_required=True,
         postal_example="SW1A 1AA", region_label="County", regions=None, region_required=False,
         tax_id_label=None, tax_id_pattern=None, tax_id_required=False),
    dict(country="US", phone_prefix="+1", phone_digits_min=10, phone_digits_max=10, phone_example="2025550123",
         postal_label="ZIP code", postal_pattern=r"^\d{5}(-\d{4})?$", postal_required=True, postal_example="94105",
         region_label="State", regions=L("AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY"),
         tax_id_label=None, tax_id_pattern=None, tax_id_required=False),
]

DEFAULT_THEME = {
    "primary_color": "#4f46e5", "background_color": "#ffffff", "text_color": "#0f172a",
    "border_radius": 10, "font_family": "Inter, system-ui, sans-serif", "logo_url": None,
    "display_name": None, "button_label": "Pagar", "layout": "two_columns",
}


# Plazos de entrega estimados (días hábiles) por país, para mostrar fechas al comprador.
DELIVERY_DAYS = {"US": (4, 7), "CL": (6, 10), "MX": (5, 9), "BR": (10, 18), "CO": (7, 12),
                 "PE": (8, 13), "ES": (5, 8), "GB": (4, 7)}


def backfill(db: Session) -> None:
    """Completa valores de funciones nuevas en bases ya existentes (solo donde están vacíos)."""
    token = current_actor.set("system:migration")
    try:
        for code, (lo, hi) in DELIVERY_DAYS.items():
            cfg = db.get(CountryCheckoutConfig, code)
            if cfg is not None and cfg.delivery_min_days is None:
                cfg.delivery_min_days, cfg.delivery_max_days = lo, hi
        db.commit()
    finally:
        current_actor.reset(token)


def seed(db: Session) -> None:
    if db.get(MerchantAccount, "andes-outdoor"):
        return
    token = current_actor.set("system:seed")
    try:
        for code, name, kind, icon, desc in METHODS:
            db.add(PaymentMethod(code=code, name=name, kind=kind, icon=icon, description=desc))
        db.flush()
        for country, methods in COUNTRY_METHODS.items():
            for m in methods:
                db.add(CountryPaymentMethod(country=country, method_code=m))
        for form in COUNTRY_FORMS:
            db.add(CountryCheckoutConfig(**form))
        db.add(MerchantAccount(
            id="andes-outdoor", name="Andes Outdoor", secret_key="sk_test_andes", publishable_key="pk_test_andes",
            allowed_origins=["http://localhost:7002", "http://localhost:7004", "http://127.0.0.1:7004"],
            theme={"primary_color": "#14532d", "display_name": "Andes Outdoor", "button_label": "Pagar ahora"},
            # El merchant decide qué métodos ofrece (aquí no quiere MACH ni Apple Pay).
            enabled_methods=["card", "paypal", "webpay", "oxxo", "spei", "pix", "boleto", "pse", "nequi",
                             "yape", "pagoefectivo", "bizum"],
            require_phone=True, collect_shipping=True,
            webhook_url=settings.merchant_webhook_url, webhook_secret="whsec_orders_andes",
        ))
        db.commit()
    finally:
        current_actor.reset(token)
