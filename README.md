# MoR POCs · Pricing + Checkout

Dos pruebas de concepto para una operación de **Merchant of Record (MoR)**: un merchant
nos entrega su catálogo y nosotros vendemos a compradores de distintos países, cobrando
y pagando por ellos los aranceles (duties), impuestos (taxes) y fees.

- **POC 1 · Pricing**: convierte el catálogo del merchant en precios finales "todo
  incluido" en la moneda de cada país, con promociones, tracking automático de cambios
  de precio y registro de cambios.
- **POC 2 · Checkout**: un checkout multi-país que el merchant puede integrar y
  personalizar de 5 formas: API, página alojada, iframe, widget JS y MCP.

> Analogía: el **Pricing** es la "calculadora de aduana" que, dado un producto y un país,
> dice cuánto debe pagar el comprador. El **Checkout** es la "caja registradora" que
> cobra ese monto con los medios de pago del país. La caja nunca calcula precios: siempre
> le pregunta a la calculadora.

### Documentación

| Documento | Contenido |
|---|---|
| [docs/TOQUES-CREATIVOS.md](docs/TOQUES-CREATIVOS.md) | Las funciones creativas de ambas POC y dónde verlas |
| [docs/TECNOLOGIAS.md](docs/TECNOLOGIAS.md) | Tecnologías, servicios, puertos y principios de diseño |
| [docs/POC-1-PRICING.md](docs/POC-1-PRICING.md) | Pricing en detalle: motor de precios, conexión con la web del merchant y actualización de precios |
| [docs/POC-2-CHECKOUT.md](docs/POC-2-CHECKOUT.md) | Checkout en detalle: guía de cada integración (redirect, widget, iframe, API, MCP) y webhooks |
| [docs/URLS.md](docs/URLS.md) | Todas las URLs: pantallas, APIs, MCP, documentación y repositorio |

---

## 1. Levantarlo

Requisitos: Docker Desktop y Git.

```powershell
git clone https://github.com/hernangonzalez93/mor-pocs.git
cd mor-pocs
```

```powershell
docker compose up -d --build
```

Espera ~20 s y abre:

| URL | Qué es |
|---|---|
| http://localhost:7002/store | **Tienda MoR** (comprador final): elige país, ve precios con todo incluido, paga. Incluye el chat asistente (botón 🤖) |
| http://localhost:7002/admin | **Backoffice Pricing**: países, impuestos, fees, FX, promociones, tracking, matriz, auditoría |
| http://localhost:7003/admin | **Panel del merchant (Checkout)**: apariencia, métodos de pago, snippets de integración, sesiones. Clave: `sk_test_andes` |
| http://localhost:7004 | **Tienda del merchant** con el checkout integrado (widget / iframe / redirect) y un **chat asistente que compra vía MCP** (botón 🤖) |
| http://localhost:7001 | **Web del merchant simulada**: su catálogo y un panel para cambiar precios |
| http://localhost:7002/docs · http://localhost:7003/docs | Documentación OpenAPI (Swagger) de cada API |
| http://localhost:7005/mcp | Servidor MCP (streamable HTTP) |

Prueba automática de punta a punta (31 verificaciones):

```powershell
python -X utf8 scripts\smoke_test.py
```

Tests unitarios del motor de precios:

```powershell
docker compose exec pricing python -m pytest -q tests
```

Para empezar desde cero (borra la base de datos):

```powershell
docker compose down -v
```

### Tarjetas de prueba

| Número | Resultado |
|---|---|
| 4242 4242 4242 4242 | Aprobada |
| 4000 0000 0000 0002 | Rechazada |
| 4000 0000 0000 9995 | Fondos insuficientes |

OXXO, Boleto, PagoEfectivo, Pix y SPEI quedan "pendientes" con un voucher, QR o datos de
transferencia; un botón de demo simula que el comprador pagó.

---

## 2. Arquitectura

