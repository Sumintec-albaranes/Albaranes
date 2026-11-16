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

## 5. Comprobación final

- [ ] `Get-Service UbicacionesBackend` → `Running`
- [ ] La app abre desde una PDA y desde un PC.
- [ ] En **Consultar → Por artículo**, al buscar `0999000570` sale la
      ubicación `0304040401`.
- [ ] Prueba real: ubicar un artículo de prueba y abrir su ficha en
      **Sage 200** para ver la ubicación en el campo *Ubicación*.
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
