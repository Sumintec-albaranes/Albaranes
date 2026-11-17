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


def _num(nombre: str, defecto: float) -> float:
    try:
        return float(os.environ.get(nombre, "").replace(",", ".") or defecto)
    except ValueError:
        return defecto


# --- Etiquetas de articulo (Zebra ZD421, ZPL) ---
# Destino: IP de la impresora (puerto 9100), "tcp:host:puerto", nombre de una
# impresora instalada en Windows, o "archivo:C:\ruta\prueba.zpl". Vacio = sin impresora.
ETQ_IMPRESORA = os.environ.get("ETIQUETAS_IMPRESORA", "")
# Credenciales para la impresora compartida en otro PC (\\PC\ZEBRA), si la
# cuenta del servicio no tiene acceso. Ej.: PC-ALMACEN\usuario o .\usuario
ETQ_USUARIO = os.environ.get("ETIQUETAS_USUARIO", "")
ETQ_PASSWORD = os.environ.get("ETIQUETAS_PASSWORD", "")
ETQ_DPI = int(_num("ETIQUETAS_DPI", 203))                 # 203 o 300 (pegatina bajo la impresora)
ETQ_ANCHO_MM = _num("ETIQUETAS_ANCHO_MM", 33)
ETQ_ALTO_MM = _num("ETIQUETAS_ALTO_MM", 11)
ETQ_COLUMNAS = int(_num("ETIQUETAS_COLUMNAS", 3))
ETQ_SEPARACION_MM = _num("ETIQUETAS_SEPARACION_MM", 3)   # entre etiquetas
ETQ_MARGEN_MM = _num("ETIQUETAS_MARGEN_MM", 1.5)         # borde del rollo -> primera etiqueta
ETQ_ANCHO_ROLLO_MM = _num("ETIQUETAS_ANCHO_ROLLO_MM", 108)
ETQ_ANCHO_CABEZAL_MM = _num("ETIQUETAS_ANCHO_CABEZAL_MM", 104)  # ZD421: 104 mm imprimibles
ETQ_ZONA_LOGO_MM = _num("ETIQUETAS_ZONA_LOGO_MM", 4.5)   # logo "intec" preimpreso a la izquierda
ETQ_MARGEN_DCHO_MM = _num("ETIQUETAS_MARGEN_DCHO_MM", 0.5)
ETQ_LETRA_ANCHO_MM = _num("ETIQUETAS_LETRA_ANCHO_MM", 1.55)  # bajar si la descripcion se sale
ETQ_AJUSTE_X_MM = _num("ETIQUETAS_AJUSTE_X_MM", 0)       # calibracion fina (+ = a la derecha)
ETQ_AJUSTE_Y_MM = _num("ETIQUETAS_AJUSTE_Y_MM", 0)       # (+ = hacia abajo)
ETQ_INVERTIDA = os.environ.get("ETIQUETAS_INVERTIDA", "0").strip() in ("1", "si", "true")
ETQ_VELOCIDAD = int(_num("ETIQUETAS_VELOCIDAD", 3))      # pulgadas/s; baja = mas nitido
ETQ_OSCURIDAD = int(_num("ETIQUETAS_OSCURIDAD", 0))      # 0 = la de la impresora; 1..30

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
