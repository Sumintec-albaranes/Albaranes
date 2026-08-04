"""Autenticacion de dispositivos por token individual (no un secreto compartido).

Cada movil tiene su propio token (dado de alta con manage.py). Solo se guarda
el hash; perder un movil se resuelve revocando su fila sin afectar al resto.
"""

import hashlib
import secrets

import db


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def authenticate(auth_header: str | None):
    """Devuelve la fila del dispositivo si el header 'Bearer <token>' es valido."""
    if not auth_header or not auth_header.startswith("Bearer "):
        return None
    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        return None
    return db.get_device_by_token_hash(hash_token(token))
