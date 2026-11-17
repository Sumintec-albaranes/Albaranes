/* ============================================================
   Ubicaciones Intec — app
   - Lector de PDA (teclado: escribe el código + Intro), cámara
     (BarcodeDetector, Android/Chrome) o teclado normal en PC.
   - Toda la lógica de Sage está en el servidor; aquí solo UI.
   ============================================================ */
'use strict';

const $ = (id) => document.getElementById(id);
const CFG_KEY = 'ubicaciones_cfg_v1';
const getCfg = () => { try { return JSON.parse(localStorage.getItem(CFG_KEY)) || {}; } catch { return {}; } };
const setCfg = (c) => { try { localStorage.setItem(CFG_KEY, JSON.stringify(c)); } catch { /* sin almacenamiento */ } };

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtNum = (n) => Number(n).toLocaleString('es-ES', { maximumFractionDigits: 3 });
const huecoTxt = (h) => (Number(h) === 1 ? 'Principal' : 'Secundaria');

/* ---------- feedback ---------- */
function toast(msg, kind) {
  const t = $('toast');
  t.textContent = msg;
  t.className = 'toast' + (kind ? ' toast-' + kind : '');
  t.hidden = false;
  requestAnimationFrame(() => t.classList.add('show'));
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.classList.remove('show'); setTimeout(() => { t.hidden = true; }, 250); }, kind === 'err' ? 4200 : 2400);
}
function beep(ok) {
  try {
    const ctx = beep.ctx || (beep.ctx = new (window.AudioContext || window.webkitAudioContext)());
    const o = ctx.createOscillator(); const g = ctx.createGain();
    o.frequency.value = ok ? 1250 : 330; o.type = ok ? 'sine' : 'square';
    g.gain.value = 0.08; o.connect(g); g.connect(ctx.destination);
    o.start(); o.stop(ctx.currentTime + (ok ? 0.09 : 0.3));
  } catch { /* sin audio */ }
  if (navigator.vibrate) navigator.vibrate(ok ? 40 : [80, 60, 80]);
}

/* ---------- API ---------- */
class ApiError extends Error {
  constructor(status, body) { super(body?.mensaje || 'Error ' + status); this.status = status; this.body = body || {}; }
}
async function api(path, { method = 'GET', body } = {}) {
  const headers = { Authorization: 'Bearer ' + (getCfg().token || '') };
  if (body) headers['Content-Type'] = 'application/json';
  let resp;
  try {
    resp = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch {
    $('net-strip').hidden = false;
    throw new ApiError(0, { error: 'red', mensaje: 'Sin conexión con el servidor.' });
  }
  $('net-strip').hidden = true;
  let data = {};
  try { data = await resp.json(); } catch { /* vacío */ }
  if (resp.status === 401) { openSettings('La clave de acceso no es válida.'); }
  if (!resp.ok) throw new ApiError(resp.status, data);
  return data;
}

/* ---------- vistas ---------- */
document.querySelectorAll('.tab').forEach((t) => t.addEventListener('click', () => showView(t.dataset.view)));
function showView(name) {
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.dataset.view === name));
  document.querySelectorAll('.view').forEach((v) => { v.hidden = v.id !== 'view-' + name; });
  if (name === 'ubicar') focusScan('in-articulo');
  if (name === 'consultar') focusScan(consultaModo === 'articulo' ? 'in-buscar' : 'in-consulta');
  if (name === 'etiquetas') { focusScan('in-etq'); refreshEtq(); }
  if (name === 'historial') loadHistorial();
}
function focusScan(id) { setTimeout(() => { const el = $(id); el.focus(); el.select(); }, 50); }

/* ============================================================
   UBICAR
   ============================================================ */
let current = null;   // artículo cargado
let hueco = 1;        // 1 principal, 2 secundaria
let pending = null;   // petición de asignación esperando confirmación

$('form-articulo').addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = $('in-articulo').value.trim();
  if (!q) return;
  $('art-results').hidden = true;
  try {
    const { articulos } = await api('/api/articulos?q=' + encodeURIComponent(q));
    if (!articulos.length) { beep(false); toast('No se encuentra ningún artículo con «' + q + '»', 'err'); focusScan('in-articulo'); return; }
    if (articulos.length === 1) { await loadArticulo(articulos[0].codigo); return; }
    renderResults(articulos);
  } catch (err) { beep(false); toast(err.message, 'err'); }
});

