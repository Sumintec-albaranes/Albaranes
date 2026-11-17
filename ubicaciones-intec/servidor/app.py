"""Ubicaciones Intec — backend.

Sirve la web (PDA / movil / PC) en "/" y la API en "/api/...".
Toda la API exige el token del dispositivo (Authorization: Bearer ...).
"""

import logging
from functools import wraps

import pyodbc
from flask import Flask, g, jsonify, request, send_from_directory

import auth
import config
import db
import etiquetas
import sage

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("ubicaciones")

app = Flask(__name__, static_folder=None)
db.init_db()


# ------------------------------------------------------------------- web --
@app.get("/")
def web_index():
    return send_from_directory(config.WEB_DIR, "index.html")


@app.get("/<path:filename>")
def web_static(filename):
    resp = send_from_directory(config.WEB_DIR, filename)
    if filename == "sw.js":
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# ------------------------------------------------------------------- api --
def require_device(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        device = auth.authenticate(request.headers.get("Authorization"))
        if not device:
            return jsonify(error="no_autorizado", mensaje="Clave de acceso no válida."), 401
        g.device = device
        return fn(*args, **kwargs)
    return wrapper


@app.errorhandler(pyodbc.Error)
def sage_caido(err):
    log.exception("Error hablando con Sage")
    return jsonify(error="sage_no_disponible", mensaje="No se pudo conectar con Sage. Inténtalo de nuevo."), 502


@app.errorhandler(sage.ErrorUbicacion)
def error_negocio(err: sage.ErrorUbicacion):
    status = 409 if err.codigo in ("conflicto", "ubicacion_no_existe") else 422
    if err.codigo == "articulo_no_existe":
        status = 404
    return jsonify(error=err.codigo, mensaje=err.mensaje, **err.extra), status


@app.get("/api/health")
def health():
    return jsonify(ok=True, service="ubicaciones-intec")


@app.get("/api/yo")
@require_device
def yo():
    return jsonify(ok=True, dispositivo=g.device["name"], impresora=bool(config.ETQ_IMPRESORA))


@app.get("/api/articulos")
@require_device
def api_buscar_articulos():
    return jsonify(articulos=sage.buscar_articulos(request.args.get("q", "")))


@app.get("/api/articulo")
@require_device
def api_articulo():
    codigo = request.args.get("codigo", "").strip()
    art = sage.detalle_articulo(codigo) if codigo else None
    if not art:
        return jsonify(error="articulo_no_existe", mensaje="El artículo no existe en Sage."), 404
    art["historial"] = db.list_historial(codigo_articulo=codigo, limit=10)
    return jsonify(articulo=art)


@app.post("/api/articulo/ubicacion")
@require_device
def api_asignar():
    data = request.get_json(silent=True) or {}
    codigo = str(data.get("codigo", "")).strip()
    try:
        hueco = int(data.get("hueco", 1))
    except (TypeError, ValueError):
        hueco = 0
    res = sage.asignar(
        codigo=codigo,
        slot=hueco,
        nueva=str(data.get("ubicacion", "")),
        anterior=str(data.get("anterior", "")),
        crear=bool(data.get("crear")),
    )
    if res["cambiado"]:
        db.insert_historial(
            device_id=g.device["id"],
            dispositivo=g.device["name"],
            operario=str(data.get("operario", "")).strip()[:60],
            codigo_articulo=codigo,
            descripcion=res["descripcion"],
            hueco=hueco,
            anterior=res["anterior"],
            nueva=res["nueva"],
            ubicacion_creada=1 if res["creada"] else 0,
        )
        log.info("Articulo %s hueco %s: '%s' -> '%s'%s (%s)", codigo, hueco, res["anterior"], res["nueva"],
                 " [ubicacion creada]" if res["creada"] else "", g.device["name"])
    return jsonify(ok=True, **res, articulo=sage.detalle_articulo(codigo))


@app.get("/api/ubicacion")
@require_device
def api_ubicacion():
    codigo = request.args.get("codigo", "")
    if not sage.limpiar_codigo_ubicacion(codigo):
        return jsonify(error="formato", mensaje="Indica una ubicación."), 422
    info = sage.info_ubicacion(codigo)
    info["historial"] = db.list_historial(ubicacion=info["ubicacion"], limit=20)
    return jsonify(info)


# -------------------------------------------------------------- etiquetas --
@app.errorhandler(etiquetas.ErrorEtiqueta)
def error_etiqueta(err: etiquetas.ErrorEtiqueta):
    return jsonify(error=err.codigo, mensaje=err.mensaje), err.status


def _trabajo_etiquetas():
    data = request.get_json(silent=True) or {}
    items = []
    for it in (data.get("items") or [])[:etiquetas.MAX_ARTICULOS]:
        codigo = str((it or {}).get("codigo", "")).strip()
        try:
            cantidad = int((it or {}).get("cantidad", 0))
        except (TypeError, ValueError):
            cantidad = 0
        if codigo and cantidad > 0:
            items.append({"codigo": codigo, "cantidad": min(cantidad, etiquetas.MAX_ETIQUETAS)})
    if not items:
        raise etiquetas.ErrorEtiqueta("vacio", "Añade algún artículo con cantidad.")
    arts = sage.articulos_por_codigo([i["codigo"] for i in items])
    return data, items, etiquetas.preparar_trabajo(items, arts, str(data.get("simbologia", "auto")))


@app.post("/api/etiquetas/preparar")
@require_device
def api_etiquetas_preparar():
    _, _, trabajo = _trabajo_etiquetas()
    return jsonify(trabajo)


@app.post("/api/etiquetas/imprimir")
@require_device
def api_etiquetas_imprimir():
    data, items, trabajo = _trabajo_etiquetas()
    if trabajo["no_encontrados"]:
        raise etiquetas.ErrorEtiqueta("articulo_no_existe",
                                      "No existen en Sage: " + ", ".join(trabajo["no_encontrados"]))
    destino = etiquetas.enviar(trabajo["zpl"])
    db.insert_impresion(
        device_id=g.device["id"],
        dispositivo=g.device["name"],
        operario=str(data.get("operario", "")).strip()[:60],
        articulos=len(trabajo["etiquetas"]),
        etiquetas=trabajo["total"],
        detalle=", ".join(f"{i['codigo']} x{i['cantidad']}" for i in items)[:2000],
    )
    log.info("Etiquetas: %s etiquetas de %s articulos -> %s (%s)", trabajo["total"], len(trabajo["etiquetas"]),
             destino, g.device["name"])
    return jsonify(ok=True, total=trabajo["total"], filas=trabajo["filas"])


@app.get("/api/historial")
@require_device
def api_historial():
    return jsonify(historial=db.list_historial(
        codigo_articulo=request.args.get("articulo") or None,
        limit=request.args.get("limit", 200),
    ))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True, use_reloader=False)