```mermaid
flowchart LR
  subgraph Merchant
    MW[Web del merchant<br/>:7001<br/>HTML JSON-LD + feed]
    MS[Tienda del merchant<br/>:7004]
  end
  subgraph MoR
    P[Pricing :7002<br/>POC 1]
    C[Checkout :7003<br/>POC 2]
    MCP[checkout-mcp :7005]
    DB[(Postgres :7432<br/>BD pricing + BD checkout)]
  end
  Buyer((Comprador)) --> P
  Buyer --> C
  Agent((Agente IA)) --> MCP --> C
  MS -- widget / iframe / redirect --> C
  P -- polling cada N s --> MW
  MW -- webhook "catálogo cambió" --> P
  C -- /api/quote --> P
  C -- webhook firmado "orden pagada" --> MW
  P --- DB
  C --- DB
```

Cada servicio es dueño de su base de datos (`pricing` y `checkout` dentro del mismo
Postgres). Se comunican solo por HTTP, por lo que pueden desplegarse y escalar por separado.

| Servicio | Tecnología | Carpeta |
|---|---|---|
| pricing | Python 3.12 · FastAPI · SQLAlchemy 2 · Postgres | `services/pricing` |
| checkout | Python 3.12 · FastAPI · SQLAlchemy 2 · Postgres · JS vanilla | `services/checkout` |
| checkout-mcp | Python · SDK oficial MCP (FastMCP) | `services/checkout-mcp` |
| merchant-mock | FastAPI, estado en memoria | `services/merchant-mock` |
| demo-store | HTML estático en nginx | `services/demo-store` |

---

## 3. POC 1 · Pricing: cómo cumple cada requisito

### 3.1 Precio por país en moneda local, con duties, taxes y fees

El comprador elige su país en la tienda y todos los precios se recalculan. El motor
(`app/engine/pipeline.py`) arma el precio como una **línea de montaje**:

```
precio merchant (USD)
  → 1. Promociones        descuento sobre el precio de origen
  → 2. Tipo de cambio     a la moneda del país (+ spread configurable)
  → 3. Arancel (duty)     % del país o % específico por categoría
  → 4. Impuesto (tax)     IVA/VAT/ICMS…, opcionalmente sobre (valor + arancel)
  → 5. Fees               % del MoR + fee fijo por ítem
  = precio final (redondeado según la moneda: CLP/COP sin decimales)
```

Cada producto muestra el desglose completo y el precio "antes" si tiene promoción.

### 3.2 Fees, duties y taxes configurables por país

Backoffice → **Países, impuestos y fees**. Por país: moneda, arancel por defecto, nombre
y % del impuesto, si el impuesto se calcula sobre el arancel, fee % del MoR, fee fijo
por ítem, spread de FX y activo/inactivo. Además, **aranceles por categoría**
(ej. electrónica 0% en Chile, calzado 25% en México). También se pueden agregar países nuevos.

Tipos de cambio: proveedor `static` (valores de demo) o `open_er_api` (tasas reales
públicas). Se puede fijar una tasa manual ("bloqueada") que el proveedor no pisa.
Se cambia con `FX_PROVIDER` en `docker-compose.yml`.

### 3.3 Tracking automático de precios del catálogo

Tres disparadores ejecutan el mismo proceso de sincronización:

1. **Polling**: un scheduler revisa la web del merchant cada N segundos (configurable).
2. **Webhook (push)**: el merchant avisa que algo cambió y se sincroniza al instante.
3. **Manual**: botón "Sincronizar ahora".

La lectura usa **adaptadores**: `jsonld_html` lee los datos estructurados
`schema.org/Product` que la mayoría de e-commerce publica para SEO (sin que el merchant
desarrolle nada), y `json_feed` lee un feed JSON. Se detectan productos nuevos, cambios
de precio u otros datos y productos que desaparecen (se desactivan).

**Pruébalo:** en http://localhost:7001 cambia un precio (o "Cambiar precios al azar") y
mira Backoffice → Catálogo y tracking. Marca "Avisar al MoR por webhook" para verlo al instante.

### 3.4 Descuentos y promociones

Backoffice → **Promociones**. Porcentaje o monto fijo; para todo el catálogo, una
categoría o un SKU; por países; con vigencia (desde/hasta); automáticas o con **cupón**;
prioridad y acumulables o no. Regla: se aplica la mejor promoción no acumulable más
todas las acumulables, y el descuento nunca deja el precio en negativo.

Ejemplos precargados: 10% en ropa (automática), cupón `BIENVENIDO15`, US$ 20 en carpas
solo en Chile y Perú (acumulable).

### 3.5 Registro de cambios general

