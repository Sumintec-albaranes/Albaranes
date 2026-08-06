"""Guardado del fichero recibido: valida que es una imagen real, lo deja en la
carpeta compartida (la misma que ya se usa para vincular documentos a mano en
Sage) con un nombre trazable, y genera una miniatura para el dashboard.
"""

import io
import logging
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError

import config

log = logging.getLogger("storage")

THUMB_DIR = config.BASE_DIR / "data" / "thumbs"
THUMB_DIR.mkdir(parents=True, exist_ok=True)

_share_connected = False


def ensure_share_connection():
    """Autentica la conexion SMB a la carpeta compartida con credenciales
    explicitas, si estan configuradas. Necesario cuando el servicio Windows
    no tiene ya una sesion de red autenticada contra ese servidor (caso
    normal: cuenta de servicio distinta de la que tiene acceso al recurso).
    Se hace con la API de Windows (no `net use`), que funciona de forma
    fiable desde un servicio; `net use` con credenciales explicitas falla en
    sesiones de red/remotas (error 1312)."""
    global _share_connected
    if _share_connected or not config.SHARE_USER:
        return
    import win32wnet  # pywin32; solo se importa si hace falta (Windows)

    root = "\\\\" + str(config.STORAGE_DIR).lstrip("\\").split("\\", 1)[0]
    try:
        win32wnet.WNetAddConnection2(
            0, None, root, None, config.SHARE_USER, config.SHARE_PASSWORD, 0
        )
        log.info("Conectado a %s como %s", root, config.SHARE_USER)
    except Exception as exc:  # ya conectado u otro error de red
        log.warning("No se pudo (re)conectar a %s: %s", root, exc)
    _share_connected = True


class InvalidImage(Exception):
    pass


def _safe(text: str, fallback: str, max_len: int = 60) -> str:
    text = (text or "").strip()
    if not text:
        return fallback
    keep = "-_. "
    cleaned = "".join(c if c.isalnum() or c in keep else "_" for c in text)
    cleaned = " ".join(cleaned.split())  # colapsa espacios
    return cleaned[:max_len] or fallback


def _year_folder(captured_at) -> str:
    return str(captured_at.year)


def build_filename(supplier_text: str, number: str) -> str:
    who = _safe(supplier_text, "SIN-TERCERO")
    num = _safe(number, "SIN-NUM")
    return f"{who} {num}"


def save_upload(file_storage, *, supplier_text: str, number: str, captured_at) -> dict:
    """Valida, guarda en la carpeta compartida y genera miniatura.

    Devuelve dict con file_path (ruta completa donde quedo el original) y
    thumb_path (ruta local de la miniatura, solo para el dashboard).
    """
    ensure_share_connection()

    raw = file_storage.read()
    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()
        img = Image.open(io.BytesIO(raw))  # verify() invalida el objeto, reabrir
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise InvalidImage("El fichero recibido no es una imagen valida") from exc

    year_dir = config.STORAGE_DIR / _year_folder(captured_at)
    year_dir.mkdir(parents=True, exist_ok=True)

    base_name = build_filename(supplier_text, number)
    dest = year_dir / f"{base_name}.jpg"
    if dest.exists():
        dest = year_dir / f"{base_name} {uuid.uuid4().hex[:6]}.jpg"

    img.save(dest, "JPEG", quality=88)

    thumb = img.copy()
    thumb.thumbnail((320, 320))
    thumb_path = THUMB_DIR / f"{uuid.uuid4().hex}.jpg"
    thumb.save(thumb_path, "JPEG", quality=70)

    return {"file_path": str(dest), "thumb_path": str(thumb_path)}
