# POC 2 · Checkout

> Volver al [README](../README.md) · [Tecnologías](TECNOLOGIAS.md) ·
> [POC 1 · Pricing](POC-1-PRICING.md) · [Toques creativos](TOQUES-CREATIVOS.md) · [URLs](URLS.md)

## Qué problema resuelve

El MoR cobra al comprador en nombre del merchant. El merchant necesita meter ese cobro en
su tienda **con su marca**, y el comprador necesita un formulario que entienda su país:
teléfono, dirección, identificación fiscal y medios de pago locales.

> Analogía: el Checkout es la **caja registradora**. Cobra el monto con los medios de pago
> del país, pero nunca decide el precio: siempre se lo pregunta a Pricing (la calculadora).

## Requisitos y cómo se cumplen

| # | Requisito | Solución |
|---|---|---|
| 1 | Checkout personalizable por el merchant, con al menos dos formas de integrarlo | **Cinco formas de integración**: API REST, página alojada, iframe, widget JS y MCP. Además, el tema es editable y se puede elegir de una galería de temas. |
| 2 | Datos típicos: dirección, teléfono, email y métodos de pago según el país y el merchant | Formulario por país y métodos = los del país ∩ los que elige el merchant. |
| 3 | Si cambia el país, se hacen los ajustes | Recalcula precio, moneda, formulario y métodos, y avisa al comprador. |

## 1. Cómo se integra el checkout (guía para el merchant)

### 1.1 La idea base: todo es una "sesión de checkout"

Las cinco integraciones son **cinco formas de crear y mostrar lo mismo**: una sesión de
checkout (`cs_...`). Una sesión guarda el carrito, el país, los datos del comprador, la
cotización vigente y el estado del pago.

> Analogía: la sesión es un **carrito con ticket numerado**. Da igual si el comprador llega
> a la caja por la puerta principal (página alojada), por una ventanilla dentro de tu tienda
> (iframe o widget), por un empleado que le arma el pedido (API) o por un asistente
> virtual (MCP): siempre se atiende el mismo ticket.

| Modo | Esfuerzo del merchant | Quién dibuja la pantalla | Cuándo elegirlo |
|---|---|---|---|
| **Página alojada (redirect)** | Mínimo | El MoR, en su propio dominio | Quieres salir a producción rápido |
| **Widget JS (script)** | Bajo | El MoR, dentro de tu página | Quieres que el comprador no salga de tu tienda |
| **Iframe** | Bajo/medio | El MoR, dentro de tu página | Tu backend crea la sesión (más control, sin exponer el carrito en el navegador) |
| **API REST** | Alto | Tú | Quieres un diseño 100 % propio o una app móvil nativa |
| **MCP** | Ninguno (lo usa un agente) | El agente de IA / el MoR | Ventas conversacionales con asistentes de IA |

### 1.2 Credenciales

Cada merchant recibe dos claves, que se envían en la cabecera `Authorization: Bearer <clave>`:

| Clave | Dónde vive | Qué permite |
|---|---|---|
| `sk_...` (secreta) | Solo en el **servidor** del merchant. Nunca en el navegador. | Todo: crear y listar sesiones, leer y cambiar la configuración, ver la auditoría. |
| `pk_...` (publicable) | Puede ir en el **navegador** | Solo crear sesiones, y solo si la cabecera `Origin` está en los `allowed_origins` del merchant. |

En la demo: `sk_test_andes` y `pk_test_andes`. El origen permitido es `http://localhost:7004`.

Una vez creada, la sesión se opera con su id (`cs_...`), que funciona como un token difícil de adivinar.
Así la página de pago puede actualizarla sin conocer ninguna clave.

### 1.3 Página alojada (redirect)

El comprador sale de tu tienda hacia la página de pago del MoR y, al terminar, vuelve a tu `success_url`.

**Opción A: desde tu servidor (recomendada).**

```bash
curl -X POST http://localhost:7003/api/v1/sessions \
  -H "Authorization: Bearer sk_test_andes" \
  -H "Content-Type: application/json" \
  -d '{
        "items": [{"sku": "AO-JKT-001", "quantity": 1}],
        "country": "CL",
        "integration": "hosted",
        "success_url": "https://mitienda.com/gracias",
        "cancel_url": "https://mitienda.com/carrito",
        "metadata": {"order_ref": "PED-1001"}
      }'
```

La respuesta incluye `id`, `total`, `currency` y `hosted_url`. Redirige al comprador a `hosted_url`.

**Opción B: desde el navegador, con el SDK.**

