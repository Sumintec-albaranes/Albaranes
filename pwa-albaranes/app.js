/* ============================================================
   Albaranes Intec — app logic
   - Captura de foto (input capture)
   - Cola persistente en IndexedDB (sobrevive a cierres/offline)
   - Subida al endpoint con reintentos
   - Ajustes locales por dispositivo
   ============================================================ */

'use strict';

/* ---------- Config storage (localStorage) ---------- */
const CFG_KEY = 'albaranes_cfg_v1';
const getCfg = () => {
  try { return JSON.parse(localStorage.getItem(CFG_KEY)) || {}; }
  catch { return {}; }
};
const setCfg = (c) => localStorage.setItem(CFG_KEY, JSON.stringify(c));

/* ---------- IndexedDB queue ---------- */
const DB_NAME = 'albaranes_db';
const STORE = 'queue';
let db;

function openDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = (e) => {
      const d = e.target.result;
      if (!d.objectStoreNames.contains(STORE)) {
        d.createObjectStore(STORE, { keyPath: 'id' });
      }
    };
    req.onsuccess = (e) => { db = e.target.result; resolve(db); };
    req.onerror = () => reject(req.error);
  });
}

function tx(mode) { return db.transaction(STORE, mode).objectStore(STORE); }

function dbPut(item) {
  return new Promise((res, rej) => {
    const r = tx('readwrite').put(item);
    r.onsuccess = () => res();
    r.onerror = () => rej(r.error);
  });
}
function dbGetAll() {
  return new Promise((res, rej) => {
    const r = tx('readonly').getAll();
    r.onsuccess = () => res(r.result || []);
    r.onerror = () => rej(r.error);
  });
}
function dbDelete(id) {
  return new Promise((res, rej) => {
    const r = tx('readwrite').delete(id);
    r.onsuccess = () => res();
    r.onerror = () => rej(r.error);
  });
}

/* ---------- Helpers ---------- */
const $ = (id) => document.getElementById(id);
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

function toast(msg, kind) {
  const t = $('toast');
  t.textContent = msg;
  t.className = 'toast' + (kind ? ' toast-' + kind : '');
  t.hidden = false;
  requestAnimationFrame(() => t.classList.add('show'));
  clearTimeout(toast._t);
  toast._t = setTimeout(() => {
    t.classList.remove('show');
    setTimeout(() => { t.hidden = true; }, 300);
  }, 2600);
}

// Downscale a captured image to a reasonable size before storing/sending.
function processImage(file, maxDim = 1600, quality = 0.82) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      URL.revokeObjectURL(url);
      let { width: w, height: h } = img;
      if (w > maxDim || h > maxDim) {
        const scale = maxDim / Math.max(w, h);
        w = Math.round(w * scale);
        h = Math.round(h * scale);
      }
      const canvas = document.createElement('canvas');
      canvas.width = w; canvas.height = h;
      canvas.getContext('2d').drawImage(img, 0, 0, w, h);
      canvas.toBlob(
        (blob) => blob ? resolve(blob) : reject(new Error('toBlob null')),
        'image/jpeg', quality
      );
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('image load')); };
    img.src = url;
  });
}

const blobToDataURL = (blob) => new Promise((res, rej) => {
  const r = new FileReader();
  r.onload = () => res(r.result);
  r.onerror = () => rej(r.error);
  r.readAsDataURL(blob);
});

/* ---------- App state ---------- */
let pendingCapture = null; // { blob, dataUrl } awaiting metadata

/* ---------- Rendering ---------- */
const STATUS_LABEL = {
  pending: 'En cola',
  sending: 'Enviando',
  done: 'Enviado',
  error: 'Error'
};

