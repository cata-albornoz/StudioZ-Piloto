/* Studio Z - Frontend. Todos los precios vienen del servidor (app.py). */
const $ = id => document.getElementById(id);
const money = n => '$' + Number(n || 0).toLocaleString('es-CL');
const KEY = 'studioz_carrito';
const ETIQ = {nombre:'Nombre completo', email:'Correo electrónico', telefono:'Teléfono', rut:'RUT',
              direccion:'Dirección', comuna:'Comuna', region:'Región', metodo_pago:'Medio de pago'};
const state = {cat: null, categoria: null, carrito: [], resumen: null, precioSeq: 0};

/* ── Utilidades ─────────────────────────────────────────── */
async function api(url, body) {
  const opt = body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)};
  let r, data = {};
  try { r = await fetch(url, opt); } catch { throw new Error('Sin conexión. Revisa tu internet e intenta de nuevo'); }
  try { data = await r.json(); } catch {}
  if (!r.ok) { const e = new Error(data.error || 'Ocurrió un error, intenta nuevamente'); e.campos = data.campos || {}; throw e; }
  return data;
}
function aviso(id, msg, tipo) { const n = $(id); n.textContent = msg; n.className = 'notice ' + (tipo || ''); }
function opciones(select, valores, etiqueta) {
  select.replaceChildren(...valores.map(v => { const o = document.createElement('option'); o.value = v; o.textContent = etiqueta ? etiqueta(v) : v; return o; }));
}
function guardar() { try { localStorage.setItem(KEY, JSON.stringify(state.carrito)); } catch {} }
function cargarGuardado() { try { const c = JSON.parse(localStorage.getItem(KEY) || '[]'); state.carrito = Array.isArray(c) ? c : []; } catch { state.carrito = []; } }

/* ── Navegación ─────────────────────────────────────────── */
function show(view, source) {
  if (!$(view)) view = 'home';
  document.querySelectorAll('.view').forEach(el => el.classList.toggle('active', el.id === view));
  document.querySelectorAll('.site-nav button').forEach(el => el.classList.toggle('active', el === source || (!source && el.dataset.view === view && !el.dataset.category)));
  if (view === 'cart') renderCarrito();
  window.scrollTo({top:0, behavior:'smooth'});
}
document.addEventListener('click', ev => {
  const b = ev.target.closest('[data-view]');
  if (!b) return;
  ev.preventDefault();
  if (b.dataset.category) { state.categoria = b.dataset.category; poblarProductos(); }
  else if (b.dataset.view === 'production' && !b.closest('.site-nav')) { state.categoria = null; poblarProductos(); }
  show(b.dataset.view, b.closest('.site-nav') ? b : null);
});

function renderNav() {
  const cats = [...new Set(state.cat.productos.map(p => p.categoria))];
  $('nav-cats').replaceChildren(...cats.map(c => {
    const b = document.createElement('button'); b.dataset.view = 'production'; b.dataset.category = c; b.textContent = c; return b;
  }));
}

/* ── Producción (datos del catálogo en app.py) ──────────── */
const productoActual = () => state.cat.productos.find(p => p.id === $('product-type').value);

function poblarProductos() {
  const lista = state.cat.productos.filter(p => !state.categoria || p.categoria === state.categoria);
  $('production-empty').hidden = lista.length > 0;
  $('production-fields').hidden = lista.length === 0;
  opciones($('product-type'), lista.map(p => p.id), id => lista.find(p => p.id === id).nombre);
  poblarOpciones();
}
function poblarOpciones() {
  const p = productoActual(); if (!p) return;
  opciones($('product-size'), p.tamanos);
  opciones($('product-quantity'), p.cantidades, n => n + ' unidades');
  opciones($('product-material'), Object.keys(p.materiales));
  $('product-img').src = p.imagen || '/static/img/stickers.png';
  $('product-img').onerror = function () { this.onerror = null; this.src = '/static/img/stickers.png'; };
  actualizarPrecio();
}
async function actualizarPrecio() {
  const p = productoActual(); if (!p) return;
  const seq = ++state.precioSeq;
  try {
    const r = await api('/api/calcular-precio', {producto_id: p.id, tamano: $('product-size').value,
      material: $('product-material').value, cantidad: Number($('product-quantity').value)});
    if (seq !== state.precioSeq) return;
    $('production-total').textContent = money(r.total); $('unit-price').textContent = money(r.precio_unitario);
  } catch (e) { $('production-total').textContent = '—'; aviso('production-notice', e.message, 'error'); }
}
['product-size', 'product-quantity', 'product-material'].forEach(id => $(id).addEventListener('change', actualizarPrecio));
$('product-type').addEventListener('change', poblarOpciones);

