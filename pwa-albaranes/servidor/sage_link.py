"""Escritura en Sage: UN UNICO INSERT en LcDOCPdf, replicando exactamente el
patron que usa Sage 200 cuando alguien vincula un documento a mano desde
Centro de informacion > (albaran) > Documentos > Vincular.

Verificado contra datos reales el 2026-08-04: se localizaron ~10 filas
existentes con CodigoDocumentoLc='ALP' para un proveedor de compras real,
cruzadas contra CabeceraAlbaranProveedor, y una prueba manual hecha por el
usuario en la misma sesion (ver plan). LcDOCPdf no tiene claves foraneas
(comprobado en sys.foreign_keys) y DOCPosicionLc es IDENTITY, asi que no se
incluye en el INSERT.

Este modulo SOLO hace INSERT. Nunca UPDATE/DELETE sobre tablas de Sage.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

import config
import sage_read

_INSERT_SQL = """
INSERT INTO LcDOCPdf (
    DOCIdArchivoLc, DOCIdLc, DOCCodigoUsuarioLc, DOCNombreLc, DOCNumeroPaginasLc,
    DOCTituloLc, DOCTemaLc, DOCAutorLc, DOCFechaCreacionLc, DOCHoraCreacionLc,
    DOCNombreMaquinaLc, DOCNombreUsuarioLc, DOCTamanoFicheroLc, DOCSeguimientoLc,
    DOCImpresoLc, DOCEnviadoLc, DOCRetenidoLc, DOCIdCarpetaLc, DOCIdCarpetaSistemaLc,
    DOCContrasenaLc, DOCFavoritoLc, DOCPalabrasLc, DOCNombrePdfLc, DOCExternoLc,
    DOCPathExternoLc, CodigoEmpresa, CodigoCliente, CodigoProveedor, CodigoComisionista,
    CodigoArticulo, CodigoAlmacen, CodigoProyecto, CodigoDocumentoLc, EjercicioDocumentoLc,
    SerieDocumentoLc, NumeroDocumentoLc, DOCCodigoUltimoUsuarioLc, DOCIdListadoLc,
    DOCFechaInicioCaducidadLc, DOCTextoPdfLc, CodigoEmpleado, SiglaNacion, Dni,
    CodigoTransportista, CodigoClienteInterno, ContactoPosicionLc, ContactoPPosicionLc
) VALUES (
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?
)
"""

# Codigo de tipo de documento que usa Sage para los albaranes (visto en datos reales).
CODIGO_DOCUMENTO = {"proveedor": "ALP", "cliente": "ALC"}


@dataclass
class LinkRequest:
    kind: str  # 'proveedor' | 'cliente'
    codigo_tercero: str
    ejercicio: int
    serie: str
    numero: int
    file_path: str
    file_name: str


def _oa_datetime(dt: datetime) -> float:
    """Convierte a numero serial OLE Automation Date, igual que usa Sage
    (DOCHoraCreacionLc) internamente."""
    epoch = datetime(1899, 12, 30)
    delta = dt - epoch
    return delta.days + delta.seconds / 86400


def build_row(req: LinkRequest) -> tuple:
    """Construye la tupla de valores del INSERT. Funcion pura, sin tocar la
    base de datos: permite inspeccionar/loggear exactamente que se va a
    escribir antes de ejecutar nada (modo prueba / dry-run)."""
    now = datetime.now()
    doc_id_archivo = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    doc_id_carpeta = str(uuid.uuid4())

    codigo_cliente = req.codigo_tercero if req.kind == "cliente" else ""
    codigo_proveedor = req.codigo_tercero if req.kind == "proveedor" else ""

    return (
        doc_id_archivo, doc_id, 0, req.file_name, 0,
        req.file_name, "", "", now, _oa_datetime(now),
        config.INTEGRATION_MACHINE_NAME, config.INTEGRATION_USER_NAME, 0, 0,
        0, 0, 0, doc_id_carpeta, 0,
        "Vinculado", 0, "", req.file_name, -1,
        req.file_path, config.SAGE_CODIGO_EMPRESA, codigo_cliente, codigo_proveedor, 0,
        "", "", "", CODIGO_DOCUMENTO[req.kind], req.ejercicio,
        req.serie or "", req.numero, 0, "",
        now, "", 0, "ES", "",
        0, "", 0, 0,
    )


def insert_link(req: LinkRequest, *, dry_run: bool = True) -> dict:
    """Si dry_run=True (por defecto) NO toca la base de datos: solo devuelve
    lo que se insertaria. Con dry_run=False ejecuta el INSERT real."""
    values = build_row(req)
    result = {"dry_run": dry_run, "sql": _INSERT_SQL, "values": values}
    if dry_run:
        return result

    with sage_read.get_write_connection() as conn:
        cur = conn.cursor()
        # Con el driver ODBC antiguo ({SQL Server}) las fechas viajan como
        # texto 'aaaa-mm-dd' y un login en espanol (dmy) las lee como
        # aaaa-dd-mm: falla los dias 13-31 y, peor, cambia dia y mes en
        # silencio los dias 1-12. Fijar el formato evita ambas cosas.
        cur.execute("SET DATEFORMAT ymd")
        cur.execute(_INSERT_SQL, values)
        conn.commit()
    result["executed"] = True
    return result