```html
<script src="http://localhost:7003/sdk/mor-checkout.js"></script>
<button id="pagar">Pagar</button>
<script>
  document.getElementById("pagar").onclick = () =>
    MorCheckout.redirect({
      publishableKey: "pk_test_andes",
      items: [{ sku: "AO-JKT-001", quantity: 1 }],
      country: "CL",
      successUrl: "https://mitienda.com/gracias",
    });
</script>
```

Así funciona el botón "Pagar con MoR" de la tienda del MoR (`/store`) y el modo Redirect de http://localhost:7004.

### 1.4 Widget JS (una línea de script)

El SDK `mor-checkout.js` crea la sesión con la clave publicable y monta el checkout
en un iframe que **ajusta su altura solo**. También traduce los mensajes del iframe a callbacks.

```html
<div id="checkout"></div>
<script src="http://localhost:7003/sdk/mor-checkout.js"></script>
<script>
  const checkout = MorCheckout.create({
    publishableKey: "pk_test_andes",
    items: [{ sku: "AO-JKT-001", quantity: 1 }, { sku: "AO-LMP-006", quantity: 2 }],
    country: "MX",
    coupon: "BIENVENIDO15",                    // opcional
    customer: { email: "ana@correo.com" },     // opcional: prellenar datos
    appearance: { primary_color: "#14532d", border_radius: 12, layout: "two_columns" },
    onReady:   (e) => console.log("listo", e.total, e.currency),
    onChange:  (e) => console.log("cambió", e.country, e.total),  // país, cupón, etc.
    onSuccess: (e) => location.href = "/gracias?pago=" + e.paymentId,
    onPending: (e) => console.log("pago pendiente (voucher, Pix…)", e),
    onError:   (e) => console.warn(e.message),
  });
  checkout.mount("#checkout");      // checkout.unmount() para quitarlo
</script>
```

Si tu backend ya creó la sesión, puedes montarla sin la clave publicable:

```js
MorCheckout.mountSession("#checkout", "cs_xxx", { onSuccess: (e) => { /* … */ } });
```

### 1.5 Iframe (sin SDK)

1. **Tu servidor** crea la sesión con `sk_` (igual que en 1.3, con `"integration": "iframe"`) y
   le pasa a tu página el `embed_url` (`http://localhost:7003/c/cs_xxx?embed=1`).
2. **Tu página** lo incrusta:

   ```html
   <iframe id="mor" src="http://localhost:7003/c/cs_xxx?embed=1"
           style="width:100%;height:900px;border:0" allow="payment"></iframe>
   ```

3. **Tu página** escucha los eventos que el checkout envía con `postMessage`:

   ```js
   window.addEventListener("message", (e) => {
     if (e.origin !== "http://localhost:7003" || e.data?.source !== "mor-checkout") return;
     const { type, sessionId } = e.data;
     if (type === "resize")    document.getElementById("mor").style.height = e.data.height + "px";
     if (type === "completed") location.href = "/gracias";
   });
   ```

| Evento (`type`) | Cuándo | Datos |
|---|---|---|
| `ready` | El checkout cargó | `status`, `total`, `currency`, `country` |
| `change` | Cambió algo que afecta el total (cupón, datos) | `total`, `currency`, `country` |
| `country_changed` | El comprador cambió de país | `country`, `currency`, `total` |
| `completed` | Pago aprobado | `status`, `total`, `currency`, `paymentId` |
| `pending` | Pago pendiente (OXXO, Boleto, Pix…) | `paymentId`, `next_action` |
| `payment_failed` | Pago rechazado | `message` |
| `error` | Sesión inexistente u otro error | `message` |
| `resize` | Cambió la altura del contenido | `height` |

Todos los mensajes llevan `source: "mor-checkout"` y `sessionId`. Valida siempre `e.origin`.

Para ver un ejemplo funcionando, abre http://localhost:7004 y elige el modo Iframe. Su código está en `services/demo-store/index.html`.

### 1.6 API REST (interfaz propia)

El merchant dibuja su propio formulario y usa la API para todo lo demás. El flujo completo:

```
1. POST  /api/v1/sessions                 (sk_)  crea la sesión → total, form, payment_methods
2. PATCH /api/v1/sessions/{id}                   actualiza país, cupón, comprador, dirección o método
                                                  → devuelve total, formulario y métodos recalculados
3. POST  /api/v1/sessions/{id}/confirm           cobra
4. Webhook checkout.session.completed            llega a tu servidor (ver 1.8)
```

La respuesta de la sesión trae todo lo que la UI necesita para dibujarse:

