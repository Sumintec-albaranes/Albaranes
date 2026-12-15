<#
  Instalador de Ubicaciones Intec en el servidor Windows.
  Ejecutar en una PowerShell COMO ADMINISTRADOR, desde la carpeta donde se ha
  descomprimido el paquete (ej. C:\Apps\Ubicaciones):

    powershell -ExecutionPolicy Bypass -File .\instalar.ps1

  Opciones:
    -Red                 Escucha en toda la red local (http://SERVIDOR:8001) y
                         abre el puerto en el firewall. Usar solo si NO se va a
                         publicar con Caddy/HTTPS.
    -Puerto 8001         Puerto interno del servicio.
    -Nssm C:\Apps\nssm.exe
    -EnvAlbaranes C:\Apps\Albaranes\servidor\.env
                         Si existe, se copian de ahi los datos de conexion a Sage.
    -Impresora ZEBRA     Zebra de etiquetas: nombre de la impresora en Windows
                         (por defecto la cola ZEBRA del servidor, que reenvia a
                         \\ALM4\Z_ENTRADAS), IP (puerto 9100) o \\PC\recurso.
                         Solo si el .env aun no la tiene.
    -Dpi 203             Resolucion de la Zebra (203 o 300).
    -CuentaServicio .\administrador -ClaveServicio "..."
                         Ejecuta el servicio con esa cuenta en vez de LocalSystem
                         (necesario si el servicio no llega a la impresora compartida
                         en otro PC, igual que el backend de albaranes).

  Se puede volver a ejecutar sin problema (p.ej. tras actualizar ficheros):
  respeta el .env y la carpeta data\ existentes y reinicia el servicio.
#>
param(
  [string]$Nssm = "C:\Apps\nssm.exe",
  [string]$EnvAlbaranes = "C:\Apps\Albaranes\servidor\.env",
  [int]$Puerto = 8001,
  [switch]$Red,
  [string]$Impresora = "ZEBRA",
  [int]$Dpi = 203,
  [string]$CuentaServicio = "",
  [string]$ClaveServicio = ""
)

$ErrorActionPreference = "Stop"
$Raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
$Srv = Join-Path $Raiz "servidor"
$Venv = Join-Path $Srv ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$Servicio = "UbicacionesBackend"
$Escucha = if ($Red) { "0.0.0.0" } else { "127.0.0.1" }

function Paso($t) { Write-Host ""; Write-Host "==> $t" -ForegroundColor Cyan }
function Ok($t) { Write-Host "    $t" -ForegroundColor Green }

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw "Abre la PowerShell con 'Ejecutar como administrador' y vuelve a lanzar el script."
}
if (-not (Test-Path (Join-Path $Srv "app.py"))) { throw "No encuentro servidor\app.py junto a este script ($Raiz)." }

# ------------------------------------------------------------------ Python --
Paso "1/6 Python"
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
  throw "No hay Python en el PATH. Instala Python 3.11 o superior desde python.org marcando 'Add python.exe to PATH' y repite."
}
& python --version

