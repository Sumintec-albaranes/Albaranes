"""Job periodico: intenta resolver cada captura pendiente contra Sage y, si
lo consigue, hace la vinculacion real (INSERT en LcDOCPdf).

Se puede llamar a mano (`python matcher.py`) o dejar que app.py lo dispare en
un hilo de fondo cada MATCH_INTERVAL_SECONDS.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

import config
import db
import sage_link
import sage_read

log = logging.getLogger("matcher")

DIAS_ANTES_DE_REVISION_MANUAL = 5


def _kind_from_type(tipo: str) -> str:
    return "proveedor" if tipo == "compra" else "cliente"


def _resolve_tercero(albaran) -> tuple[str | None, str | None]:
    """Devuelve (codigo_tercero, error). Si ya estaba resuelto, lo reutiliza."""
    if albaran["sage_codigo_tercero"]:
        return albaran["sage_codigo_tercero"], None

    texto = (albaran["supplier_text"] or "").strip()
    if not texto:
        return None, "Falta proveedor/cliente"

    kind = _kind_from_type(albaran["type"])
    matches = sage_read.search_tercero(kind, texto)
    if len(matches) == 1:
        return matches[0]["codigo"], None
    if len(matches) == 0:
        return None, f"No se encontro '{texto}' en Sage"
    return None, f"'{texto}' es ambiguo ({len(matches)} coincidencias en Sage)"


def process_one(albaran) -> None:
    kind = _kind_from_type(albaran["type"])
    now = db.now_iso()

    codigo_tercero, error = _resolve_tercero(albaran)
    if error:
        _mark_attempt(albaran, error)
        return

    if not albaran["sage_codigo_tercero"]:
        db.update_albaran(albaran["id"], sage_codigo_tercero=codigo_tercero)

    encontrado = sage_read.find_albaran(kind, codigo_tercero, albaran["number"])
    if not encontrado:
        _mark_attempt(albaran, "Albaran no encontrado todavia en Sage")
        return

    req = sage_link.LinkRequest(
        kind=kind,
        codigo_tercero=codigo_tercero,
        ejercicio=encontrado["EjercicioAlbaran"],
        serie=encontrado["SerieAlbaran"],
        numero=encontrado["NumeroAlbaran"],
        file_path=albaran["file_path"],
        file_name=albaran["file_path"].split("\\")[-1],
    )
    sage_link.insert_link(req, dry_run=False)

    db.update_albaran(
        albaran["id"],
        status="linked",
        sage_ejercicio=encontrado["EjercicioAlbaran"],
        sage_serie=encontrado["SerieAlbaran"],
        sage_numero=encontrado["NumeroAlbaran"],
        linked_at=now,
        last_match_attempt=now,
        match_error=None,
    )
    log.info("Vinculado albaran local #%s -> Sage %s/%s/%s", albaran["id"],
              encontrado["EjercicioAlbaran"], encontrado["SerieAlbaran"], encontrado["NumeroAlbaran"])


def _mark_attempt(albaran, error: str) -> None:
    received = datetime.fromisoformat(albaran["received_at"])
    if received.tzinfo is None:
        received = received.replace(tzinfo=timezone.utc)
    edad = datetime.now(timezone.utc) - received
    status = "needs_review" if edad > timedelta(days=DIAS_ANTES_DE_REVISION_MANUAL) else "staged"
    db.update_albaran(
        albaran["id"],
        status=status,
        match_error=error,
        last_match_attempt=db.now_iso(),
    )


def run_once() -> int:
    pendientes = db.list_pending_match()
    for albaran in pendientes:
        try:
            process_one(albaran)
        except Exception:
            log.exception("Error procesando albaran local #%s", albaran["id"])
            _mark_attempt(albaran, "Error tecnico al intentar vincular (ver logs)")
    return len(pendientes)


def start_background_loop():
    def loop():
        while True:
            try:
                run_once()
            except Exception:
                log.exception("Error en el ciclo de matching")
            time.sleep(config.MATCH_INTERVAL_SECONDS)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    db.init_db()
    n = run_once()
    print(f"Procesados {n} registros pendientes.")
