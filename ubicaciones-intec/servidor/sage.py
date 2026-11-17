"""Acceso a Sage 200 para la gestion de ubicaciones de articulos.

La ubicacion se guarda en los campos ESTANDAR de la ficha del articulo
(Articulos.Ubicacion = principal, Articulos.Ubicacion2 = secundaria), asi que
se ve en Sage y en TStock sin crear campos nuevos.

Escrituras que hace este modulo (y ninguna otra):
  1. UPDATE Articulos SET Ubicacion | Ubicacion2   (un articulo, un campo)
  2. INSERT INTO Ubicaciones                         (alta de ubicacion nueva)
Ambas van en la misma transaccion. NO se mueve stock: los traspasos entre
ubicaciones siguen haciendose desde TStock.

Notas verificadas contra la base real (2026-11-16):
  - Articulos tiene el trigger Articulos_SyncIU (sincronizacion estandar de
    Sage); salta con cualquier cambio de la ficha, tambien desde Sage. Inocuo.
  - Ubicaciones: PK (CodigoEmpresa, CodigoAlmacen, Ubicacion); IdUbicacion y
    Fecha tienen DEFAULT (newid(), getdate()).
  - El EAN esta en CodigoAlternativo y la ref. de proveedor en
    CodigoAlternativo2. Hay EAN repetidos entre articulos -> se devuelve lista.
  - En AcumuladoStock muchas ubicaciones estan grabadas sin el cero inicial
    ('418011104' en vez de '0418011104'); aqui se normalizan solo para mostrar.
"""

import re
from contextlib import closing

import pyodbc

import config

FORMATO_NUEVA = re.compile(r"^(\d{8}|\d{10})$")
CAMPOS = {1: "Ubicacion", 2: "Ubicacion2"}
MAX_LARGO = 15  # varchar(15) en Articulos y Ubicaciones


class ErrorUbicacion(Exception):
    """Error de negocio con un codigo estable para la web."""

    def __init__(self, codigo: str, mensaje: str, **extra):
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje
        self.extra = extra


def _connect() -> pyodbc.Connection:
    conn_str = (
        f"DRIVER={config.SAGE_SQL_DRIVER};"
        f"SERVER={config.SAGE_SQL_SERVER};"
        f"DATABASE={config.SAGE_SQL_DATABASE};"
        f"UID={config.SAGE_SQL_USER};PWD={config.SAGE_SQL_PASSWORD};"
        "TrustServerCertificate=yes;Encrypt=no;Connection Timeout=8;"
    )
    conn = pyodbc.connect(conn_str, autocommit=False)
    # El trigger Articulos_SyncIU (GEN_ProSyncMetadataInfo) convierte fechas a
    # texto 'aaaa-mm-dd hh:mi:ss' y las vuelve a leer. Con el login en espanol
    # (DATEFORMAT dmy) eso falla con "valor fuera de intervalo" en cuanto el
    # dia es > 12. Sage se conecta en ymd; hacemos lo mismo.
    conn.cursor().execute("SET DATEFORMAT ymd")
    return conn


def _rows(cur) -> list[dict]:
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _s(v) -> str:
    return (v or "").strip()


def normalizar(ubicacion: str) -> str:
    """'418011104' -> '0418011104' (le falta el cero inicial). Solo para mostrar."""
    u = _s(ubicacion)
    if u.isdigit() and len(u) in (7, 9):
        return "0" + u
    return u


def limpiar_codigo_ubicacion(texto: str) -> str:
    """Lo que llega del escaner puede traer espacios o guiones de la etiqueta."""
    return re.sub(r"[\s\-./]", "", _s(texto)).upper()


_SELECT_ARTICULO = """
    SELECT CodigoArticulo AS codigo, DescripcionArticulo AS descripcion,
           CodigoAlternativo AS ean, CodigoAlternativo2 AS ref_proveedor,
           Ubicacion AS ubicacion, Ubicacion2 AS ubicacion2
    FROM Articulos
"""


def _limpiar_articulo(a: dict) -> dict:
    return {k: _s(v) for k, v in a.items()}


