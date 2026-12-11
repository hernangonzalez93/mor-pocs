# Tecnologías usadas

> Volver al [README](../README.md) · Detalle de cada POC: [POC 1 · Pricing](POC-1-PRICING.md)
> y [POC 2 · Checkout](POC-2-CHECKOUT.md) · [Toques creativos](TOQUES-CREATIVOS.md) · [URLs](URLS.md)

## Resumen

| Capa | Tecnología | Por qué |
|---|---|---|
| Orquestación | **Docker Compose** | Todo se levanta con un comando y no hace falta instalar nada más que Docker. |
| Lenguaje backend | **Python 3.12** | Es legible y rápido de iterar en un POC. Su tipo `Decimal` permite calcular dinero sin errores de redondeo. |
| Framework web | **FastAPI** + **Uvicorn** | APIs REST con validación automática y documentación OpenAPI (Swagger) en `/docs` sin trabajo extra. |
| Validación | **Pydantic v2** | Define y valida los cuerpos de las peticiones (países, promociones, sesiones…). |
| Acceso a datos | **SQLAlchemy 2** (ORM) + **psycopg 3** | Modelos tipados. Sus eventos de sesión (`after_flush`) permiten auditar todo desde un solo lugar. |
| Base de datos | **PostgreSQL 16** | Una instancia con dos bases separadas (`pricing` y `checkout`): cada servicio es dueño de sus datos. |
| Cliente HTTP | **httpx** | Lo usan Checkout para cotizar en Pricing, Pricing para leer la web del merchant y el FX real, y los webhooks. |
| Agentes de IA | **SDK oficial de MCP** (FastMCP, transporte *streamable HTTP*) | Expone el checkout como herramientas que un agente (Claude u otro) puede llamar. |
| Frontend | **HTML + CSS + JavaScript sin frameworks** | Sin paso de compilación: cada pantalla es un archivo que se puede leer y modificar directamente. Los gráficos son SVG y el confeti usa Canvas. |
| Servidor estático | **nginx** | Sirve la tienda de ejemplo del merchant. |
| Tests | **pytest** + script de humo con la biblioteca estándar | 11 tests unitarios del motor de precios y 31 verificaciones de punta a punta. |

No se usan servicios de pago reales, claves externas ni nube: todo corre en tu máquina.
El único servicio externo opcional son los tipos de cambio reales, que provee open.er-api.com.

## Servicios y puertos

| Servicio | Puerto | Carpeta | Rol |
|---|---|---|---|
| `merchant-mock` | 7001 | `services/merchant-mock` | Simula la web del merchant "Andes Outdoor": catálogo de 8 productos en USD, con datos estructurados JSON-LD, un feed JSON y un panel para cambiar precios. Recibe los webhooks de órdenes. |
| `pricing` | 7002 | `services/pricing` | **POC 1**: el motor de precios, el backoffice y la tienda MoR. |
| `checkout` | 7003 | `services/checkout` | **POC 2**: la API de checkout, la página de pago, el SDK JS y el panel del merchant. |
| `demo-store` | 7004 | `services/demo-store` | Tienda del merchant que integra el checkout (widget, iframe o redirect) y el chat asistente que usa el MCP. |
| `checkout-mcp` | 7005 | `services/checkout-mcp` | Servidor MCP para agentes de IA. También sirve el widget de chat (`/chat.js`) que usan ambas tiendas. |
| `db` | 7432 | `infra/postgres` | PostgreSQL con las bases `pricing` y `checkout`. |

Se usan los puertos 7001 a 7005 para no chocar con otros proyectos habituales (3000, 5173, 5432, 8080…).

## Cómo se comunican

```mermaid
sequenceDiagram
  participant M as Web del merchant (7001)
  participant P as Pricing (7002)
  participant C as Checkout (7003)
  participant B as Comprador
  P->>M: Lee el catálogo (polling, webhook o manual)
  B->>P: Ve la tienda con precios del país
  B->>C: Crea una sesión de checkout (pk_)
  C->>P: /api/quote (cotiza carrito + país)
  B->>C: Cambia país / paga
  C->>P: Vuelve a cotizar antes de cobrar
  C->>M: Webhook firmado "orden pagada"
```

La regla de oro: **el Checkout nunca calcula precios**. Siempre pregunta a Pricing, así
hay una sola fuente de verdad para el monto que se cobra.

## Principios de diseño

1. **Abierto a extensión**: las piezas que cambian de un negocio a otro se registran
   como módulos intercambiables:
   - pasos del precio (`pipeline.py`)
   - adaptadores de catálogo (`adapters.py`)
   - proveedores de tipo de cambio (`fx.py`)
   - proveedores de pago (`payments.py`)
   - herramientas MCP (`server.py`)

   Agregar uno nuevo no requiere tocar los existentes.
2. **Dinero exacto**: todo el cálculo usa `Decimal`. El redondeo depende de la moneda: CLP, COP y otras se cobran sin decimales.
3. **Auditoría automática**: el registro de cambios se engancha a la capa de datos, no a
   cada endpoint, así que ningún cambio se escapa (ni los de procesos automáticos).
4. **Configuración en datos, no en código**: países, impuestos, fees, métodos de pago,
   formularios y temas viven en la base de datos y se editan desde los paneles.
5. **Arranque idempotente**: al iniciar, cada servicio crea las tablas, agrega columnas
   nuevas (`ensure_columns`) y carga datos de ejemplo solo si faltan. Se puede reiniciar sin perder nada.

## Estructura del repositorio

```
mor-pocs/
├── docker-compose.yml
├── infra/postgres/init.sql          # crea las bases pricing y checkout
├── scripts/smoke_test.py            # prueba de punta a punta (31 verificaciones)
├── docs/                            # esta documentación
└── services/
    ├── merchant-mock/               # web del merchant simulada
    ├── pricing/                     # POC 1
    │   ├── app/engine/              # motor de precios (funciones puras)
    │   ├── app/catalog/             # adaptadores y sincronización
    │   ├── app/static/              # tienda y backoffice
    │   └── tests/
    ├── checkout/                    # POC 2
    │   └── app/static/              # checkout, panel, SDK
    ├── checkout-mcp/                # servidor MCP
    └── demo-store/                  # tienda del merchant (nginx)
```
