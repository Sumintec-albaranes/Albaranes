"""Base de datos propia del backend (SQLite, disco local del servidor).

Guarda el estado de cada captura y los dispositivos autorizados. Nunca se
escribe aqui nada de Sage: esto es solo el "staging" propio de la app.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS albaranes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    file_path TEXT NOT NULL,
    thumb_path TEXT,
    number TEXT,
    supplier_text TEXT,
    type TEXT NOT NULL,
    notes TEXT,
    operator TEXT,
    captured_at TEXT,
    device_id INTEGER REFERENCES devices(id),
    status TEXT NOT NULL DEFAULT 'staged',
    sage_codigo_tercero TEXT,
    sage_ejercicio INTEGER,
    sage_serie TEXT,
    sage_numero INTEGER,
    match_error TEXT,
    last_match_attempt TEXT,
    linked_at TEXT,
    reviewed_by TEXT
);

-- Albaranes de venta escaneados en lote: un PDF del escaner = un lote.
CREATE TABLE IF NOT EXISTS ventas_lotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    recibido_at TEXT NOT NULL,
    paginas INTEGER,
    archivado_en TEXT,
    error TEXT
);

-- Cada albaran (una o varias hojas) separado de un lote.
-- estado: linked | simulado | needs_review | discarded
CREATE TABLE IF NOT EXISTS ventas_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lote_id INTEGER NOT NULL REFERENCES ventas_lotes(id),
    paginas TEXT NOT NULL,
    file_path TEXT NOT NULL,
    thumb_path TEXT,
    codigo_leido TEXT,
    ejercicio INTEGER,
    serie TEXT,
    numero INTEGER,
    codigo_cliente TEXT,
    estado TEXT NOT NULL,
    error TEXT,
    docs_previos INTEGER,
    creado_at TEXT NOT NULL,
    linked_at TEXT
);

-- Ultimas fechas de compra/venta de GID (stock de GID a sep-2025), importadas
-- una vez con manage.py stock-importar-gid. Codigo = CodigoArticulo de Sage.
CREATE TABLE IF NOT EXISTS gid_fechas (
    empresa INTEGER NOT NULL,
    codigo TEXT NOT NULL,
    ult_compra TEXT,
    ult_venta TEXT,
    PRIMARY KEY (empresa, codigo)
);

-- Cierres mensuales de stock ya enviados por correo (uno por mes).
CREATE TABLE IF NOT EXISTS stock_envios (
    anio INTEGER NOT NULL,
    mes INTEGER NOT NULL,
    enviado_at TEXT NOT NULL,
    destinatarios TEXT,
    guardado_en TEXT,
    PRIMARY KEY (anio, mes)
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)


# ---------------------------------------------------------------- devices --
def insert_device(name: str, token_hash: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO devices (name, token_hash, created_at) VALUES (?, ?, ?)",
            (name, token_hash, now_iso()),
        )
        return cur.lastrowid


def get_device_by_token_hash(token_hash: str):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM devices WHERE token_hash = ? AND revoked_at IS NULL",
            (token_hash,),
        ).fetchone()


def list_devices():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM devices ORDER BY created_at DESC").fetchall()


def revoke_device(device_id: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE devices SET revoked_at = ? WHERE id = ?", (now_iso(), device_id)
        )


# -------------------------------------------------------------- albaranes --
def insert_albaran(**fields) -> int:
    fields.setdefault("received_at", now_iso())
    fields.setdefault("status", "staged")
    cols = ", ".join(fields.keys())
    placeholders = ", ".join("?" for _ in fields)
    with get_conn() as conn:
        cur = conn.execute(
            f"INSERT INTO albaranes ({cols}) VALUES ({placeholders})",
            tuple(fields.values()),
        )
        return cur.lastrowid


def get_albaran(albaran_id: int):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM albaranes WHERE id = ?", (albaran_id,)
        ).fetchone()


def list_albaranes(status: str | None = None):
    with get_conn() as conn:
        if status:
            return conn.execute(
                "SELECT * FROM albaranes WHERE status = ? ORDER BY received_at DESC",
                (status,),
            ).fetchall()
        return conn.execute(
            "SELECT * FROM albaranes ORDER BY received_at DESC"
        ).fetchall()


def list_pending_match():
    """Registros que el matcher todavia debe intentar vincular."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM albaranes WHERE status IN ('staged', 'needs_review') "
            "ORDER BY received_at ASC"
        ).fetchall()


