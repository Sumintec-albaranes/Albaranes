# Albaranes Intec — backend

Recibe las fotos que envía la PWA, las guarda en la carpeta compartida que ya
usáis para vincular documentos en Sage, y las vincula automáticamente al
albarán correspondiente escribiendo en `LcDOCPdf` (la misma tabla que rellena
Sage 200 cuando alguien vincula un documento a mano desde
**Centro de información → Documentos → Vincular**). Ver el detalle técnico y
cómo se verificó en `../../` (plan de la sesión) — resumen rápido más abajo.

## Instalación

```bash
cd servidor
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Edita `.env`:

- `ALBARANES_STORAGE_DIR`: la carpeta de red donde ya guardáis los escaneos
  vinculados a mano (ej. `\\192.168.1.253\intec_buzon_general\ESCANEOS ENTRADAS`).
  El servicio debe tener permiso de escritura ahí.
- `SAGE_SQL_SERVER` / `SAGE_SQL_DATABASE`: el servidor SQL de Sage.
- `SAGE_SQL_READ_USER` / `SAGE_SQL_READ_PASSWORD`: cuenta de **solo lectura**
  (SELECT sobre `Proveedores`, `Clientes`, `CabeceraAlbaranProveedor`,
  `CabeceraAlbaranCliente`).
- `SAGE_SQL_WRITE_USER` / `SAGE_SQL_WRITE_PASSWORD`: cuenta con permiso de
  `INSERT` sobre `LcDOCPdf` (puede ser la misma que la de lectura si esa
  cuenta ya tiene ese permiso).
- `DASHBOARD_USER` / `DASHBOARD_PASSWORD`: acceso al panel interno.
- `SAGE_SQL_DRIVER`: si el servidor no tiene el "ODBC Driver 17/18 for SQL
  Server" instalado, cámbialo a `{SQL Server}` (el driver antiguo, más lento
  pero suele venir preinstalado en Windows).

## Alta de dispositivos (móviles)

```bash
python manage.py add-device "Móvil Almacén 1"
```

Copia el token que imprime en **Ajustes** de la PWA, en ese móvil. Si se
pierde un móvil, revócalo sin afectar a los demás:

```bash
python manage.py list-devices
python manage.py revoke-device 3
```

## Prueba controlada antes de activar la vinculación real

**No actives el matching automático en producción sin hacer antes esta
prueba con alguien delante del cliente de Sage 200**, comprobando visualmente
que el documento aparece bien vinculado:

```bash
python manage.py test-link --tipo compra --codigo 5232 --numero 2073 --archivo "C:\ruta\prueba.jpg"
```

Sin `--confirmar` es un **dry-run**: busca el albarán en Sage y muestra
exactamente qué fila se insertaría, sin tocar nada. Cuando el resultado tenga
sentido, repite con `--confirmar` para hacer el `INSERT` real y comprobar en
Sage 200 (Centro de información del albarán → Documentos) que el fichero
aparece vinculado y se abre bien desde la ruta de red.

## Arrancar en local (desarrollo)

```bash
python app.py
```

Sirve la API en `http://localhost:5000/api/albaranes` y el panel en
`http://localhost:5000/` (usuario/contraseña de `.env`). El job de matching
corre en un hilo de fondo cada `MATCH_INTERVAL_SECONDS`.

## Despliegue en el servidor Windows (producción) — guía paso a paso

Esto se ejecuta en `SUMISRV2016` (o el servidor donde vaya a vivir el
backend), con una PowerShell **como Administrador**.

### 1. Python y dependencias

```powershell
# Si no hay Python 3.11+ instalado, descargarlo de python.org e instalarlo
# marcando "Add python.exe to PATH".

cd C:\Apps\Albaranes\servidor          # o la ruta donde copies este repo
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
notepad .env                            # rellenar credenciales reales (ver mas arriba)
```

### 2. Prueba manual antes de instalarlo como servicio

```powershell
.venv\Scripts\python.exe -m waitress --host=127.0.0.1 --port=8000 app:app
```

