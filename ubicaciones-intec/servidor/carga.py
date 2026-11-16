"""Carga masiva de ubicaciones en la ficha de los articulos.

Dos origenes:
  - desde_stock(): la ubicacion donde Sage/TStock tiene stock de cada articulo
    (AcumuladoStock, ultimo ejercicio, periodo 99, almacen configurado).
    Si un articulo tuviera stock en varias ubicaciones, la de mas unidades va
    a principal y la siguiente a secundaria.
  - desde_csv(): fichero  codigo;ubicacion[;ubicacion2]  (Excel -> Guardar
    como CSV). Admite ; o , como separador y cabecera opcional.

Siempre se genera primero un PLAN con el estado de cada fila y un informe CSV.
Solo se escribe en Sage si se llama a aplicar(..., confirmar=True).

Reglas:
  - Nunca se pisa una ubicacion ya rellena con otra distinta, salvo
    sobrescribir=True.
  - Si la ubicacion no existe en el maestro Ubicaciones, se omite, salvo
    crear=True y formato de 8 o 10 numeros.
  - Codigos a los que Excel les ha quitado el cero inicial se corrigen
    (articulo '999000570' -> '0999000570'; ubicacion de 7/9 cifras -> +'0').
"""

import csv
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

import config
import db
import sage

LOTE = 200


