/*!
 * Chat asistente de compras sobre el MCP del checkout (widget de una línea).
 *
 *   <script src="http://localhost:7005/chat.js"
 *           data-title="Asistente MoR Store"        nombre que se muestra
 *           data-brand="MoR Store"                  quién vende (saludos y despedida)
 *           data-color="#4f46e5" data-color2="#0ea5e9"   colores del degradado
 *           data-position="left"                    right (defecto) o left
 *           data-country="CL"></script>             país inicial opcional
 *
 *   API para la página: MorChat.open(), MorChat.setCountry('MX').
 *
 * Qué es real y qué es simulado:
 *  - REAL: las herramientas. Cada respuesta del asistente sale de llamar por JSON-RPC al
 *    servidor MCP (http://localhost:7005/mcp), igual que lo haría Claude u otro agente.
 *  - SIMULADO: el "cerebro". En vez de un modelo de IA, unas reglas simples interpretan
 *    frases en español y deciden qué herramienta llamar. Así la demo funciona sin claves
 *    de API. Para usar un modelo real, reemplaza `decide()` por una llamada al modelo
 *    pasándole la lista de herramientas (tools/list).
 *
 * El panel "🔧" de cada mensaje muestra la petición y la respuesta MCP exactas.
 */
(function () {
  'use strict';
  const SCRIPT = document.currentScript;
  const CFG = (SCRIPT && SCRIPT.dataset) || {};
  const MCP_URL = (SCRIPT ? new URL(SCRIPT.src).origin : 'http://localhost:7005') + '/mcp';
  const BRAND = CFG.brand || 'Andes Outdoor';
  const TITLE = CFG.title || `Asistente ${BRAND}`;
  const C1 = CFG.color || 'var(--mc1)', C2 = CFG.color2 || '#0f766e';
  const SIDE = CFG.position === 'left' ? 'left' : 'right';

  // ------------------------------------------------------------------ cliente MCP (JSON-RPC sobre HTTP)
  let rpcId = 0;
  async function rpc(method, params) {
    const body = { jsonrpc: '2.0', id: ++rpcId, method, params };
    const r = await fetch(MCP_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
      body: JSON.stringify(body),
    });
    const text = await r.text();
    let msg = null;
    for (const line of text.split('\n')) if (line.startsWith('data:')) msg = JSON.parse(line.slice(5)); // respuesta SSE
    if (!msg) msg = JSON.parse(text);                                                                // respuesta JSON
    if (msg.error) throw new Error(msg.error.message);
    return { request: body, result: msg.result };
  }

  async function callTool(name, args, { silent = false } = {}) {
    const t0 = performance.now();
    const { request, result } = await rpc('tools/call', { name, arguments: args });
    const ms = Math.round(performance.now() - t0);
    if (result.isError) {
      const err = new Error((result.content?.[0]?.text || 'Error de la herramienta').replace(/^Error executing tool \w+: /, ''));
      if (!silent) trace(name, args, request, result, ms, true);
      throw err;
    }
    const data = result.structuredContent
      ? (Object.keys(result.structuredContent).length === 1 && 'result' in result.structuredContent ? result.structuredContent.result : result.structuredContent)
      : JSON.parse(result.content[0].text);
    if (!silent) trace(name, args, request, result, ms, false);
    return data;
  }

  // ------------------------------------------------------------------ estado de la conversación
  const S = { country: null, coupon: null, cart: [], last: [], query: '', currency: null, session: null, poll: null, tools: [] };
  const NAMES = { CL: 'Chile', MX: 'México', BR: 'Brasil', CO: 'Colombia', PE: 'Perú', ES: 'España', GB: 'Reino Unido', US: 'Estados Unidos' };
  const COUNTRY_WORDS = [
    ['estados unidos', 'US'], ['eeuu', 'US'], ['usa', 'US'], ['nueva york', 'US'], ['miami', 'US'],
    ['reino unido', 'GB'], ['inglaterra', 'GB'], ['londres', 'GB'], ['uk', 'GB'],
    ['chile', 'CL'], ['santiago', 'CL'], ['mexico', 'MX'], ['cdmx', 'MX'], ['monterrey', 'MX'],
    ['brasil', 'BR'], ['brazil', 'BR'], ['sao paulo', 'BR'], ['rio de janeiro', 'BR'],
    ['colombia', 'CO'], ['bogota', 'CO'], ['medellin', 'CO'], ['peru', 'PE'], ['lima', 'PE'],
    ['espana', 'ES'], ['madrid', 'ES'], ['barcelona', 'ES'],
  ];
  const SYNONYMS = [
    [/carpa|tienda de campana|acampar|camping/, 'carpa'], [/chaqueta|campera|parka|cortaviento/, 'chaqueta'],
    [/bota|zapato|calzado|trekking/, 'botas'], [/mochila|morral/, 'mochila'], [/reloj|gps/, 'reloj'],
    [/linterna|frontal|luz/, 'linterna'], [/polar|abrigo|buzo|sueter/, 'polar'], [/botella|termo|agua/, 'botella'],
    [/\bropa\b|vestir/, 'apparel'], [/electronic/, 'electronics'], [/accesorio/, 'accessories'], [/equipo|equipamiento/, 'equipment'],
  ];
  const ORDINALS = { primer: 0, primera: 0, primero: 0, segund: 1, tercer: 2, cuart: 3, quint: 4, ultim: -1 };
  const NUMBERS = { un: 1, una: 1, uno: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5 };

  const norm = s => s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  const money = (v, cur) => new Intl.NumberFormat('es', { style: 'currency', currency: cur || S.currency || 'USD' }).format(Number(v));
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ------------------------------------------------------------------ el "cerebro" de reglas
  async function decide(text) {
    const t = norm(text);
    let replied = false;

    if (/\b(hola|buenas|hey)\b/.test(t) && t.length < 20) return say(`¡Hola! 👋 Soy el asistente de ${BRAND}. Pregúntame por un producto y tu país, por ejemplo: <em>"¿Qué carpas tienen para Chile?"</em>`);
    if (/ayuda|que puedes|como funciona|que haces/.test(t)) return say(HELP);
    if (/vaci|borra|limpia/.test(t) && /carrito/.test(t)) { S.cart = []; return say('🧹 Vacié tu carrito.'); }

    // País
    const country = COUNTRY_WORDS.find(([w]) => new RegExp(`\\b${w}\\b`).test(t))?.[1];
    if (country && country !== S.country) {
      S.country = country;
      if (S.session && S.session.status === 'open') {
        const r = await callTool('change_checkout_country', { session_id: S.session.id, country });
        S.session.currency = r.currency; S.currency = r.currency;
        say(`🌎 Cambié tu checkout a <b>${NAMES[country]}</b>. Nuevo total: <b>${money(r.total, r.currency)}</b>.<br>Medios de pago: ${esc(r.payment_methods.join(', '))}. El mismo link sigue sirviendo.`);
        replied = true;
      } else if (S.cart.length && !/link|pag|compr|checkout/.test(t)) {
        await quote(`🌎 Perfecto, ahora en <b>${NAMES[country]}</b>. Recalculé tu carrito:`);
        return;
      }
    }

    // Cupón
    const coupon = text.match(/cup[oó]n\s+([A-Za-z0-9]+)/i)?.[1] || text.match(/\b([A-Z]{4,}\d{1,3})\b/)?.[1];
    if (coupon) { S.coupon = coupon.toUpperCase(); if (!/link|pag|compr|agreg|busc|tien/.test(t)) { if (S.cart.length) return quote(`🏷️ Apliqué el cupón <b>${esc(S.coupon)}</b>:`); return say(`🏷️ Guardé el cupón <b>${esc(S.coupon)}</b>, lo aplicaré a tu compra.`); } }

    if (/paises|pais(es)? (envian|venden)|a donde (envian|venden)|donde venden|envian a/.test(t)) return countries();
    if (/\bestado\b|ya pague|\bpague\b|se pago|ya pagu|confirmad/.test(t)) return status();

    const needCountry = () => { if (!S.country) { say('¿A qué país lo enviamos? Así te doy el precio final con impuestos incluidos (ej. <em>Chile, México, Brasil, España…</em>).'); return true; } return false; };

    // Agregar al carrito
    const wantsAdd = /agreg|anad|suma|me llevo|lo llevo|la llevo|llevo|quiero|compro|dame/.test(t);
    const wantsPay = /link|pagar|pago|checkout|finaliz|cerrar (la )?compra|comprar ya|cobr/.test(t);
    const query = SYNONYMS.find(([re]) => re.test(t))?.[1];
    const qty = Number(t.match(/(\d+)\s*(unidades|u\b|x\b)/)?.[1] || t.match(/x\s*(\d+)/)?.[1]) || NUMBERS[t.match(/\b(dos|tres|cuatro|cinco)\b/)?.[1]] || 1;
    const ordKey = Object.keys(ORDINALS).find(k => new RegExp(`\\b${k}`).test(t));
    const idxNum = t.match(/(?:la|el|numero|#|n°)\s*(\d)\b/)?.[1];
    const ref = ordKey !== undefined ? ORDINALS[ordKey] : idxNum ? Number(idxNum) - 1 : /\b(esa|ese|eso|esta|este)\b/.test(t) && S.last.length === 1 ? 0 : null;

    if (wantsAdd && (ref !== null || query) && !(wantsPay && ref === null && !query)) {
      if (needCountry()) return;
      let pick = ref !== null && S.last.length ? S.last.at(ref) : null;
      if (!pick && query) {
        const r = await callTool('search_catalog', { country: S.country, query, coupon: S.coupon });
        S.currency = r.currency; S.last = r.products; S.query = query;
        if (r.products.length === 1) pick = r.products[0];
        else return showProducts(r, `Encontré ${r.products.length} opciones. ¿Cuál agrego? (di <em>"la primera"</em>, <em>"la 2"</em>…)`);
      }
      if (!pick) return say('¿Cuál producto agrego? Primero búscalo, por ejemplo: <em>"muéstrame mochilas"</em>.');
      const line = S.cart.find(i => i.sku === pick.sku);
      line ? (line.quantity += qty) : S.cart.push({ sku: pick.sku, quantity: qty, name: pick.name });
      if (wantsPay) return checkout(text);
      return quote(`🛒 Agregué <b>${qty} × ${esc(pick.name)}</b>. Tu carrito con todo incluido:`, true);
    }

    if (wantsPay) {
      if (needCountry()) return;
      if (!S.cart.length && S.last.length === 1) S.cart.push({ sku: S.last[0].sku, quantity: 1, name: S.last[0].name });
      if (!S.cart.length) return say('Tu carrito está vacío. Dime qué quieres comprar, por ejemplo: <em>"agrega la carpa"</em>.');
      return checkout(text);
    }

    if (/total|cuanto|carrito|cotiz|resumen|desglose|impuesto/.test(t) && S.cart.length) return quote('🧾 Tu carrito:');

    // Búsqueda (por defecto)
    if (replied && !query) return;
    if (needCountry()) return;
    const r = await callTool('search_catalog', { country: S.country, query: query || '', coupon: S.coupon });
    S.currency = r.currency; S.last = r.products; S.query = query || '';
    if (!r.products.length) return say(`No encontré "${esc(text)}" en el catálogo. Prueba con <em>carpa, botas, mochila, reloj, linterna, polar, botella</em> o <em>"todo el catálogo"</em>.`);
    showProducts(r, query ? `Esto tengo para <b>${NAMES[S.country]}</b>, con aranceles, impuestos y envío incluidos:` : `Este es el catálogo para <b>${NAMES[S.country]}</b>, todo incluido:`);
  }

  // ------------------------------------------------------------------ acciones
  async function countries() {
    const list = await callTool('list_countries', {});
    say('Vendemos a estos países (precio final en su moneda, sin sorpresas en aduana):' +
      `<ul>${list.map(c => `<li><b>${esc(c.name)}</b> (${esc(c.currency)}) · ${esc(c.payment_methods.join(', '))}</li>`).join('')}</ul>`);
  }

  async function quote(intro, offerPay = false) {
    const q = await callTool('quote_cart', { country: S.country, items: S.cart.map(({ sku, quantity }) => ({ sku, quantity })), coupon: S.coupon });
    S.currency = q.currency;
    const T = q.totals, row = (label, v) => (Number(v) ? `<tr><td>${label}</td><td>${money(v, q.currency)}</td></tr>` : '');
    say(`${intro}
      <table class="mc-tbl">${q.lines.map(l => `<tr><td>${l.quantity} × ${esc(l.name)}</td><td>${money(l.total, q.currency)}</td></tr>`).join('')}
      <tr class="mc-sep"><td colspan="2"></td></tr>
      ${row(Number(T.discount) ? 'Productos (ya con descuento)' : 'Productos', T.goods)}
      ${row('Aranceles', T.duty)}${row('Impuestos', T.tax)}${row('Fees y envío', T.fees)}${row('Ajuste de precio', T.rounding)}
      <tr class="mc-total"><td>Total</td><td>${money(T.total, q.currency)}</td></tr></table>
      ${Number(T.savings) ? `<div class="mc-hint">🏷️ Ahorras ${money(T.savings, q.currency)} con las promociones.</div>` : ''}`
      + (offerPay ? '<div class="mc-hint">¿Te genero el link de pago? Escribe <em>"dame el link"</em>.</div>' : ''));
  }

  async function checkout(text) {
    const email = text.match(/[\w.+-]+@[\w-]+\.[\w.]+/)?.[0];
    const s = await callTool('create_checkout', { country: S.country, items: S.cart.map(({ sku, quantity }) => ({ sku, quantity })), email, coupon: S.coupon });
    S.session = { id: s.session_id, status: 'open', currency: s.currency };
    say(`✅ Listo. Tu link de pago para <b>${NAMES[S.country]}</b>:
      <a class="mc-pay" href="${esc(s.payment_link)}" target="_blank" rel="noopener">Pagar ${money(s.total, s.currency)} →</a>
      <div class="mc-hint">Medios disponibles: ${esc(s.payment_methods.join(', '))}. Se abre la página segura del MoR; yo nunca veo tu tarjeta.
      Si cambias de idea sobre el país, dime <em>"mejor a México"</em> y actualizo este mismo link.</div>`);
    watch();
  }

  async function status() {
    if (!S.session) return say('Aún no hemos creado un checkout. Cuando quieras, dime <em>"dame el link de pago"</em>.');
    const s = await callTool('get_checkout_status', { session_id: S.session.id });
    S.session.status = s.status;
    const label = { open: '⏳ Esperando el pago', pending_payment: '🕒 Pago pendiente (voucher o transferencia)', completed: '🎉 Pagado', expired: '⌛ Vencido', canceled: '✖️ Cancelado' }[s.status] || s.status;
    say(`${label} · ${money(s.total, s.currency)} (${NAMES[s.country] || s.country}).`);
  }

  // Tras dar el link, el asistente consulta el estado en silencio y avisa cuando se paga.
  function watch() {
    clearInterval(S.poll);
    const id = S.session.id, until = Date.now() + 15 * 60 * 1000;
    S.poll = setInterval(async () => {
      if (Date.now() > until || !S.session || S.session.id !== id) return clearInterval(S.poll);
      try {
        const s = await callTool('get_checkout_status', { session_id: id }, { silent: true });
        if (s.status !== S.session.status && ['completed', 'pending_payment'].includes(s.status)) {
          S.session.status = s.status;
          if (s.status === 'completed') {
            clearInterval(S.poll);
            S.cart = [];
            await callTool('get_checkout_status', { session_id: id }); // deja la llamada visible en el registro
            say(`🎉 ¡Recibí la confirmación! Tu pago de <b>${money(s.total, s.currency)}</b> está aprobado. Te llegará un correo con el seguimiento. ¡Gracias por comprar en ${BRAND}!`);
          } else say('🕒 Veo tu pago como <b>pendiente</b>: cuando el banco o el comercio lo confirme, te aviso aquí.');
        }
      } catch { /* reintenta en el próximo ciclo */ }
    }, 4000);
  }

  function showProducts(r, intro) {
    say(`${intro}<div class="mc-prods">${r.products.map((p, i) => `
      <div class="mc-prod"><span class="mc-n">${i + 1}</span><div class="mc-pn">${esc(p.name)}
        ${p.promotions.length ? `<small>🏷️ ${esc(p.promotions.join(' · '))}</small>` : ''}</div>
        <div class="mc-pp">${p.list_price !== p.price ? `<s>${money(p.list_price, r.currency)}</s>` : ''}<b>${money(p.price, r.currency)}</b></div>
        <button data-say="agrega la ${i + 1}">+</button></div>`).join('')}</div>`);
  }

  const HELP = `Puedo buscar productos, darte el precio final en tu país y generarte un link de pago. Prueba:
    <ul><li>"¿Qué carpas tienen para Chile?"</li><li>"Agrega la primera"</li><li>"¿Cuánto es en total?"</li>
    <li>"Dame el link de pago"</li><li>"Mejor envíalo a México"</li><li>"¿A qué países envían?"</li><li>"Usa el cupón BIENVENIDO15"</li></ul>
    <span class="mc-hint">Soy un asistente de demostración con reglas simples: el razonamiento es simulado, pero las herramientas MCP que llamo son reales (ábrelas en 🔧).</span>`;

  // ------------------------------------------------------------------ interfaz
  const css = `
  #mc-fab,#mc{--mc1:${C1};--mc2:${C2};--mcs:color-mix(in srgb,var(--mc1) 10%,#fff);--mcl:color-mix(in srgb,var(--mc1) 25%,#fff);--mct:color-mix(in srgb,var(--mc1) 85%,#000)}
  #mc-fab{position:fixed;${SIDE}:22px;bottom:22px;z-index:50;border:0;border-radius:999px;padding:13px 18px;background:linear-gradient(135deg,var(--mc1),var(--mc2));color:#fff;font-weight:600;box-shadow:0 10px 30px rgba(15,23,42,.3);cursor:pointer}
  #mc-fab small{display:block;font-weight:400;opacity:.8;font-size:11px}
  #mc{position:fixed;${SIDE}:22px;bottom:22px;z-index:51;width:410px;max-width:calc(100vw - 24px);height:640px;max-height:calc(100vh - 44px);background:#fff;border-radius:18px;box-shadow:0 24px 60px rgba(15,23,42,.35);display:none;flex-direction:column;overflow:hidden;font-size:13.5px}
  #mc.open{display:flex}
  #mc header{background:linear-gradient(135deg,var(--mc1),var(--mc2));color:#fff;padding:12px 14px;display:flex;gap:10px;align-items:center}
  #mc header .av{width:34px;height:34px;border-radius:50%;background:rgba(255,255,255,.18);display:grid;place-items:center;font-size:18px}
  #mc header .st{font-size:11px;opacity:.85} #mc header .dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:#facc15;margin-right:4px}
  #mc header .dot.ok{background:#4ade80} #mc header button{margin-left:auto;background:transparent;border:0;color:#fff;font-size:20px;cursor:pointer;padding:0 4px}
  #mc .ctx{background:var(--mcs);border-bottom:1px solid var(--mcl);padding:6px 14px;font-size:11.5px;color:var(--mct);display:flex;gap:10px;flex-wrap:wrap}
  #mc-msgs{flex:1;overflow:auto;padding:14px;display:flex;flex-direction:column;gap:10px;background:#f8fafc}
  .mc-m{max-width:88%;padding:9px 12px;border-radius:14px;line-height:1.45;animation:mcIn .25s ease}
  @keyframes mcIn{from{opacity:0;transform:translateY(6px)}}
  .mc-u{align-self:flex-end;background:var(--mc1);color:#fff;border-bottom-right-radius:4px}
  .mc-a{align-self:flex-start;background:#fff;border:1px solid #e2e8f0;border-bottom-left-radius:4px}
  .mc-a ul{margin:6px 0;padding-left:18px} .mc-hint{color:#64748b;font-size:12px;margin-top:6px}
  .mc-tools{display:flex;flex-direction:column;gap:4px;margin-bottom:6px}
  .mc-tools details{background:#0f172a;color:#e2e8f0;border-radius:8px;font-size:11.5px}
  .mc-tools summary{cursor:pointer;padding:5px 8px;font-family:ui-monospace,monospace;list-style:none}
  .mc-tools summary::-webkit-details-marker{display:none}
  .mc-tools details.err summary{color:#fca5a5}
  .mc-tools pre{margin:0;padding:6px 8px 8px;white-space:pre-wrap;word-break:break-all;max-height:220px;overflow:auto;background:transparent;color:#cbd5e1;font-size:11px}
  .mc-tbl{width:100%;border-collapse:collapse;margin-top:6px} .mc-tbl td{padding:2px 0} .mc-tbl td:last-child{text-align:right;white-space:nowrap}
  .mc-sep td{border-top:1px dashed #cbd5e1;padding:0} .mc-total td{font-weight:700;border-top:1px solid #0f172a;padding-top:4px}
  .mc-prods{display:flex;flex-direction:column;gap:6px;margin-top:8px}
  .mc-prod{display:flex;gap:8px;align-items:center;border:1px solid #e2e8f0;border-radius:10px;padding:6px 8px}
  .mc-n{width:20px;height:20px;border-radius:50%;background:var(--mcl);color:var(--mct);font-size:11px;display:grid;place-items:center;flex:none}
  .mc-pn{flex:1} .mc-pn small{display:block;color:#b45309;font-size:11px}
  .mc-pp{text-align:right;white-space:nowrap} .mc-pp s{display:block;color:#94a3b8;font-size:11px}
  .mc-prod button{border-radius:50%;width:26px;height:26px;padding:0;border:1px solid var(--mc1);color:var(--mc1);background:#fff;font-weight:700}
  .mc-pay{display:block;text-align:center;margin:8px 0 2px;padding:10px;border-radius:10px;background:var(--mc1);color:#fff;text-decoration:none;font-weight:600}
  .mc-typing{align-self:flex-start;color:#64748b;font-size:12px}
  #mc-chips{display:flex;gap:6px;overflow-x:auto;padding:8px 12px 0;background:#fff}
  #mc-chips button{flex:none;border-radius:999px;border:1px solid var(--mcl);background:var(--mcs);color:var(--mct);font-size:12px;padding:5px 10px}
  #mc form{display:flex;gap:8px;padding:10px 12px 12px;background:#fff}
  #mc form input{flex:1;border-radius:999px;border:1px solid #cbd5e1;padding:9px 14px}
  #mc form button{border-radius:999px;background:var(--mc1);color:#fff;border:0;padding:0 16px}`;

  const root = document.createElement('div');
  root.innerHTML = `<style>${css}</style>
    <button id="mc-fab">🤖 Compra con un asistente IA<small>${esc(CFG.subtitle || 'te ayudo a elegir y pagar')}</small></button>
    <section id="mc" aria-label="Asistente de compras">
      <header><div class="av">🤖</div><div><b>${esc(TITLE)}</b><div class="st"><span class="dot" id="mc-dot"></span><span id="mc-st">Conectando al MCP…</span></div></div>
        <button id="mc-x" title="Cerrar">×</button></header>
      <div class="ctx"><span>🌎 <b id="mc-c">País: —</b></span><span>🛒 <b id="mc-k">0 ítems</b></span><span>🏷️ <b id="mc-cp">sin cupón</b></span></div>
      <div id="mc-msgs"></div>
      <div id="mc-chips"></div>
      <form id="mc-f"><input id="mc-i" placeholder="Escribe, por ejemplo: ¿qué carpas tienen para Chile?" autocomplete="off"><button>➤</button></form>
    </section>`;
  document.body.appendChild(root);

  const $ = id => document.getElementById(id);
  const msgs = $('mc-msgs');
  let pendingTools = [];

  function trace(name, args, request, result, ms, isErr) {
    const a = Object.entries(args).filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(', ');
    let shown = result;
    try { shown = { ...result, content: result.content.map(c => (c.type === 'text' ? { ...c, text: JSON.parse(c.text) } : c)) }; } catch { /* texto plano */ }
    pendingTools.push(`<details class="${isErr ? 'err' : ''}"><summary>🔧 ${esc(name)}(${esc(a)}) · ${ms} ms</summary><pre>→ POST ${MCP_URL}\n${esc(JSON.stringify(request, null, 2))}\n\n← ${esc(JSON.stringify(shown, null, 2))}</pre></details>`);
  }

  function say(html) {
    const m = document.createElement('div');
    m.className = 'mc-m mc-a';
    m.innerHTML = (pendingTools.length ? `<div class="mc-tools">${pendingTools.join('')}</div>` : '') + html;
    pendingTools = [];
    msgs.appendChild(m);
    msgs.scrollTop = msgs.scrollHeight;
    refreshCtx();
  }

  function refreshCtx() {
    $('mc-c').textContent = S.country ? `${NAMES[S.country]} (${S.currency || '…'})` : 'País: —';
    const n = S.cart.reduce((a, i) => a + i.quantity, 0);
    $('mc-k').textContent = `${n} ítem${n === 1 ? '' : 's'}`;
    $('mc-cp').textContent = S.coupon || 'sin cupón';
    const chips = !S.country ? ['¿Qué carpas tienen para Chile?', 'Muéstrame botas para México', '¿A qué países envían?']
      : !S.cart.length && !S.last.length ? ['¿Qué carpas tienen?', 'Todo el catálogo', 'Muéstrame botas', '¿A qué países envían?']
      : !S.cart.length ? ['Agrega la primera', 'Todo el catálogo', S.country === 'BR' ? 'Mejor para Chile' : 'Mejor para Brasil', 'Usa el cupón BIENVENIDO15']
      : !S.session ? ['Dame el link de pago', '¿Cuánto es en total?', 'Agrega una linterna', S.country === 'ES' ? 'Mejor envíalo a Perú' : 'Mejor envíalo a España']
      : ['¿Ya se pagó?', `Mejor envíalo a ${S.country === 'MX' ? 'Chile' : 'México'}`, 'Vaciar carrito', 'Ayuda'];
    $('mc-chips').innerHTML = chips.map(c => `<button type="button" data-say="${esc(c)}">${esc(c)}</button>`).join('');
  }

  let busy = false;
  async function send(text) {
    text = text.trim();
    if (!text || busy) return;
    busy = true;
    const u = document.createElement('div');
    u.className = 'mc-m mc-u'; u.textContent = text; msgs.appendChild(u);
    const typing = document.createElement('div');
    typing.className = 'mc-typing'; typing.textContent = 'El asistente está usando sus herramientas…'; msgs.appendChild(typing);
    msgs.scrollTop = msgs.scrollHeight;
    try { await decide(text); }
    catch (e) { say(`⚠️ No pude completar eso: ${esc(e.message)}`); }
    finally { typing.remove(); busy = false; if (pendingTools.length) say(''); }
  }

  $('mc-f').onsubmit = e => { e.preventDefault(); const v = $('mc-i').value; $('mc-i').value = ''; send(v); };
  root.addEventListener('click', e => { const b = e.target.closest('[data-say]'); if (b) send(b.dataset.say); });
  $('mc-x').onclick = () => { $('mc').classList.remove('open'); $('mc-fab').style.display = ''; };

  let connected = false;
  $('mc-fab').onclick = async () => {
    $('mc').classList.add('open'); $('mc-fab').style.display = 'none'; $('mc-i').focus();
    if (connected) return;
    connected = true;
    try {
      // Saludo del protocolo MCP: initialize + tools/list (lo mismo que hace Claude al conectarse).
      const init = await rpc('initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'andes-demo-chat', version: '0.1' } });
      const list = await rpc('tools/list', {});
      S.tools = list.result.tools;
      $('mc-dot').classList.add('ok');
      $('mc-st').textContent = `Conectado a ${init.result.serverInfo.name} · ${S.tools.length} herramientas`;
      pendingTools.push(`<details><summary>🔌 initialize + tools/list · ${S.tools.length} herramientas</summary><pre>${esc(S.tools.map(t => `• ${t.name}: ${t.description.split('\n')[0]}`).join('\n'))}</pre></details>`);
      const guess = { 'America/Santiago': 'CL', 'America/Mexico_City': 'MX', 'America/Sao_Paulo': 'BR', 'America/Bogota': 'CO', 'America/Lima': 'PE', 'Europe/Madrid': 'ES', 'Europe/London': 'GB' }[Intl.DateTimeFormat().resolvedOptions().timeZone];
      say(`¡Hola! 👋 Soy el asistente de compras de <b>${BRAND}</b>. Te ayudo a encontrar productos, te doy el <b>precio final en tu país</b> (con aranceles e impuestos incluidos) y te genero un link de pago seguro.
        ${S.country ? `<div class="mc-hint">Te muestro precios para <b>${NAMES[S.country]}</b>. Si envías a otro país, solo dímelo.</div>` : guess ? `<div class="mc-hint">¿Compras desde ${NAMES[guess]}? Dímelo y te muestro los precios en su moneda.</div>` : ''}`);
    } catch (e) {
      connected = false;
      $('mc-st').textContent = 'Sin conexión con el MCP';
      say(`⚠️ No pude conectarme al servidor MCP en ${MCP_URL}. ¿Están levantados los contenedores? (${esc(e.message)})`);
    }
  };
  // API para la página anfitriona (ej. la tienda MoR sincroniza su selector de país).
  window.MorChat = {
    open: () => $('mc-fab').click(),
    async setCountry(code) {
      if (!NAMES[code] || code === S.country || (S.session && S.session.status === 'open')) return;
      S.country = code; S.currency = null; refreshCtx();
      if (!connected || busy || (!S.cart.length && !S.last.length)) return;
      busy = true;
      try {
        if (S.cart.length) await quote(`🌎 Cambiaste el envío a <b>${NAMES[code]}</b>. Recalculé tu carrito:`);
        else {
          const r = await callTool('search_catalog', { country: code, query: S.query, coupon: S.coupon });
          S.currency = r.currency; S.last = r.products;
          showProducts(r, `🌎 Cambiaste el envío a <b>${NAMES[code]}</b>. Estos son los nuevos precios:`);
        }
      } catch (e) { say(`⚠️ ${esc(e.message)}`); } finally { busy = false; }
    },
  };
  if (NAMES[CFG.country]) S.country = CFG.country;
  refreshCtx();
})();
