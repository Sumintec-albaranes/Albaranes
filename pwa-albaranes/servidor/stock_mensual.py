"""Cierre mensual de stock por empresa, calculado directamente desde Sage 200.

Sustituye al proceso manual de cada mes (sacar el informe _TS_BalanceStock y
cruzarlo con el maestro de GID para rellenar las fechas antiguas):

  - Stock a ultimo dia del mes = suma de AcumuladoStock de los periodos 0
    (apertura) a M del ejercicio. Se puede recalcular cualquier mes pasado, asi
    que da igual el dia en que se lance.
  - Fecha ultima compra = ultimo movimiento de entrada por albaran de
    proveedor (OrigenMovimiento 'B'); fecha ultima venta = ultima salida por
    albaran de cliente ('A'). Es lo mismo que saca el informe (comprobado con
    el listado de octubre de 2026: 97 % de coincidencia en Intec, 100 % en Tools).
  - Si Sage no tiene fecha (articulos sin movimiento desde la migracion de
    octubre de 2025) se toma la de GID, importada una sola vez desde los
    ficheros de CRUCE FECHAS (ver importar_gid). Se usa siempre la mas
    reciente de las dos.
  - Valor = unidades a cierre x PrecioMedio de AcumuladoStock del periodo M
    (precio medio a ultimo dia de mes). No vale sumar ImporteSaldo de los
    periodos: cada uno va valorado a su propio precio medio (ej. Jender
    0210000200 a 30/11/2026: 1 ud, suma = 9,45 EUR, real = 6,2125 EUR).
    El informe de Sage usa el precio medio del dia en que se saca: coincide si
    no ha habido entradas despues del cierre.

A diferencia del informe, aqui salen tambien los articulos en NEGATIVO (el
informe los filtra).

Envio automatico: start_background_loop() comprueba cada hora si ya toca
(dia STOCK_DIA_ENVIO del mes, desde STOCK_HORA_ENVIO) y, si el cierre del mes
anterior no se ha enviado aun, lo genera, guarda los Excel en
STOCK_CARPETA_INFORMES (si esta configurada) y manda el correo a STOCK_EMAILS.
"""

import calendar
import io
import logging
import smtplib
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from email.message import EmailMessage
from html import escape
from pathlib import Path

import config
import db
import sage_read

log = logging.getLogger("stock_mensual")

MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO",
         "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]

# Secciones que cuentan como "obsoleto" ademas de la marca ObsoletoLc de la ficha.
# Intec: 999 Obsoletos (<01/01/2023), 2 Descatalogados. Jender: 2 DESCATALOGADO/NULO.
SECCIONES_OBSOLETAS = {"999", "2"}