function renderResults(list) {
  const ul = $('art-results');
  $('art-card').hidden = true;
  ul.innerHTML = list.map((a) => `
    <li><button class="result" data-codigo="${esc(a.codigo)}">
      <span class="r-code">${esc(a.codigo)}</span>
      <span class="r-desc">${esc(a.descripcion)}</span>
      <span class="r-ubic mono">${esc(a.ubicacion || '—')}${a.ubicacion2 ? ' · ' + esc(a.ubicacion2) : ''}</span>
    </button></li>`).join('');
  ul.hidden = false;
  ul.querySelectorAll('[data-codigo]').forEach((b) => b.addEventListener('click', () => loadArticulo(b.dataset.codigo)));
  toast(list.length + ' artículos coinciden: elige uno');
}

async function loadArticulo(codigo, { keepHueco = false } = {}) {
  try {
    const { articulo } = await api('/api/articulo?codigo=' + encodeURIComponent(codigo));
    beep(true);
    renderArticulo(articulo, keepHueco);
    showView('ubicar');
    $('in-ubicacion').value = '';
    focusScan('in-ubicacion');
  } catch (err) { beep(false); toast(err.message, 'err'); }
}

function renderArticulo(a, keepHueco) {
  current = a;
  $('art-results').hidden = true;
  $('art-card').hidden = false;
  $('art-code').textContent = a.codigo;
  $('art-desc').textContent = a.descripcion;
  $('art-meta').textContent = [a.ean && 'EAN ' + a.ean, a.ref_proveedor && 'Ref. ' + a.ref_proveedor].filter(Boolean).join(' · ');
  for (const h of [1, 2]) {
    const v = h === 1 ? a.ubicacion : a.ubicacion2;
    $('slot-' + h).textContent = v || '—';
    $('slot-' + h).classList.toggle('empty', !v);
    document.querySelector(`[data-clear="${h}"]`).hidden = !v;
  }
  if (!keepHueco) setHueco(!a.ubicacion ? 1 : (!a.ubicacion2 ? 2 : 1));

  const stock = a.stock || [];
  $('art-stock-count').textContent = stock.length || '';
  $('art-stock').innerHTML = stock.length
    ? '<tr><th>Ubicación</th><th class="num">Unidades</th></tr>' + stock.map((s) => {
      const asignada = s.ubicacion === a.ubicacion || s.ubicacion === a.ubicacion2;
      return `<tr${asignada ? ' class="hl"' : ''}><td class="mono">${esc(s.ubicacion)}</td><td class="num">${fmtNum(s.unidades)}</td></tr>`;
    }).join('')
    : '<tr><td class="muted">Sin stock en este almacén.</td></tr>';
  $('art-stock-box').open = window.innerWidth > 900;

  $('art-hist').innerHTML = histItems(a.historial || [], false) || '<li class="muted">Sin cambios registrados desde este programa.</li>';
}

function setHueco(h) {
  hueco = h;
  document.querySelectorAll('#form-ubicacion .seg-btn').forEach((b) => b.classList.toggle('active', Number(b.dataset.hueco) === h));
  document.querySelectorAll('.slot').forEach((s) => s.classList.toggle('target', Number(s.dataset.hueco) === h));
}
document.querySelectorAll('#form-ubicacion .seg-btn').forEach((b) => b.addEventListener('click', () => { setHueco(Number(b.dataset.hueco)); focusScan('in-ubicacion'); }));
document.querySelectorAll('.slot').forEach((s) => s.addEventListener('click', (e) => {
  if (e.target.closest('.slot-clear')) return;
  setHueco(Number(s.dataset.hueco)); focusScan('in-ubicacion');
}));

$('form-ubicacion').addEventListener('submit', (e) => {
  e.preventDefault();
  if (!current) return;
  const ubic = $('in-ubicacion').value.trim().replace(/[\s\-./]/g, '').toUpperCase();
  if (!ubic) { toast('Escanea o escribe la ubicación', 'err'); return; }
  asignar({ hueco, ubicacion: ubic });
});