# ------------------------------------------------------------ dependencias --
Paso "2/6 Entorno virtual y dependencias"
if (-not (Test-Path $Py)) { & python -m venv $Venv; if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el entorno virtual." } }
& $Py -m pip install --disable-pip-version-check --quiet -r (Join-Path $Srv "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Fallo instalando dependencias (revisa la conexion a Internet del servidor)." }
Ok "Dependencias instaladas."

# --------------------------------------------------------------------- .env --
Paso "3/6 Configuracion (.env)"
$EnvFile = Join-Path $Srv ".env"
if (Test-Path $EnvFile) {
  Ok "Ya existe servidor\.env; se mantiene."
} elseif (Test-Path $EnvAlbaranes) {
  $e = @{}
  foreach ($l in [IO.File]::ReadAllLines($EnvAlbaranes)) {
    if ($l -match '^\s*([A-Z_]+)\s*=(.*)$') { $e[$matches[1]] = $matches[2].Trim() }
  }
  $usr = $e['SAGE_SQL_WRITE_USER']; $clave = $e['SAGE_SQL_WRITE_PASSWORD']
  if (-not $usr) { $usr = $e['SAGE_SQL_READ_USER']; $clave = $e['SAGE_SQL_READ_PASSWORD'] }
  $drv = $e['SAGE_SQL_DRIVER']; if (-not $drv) { $drv = "{ODBC Driver 17 for SQL Server}" }
  $db = $e['SAGE_SQL_DATABASE']; if (-not $db) { $db = "Sage" }
  $emp = $e['SAGE_CODIGO_EMPRESA']; if (-not $emp) { $emp = "1" }
  $lineas = @(
    "SAGE_SQL_DRIVER=$drv",
    "SAGE_SQL_SERVER=$($e['SAGE_SQL_SERVER'])",
    "SAGE_SQL_DATABASE=$db",
    "SAGE_SQL_USER=$usr",
    "SAGE_SQL_PASSWORD=$clave",
    "SAGE_CODIGO_EMPRESA=$emp",
    "SAGE_CODIGO_ALMACEN=01"
  )
  [IO.File]::WriteAllLines($EnvFile, $lineas)
  Ok "Creado servidor\.env con los datos de Sage del backend de albaranes ($EnvAlbaranes)."
} else {
  Copy-Item (Join-Path $Srv ".env.example") $EnvFile
  Write-Host "    Rellena servidor, usuario y contrasena de Sage en el Bloc de notas, guarda y cierralo..." -ForegroundColor Yellow
  Start-Process notepad.exe $EnvFile -Wait
}
$envTxt = [IO.File]::ReadAllText($EnvFile)
if ($envTxt -notmatch '(?m)^\s*ETIQUETAS_IMPRESORA\s*=') {
  $extra = "`r`n# Impresora de etiquetas Zebra: IP (puerto 9100) o nombre de la impresora en Windows. Ver INSTALAR.md`r`n" +
           "ETIQUETAS_IMPRESORA=$Impresora`r`nETIQUETAS_DPI=$Dpi`r`n"
  [IO.File]::AppendAllText($EnvFile, $extra)
  if ($Impresora) { Ok "Impresora de etiquetas: $Impresora ($Dpi ppp)." }
  else { Write-Host "    Sin impresora de etiquetas (ETIQUETAS_IMPRESORA vacio en servidor\.env)." -ForegroundColor Yellow }
}

# ------------------------------------------------------------ prueba Sage --
Paso "4/6 Comprobando conexion con Sage"
Push-Location $Srv
try {
  & $Py manage.py check-sage --articulo 0999000570
  if ($LASTEXITCODE -ne 0) { throw "No conecta con Sage. Revisa servidor\.env (servidor, usuario, contrasena, SAGE_SQL_DRIVER)." }
} finally { Pop-Location }

# ---------------------------------------------------------------- servicio --
Paso "5/6 Servicio de Windows ($Servicio)"
if (-not (Test-Path $Nssm)) {
  throw "No encuentro NSSM en $Nssm. Descargalo de https://nssm.cc/download (nssm.exe de 64 bits) o indica la ruta con -Nssm."
}
New-Item -ItemType Directory -Force (Join-Path $Srv "data") | Out-Null
$args_ = "-m waitress --host=$Escucha --port=$Puerto app:app"
if (Get-Service $Servicio -ErrorAction SilentlyContinue) {
  & $Nssm stop $Servicio | Out-Null
} else {
  & $Nssm install $Servicio $Py $args_ | Out-Null
}
& $Nssm set $Servicio Application $Py | Out-Null
& $Nssm set $Servicio AppParameters $args_ | Out-Null
& $Nssm set $Servicio AppDirectory $Srv | Out-Null
& $Nssm set $Servicio AppStdout (Join-Path $Srv "data\service.log") | Out-Null
& $Nssm set $Servicio AppStderr (Join-Path $Srv "data\service.log") | Out-Null
& $Nssm set $Servicio DisplayName "Ubicaciones Intec" | Out-Null
& $Nssm set $Servicio Start SERVICE_AUTO_START | Out-Null
if ($CuentaServicio) {
  & $Nssm set $Servicio ObjectName $CuentaServicio $ClaveServicio | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "No se pudo asignar la cuenta $CuentaServicio al servicio (revisa usuario/contrasena)." }
  Ok "El servicio se ejecuta como $CuentaServicio."
}
& $Nssm start $Servicio | Out-Null

if ($Red) {
  $regla = "Ubicaciones Intec (TCP $Puerto)"
  if (-not (Get-NetFirewallRule -DisplayName $regla -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $regla -Direction Inbound -Protocol TCP -LocalPort $Puerto -Action Allow -Profile Domain,Private | Out-Null
  }
  Ok "Puerto $Puerto abierto en el firewall (red local)."
}

# ------------------------------------------------------------- comprobacion --
Paso "6/6 Comprobacion"
$okHealth = $false
for ($i = 0; $i -lt 10 -and -not $okHealth; $i++) {
  Start-Sleep -Seconds 2
  try { $r = Invoke-RestMethod "http://127.0.0.1:$Puerto/api/health" -TimeoutSec 5; $okHealth = $r.ok } catch { }
}
if (-not $okHealth) { throw "El servicio no responde. Mira $Srv\data\service.log" }
Ok "Servicio en marcha: http://127.0.0.1:$Puerto/api/health"

Write-Host ""
Write-Host "Instalacion terminada." -ForegroundColor Green
if ($Red) {
  Write-Host "Abre en la PDA/PC:  http://$($env:COMPUTERNAME):$Puerto   (o con la IP del servidor)"
} else {
  Write-Host "Falta publicarlo con HTTPS: anade a Caddyfile el bloque de INSTALAR.md y reinicia Caddy."
}
Write-Host "Alta de equipos:    cd `"$Srv`"; .\.venv\Scripts\python manage.py add-device `"PDA Almacen 1`""