- `form`: campos, etiquetas, prefijo telefónico, regiones y patrón del código postal del país.
- `payment_methods`: los métodos disponibles.
- `quote`: el desglose del precio.
- `delivery`: las fechas estimadas.
- `approx`: el equivalente en USD.

Ejemplo de **cambio de país**:

```bash
curl -X PATCH http://localhost:7003/api/v1/sessions/cs_xxx \
  -H "Content-Type: application/json" -d '{"country": "BR"}'
```

Ejemplo de **confirmación** con tarjeta:

```bash
curl -X POST http://localhost:7003/api/v1/sessions/cs_xxx/confirm \
  -H "Content-Type: application/json" \
  -d '{
        "payment_method": "card",
        "expected_total": "1249.90",
        "customer": {"email": "ana@correo.com", "phone": "11987654321", "name": "Ana Souza", "tax_id": "123.456.789-09"},
        "shipping_address": {"full_name": "Ana Souza", "line1": "Av. Paulista 1000", "city": "São Paulo",
                             "region": "SP", "postal_code": "01310-100"},
        "payment_details": {"card_number": "4242424242424242", "expiry": "12/29", "cvc": "123", "holder": "ANA SOUZA"}
      }'
```

| Respuesta | Significado |
|---|---|
| `200` + `status: completed` | Pago aprobado |
| `200` + `status: pending_payment` | Pago pendiente. `next_action` trae el voucher, el QR o los datos de transferencia. |
| `402` | Pago rechazado (`message` explica por qué) |
| `409 price_changed` | El total ya no es `expected_total`: muestra `new_total` y vuelve a confirmar |
| `422 validation_error` | Datos inválidos; `errors` dice qué campo falla y por qué |

> En producción, los datos de tarjeta **no** deben pasar por tu servidor ni por el del MoR.
> Se capturan con los campos seguros del PSP, que devuelven un token.

### 1.7 MCP (agentes de IA)

El servicio `checkout-mcp` expone el checkout como herramientas que un agente puede llamar.
Por dentro usa la misma API REST con la clave secreta.

- **Dirección:** `http://localhost:7005/mcp` (transporte *streamable HTTP*, sin estado).
- **Conectarlo a Claude Code:**

  ```powershell
  claude mcp add --transport http mor-checkout http://localhost:7005/mcp
  ```

  En Claude Desktop u otro cliente MCP, agrega un servidor HTTP con esa URL.

| Herramienta | Qué hace |
|---|---|
| `list_countries` | Países disponibles con su moneda |
| `search_catalog(country, query, coupon)` | Busca productos con el precio final del país |
| `quote_cart(country, items, coupon)` | Cotiza un carrito con su desglose |
| `create_checkout(country, items, email, coupon)` | Crea la sesión y devuelve un **link de pago** |
| `get_checkout_status(session_id)` | Estado del pago |
| `change_checkout_country(session_id, country)` | Cambia el país y devuelve el nuevo total |

Ejemplo de conversación: *"Busca una carpa para Chile, ¿cuánto cuesta con todo incluido?
Créame el link de pago"*. El agente usa `search_catalog`, luego `quote_cart` y por último `create_checkout`, y responde
con el `payment_link`. El pago lo hace siempre la persona, en la página segura del MoR.

**Chat asistente (widget del MCP).** El propio servidor MCP publica un chat listo para incrustar
en cualquier web con una línea. Está en `services/checkout-mcp/app/static/chat.js` y se sirve en
`http://localhost:7005/chat.js`. Hoy está instalado en dos lugares:

| Dónde | Marca | Posición |
|---|---|---|
| Tienda del MoR, http://localhost:7002/store | "Asistente MoR Store", colores índigo | Izquierda, para no tapar los avisos de la tienda |
| Tienda del merchant, http://localhost:7004 | "Asistente Andes Outdoor", colores verdes | Derecha |

Se instala así; cada web elige su nombre, colores y posición:

```html
<script src="http://localhost:7005/chat.js"
        data-brand="MoR Store" data-title="Asistente MoR Store"
        data-color="#4f46e5" data-color2="#0ea5e9"
        data-position="left"
        data-country="CL"
        data-subtitle="te ayudo a elegir y pagar"></script>
```

Todos los atributos son opcionales: `data-country` es el país inicial y `data-subtitle` el texto bajo el botón.

La página también puede controlarlo con `MorChat.open()` y `MorChat.setCountry('MX')`. La tienda del MoR
usa `setCountry` para que el chat siga a su selector "Enviar a". Si el comprador cambia de país en la tienda
con el chat abierto, el asistente recalcula solo los productos o el carrito que estaba mostrando.
Si ya entregó un link de pago, no lo cambia sin que se lo pidan.

