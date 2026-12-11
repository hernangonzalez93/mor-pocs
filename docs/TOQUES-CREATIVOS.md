# Toques creativos de las POC

Además de cumplir los requisitos, las dos POC tienen detalles pensados para que comprar
sea más claro y agradable para el comprador, y configurar sea más fácil para el MoR y el merchant.

> Volver al [README](../README.md) · Ver también [Tecnologías](TECNOLOGIAS.md),
> [POC 1 · Pricing](POC-1-PRICING.md) y [POC 2 · Checkout](POC-2-CHECKOUT.md) · [URLs](URLS.md).

## Pricing

- **"¿Por qué este precio?"**: cada producto de la tienda tiene un botón que abre un
  gráfico animado en cascada. El gráfico muestra cómo el precio del merchant se convierte en el total:
  producto → promoción → arancel → impuesto → fees → redondeo, con la explicación
  de cada paso. Es como desarmar el precio pieza por pieza.
- **Precios atractivos por país**: Chile termina en 990, EE.UU. en .99, España en .95 y México en 9.
  El redondeo siempre va hacia arriba y el ajuste se muestra aparte, como "Ajuste de precio".
  Se configura en Backoffice → Países, en la columna "Terminación precio".
- **Simulador "¿qué pasa si…?"**: es una pestaña nueva del backoffice (🔮). Tiene controles para el arancel, el
  impuesto, el fee, el spread y el tipo de cambio. Al moverlos se ve al instante cómo cambian los precios, el
  ingreso del MoR y lo recaudado en impuestos. Trae escenarios de un clic, como "Dólar +10%",
  y no guarda nada hasta que pulses "Aplicar".
- **Historial y precios en vivo**: los productos muestran etiquetas como "⬇ Bajó 12.6%". Si el merchant
  cambia un precio, la tienda lo muestra en segundos sin recargar la página y avisa del cambio.
- **País automático**: en la primera visita, la tienda detecta el país del comprador por la
  zona horaria o el idioma del navegador.

## Checkout

- **Tarjeta animada**: la tarjeta se dibuja mientras escribes. Cambia de color según la marca (VISA,
  Mastercard, Amex) y gira para mostrar el CVC. El número y la fecha se formatean solos.
- **Barra de progreso**: una barra recorre los pasos Contacto → Envío → Pago y marca cada uno al completarlo.
- **Confianza al comprar**: muestra la garantía "sin sorpresas en aduana", una fecha estimada de entrega
  ("Llega entre el vie 18 dic y el jue 24 dic") y el equivalente referencial en dólares.
- **Sugerencia de país**: aparece un aviso del tipo "¿Compras desde México? Ver total en MXN".
- **Galería de temas**: el panel del merchant ofrece 6 temas que se aplican con un clic y tienen vista previa, incluido uno
  oscuro ("Noche").
- **Asistente de compras por chat (MCP)**: en la tienda del MoR y en la del merchant, un chat busca productos, da el
  precio final del país, aplica cupones, genera el link de pago, cambia el país del mismo link
  y avisa cuando el pago se aprueba. Cada respuesta muestra (🔧) la llamada MCP real que hizo.
- **Celebración al pagar**: al completar el pago aparece confeti con los colores del merchant y un recibo detallado que se puede imprimir.

## Dónde verlo

Con los contenedores levantados (`docker compose up -d --build`):

| Qué | Dónde |
|---|---|
| "¿Por qué este precio?", precios atractivos, historial, precios en vivo, país automático | http://localhost:7002/store (botón 📊 en cada producto) |
| Simulador | http://localhost:7002/admin → pestaña 🔮 Simulador |
| Chat asistente con MCP | http://localhost:7002/store (abajo a la izquierda) y http://localhost:7004 (abajo a la derecha) → botón 🤖 "Compra con un asistente IA" |
| Galería de temas | http://localhost:7003/admin (clave `sk_test_andes`) → Apariencia |
| Tarjeta animada, progreso, entrega, USD, confeti y recibo | Agrega productos en la tienda y pulsa pagar (tarjeta de prueba `4242 4242 4242 4242`) |
| Precios en vivo | Cambia un precio en http://localhost:7001 con la tienda abierta. Si no está marcado "Avisar al MoR por webhook", el cambio llega en el siguiente sondeo (hasta ~30 s) |
