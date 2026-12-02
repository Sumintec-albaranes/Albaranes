"""Albaranes de VENTA escaneados en lote.

Flujo: el escaner deja un PDF con muchos albaranes firmados en
VENTAS_INBOX_DIR. Cada VENTAS_INTERVAL_SECONDS este proceso:

  1. coge los PDF que llevan VENTAS_ESPERA_SEGUNDOS sin cambiar,
  2. lee el codigo de barras de cada hoja (ventas_lector.py) y junta las
     hojas del mismo albaran,
  3. busca cada albaran en Sage (CabeceraAlbaranCliente, clave exacta),
  4. guarda un PDF por albaran en VINCULADOS\\<año>\\2026CRE19228.pdf y lo
     vincula en Sage (INSERT en LcDOCPdf con 'ALC', mismo patron que la
     vinculacion a mano). Si el albaran ya tenia documentos (p. ej. T-Sign),
     se anade como un documento mas,
  5. lo que no se lee o no existe en Sage va a REVISAR y al panel (/ventas),
  6. mueve el PDF original a PROCESADOS.

Con VENTAS_ACTIVO=0 hace todo lo anterior salvo el INSERT en Sage: los
albaranes quedan como "simulado" en el panel, desde donde se pueden
vincular uno a uno para probar.
"""

import hashlib
import logging
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

import avisos
import config
import db
import sage_link
import sage_read
import storage
import ventas_lector

log = logging.getLogger("ventas")

_lock = threading.Lock()  # el hilo de fondo y el panel no procesan a la vez


# ------------------------------------------------------------- carpetas --
def carpeta(nombre: str) -> Path:
    return config.VENTAS_INBOX_DIR / nombre


def carpeta_vinculados(ejercicio: int) -> Path:
    return carpeta("VINCULADOS") / str(ejercicio)


def nombre_albaran(ejercicio: int, serie: str, numero: int) -> str:
    # mismo formato que usa T-Sign: 2026CRE19999.pdf
    return f"{ejercicio}{serie}{numero}"


def _destino_libre(directorio: Path, base: str) -> Path:
    directorio.mkdir(parents=True, exist_ok=True)
    destino = directorio / f"{base}.pdf"
    n = 2
    while destino.exists():
        destino = directorio / f"{base} ({n}).pdf"
        n += 1
    return destino


