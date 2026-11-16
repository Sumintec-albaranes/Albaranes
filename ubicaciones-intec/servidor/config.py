"""Configuracion del programa de ubicaciones, leida de variables de entorno (.env)."""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = Path(os.environ.get("UBICACIONES_DB_PATH", str(BASE_DIR / "data" / "ubicaciones.db")))

# Carpeta con la web (PDA/movil/PC). La sirve este mismo backend en "/".
WEB_DIR = Path(os.environ.get("UBICACIONES_WEB_DIR", str(BASE_DIR.parent / "web")))

SAGE_SQL_DRIVER = os.environ.get("SAGE_SQL_DRIVER", "{ODBC Driver 17 for SQL Server}")
SAGE_SQL_SERVER = os.environ.get("SAGE_SQL_SERVER", "")
SAGE_SQL_DATABASE = os.environ.get("SAGE_SQL_DATABASE", "Sage")
SAGE_SQL_USER = os.environ.get("SAGE_SQL_USER", "")
SAGE_SQL_PASSWORD = os.environ.get("SAGE_SQL_PASSWORD", "")

SAGE_CODIGO_EMPRESA = int(os.environ.get("SAGE_CODIGO_EMPRESA", "1"))
SAGE_CODIGO_ALMACEN = os.environ.get("SAGE_CODIGO_ALMACEN", "01")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