document.querySelectorAll('[data-clear]').forEach((b) => b.addEventListener('click', () => {
  const h = Number(b.dataset.clear);
  const v = h === 1 ? current.ubicacion : current.ubicacion2;
  if (!confirm(`¿Quitar la ubicación ${huecoTxt(h).toLowerCase()} ${v} de ${current.codigo}?`)) return;
  asignar({ hueco: h, ubicacion: '' });
}));

async function asignar({ hueco: h, ubicacion, crear = false }) {
  const anterior = h === 1 ? current.ubicacion : current.ubicacion2;
  const body = { codigo: current.codigo, hueco: h, ubicacion, anterior, crear, operario: getCfg().operator || '' };
  try {
    const res = await api('/api/articulo/ubicacion', { method: 'POST', body });
    beep(true);
    if (!res.cambiado) toast('Sin cambios: ya tenía esa ubicación');
    else if (!ubicacion) toast(`Ubicación ${huecoTxt(h).toLowerCase()} quitada`, 'ok');
    else toast(`${current.codigo} → ${ubicacion}${res.creada ? ' (ubicación creada)' : ''}`, 'ok');
    const { articulo } = await api('/api/articulo?codigo=' + encodeURIComponent(current.codigo));
    renderArticulo(articulo, true);
    $('in-ubicacion').value = '';
    $('in-articulo').value = '';
    focusScan('in-articulo');   // listo para el siguiente artículo
  } catch (err) {
    beep(false);
    const code = err.body.error;
    if (code === 'ubicacion_no_existe') {
      pending = { hueco: h, ubicacion };
      $('confirm-ubic').textContent = ubicacion;
      $('confirm-art').textContent = current.codigo;
      $('confirm-backdrop').hidden = false;
      // sin foco en "Crear": un Intro del lector no debe confirmar por accidente
      document.activeElement?.blur();
      return;
    }
    toast(err.message, 'err');
    if (code === 'conflicto') loadArticulo(current.codigo, { keepHueco: true });
    else focusScan('in-ubicacion');
  }
}

$('btn-confirm-yes').addEventListener('click', () => {
  $('confirm-backdrop').hidden = true;
  if (pending) asignar({ ...pending, crear: true });
  pending = null;
});
$('btn-confirm-no').addEventListener('click', () => {
  $('confirm-backdrop').hidden = true;
  pending = null;
  focusScan('in-ubicacion');
});

/* ============================================================
   CONSULTAR — por artículo (¿dónde está?) o por ubicación
   ============================================================ */
let consultaModo = 'articulo';
function setConsultaModo(m) {
  consultaModo = m;
  document.querySelectorAll('.cq-btn').forEach((b) => b.classList.toggle('active', b.dataset.cq === m));
  $('form-buscar').hidden = $('buscar-result').hidden = m !== 'articulo';
  $('form-consulta').hidden = $('ubi-result').hidden = m !== 'ubicacion';
  focusScan(m === 'articulo' ? 'in-buscar' : 'in-consulta');
}
document.querySelectorAll('.cq-btn').forEach((b) => b.addEventListener('click', () => setConsultaModo(b.dataset.cq)));

$('form-buscar').addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = $('in-buscar').value.trim();
  if (!q) return;
  try {
    const { articulos } = await api('/api/articulos?q=' + encodeURIComponent(q));
    if (!articulos.length) {
      beep(false);
      $('buscar-result').innerHTML = `<p class="muted">No se encuentra ningún artículo con «${esc(q)}».</p>`;
    } else {
      beep(true);
      renderDonde(articulos);
    }
  } catch (err) { beep(false); toast(err.message, 'err'); }
  focusScan('in-buscar');
});

