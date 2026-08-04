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