def pdfs_listos() -> list[Path]:
    """PDF de la bandeja de entrada que ya no se estan escribiendo."""
    if not config.VENTAS_INBOX_DIR or not config.VENTAS_INBOX_DIR.exists():
        return []
    ahora = time.time()
    listos = []
    for p in sorted(config.VENTAS_INBOX_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() == ".pdf":
            if ahora - p.stat().st_mtime >= config.VENTAS_ESPERA_SEGUNDOS:
                listos.append(p)
    return listos


# ------------------------------------------------------------- analisis --
@dataclass
class Plan:
    grupo: ventas_lector.Grupo
    albaran: dict | None  # fila de Sage, None si no existe o no se leyo
    docs_previos: int
    error: str | None

    @property
    def paginas_txt(self) -> str:
        return ", ".join(str(p + 1) for p in self.grupo.paginas)


def analizar(ruta: Path) -> list[Plan]:
    """Solo lectura: lee codigos y consulta Sage. No escribe nada."""
    lecturas = ventas_lector.leer_pdf(str(ruta))
    planes = []
    for grupo in ventas_lector.agrupar(lecturas):
        c = grupo.codigo
        if not c:
            planes.append(Plan(grupo, None, 0, "No se pudo leer el codigo de barras"))
            continue
        albaran = sage_read.find_albaran_venta(c.ejercicio, c.serie, c.numero)
        if not albaran:
            planes.append(Plan(grupo, None, 0,
                               f"El albaran {c.texto} no existe en Sage (¿borrado o renumerado?)"))
            continue
        previos = sage_read.documentos_vinculados(
            sage_link.CODIGO_DOCUMENTO["cliente"], c.ejercicio, c.serie, c.numero)
        planes.append(Plan(grupo, albaran, previos, None))
    return planes


# ------------------------------------------------------------ ejecucion --
def _escribir_pdf(reader: PdfReader, grupo: ventas_lector.Grupo, destino: Path):
    writer = PdfWriter()
    for i in grupo.paginas:
        writer.add_page(reader.pages[i])
        if i in grupo.giradas:
            writer.pages[-1].rotate(180)
    with open(destino, "wb") as f:
        writer.write(f)


def _miniatura(pdf_path: Path) -> str:
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        img = pdf[0].render(scale=0.6).to_pil().convert("RGB")
    finally:
        pdf.close()
    img.thumbnail((480, 680))
    thumb = storage.THUMB_DIR / f"v{uuid.uuid4().hex}.jpg"
    img.save(thumb, "JPEG", quality=70)
    return str(thumb)


def vincular_en_sage(doc_id: int) -> None:
    """Hace el INSERT real en LcDOCPdf para un documento ya guardado en
    VINCULADOS. Lo usan el proceso automatico y los botones del panel."""
    doc = db.get_venta_doc(doc_id)
    req = sage_link.LinkRequest(
        kind="cliente",
        codigo_tercero=doc["codigo_cliente"],
        ejercicio=doc["ejercicio"],
        serie=doc["serie"],
        numero=doc["numero"],
        file_path=doc["file_path"],
        file_name=Path(doc["file_path"]).name,
    )
    sage_link.insert_link(req, dry_run=False)
    db.update_venta_doc(doc_id, estado="linked", linked_at=db.now_iso(), error=None)
    log.info("Venta vinculada: doc #%s -> %s/%s/%s", doc_id, req.ejercicio, req.serie, req.numero)


def procesar_pdf(ruta: Path) -> int:
    """Procesa un lote completo. Devuelve el id del lote."""
    storage.ensure_share_connection()
    contenido = ruta.read_bytes()
    sha = hashlib.sha256(contenido).hexdigest()
    sello = datetime.now().strftime("%Y-%m-%d %H%M%S")

    previo = db.lote_ya_procesado(sha)
    if previo:
        destino = _destino_libre(carpeta("PROCESADOS"), f"{sello} DUPLICADO {ruta.stem}")
        shutil.move(str(ruta), destino)
        log.warning("%s ya se proceso como lote #%s; movido a %s sin repetir", ruta.name, previo["id"], destino)
        return previo["id"]

    lote_id = db.insert_lote(nombre=ruta.name, sha256=sha)
    try:
        planes = analizar(ruta)
        reader = PdfReader(str(ruta))
        db.update_lote(lote_id, paginas=len(reader.pages))

        for plan in planes:
            if plan.albaran:
                a = plan.albaran
                destino = _destino_libre(
                    carpeta_vinculados(a["EjercicioAlbaran"]),
                    nombre_albaran(a["EjercicioAlbaran"], a["SerieAlbaran"], a["NumeroAlbaran"]))
            else:
                destino = _destino_libre(carpeta("REVISAR"), f"{ruta.stem} pag {plan.paginas_txt}")
            _escribir_pdf(reader, plan.grupo, destino)

            c = plan.grupo.codigo
            doc_id = db.insert_venta_doc(
                lote_id=lote_id,
                paginas=plan.paginas_txt,
                file_path=str(destino),
                thumb_path=_miniatura(destino),
                codigo_leido=c.texto if c else None,
                ejercicio=plan.albaran["EjercicioAlbaran"] if plan.albaran else (c.ejercicio if c else None),
                serie=plan.albaran["SerieAlbaran"] if plan.albaran else (c.serie if c else None),
                numero=plan.albaran["NumeroAlbaran"] if plan.albaran else (c.numero if c else None),
                codigo_cliente=plan.albaran["CodigoCliente"] if plan.albaran else None,
                estado="needs_review" if plan.error else "simulado",
                error=plan.error,
                docs_previos=plan.docs_previos,
            )
            if plan.albaran and config.VENTAS_ACTIVO:
                try:
                    vincular_en_sage(doc_id)
                except Exception:
                    log.exception("Fallo el INSERT en Sage para doc #%s", doc_id)
                    db.update_venta_doc(doc_id, estado="needs_review",
                                        error="Error tecnico al vincular en Sage (ver logs); reintentar desde el panel")

        archivado = _destino_libre(carpeta("PROCESADOS"), f"{sello} {ruta.stem}")
        shutil.move(str(ruta), archivado)
        db.update_lote(lote_id, archivado_en=str(archivado))
        log.info("Lote #%s %s: %s albaranes", lote_id, ruta.name, len(planes))
    except Exception as exc:
        log.exception("Error procesando %s", ruta)
        db.update_lote(lote_id, error=str(exc)[:500])
        try:
            shutil.move(str(ruta), _destino_libre(carpeta("ERRORES"), f"{sello} {ruta.stem}"))
        except Exception:
            log.exception("Tampoco se pudo mover %s a ERRORES", ruta)
    avisos.avisar_fin_escaneo(lote_id)
    return lote_id


def asignar_manual(doc_id: int, ejercicio: int, serie: str, numero: int, *, vincular: bool) -> str | None:
    """Asignacion desde el panel de un documento que no se reconocio.
    Devuelve un mensaje de error o None si fue bien."""
    serie = serie.strip().upper()
    albaran = sage_read.find_albaran_venta(ejercicio, serie, numero)
    if not albaran:
        return f"No existe el albaran {ejercicio}/{serie}/{numero} en Sage"
    doc = db.get_venta_doc(doc_id)
    storage.ensure_share_connection()
    destino = _destino_libre(carpeta_vinculados(ejercicio), nombre_albaran(ejercicio, serie, numero))
    # Copiar y luego borrar: si alguien tiene abierto el PDF de REVISAR, el
    # borrado falla (WinError 32) pero la copia ya esta y se puede vincular.
    shutil.copy2(doc["file_path"], destino)
    try:
        Path(doc["file_path"]).unlink()
    except OSError:
        log.warning("No se pudo borrar %s (¿abierto?); queda la copia en %s", doc["file_path"], destino)
    db.update_venta_doc(
        doc_id, file_path=str(destino), ejercicio=ejercicio, serie=serie, numero=numero,
        codigo_cliente=albaran["CodigoCliente"], estado="simulado", error=None,
        docs_previos=sage_read.documentos_vinculados("ALC", ejercicio, serie, numero),
    )
    if vincular:
        vincular_en_sage(doc_id)
    return None


# -------------------------------------------------------------- bucle --
def run_once() -> int:
    with _lock:
        # El servicio entra al NAS con credenciales propias (ALBARANES_SHARE_USER):
        # hay que autenticar ANTES de mirar la carpeta o falla con WinError 1326.
        storage.ensure_share_connection()
        pdfs = pdfs_listos()
        for ruta in pdfs:
            procesar_pdf(ruta)
        return len(pdfs)


def start_background_loop():
    if not config.VENTAS_INBOX_DIR:
        log.info("VENTAS_INBOX_DIR vacio: proceso de albaranes de venta desactivado")
        return None

    def loop():
        while True:
            try:
                run_once()
            except Exception:
                log.exception("Error en el ciclo de albaranes de venta")
            time.sleep(config.VENTAS_INTERVAL_SECONDS)

    thread = threading.Thread(target=loop, daemon=True, name="ventas")
    thread.start()
    log.info("Vigilando %s cada %ss (vinculacion real: %s)",
             config.VENTAS_INBOX_DIR, config.VENTAS_INTERVAL_SECONDS, config.VENTAS_ACTIVO)
    return thread