_SQL_CIERRE = """
SET NOCOUNT ON;
DECLARE @emp smallint = ?, @eje smallint = ?, @per smallint = ?, @ini date = ?, @fin date = ?;

WITH ac AS (
    SELECT CodigoArticulo, CodigoAlmacen, Periodo, UnidadSaldo, PrecioMedio,
           ROW_NUMBER() OVER (PARTITION BY CodigoArticulo, CodigoAlmacen,
                                           CASE WHEN Periodo <= @per THEN 0 ELSE 1 END
                              ORDER BY Periodo DESC) AS rn
    FROM AcumuladoStock
    WHERE CodigoEmpresa = @emp AND Ejercicio = @eje
),
alm AS (
    -- Precio medio a cierre: el del ultimo periodo <= M con movimientos. Pero si
    -- despues de M no ha habido movimientos (no hay filas de periodos M+1..98),
    -- vale el actual (periodo 99), que Sage si recalcula cuando se graban
    -- albaranes con fecha atrasada; el de M puede quedarse desfasado
    -- (Tools 1021005: compra del 28/09 grabada el 17/11, octubre se quedo a 769
    -- y el real es 698,19).
    SELECT CodigoArticulo, CodigoAlmacen,
           SUM(CASE WHEN Periodo <= @per THEN UnidadSaldo ELSE 0 END) AS unidades,
           CASE WHEN MAX(CASE WHEN Periodo > @per AND Periodo < 99 THEN 1 ELSE 0 END) = 0
                     AND MAX(CASE WHEN Periodo = 99 THEN 1 ELSE 0 END) = 1
                THEN MAX(CASE WHEN Periodo = 99 THEN PrecioMedio END)
                ELSE MAX(CASE WHEN Periodo <= @per AND rn = 1 THEN PrecioMedio END) END AS precio_medio
    FROM ac
    GROUP BY CodigoArticulo, CodigoAlmacen
    HAVING MAX(CASE WHEN Periodo <= @per THEN 1 ELSE 0 END) = 1
),
st AS (
    -- Valor = unidades a cierre x precio medio a cierre. NO se suma ImporteSaldo
    -- de los periodos: cada periodo lo valora a su propio precio medio.
    SELECT CodigoArticulo, SUM(unidades) AS unidades,
           SUM(unidades * ISNULL(precio_medio, 0)) AS importe
    FROM alm
    GROUP BY CodigoArticulo
    HAVING SUM(unidades) <> 0
),
mv AS (
    SELECT CodigoArticulo,
           MAX(CASE WHEN TipoMovimiento = 1 AND OrigenMovimiento = 'B' THEN Fecha END) AS ult_compra,
           MAX(CASE WHEN TipoMovimiento = 2 AND OrigenMovimiento = 'A' THEN Fecha END) AS ult_venta,
           SUM(CASE WHEN TipoMovimiento = 1 AND OrigenMovimiento = 'B' AND Fecha >= @ini
                    THEN Unidades ELSE 0 END) AS uds_compradas_mes,
           SUM(CASE WHEN TipoMovimiento = 1 AND OrigenMovimiento = 'B' AND Fecha >= @ini
                    THEN Importe ELSE 0 END) AS importe_comprado_mes,
           SUM(CASE WHEN TipoMovimiento = 2 AND OrigenMovimiento = 'A' AND Fecha >= @ini
                    THEN Unidades ELSE 0 END) AS uds_vendidas_mes
    FROM MovimientoStock
    WHERE CodigoEmpresa = @emp AND Fecha < @fin AND OrigenMovimiento IN ('A', 'B')
    GROUP BY CodigoArticulo
)
SELECT st.CodigoArticulo                       AS codigo,
       a.DescripcionArticulo                   AS descripcion,
       ISNULL(a.CodigoFamilia, '')             AS familia,
       ISNULL(ff.Descripcion, '')              AS familia_nombre,
       ISNULL(a.CodigoSubfamilia, '')          AS subfamilia,
       ISNULL(fs.Descripcion, '')              AS subfamilia_nombre,
       ISNULL(a.CodigoSeccion, '')             AS seccion,
       -- Tools Place usa la seccion 1 sin tenerla dada de alta en Secciones
       CASE WHEN a.CodigoArticulo IS NULL THEN 'Sin ficha de articulo'
            WHEN se.Seccion IS NOT NULL THEN se.Seccion
            WHEN a.CodigoSeccion = '1' THEN 'General'
            WHEN ISNULL(a.CodigoSeccion, '') = '' THEN 'Sin seccion'
            ELSE 'Seccion ' + a.CodigoSeccion END AS seccion_nombre,
       CAST(CASE WHEN a.ObsoletoLc <> 0 THEN 1 ELSE 0 END AS bit) AS marca_obsoleto,
       st.unidades, st.importe,
       mv.ult_compra, mv.ult_venta,
       ISNULL(mv.uds_compradas_mes, 0)         AS uds_compradas_mes,
       ISNULL(mv.importe_comprado_mes, 0)      AS importe_comprado_mes,
       ISNULL(mv.uds_vendidas_mes, 0)          AS uds_vendidas_mes
FROM st
LEFT JOIN Articulos a  ON a.CodigoEmpresa = @emp AND a.CodigoArticulo = st.CodigoArticulo
LEFT JOIN Familias ff  ON ff.CodigoEmpresa = @emp AND ff.CodigoFamilia = a.CodigoFamilia
                      AND ff.CodigoSubfamilia = '**********'
LEFT JOIN Familias fs  ON fs.CodigoEmpresa = @emp AND fs.CodigoFamilia = a.CodigoFamilia
                      AND fs.CodigoSubfamilia = a.CodigoSubfamilia
LEFT JOIN Secciones se ON se.CodigoEmpresa = @emp AND se.CodigoSeccion = a.CodigoSeccion
LEFT JOIN mv ON mv.CodigoArticulo = st.CodigoArticulo
ORDER BY st.CodigoArticulo
"""