def update_albaran(albaran_id: int, **fields):
    if not fields:
        return
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    with get_conn() as conn:
        conn.execute(
            f"UPDATE albaranes SET {set_clause} WHERE id = ?",
            (*fields.values(), albaran_id),
        )


# ------------------------------------------------- ventas (lotes escaneados) --
def lote_ya_procesado(sha256: str):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM ventas_lotes WHERE sha256 = ? AND error IS NULL", (sha256,)
        ).fetchone()


def insert_lote(**fields) -> int:
    fields.setdefault("recibido_at", now_iso())
    return _insert("ventas_lotes", fields)


def update_lote(lote_id: int, **fields):
    _update("ventas_lotes", lote_id, fields)


def get_lote(lote_id: int):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM ventas_lotes WHERE id = ?", (lote_id,)).fetchone()


def insert_venta_doc(**fields) -> int:
    fields.setdefault("creado_at", now_iso())
    return _insert("ventas_docs", fields)


def update_venta_doc(doc_id: int, **fields):
    _update("ventas_docs", doc_id, fields)


def get_venta_doc(doc_id: int):
    with get_conn() as conn:
        return conn.execute(
            "SELECT d.*, l.nombre AS lote_nombre FROM ventas_docs d "
            "JOIN ventas_lotes l ON l.id = d.lote_id WHERE d.id = ?", (doc_id,)
        ).fetchone()


def list_venta_docs(estado: str | None = None):
    sql = ("SELECT d.*, l.nombre AS lote_nombre FROM ventas_docs d "
           "JOIN ventas_lotes l ON l.id = d.lote_id")
    with get_conn() as conn:
        if estado:
            return conn.execute(sql + " WHERE d.estado = ? ORDER BY d.id DESC", (estado,)).fetchall()
        return conn.execute(sql + " ORDER BY d.id DESC LIMIT 500").fetchall()


def list_venta_docs_lote(lote_id: int):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM ventas_docs WHERE lote_id = ? ORDER BY id", (lote_id,)
        ).fetchall()


def reemplazar_gid_fechas(empresa: int, fechas: dict) -> None:
    """fechas: {codigo: [ult_compra, ult_venta]} (date o None)."""
    def iso(d):
        return d.isoformat() if d else None
    with get_conn() as conn:
        conn.execute("DELETE FROM gid_fechas WHERE empresa = ?", (empresa,))
        conn.executemany(
            "INSERT INTO gid_fechas (empresa, codigo, ult_compra, ult_venta) VALUES (?, ?, ?, ?)",
            [(empresa, cod, iso(c), iso(v)) for cod, (c, v) in fechas.items()],
        )


def gid_fechas(empresa: int) -> dict:
    """{codigo: (ult_compra, ult_venta)} como date."""
    from datetime import date
    def d(s):
        return date.fromisoformat(s) if s else None
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT codigo, ult_compra, ult_venta FROM gid_fechas WHERE empresa = ?", (empresa,)
        ).fetchall()
    return {r["codigo"]: (d(r["ult_compra"]), d(r["ult_venta"])) for r in rows}


def stock_envio_hecho(anio: int, mes: int) -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM stock_envios WHERE anio = ? AND mes = ?",
                            (anio, mes)).fetchone() is not None


def registrar_stock_envio(anio: int, mes: int, destinatarios: str, guardado_en: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO stock_envios (anio, mes, enviado_at, destinatarios, guardado_en) "
            "VALUES (?, ?, ?, ?, ?)", (anio, mes, now_iso(), destinatarios, guardado_en))


def count_venta_docs() -> dict:
    with get_conn() as conn:
        rows = conn.execute("SELECT estado, COUNT(*) FROM ventas_docs GROUP BY estado").fetchall()
    return {r[0]: r[1] for r in rows}


def _insert(table: str, fields: dict) -> int:
    cols = ", ".join(fields.keys())
    placeholders = ", ".join("?" for _ in fields)
    with get_conn() as conn:
        cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({placeholders})", tuple(fields.values()))
        return cur.lastrowid


def _update(table: str, row_id: int, fields: dict):
    if not fields:
        return
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    with get_conn() as conn:
        conn.execute(f"UPDATE {table} SET {set_clause} WHERE id = ?", (*fields.values(), row_id))
