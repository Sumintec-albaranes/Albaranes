"""Backend Albaranes Intec.

- API para la PWA (recibe fotos + metadatos, cola propia en SQLite).
- Dashboard interno (HTTP Basic Auth) para revisar/corregir capturas.
- Job de fondo que intenta vincularlas en Sage 200 (ver matcher.py).
"""

import logging
from datetime import datetime
from functools import wraps

from flask import Flask, Response, jsonify, request, render_template, redirect, url_for, send_file, send_from_directory

import auth
import config
import db
import matcher
import sage_link
import sage_read
import stock_mensual
import storage
import ventas_escaneo

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_MB * 1024 * 1024

db.init_db()
matcher.start_background_loop()
ventas_escaneo.start_background_loop()
stock_mensual.start_background_loop()

if config.PWA_STATIC_DIR:
    @app.route("/app/")
    def pwa_index():
        return send_from_directory(config.PWA_STATIC_DIR, "index.html")

    @app.route("/app/<path:filename>")
    def pwa_static(filename):
        return send_from_directory(config.PWA_STATIC_DIR, filename)


# ------------------------------------------------------------- dashboard --
def require_basic_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_ok = (
            request.authorization
            and request.authorization.username == config.DASHBOARD_USER
            and request.authorization.password == config.DASHBOARD_PASSWORD
        )
        if not auth_ok:
            return Response(
                "Acceso restringido", 401,
                {"WWW-Authenticate": 'Basic realm="Albaranes"'},
            )
        return fn(*args, **kwargs)
    return wrapper


@app.route("/")
@require_basic_auth
def dashboard_index():
    status = request.args.get("status") or None
    items = db.list_albaranes(status)
    counts = {
        s: len(db.list_albaranes(s))
        for s in ("staged", "needs_review", "linked", "discarded")
    }
    return render_template("dashboard.html", items=items, counts=counts, status=status)


@app.route("/albaran/<int:albaran_id>")
@require_basic_auth
def albaran_detail(albaran_id):
    item = db.get_albaran(albaran_id)
    if not item:
        return "No encontrado", 404
    candidatos = []
    if item["status"] == "needs_review" and item["sage_codigo_tercero"]:
        kind = "proveedor" if item["type"] == "compra" else "cliente"
        candidatos = sage_read.candidatos_albaran(kind, item["sage_codigo_tercero"])
    return render_template("detalle.html", item=item, candidatos=candidatos)


@app.route("/albaran/<int:albaran_id>", methods=["POST"])
@require_basic_auth
def albaran_update(albaran_id):
    campos = {
        k: request.form[k].strip()
        for k in ("number", "supplier_text", "type", "notes")
        if k in request.form
    }
    if campos:
        # si se corrige el numero o el proveedor, hay que resolver otra vez
        campos["sage_codigo_tercero"] = None
        campos["match_error"] = None
        db.update_albaran(albaran_id, **campos)
    return redirect(url_for("albaran_detail", albaran_id=albaran_id))


@app.route("/albaran/<int:albaran_id>/reintentar", methods=["POST"])
@require_basic_auth
def albaran_reintentar(albaran_id):
    item = db.get_albaran(albaran_id)
    if item:
        db.update_albaran(albaran_id, status="staged")
        matcher.process_one(db.get_albaran(albaran_id))
    return redirect(url_for("albaran_detail", albaran_id=albaran_id))


@app.route("/albaran/<int:albaran_id>/vincular-manual", methods=["POST"])
@require_basic_auth
def albaran_vincular_manual(albaran_id):
    item = db.get_albaran(albaran_id)
    if not item:
        return "No encontrado", 404
    kind = "proveedor" if item["type"] == "compra" else "cliente"
    req = sage_link.LinkRequest(
        kind=kind,
        codigo_tercero=item["sage_codigo_tercero"],
        ejercicio=int(request.form["ejercicio"]),
        serie=request.form.get("serie", ""),
        numero=int(request.form["numero"]),
        file_path=item["file_path"],
        file_name=item["file_path"].split("\\")[-1],
    )
    sage_link.insert_link(req, dry_run=False)
    db.update_albaran(
        albaran_id, status="linked", sage_ejercicio=req.ejercicio,
        sage_serie=req.serie, sage_numero=req.numero, linked_at=db.now_iso(),
        match_error=None,
    )
    return redirect(url_for("albaran_detail", albaran_id=albaran_id))


@app.route("/albaran/<int:albaran_id>/descartar", methods=["POST"])
@require_basic_auth
def albaran_descartar(albaran_id):
    db.update_albaran(albaran_id, status="discarded")
    return redirect(url_for("dashboard_index"))