- **Qué es real:** las herramientas. Al abrirse, el chat hace el saludo del protocolo (`initialize` y
  `tools/list`, igual que Claude) y cada respuesta sale de un `tools/call` real.
  En cada mensaje, el panel 🔧 muestra la petición y la respuesta JSON-RPC exactas.
- **Qué es simulado:** el razonamiento. En vez de un modelo de IA, unas reglas simples entienden
  frases como "¿qué carpas tienen para Chile?", "agrega la primera", "usa el cupón BIENVENIDO15",
  "dame el link", "mejor envíalo a México" o "¿ya se pagó?". Así la demo funciona sin claves de API.
  Para usar un modelo real, se reemplaza la función `decide()` por una llamada al modelo,
  pasándole las herramientas de `tools/list`.
- **Detalle de agente:** después de entregar el link, el asistente consulta
  `get_checkout_status` cada 4 s en silencio y avisa en el chat cuando el pago se aprueba.

Para que un navegador pueda llamar al MCP, el servidor habilita CORS solo para los orígenes de
`MCP_ALLOWED_ORIGINS` (en la demo, `http://localhost:7002` y `http://localhost:7004`). Los clientes de escritorio, como Claude Code,
no lo necesitan.

### 1.8 Confirmar la orden en tu servidor (webhook)

Cualquier integración termina igual. Cuando un pago se aprueba, el MoR envía un `POST` a la
`webhook_url` del merchant:

```json
{
  "id": "evt_…",
  "type": "checkout.session.completed",
  "created_at": "2026-12-11T15:00:00",
  "data": {
    "session_id": "cs_…", "merchant_id": "…", "country": "CL", "currency": "CLP", "total": "145990",
    "totals": { "…": "…" },
    "items": [{ "sku": "AO-JKT-001", "name": "…", "quantity": 1 }],
    "customer": { "…": "…" },
    "shipping_address": { "…": "…" },
    "payment": { "id": "…", "method": "card", "provider_ref": "…" }
  }
}
```

La cabecera `X-MoR-Signature: sha256=<hmac>` es el HMAC-SHA256 del cuerpo, firmado con tu `webhook_secret`.
**Verifícala siempre** antes de despachar el pedido. Ejemplo en Python, tomado de `services/merchant-mock/app/main.py`:

```python
expected = "sha256=" + hmac.new(SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
if not hmac.compare_digest(expected, request.headers.get("X-MoR-Signature", "")):
    raise HTTPException(401, "firma inválida")
```

No confíes solo en el evento del navegador (`onSuccess`): el comprador podría cerrar la
pestaña o falsificarlo. **El webhook es la confirmación oficial.**

### 1.9 Personalización