Cada inserción, modificación o borrado de **cualquier** entidad queda en `audit_log`
con quién, cuándo y valor anterior → nuevo. Se implementa una sola vez, enganchado a la
capa de datos (`app/audit.py`), así que ningún endpoint ni proceso automático puede
olvidarse de registrar. El actor es el usuario del backoffice (cabecera `X-Actor`) o el
proceso automático (`system:catalog-sync(webhook)`, `system:fx(...)`, `system:seed`).
El Checkout usa el mismo mecanismo para sesiones, pagos y configuración.

---

## 4. POC 2 · Checkout: cómo cumple cada requisito

### 4.1 Integración y personalización por el merchant (5 modos)

| Modo | Para quién | Cómo |
|---|---|---|
| **API REST** | Quien quiere su propia UI | `POST /api/v1/sessions`, `PATCH`, `/confirm` (ver `/docs`) |
| **Página alojada (redirect)** | Lo más simple | `MorCheckout.redirect({...})` o usar `hosted_url` |
| **Iframe embebido** | Backend crea la sesión, front la incrusta | `<iframe src="…/c/{id}?embed=1">` + eventos `postMessage` |
| **Widget JS (script)** | Copiar y pegar | `<script src="…/sdk/mor-checkout.js">` + `MorCheckout.create({...}).mount('#el')` |
| **MCP** | Agentes de IA | Herramientas `search_catalog`, `quote_cart`, `create_checkout`, `change_checkout_country`… |

Personalización: color principal, fondo, texto, bordes, tipografía, logo, nombre,
texto del botón y diseño (1 o 2 columnas). Se guarda por merchant y se puede
sobrescribir por sesión (`appearance`). El panel del merchant tiene vista previa en vivo
y los snippets listos para copiar.

Seguridad: `sk_...` (secret, servidor) y `pk_...` (publishable, navegador, solo crea
sesiones y solo desde los orígenes permitidos). Webhooks firmados con HMAC-SHA256.

### 4.2 Datos típicos de un checkout

- Contacto: email y teléfono con el prefijo y la cantidad de dígitos del país.
- Identificación fiscal según el país: RUT, RFC, **CPF (obligatorio en Brasil)**, DNI…
- Dirección con el formato local: región/estado/departamento con lista de opciones,
  código postal con el nombre y formato del país (CEP, ZIP, Postcode…).
- Métodos de pago: **intersección** entre los que existen en el país (los define el
  MoR) y los que el merchant quiere ofrecer (los define el merchant). Ej.: el merchant
  de la demo no ofrece MACH ni Apple Pay.
- El merchant puede no pedir teléfono, o no pedir dirección (bienes digitales).

### 4.3 Cambio de país con ajustes automáticos

Al cambiar el país en el checkout se recalculan moneda, aranceles, impuestos y total
(consultando a Pricing), cambia el formulario (prefijo, región, código postal, ID fiscal)
y cambian los métodos de pago. Si el método elegido no existe en el nuevo país, se
reinicia y se avisa. El comprador ve un aviso con el total anterior y el nuevo.

Extra: al confirmar, el checkout **vuelve a cotizar**. Si el precio cambió desde que el
comprador lo vio (el merchant cambió el precio, cambió el tipo de cambio o venció una
promoción), responde `409 price_changed` y muestra el nuevo total antes de cobrar.

---

## 4bis. Toques creativos (más allá de los requisitos)

**Pricing**

| Función | Dónde verla | Para qué sirve |
|---|---|---|
| **"¿Por qué este precio?"** | Tienda → botón 📊 en cada producto | Gráfico en cascada: precio del merchant → promoción → arancel → impuesto → fees → total, con la explicación de cada paso. Transparencia que reduce el abandono. |
| **Precios atractivos por país** | Backoffice → Países → "Terminación precio" | Precio psicológico local: `990` en Chile (135.990), `.99` en EE.UU., `.95` en España, `9` en México. Siempre redondea hacia arriba y se muestra como "ajuste de precio". Es un paso nuevo del motor (`PriceEndingStep`), ejemplo vivo de cómo extenderlo. |
| **Simulador "¿qué pasa si…?"** | Backoffice → 🔮 Simulador | Mueve arancel, impuesto, fee, spread o tipo de cambio y ve al instante el impacto en precios, ingreso del MoR y recaudación. Incluye escenarios rápidos ("Dólar +10%") y botón para aplicar. |
| **Historial de precios** | Tienda (etiquetas "⬇ Bajó 8%") y en el gráfico | Se reconstruye desde el registro de cambios, sin tablas extra. |
| **Precios en vivo** | Tienda (indicador ● verde) | Si el merchant cambia un precio, la tarjeta del producto destella y aparece un aviso, sin recargar. |
| **País automático** | Tienda, primera visita | Detecta el país por la zona horaria o el idioma del navegador. |