def buscar_articulos(q: str, limit: int = 30) -> list[dict]:
    """Codigo exacto, EAN o ref. proveedor; si no, por descripcion (palabras).
    Cada resultado lleva tambien 'stock': ubicaciones donde hay stock."""
    q = _s(q)
    if not q:
        return []
    with closing(_connect()) as conn:
        cur = conn.cursor()
        cur.execute(
            _SELECT_ARTICULO
            + " WHERE CodigoEmpresa = ? AND (CodigoArticulo = ? OR CodigoAlternativo = ? OR CodigoAlternativo2 = ?)"
            " ORDER BY CodigoArticulo",
            config.SAGE_CODIGO_EMPRESA, q, q, q,
        )
        arts = [_limpiar_articulo(a) for a in _rows(cur)]

        palabras = [p for p in q.split() if p][:5]
        if not arts and len(q) >= 3 and palabras:
            cond = " AND ".join("(DescripcionArticulo LIKE ? OR CodigoArticulo LIKE ?)" for _ in palabras)
            params = []
            for p in palabras:
                like = "%" + p.replace("[", "[[]").replace("%", "[%]").replace("_", "[_]") + "%"
                params += [like, like]
            cur.execute(
                f"SELECT TOP {int(limit)} * FROM ({_SELECT_ARTICULO} WHERE CodigoEmpresa = ? AND {cond}) x"
                " ORDER BY descripcion",
                config.SAGE_CODIGO_EMPRESA, *params,
            )
            arts = [_limpiar_articulo(a) for a in _rows(cur)]

        if arts:
            codigos = [a["codigo"] for a in arts]
            marcas = ", ".join("?" for _ in codigos)
            cur.execute(
                f"""
                SELECT CodigoArticulo AS codigo, Ubicacion AS ubicacion, SUM(UnidadSaldo) AS unidades
                FROM AcumuladoStock
                WHERE CodigoEmpresa = ? AND CodigoAlmacen = ? AND Periodo = 99
                  AND Ejercicio = (SELECT MAX(Ejercicio) FROM AcumuladoStock WHERE CodigoEmpresa = ? AND Periodo = 99)
                  AND CodigoArticulo IN ({marcas})
                GROUP BY CodigoArticulo, Ubicacion
                HAVING SUM(UnidadSaldo) <> 0
                ORDER BY CodigoArticulo, SUM(UnidadSaldo) DESC
                """,
                config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, config.SAGE_CODIGO_EMPRESA, *codigos,
            )
            stock: dict[str, list] = {}
            for r in _rows(cur):
                stock.setdefault(_s(r["codigo"]), []).append(
                    {"ubicacion": normalizar(r["ubicacion"]) or "(sin ubicación)", "unidades": float(r["unidades"])})
            for a in arts:
                a["stock"] = stock.get(a["codigo"], [])
        return arts


def _stock_por_ubicacion(cur, codigo: str) -> list[dict]:
    cur.execute(
        """
        SELECT Ubicacion AS ubicacion, SUM(UnidadSaldo) AS unidades
        FROM AcumuladoStock
        WHERE CodigoEmpresa = ? AND CodigoAlmacen = ? AND CodigoArticulo = ? AND Periodo = 99
          AND Ejercicio = (SELECT MAX(Ejercicio) FROM AcumuladoStock
                           WHERE CodigoEmpresa = ? AND CodigoArticulo = ? AND Periodo = 99)
        GROUP BY Ubicacion
        HAVING SUM(UnidadSaldo) <> 0
        ORDER BY Ubicacion
        """,
        config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, codigo,
        config.SAGE_CODIGO_EMPRESA, codigo,
    )
    return [
        {"ubicacion": normalizar(r["ubicacion"]) or "(sin ubicación)", "unidades": float(r["unidades"])}
        for r in _rows(cur)
    ]


def detalle_articulo(codigo: str) -> dict | None:
    with closing(_connect()) as conn:
        cur = conn.cursor()
        cur.execute(
            _SELECT_ARTICULO + " WHERE CodigoEmpresa = ? AND CodigoArticulo = ?",
            config.SAGE_CODIGO_EMPRESA, codigo,
        )
        rows = _rows(cur)
        if not rows:
            return None
        art = _limpiar_articulo(rows[0])
        art["stock"] = _stock_por_ubicacion(cur, codigo)
        return art


def articulos_por_codigo(codigos: list[str]) -> dict[str, dict]:
    """codigo -> {codigo, descripcion, ean} (para etiquetas)."""
    codigos = list(dict.fromkeys(c for c in codigos if c))[:1000]
    if not codigos:
        return {}
    marcas = ", ".join("?" for _ in codigos)
    with closing(_connect()) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT CodigoArticulo AS codigo, DescripcionArticulo AS descripcion, CodigoAlternativo AS ean"
            f" FROM Articulos WHERE CodigoEmpresa = ? AND CodigoArticulo IN ({marcas})",
            config.SAGE_CODIGO_EMPRESA, *codigos,
        )
        return {a["codigo"]: a for a in (_limpiar_articulo(r) for r in _rows(cur))}


def _existe(cur, ubicacion: str) -> bool:
    cur.execute(
        "SELECT 1 FROM Ubicaciones WHERE CodigoEmpresa = ? AND CodigoAlmacen = ? AND Ubicacion = ?",
        config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, ubicacion,
    )
    return cur.fetchone() is not None