Se configura en el panel del merchant (http://localhost:7003/admin, clave `sk_test_andes`):

- Opciones: color principal, fondo, texto, bordes, tipografía, logo, nombre, texto del botón y diseño en 1 o 2 columnas.
- Hay vista previa en vivo y una **galería de 6 temas**.
- El tema se puede sobrescribir por sesión con `appearance`.
- El checkout deriva todos sus colores secundarios del tema con `color-mix`, por eso los temas oscuros funcionan sin CSS extra.

## 2. Datos del checkout

La configuración por país vive en la tabla `country_checkout_configs` y se edita desde el panel. Incluye:

- **Teléfono**: prefijo y cantidad de dígitos (ej. +56 y 9 dígitos en Chile).
- **Dirección**: nombre local de la región (región, estado, departamento) con su lista de
  opciones, y del código postal (CEP, ZIP, Postcode…) con su formato validado.
- **Identificación fiscal**: RUT, RFC, CPF (obligatorio en Brasil), DNI, etc.
- **Plazo de entrega**: días hábiles mínimos y máximos. Con ellos se calcula la fecha estimada de llegada.

El merchant puede pedir o no teléfono y dirección; para bienes digitales, por ejemplo, no hace falta dirección.

**Métodos de pago** = los que existen en el país (los define el MoR) **∩** los que el merchant
quiere ofrecer (los elige el merchant):

| País | Métodos del país |
|---|---|
| US | Tarjeta, PayPal, Apple Pay |
| CL | Tarjeta, Webpay, MACH, PayPal |
| MX | Tarjeta, OXXO, SPEI, PayPal |
| BR | Tarjeta, Pix, Boleto |
| CO | Tarjeta, PSE, Nequi |
| PE | Tarjeta, Yape, PagoEfectivo |
| ES | Tarjeta, Bizum, PayPal, Apple Pay |
| GB | Tarjeta, PayPal, Apple Pay |

En la demo el merchant no ofrece MACH ni Apple Pay, así que esos métodos no aparecen.

## 3. Cambio de país

Al cambiar el país (`PATCH /api/v1/sessions/{id}` con `country`):

1. Se vuelve a cotizar en Pricing: cambian moneda, arancel, impuestos, fees y total.
2. Cambia el formulario: prefijo, regiones, código postal e identificación fiscal.
3. Cambian los métodos de pago. Si el elegido no existe en el nuevo país, se reinicia y se avisa.
4. El comprador ve un aviso con el total anterior y el nuevo.

**Protección extra:** al confirmar, el checkout **cotiza otra vez**. Si el precio cambió desde
que el comprador lo vio (cambió el catálogo, el tipo de cambio o venció una promoción), responde
`409 price_changed` y muestra el nuevo total antes de cobrar.

## 4. Ciclo de vida de una sesión

```mermaid
stateDiagram-v2
  [*] --> open: POST /sessions
  open --> open: PATCH (datos, país, método)
  open --> completed: confirm + pago aprobado
  open --> pending_payment: confirm + voucher / Pix / SPEI
  pending_payment --> completed: el comprador paga
  open --> expired: vence el plazo
  open --> canceled: POST /cancel
  completed --> [*]
```

- **Pagos simulados** (`app/payments.py`): la tarjeta se valida con el algoritmo de Luhn y
  solo se guardan la marca y los últimos 4 dígitos. Los métodos de voucher o transferencia
  quedan pendientes con su código o QR, y `POST /payments/{id}/simulate-complete` simula que el
  comprador pagó.
- **Webhook al merchant**: al completarse una orden se envía `checkout.session.completed` firmado con HMAC-SHA256 (ver 1.8)
  en la cabecera `X-MoR-Signature`. El merchant simulado verifica la firma.
- **Eventos al navegador** (modo iframe y widget): `ready`, `country_changed`,
  `completed`… vía `postMessage` (ver 1.5).

### Tarjetas de prueba

| Número | Resultado |
|---|---|
| 4242 4242 4242 4242 | Aprobada |
| 4000 0000 0000 0002 | Rechazada |
| 4000 0000 0000 9995 | Fondos insuficientes |

## Modelo de datos

| Tabla | Contenido |
|---|---|
| `merchant_accounts` | Claves, orígenes permitidos, tema, métodos habilitados, URL y secreto del webhook |
| `payment_methods` | Catálogo de métodos (tipo, nombre, icono) |
| `country_payment_methods` | Qué métodos existen en cada país |
| `country_checkout_configs` | Formulario por país y plazo de entrega |
| `checkout_sessions` | Carrito, país, datos del comprador, cotización vigente, estado |
| `payments` | Intentos de pago y su resultado |
| `audit_log` | Registro de cambios (mismo mecanismo que Pricing) |

## API

Documentación interactiva: http://localhost:7003/docs

- **Sesiones**: `POST/GET /api/v1/sessions`, `GET/PATCH /sessions/{id}`, `POST /sessions/{id}/confirm`,
  `POST /sessions/{id}/cancel`, `POST /payments/{id}/simulate-complete`.
- **Configuración**: `GET /api/v1/countries`, `GET /countries/{code}/form`, `GET /payment-methods`.
- **Merchant**: `GET/PUT /api/v1/merchant` (tema, métodos, orígenes), `GET /audit`.
- **Admin MoR**: `GET /api/v1/admin/countries`, `PUT /admin/countries/{code}`.
- **Páginas**: `/c/{session_id}` (checkout alojado), `/admin` (panel), `/sdk/mor-checkout.js`.

## Cómo extenderlo

| Quiero… | Dónde |
|---|---|
| Un PSP real (Adyen, dLocal, Stripe, Mercado Pago…) | Clase con `charge(...)` en `app/payments.py` y registrarla en `ROUTING` |
| Un método de pago nuevo | Fila en `payment_methods` y asignarlo a países |
| Un país nuevo | `PUT /api/v1/admin/countries/{code}` (formulario y métodos) + configurarlo en Pricing |
| Una herramienta MCP nueva | Función con `@mcp.tool()` en `checkout-mcp/app/server.py` |

## Límites del POC

- Los datos de tarjeta pasan por el backend del POC. En producción deben tokenizarse con los
  campos seguros del PSP (PCI DSS).
- Los webhooks no tienen reintentos. En producción, usar una cola con backoff.
- El iframe permite cualquier origen (`frame-ancestors *`). En producción, restringirlo a los orígenes del merchant.