**Checkout**

| Función | Para qué sirve |
|---|---|
| **Tarjeta animada** | Se dibuja mientras escribes: detecta VISA, Mastercard o Amex (color y formato), y gira para mostrar el CVC. Formatea el número y la fecha automáticamente. |
| **Barra de progreso por pasos** | Contacto → Envío → Pago, con ✓ al completar cada paso. |
| **Garantía sin sorpresas + fecha de entrega** | "Llega entre el vie 18 dic y el jue 24 dic". El plazo se configura por país (`delivery_min_days` / `delivery_max_days`). |
| **Equivalente en USD** | "≈ US$ 493,79 (referencial)" para compradores que piensan en dólares. |
| **Sugerencia inteligente de país** | "¿Compras desde México? Ver total en MXN". |
| **Galería de temas** | Andes, Minimal, Noche (modo oscuro), Coral, Corporativo y Matcha. Un clic y vista previa. Todo el checkout deriva sus colores del tema, por lo que los temas oscuros funcionan sin CSS extra. |
| **Celebración y recibo** | Confeti con los colores del merchant, recibo detallado e imprimible. |

---

## 5. Cómo extenderlo

| Quiero… | Dónde |
|---|---|
| Un concepto nuevo en el precio (eco-tasa, seguro, redondeo psicológico) | Clase con `apply(line, ctx)` en `pricing/app/engine/pipeline.py` y agregarla a `DEFAULT_STEPS` (hay un test de ejemplo) |
| Leer catálogos de Shopify, VTEX, CSV… | Nuevo adaptador con `@register` en `pricing/app/catalog/adapters.py` |
| Otro proveedor de tipos de cambio | Nueva clase en `pricing/app/fx.py` y agregarla a `PROVIDERS` |
| Un país nuevo | Backoffice Pricing (impuestos/FX) + `PUT /api/v1/admin/countries/{code}` en Checkout (formulario y métodos) |
| Un PSP real (Adyen, dLocal, Stripe, Mercado Pago…) | Clase con `charge(...)` en `checkout/app/payments.py` y registrarla en `ROUTING` |
| Un método de pago nuevo | Fila en `payment_methods` + asignarlo a países |
| Una herramienta MCP nueva | Función con `@mcp.tool()` en `checkout-mcp/app/server.py` |

---

## 6. Qué falta para producción (límites conscientes del POC)

- **Valores fiscales de demostración**: aranceles, impuestos y tipos de cambio son
  aproximados. En producción vienen de un proveedor (Avalara, Zonos, Global-e…) o del
  equipo fiscal, con clasificación HS por producto y umbrales de minimis.
- **Pagos simulados**: no se usa ningún PSP real. Los datos de tarjeta pasan por el
  backend del POC; en producción deben tokenizarse con los campos seguros del PSP (PCI DSS).
- **Backoffice sin autenticación**: el admin de Pricing y la configuración por país del
  Checkout no tienen login. Falta SSO y roles.
- **Migraciones mínimas**: el esquema se crea con `create_all` y las columnas nuevas se agregan con `ensure_columns` al arrancar. En producción, usar Alembic.
- **Scheduler en proceso**: con varias réplicas debe pasar a una cola (SQS, EventBridge,
  Celery) con un lock distribuido.
- **Webhooks sin reintentos**: agregar cola con reintentos y backoff.
- **Iframe**: `frame-ancestors *` y `postMessage('*')`. Restringir a los orígenes del merchant.
- **Merchant simulado en memoria**: al reiniciar ese contenedor vuelve al catálogo inicial.

---

## Licencia

[MIT](LICENSE): puedes usar, copiar, modificar y distribuir este código libremente, manteniendo el aviso de copyright.
