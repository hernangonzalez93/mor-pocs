# POC 1 · Pricing

> Volver al [README](../README.md) · [Tecnologías](TECNOLOGIAS.md) ·
> [POC 2 · Checkout](POC-2-CHECKOUT.md) · [Toques creativos](TOQUES-CREATIVOS.md) · [URLs](URLS.md)

## Qué problema resuelve

Un merchant publica sus precios en una sola moneda (USD en la demo). El MoR le vende a
compradores de varios países y debe mostrarles un precio **final y todo incluido** en su
moneda: el comprador no debe pagar nada extra al recibir el paquete.

> Analogía: Pricing es la **calculadora de aduana**. Le das un producto y un país, y te
> dice cuánto paga el comprador y por qué.

## Requisitos y cómo se cumplen

| # | Requisito | Solución |
|---|---|---|
| 1 | Moneda según el país que elige el comprador, con duties, taxes y fees incluidos | Selector de país en la tienda y motor de precios por pasos (ver abajo). |
| 2 | Fees, duties y taxes configurables por país | Backoffice → Países, con aranceles por categoría y tipos de cambio editables. |
| 3 | Tracking automático de precios del catálogo del merchant | Sincronización por polling, webhook o botón manual, mediante adaptadores. |
| 4 | Descuentos y promociones | Promociones por %, monto fijo, categoría, SKU, país, vigencia y cupón. |
| 5 | Registro de cambios general | Auditoría automática de toda la base de datos, con actor, fecha y antes → después. |

## 1. El motor de precios

Archivo: `services/pricing/app/engine/pipeline.py`. Es una **línea de montaje**: cada
paso recibe la línea del carrito, le agrega su parte y la pasa al siguiente. Son
funciones puras, sin base de datos, por eso se pueden probar con tests unitarios.

```
precio merchant (USD)
  1. PromotionStep    descuento sobre el precio de origen
  2. FxStep           convierte a la moneda del país (+ spread configurable)
  3. DutyStep         arancel: % del país o % específico de la categoría
  4. TaxStep          impuesto (IVA, VAT, ICMS…), opcionalmente sobre valor + arancel
  5. FeeStep          fee % del MoR + fee fijo por ítem
  6. PriceEndingStep  precio atractivo del país (ej. termina en 990)
  = precio final, redondeado según la moneda
```

- El motor corre **dos veces** por producto: una con promociones y otra sin ellas. Así se
  obtiene el precio "antes" (tachado) y el "ahora".
- Cada precio devuelve su **desglose** (`breakdown`): mercadería, descuento, arancel,
  impuesto, fees y ajuste de redondeo. La tienda lo usa para el gráfico "¿Por qué este precio?".
- `charm_price` busca el siguiente precio, igual o mayor, que termine en la terminación
  configurada. El redondeo nunca baja el precio, para no perder margen.

### Datos de ejemplo

| País | Moneda | Terminación | Notas |
|---|---|---|---|
| US | USD | .99 | |
| CL | CLP | 990 | Sin decimales. US$ 20 de descuento en carpas (promo acumulable) |
| MX | MXN | 9.00 | Arancel alto en calzado |
| BR | BRL | 0.90 | Impuesto calculado sobre valor + arancel |
| CO | COP | 900 | Sin decimales |
| PE | PEN | 0.90 | US$ 20 de descuento en carpas |
| ES | EUR | 0.95 | IVA 21% |
| GB | GBP | 0.99 | VAT 20% |

Los valores fiscales son **aproximados, solo para la demo**.

## 2. Configuración por país