def info_ubicacion(ubicacion: str) -> dict:
    """Que articulos tienen asignada esta ubicacion y que stock hay en ella."""
    ubicacion = limpiar_codigo_ubicacion(ubicacion)
    with closing(_connect()) as conn:
        cur = conn.cursor()
        existe = _existe(cur, ubicacion)
        cur.execute(
            "SELECT TOP 300 CodigoArticulo AS codigo, DescripcionArticulo AS descripcion,"
            " CASE WHEN Ubicacion = ? THEN 1 ELSE 2 END AS slot"
            " FROM Articulos WHERE CodigoEmpresa = ? AND (Ubicacion = ? OR Ubicacion2 = ?)"
            " ORDER BY CodigoArticulo",
            ubicacion, config.SAGE_CODIGO_EMPRESA, ubicacion, ubicacion,
        )
        asignados = [{**_limpiar_articulo({k: v for k, v in r.items() if k != "slot"}), "slot": r["slot"]}
                     for r in _rows(cur)]

        # el stock puede estar grabado con o sin ceros a la izquierda
        variantes = {ubicacion, ubicacion.lstrip("0")} - {""}
        marcas = ", ".join("?" for _ in variantes)
        cur.execute(
            f"""
            SELECT TOP 300 s.CodigoArticulo AS codigo, MAX(a.DescripcionArticulo) AS descripcion,
                   SUM(s.UnidadSaldo) AS unidades
            FROM AcumuladoStock s
            LEFT JOIN Articulos a ON a.CodigoEmpresa = s.CodigoEmpresa AND a.CodigoArticulo = s.CodigoArticulo
            WHERE s.CodigoEmpresa = ? AND s.CodigoAlmacen = ? AND s.Periodo = 99
              AND s.Ejercicio = (SELECT MAX(Ejercicio) FROM AcumuladoStock WHERE CodigoEmpresa = ? AND Periodo = 99)
              AND s.Ubicacion IN ({marcas})
            GROUP BY s.CodigoArticulo
            HAVING SUM(s.UnidadSaldo) <> 0
            ORDER BY s.CodigoArticulo
            """,
            config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, config.SAGE_CODIGO_EMPRESA, *variantes,
        )
        stock = [{"codigo": _s(r["codigo"]), "descripcion": _s(r["descripcion"]), "unidades": float(r["unidades"])}
                 for r in _rows(cur)]
    return {"ubicacion": ubicacion, "existe": existe, "asignados": asignados, "stock": stock}


def asignar(codigo: str, slot: int, nueva: str, anterior: str, crear: bool) -> dict:
    """Pone `nueva` como ubicacion principal (slot 1) o secundaria (slot 2).

    `anterior` es el valor que el operario estaba viendo: si en Sage ya no es
    ese (alguien lo cambio entretanto), no se pisa y se avisa.
    Cadena vacia en `nueva` = quitar la ubicacion de ese hueco.
    """
    if slot not in CAMPOS:
        raise ErrorUbicacion("slot_invalido", "Hueco de ubicación no válido.")
    campo = CAMPOS[slot]
    otro = CAMPOS[2 if slot == 1 else 1]
    nueva = limpiar_codigo_ubicacion(nueva)
    if len(nueva) > MAX_LARGO:
        raise ErrorUbicacion("formato", f"La ubicación no puede tener más de {MAX_LARGO} caracteres.")

    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            f"SELECT {campo} AS actual, {otro} AS otra, DescripcionArticulo AS descripcion"
            " FROM Articulos WITH (UPDLOCK, ROWLOCK) WHERE CodigoEmpresa = ? AND CodigoArticulo = ?",
            config.SAGE_CODIGO_EMPRESA, codigo,
        )
        row = cur.fetchone()
        if not row:
            raise ErrorUbicacion("articulo_no_existe", "El artículo no existe en Sage.")
        actual, otra, descripcion = _s(row.actual), _s(row.otra), _s(row.descripcion)

        if actual != limpiar_codigo_ubicacion(anterior):
            raise ErrorUbicacion(
                "conflicto",
                f"Alguien ha cambiado esta ubicación mientras tanto (ahora es '{actual or 'vacía'}'). Revísalo.",
                actual=actual,
            )
        if nueva == actual:
            conn.rollback()
            return {"cambiado": False, "anterior": actual, "nueva": nueva, "creada": False, "descripcion": descripcion}
        if nueva and nueva == otra:
            raise ErrorUbicacion("duplicada", "Esa ubicación ya es la otra ubicación del artículo.")

        creada = False
        if nueva and not _existe(cur, nueva):
            if not FORMATO_NUEVA.match(nueva):
                raise ErrorUbicacion(
                    "formato", "La ubicación no existe y para crearla debe tener 8 o 10 números."
                )
            if not crear:
                raise ErrorUbicacion("ubicacion_no_existe", f"La ubicación {nueva} no existe.", ubicacion=nueva)
            cur.execute(
                "INSERT INTO Ubicaciones (CodigoEmpresa, CodigoAlmacen, Ubicacion, DescripcionUbicacion)"
                " VALUES (?, ?, ?, '')",
                config.SAGE_CODIGO_EMPRESA, config.SAGE_CODIGO_ALMACEN, nueva,
            )
            creada = True

        cur.execute(
            f"UPDATE Articulos SET {campo} = ? WHERE CodigoEmpresa = ? AND CodigoArticulo = ?",
            nueva, config.SAGE_CODIGO_EMPRESA, codigo,
        )
        if cur.rowcount != 1:
            raise ErrorUbicacion("articulo_no_existe", "No se pudo actualizar el artículo.")
        conn.commit()
        return {"cambiado": True, "anterior": actual, "nueva": nueva, "creada": creada, "descripcion": descripcion}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ping() -> bool:
    with closing(_connect()) as conn:
        conn.cursor().execute("SELECT 1")
    return True
