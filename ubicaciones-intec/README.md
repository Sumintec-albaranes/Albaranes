
# Ubicaciones Intec

Programa independiente para **ubicar artículos del almacén** y que la ubicación
quede en la **ficha del artículo de Sage 200** (campos estándar *Ubicación* y
*Ubicación 2*). TStock no se modifica.

- **PDA / móvil:** se escanea el EAN del artículo y la etiqueta de la ubicación.
- **PC:** la misma web en el navegador, para buscar por código o descripción.
- **Ubicación principal y secundaria** por artículo (máximo 2).
- Si la ubicación no existe, se ofrece **crearla** en el maestro de Sage
  (*Ubicaciones*), solo si tiene **8 o 10 números**.
- **Consultar por artículo:** se busca por EAN, código, referencia de
  proveedor o descripción, y dice en qué ubicación está (principal,
  secundaria y dónde hay stock). Si hay stock en una ubicación que no es la
  asignada, aparece en rojo.
- **Consultar por ubicación:** qué artículos tiene asignados y cuáles tienen
  stock en ella.
- **Historial** de cambios: quién, cuándo, de qué ubicación a cuál.
- **Carga masiva** desde el stock actual de Sage/TStock o desde un Excel/CSV.
- **Etiquetas de artículo** en la Zebra ZD421 (rollo de 3 × 33 × 11 mm con el
  logo *intec* preimpreso): descripción en 2 líneas y código de barras (EAN si
  lo tiene, o el código de artículo), con vista previa en la app. Se configura
  y calibra según [INSTALAR.md](INSTALAR.md#5-impresora-de-etiquetas-zebra-zd421).

> Asignar una ubicación **no mueve stock**. Los traspasos entre ubicaciones
> siguen haciéndose en TStock.

## Qué toca en Sage

| Tabla | Operación | Cuándo |
|---|---|---|
| `Articulos` | `UPDATE Ubicacion` / `Ubicacion2` de un artículo | al asignar, cambiar o quitar |
| `Ubicaciones` | `INSERT` (empresa, almacén, código) | al crear una ubicación nueva |
| `Articulos`, `Ubicaciones`, `AcumuladoStock` | `SELECT` | consultas |

Nada más. Antes de escribir se comprueba que el valor actual sigue siendo el
que vio el operario. Si alguien lo cambió entretanto, no se pisa y se avisa.

## Instalación (servidor Windows)

Ver **[INSTALAR.md](INSTALAR.md)**: el script `instalar.ps1` deja el servicio
`UbicacionesBackend` funcionando en el puerto 8001, y la guía explica cómo
publicarlo con Caddy (HTTPS).

Prueba manual en desarrollo:

```powershell
cd servidor
.venv\Scripts\python.exe -m waitress --host=127.0.0.1 --port=8001 app:app
```

## Dar de alta los equipos

Cada PDA, móvil o PC necesita su clave:

```powershell
.venv\Scripts\python manage.py add-device "PDA Almacén 1"
.venv\Scripts\python manage.py add-device "PC Oficina"
.venv\Scripts\python manage.py list-devices
.venv\Scripts\python manage.py revoke-device 3
```

La clave se pega en **Ajustes** de la app, junto con el nombre del operario.
En las PDA con lector conviene marcar *"no abrir el teclado en pantalla"*.
El lector debe estar configurado para enviar **Intro** al final de cada
lectura (es lo habitual).

## Carga masiva de ubicaciones existentes

Sin `--confirmar` **solo simula**: no escribe nada y deja un informe CSV en
`servidor/data/` con lo que haría con cada artículo.

```powershell
# 1) Desde el stock actual de Sage/TStock (ubicación donde hay stock -> principal)
.venv\Scripts\python manage.py cargar-desde-stock
.venv\Scripts\python manage.py cargar-desde-stock --confirmar

# 2) Desde un Excel guardado como CSV: codigo;ubicacion[;ubicacion2]
.venv\Scripts\python manage.py cargar-csv ubicaciones.csv
.venv\Scripts\python manage.py cargar-csv ubicaciones.csv --confirmar
```

Opciones:

- `--sobrescribir`: pisa las ubicaciones que ya estén rellenas con otro valor.
  Por defecto se respetan.
- `--crear`: da de alta en Sage las ubicaciones que no existan, si tienen 8 o
  10 números. Por defecto esas filas se omiten y se listan en el informe.

Si Excel ha quitado los ceros iniciales, se corrigen solos: el artículo
`999000570` pasa a `0999000570` y la ubicación `304040401` a `0304040401`.
Cada cambio queda en el historial como "carga masiva".

Conviene hacer la carga real **fuera de horario y con copia de seguridad** de
la base de Sage. Escribe en lotes de 200 artículos.

## Historial

En la app (pestaña *Historial*) o por consola:

```powershell
.venv\Scripts\python manage.py historial --articulo 0999000570
```

Se guarda en `servidor/data/ubicaciones.db`, que debe entrar en la copia de
seguridad.
