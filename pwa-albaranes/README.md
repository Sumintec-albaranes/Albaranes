# Albaranes Intec — PWA de captura

App web instalable para fotografiar albaranes desde el móvil y enviarlos a tu
servidor, como primer eslabón de la integración con Sage 200.

## Qué hace

- Captura la foto del albarán con la cámara del móvil.
- Permite añadir número de albarán, proveedor/cliente, tipo (compra/venta),
  nº de documento Sage y notas.
- Reduce el peso de la imagen automáticamente antes de enviarla.
- Guarda cada captura en una **cola persistente** (IndexedDB): sobrevive a
  cierres de la app y a la falta de conexión.
- Envía al servidor en cuanto hay red; reintenta solo lo que falló.
- Funciona **offline** y es **instalable** en la pantalla de inicio (PWA).

## Estructura

```
pwa-albaranes/
├── index.html          Interfaz
├── styles.css          Estilos (identidad industrial)
├── app.js              Lógica: captura, cola, subida, reintentos
├── sw.js               Service worker (offline + instalable)
├── manifest.json       Metadatos de la PWA
├── icons/              Iconos de la app
└── servidor_ejemplo/
    └── endpoint.py     Backend receptor de ejemplo (Flask)
```

## Despliegue de la PWA (Hostinger o cualquier hosting estático)

1. Sube el contenido de esta carpeta (todo menos `servidor_ejemplo/`) a una
   carpeta pública del hosting.
2. **Requisito imprescindible: HTTPS.** Las PWA con cámara y service worker
   solo funcionan sobre HTTPS (o `localhost` en pruebas).
3. Abre la URL en el móvil → menú del navegador → "Añadir a pantalla de inicio".

## El endpoint (backend)

La PWA no sabe nada de Sage; solo hace un `POST` con la foto y los datos al
endpoint que configures en **Ajustes** dentro de la app.

Prueba local del ejemplo:

```bash
cd servidor_ejemplo
pip install flask
export ALBARANES_TOKEN="una-clave-larga"
python endpoint.py
```

Luego en la PWA → Ajustes:
- Endpoint: `https://tu-servidor/api/albaranes`
- Clave de acceso: la misma que `ALBARANES_TOKEN`
- Operario: nombre o código de quien usa el dispositivo

El backend guarda cada foto en `albaranes_recibidos/AAAA/MM/tipo/` con un nombre
normalizado y anota el registro en `_staging.jsonl`, listo para el siguiente paso.

## Siguiente paso: vinculación con Sage 200

El fichero `endpoint.py` incluye el esqueleto (`procesar_staging_pendientes`)
del proceso batch que hará el matching y la vinculación. Está **sin implementar
a propósito**: la estructura del gestor documental de Sage 200 (tabla puente,
rutas de fichero, BLOB vs carpeta) depende de tu versión e instalación.

Recomendación: sube un adjunto manualmente desde la interfaz de Sage a un
documento de compra, y observa en SSMS qué tabla y qué ruta se rellenan. Con esa
información replicamos la escritura por script (pyodbc) y cerramos el círculo.

## Seguridad

- Cada dispositivo guarda su clave localmente; nunca se comparte entre equipos.
- El endpoint valida la clave (`Authorization: Bearer ...`) en cada envío.
- Usa siempre HTTPS. Considera rotar la clave si un dispositivo se pierde.
- El backend limita el tamaño de subida y sanea nombres de fichero.