function renderDonde(list) {
  const chip = (u, label) => u
    ? `<button class="loc-chip" data-ubic="${esc(u)}"><span class="loc-lbl">${label}</span><span class="loc-val mono">${esc(u)}</span></button>`
    : '';
  $('buscar-result').innerHTML = (list.length > 1 ? `<p class="muted">${list.length} artículos encontrados${list.length >= 30 ? ' (se muestran los 30 primeros; afina la búsqueda)' : ''}.</p>` : '') +
    list.map((a) => {
      const asignadas = [a.ubicacion, a.ubicacion2].filter(Boolean);
      const stockTxt = (a.stock || []).map((s) =>
        `<span class="mono${asignadas.includes(s.ubicacion) ? '' : ' warn'}">${esc(s.ubicacion)}</span> ${fmtNum(s.unidades)} ud`).join(' · ');
      return `
      <div class="card donde">
        <div class="donde-head">
          <div>
            <div class="r-code">${esc(a.codigo)}</div>
            <div class="r-desc">${esc(a.descripcion)}</div>
          </div>
          <button class="btn-ghost btn-sm" data-editar="${esc(a.codigo)}">Cambiar</button>
        </div>
        <div class="loc-row">
          ${chip(a.ubicacion, 'Principal')}${chip(a.ubicacion2, 'Secundaria')}
          ${asignadas.length ? '' : '<span class="muted">Sin ubicación asignada</span>'}
        </div>
        <div class="donde-stock">${stockTxt ? 'Stock: ' + stockTxt : '<span class="muted">Sin stock en el almacén</span>'}</div>
      </div>`;
    }).join('');
  $('buscar-result').querySelectorAll('[data-editar]').forEach((b) => b.addEventListener('click', () => loadArticulo(b.dataset.editar)));
  $('buscar-result').querySelectorAll('[data-ubic]').forEach((b) => b.addEventListener('click', () => {
    setConsultaModo('ubicacion');
    $('in-consulta').value = b.dataset.ubic;
    $('form-consulta').requestSubmit();
  }));
}
$('form-consulta').addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = $('in-consulta').value.trim();
  if (!q) return;
  try {
    const r = await api('/api/ubicacion?codigo=' + encodeURIComponent(q));
    beep(true);
    renderUbicacion(r);
  } catch (err) { beep(false); toast(err.message, 'err'); }
  focusScan('in-consulta');
});

function renderUbicacion(r) {
  const arts = (list, extra) => list.length
    ? '<ul class="results">' + list.map((a) => `
      <li><button class="result" data-codigo="${esc(a.codigo)}">
        <span class="r-code">${esc(a.codigo)}</span>
        <span class="r-desc">${esc(a.descripcion)}</span>
        <span class="r-ubic">${extra(a)}</span>
      </button></li>`).join('') + '</ul>'
    : '<p class="muted">Ninguno.</p>';

  $('ubi-result').innerHTML = `
    <div class="card">
      <div class="ubi-head">
        <span class="ubi-code mono">${esc(r.ubicacion)}</span>
        <span class="badge ${r.existe ? 'b-ok' : 'b-warn'}">${r.existe ? 'Existe en Sage' : 'No existe en Sage'}</span>
      </div>
      <h4>Artículos asignados (${r.asignados.length})</h4>
      ${arts(r.asignados, (a) => huecoTxt(a.slot))}
      <h4>Artículos con stock aquí (${r.stock.length})</h4>
      ${arts(r.stock, (a) => fmtNum(a.unidades) + ' ud')}
      <h4>Últimos cambios</h4>
      <ul class="hist">${histItems(r.historial || [], true) || '<li class="muted">Sin cambios registrados.</li>'}</ul>
    </div>`;
  $('ubi-result').querySelectorAll('[data-codigo]').forEach((b) => b.addEventListener('click', () => loadArticulo(b.dataset.codigo)));
}

/* ============================================================
   ETIQUETAS (Zebra, 3 por fila)
   ============================================================ */
const ETQ_KEY = 'ubicaciones_etq_v1';
const ETQ_POR_DEFECTO = 3;              // una fila entera
let etqItems = (() => { try { return JSON.parse(localStorage.getItem(ETQ_KEY)) || []; } catch { return []; } })();
let etqSimb = getCfg().simb || 'auto';
let etqPrep = null;                      // última respuesta de /preparar
let impresora = true;                    // lo dice /api/yo
const saveEtq = () => { try { localStorage.setItem(ETQ_KEY, JSON.stringify(etqItems)); } catch { /* sin almacenamiento */ } };

function addEtq(codigo, cantidad = ETQ_POR_DEFECTO) {
  const it = etqItems.find((i) => i.codigo === codigo);
  if (it) { it.cantidad += cantidad; toast(`${codigo}: ahora ${it.cantidad} etiquetas`); }
  else etqItems.push({ codigo, cantidad });
  saveEtq();
  refreshEtq();
}

