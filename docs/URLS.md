# URLs del proyecto

> Volver al [README](../README.md) · [Tecnologías](TECNOLOGIAS.md) ·
> [POC 1 · Pricing](POC-1-PRICING.md) · [POC 2 · Checkout](POC-2-CHECKOUT.md) ·
> [Toques creativos](TOQUES-CREATIVOS.md)

Todas las URLs locales funcionan después de `docker compose up -d --build`, en la máquina
donde corren los contenedores.

## Repositorio

| Qué | URL |
|---|---|
| Repositorio | https://github.com/hernangonzalez93/mor-pocs |
| Clonar | `git clone https://github.com/hernangonzalez93/mor-pocs.git` |
| README | https://github.com/hernangonzalez93/mor-pocs#readme |
| Tecnologías | https://github.com/hernangonzalez93/mor-pocs/blob/main/docs/TECNOLOGIAS.md |
| POC 1 · Pricing | https://github.com/hernangonzalez93/mor-pocs/blob/main/docs/POC-1-PRICING.md |
| POC 2 · Checkout | https://github.com/hernangonzalez93/mor-pocs/blob/main/docs/POC-2-CHECKOUT.md |
| Toques creativos | https://github.com/hernangonzalez93/mor-pocs/blob/main/docs/TOQUES-CREATIVOS.md |
| URLs (este documento) | https://github.com/hernangonzalez93/mor-pocs/blob/main/docs/URLS.md |
| Licencia (MIT) | https://github.com/hernangonzalez93/mor-pocs/blob/main/LICENSE |

## Pantallas (para abrir en el navegador)

| Qué | URL | Para quién |
|---|---|---|
| **Tienda MoR** | http://localhost:7002/store | Comprador final: elige país, ve precios con todo incluido, paga. Incluye el chat asistente 🤖 |
| **Backoffice Pricing** | http://localhost:7002/admin | Equipo MoR: países, impuestos, fees, FX, promociones, catálogo, simulador 🔮, matriz y auditoría |
| **Panel del merchant (Checkout)** | http://localhost:7003/admin | Merchant: apariencia y temas, métodos de pago, snippets de integración, sesiones. Clave `sk_test_andes` |
| **Página de pago alojada** | http://localhost:7003/c/{session_id} | Comprador: el checkout. Con `?embed=1` es la versión para iframe |
| **Tienda del merchant** | http://localhost:7004 | Merchant: ejemplo de integración (widget, iframe, redirect) y chat asistente 🤖 |
| **Web del merchant simulada** | http://localhost:7001 | Merchant: su catálogo original en USD y un panel para cambiar precios |

## Documentación interactiva de las APIs (Swagger)

| Servicio | Swagger | Especificación OpenAPI |
|---|---|---|
| Pricing | http://localhost:7002/docs | http://localhost:7002/openapi.json |
| Checkout | http://localhost:7003/docs | http://localhost:7003/openapi.json |
| Web del merchant | http://localhost:7001/docs | http://localhost:7001/openapi.json |

## POC 1 · Pricing (puerto 7002)

**API pública**

| Método | URL | Qué hace |
|---|---|---|
| GET | http://localhost:7002/api/storefront/countries | Países activos para el selector |
| GET | http://localhost:7002/api/catalog?country=CL | Catálogo con el precio final del país (admite `&coupon=BIENVENIDO15`) |
| GET | http://localhost:7002/api/price-trends | Historial de cambios de precio |
| GET | http://localhost:7002/api/public-config | Configuración pública de la tienda |
| POST | http://localhost:7002/api/quote | Cotiza un carrito para un país (la usa el Checkout) |
| POST | http://localhost:7002/api/webhooks/catalog/andes-outdoor | Aviso del merchant "mi catálogo cambió" (cabecera `X-Webhook-Secret`) |

**API de administración** (prefijo `http://localhost:7002/api/admin`)