/* ── Archivos ───────────────────────────────────────────── */
const TIPOS_OK = ['image/jpeg', 'image/png', 'application/pdf'];
function validarArchivos(input) {
  const f = [...input.files];
  if (f.length > 5) return 'Puedes subir hasta 5 archivos';
  for (const a of f) {
    if (!TIPOS_OK.includes(a.type)) return `«${a.name}» no es JPG, PNG ni PDF`;
    if (a.size > 10 * 1024 * 1024) return `«${a.name}» pesa más de 10 MB`;
  }
  return '';
}
async function subirArchivos(input) {
  const subidos = [];
  for (const f of input.files) {
    const fd = new FormData(); fd.append('archivo', f);
    const r = await fetch('/api/subir-archivo', {method:'POST', body:fd});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || 'No se pudo subir el archivo');
    subidos.push(d);
  }
  return subidos;
}

/* ── Agregar al carrito ─────────────────────────────────── */
async function agregar(btn, noticeId, validar, armar, limpiar) {
  const err = validar();
  if (err) return aviso(noticeId, err, 'error');
  btn.disabled = true; aviso(noticeId, 'Agregando...', '');
  try {
    const item = await armar();
    state.carrito.push(item); guardar(); limpiar && limpiar();
    aviso(noticeId, '¡Agregado al carrito!', 'ok'); renderContador();
  } catch (e) { aviso(noticeId, e.message, 'error'); }
  btn.disabled = false;
}
const val = id => $(id).value.trim();

$('add-production').addEventListener('click', ev => agregar(ev.currentTarget, 'production-notice',
  () => !productoActual() ? 'Elige un producto' : validarArchivos($('product-file')),
  async () => ({tipo:'producto', producto_id:productoActual().id, tamano:val('product-size'), material:val('product-material'),
    cantidad:Number(val('product-quantity')), lotes:1, notas:val('product-notes'), archivos:await subirArchivos($('product-file'))}),
  () => { $('product-file').value = ''; $('product-notes').value = ''; }));

$('add-custom').addEventListener('click', ev => agregar(ev.currentTarget, 'custom-notice',
  () => {
    const faltan = [['cu-producto','el producto que necesitas'],['cu-tamano','el tamaño'],['cu-cantidad','la cantidad'],['cu-material','el material']]
      .filter(([id]) => !val(id)).map(([, n]) => n);
    if (faltan.length) return 'Completa los datos: ' + faltan.join(', ');
    if (!(Number(val('cu-cantidad')) >= 1) || !Number.isInteger(Number(val('cu-cantidad')))) return 'La cantidad debe ser un número entero mayor a 0';
    return validarArchivos($('cu-file'));
  },
  async () => ({tipo:'personalizado', producto:val('cu-producto'), tamano:val('cu-tamano'), cantidad:Number(val('cu-cantidad')),
    material:val('cu-material'), envio:$('cu-envio').value, notas:val('cu-notas'), archivos:await subirArchivos($('cu-file'))}),
  () => ['cu-producto','cu-tamano','cu-cantidad','cu-material','cu-notas','cu-file'].forEach(id => $(id).value = '')));

$('add-design').addEventListener('click', ev => agregar(ev.currentTarget, 'design-notice',
  () => validarArchivos($('design-file')),
  async () => ({tipo:'diseno', opcion:$('design-type').value, tamano:$('design-size').value, notas:val('design-details'), archivos:await subirArchivos($('design-file'))}),
  () => { $('design-file').value = ''; $('design-details').value = ''; }));

$('add-advice').addEventListener('click', ev => agregar(ev.currentTarget, 'advice-notice',
  () => $('has-brand').value === 'Sí' && !val('brand-name') ? 'Completa los datos: nombre de la marca' : '',
  async () => ({tipo:'asesoria', opcion:$('advice-type').value, tiene_marca:$('has-brand').value, nombre_marca:val('brand-name'),
    tiene_identidad:$('has-identity').value, notas:val('advice-details')}),
  () => { $('advice-details').value = ''; }));

$('design-type').addEventListener('change', () => $('design-total').textContent = money(state.cat.servicios.diseno.opciones[$('design-type').value]));
$('advice-type').addEventListener('change', () => $('advice-total').textContent = money(state.cat.servicios.asesoria.opciones[$('advice-type').value]));

