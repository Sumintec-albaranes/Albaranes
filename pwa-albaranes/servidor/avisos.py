"""Aviso por email al terminar el escaneo de un lote de albaranes de venta.

Cuando ventas_escaneo termina de procesar un PDF escaneado (un lote), manda
UN correo a ALERTA_EMAILS con el resumen del lote: cuantos albaranes traia,
cuantos se vincularon en Sage y el detalle de los que quedan pendientes de
vincular a mano (sin codigo de barras legible, albaran inexistente en Sage,
error tecnico...). Si el lote entero fallo, tambien avisa.

No manda nada si ALERTA_EMAILS o SMTP_USER estan vacios en .env.
Un fallo al enviar el correo nunca interrumpe el procesado del escaneo.
"""

import logging
import smtplib
from email.message import EmailMessage

import config
import db

log = logging.getLogger("avisos")


def configurado() -> bool:
    return bool(config.ALERTA_EMAILS and config.SMTP_USER)


def _enviar(asunto: str, cuerpo: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = config.SMTP_FROM
    msg["To"] = ", ".join(config.ALERTA_EMAILS)
    msg.set_content(cuerpo)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as s:
        s.starttls()
        s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        s.send_message(msg)
    log.info("Aviso enviado a %s: %s", config.ALERTA_EMAILS, asunto)


def _ref(d: dict) -> str:
    if d.get("numero"):
        return f"{d['ejercicio']}/{d['serie']}/{d['numero']}"
    return "(sin identificar)"


def _enlace(doc_id: int) -> str:
    if config.ALERTA_PANEL_URL:
        return f"{config.ALERTA_PANEL_URL}/ventas/{doc_id}"
    return f"documento #{doc_id}"


def _lineas_pendientes(pendientes: list[dict]) -> list[str]:
    lineas = []
    for d in pendientes:
        lineas.append(f"- Hojas {d['paginas']}: {_ref(d)} — {d.get('error') or 'sin detalle'}")
        lineas.append(f"  {_enlace(d['id'])}")
    return lineas


def resumen_lote(lote_id: int) -> tuple[str, str]:
    """(asunto, cuerpo) del aviso de fin de escaneo de un lote."""
    lote = dict(db.get_lote(lote_id))
    docs = [dict(d) for d in db.list_venta_docs_lote(lote_id)]
    pendientes = [d for d in docs if d["estado"] == "needs_review"]
    vinculados = [d for d in docs if d["estado"] == "linked"]
    sin_vincular = [d for d in docs if d["estado"] == "simulado"]

    if lote.get("error"):
        asunto = f"Albaranes Intec: ERROR procesando el escaneo {lote['nombre']}"
    elif pendientes:
        asunto = (f"Albaranes Intec: escaneo terminado, {len(pendientes)} albaran(es) "
                  f"pendiente(s) de vincular ({lote['nombre']})")
    else:
        asunto = f"Albaranes Intec: escaneo terminado, sin pendientes ({lote['nombre']})"

    lineas = [
        f"Se ha terminado de procesar el escaneo {lote['nombre']}"
        + (f" ({lote['paginas']} hojas)." if lote.get("paginas") else "."),
        "",
    ]
    if lote.get("error"):
        lineas += [
            "No se pudo procesar el lote; el PDF se ha movido a la carpeta ERRORES.",
            f"Error: {lote['error']}",
            "",
        ]
    lineas += [
        f"Albaranes detectados:      {len(docs)}",
        f"Vinculados en Sage:        {len(vinculados)}",
    ]
    if sin_vincular:
        lineas.append(f"Identificados (modo prueba, sin vincular): {len(sin_vincular)}")
    lineas += [f"Pendientes de vincular:    {len(pendientes)}", ""]

    if pendientes:
        lineas.append("Pendientes de vincular a mano:")
        lineas += _lineas_pendientes(pendientes)
        lineas.append("")

    total = len(db.list_venta_docs("needs_review"))
    if total > len(pendientes):
        lineas.append(f"En total hay {total} albaran(es) pendientes de revision en el panel"
                      " (incluidos escaneos anteriores).")
    if config.ALERTA_PANEL_URL:
        lineas.append(f"Panel: {config.ALERTA_PANEL_URL}/ventas?estado=needs_review")
    return asunto, "\n".join(lineas)


def avisar_fin_escaneo(lote_id: int) -> None:
    """Llamado por ventas_escaneo al terminar un lote. Nunca lanza excepcion."""
    if not configurado():
        log.info("Avisos por email no configurados (ALERTA_EMAILS/SMTP_USER vacios)")
        return
    try:
        _enviar(*resumen_lote(lote_id))
    except Exception:
        log.exception("No se pudo enviar el aviso de fin de escaneo del lote #%s", lote_id)


def enviar_prueba() -> None:
    """Correo de prueba de la configuracion SMTP (manage.py avisar-prueba)."""
    if not configurado():
        raise RuntimeError("ALERTA_EMAILS o SMTP_USER vacios en .env")
    pendientes = [dict(d) for d in db.list_venta_docs("needs_review")]
    lineas = [
        "Correo de prueba de la configuracion de avisos de Albaranes Intec.",
        "Los avisos reales llegan al terminar cada escaneo de albaranes de venta.",
        "",
        f"Ahora mismo hay {len(pendientes)} albaran(es) pendientes de revision.",
    ]
    if pendientes:
        lineas.append("")
        lineas += _lineas_pendientes(pendientes)
    _enviar("Albaranes Intec: correo de prueba de avisos", "\n".join(lineas))
