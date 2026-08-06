"""Configuracion del backend, leida de variables de entorno (.env en desarrollo)."""

import os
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

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