/* ── Carrito ────────────────────────────────────────────── */
function renderContador() {
  const n = state.carrito.reduce((s, i) => s + (i.tipo === 'producto' ? i.lotes || 1 : 1), 0);
  $('nav-count').textContent = n ? '(' + n + ')' : '';
}
function vacio(el, msg) {
  const d = document.createElement('div'); d.className = 'empty-cart'; d.textContent = msg;
  const b = document.createElement('button'); b.className = 'pink-button'; b.textContent = 'Armar un producto'; b.dataset.view = 'production';
  d.append(document.createElement('br'), b); el.replaceChildren(d);
}
async function renderCarrito() {
  renderContador();
  const cont = $('cart-items');
  if (!state.carrito.length) { state.resumen = null; $('checkout').hidden = true; return vacio(cont, 'Tu carrito está vacío.'); }
  try { state.resumen = await api('/api/resumen', {carrito: state.carrito}); }
  catch (e) {
    $('checkout').hidden = true;
    const d = document.createElement('div'); d.className = 'notice error'; d.textContent = e.message + '. Elimina ese ítem o vacía el carrito.';
    const b = document.createElement('button'); b.className = 'pink-button'; b.textContent = 'Vaciar carrito';
    b.onclick = () => { state.carrito = []; guardar(); renderCarrito(); };
    return cont.replaceChildren(d, b);
  }
  const r = state.resumen;
  cont.replaceChildren(...r.items.map((it, idx) => {
    const row = document.createElement('div'); row.className = 'cart-item';
    const info = document.createElement('div'), h = document.createElement('h3'); h.textContent = it.titulo; info.append(h);
    [...it.detalles, it.lotes > 1 ? 'x' + it.lotes + ' repeticiones' : null, it.archivos.length ? 'Archivos: ' + it.archivos.map(a => a.nombre).join(', ') : null, it.notas || null]
      .filter(Boolean).forEach(t => { const p = document.createElement('p'); p.textContent = t; info.append(p); });
    const pr = document.createElement('p'), s = document.createElement('strong'); s.textContent = it.por_cotizar ? 'Por cotizar' : money(it.subtotal); pr.append(s); info.append(pr);
    const act = document.createElement('div'); act.className = 'cart-actions';
    const quitar = () => { state.carrito.splice(idx, 1); guardar(); renderCarrito(); };
    if (it.tipo === 'producto') {
      const m = document.createElement('button'); m.textContent = '−'; m.setAttribute('aria-label', 'Reducir ' + it.titulo);
      m.onclick = () => { const c = state.carrito[idx]; if (c.lotes > 1) { c.lotes--; guardar(); renderCarrito(); } else quitar(); };
      const n = document.createElement('span'); n.textContent = it.lotes;
      const p = document.createElement('button'); p.textContent = '+'; p.setAttribute('aria-label', 'Aumentar ' + it.titulo);
      p.onclick = () => { if (state.carrito[idx].lotes < 99) { state.carrito[idx].lotes++; guardar(); renderCarrito(); } };
      act.append(m, n, p);
    }
    const x = document.createElement('button'); x.className = 'remove'; x.textContent = 'Eliminar'; x.onclick = quitar; act.append(x);
    row.append(info, act); return row;
  }));
  $('checkout').hidden = false;
  $('bloque-envio').hidden = !r.necesita_envio;
  $('bloque-pago').hidden = r.tiene_cotizacion;
  $('btn-checkout').textContent = r.tiene_cotizacion ? 'Solicitar cotización' : 'Pagar ' + money(r.total);
  const ei = $('envio-info'); ei.replaceChildren(...r.envios.map(e => {
    const d = document.createElement('div'); d.className = 'ship-box';
    const s = document.createElement('strong'); s.textContent = e.nombre;
    d.append(s, ' — ' + money(e.costo) + (e.clave === 'bluex' ? ' (poleras y textiles)' : ' (productos impresos)')); return d;
  }));
  const filas = [['Subtotal', money(r.subtotal) + (r.tiene_cotizacion ? ' + por cotizar' : '')]];
  r.envios.forEach(e => filas.push(['Envío ' + e.nombre, money(e.costo)]));
  filas.push(['Total (IVA incluido)', money(r.total) + (r.tiene_cotizacion ? '*' : '')]);
  const t = document.createElement('table'); t.className = 'totals';
  filas.forEach(([a, b], i) => { const tr = t.insertRow(); if (i === filas.length - 1) tr.className = 'grand'; tr.insertCell().textContent = a; tr.insertCell().textContent = b; });
  $('cart-summary').replaceChildren(t);
  if (r.tiene_cotizacion) { const n = document.createElement('small'); n.className = 'hint'; n.textContent = '*Hay productos por cotizar: te enviaremos el valor final por correo con un link para pagar.'; $('cart-summary').append(n); }
  const metodos = state.cat.pagos;
  [['pay-mp', 'mercadopago'], ['pay-tbk', 'transbank']].forEach(([id, k]) => {
    $(id).setAttribute('aria-disabled', String(!metodos[k])); $(id).querySelector('input').disabled = !metodos[k];
  });
}

