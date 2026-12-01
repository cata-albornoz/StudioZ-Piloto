/* Black Studio Z - panel de administración */
const $ = id => document.getElementById(id);
const money = n => '$' + Number(n || 0).toLocaleString('es-CL');
const fecha = iso => { const d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString('es-CL', {dateStyle:'short', timeStyle:'short'}); };
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null)); return e; };

async function api(url, method = 'GET', body) {
  const r = await fetch(url, {method, headers: body ? {'Content-Type':'application/json'} : {}, body: body ? JSON.stringify(body) : undefined});
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && $('tabs')) { location.reload(); }
  if (!r.ok) throw new Error(d.error || 'Error inesperado');
  return d;
}
function toast(msg, bad) { const t = $('msg'); t.textContent = msg; t.className = 'toast' + (bad ? ' bad' : ''); t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 6000); }

/* ── Login ── */
if ($('login-form')) {
  $('login-form').addEventListener('submit', async ev => {
    ev.preventDefault(); $('login-msg').textContent = '';
    try { await api('/black-studioz/login', 'POST', {clave: $('clave').value}); location.reload(); }
    catch (e) { $('login-msg').textContent = e.message; }
  });
}

if ($('tabs')) {
  /* ── Pestañas ── */
  document.querySelectorAll('#tabs button').forEach(b => b.addEventListener('click', () => {
    document.querySelectorAll('#tabs button').forEach(x => x.classList.toggle('on', x === b));
    ['pedidos', 'productos', 'ajustes'].forEach(t => $('tab-' + t).hidden = t !== b.dataset.tab);
    if (b.dataset.tab === 'productos') cargarProductos();
    if (b.dataset.tab === 'ajustes') cargarConfig();
  }));
  $('logout').addEventListener('click', async () => { await api('/black-studioz/logout', 'POST'); location.reload(); });

  /* ── Pedidos ── */
  let pedidos = [];
  async function cargarPedidos() {
    try {
      const d = await api('/black-studioz/api/pedidos'); pedidos = d.pedidos;
      const r = d.resumen;
      $('stats').replaceChildren(
        ...[['Ventas (pagadas)', money(r.ventas)], ['Costos', money(r.costos)], ['Ganancia', money(r.ganancia), 1], ['Por atender', r.por_atender], ['Pedidos totales', r.pedidos]]
          .map(([l, v, hl]) => el('div', {className: 'stat' + (hl ? ' hl' : '')}, el('b', {textContent: v}), el('span', {textContent: l}))));
      pintarPedidos();
    } catch (e) { toast(e.message, true); }
  }
  function pintarPedidos() {
    const f = $('f-estado').value, tb = $('t-pedidos').tBodies[0];
    const lista = pedidos.filter(p => !f || p.estado === f);
    if (!lista.length) return tb.replaceChildren(el('tr', {}, el('td', {colSpan: 7, textContent: 'Sin pedidos para mostrar'})));
    tb.replaceChildren(...lista.map(p => {
      const tr = el('tr', {className: 'click', tabIndex: 0},
        el('td', {textContent: p.numero}), el('td', {textContent: fecha(p.creado)}), el('td', {textContent: p.cliente}),
        el('td', {textContent: p.envios.join(', ') || 'Sin envío'}), el('td', {textContent: money(p.total)}),
        el('td', {textContent: p.metodo || '-'}), el('td', {}, el('span', {className: 'pill ' + p.estado, textContent: ESTADOS[p.estado]})));
      tr.onclick = () => abrirPedido(p.id); tr.onkeydown = e => { if (e.key === 'Enter') abrirPedido(p.id); };
      return tr;
    }));
  }
  $('f-estado').addEventListener('change', pintarPedidos); $('reload').addEventListener('click', cargarPedidos);

  async function abrirPedido(id) {
    let p; try { p = await api('/black-studioz/api/pedidos/' + id); } catch (e) { return toast(e.message, true); }
    const body = $('pedido-body'), d = p.despacho, cotiza = p.items.some(i => i.por_cotizar);
    const caja = (t, ...c) => el('div', {className: 'box'}, el('h3', {textContent: t}), ...c);
    const linea = txt => el('div', {textContent: txt});
    const estado = el('select', {}, ...Object.entries(ESTADOS).map(([k, v]) => el('option', {value: k, textContent: v, selected: k === p.estado})));
    const seg = el('input', {value: d.seguimiento || '', placeholder: 'N° de seguimiento (Correos / Bluex)'});
    const precios = {};
    body.replaceChildren(
      el('h2', {textContent: 'Pedido ' + p.numero}),
      linea(fecha(p.creado) + ' · Pago: ' + (p.pago.metodo || '-') + ' (' + (p.pago.estado || '-') + ')' + (p.email_enviado ? ' · correo enviado' : ' · correo NO enviado')),
      caja('Cliente', linea(p.cliente.nombre + (p.cliente.rut ? ' · ' + p.cliente.rut : '')), linea(p.cliente.email + ' · ' + p.cliente.telefono)),
      d.requiere ? caja('Despacho', linea(d.direccion + ', ' + d.comuna + ', ' + d.region), linea(d.transportistas.map(t => t.nombre + ' ' + money(t.costo)).join(' · ')), d.observaciones ? linea('Ref: ' + d.observaciones) : null) : caja('Despacho', linea('Sin envío (solo servicios)')),
      caja('Detalle', ...p.items.map((it, idx) => {
        const box = el('div', {className: 'item'}, el('b', {textContent: it.titulo + (it.lotes > 1 ? ' x' + it.lotes : '')}), linea(it.detalles.join(' · ')),
          it.notas ? linea('Indicaciones: ' + it.notas) : null,
          ...(it.archivos || []).map(a => el('div', {}, el('a', {href: a.url, target: '_blank', rel: 'noopener', textContent: '📎 ' + a.nombre}))),
          linea(it.por_cotizar ? 'Por cotizar' : 'Valor ' + money(it.subtotal) + ' · costo ' + money(it.costo_total) + ' · ganancia ' + money(it.ganancia_total)));
        if (it.por_cotizar) {
          const pr = el('input', {type: 'number', min: 1, placeholder: 'Precio total $ (IVA incl.)'}), co = el('input', {type: 'number', min: 0, placeholder: 'Tu costo $'});
          precios[idx] = {pr, co}; box.append(el('div', {className: 'two'}, pr, co));
        }
        return box;
      })),
      caja('Totales', linea('Productos ' + money(p.subtotal) + ' · Envío ' + money(p.envio_costo)), el('b', {textContent: 'Total ' + money(p.total) + ' (neto ' + money(p.neto) + ' + IVA ' + money(p.iva) + ')'})),
      caja('Gestión', estado, el('div', {style: 'height:8px'}), seg),
      el('div', {className: 'row'},
        el('button', {textContent: 'Guardar estado', onclick: async () => {
          try { await api('/black-studioz/api/pedidos/' + id, 'POST', {estado: estado.value, seguimiento: seg.value}); toast('Pedido actualizado'); $('dlg-pedido').close(); cargarPedidos(); } catch (e) { toast(e.message, true); } }}),
        cotiza ? el('button', {textContent: 'Enviar cotización al cliente', onclick: async () => {
          const out = {}; Object.entries(precios).forEach(([i, {pr, co}]) => out[i] = {precio: pr.value, costo: co.value || 0});
          try { const r = await api('/black-studioz/api/pedidos/' + id + '/cotizar', 'POST', {precios: out});
            toast(r.email_enviado ? 'Cotización enviada por correo' : 'Cotización lista, pero el correo NO salió. Link para el cliente: ' + r.link, !r.email_enviado);
            $('dlg-pedido').close(); cargarPedidos(); } catch (e) { toast(e.message, true); } }}) : null,
        el('button', {className: 'ghost', textContent: 'Cerrar', onclick: () => $('dlg-pedido').close()})));
    $('dlg-pedido').showModal();
  }

  /* ── Productos ── */
  let productos = {}, editando = null;
  async function cargarProductos() {
    try { productos = await api('/black-studioz/api/productos'); } catch (e) { return toast(e.message, true); }
    $('t-prod').tBodies[0].replaceChildren(...Object.entries(productos).map(([id, p]) => el('tr', {},
      el('td', {textContent: p.nombre}), el('td', {textContent: p.categoria}),
      el('td', {textContent: money(p.costo_unitario)}), el('td', {textContent: money(p.ganancia_unitaria)}),
      el('td', {textContent: money(p.costo_unitario + p.ganancia_unitaria)}),
      el('td', {textContent: p.envio === 'bluex' ? 'Bluexpress' : 'Correos de Chile'}),
      el('td', {}, el('span', {className: 'pill ' + (p.activo ? 'pagado' : 'cancelado'), textContent: p.activo ? 'A la venta' : 'Oculto'})),
      el('td', {}, el('button', {className: 'ghost', textContent: 'Editar', onclick: () => formProducto(id)}), ' ',
        el('button', {className: 'danger', textContent: 'Quitar', onclick: async () => {
          if (!confirm('¿Quitar «' + p.nombre + '» de la venta definitivamente? Los pedidos anteriores no se afectan.')) return;
          try { await api('/black-studioz/api/productos/' + id, 'DELETE'); toast('Producto eliminado'); cargarProductos(); } catch (e) { toast(e.message, true); } }})))));
  }
  const precioTxt = () => { const t = (Number($('p-costo').value) || 0) + (Number($('p-ganancia').value) || 0); $('p-precio').textContent = 'Precio de venta por unidad: ' + money(Math.round(t)); };
  ['p-costo', 'p-ganancia'].forEach(i => $(i).addEventListener('input', precioTxt));
  function formProducto(id) {
    editando = id; const p = id ? productos[id] : {nombre: '', categoria: '', imagen: '', tamanos: [], cantidades: [], materiales: {}, costo_unitario: '', ganancia_unitaria: '', envio: 'correos', activo: true};
    $('prod-titulo').textContent = id ? 'Editar producto' : 'Agregar producto a la venta'; $('p-error').textContent = '';
    $('p-nombre').value = p.nombre; $('p-categoria').value = p.categoria; $('p-imagen').value = p.imagen;
    $('p-tamanos').value = p.tamanos.join('\n'); $('p-cantidades').value = p.cantidades.join(', ');
    $('p-materiales').value = Object.entries(p.materiales).map(([k, v]) => k + ' = ' + v).join('\n');
    $('p-costo').value = p.costo_unitario; $('p-ganancia').value = p.ganancia_unitaria; $('p-envio').value = p.envio; $('p-activo').checked = p.activo;
    precioTxt(); $('dlg-prod').showModal();
  }
  $('nuevo-prod').addEventListener('click', () => formProducto(null));
  $('cancel-prod').addEventListener('click', () => $('dlg-prod').close());
  $('form-prod').addEventListener('submit', async ev => {
    ev.preventDefault();
    const mats = {}; let malo = '';
    $('p-materiales').value.split('\n').map(l => l.trim()).filter(Boolean).forEach(l => {
      const [n, m] = l.split('=').map(s => s.trim()); const v = Number((m || '').replace(',', '.'));
      if (!n || !(v > 0)) malo = l; else mats[n] = v; });
    if (malo) { $('p-error').textContent = 'Material con formato incorrecto: «' + malo + '». Usa: nombre = 1.25'; return; }
    const cant = $('p-cantidades').value.split(',').map(s => s.trim()).filter(Boolean).map(Number);
    if (cant.some(n => !Number.isInteger(n) || n < 1)) { $('p-error').textContent = 'Las cantidades deben ser números enteros separados por coma'; return; }
    const datos = {nombre: $('p-nombre').value, categoria: $('p-categoria').value, imagen: $('p-imagen').value,
      tamanos: $('p-tamanos').value.split('\n'), cantidades: cant, materiales: mats,
      costo_unitario: $('p-costo').value, ganancia_unitaria: $('p-ganancia').value, envio: $('p-envio').value, activo: $('p-activo').checked};
    try {
      await api(editando ? '/black-studioz/api/productos/' + editando : '/black-studioz/api/productos', editando ? 'PUT' : 'POST', datos);
      $('dlg-prod').close(); toast('Producto guardado'); cargarProductos();
    } catch (e) { $('p-error').textContent = e.message; }
  });

  /* ── Ajustes ── */
  async function cargarConfig() { try { const c = await api('/black-studioz/api/config'); ['correos', 'bluex'].forEach(k => $('envio_' + k).value = c['envio_' + k]); } catch (e) { toast(e.message, true); } }
  $('form-cfg').addEventListener('submit', async ev => {
    ev.preventDefault();
    try { await api('/black-studioz/api/config', 'POST', {envio_correos: $('envio_correos').value, envio_bluex: $('envio_bluex').value}); toast('Costos de envío guardados'); } catch (e) { toast(e.message, true); }
  });

  cargarPedidos();
}