@dataclass
class Cierre:
    empresa: int
    empresa_nombre: str
    anio: int
    mes: int
    filas: list[dict]
    # filas de alerta, por tipo (ver ALERTAS)
    alertas: dict[str, list[dict]] = field(default_factory=dict)

    @property
    def etiqueta(self) -> str:
        return f"{MESES[self.mes - 1].capitalize()} {self.anio}"

    @property
    def fecha_cierre(self) -> date:
        return date(self.anio, self.mes, calendar.monthrange(self.anio, self.mes)[1])

    def positivas(self) -> list[dict]:
        return [f for f in self.filas if f["unidades"] > 0]

    def por_seccion(self) -> dict[str, dict]:
        """{nombre seccion: {refs, unidades, importe}} solo con stock positivo
        (igual que el informe de Sage), ordenado por codigo de seccion."""
        res: dict[str, dict] = {}
        for f in sorted(self.positivas(), key=lambda f: _orden_seccion(f["seccion"])):
            s = res.setdefault(f["seccion_nombre"], {"refs": 0, "unidades": 0.0, "importe": 0.0})
            s["refs"] += 1
            s["unidades"] += f["unidades"]
            s["importe"] += f["importe"]
        return res

    def total(self) -> dict:
        p = self.positivas()
        return {"refs": len(p), "unidades": sum(f["unidades"] for f in p),
                "importe": sum(f["importe"] for f in p)}


def _orden_seccion(cod: str):
    return (0, int(cod)) if cod.isdigit() else (1, cod)


# ---------------------------------------------------------------- fechas GID --
def _norm(codigo) -> str:
    """Codigo sin ceros a la izquierda (en Excel se pierden)."""
    if isinstance(codigo, float):
        codigo = int(codigo)
    return str(codigo).strip().lstrip("0")