Backoffice (http://localhost:7002/admin) → **Países**. Se puede configurar por país:

- Moneda y estado activo/inactivo.
- Arancel por defecto y **aranceles por categoría**.
- Nombre y % del impuesto, y si se calcula sobre el arancel.
- Fee % del MoR y fee fijo por ítem.
- Spread de tipo de cambio.
- Terminación de precio.

**Tipos de cambio** (`app/fx.py`):

- Hay dos proveedores: `static` (valores fijos de demo) y `open_er_api` (tasas reales públicas). Se elige con `FX_PROVIDER` en `docker-compose.yml`.
- Una tasa se puede **bloquear** manualmente, y el proveedor no la sobrescribe.

**Simulador** (pestaña 🔮): sirve para probar cambios de configuración sin guardarlos.

- Muestra el impacto por producto y en totales: ingreso del MoR, impuestos y aranceles.
- `POST /api/admin/countries/{code}/simulate` aplica los cambios en memoria con `dataclasses.replace` sobre las reglas, y no escribe nada.
- "Aplicar al país" guarda la configuración. Si se movió el tipo de cambio, también lo guarda y lo bloquea.

## 3. Conexión con la web del merchant y actualización de precios

Archivos: `app/catalog/adapters.py`, `app/catalog/sync.py`, `app/api_public.py` y
`services/merchant-mock/app/main.py` (la web del merchant simulada).

### 3.1 Las tres piezas

```
 Web del merchant (7001)          Pricing (7002)                       Tienda MoR (7002/store)
 ───────────────────────          ─────────────────────────────        ────────────────────────
 Página HTML con JSON-LD   ──1──▶ Adaptador lee el catálogo
 (precios en USD)                 Sincronización compara y guarda
                                  en la tabla products (base_price)
 Panel "cambiar precio"    ──2──▶ Webhook: "cambié algo"
                                  Motor de precios calcula al vuelo ◀──3── Pide /api/catalog?country=CL
                                  (FX, arancel, impuesto, fees…)          cada 5 s y pinta los cambios
```

> Analogía: la web del merchant es la **vitrina original** con precios en dólares. Pricing
> manda a un **empleado** a anotar esos precios cada cierto tiempo (polling). El merchant
> además puede **llamar por teléfono** para avisar que cambió algo (webhook). La tienda del
> MoR **nunca guarda precios finales**: los calcula cada vez a partir de la última anotación.

### 3.2 Paso 1: cómo se lee el catálogo del merchant (conexión)

El merchant **no necesita desarrollar una integración**. Cada merchant tiene configurados
(tabla `merchants`):

| Campo | Demo | Para qué |
|---|---|---|
| `catalog_url` | `http://merchant-mock:8000/` (variable `MERCHANT_CATALOG_URL`) | Dónde está su catálogo |
| `catalog_adapter` | `jsonld_html` | Cómo leerlo |
| `sync_interval_seconds` | 30 | Cada cuánto revisarlo |
| `webhook_secret` | `whsec_catalog_andes` | Para validar sus avisos |

Los **adaptadores** traducen el formato del merchant a una lista común de `CatalogItem`
(sku, nombre, precio, moneda, categoría, imagen, disponible):

- **`jsonld_html`** (el que usa la demo): descarga la página HTML del merchant y extrae los bloques
  `<script type="application/ld+json">` con objetos `schema.org/Product`. Casi todas las
  tiendas online (Shopify, WooCommerce, VTEX…) ya los publican para que Google muestre el precio
  en los resultados. Por eso se puede leer un catálogo sin pedirle nada al merchant. Ejemplo de lo que lee:

  ```html
  <script type="application/ld+json">
  {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [
    {"@type": "ListItem", "position": 1, "item": {
      "@type": "Product", "sku": "AO-JKT-001", "name": "Chaqueta…", "category": "apparel",
      "image": "…/img/AO-JKT-001.svg",
      "offers": {"@type": "Offer", "price": 129, "priceCurrency": "USD",
                 "availability": "https://schema.org/InStock"}}}
  ]}
  </script>
  ```

  El adaptador recorre el JSON buscando cualquier objeto `Product`, esté suelto o dentro de una lista.

- **`json_feed`**: lee un feed JSON `{"products": [{sku, name, price, currency, …}]}`.
  La web del merchant simulada publica uno en `/feed.json`.

Para conectar otra plataforma (API de Shopify, CSV por SFTP, scraping con selectores CSS…)
basta con una clase nueva con `fetch(url)` registrada con `@register`. El resto del sistema no cambia.

### 3.3 Paso 2: cuándo se sincroniza (tres disparadores)

Los tres disparadores ejecutan la misma función, `sync_merchant(db, merchant_id, trigger)`:

1. **Polling (automático)**: al arrancar, Pricing lanza un bucle (`scheduler_loop`) que se
   despierta cada 5 s (`SCHEDULER_TICK_SECONDS`). En cada vuelta sincroniza los merchants cuyo
   `last_sync_at` sea más antiguo que su `sync_interval_seconds`. Funciona aunque el merchant no haga nada.
2. **Webhook (push, inmediato)**: cuando el merchant cambia un precio, puede avisar con:

   ```bash
   curl -X POST http://localhost:7002/api/webhooks/catalog/andes-outdoor \
     -H "X-Webhook-Secret: whsec_catalog_andes" \
     -H "Content-Type: application/json" \
     -d '{"event": "catalog.updated", "skus": ["AO-BTS-002"]}'
   ```

   Pricing valida el secreto, responde `202 Accepted` de inmediato y sincroniza en segundo plano.
   En la demo, la web del merchant envía este aviso cuando está marcada la casilla
   **"Avisar al MoR por webhook"** (`notify_on_change`).
3. **Manual**: botón "Sincronizar ahora" en Backoffice → Catálogo (`POST /api/admin/merchants/{id}/sync`).

Combinar polling con webhook da lo mejor de ambos: el webhook hace que los cambios lleguen
al instante, y el polling es la red de seguridad si un aviso se pierde o el merchant no los envía.

### 3.4 Qué hace una sincronización

1. Toma un **lock** para que dos sincronizaciones no se pisen, y crea un `SyncRun` en estado `running`.
2. Marca al actor como `system:catalog-sync(<disparador>)` para la auditoría.
3. Llama al adaptador y compara cada producto leído con lo guardado:
   - **Nuevo SKU**: lo crea.
   - **Cambió el precio**: actualiza `base_price` y lo anota en `price_changes` con el precio anterior y el nuevo.
   - **Cambió el nombre, la descripción, la categoría, la imagen o la moneda**: lo actualiza.
   - **Agotado o desaparecido de la web**: lo desactiva y deja de venderse. Si vuelve, se reactiva.
4. Guarda el resumen en el `SyncRun` (visible en Backoffice → Catálogo y tracking).
5. Si el origen falla (la web cae o el HTML es inválido), registra el error y **no toca** los
   productos: la tienda sigue vendiendo con el último precio conocido.

Cada cambio queda además en el **registro de cambios** (sección 5), sin código extra.

### 3.5 Paso 3: cómo llega el nuevo precio a la tienda y al checkout

- **Pricing no guarda precios finales.** Solo guarda el precio de origen (`base_price`, en USD).
  Cada vez que alguien pide `GET /api/catalog?country=CL`, el motor calcula al vuelo:
  promoción, tipo de cambio, arancel, impuesto, fees y terminación. Por eso un cambio del
  merchant, del tipo de cambio, de un impuesto o de una promoción se refleja en la siguiente petición.
- **La tienda se actualiza sola**: `store.html` vuelve a pedir el catálogo y `/api/price-trends`
  cada 5 s. Compara con los precios que tenía en pantalla y, si alguno cambió, hace destellar la
  tarjeta, muestra un aviso ("⚡ Precio actualizado en vivo: producto, precio anterior → nuevo") y actualiza la etiqueta "⬇ Bajó X%".
- **El checkout no cobra un precio viejo**: al confirmar, vuelve a cotizar con `POST /api/quote`.
  Si el total cambió desde que el comprador lo vio, responde `409 price_changed` y muestra el nuevo total.

### 3.6 Tiempo hasta ver un cambio

| Con webhook | Sin webhook (solo polling) |
|---|---|
| ~1 s de sincronización + hasta 5 s de refresco de la tienda | Hasta 30 s de intervalo + 5 s del scheduler + 5 s de refresco |

**Pruébalo:**

1. Abre http://localhost:7002/store.
2. En otra pestaña, abre http://localhost:7001 y cambia el precio de un producto (o pulsa "Cambiar precios al azar").
3. Mira cómo la tarjeta destella en la tienda.
4. Revisa Backoffice → Catálogo y tracking para ver la sincronización, y Auditoría para ver el antes y el después.

## 4. Promociones

Modelo `Promotion`. Una promoción puede ser:

- Un porcentaje o un monto fijo (en USD, antes de convertir).
- Para todo el catálogo, una categoría o un SKU.
- Limitada a ciertos países.
- Con vigencia `desde/hasta`.
- Automática o con **cupón**.
- Con prioridad, y acumulable o no.

**Regla:** se aplica la mejor promoción no acumulable más todas las acumulables, y el precio nunca queda negativo.

Promociones precargadas:

- 10% en ropa (automática).
- Cupón `BIENVENIDO15`.
- US$ 20 en equipamiento solo en Chile y Perú (acumulable).

## 5. Registro de cambios

Archivo: `app/audit.py`. Un listener `after_flush` de SQLAlchemy registra en `audit_log`
cada insert, update y delete de **cualquier** tabla, con:

- **Actor**:
  - El usuario del backoffice (cabecera `X-Actor`).
  - O un proceso automático: `system:catalog-sync(webhook)`, `system:fx(...)`, `system:seed` o `system:migration`.
- **Entidad**, id y acción.
- **Valores anteriores → nuevos**, solo de los campos que cambiaron.

Un modelo puede excluirse con `__audited__ = False`, o excluir campos con `__audit_exclude__`.

El historial de precios de la tienda (etiquetas "⬇ Bajó X%" y la mini gráfica) se reconstruye
desde este registro con `price_trends()`, sin tablas extra.

## Modelo de datos

| Tabla | Contenido |
|---|---|
| `merchants` | Merchant, URL de su catálogo, adaptador, intervalo y secreto del webhook |
| `products` | SKU, nombre, categoría, precio base, imagen, activo |
| `countries` | Moneda, impuesto, aranceles, fees, spread, terminación de precio |
| `duty_rules` | Arancel por país y categoría |
| `fx_rates` | Unidades de cada moneda por 1 USD, y si la tasa está bloqueada |
| `promotions` | Reglas de descuento |
| `sync_runs` | Historial de sincronizaciones |
| `audit_log` | Registro de cambios |

## API

Documentación interactiva: http://localhost:7002/docs

**Pública (`/api`)**

- `GET /api/storefront/countries`: países activos para el selector.
- `GET /api/catalog?country=CL&coupon=...`: catálogo con precios del país.
- `GET /api/price-trends`: historial de precios.
- `POST /api/quote`: cotiza un carrito para un país. La usa el Checkout.
- `POST /api/webhooks/catalog/{merchant_id}`: aviso de cambio del merchant.

**Admin (`/api/admin`)**

- `countries` (CRUD, `duty-rules`, `simulate`).
- `fx` (consulta, tasa manual, refresh).
- `promotions` (CRUD).
- `merchants` (configuración, `sync`, `sync-runs`).
- `products`, `categories`, `price-matrix`, `audit`.

## Cómo extenderlo

| Quiero… | Dónde |
|---|---|
| Un concepto nuevo en el precio (eco-tasa, seguro…) | Clase con `apply(line, ctx)` en `engine/pipeline.py` y agregarla a `DEFAULT_STEPS` |
| Leer Shopify, VTEX, CSV… | Adaptador con `@register` en `catalog/adapters.py` |
| Otro proveedor de tipos de cambio | Clase en `fx.py` y agregarla a `PROVIDERS` |
| Un país nuevo | Backoffice → Países (y su formulario y métodos en el Checkout) |

## Pruebas

```powershell
docker compose exec pricing python -m pytest -q tests
```

Los 11 tests cubren:

- El orden de los pasos y el arancel por categoría.
- El impuesto sobre el arancel.
- Las monedas sin decimales.
- Las promociones acumulables y no acumulables, y los cupones.
- El precio que nunca queda negativo.
- Los precios atractivos.