async function render() {
  const items = (await dbGetAll()).sort((a, b) => b.created - a.created);
  const list = $('queue-list');
  const empty = $('queue-empty');
  $('queue-count').textContent = items.length;

  if (!items.length) {
    empty.hidden = false;
    list.innerHTML = '';
    return;
  }
  empty.hidden = true;

  list.innerHTML = items.map((it) => {
    const st = it.status;
    const meta = [it.supplier, it.type === 'venta' ? 'Venta' : 'Compra']
      .filter(Boolean).join(' · ');
    const retry = st === 'error'
      ? `<button class="qi-retry" data-retry="${it.id}">Reintentar</button>`
      : '';
    return `
      <li class="queue-item">
        <img class="qi-thumb" src="${it.thumb}" alt="">
        <div class="qi-body">
          <div class="qi-number">${escapeHtml(it.number || 'Sin número')}</div>
          <div class="qi-meta">${escapeHtml(meta || '—')}</div>
        </div>
        ${retry}
        <span class="qi-status st-${st}">
          <span class="sdot"></span>${STATUS_LABEL[st]}
        </span>
      </li>`;
  }).join('');

  list.querySelectorAll('[data-retry]').forEach((btn) => {
    btn.addEventListener('click', () => retryItem(btn.dataset.retry));
  });
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

/* ---------- Capture flow ---------- */
$('btn-capture').addEventListener('click', () => $('file-input').click());

$('file-input').addEventListener('change', async (e) => {
  const file = e.target.files && e.target.files[0];
  e.target.value = '';
  if (!file) return;
  try {
    const blob = await processImage(file);
    const dataUrl = await blobToDataURL(blob);
    pendingCapture = { blob, dataUrl };
    $('sheet-img').src = dataUrl;
    $('in-number').value = '';
    $('in-supplier').value = '';
    $('in-doc').value = '';
    $('in-notes').value = '';
    $('in-type').value = 'compra';
    openSheet('sheet-backdrop');
    setTimeout(() => $('in-number').focus(), 300);
  } catch (err) {
    toast('No se pudo procesar la imagen', 'err');
  }
});

$('btn-discard').addEventListener('click', () => {
  pendingCapture = null;
  closeSheet('sheet-backdrop');
});

$('btn-save').addEventListener('click', async () => {
  if (!pendingCapture) return;

  const number = $('in-number').value.trim();
  const supplier = $('in-supplier').value.trim();
  if (!number) {
    toast('Falta el número de albarán', 'err');
    $('in-number').focus();
    return;
  }
  if (!supplier) {
    toast('Falta el proveedor / cliente', 'err');
    $('in-supplier').focus();
    return;
  }

  const cfg = getCfg();
  const item = {
    id: uid(),
    created: Date.now(),
    number,
    supplier,
    type: $('in-type').value,
    doc: $('in-doc').value.trim(),
    notes: $('in-notes').value.trim(),
    operator: cfg.operator || '',
    status: 'pending',
    thumb: pendingCapture.dataUrl,   // small preview (already downscaled)
    blob: pendingCapture.blob        // the JPEG to upload
  };
  await dbPut(item);
  pendingCapture = null;
  closeSheet('sheet-backdrop');
  toast('Albarán encolado', 'ok');
  await render();
  flushQueue();
});

/* ---------- Upload ---------- */
async function uploadItem(item) {
  const cfg = getCfg();
  if (!cfg.endpoint) {
    throw new Error('no-endpoint');
  }
  const fd = new FormData();
  fd.append('file', item.blob, `${item.number || item.id}.jpg`);
  fd.append('number', item.number);
  fd.append('supplier', item.supplier);
  fd.append('type', item.type);
  fd.append('doc', item.doc);
  fd.append('notes', item.notes);
  fd.append('operator', item.operator);
  fd.append('captured_at', new Date(item.created).toISOString());

  const headers = {};
  if (cfg.token) headers['Authorization'] = 'Bearer ' + cfg.token;

  const resp = await fetch(cfg.endpoint, {
    method: 'POST',
    headers,
    body: fd
  });
  if (!resp.ok) throw new Error('http-' + resp.status);
  return resp;
}

let flushing = false;
async function flushQueue() {
  if (flushing) return;
  if (!navigator.onLine) return;
  flushing = true;
  try {
    const items = (await dbGetAll())
      .filter((i) => i.status === 'pending')
      .sort((a, b) => a.created - b.created);

    for (const item of items) {
      item.status = 'sending';
      await dbPut(item);
      await render();
      try {
        await uploadItem(item);
        item.status = 'done';
        await dbPut(item);
        await render();
        // auto-clear delivered items after a short delay
        setTimeout(async () => {
          await dbDelete(item.id);
          await render();
        }, 4000);
      } catch (err) {
        item.status = err.message === 'no-endpoint' ? 'pending' : 'error';
        await dbPut(item);
        await render();
        if (err.message === 'no-endpoint') {
          toast('Configura el endpoint en Ajustes', 'err');
          break;
        }
      }
    }
  } finally {
    flushing = false;
  }
}

async function retryItem(id) {
  const items = await dbGetAll();
  const item = items.find((i) => i.id === id);
  if (!item) return;
  item.status = 'pending';
  await dbPut(item);
  await render();
  flushQueue();
}

/* ---------- Sheets (modals) ---------- */
function openSheet(id) { $(id).hidden = false; }
function closeSheet(id) { $(id).hidden = true; }

// Backdrop click closes
document.querySelectorAll('.sheet-backdrop').forEach((bd) => {
  bd.addEventListener('click', (e) => {
    if (e.target === bd) {
      if (bd.id === 'sheet-backdrop') pendingCapture = null;
      bd.hidden = true;
    }
  });
});

/* ---------- Settings ---------- */
$('btn-settings').addEventListener('click', () => {
  const cfg = getCfg();
  $('in-endpoint').value = cfg.endpoint || '';
  $('in-token').value = cfg.token || '';
  $('in-operator').value = cfg.operator || '';
  openSheet('settings-backdrop');
});
$('btn-settings-close').addEventListener('click', () => closeSheet('settings-backdrop'));
$('btn-settings-save').addEventListener('click', () => {
  setCfg({
    endpoint: $('in-endpoint').value.trim(),
    token: $('in-token').value.trim(),
    operator: $('in-operator').value.trim()
  });
  closeSheet('settings-backdrop');
  toast('Ajustes guardados', 'ok');
  flushQueue();
});

/* ---------- Network status ---------- */
function updateNet() {
  $('net-strip').hidden = navigator.onLine;
  if (navigator.onLine) flushQueue();
}
window.addEventListener('online', updateNet);
window.addEventListener('offline', updateNet);

/* ---------- Service worker ---------- */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  });
}

/* ---------- Boot ---------- */
(async function init() {
  await openDB();
  await render();
  updateNet();
  flushQueue();
  // Periodic retry every 30s while app is open
  setInterval(flushQueue, 30000);
})();