$('form-etq').addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = $('in-etq').value.trim();
  if (!q) return;
  $('etq-results').hidden = true;
  try {
    const { articulos } = await api('/api/articulos?q=' + encodeURIComponent(q));
    if (!articulos.length) { beep(false); toast('No se encuentra ningún artículo con «' + q + '»', 'err'); }
    else if (articulos.length === 1) { beep(true); addEtq(articulos[0].codigo); $('in-etq').value = ''; }
    else {
      const ul = $('etq-results');
      ul.innerHTML = articulos.map((a) => `
        <li><button class="result" data-codigo="${esc(a.codigo)}">
          <span class="r-code">${esc(a.codigo)}</span>
          <span class="r-desc">${esc(a.descripcion)}</span>
        </button></li>`).join('');
      ul.hidden = false;
      ul.querySelectorAll('[data-codigo]').forEach((b) => b.addEventListener('click', () => {
        ul.hidden = true; $('in-etq').value = ''; addEtq(b.dataset.codigo); focusScan('in-etq');
      }));
      toast(articulos.length + ' artículos coinciden: elige uno');
      return;
    }
  } catch (err) { beep(false); toast(err.message, 'err'); }
  focusScan('in-etq');
});

function setSimb(s) {
  etqSimb = s;
  setCfg({ ...getCfg(), simb: s });
  document.querySelectorAll('.sb-btn').forEach((b) => b.classList.toggle('active', b.dataset.simb === s));
}
document.querySelectorAll('.sb-btn').forEach((b) => b.addEventListener('click', () => { setSimb(b.dataset.simb); refreshEtq(); }));

let etqTimer = null;
function refreshEtq() {
  clearTimeout(etqTimer);
  if (!etqItems.length) { etqPrep = null; renderEtq(); return; }
  etqTimer = setTimeout(async () => {
    try {
      etqPrep = await api('/api/etiquetas/preparar', { method: 'POST', body: { items: etqItems, simbologia: etqSimb } });
    } catch (err) { etqPrep = null; toast(err.message, 'err'); }
    renderEtq();
  }, 200);
}

/* Vista previa a escala (mm). Las barras son exactas; el texto, aproximado. */
function etqSvg(v) {
  const b = v.barras;
  let bars = '', i = 0;
  while (i < b.modulos.length) {
    if (b.modulos[i] === '1') {
      let j = i; while (j < b.modulos.length && b.modulos[j] === '1') j++;
      bars += `<rect x="${(b.x + i * b.modulo).toFixed(3)}" y="${b.y}" width="${((j - i) * b.modulo).toFixed(3)}" height="${b.alto}"/>`;
      i = j;
    } else i++;
  }
  const txt = v.texto.map((t) => `<text x="${t.x}" y="${(t.y + t.alto * 0.82).toFixed(2)}" font-size="${t.alto}" class="etq-t">${esc(t.texto)}</text>`).join('');
  const n = v.numero;
  return `<svg class="etq-svg" viewBox="0 0 ${v.ancho} ${v.alto}" role="img" aria-label="Vista previa de la etiqueta">
    <rect x="0" y="0" width="${v.ancho}" height="${v.alto}" rx="0.8" fill="#fff"/>
    <text transform="translate(${(v.zona_logo * 0.62).toFixed(2)} ${v.alto / 2}) rotate(-90)" text-anchor="middle" font-size="2.6" class="etq-logo">intec</text>
    ${txt}<g fill="#000">${bars}</g>
    <text x="${n.x + n.ancho / 2}" y="${(n.y + n.alto * 0.82).toFixed(2)}" font-size="${n.alto}" text-anchor="middle" class="etq-t">${esc(n.texto)}</text>
  </svg>`;
}

