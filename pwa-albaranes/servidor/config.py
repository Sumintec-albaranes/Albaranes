"""Configuracion del backend, leida de variables de entorno (.env en desarrollo)."""

import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

DB_PATH = Path(os.environ.get("ALBARANES_DB_PATH", str(BASE_DIR / "data" / "albaranes.db")))
STORAGE_DIR = Path(os.environ["ALBARANES_STORAGE_DIR"]) if os.environ.get("ALBARANES_STORAGE_DIR") else BASE_DIR / "data" / "storage"

DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "admin")
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "")

# Credenciales para autenticar la conexion SMB a ALBARANES_STORAGE_DIR, si la
# cuenta con la que corre el servicio no tiene ya acceso a esa carpeta de red
# (cuenta local en otro servidor). Dejar en blanco si no hace falta.
SHARE_USER = os.environ.get("ALBARANES_SHARE_USER", "")
SHARE_PASSWORD = os.environ.get("ALBARANES_SHARE_PASSWORD", "")

MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "12"))
MATCH_INTERVAL_SECONDS = int(os.environ.get("MATCH_INTERVAL_SECONDS", "120"))

SAGE_SQL_DRIVER = os.environ.get("SAGE_SQL_DRIVER", "{ODBC Driver 17 for SQL Server}")
SAGE_SQL_SERVER = os.environ.get("SAGE_SQL_SERVER", "")
SAGE_SQL_DATABASE = os.environ.get("SAGE_SQL_DATABASE", "Sage")
SAGE_SQL_READ_USER = os.environ.get("SAGE_SQL_READ_USER", "")
SAGE_SQL_READ_PASSWORD = os.environ.get("SAGE_SQL_READ_PASSWORD", "")
SAGE_SQL_WRITE_USER = os.environ.get("SAGE_SQL_WRITE_USER") or SAGE_SQL_READ_USER
SAGE_SQL_WRITE_PASSWORD = os.environ.get("SAGE_SQL_WRITE_PASSWORD") or SAGE_SQL_READ_PASSWORD

SAGE_CODIGO_EMPRESA = int(os.environ.get("SAGE_CODIGO_EMPRESA", "1"))

INTEGRATION_USER_NAME = os.environ.get("INTEGRATION_USER_NAME", "Albaranes-Movil")
INTEGRATION_MACHINE_NAME = os.environ.get("INTEGRATION_MACHINE_NAME", "ALBARANES-APP")

# Opcional: si se indica, este mismo backend tambien sirve la PWA (los
# ficheros estaticos index.html/app.js/...) bajo /app/. Util como respaldo en
# red local; en produccion la PWA normalmente se publica aparte (GitHub
# Pages/hosting), asi que se deja en blanco.
PWA_STATIC_DIR = Path(os.environ["PWA_STATIC_DIR"]) if os.environ.get("PWA_STATIC_DIR") else None

# --- Albaranes de venta escaneados en lote (ver ventas_escaneo.py) ---
# Carpeta donde el escaner deja los PDF. Si se deja en blanco, el proceso no
# se arranca. Dentro se crean VINCULADOS\<año>, REVISAR, PROCESADOS y ERRORES.
VENTAS_INBOX_DIR = Path(os.environ["VENTAS_INBOX_DIR"]) if os.environ.get("VENTAS_INBOX_DIR") else None
# 1 = vincula de verdad en Sage. 0 = solo lee, separa y deja todo en el panel
# como "simulado" sin escribir en Sage (para las primeras pruebas).
VENTAS_ACTIVO = os.environ.get("VENTAS_ACTIVO", "0") == "1"
VENTAS_INTERVAL_SECONDS = int(os.environ.get("VENTAS_INTERVAL_SECONDS", "60"))
# Un PDF no se toca hasta que lleva este tiempo sin cambiar (el escaner
# puede seguir escribiendolo).
VENTAS_ESPERA_SEGUNDOS = int(os.environ.get("VENTAS_ESPERA_SEGUNDOS", "60"))

# --- Aviso por email al terminar cada escaneo de albaranes de venta ---
# (ver avisos.py). En blanco ALERTA_EMAILS = desactivado.
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.office365.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM") or SMTP_USER
ALERTA_EMAILS = [e.strip() for e in os.environ.get("ALERTA_EMAILS", "").split(",") if e.strip()]
# Base para los enlaces del correo (sin barra final). Vacio = sin enlaces.
ALERTA_PANEL_URL = os.environ.get("ALERTA_PANEL_URL", "http://sumisrv2016:8000")

# --- Cierre mensual de stock (ver stock_mensual.py) ---
# Destinatarios del correo del dia STOCK_DIA_ENVIO. En blanco = desactivado.
STOCK_EMAILS = [e.strip() for e in os.environ.get("STOCK_EMAILS", "").split(",") if e.strip()]
STOCK_EMPRESAS = [int(e) for e in os.environ.get("STOCK_EMPRESAS", "1,2,3,4").split(",") if e.strip()]
STOCK_DIA_ENVIO = int(os.environ.get("STOCK_DIA_ENVIO", "5"))
STOCK_HORA_ENVIO = int(os.environ.get("STOCK_HORA_ENVIO", "7"))
# Carpeta donde dejar los Excel (se crea <año> dentro). En blanco = no se guardan.
STOCK_CARPETA_INFORMES = Path(os.environ["STOCK_CARPETA_INFORMES"]) if os.environ.get("STOCK_CARPETA_INFORMES") else None
# Sin compra ni venta desde esta fecha = candidato a obsoleto (como la seccion 999).
STOCK_FECHA_OBSOLETO = datetime.strptime(os.environ.get("STOCK_FECHA_OBSOLETO", "2023-01-01"), "%Y-%m-%d").date()
# Secciones que no se proponen como obsoletas (997 Deposito: stock en deposito).
STOCK_SECCIONES_SIN_CORTE = {s.strip() for s in os.environ.get("STOCK_SECCIONES_SIN_CORTE", "997").split(",") if s.strip()}

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