# --------------------------------------------------------------- origenes --
def desde_stock() -> list[dict]:
    with closing(sage._connect()) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT CodigoArticulo AS codigo, Ubicacion AS ubicacion, SUM(UnidadSaldo) AS unidades
            FROM AcumuladoStock
            WHERE CodigoEmpresa = ? AND CodigoAlmacen = ? AND Periodo = 99
              AND Ejercicio = (SELECT MAX(Ejercicio) FROM AcumuladoStock WHERE CodigoEmpresa = ? AND Periodo = 99)
              AND ISNULL(Ubicacion, '') <> ''
            GROUP BY CodigoArticulo, Ubicacion
            HAVING SUM(UnidadSaldo) > 0
            ORDER BY CodigoArticulo, SUM(UnidadSaldo) DESC
            """,
            config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, config.SAGE_CODIGO_EMPRESA,
        )
        filas = sage._rows(cur)

    por_articulo: dict[str, list[str]] = {}
    for f in filas:
        por_articulo.setdefault(sage._s(f["codigo"]), []).append(sage.normalizar(f["ubicacion"]))
    propuestas = []
    for codigo, ubics in por_articulo.items():
        for hueco, ubic in enumerate(ubics[:2], start=1):
            propuestas.append({"codigo": codigo, "hueco": hueco, "nueva": ubic, "origen": "stock"})
        if len(ubics) > 2:
            propuestas.append({"codigo": codigo, "hueco": 0, "nueva": ",".join(ubics[2:]), "origen": "stock",
                               "_estado": "mas_de_2_ubicaciones"})
    return propuestas


def desde_csv(ruta: str) -> list[dict]:
    raw = Path(ruta).read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            texto = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sep = ";" if texto.count(";") >= texto.count(",") else ","
    propuestas = []
    for n, row in enumerate(csv.reader(texto.splitlines(), delimiter=sep), start=1):
        row = [c.strip() for c in row]
        if not row or not row[0]:
            continue
        if n == 1 and not any(ch.isdigit() for ch in row[0]):
            continue  # cabecera
        codigo = row[0]
        for hueco, idx in ((1, 1), (2, 2)):
            if len(row) > idx and row[idx]:
                propuestas.append({"codigo": codigo, "hueco": hueco,
                                   "nueva": sage.normalizar(sage.limpiar_codigo_ubicacion(row[idx])),
                                   "origen": f"csv:{Path(ruta).name}:{n}"})
    return propuestas


# -------------------------------------------------------------------- plan --
def _cargar_estado_sage():
    with closing(sage._connect()) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT CodigoArticulo, Ubicacion, Ubicacion2, DescripcionArticulo FROM Articulos WHERE CodigoEmpresa = ?",
            config.SAGE_CODIGO_EMPRESA,
        )
        articulos = {r[0].strip(): {1: sage._s(r[1]), 2: sage._s(r[2]), "desc": sage._s(r[3])} for r in cur.fetchall()}
        cur.execute(
            "SELECT Ubicacion FROM Ubicaciones WHERE CodigoEmpresa = ? AND CodigoAlmacen = ?",
            config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN,
        )
        maestro = {sage._s(r[0]) for r in cur.fetchall()}
    return articulos, maestro


def planificar(propuestas: list[dict], *, sobrescribir=False, crear=False) -> list[dict]:
    articulos, maestro = _cargar_estado_sage()
    plan = []
    vistos = set()
    for p in propuestas:
        p = dict(p)
        if p.get("_estado"):
            p["estado"] = p.pop("_estado")
            plan.append(p)
            continue
        codigo = p["codigo"]
        if codigo not in articulos and ("0" + codigo) in articulos:
            p["nota"] = f"codigo corregido (era {codigo})"
            codigo = p["codigo"] = "0" + codigo
        art = articulos.get(codigo)
        nueva = p["nueva"]
        if not art:
            p["estado"] = "articulo_no_existe"
        elif (codigo, p["hueco"]) in vistos:
            p["estado"] = "repetido_en_origen"
        elif len(nueva) > sage.MAX_LARGO:
            p["estado"] = "ubicacion_demasiado_larga"
        else:
            vistos.add((codigo, p["hueco"]))
            p["descripcion"] = art["desc"]
            p["actual"] = art[p["hueco"]]
            otro = art[2 if p["hueco"] == 1 else 1]
            if p["actual"] == nueva:
                p["estado"] = "ya_estaba"
            elif otro == nueva:
                p["estado"] = "ya_es_la_otra_ubicacion"
            elif p["actual"] and not sobrescribir:
                p["estado"] = "ocupado_no_se_pisa"
            elif nueva not in maestro:
                if crear and sage.FORMATO_NUEVA.match(nueva):
                    p["estado"] = "aplicar_creando_ubicacion"
                else:
                    p["estado"] = "ubicacion_no_existe"
            else:
                p["estado"] = "aplicar"
        plan.append(p)
    return plan


def guardar_informe(plan: list[dict], prefijo: str) -> Path:
    ruta = config.DB_PATH.parent / f"{prefijo}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    cols = ["estado", "codigo", "descripcion", "hueco", "actual", "nueva", "nota", "origen"]
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(plan)
    return ruta


def resumen(plan: list[dict]) -> Counter:
    return Counter(p["estado"] for p in plan)


# ----------------------------------------------------------------- aplicar --
def aplicar(plan: list[dict], *, etiqueta: str) -> int:
    """Escribe en Sage las filas 'aplicar*' en lotes transaccionales.
    Cada UPDATE vuelve a comprobar el valor actual (por si alguien lo cambio
    desde que se hizo el plan) y se registra en el historial."""
    filas = [p for p in plan if p["estado"].startswith("aplicar")]
    hechas = 0
    for i in range(0, len(filas), LOTE):
        lote = filas[i:i + LOTE]
        conn = sage._connect()
        try:
            cur = conn.cursor()
            aplicadas = []
            for p in lote:
                p["_creada"] = p["estado"] == "aplicar_creando_ubicacion"
                if p["_creada"]:
                    cur.execute(
                        "IF NOT EXISTS (SELECT 1 FROM Ubicaciones WHERE CodigoEmpresa = ? AND CodigoAlmacen = ? AND Ubicacion = ?)"
                        " INSERT INTO Ubicaciones (CodigoEmpresa, CodigoAlmacen, Ubicacion, DescripcionUbicacion) VALUES (?, ?, ?, '')",
                        config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, p["nueva"],
                        config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, p["nueva"],
                    )
                campo = sage.CAMPOS[p["hueco"]]
                cur.execute(
                    f"UPDATE Articulos SET {campo} = ? WHERE CodigoEmpresa = ? AND CodigoArticulo = ? AND ISNULL({campo}, '') = ?",
                    p["nueva"], config.SAGE_CODIGO_EMPRESA, p["codigo"], p["actual"],
                )
                if cur.rowcount == 1:
                    aplicadas.append(p)
                else:
                    p["estado"] = "cambiado_entretanto_omitido"
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        for p in aplicadas:
            p["estado"] = "aplicado"
            db.insert_historial(
                device_id=None, dispositivo=f"carga {etiqueta}", operario="carga masiva",
                codigo_articulo=p["codigo"], descripcion=p.get("descripcion", ""), hueco=p["hueco"],
                anterior=p["actual"], nueva=p["nueva"],
                ubicacion_creada=1 if p["_creada"] else 0,
            )
        hechas += len(aplicadas)
        print(f"  ... {min(i + LOTE, len(filas))}/{len(filas)}")
    return hechas
