// Utilidades compartidas por las pantallas del POC de Pricing.
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function actor() { return localStorage.getItem('mor-actor') || 'admin:demo'; }

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Actor': actor() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    throw new Error(typeof d === 'string' ? d : (d?.message || JSON.stringify(d || data)));
  }
  return data;
}

const ZERO_DEC = new Set(['CLP', 'COP', 'JPY', 'KRW', 'PYG']);
function fmt(amount, currency) {
  const n = Number(amount);
  const dec = ZERO_DEC.has(currency) ? 0 : 2;
  try {
    return new Intl.NumberFormat('es', { style: 'currency', currency, minimumFractionDigits: dec, maximumFractionDigits: dec }).format(n);
  } catch { return `${currency} ${n.toFixed(dec)}`; }
}

function toast(msg, isError = false) {
  let t = $('#toast');
  if (!t) { t = document.createElement('div'); t.id = 'toast'; document.body.appendChild(t); }
  t.textContent = msg; t.className = 'show' + (isError ? ' error' : '');
  clearTimeout(t._h); t._h = setTimeout(() => { t.className = ''; }, 3500);
}

async function guard(fn) {
  try { return await fn(); } catch (e) { toast(e.message, true); throw e; }
}

function when(iso) { return iso ? new Date(iso).toLocaleString('es') : '—'; }
