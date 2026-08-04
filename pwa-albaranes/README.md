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
└── servidor/           Backend real (Flask) + vinculación con Sage 200
```

## Despliegue de la PWA (GitHub Pages, Hostinger, o cualquier hosting estático)

**GitHub Pages (recomendado, ya configurado):** el workflow
`.github/workflows/deploy-pwa.yml` publica automáticamente esta carpeta
(sin `servidor/`) en GitHub Pages con cada cambio en `main`. Solo hace falta
activarlo una vez: en GitHub → Settings → Pages → "Source" → **GitHub
Actions**. La URL resultante (algo como
`https://sumintec-albaranes.github.io/Albaranes/`) ya sirve sobre HTTPS.

**Alternativa manual (Hostinger u otro hosting):**

1. Sube el contenido de esta carpeta (todo menos `servidor/`) a una carpeta
   pública del hosting.
2. **Requisito imprescindible: HTTPS.** Las PWA con cámara y service worker
   solo funcionan sobre HTTPS (o `localhost` en pruebas).

En ambos casos, abre la URL en el móvil → menú del navegador → "Añadir a
pantalla de inicio".

## El endpoint (backend)

La PWA no sabe nada de Sage; solo hace un `POST` con la foto y los datos al
endpoint que configures en **Ajustes** dentro de la app.

El backend real está en [`servidor/`](servidor/) — instrucciones completas de
instalación, alta de dispositivos y despliegue en `servidor/README.md`.
Resumen:

```bash
cd servidor
pip install -r requirements.txt
copy .env.example .env      # rellenar credenciales
python manage.py add-device "Móvil Almacén 1"
python app.py
```

Luego en la PWA → Ajustes:
- Endpoint: `https://tu-servidor/api/albaranes`
- Clave de acceso: el token que imprimió `add-device` para ese móvil
- Operario: nombre o código de quien usa el dispositivo

El backend guarda cada foto en la carpeta de red configurada (la misma que ya
usáis para vincular documentos a mano en Sage) y la vincula automáticamente
al albarán correspondiente.

## Vinculación con Sage 200

Resuelto y en funcionamiento: el backend escribe directamente en `LcDOCPdf`,
la tabla que usa Sage 200 al vincular un documento a mano desde
**Centro de información → Documentos → Vincular**. El detalle técnico
completo (cómo se identificó la tabla, qué columnas rellena, y el flujo de
matching) está en `servidor/README.md`.

## Seguridad

- Cada dispositivo guarda su clave localmente; nunca se comparte entre equipos.
- El endpoint valida la clave (`Authorization: Bearer ...`) en cada envío.
- Usa siempre HTTPS. Considera rotar la clave si un dispositivo se pierde.
- El backend limita el tamaño de subida y sanea nombres de fichero.
