/*!
 * MoR Checkout SDK (POC) · widget embebible con un <script>.
 *
 *   <script src="http://localhost:7003/sdk/mor-checkout.js"></script>
 *   <div id="checkout"></div>
 *   <script>
 *     const checkout = MorCheckout.create({
 *       publishableKey: 'pk_test_andes',
 *       items: [{ sku: 'AO-JKT-001', quantity: 1 }],
 *       country: 'CL',
 *       appearance: { primary_color: '#14532d', border_radius: 12 },
 *       onReady: e => {}, onChange: e => {}, onSuccess: e => {}, onError: e => {},
 *     });
 *     checkout.mount('#checkout');
 *   </script>
 *
 * También: MorCheckout.redirect({...}) para la página alojada, y
 *          MorCheckout.mountSession('#el', 'cs_...') si tu backend ya creó la sesión.
 */
(function (global) {
  'use strict';
  var script = document.currentScript;
  var BASE = script ? new URL(script.src).origin : '';

  function createSession(opts, integration) {
    return fetch(BASE + '/api/v1/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + opts.publishableKey },
      body: JSON.stringify({
        items: opts.items, country: opts.country, coupon: opts.coupon, customer: opts.customer,
        appearance: opts.appearance, success_url: opts.successUrl, cancel_url: opts.cancelUrl,
        metadata: opts.metadata, integration: integration,
      }),
    }).then(function (r) {
      return r.json().then(function (data) {
        if (!r.ok) { var d = data.detail; throw new Error(typeof d === 'string' ? d : (d && d.message) || JSON.stringify(d)); }
        return data;
      });
    });
  }

  function Checkout(opts) {
    this.opts = opts || {};
    this.iframe = null;
    this.session = null;
    this._onMessage = this._onMessage.bind(this);
  }

  Checkout.prototype._emit = function (name, payload) {
    var cb = this.opts['on' + name];
    if (typeof cb === 'function') { try { cb(payload); } catch (e) { console.error(e); } }
  };

  Checkout.prototype._onMessage = function (ev) {
    var d = ev.data;
    if (ev.origin !== BASE || !d || d.source !== 'mor-checkout' || !this.session || d.sessionId !== this.session.id) return;
    if (d.type === 'resize' && this.iframe) this.iframe.style.height = Math.max(d.height, 200) + 'px';
    if (d.type === 'ready') this._emit('Ready', d);
    if (d.type === 'change' || d.type === 'country_changed') this._emit('Change', d);
    if (d.type === 'completed') this._emit('Success', d);
    if (d.type === 'pending') this._emit('Pending', d);
    if (d.type === 'payment_failed' || d.type === 'error') this._emit('Error', d);
  };

  Checkout.prototype._attach = function (target, session) {
    var el = typeof target === 'string' ? document.querySelector(target) : target;
    if (!el) throw new Error('MorCheckout: no existe el contenedor ' + target);
    this.session = session;
    var f = document.createElement('iframe');
    f.src = BASE + '/c/' + session.id + '?embed=1';
    f.title = 'Checkout';
    f.allow = 'payment';
    f.style.cssText = 'width:100%;border:0;min-height:520px;height:640px;display:block;background:transparent';
    el.innerHTML = '';
    el.appendChild(f);
    this.iframe = f;
    window.addEventListener('message', this._onMessage);
    return session;
  };

  Checkout.prototype.mount = function (target) {
    var self = this;
    return createSession(this.opts, 'widget').then(function (s) { return self._attach(target, s); })
      .catch(function (err) { self._emit('Error', { message: err.message }); throw err; });
  };

  Checkout.prototype.unmount = function () {
    window.removeEventListener('message', this._onMessage);
    if (this.iframe && this.iframe.parentNode) this.iframe.parentNode.removeChild(this.iframe);
    this.iframe = null;
  };

  global.MorCheckout = {
    version: '0.1.0',
    baseUrl: BASE,
    create: function (opts) { return new Checkout(opts); },
    mountSession: function (target, sessionId, callbacks) {
      var c = new Checkout(callbacks || {});
      return fetch(BASE + '/api/v1/sessions/' + sessionId).then(function (r) { return r.json(); })
        .then(function (s) { return c._attach(target, s) && c; });
    },
    redirect: function (opts) {
      return createSession(opts, 'hosted').then(function (s) { global.location.href = s.hosted_url; });
    },
  };
})(window);