Abre `http://localhost:8000/api/health` en el propio servidor: debe devolver
`{"ok": true, ...}`. Para el proceso (Ctrl+C) antes de seguir.

### 3. Instalarlo como servicio Windows con NSSM

Descargar [NSSM](https://nssm.cc/download), descomprimir y copiar
`nssm.exe` (la versión de 64 bits) a, por ejemplo, `C:\Apps\nssm.exe`.

```powershell
C:\Apps\nssm.exe install AlbaranesBackend "C:\Apps\Albaranes\servidor\.venv\Scripts\python.exe" "-m waitress --host=127.0.0.1 --port=8000 app:app"
C:\Apps\nssm.exe set AlbaranesBackend AppDirectory "C:\Apps\Albaranes\servidor"
C:\Apps\nssm.exe set AlbaranesBackend AppStdout "C:\Apps\Albaranes\servidor\data\service.log"
C:\Apps\nssm.exe set AlbaranesBackend AppStderr "C:\Apps\Albaranes\servidor\data\service.log"
C:\Apps\nssm.exe set AlbaranesBackend Start SERVICE_AUTO_START

REM Importante: NO dejar el servicio como LocalSystem si ALBARANES_STORAGE_DIR
REM esta en OTRO servidor (caso normal). LocalSystem no puede autenticar
REM conexiones SMB con credenciales alternativas de forma fiable. Ejecutarlo
REM como una cuenta de usuario real (ej. la de administrador del propio
REM servidor) resuelve esto:
C:\Apps\nssm.exe set AlbaranesBackend ObjectName ".\administrador" "la-contraseña-de-esa-cuenta"

C:\Apps\nssm.exe start AlbaranesBackend
```

Comprobar que arrancó: `Get-Service AlbaranesBackend` debe decir `Running`, y
`http://localhost:8000/api/health` debe seguir respondiendo.

**Sobre `ALBARANES_STORAGE_DIR` en otro servidor**: si la carpeta compartida
vive en una máquina distinta (típico: el backend en el servidor de Sage, los
documentos en un NAS/servidor de ficheros aparte) y la cuenta del servicio no
tiene ya acceso ahí, rellena `ALBARANES_SHARE_USER` /
`ALBARANES_SHARE_PASSWORD` en `.env` con unas credenciales que sí tengan
acceso a esa carpeta — `storage.py` autentica esa conexión SMB explícitamente
al arrancar (vía `pywin32`), porque `net use`/credenciales cacheadas no son
fiables desde un servicio. Comprobado en despliegue real: con el servicio
como `LocalSystem` la escritura fallaba con "Acceso denegado"; al pasarlo a
una cuenta de usuario real empezó a funcionar.

### 4. Caddy delante, con HTTPS hacia el dominio público

HTTPS es obligatorio: la PWA y su Service Worker no funcionan sin él.

```powershell
# Descargar Caddy (caddyserver.com/download) como caddy.exe, ej. en C:\Apps\caddy\
```

Crear `C:\Apps\caddy\Caddyfile` (sustituye `albaranes.tudominio.com` por el
dominio real, ya apuntado por DNS a la IP pública de este servidor):

```
albaranes.tudominio.com {
    reverse_proxy 127.0.0.1:8000
}
```

Instalar Caddy también como servicio con NSSM (mismo patrón que arriba,
apuntando a `caddy.exe run --config C:\Apps\caddy\Caddyfile`), o usar
`caddy.exe run --config C:\Apps\caddy\Caddyfile --environ` seguido de
`sc.exe` / el instalador de servicio que trae Caddy
(`caddy.exe windows-service` en versiones recientes). Caddy pedirá el
certificado HTTPS automáticamente la primera vez que reciba tráfico en el
dominio (Let's Encrypt), así que hace falta que el puerto 443 esté abierto en
el firewall/router hacia este servidor.

### 5. Carpeta compartida y firewall

- Confirmar que `ALBARANES_STORAGE_DIR` en `.env` apunta a la carpeta de red
  real (la misma que ya usáis para vincular documentos a mano), con permiso
  de **escritura** para la cuenta con la que corre el servicio, y de
  **lectura** para todos los PCs donde se usa Sage 200.
- Abrir el puerto 443 (HTTPS) entrante hacia este servidor en el
  firewall/router. El puerto 8000 (waitress) **no** debe estar abierto hacia
  fuera, solo Caddy en 443 — Caddy es quien habla con el 8000 en local.

### 6. Backups

La carpeta `data/` (SQLite + miniaturas) debe entrar en la copia de
seguridad habitual del servidor.

### 7. Comprobación final

- `https://albaranes.tudominio.com/api/health` responde `{"ok": true}`.
- La PWA (publicada aparte, ver README principal) tiene en Ajustes el
  Endpoint apuntando a `https://albaranes.tudominio.com/api/albaranes`.
- Dar de alta el primer dispositivo real: `manage.py add-device "..."`.
- Repetir la prueba controlada de `manage.py test-link` (sin y con
  `--confirmar`) contra un albarán de prueba real, para confirmar que desde
  el servidor definitivo también escribe bien en Sage antes de dar el acceso
  a los operarios.

## Cómo funciona la vinculación (resumen)

1. La PWA sube la foto + los datos que teclea el operario (número, proveedor
   o cliente, tipo, notas).
2. El backend la guarda en `ALBARANES_STORAGE_DIR/<año>/` y la dedaja en
   SQLite propia con estado `staged`.
3. Cada `MATCH_INTERVAL_SECONDS`, `matcher.py`:
   - resuelve el proveedor/cliente por nombre contra `Proveedores`/`Clientes`
     de Sage (si hay más de una coincidencia, o ninguna, pasa a
     `needs_review` para que alguien lo resuelva a mano en el panel);
   - busca el albarán exacto por número en
     `CabeceraAlbaranProveedor`/`CabeceraAlbaranCliente`. **Importante**: el
     número que teclea el operario es el que ve impreso en el papel, que no
     siempre coincide con el correlativo interno que le asigna Sage al
     grabarlo. Si no encuentra coincidencia exacta, reintenta en ciclos
     siguientes (por si aún no está grabado en Sage) y, pasados unos días sin
     éxito, lo deja en `needs_review` con los albaranes recientes de ese
     proveedor/cliente como candidatos para que alguien lo vincule a mano
     desde el panel;
   - si lo encuentra, hace `INSERT INTO LcDOCPdf` replicando el mismo patrón
     que usa Sage al vincular a mano (`CodigoDocumentoLc='ALP'` para compras,
     `'ALC'` para ventas, `DOCExternoLc=-1`, `DOCPathExternoLc` = ruta de red
     del fichero). Solo se hace `INSERT`, nunca se toca ninguna otra tabla de
     Sage.
4. El panel (`/`, usuario/contraseña de `.env`) permite ver en qué estado
   está cada captura, corregir datos mal escritos desde el móvil, forzar un
   reintento o vincular a mano indicando Ejercicio/Serie/Número.

## Albaranes de venta escaneados en lote

Se escanean de golpe los albaranes de venta firmados (un solo PDF con todas
las hojas) y se dejan en `VENTAS_INBOX_DIR`
(`\\192.168.1.253\intec_buzon_general\ESCANEOS ALB. CLIENTES`). El backend
(`ventas_escaneo.py`) revisa esa carpeta cada `VENTAS_INTERVAL_SECONDS` y:

1. lee en cada hoja el **código de barras que imprime Sage** bajo la cabecera
   (`Ejercicio/Serie/Número`, p. ej. `2026/CRE/19228`). No es OCR: es la
   clave exacta de `CabeceraAlbaranCliente`;
2. junta las hojas seguidas con el mismo código (albaranes de varias hojas).
   Una hoja ilegible entre dos hojas del mismo albarán se une a él;
3. guarda un PDF por albarán en `VINCULADOS\<año>\2026CRE19228.pdf` (mismo
   formato de nombre que T-Sign) y lo vincula en Sage (`LcDOCPdf`, `ALC`).
   Si el albarán ya tenía un documento (T-Sign u otro), se añade como uno más;
4. lo ilegible o inexistente en Sage va a `REVISAR\` y al panel
   **/ventas**, donde se asigna escribiendo ejercicio/serie/número;
5. mueve el PDF original a `PROCESADOS\` (o a `ERRORES\` si falla). Si llega
   otra vez el mismo PDF, se detecta y no se duplica nada.

Notas de la prueba con el lote real `PRUEBA 02-11-26` (7 hojas, 300 ppp):
se leyeron 7/7. La lectura directa del código solo leía 1/7 por las rayas
verticales que deja el alimentador del escáner; por eso el lector recorre el
código franja a franja y prueba pequeñas inclinaciones y la hoja boca abajo.
**Mantener limpio el cristal del alimentador** reduce las hojas a revisar.

### Puesta en marcha

```powershell
.venv\Scripts\pip install -r requirements.txt    # añade pypdf, pypdfium2, zxing-cpp
```

En `.env`:

```
VENTAS_INBOX_DIR=\\192.168.1.253\intec_buzon_general\ESCANEOS ALB. CLIENTES
VENTAS_ACTIVO=0      # modo prueba: separa y guarda, NO vincula en Sage
```

Pruebas, de menos a más:

```powershell
python manage.py ventas-analizar "C:\ruta\lote.pdf"   # solo lectura, no escribe ni mueve nada
python manage.py ventas-procesar "C:\ruta\lote.pdf"   # separa y guarda (con VENTAS_ACTIVO=0 no toca Sage)
python manage.py ventas-vincular 12                   # INSERT real de UN documento (#id del panel)
```

Tras `ventas-vincular`, comprobar en Sage 200 (Centro de información del
albarán → Documentos) que el PDF aparece y se abre. Cuando esté validado,
poner `VENTAS_ACTIVO=1` y reiniciar el servicio (`nssm restart AlbaranesBackend`).

## Cierre mensual de stock por correo

`stock_mensual.py` sustituye al listado manual de cada mes (informe
`_TS_BalanceStock` + cruce con el maestro de GID). El día `STOCK_DIA_ENVIO`
(5) a partir de las `STOCK_HORA_ENVIO` (7:00) calcula desde Sage el stock a
último día del mes anterior de cada empresa de `STOCK_EMPRESAS` y:

- guarda un Excel por empresa en `STOCK_CARPETA_INFORMES\<año>\MM-MES EMPRESA STOCK CIERRE.xlsx`
  (hojas: Resumen por sección con variación, Stock completo y una por cada alerta);
- manda un correo a `STOCK_EMAILS` con el resumen por sección y empresa, las
  alertas y los Excel adjuntos.

Se manda una vez por mes (tabla `stock_envios`); si el servidor está apagado el
día 5, sale en cuanto arranque. Las alertas son: stock negativo (el informe de
Sage no lo saca), obsoletos que siguen entrando, obsoletos que se venden,
candidatos a obsoleto (sin compra ni venta desde `STOCK_FECHA_OBSOLETO`) y stock
sin valorar. El panel del Hub calcula lo mismo (paquete `StockMensual`).

### Puesta en marcha

```powershell
.venv\Scripts\pip install openpyxl
# Una sola vez: fechas de GID desde CRUCE FECHAS (unos segundos)
.venv\Scripts\python manage.py stock-importar-gid
# Ver el cierre de un mes sin enviar nada
.venv\Scripts\python manage.py stock-cierre 2026-11 --salida C:\Temp\stock
# Correo de prueba solo a una persona
.venv\Scripts\python manage.py stock-cierre 2026-11 --enviar --a alguien@suministrointec.com
```

Rellenar `STOCK_EMAILS` (y `STOCK_CARPETA_INFORMES`) en `.env` y reiniciar el
servicio. Si el cierre de un mes ya se mandó a mano y no se quiere que el
automático lo repita: `stock-cierre AAAA-MM --enviar --marcar`.
