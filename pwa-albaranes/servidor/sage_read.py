"""Lecturas de SOLO LECTURA contra la base de datos de Sage 200.

Este modulo nunca escribe. Se usa para:
  - resolver el codigo de proveedor/cliente a partir del texto libre que
    escribe el operario en el movil,
  - comprobar si un albaran ya existe en Sage (y con que Ejercicio/Serie/
    Numero exactos hay que enlazarlo).

Nota conocida: el "numero" que teclea el operario en el movil es el que ve
impreso en el papel del proveedor/cliente. Sage, en cambio, numera los
albaranes con su propio correlativo interno al grabarlos (NumeroAlbaran), que
no siempre coincide con el numero impreso. Por eso la busqueda exacta por
numero puede fallar aunque el albaran ya este grabado en Sage: en ese caso el
registro se queda para revision manual en el panel en vez de arriesgarse a
vincular el documento equivocado.
"""

import pyodbc

import config


def _connect(user: str, password: str) -> pyodbc.Connection:
    conn_str = (
        f"DRIVER={config.SAGE_SQL_DRIVER};"
        f"SERVER={config.SAGE_SQL_SERVER};"
        f"DATABASE={config.SAGE_SQL_DATABASE};"
        f"UID={user};PWD={password};"
        "TrustServerCertificate=yes;Encrypt=no;Connection Timeout=8;"
    )
    return pyodbc.connect(conn_str)


def get_read_connection() -> pyodbc.Connection:
    return _connect(config.SAGE_SQL_READ_USER, config.SAGE_SQL_READ_PASSWORD)


def get_write_connection() -> pyodbc.Connection:
    return _connect(config.SAGE_SQL_WRITE_USER, config.SAGE_SQL_WRITE_PASSWORD)


def _rows_to_dicts(cursor) -> list[dict]:
    cols = [c[0] for c in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def search_tercero(kind: str, texto: str, limit: int = 8) -> list[dict]:
    """kind: 'proveedor' o 'cliente'. Busca por codigo exacto, o por
    nombre/razon social/CIF si no escribieron el codigo tal cual."""
    table = "Proveedores" if kind == "proveedor" else "Clientes"
    code_col = "CodigoProveedor" if kind == "proveedor" else "CodigoCliente"
    texto = texto.strip()

    sql_codigo = f"""
        SELECT TOP {limit} {code_col} AS codigo, Nombre AS nombre,
               RazonSocial AS razon_social, CifDni AS cif
        FROM {table}
        WHERE CodigoEmpresa = ? AND {code_col} = ?
    """
    with get_read_connection() as conn:
        cur = conn.cursor()
        cur.execute(sql_codigo, config.SAGE_CODIGO_EMPRESA, texto)
        exacto = _rows_to_dicts(cur)
        if exacto:
            return exacto

        like = f"%{texto}%"
        sql_nombre = f"""
            SELECT TOP {limit} {code_col} AS codigo, Nombre AS nombre,
                   RazonSocial AS razon_social, CifDni AS cif
            FROM {table}
            WHERE CodigoEmpresa = ?
              AND (Nombre LIKE ? OR RazonSocial LIKE ? OR CifDni LIKE ?)
            ORDER BY Nombre
        """
        cur.execute(sql_nombre, config.SAGE_CODIGO_EMPRESA, like, like, like)
        return _rows_to_dicts(cur)


def find_albaran(kind: str, codigo_tercero: str, numero: str) -> dict | None:
    """Busca el albaran EXACTO por numero. None si no existe (todavia)."""
    try:
        numero_int = int(str(numero).strip())
    except (TypeError, ValueError):
        return None

    if kind == "proveedor":
        table, code_col = "CabeceraAlbaranProveedor", "CodigoProveedor"
    else:
        table, code_col = "CabeceraAlbaranCliente", "CodigoCliente"

    sql = f"""
        SELECT TOP 1 EjercicioAlbaran, SerieAlbaran, NumeroAlbaran, FechaAlbaran
        FROM {table}
        WHERE CodigoEmpresa = ? AND {code_col} = ? AND NumeroAlbaran = ?
        ORDER BY FechaAlbaran DESC
    """
    with get_read_connection() as conn:
        cur = conn.cursor()
        cur.execute(sql, config.SAGE_CODIGO_EMPRESA, codigo_tercero, numero_int)
        rows = _rows_to_dicts(cur)
        return rows[0] if rows else None


def find_albaran_venta(ejercicio: int, serie: str, numero: int) -> dict | None:
    """Albaran de venta por su clave exacta (la que va en el codigo de
    barras impreso por Sage). Devuelve tambien el cliente."""
    sql = """
        SELECT TOP 1 EjercicioAlbaran, SerieAlbaran, NumeroAlbaran, FechaAlbaran, CodigoCliente
        FROM CabeceraAlbaranCliente
        WHERE CodigoEmpresa = ? AND EjercicioAlbaran = ? AND SerieAlbaran = ? AND NumeroAlbaran = ?
    """
    with get_read_connection() as conn:
        cur = conn.cursor()
        cur.execute(sql, config.SAGE_CODIGO_EMPRESA, ejercicio, serie, numero)
        rows = _rows_to_dicts(cur)
        return rows[0] if rows else None


def documentos_vinculados(codigo_documento: str, ejercicio: int, serie: str, numero: int) -> int:
    """Cuantos documentos tiene ya vinculados ese albaran en Sage (T-Sign,
    vinculaciones a mano...)."""
    sql = """
        SELECT COUNT(*) FROM LcDOCPdf
        WHERE CodigoEmpresa = ? AND CodigoDocumentoLc = ?
          AND EjercicioDocumentoLc = ? AND SerieDocumentoLc = ? AND NumeroDocumentoLc = ?
    """
    with get_read_connection() as conn:
        cur = conn.cursor()
        cur.execute(sql, config.SAGE_CODIGO_EMPRESA, codigo_documento, ejercicio, serie, numero)
        return cur.fetchone()[0]


def candidatos_albaran(kind: str, codigo_tercero: str, dias: int = 10) -> list[dict]:
    """Albaranes recientes del tercero, para que un humano elija a mano
    cuando la busqueda exacta por numero no ha encontrado nada."""
    if kind == "proveedor":
        table, code_col = "CabeceraAlbaranProveedor", "CodigoProveedor"
    else:
        table, code_col = "CabeceraAlbaranCliente", "CodigoCliente"

    sql = f"""
        SELECT TOP 15 EjercicioAlbaran, SerieAlbaran, NumeroAlbaran, FechaAlbaran
        FROM {table}
        WHERE CodigoEmpresa = ? AND {code_col} = ?
          AND FechaAlbaran >= DATEADD(day, -?, GETDATE())
        ORDER BY FechaAlbaran DESC
    """
    with get_read_connection() as conn:
        cur = conn.cursor()
        cur.execute(sql, config.SAGE_CODIGO_EMPRESA, codigo_tercero, dias)
        return _rows_to_dicts(cur)