def _fecha_texto(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if not v:
        return None
    try:
        return datetime.strptime(str(v).strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def importar_gid(ruta_intec: str | None, ruta_jender: str | None) -> dict:
    """Carga en la base local las fechas de ultima compra/venta de GID desde
    los ficheros de CRUCE FECHAS (stock de GID a septiembre de 2025). Solo
    hace falta una vez: GID ya no cambia. Reemplaza lo importado antes para
    cada empresa que se pase.

    Intec: cada fila de GID se enlaza con Sage por el codigo alternativo 2
    (proveedor.articulo de GID, que Sage guarda en CodigoAlternativo2), que es
    exacto. Si no, por la columna CodigoArticulo del Excel, pero solo cuando
    no es ambiguo: en Intec hay mas de 600 codigos que solo se distinguen por
    los ceros a la izquierda, que Excel pierde.
    Jender: la columna "ID SAGE" ya viene como texto con los ceros."""
    import openpyxl

    resumen = {}
    with sage_read.get_read_connection() as conn:
        cur = conn.cursor()

        def articulos(emp):
            cur.execute("SELECT CodigoArticulo, ISNULL(CodigoAlternativo2, '') FROM Articulos "
                        "WHERE CodigoEmpresa = ?", emp)
            return cur.fetchall()

        if ruta_intec:
            filas = articulos(1)
            por_alt: dict[str, set] = {}
            por_norm: dict[str, set] = {}
            for cod, alt in filas:
                if alt.strip():
                    por_alt.setdefault(alt.strip(), set()).add(cod)
                por_norm.setdefault(_norm(cod), set()).add(cod)
            fechas: dict[str, list] = {}
            sin_enlace = ambiguos = 0
            wb = openpyxl.load_workbook(ruta_intec, read_only=True, data_only=True)
            ws = wb.worksheets[0]
            cab = None
            for fila in ws.iter_rows(values_only=True):
                if cab is None:
                    cab = {str(v).strip(): i for i, v in enumerate(fila) if v}
                    faltan = {"Cod.Alternativo2", "CodigoArticulo", "_TS_FechaUltVenta",
                              "_TS_FechaUltCompra"} - set(cab)
                    if faltan:
                        raise ValueError(f"{ruta_intec}: faltan columnas {sorted(faltan)}")
                    continue
                alt = str(fila[cab["Cod.Alternativo2"]] or "").strip()
                cand = por_alt.get(alt)
                if not cand:
                    g = fila[cab["CodigoArticulo"]]
                    cand = por_norm.get(_norm(g)) if g not in (None, "", "#N/A") else None
                if not cand:
                    sin_enlace += 1
                    continue
                if len(cand) > 1:
                    ambiguos += 1
                    continue
                _fusionar(fechas, next(iter(cand)), _fecha_texto(fila[cab["_TS_FechaUltCompra"]]),
                          _fecha_texto(fila[cab["_TS_FechaUltVenta"]]))
            wb.close()
            if len(fechas) < 20000:
                raise ValueError(f"Referencia de Intec sospechosa: solo {len(fechas)} articulos enlazados")
            db.reemplazar_gid_fechas(1, fechas)
            resumen[1] = {"articulos": len(fechas), "sin_enlace": sin_enlace, "ambiguos": ambiguos}

        if ruta_jender:
            sage = {cod for cod, _ in articulos(2)}
            fechas = {}
            sin_enlace = 0
            wb = openpyxl.load_workbook(ruta_jender, read_only=True, data_only=True)
            ws = wb.worksheets[0]
            cab = None
            for fila in ws.iter_rows(values_only=True):
                if cab is None:
                    if fila and "ID SAGE" in [str(v).strip() for v in fila if v]:
                        cab = {str(v).strip(): i for i, v in enumerate(fila) if v}
                    continue
                cod = str(fila[cab["ID SAGE"]] or "").strip()
                if not cod:
                    continue
                if cod not in sage:
                    sin_enlace += 1
                    continue
                _fusionar(fechas, cod, _fecha_texto(fila[cab["Fecha Ult.Ent."]]),
                          _fecha_texto(fila[cab["Fecha Ult.Vta"]]))
            wb.close()
            if cab is None:
                raise ValueError(f"{ruta_jender}: no encuentro la cabecera 'ID SAGE'")
            db.reemplazar_gid_fechas(2, fechas)
            resumen[2] = {"articulos": len(fechas), "sin_enlace": sin_enlace, "ambiguos": 0}
    return resumen


def _fusionar(mapa, codigo, compra, venta):
    actual = mapa.setdefault(codigo, [None, None])
    if compra and (not actual[0] or compra > actual[0]):
        actual[0] = compra
    if venta and (not actual[1] or venta > actual[1]):
        actual[1] = venta


# ------------------------------------------------------------------- cierre --
def calcular(empresa: int, anio: int, mes: int) -> Cierre:
    ini = date(anio, mes, 1)
    fin = date(anio + (mes == 12), mes % 12 + 1, 1)
    with sage_read.get_read_connection() as conn:
        cur = conn.cursor()
        # fechas como texto AAAAMMDD: el driver {SQL Server} no admite parametros date
        cur.execute(_SQL_CIERRE, empresa, anio, mes, ini.strftime("%Y%m%d"), fin.strftime("%Y%m%d"))
        cols = [c[0] for c in cur.description]
        filas = [dict(zip(cols, r)) for r in cur.fetchall()]
        cur.execute("SELECT Empresa FROM Empresas WHERE CodigoEmpresa = ?", empresa)
        r = cur.fetchone()
        nombre = r[0].strip() if r else f"Empresa {empresa}"

    gid = db.gid_fechas(empresa)
    for f in filas:
        f["unidades"] = float(f["unidades"])
        f["importe"] = float(f["importe"])
        for k in ("uds_compradas_mes", "importe_comprado_mes", "uds_vendidas_mes"):
            f[k] = float(f[k])
        f["precio_medio"] = f["importe"] / f["unidades"] if f["unidades"] else 0.0
        f["descripcion"] = (f["descripcion"] or "").strip() or "(articulo no encontrado en Sage)"
        sc, sv = _d(f.pop("ult_compra")), _d(f.pop("ult_venta"))
        gc, gv = gid.get(f["codigo"], (None, None))
        f["ult_compra"], f["origen_compra"] = _mas_reciente(sc, gc)
        f["ult_venta"], f["origen_venta"] = _mas_reciente(sv, gv)
        f["obsoleto"] = bool(f["marca_obsoleto"]) or f["seccion"] in SECCIONES_OBSOLETAS
    c = Cierre(empresa, nombre, anio, mes, filas)
    c.alertas = _alertas(c)
    return c


def _d(v):
    return v.date() if isinstance(v, datetime) else v


def _mas_reciente(sage_f, gid_f):
    if sage_f and (not gid_f or sage_f >= gid_f):
        return sage_f, "Sage"
    if gid_f:
        return gid_f, "GID"
    return None, ""


def _ultimo_mov(f):
    fechas = [x for x in (f["ult_compra"], f["ult_venta"]) if x]
    return max(fechas) if fechas else None


# Tipos de alerta: clave -> (titulo, explicacion). El orden es el del correo.
ALERTAS = {
    "negativos": ("Stock negativo",
                  "Articulos con unidades negativas a cierre. El informe de Sage no los muestra."),
    "obsoletos_entrando": ("Obsoletos que siguen entrando",
                           "Articulos obsoletos/descatalogados (seccion o marca de la ficha) "
                           "con entradas de proveedor en el mes."),
    "obsoletos_vendiendo": ("Obsoletos que se venden",
                            "Articulos obsoletos/descatalogados con ventas en el mes: "
                            "quiza haya que devolverlos a General."),
    "candidatos_obsoleto": ("Candidatos a obsoleto",
                            "Articulos con stock fuera de las secciones de obsoletos cuya ultima "
                            "compra o venta (Sage o GID) es anterior a la fecha de corte, o que "
                            "no tienen ninguna."),
    "sin_valorar": ("Stock sin valorar",
                    "Unidades positivas con valor cero o negativo."),
}


def _alertas(c: Cierre) -> dict[str, list[dict]]:
    corte = config.STOCK_FECHA_OBSOLETO
    a = {k: [] for k in ALERTAS}
    for f in c.filas:
        if f["unidades"] < 0:
            a["negativos"].append(f)
            continue
        if f["obsoleto"] and f["uds_compradas_mes"] > 0:
            a["obsoletos_entrando"].append(f)
        if f["obsoleto"] and f["uds_vendidas_mes"] > 0:
            a["obsoletos_vendiendo"].append(f)
        if not f["obsoleto"] and f["seccion"] not in config.STOCK_SECCIONES_SIN_CORTE:
            ult = _ultimo_mov(f)
            if ult is None or ult < corte:
                a["candidatos_obsoleto"].append(f)
        if f["importe"] <= 0.005:
            a["sin_valorar"].append(f)
    a["negativos"].sort(key=lambda f: f["importe"])
    a["obsoletos_entrando"].sort(key=lambda f: -f["importe_comprado_mes"])
    a["obsoletos_vendiendo"].sort(key=lambda f: -f["uds_vendidas_mes"])
    a["candidatos_obsoleto"].sort(key=lambda f: -f["importe"])
    return a


def mes_anterior(anio: int, mes: int) -> tuple[int, int]:
    return (anio - 1, 12) if mes == 1 else (anio, mes - 1)


# -------------------------------------------------------------------- Excel --
_COLUMNAS = [
    ("CodigoArticulo", "codigo", 16), ("Descripcion", "descripcion", 45),
    ("Familia", "familia", 8), ("Familia nombre", "familia_nombre", 28),
    ("Subfamilia", "subfamilia", 10), ("Subfamilia nombre", "subfamilia_nombre", 34),
    ("Seccion", "seccion", 8), ("Seccion nombre", "seccion_nombre", 22),
    ("Unidades", "unidades", 11), ("Precio medio", "precio_medio", 12), ("Importe", "importe", 13),
    ("Ult. compra", "ult_compra", 12), ("Origen compra", "origen_compra", 9),
    ("Ult. venta", "ult_venta", 12), ("Origen venta", "origen_venta", 9),
    ("Uds. compradas mes", "uds_compradas_mes", 11), ("Uds. vendidas mes", "uds_vendidas_mes", 11),
    ("Obsoleto", "obsoleto", 9),
]
_FMT = {"unidades": "#,##0.00", "precio_medio": "#,##0.0000", "importe": "#,##0.00",
        "ult_compra": "dd/mm/yyyy", "ult_venta": "dd/mm/yyyy",
        "uds_compradas_mes": "#,##0.00", "uds_vendidas_mes": "#,##0.00"}


def excel(c: Cierre, previo: Cierre | None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    negrita = Font(bold=True)
    gris = PatternFill("solid", fgColor="E7E6E6")
    wb = Workbook()

    # Resumen
    ws = wb.active
    ws.title = "Resumen"
    ws.append([f"{c.empresa_nombre} - stock a {c.fecha_cierre:%d/%m/%Y}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(["Calculado desde Sage el " + datetime.now().strftime("%d/%m/%Y %H:%M")
               + ". Solo articulos con stock positivo, como el informe _TS_BalanceStock."])
    ws.append([])
    etiqueta_prev = previo.etiqueta if previo else "Mes anterior"
    ws.append(["Seccion", "Referencias", "Unidades", "Importe", f"Importe {etiqueta_prev}",
               "Variacion", "% sobre total"])
    for cell in ws[ws.max_row]:
        cell.font, cell.fill = negrita, gris
    secs, prev_secs = c.por_seccion(), (previo.por_seccion() if previo else {})
    total = c.total()
    for nombre, s in secs.items():
        p = prev_secs.get(nombre, {}).get("importe")
        ws.append([nombre, s["refs"], s["unidades"], s["importe"], p,
                   None if p is None else s["importe"] - p,
                   s["importe"] / total["importe"] if total["importe"] else None])
    tp = previo.total()["importe"] if previo else None
    ws.append(["Total", total["refs"], total["unidades"], total["importe"], tp,
               None if tp is None else total["importe"] - tp, 1])
    for cell in ws[ws.max_row]:
        cell.font = negrita
    for row in ws.iter_rows(min_row=5, max_row=ws.max_row):
        row[1].number_format = "#,##0"
        row[2].number_format = row[3].number_format = row[4].number_format = "#,##0.00"
        row[5].number_format = "#,##0.00;[Red]-#,##0.00"
        row[6].number_format = "0.0%"
    ws.append([])
    ws.append(["Alertas", "Articulos", None, "Importe"])
    for cell in ws[ws.max_row]:
        cell.font, cell.fill = negrita, gris
    for k, (titulo, _) in ALERTAS.items():
        filas = c.alertas[k]
        ws.append([titulo, len(filas), None, sum(f["importe"] for f in filas)])
        ws.cell(ws.max_row, 4).number_format = "#,##0.00"
    for col, w in zip("ABCDEFG", (34, 12, 14, 16, 18, 14, 12)):
        ws.column_dimensions[col].width = w

    def hoja(titulo, filas):
        h = wb.create_sheet(titulo[:31])
        h.append([t for t, _, _ in _COLUMNAS])
        for cell in h[1]:
            cell.font, cell.fill = negrita, gris
        for f in filas:
            h.append([("Si" if f[k] else "") if k == "obsoleto" else f[k] for _, k, _ in _COLUMNAS])
        for i, (_, k, w) in enumerate(_COLUMNAS, start=1):
            letra = get_column_letter(i)
            h.column_dimensions[letra].width = w
            if k in _FMT:
                for (cell,) in h.iter_rows(min_row=2, min_col=i, max_col=i):
                    cell.number_format = _FMT[k]
        h.freeze_panes = "C2"
        h.auto_filter.ref = h.dimensions

    hoja("Stock", c.positivas())
    for k, (titulo, _) in ALERTAS.items():
        if c.alertas[k]:
            hoja(titulo, c.alertas[k])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def nombre_fichero(c: Cierre) -> str:
    corto = c.empresa_nombre.split()[0].strip(",.").upper()
    if c.empresa == 1:
        corto = "INTEC"
    return f"{c.mes:02d}-{MESES[c.mes - 1]} {corto} STOCK CIERRE.xlsx"


def guardar(c: Cierre, contenido: bytes) -> Path | None:
    if not config.STOCK_CARPETA_INFORMES:
        return None
    import storage
    storage.ensure_share_connection()
    carpeta = config.STOCK_CARPETA_INFORMES / str(c.anio)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre_fichero(c)
    ruta.write_bytes(contenido)
    return ruta


# ------------------------------------------------------------------- correo --
def _eur(v) -> str:
    if v is None:
        return ""
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s + " €"


def _num(v) -> str:
    return f"{v:,.0f}".replace(",", ".")


def correo(cierres: list[tuple[Cierre, Cierre | None]], guardados: list[Path]) -> tuple[str, str, str]:
    """(asunto, texto plano, html)."""
    c0 = cierres[0][0]
    asunto = f"Stock a cierre de {c0.etiqueta.lower()} ({c0.fecha_cierre:%d/%m/%Y})"
    txt = [f"Stock a {c0.fecha_cierre:%d/%m/%Y} por empresa, calculado desde Sage.", ""]
    html = [f"<p>Stock a <b>{c0.fecha_cierre:%d/%m/%Y}</b> por empresa, calculado desde Sage. "
            "Van adjuntos los listados completos con las fechas de GID ya cruzadas.</p>"]
    estilo_th = "text-align:left;padding:4px 10px;background:#eee;border-bottom:1px solid #ccc"
    estilo_td = "padding:4px 10px;border-bottom:1px solid #eee"
    der = estilo_td + ";text-align:right"
    for c, previo in cierres:
        secs, prevs = c.por_seccion(), (previo.por_seccion() if previo else {})
        t = c.total()
        tp = previo.total()["importe"] if previo else None
        txt.append(f"== {c.empresa_nombre}: {_eur(t['importe'])} ({_num(t['refs'])} referencias)")
        html.append(f"<h3 style='margin:18px 0 6px'>{escape(c.empresa_nombre)}</h3>")
        html.append("<table style='border-collapse:collapse;font-size:13px'><tr>"
                    + "".join(f"<th style='{estilo_th}'>{h}</th>" for h in
                              ("Sección", "Refs.", "Importe", "Mes anterior", "Variación"))
                    + "</tr>")
        filas = [(n, s["refs"], s["importe"], prevs.get(n, {}).get("importe")) for n, s in secs.items()]
        filas.append(("Total", t["refs"], t["importe"], tp))
        for n, refs, imp, p in filas:
            var = None if p is None else imp - p
            color = "" if not var else (";color:#b00020" if var < 0 else ";color:#1b7f3b")
            peso = ";font-weight:bold" if n == "Total" else ""
            txt.append(f"   {n:<26} {_num(refs):>7} refs  {_eur(imp):>16}"
                       + ("" if var is None else f"  ({'+' if var >= 0 else ''}{_eur(var)})"))
            html.append(f"<tr><td style='{estilo_td}{peso}'>{escape(n)}</td>"
                        f"<td style='{der}{peso}'>{_num(refs)}</td>"
                        f"<td style='{der}{peso}'>{_eur(imp)}</td>"
                        f"<td style='{der}'>{_eur(p)}</td>"
                        f"<td style='{der}{color}'>{'' if var is None else ('+' if var >= 0 else '') + _eur(var)}</td></tr>")
        html.append("</table>")

        lineas_alerta = []
        for k, (titulo, expl) in ALERTAS.items():
            filas_a = c.alertas[k]
            if not filas_a:
                continue
            imp = sum(f["importe"] for f in filas_a)
            txt.append(f"   ! {titulo}: {len(filas_a)} articulos ({_eur(imp)})")
            ejemplos = ", ".join(f"{f['codigo']} {f['descripcion'][:30]}" for f in filas_a[:3])
            lineas_alerta.append(
                f"<li><b>{escape(titulo)}</b>: {len(filas_a)} artículos ({_eur(imp)}). "
                f"<span style='color:#666'>{escape(expl)} Ej.: {escape(ejemplos)}"
                f"{'…' if len(filas_a) > 3 else ''}</span></li>")
        if lineas_alerta:
            html.append("<ul style='font-size:13px;margin-top:8px'>" + "".join(lineas_alerta) + "</ul>")
        txt.append("")

    if guardados:
        txt.append("Guardado en:")
        txt += [f"  {p}" for p in guardados]
        html.append("<p style='font-size:12px;color:#666'>Guardado también en:<br>"
                    + "<br>".join(escape(str(p)) for p in guardados) + "</p>")
    html.append("<p style='font-size:12px;color:#666'>El valor es el saldo acumulado en Sage a "
                "último día de mes. Los movimientos con fecha del mes que se graben después de hoy "
                "no están incluidos. Las fechas anteriores a octubre de 2025 vienen de GID.</p>")
    return asunto, "\n".join(txt), "<div style='font-family:Segoe UI,Arial,sans-serif'>" + "".join(html) + "</div>"


def _enviar(asunto, texto, html, adjuntos: list[tuple[str, bytes]], destinatarios: list[str]):
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = config.SMTP_FROM
    msg["To"] = ", ".join(destinatarios)
    msg.set_content(texto)
    msg.add_alternative(html, subtype="html")
    for nombre, datos in adjuntos:
        msg.add_attachment(datos, maintype="application",
                           subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           filename=nombre)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=60) as s:
        s.starttls()
        s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        s.send_message(msg)


def generar(anio: int, mes: int, empresas: list[int] | None = None, enviar: bool = False,
            guardar_excel: bool = True, destinatarios: list[str] | None = None) -> dict:
    """Calcula el cierre de cada empresa, guarda los Excel y (si enviar) manda
    el correo. Devuelve un resumen."""
    empresas = empresas or config.STOCK_EMPRESAS
    pa, pm = mes_anterior(anio, mes)
    cierres, adjuntos, guardados = [], [], []
    for emp in empresas:
        c = calcular(emp, anio, mes)
        previo = calcular(emp, pa, pm)
        contenido = excel(c, previo)
        adjuntos.append((nombre_fichero(c), contenido))
        if guardar_excel:
            try:
                ruta = guardar(c, contenido)
                if ruta:
                    guardados.append(ruta)
            except Exception:
                log.exception("No se pudo guardar el Excel de %s en %s", c.empresa_nombre,
                              config.STOCK_CARPETA_INFORMES)
        cierres.append((c, previo))
    asunto, texto, html = correo(cierres, guardados)
    if enviar:
        dest = destinatarios or config.STOCK_EMAILS
        if not dest or not config.SMTP_USER:
            raise RuntimeError("STOCK_EMAILS o SMTP_USER vacios en .env")
        _enviar(asunto, texto, html, adjuntos, dest)
        log.info("Cierre de stock %02d/%d enviado a %s", mes, anio, dest)
    return {"asunto": asunto, "texto": texto, "html": html, "adjuntos": adjuntos,
            "guardados": guardados, "cierres": [c for c, _ in cierres]}


# ------------------------------------------------------- envio automatico --
def toca_enviar(hoy: datetime) -> tuple[int, int] | None:
    """(anio, mes) del cierre pendiente de enviar, o None."""
    if hoy.day < config.STOCK_DIA_ENVIO or hoy.hour < config.STOCK_HORA_ENVIO:
        return None
    anio, mes = mes_anterior(hoy.year, hoy.month)
    if db.stock_envio_hecho(anio, mes):
        return None
    return anio, mes


def run_once(ahora: datetime | None = None) -> None:
    pendiente = toca_enviar(ahora or datetime.now())
    if not pendiente:
        return
    anio, mes = pendiente
    log.info("Generando y enviando el cierre de stock de %02d/%d", mes, anio)
    r = generar(anio, mes, enviar=True)
    db.registrar_stock_envio(anio, mes, ", ".join(config.STOCK_EMAILS),
                             "; ".join(str(p) for p in r["guardados"]))


def start_background_loop():
    if not config.STOCK_EMAILS:
        log.info("STOCK_EMAILS vacio: envio mensual de stock desactivado")
        return None

    def loop():
        while True:
            try:
                run_once()
            except Exception:
                log.exception("Error en el envio mensual de stock (se reintenta en una hora)")
            time.sleep(3600)

    t = threading.Thread(target=loop, daemon=True, name="stock_mensual")
    t.start()
    log.info("Envio mensual de stock activo: dia %s desde las %s:00 a %s",
             config.STOCK_DIA_ENVIO, config.STOCK_HORA_ENVIO, config.STOCK_EMAILS)
    return t
