# Instalar Ubicaciones Intec en el servidor

Tiempo estimado: 15–20 minutos. Se instala en el **mismo servidor que el
backend de albaranes**, porque ya tiene Python, NSSM y Caddy, y llega al SQL
de Sage.

## 1. Copiar el paquete

1. Copia `ubicaciones-intec.zip` al servidor.
2. Descomprímelo en `C:\Apps\Ubicaciones`. Tienen que quedar
   `C:\Apps\Ubicaciones\instalar.ps1`, `...\servidor\` y `...\web\`.

El paquete ya lleva `servidor\data\ubicaciones.db` con el historial de la carga
masiva del 16/11/2026. No lo borres.

## 2. Ejecutar el instalador

En el servidor: menú Inicio → *Windows PowerShell* → botón derecho →
**Ejecutar como administrador**:

```powershell
cd C:\Apps\Ubicaciones
powershell -ExecutionPolicy Bypass -File .\instalar.ps1
```

El script hace todo esto solo:

1. Comprueba Python.
2. Crea el entorno virtual e instala las dependencias.
3. Crea `servidor\.env` copiando la conexión a Sage del backend de albaranes
   (`C:\Apps\Albaranes\servidor\.env`). Si no lo encuentra, abre el Bloc de
   notas para rellenarlo a mano.
4. Prueba la conexión con Sage. Debe mostrar el artículo `0999000570` con la
   ubicación `0304040401`.
5. Instala y arranca el servicio de Windows **UbicacionesBackend** (puerto 8001,
   arranque automático).
6. Comprueba que responde.

Debe terminar con **"Instalacion terminada."** en verde. Si algo falla, se
para y dice qué revisar.

Si NSSM no está en `C:\Apps\nssm.exe`, indica la ruta:
`.\instalar.ps1 -Nssm D:\ruta\nssm.exe`

## 3. Publicarlo con HTTPS (Caddy)

Hace falta HTTPS para instalar la app en el móvil o la PDA y para escanear con
la cámara.

1. **DNS:** crea un subdominio, por ejemplo `ubicaciones.tudominio.com`,
   apuntando a la misma IP pública que el de albaranes.
2. **Caddy:** abre `C:\Apps\caddy\Caddyfile` y añade al final, sin tocar el
   bloque de albaranes:

   ```
   ubicaciones.tudominio.com {
       reverse_proxy 127.0.0.1:8001
   }
   ```

3. **Reinicia Caddy:**

   ```powershell
   Restart-Service caddy      # o el nombre con que se instaló el servicio de Caddy
   ```

4. **Comprueba** que `https://ubicaciones.tudominio.com/api/health` responde
   `{"ok": true, ...}`.

El puerto 443 ya está abierto por la app de albaranes. El 8001 **no** debe
abrirse hacia Internet.

### Alternativa solo red local (sin HTTPS)

Si de momento solo se va a usar dentro de la nave, con PDA con lector y PCs:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalar.ps1 -Red
```

Así se entra desde la red interna con `http://IP-DEL-SERVIDOR:8001`. El lector
de la PDA y el PC funcionan igual. Lo que **no** funcionará es la cámara del
móvil ni instalarla como app. Más adelante se puede pasar a Caddy volviendo a
ejecutar el script sin `-Red`.

## 4. Dar de alta los equipos

Cada PDA, móvil o PC necesita su propia clave:

```powershell
cd C:\Apps\Ubicaciones\servidor
.\.venv\Scripts\python manage.py add-device "PDA Almacen 1"
.\.venv\Scripts\python manage.py add-device "PC Oficina Compras"
```

Cada comando muestra la clave **una sola vez**. En cada equipo:

1. Abre la dirección de la app en el navegador (Chrome en Android).
2. En **Ajustes** (rueda dentada) pega la clave y escribe el nombre del
   operario.
3. En las PDA con lector marca *"no abrir el teclado en pantalla"*.
4. En el móvil o la PDA: menú de Chrome → **Añadir a pantalla de inicio**.

Si se pierde un equipo, se anula su clave sin afectar a los demás:

```powershell
.\.venv\Scripts\python manage.py list-devices
.\.venv\Scripts\python manage.py revoke-device 3
```

**Lector de la PDA:** tiene que enviar **Intro** (Enter) al final de cada
lectura. Es la configuración habitual; si no lo hace, se cambia en la app del
escáner de la PDA ("sufijo" o "terminador": Enter).

## 5. Impresora de etiquetas (Zebra ZD421)

La app imprime desde la pestaña **Etiquetas**. Es el servidor quien manda el
trabajo a la Zebra, así que funciona igual desde la PDA, el móvil o el PC.

La Zebra está por **USB en el PC ALM4** (192.168.2.47), compartida allí como
**Z_ENTRADAS**. En el servidor ya existe una impresora de Windows llamada
**ZEBRA** (ver *Administración de impresión*) cuyo puerto es
`\\192.168.2.47\Z_ENTRADAS`. La app imprime en esa cola **ZEBRA del
servidor**, y es Windows quien reenvía el trabajo a ALM4. Así la app no
necesita credenciales de ALM4, y si algún día cambia el PC o la impresora,
basta con cambiar el puerto de esa cola.
**ALM4 tiene que estar encendido** para imprimir.

1. **Comprueba en el servidor** que la cola **ZEBRA** existe, imprime (por
   ejemplo con una página de prueba) y que su puerto es
   `\\192.168.2.47\Z_ENTRADAS`.