/* ── Validación y pago ──────────────────────────────────── */
function limpiarErrores() {
  document.querySelectorAll('.field-error').forEach(e => e.remove());
  document.querySelectorAll('#checkout .invalid').forEach(e => { e.classList.remove('invalid'); e.removeAttribute('aria-invalid'); });
}
function marcarErrores(campos) {
  limpiarErrores();
  Object.entries(campos).forEach(([k, msg]) => {
    const el = $('c-' + k) || document.querySelector('.pay-option');
    if (!el) return;
    el.classList.add('invalid'); el.setAttribute('aria-invalid', 'true');
    const s = document.createElement('small'); s.className = 'field-error'; s.textContent = msg;
    (el.closest('.field') || el.parentElement).append(s);
  });
  const primero = document.querySelector('#checkout .invalid'); if (primero) primero.focus({preventScroll:false});
}
function validarCheckout() {
  const e = {}, r = state.resumen;
  if (val('c-nombre').length < 3) e.nombre = 'Ingresa tu nombre completo';
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(val('c-email'))) e.email = 'Ingresa un correo válido';
  let tel = val('c-telefono').replace(/\D/g, ''); if (tel.startsWith('56') && tel.length > 9) tel = tel.slice(2);
  if (tel.length < 8 || tel.length > 9) e.telefono = 'Ingresa un teléfono válido (ej: +56 9 1234 5678)';
  if (r.necesita_envio) {
    if (val('c-direccion').length < 5) e.direccion = 'Ingresa calle y número';
    if (val('c-comuna').length < 2) e.comuna = 'Ingresa tu comuna';
    if (!$('c-region').value) e.region = 'Selecciona tu región';
  }
  if (!r.tiene_cotizacion && !document.querySelector('input[name=pago]:checked')) e.metodo_pago = 'Elige un medio de pago';
  return e;
}
$('btn-checkout').addEventListener('click', async ev => {
  const btn = ev.currentTarget, r = state.resumen; if (!r) return;
  const errores = validarCheckout();
  if (Object.keys(errores).length) {
    marcarErrores(errores);
    return aviso('checkout-notice', 'Completa los datos: ' + Object.keys(errores).map(k => ETIQ[k]).join(', '), 'error');
  }
  limpiarErrores(); btn.disabled = true; aviso('checkout-notice', 'Procesando tu pedido...', '');
  try {
    const sel = document.querySelector('input[name=pago]:checked');
    const d = await api('/api/checkout', {
      carrito: state.carrito, metodo_pago: sel ? sel.value : null,
      cliente: {nombre:val('c-nombre'), email:val('c-email'), telefono:val('c-telefono'), rut:val('c-rut')},
      envio: {direccion:val('c-direccion'), comuna:val('c-comuna'), region:$('c-region').value, observaciones:val('c-obs')}});
    window.location.href = d.url;
  } catch (e) {
    if (e.campos && Object.keys(e.campos).length) marcarErrores(e.campos);
    aviso('checkout-notice', e.message, 'error'); btn.disabled = false;
  }
});
document.querySelectorAll('#checkout input, #checkout select, #checkout textarea').forEach(el =>
  el.addEventListener('input', () => { el.classList.remove('invalid'); el.closest('.field')?.querySelector('.field-error')?.remove(); }));

/* ── Inicio ─────────────────────────────────────────────── */
(async function init() {
  cargarGuardado(); renderContador();
  try { state.cat = await api('/api/catalogo'); }
  catch (e) { document.querySelector('.home-intro').append(Object.assign(document.createElement('p'), {textContent: e.message, className: 'notice error'})); return; }
  renderNav();
  opciones($('c-region'), [''].concat(state.cat.regiones), v => v || 'Selecciona...');
  const d = state.cat.servicios.diseno, a = state.cat.servicios.asesoria;
  opciones($('design-type'), Object.keys(d.opciones)); opciones($('design-size'), d.tamanos);
  opciones($('advice-type'), Object.keys(a.opciones));
  $('design-total').textContent = money(d.opciones[$('design-type').value]);
  $('advice-total').textContent = money(a.opciones[$('advice-type').value]);
  poblarProductos();
  const h = location.hash.slice(1); if (h && $(h)) show(h);
})();