function renderEtq() {
  const list = $('etq-list');
  $('etq-foot').hidden = !etqItems.length;
  if (!etqItems.length) {
    list.innerHTML = '<p class="muted">Escanea o busca artículos para añadirlos. Cada fila del rollo lleva 3 etiquetas.</p>';
    return;
  }
  const porCodigo = {};
  (etqPrep?.etiquetas || []).forEach((et) => { porCodigo[et.codigo] = et; });
  const faltan = new Set(etqPrep?.no_encontrados || []);
  list.innerHTML = etqItems.map((it, idx) => {
    const et = porCodigo[it.codigo];
    return `
    <div class="card etq-item">
      <div class="etq-prev">${et ? etqSvg(et.vista) : ''}</div>
      <div class="etq-info">
        <div class="r-code">${esc(it.codigo)}</div>
        <div class="r-desc">${et ? esc(et.descripcion) : (faltan.has(it.codigo) ? '<span class="warn">No existe en Sage</span>' : '…')}</div>
        ${et ? `<div class="etq-simb">${esc(et.simbologia)} <span class="mono">${esc(et.valor)}</span></div>` : ''}
        ${et && et.aviso ? `<div class="etq-aviso">${esc(et.aviso)}</div>` : ''}
        <div class="etq-qty">
          <button type="button" class="qty-btn" data-menos="${idx}" aria-label="Menos">−</button>
          <input type="number" min="1" max="900" inputmode="numeric" class="qty-in" data-qty="${idx}" value="${it.cantidad}" aria-label="Cantidad">
          <button type="button" class="qty-btn" data-mas="${idx}" aria-label="Más">+</button>
          <button type="button" class="btn-ghost btn-sm etq-del" data-del="${idx}">Quitar</button>
        </div>
      </div>
    </div>`;
  }).join('');

  const setQty = (idx, q) => { etqItems[idx].cantidad = Math.max(1, Math.min(900, q || 1)); saveEtq(); refreshEtq(); };
  list.querySelectorAll('[data-menos]').forEach((b) => b.addEventListener('click', () => setQty(+b.dataset.menos, etqItems[+b.dataset.menos].cantidad - 1)));
  list.querySelectorAll('[data-mas]').forEach((b) => b.addEventListener('click', () => setQty(+b.dataset.mas, etqItems[+b.dataset.mas].cantidad + 1)));
  list.querySelectorAll('[data-qty]').forEach((inp) => inp.addEventListener('change', () => setQty(+inp.dataset.qty, parseInt(inp.value, 10))));
  list.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
    etqItems.splice(+b.dataset.del, 1); saveEtq(); refreshEtq();
  }));

  const p = etqPrep;
  $('etq-sum').innerHTML = p
    ? `<b>${p.total}</b> etiquetas · ${p.filas} ${p.filas === 1 ? 'fila' : 'filas'} de ${p.columnas}` +
      (p.en_blanco ? ` · <span class="warn">${p.en_blanco} en blanco al final</span>` : '')
    : '';
  const sinImpresora = p ? !p.impresora : !impresora;
  $('etq-noprint').hidden = !sinImpresora;
  $('btn-etq-zpl').hidden = !sinImpresora;
  $('btn-etq-print').disabled = sinImpresora || !p || !p.total;
}

