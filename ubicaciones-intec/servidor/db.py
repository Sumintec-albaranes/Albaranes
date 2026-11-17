"""Base de datos propia (SQLite en el disco del servidor).

Guarda los dispositivos autorizados y el HISTORIAL de cambios de ubicacion
(quien, cuando, de que a que). Sage no guarda ese historial, por eso se
lleva aqui. Nada de Sage se escribe en este fichero.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS historial (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    device_id INTEGER REFERENCES devices(id),
    dispositivo TEXT,
    operario TEXT,
    codigo_articulo TEXT NOT NULL,
    descripcion TEXT,
    hueco INTEGER NOT NULL,          -- 1 = principal, 2 = secundaria
    anterior TEXT,
    nueva TEXT,
    ubicacion_creada INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_historial_articulo ON historial (codigo_articulo, fecha);
CREATE INDEX IF NOT EXISTS ix_historial_fecha ON historial (fecha);

CREATE TABLE IF NOT EXISTS impresiones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    device_id INTEGER REFERENCES devices(id),
    dispositivo TEXT,
    operario TEXT,
    articulos INTEGER NOT NULL,
    etiquetas INTEGER NOT NULL,
    detalle TEXT                     -- "codigo x cantidad, ..."
);
"""


def now_local() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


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
            (name, token_hash, now_local()),
        )
        return cur.lastrowid


def get_device_by_token_hash(token_hash: str):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM devices WHERE token_hash = ? AND revoked_at IS NULL", (token_hash,)
        ).fetchone()


def list_devices():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM devices ORDER BY created_at DESC").fetchall()


def revoke_device(device_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE devices SET revoked_at = ? WHERE id = ?", (now_local(), device_id))


# -------------------------------------------------------------- historial --
def insert_historial(**fields) -> int:
    fields.setdefault("fecha", now_local())
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with get_conn() as conn:
        return conn.execute(f"INSERT INTO historial ({cols}) VALUES ({marks})", tuple(fields.values())).lastrowid


def insert_impresion(**fields) -> int:
    fields.setdefault("fecha", now_local())
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with get_conn() as conn:
        return conn.execute(f"INSERT INTO impresiones ({cols}) VALUES ({marks})", tuple(fields.values())).lastrowid


def list_historial(codigo_articulo: str | None = None, ubicacion: str | None = None, limit: int = 100):
    sql = "SELECT * FROM historial"
    where, params = [], []
    if codigo_articulo:
        where.append("codigo_articulo = ?")
        params.append(codigo_articulo)
    if ubicacion:
        where.append("(anterior = ? OR nueva = ?)")
        params += [ubicacion, ubicacion]
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 1000)))
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