@app.route("/thumb/<int:albaran_id>")
@require_basic_auth
def albaran_thumb(albaran_id):
    item = db.get_albaran(albaran_id)
    if not item or not item["thumb_path"]:
        return "No encontrado", 404
    return send_file(item["thumb_path"])


# ------------------------------------------- ventas escaneadas en lote --
@app.route("/ventas")
@require_basic_auth
def ventas_index():
    estado = request.args.get("estado") or None
    return render_template(
        "ventas.html", items=db.list_venta_docs(estado), counts=db.count_venta_docs(),
        estado=estado, activo=config.VENTAS_ACTIVO, inbox=config.VENTAS_INBOX_DIR,
    )


@app.route("/ventas/<int:doc_id>")
@require_basic_auth
def venta_detalle(doc_id):
    item = db.get_venta_doc(doc_id)
    if not item:
        return "No encontrado", 404
    return render_template("venta_detalle.html", item=item, activo=config.VENTAS_ACTIVO,
                           error=request.args.get("error"))


@app.route("/ventas/<int:doc_id>/asignar", methods=["POST"])
@require_basic_auth
def venta_asignar(doc_id):
    try:
        ejercicio = int(request.form["ejercicio"])
        numero = int(request.form["numero"])
    except (KeyError, ValueError):
        return redirect(url_for("venta_detalle", doc_id=doc_id, error="Ejercicio y numero deben ser numeros"))
    error = ventas_escaneo.asignar_manual(
        doc_id, ejercicio, request.form.get("serie", ""), numero, vincular=config.VENTAS_ACTIVO)
    return redirect(url_for("venta_detalle", doc_id=doc_id, error=error) if error
                    else url_for("venta_detalle", doc_id=doc_id))


@app.route("/ventas/<int:doc_id>/vincular", methods=["POST"])
@require_basic_auth
def venta_vincular(doc_id):
    item = db.get_venta_doc(doc_id)
    if item and item["estado"] in ("simulado", "needs_review") and item["codigo_cliente"]:
        ventas_escaneo.vincular_en_sage(doc_id)
    return redirect(url_for("venta_detalle", doc_id=doc_id))


@app.route("/ventas/<int:doc_id>/descartar", methods=["POST"])
@require_basic_auth
def venta_descartar(doc_id):
    db.update_venta_doc(doc_id, estado="discarded")
    return redirect(url_for("ventas_index"))


@app.route("/ventas/<int:doc_id>/thumb")
@require_basic_auth
def venta_thumb(doc_id):
    item = db.get_venta_doc(doc_id)
    if not item or not item["thumb_path"]:
        return "No encontrado", 404
    return send_file(item["thumb_path"])


@app.route("/ventas/<int:doc_id>/pdf")
@require_basic_auth
def venta_pdf(doc_id):
    item = db.get_venta_doc(doc_id)
    if not item:
        return "No encontrado", 404
    storage.ensure_share_connection()
    return send_file(item["file_path"], mimetype="application/pdf")


# ------------------------------------------------------------------ API --
@app.route("/api/health")
def health():
    return jsonify(ok=True, service="albaranes-intec")


@app.route("/api/albaranes", methods=["POST"])
def api_recibir_albaran():
    device = auth.authenticate(request.headers.get("Authorization"))
    if not device:
        return jsonify(error="no_autorizado"), 401

    file = request.files.get("file")
    if not file:
        return jsonify(error="falta_fichero"), 400

    supplier_text = request.form.get("supplier", "").strip()
    number = request.form.get("number", "").strip()
    captured_at_raw = request.form.get("captured_at", "").strip()
    captured_at = db.now_iso()
    try:
        captured_dt = datetime.fromisoformat(captured_at_raw.replace("Z", "+00:00"))
        captured_at = captured_at_raw
    except ValueError:
        captured_dt = datetime.now()

    try:
        saved = storage.save_upload(
            file, supplier_text=supplier_text, number=number, captured_at=captured_dt
        )
    except storage.InvalidImage:
        return jsonify(error="imagen_invalida"), 400

    albaran_id = db.insert_albaran(
        file_path=saved["file_path"],
        thumb_path=saved["thumb_path"],
        number=number,
        supplier_text=supplier_text,
        type=request.form.get("type", "compra").strip(),
        notes=request.form.get("notes", "").strip(),
        operator=request.form.get("operator", "").strip(),
        captured_at=captured_at,
        device_id=device["id"],
    )
    return jsonify(ok=True, id=albaran_id), 201


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False)