| URL | Qué hace |
|---|---|
| `/countries` · `/countries/{code}` | Países, impuestos, fees y terminación de precio |
| `/countries/{code}/duty-rules/{category}` | Aranceles por categoría |
| `/countries/{code}/simulate` | Simulador "¿qué pasa si…?" (no guarda nada) |
| `/fx` · `/fx/{currency}` · `/fx/refresh` | Tipos de cambio |
| `/promotions` · `/promotions/{id}` | Promociones y cupones |
| `/merchants` · `/merchants/{id}` · `/merchants/{id}/sync` · `/merchants/{id}/sync-runs` | Merchants y sincronización del catálogo |
| `/products` · `/categories` · `/price-matrix` | Productos, categorías y matriz de precios por país |
| `/audit` | Registro de cambios |

## POC 2 · Checkout (puerto 7003)

**API v1** (prefijo `http://localhost:7003/api/v1`; las rutas marcadas con 🔑 necesitan `Authorization: Bearer sk_…` o `pk_…`)

| Método | URL | Qué hace |
|---|---|---|
| POST | `/sessions` 🔑 | Crea una sesión de checkout (`sk_` o `pk_`) |
| GET | `/sessions` 🔑 | Lista las sesiones del merchant (`sk_`) |
| GET · PATCH | `/sessions/{id}` | Lee o actualiza la sesión (país, cupón, comprador, dirección, método) |
| POST | `/sessions/{id}/confirm` | Cobra |
| POST | `/sessions/{id}/cancel` | Cancela |
| POST | `/payments/{id}/simulate-complete` | Simula que el comprador pagó un voucher o una transferencia |
| GET | `/countries` | Países disponibles |
| GET | `/countries/{code}/form` 🔑 | Formulario y métodos de pago del país para ese merchant (`sk_` o `pk_`) |
| GET | `/payment-methods` | Catálogo de métodos de pago |
| GET · PUT | `/merchant` 🔑 | Configuración del merchant: tema, métodos y orígenes (`sk_`) |
| GET | `/audit` 🔑 | Registro de cambios del merchant (`sk_`) |
| GET · PUT | `/admin/countries` · `/admin/countries/{code}` | Configuración por país del MoR: formulario, métodos y plazo de entrega |

**Archivos para integrar**

| Qué | URL |
|---|---|
| SDK JS (widget y redirect) | http://localhost:7003/sdk/mor-checkout.js |

## MCP y chat asistente (puerto 7005)

| Qué | URL |
|---|---|
| Servidor MCP (*streamable HTTP*) | http://localhost:7005/mcp |
| Widget de chat para incrustar | http://localhost:7005/chat.js |
| Conectarlo a Claude Code | `claude mcp add --transport http mor-checkout http://localhost:7005/mcp` |

## Web del merchant simulada (puerto 7001)

| Método | URL | Qué hace |
|---|---|---|
| GET | http://localhost:7001/ | Página del catálogo con datos JSON-LD (la que lee Pricing) |
| GET | http://localhost:7001/feed.json | El mismo catálogo como feed JSON |
| GET | http://localhost:7001/api/products | Productos actuales |
| PATCH | http://localhost:7001/api/products/{sku} | Cambia un producto (por ejemplo, su precio) |
| POST | http://localhost:7001/api/randomize | Cambia precios al azar |
| POST | http://localhost:7001/api/reset | Vuelve al catálogo inicial |
| GET · PUT | http://localhost:7001/api/settings | Activa o desactiva el aviso por webhook al MoR |
| POST | http://localhost:7001/webhooks/mor | Recibe el aviso firmado "orden pagada" del Checkout |
| GET | http://localhost:7001/api/orders | Órdenes recibidas por webhook |
| GET | http://localhost:7001/api/events | Registro de eventos del merchant |

## Base de datos

| Qué | Dirección |
|---|---|
| PostgreSQL | `localhost:7432`. Bases `pricing` y `checkout`; usuario y clave en `docker-compose.yml` |

## Comunicación interna entre contenedores

Dentro de Docker los servicios se llaman por su nombre, no por `localhost`:

| Desde | Hacia | URL interna |
|---|---|---|
| Pricing | Web del merchant | `http://merchant-mock:8000/` |
| Web del merchant | Pricing (webhook de catálogo) | `http://pricing:8000/api/webhooks/catalog/andes-outdoor` |
| Checkout | Pricing (cotizar) | `http://pricing:8000/api/quote` |
| Checkout | Web del merchant (webhook de órdenes) | `http://merchant-mock:8000/webhooks/mor` |
| MCP | Checkout y Pricing | `http://checkout:8000` y `http://pricing:8000` |
