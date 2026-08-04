"""
Albaranes Intec — endpoint receptor (EJEMPLO)
==============================================

Recibe la foto + metadatos que envía la PWA y:
  1. Guarda la imagen en una carpeta estructurada.
  2. Registra la captura en una tabla propia (staging), NO en Sage directamente.
  3. Deja el registro listo para el paso de matching/vinculación con Sage 200.

IMPORTANTE: este es un punto de partida. La vinculación real con el gestor
documental de Sage 200 debe hacerse una vez identificada, vía SSMS, la tabla
puente y la convención de rutas que usa tu instalación concreta. Aquí solo
dejamos el fichero + los datos en un "staging" seguro.

Requisitos:
    pip install flask
    (para la parte Sage, más adelante: pip install pyodbc)

Ejecutar (desarrollo):
    python endpoint.py

En producción usar gunicorn/waitress detrás de nginx con HTTPS.
"""

import os
import json
import datetime as dt
from pathlib import Path
from flask import Flask, request, jsonify

# ----------------------------------------------------------------------
# Configuración
# ----------------------------------------------------------------------
BASE_DIR = Path(os.environ.get("ALBARANES_DIR", "./albaranes_recibidos"))
STAGING_LOG = BASE_DIR / "_staging.jsonl"          # registro simple append-only
DEVICE_TOKEN = os.environ.get("ALBARANES_TOKEN", "cambia-esta-clave")

BASE_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024  # 12 MB por foto


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def _safe(name: str) -> str:
    """Sanea un texto para usarlo en nombre de fichero/carpeta."""
    keep = "-_.() "
    cleaned = "".join(c if c.isalnum() or c in keep else "_" for c in (name or ""))
    return cleaned.strip().replace(" ", "_")[:80] or "SIN_DATO"


def _auth_ok(req) -> bool:
    auth = req.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return False
    return auth.split(" ", 1)[1] == DEVICE_TOKEN


# ----------------------------------------------------------------------
# Endpoint principal
# ----------------------------------------------------------------------
@app.route("/api/albaranes", methods=["POST"])
def recibir_albaran():
    if not _auth_ok(request):
        return jsonify(error="no_autorizado"), 401

    file = request.files.get("file")
    if not file:
        return jsonify(error="falta_fichero"), 400

    # Metadatos enviados por la PWA
    meta = {
        "number":      request.form.get("number", "").strip(),
        "supplier":    request.form.get("supplier", "").strip(),
        "type":        request.form.get("type", "compra").strip(),
        "doc":         request.form.get("doc", "").strip(),
        "notes":       request.form.get("notes", "").strip(),
        "operator":    request.form.get("operator", "").strip(),
        "captured_at": request.form.get("captured_at", "").strip(),
    }

    now = dt.datetime.now()

    # Carpeta estructurada: /AAAA/MM/tipo/
    subdir = BASE_DIR / f"{now:%Y}" / f"{now:%m}" / _safe(meta["type"])
    subdir.mkdir(parents=True, exist_ok=True)

    # Nombre de fichero normalizado y trazable
    stamp = now.strftime("%Y%m%d_%H%M%S")
    fname = f"{stamp}_{_safe(meta['supplier'])}_{_safe(meta['number'])}.jpg"
    fpath = subdir / fname
    file.save(fpath)

    # Registro en staging (para el proceso posterior de matching con Sage)
    record = {
        "received_at": now.isoformat(timespec="seconds"),
        "file": str(fpath.relative_to(BASE_DIR)),
        "status": "staged",          # staged -> matched -> linked
        **meta,
    }
    with open(STAGING_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    return jsonify(ok=True, file=record["file"]), 201


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify(ok=True, service="albaranes-intec")


# ----------------------------------------------------------------------
# ESQUELETO del paso siguiente: matching + vinculación en Sage 200
# ----------------------------------------------------------------------
def procesar_staging_pendientes():
    """
    Proceso batch (cron / Task Scheduler) que recorre los registros 'staged'
    y trata de vincularlos al documento de compra/venta en Sage 200.

    Pasos previstos (a implementar sobre tu instalación real):
      1. Conectar a SQL Server con pyodbc.
      2. Buscar el documento candidato en las tablas de compras/ventas
         cruzando por proveedor + fecha aproximada + número de albarán.
      3. Si hay coincidencia única -> escribir el enlace del fichero en la
         tabla puente del gestor documental de Sage (identificada por SSMS)
         y/o copiar el fichero a la ruta que Sage espera.
      4. Marcar el registro como 'linked'. Si es ambiguo -> 'review'.

    Deliberadamente sin implementar: la estructura exacta del gestor
    documental varía por versión/instalación de Sage 200. Primero hay que
    subir un adjunto manualmente desde la interfaz y observar en SSMS qué
    tabla y qué ruta se rellenan, y replicar esa escritura aquí.
    """
    raise NotImplementedError(
        "Definir tras la exploración SSMS del gestor documental de Sage 200"
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