$('btn-etq-clear').addEventListener('click', () => {
  if (!confirm('¿Vaciar la lista de etiquetas?')) return;
  etqItems = []; saveEtq(); refreshEtq(); focusScan('in-etq');
});
$('btn-etq-zpl').addEventListener('click', () => {
  if (!etqPrep?.zpl) return;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([etqPrep.zpl], { type: 'text/plain' }));
  a.download = 'etiquetas.zpl';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
$('btn-etq-print').addEventListener('click', async () => {
  const total = etqPrep?.total || 0;
  if (!total) return;
  if (total >= 60 && !confirm(`¿Imprimir ${total} etiquetas?`)) return;
  const btn = $('btn-etq-print');
  btn.disabled = true;
  try {
    const r = await api('/api/etiquetas/imprimir', {
      method: 'POST', body: { items: etqItems, simbologia: etqSimb, operario: getCfg().operator || '' },
    });
    beep(true);
    toast(`Enviadas ${r.total} etiquetas a la impresora`, 'ok');
    etqItems = []; saveEtq(); refreshEtq();
    focusScan('in-etq');
  } catch (err) { beep(false); toast(err.message, 'err'); btn.disabled = false; }
});

$('btn-art-etq').addEventListener('click', () => {
  if (!current) return;
  addEtq(current.codigo);
  showView('etiquetas');
});

/* ============================================================
   HISTORIAL
   ============================================================ */
function histItems(list, showArt) {
  return list.map((h) => `
    <li>
      <div class="h-top"><span class="h-date">${esc(h.fecha)}</span><span class="h-who">${esc(h.operario || h.dispositivo || '')}</span></div>
      ${showArt ? `<div class="h-art"><b>${esc(h.codigo_articulo)}</b> ${esc(h.descripcion || '')}</div>` : ''}
      <div class="h-chg">${huecoTxt(h.hueco)}: <span class="mono">${esc(h.anterior || '—')}</span> → <span class="mono">${esc(h.nueva || '—')}</span>${h.ubicacion_creada ? ' <span class="badge b-warn">creada</span>' : ''}</div>
    </li>`).join('');
}
async function loadHistorial() {
  const art = $('in-historial').value.trim();
  try {
    const { historial } = await api('/api/historial?limit=300' + (art ? '&articulo=' + encodeURIComponent(art) : ''));
    $('hist-list').innerHTML = histItems(historial, true) || '<li class="muted">Sin cambios registrados.</li>';
  } catch (err) { toast(err.message, 'err'); }
}
$('form-historial').addEventListener('submit', (e) => { e.preventDefault(); loadHistorial(); });

/* ============================================================
   ESCÁNER POR CÁMARA (BarcodeDetector)
   ============================================================ */
let camStream = null, camTimer = null;
const hasDetector = 'BarcodeDetector' in window && navigator.mediaDevices?.getUserMedia;
if (hasDetector) document.querySelectorAll('.cam-btn').forEach((b) => { b.hidden = false; });

document.querySelectorAll('.cam-btn').forEach((b) => b.addEventListener('click', () => openCamera(b.dataset.cam)));
async function openCamera(targetId) {
  try {
    const formats = await BarcodeDetector.getSupportedFormats();
    const detector = new BarcodeDetector({ formats });
    camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
    const video = $('cam-video');
    video.srcObject = camStream;
    await video.play();
    $('cam-backdrop').hidden = false;
    const tick = async () => {
      try {
        const codes = await detector.detect(video);
        if (codes.length) {
          closeCamera();
          const input = $(targetId);
          input.value = codes[0].rawValue;
          input.form.requestSubmit();
          return;
        }
      } catch { /* frame no listo */ }
      camTimer = setTimeout(tick, 180);
    };
    tick();
  } catch {
    closeCamera();
    toast('No se pudo abrir la cámara', 'err');
  }
}
function closeCamera() {
  clearTimeout(camTimer);
  if (camStream) camStream.getTracks().forEach((t) => t.stop());
  camStream = null;
  $('cam-backdrop').hidden = true;
}
$('btn-cam-close').addEventListener('click', closeCamera);

/* ============================================================
   AJUSTES
   ============================================================ */
function applyKeyboardMode() {
  const nokbd = !!getCfg().nokbd;
  document.querySelectorAll('.scan-input').forEach((i) => {
    if (i.id === 'in-historial') return;
    if (nokbd) i.setAttribute('inputmode', 'none'); else i.removeAttribute('inputmode');
  });
}
function openSettings(msg) {
  const c = getCfg();
  $('in-token').value = c.token || '';
  $('in-operator').value = c.operator || '';
  $('in-nokbd').checked = !!c.nokbd;
  $('settings-status').textContent = msg || '';
  $('settings-backdrop').hidden = false;
}
$('btn-settings').addEventListener('click', () => openSettings());
$('btn-settings-close').addEventListener('click', () => { $('settings-backdrop').hidden = true; });
$('btn-settings-save').addEventListener('click', async () => {
  setCfg({ token: $('in-token').value.trim(), operator: $('in-operator').value.trim(), nokbd: $('in-nokbd').checked });
  applyKeyboardMode();
  try {
    const r = await api('/api/yo');
    $('settings-backdrop').hidden = true;
    $('brand-sub').textContent = r.dispositivo;
    toast('Conectado como ' + r.dispositivo, 'ok');
    focusScan('in-articulo');
  } catch (err) {
    $('settings-status').textContent = err.message;
  }
});

/* ---------- arranque ---------- */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('./sw.js').catch(() => {}));
}
(async function init() {
  applyKeyboardMode();
  setSimb(etqSimb);
  if (!getCfg().token) { openSettings('Introduce la clave de acceso de este dispositivo.'); return; }
  try {
    const r = await api('/api/yo');
    $('brand-sub').textContent = r.dispositivo;
    impresora = r.impresora !== false;
  } catch { /* se avisa en api() */ }
  focusScan('in-articulo');
})();