2. **Resolución** de la Zebra: **203 ppp** (confirmada). Con 300 ppp los
   códigos largos se leerían mejor (ver nota abajo).
3. En `C:\Apps\Ubicaciones\servidor\.env` (el instalador ya lo pone así):

   ```
   ETIQUETAS_IMPRESORA=ZEBRA
   ETIQUETAS_DPI=203
   ```

   Reinicia: `Restart-Service UbicacionesBackend`.
4. **Si la prueba del paso 6 no sale** pero la cola ZEBRA imprime bien desde
   el servidor, el problema es la cuenta del servicio. Con la cuenta por
   defecto (LocalSystem), Windows puede no dejarle llegar al recurso
   compartido de ALM4. Es lo mismo que pasó con el backend de albaranes.
   Ejecútalo con la misma cuenta que aquel volviendo a lanzar el instalador:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalar.ps1 -CuentaServicio ".\administrador" -ClaveServicio "la-contraseña"
   ```

   En el **PC ALM4**, conviene que no se duerma (*Energía → Suspender:
   nunca*) y que la impresora no esté en pausa.
5. **Calibrar** en la impresora: rollo puesto, sensor en modo *separación*
   (gap), y pulsar el botón de avance dos veces para que mida la etiqueta.
6. **Fila de prueba**: imprime un marco en cada una de las 3 etiquetas y una
   línea donde empieza la zona imprimible (justo después del logo *intec*):

   ```powershell
   cd C:\Apps\Ubicaciones\servidor
   .\.venv\Scripts\python manage.py etiquetas-calibrar
   ```

   Para probar **antes de instalar el servidor**, con el fichero `calibrar.zpl`
   del paquete. En el propio servidor, por la cola ZEBRA:

   ```
   copy /b calibrar.zpl \\localhost\ZEBRA
   ```

   O desde cualquier PC de la red, directamente a ALM4:
   `copy /b calibrar.zpl \\ALM4\Z_ENTRADAS`.

   (en una consola `cmd`, no en PowerShell). Debe salir en cada etiqueta un
   **marco**, una **raya vertical** junto al logo y el texto **PRUEBA 1/2/3**.

   Si el marco sale desplazado, ajusta en el `.env` y repite:

   | Si… | Ajuste |
   |---|---|
   | Todo sale corrido a izquierda/derecha | `ETIQUETAS_AJUSTE_X_MM=0.5` (+ = derecha) |
   | Sale corrido arriba/abajo | `ETIQUETAS_AJUSTE_Y_MM=0.5` (+ = abajo) |
   | La línea pisa el logo, o queda mucho hueco | `ETIQUETAS_ZONA_LOGO_MM=4.5` |
   | Sale girado 180° (logo a la derecha) | `ETIQUETAS_INVERTIDA=1` |
   | La descripción se sale por la derecha | `ETIQUETAS_LETRA_ANCHO_MM=1.4` |
   | Barras poco negras | `ETIQUETAS_OSCURIDAD=20` (1–30) |

7. **Prueba real** con dos artículos (una fila de cada):

   ```powershell
   .\.venv\Scripts\python manage.py etiquetas 0999000570 1010000121 --cantidad 3
   ```

   Escanea las etiquetas con la PDA en **Consultar → Por artículo**: debe salir
   el artículo.

**Qué código de barras se imprime.** Por defecto, el **EAN** del artículo si
tiene un EAN-13 válido y, si no, el **código de artículo** (Code 128). Se
puede forzar el código de artículo en la app. Los dos se leen en esta app.

**Nota sobre códigos largos a 203 ppp.** Un código de artículo de 11 cifras en
Code 128 mide 28 mm con barra de 0,25 mm, que es todo el hueco libre de la
etiqueta. A 203 ppp hay que estrecharlo a 0,125 mm y puede costar leerlo; la
app lo avisa en rojo. Afecta solo a los artículos de 11 cifras **sin EAN**
(unos 8.000). Con una ZD421 de 300 ppp sale a 0,17 mm y se lee bien.

## 6. Comprobación final

- [ ] `Get-Service UbicacionesBackend` → `Running`
- [ ] La app abre desde una PDA y desde un PC.
- [ ] En **Consultar → Por artículo**, al buscar `0999000570` sale la
      ubicación `0304040401`.
- [ ] Prueba real: ubicar un artículo de prueba y abrir su ficha en
      **Sage 200** para ver la ubicación en el campo *Ubicación*.
- [ ] **Etiquetas:** la fila de calibrado sale centrada y una etiqueta
      impresa desde la app se lee con la PDA.
- [ ] La carpeta `C:\Apps\Ubicaciones\servidor\data\` está incluida en la
      copia de seguridad del servidor (contiene el historial).

## Mantenimiento

| Qué | Cómo |
|---|---|
| Ver el log | `C:\Apps\Ubicaciones\servidor\data\service.log` |
| Reiniciar | `Restart-Service UbicacionesBackend` |
| Actualizar a una versión nueva | Copiar encima los ficheros nuevos **sin borrar** `servidor\.env` ni `servidor\data\`, y volver a ejecutar `instalar.ps1` |
| Historial por consola | `.\.venv\Scripts\python manage.py historial --articulo 0999000570` |
| Desinstalar | `C:\Apps\nssm.exe remove UbicacionesBackend confirm` |
