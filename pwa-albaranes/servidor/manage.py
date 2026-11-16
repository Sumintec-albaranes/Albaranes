r"""CLI de administracion:

  python manage.py add-device "Movil Juan"
  python manage.py list-devices
  python manage.py revoke-device 3

  # Prueba controlada de la vinculacion real contra Sage (ver README):
  python manage.py test-link --tipo compra --proveedor 5232 --ejercicio 2026 \
      --numero 2073 --archivo "C:\ruta\foto_de_prueba.jpg" [--confirmar]

  # Albaranes de VENTA escaneados en lote (ver ventas_escaneo.py):
  python manage.py ventas-analizar "C:\ruta\lote.pdf"   # solo lee, no escribe nada
  python manage.py ventas-procesar "C:\ruta\lote.pdf"   # separa y guarda; vincula si VENTAS_ACTIVO=1
  python manage.py ventas-vincular 12                   # vincula en Sage el documento #12 del panel
"""

import argparse
import shutil
import sys
from pathlib import Path

import auth
import db
import sage_link
import sage_read


def cmd_add_device(args):
    db.init_db()
    token = auth.generate_token()
    device_id = db.insert_device(args.name, auth.hash_token(token))
    print(f"Dispositivo #{device_id} '{args.name}' creado.")
    print(f"Token (copiar en Ajustes de la PWA, no se volvera a mostrar):\n\n  {token}\n")


def cmd_list_devices(args):
    db.init_db()
    for d in db.list_devices():
        estado = "REVOCADO" if d["revoked_at"] else "activo"
        print(f"#{d['id']:<4} {d['name']:<25} {estado:<10} creado {d['created_at']}")


def cmd_revoke_device(args):
    db.init_db()
    db.revoke_device(args.device_id)
    print(f"Dispositivo #{args.device_id} revocado.")


def cmd_test_link(args):
    """Prueba dirigida y segura de la vinculacion real en Sage.

    Por defecto es un DRY RUN: resuelve el albaran contra Sage (solo lectura)
    y muestra exactamente la fila que se insertaria en LcDOCPdf, sin escribir
    nada. Solo con --confirmar hace el INSERT real.
    """
    kind = "proveedor" if args.tipo == "compra" else "cliente"

    encontrado = sage_read.find_albaran(kind, args.codigo, args.numero)
    if not encontrado:
        print(f"No se encontro ningun albaran de {kind} {args.codigo} con numero {args.numero} en Sage.")
        sys.exit(1)

    print("Albaran encontrado en Sage:")
    for k, v in encontrado.items():
        print(f"  {k}: {v}")

    origen = Path(args.archivo)
    if not origen.exists():
        print(f"No existe el fichero de prueba: {origen}")
        sys.exit(1)

    import config
    destino_dir = config.STORAGE_DIR / str(encontrado["EjercicioAlbaran"])
    destino = destino_dir / f"PRUEBA_{origen.name}"

    req = sage_link.LinkRequest(
        kind=kind,
        codigo_tercero=args.codigo,
        ejercicio=encontrado["EjercicioAlbaran"],
        serie=encontrado["SerieAlbaran"],
        numero=encontrado["NumeroAlbaran"],
        file_path=str(destino),
        file_name=destino.name,
    )

    resultado = sage_link.insert_link(req, dry_run=not args.confirmar)

    print("\nFila que se insertaria en LcDOCPdf (o que se acaba de insertar si usaste --confirmar):")
    print(f"  DOCPathExternoLc = {req.file_path}")
    print(f"  CodigoDocumentoLc = {sage_link.CODIGO_DOCUMENTO[kind]}")
    print(f"  {'proveedor' if kind=='proveedor' else 'cliente'} = {args.codigo}")
    print(f"  Ejercicio/Serie/Numero = {req.ejercicio}/{req.serie}/{req.numero}")

    if not args.confirmar:
        print("\n(DRY RUN: no se ha escrito nada en Sage. Repite con --confirmar para hacerlo de verdad.)")
        return

    destino_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(origen, destino)
    print(f"\nEscrito en Sage y fichero copiado a: {destino}")
    print("Comprueba ahora en el cliente de Sage 200 (Centro de informacion del albaran > Documentos) que aparece vinculado.")


def cmd_ventas_analizar(args):
    import ventas_escaneo
    planes = ventas_escaneo.analizar(Path(args.archivo))
    print(f"{len(planes)} albaran(es) detectado(s) en {args.archivo}:\n")
    for p in planes:
        c = p.grupo.codigo
        if p.albaran:
            a = p.albaran
            extra = f" (ya tiene {p.docs_previos} doc. vinculado(s); se anadiria otro)" if p.docs_previos else ""
            print(f"  hojas {p.paginas_txt:<8} {c.texto:<18} cliente {a['CodigoCliente']:<8} -> se vincularia{extra}")
        else:
            print(f"  hojas {p.paginas_txt:<8} {(c.texto if c else 'ilegible'):<18} -> REVISAR: {p.error}")
    print("\n(Solo lectura: no se ha escrito ni movido nada.)")


def cmd_ventas_procesar(args):
    import config
    import ventas_escaneo
    if not config.VENTAS_INBOX_DIR:
        print("Falta VENTAS_INBOX_DIR en .env")
        sys.exit(1)
    db.init_db()
    origen = Path(args.archivo)
    if origen.parent.resolve() != config.VENTAS_INBOX_DIR.resolve():
        # trabajar sobre una copia para no mover el original del usuario
        copia = config.VENTAS_INBOX_DIR / origen.name
        shutil.copy(origen, copia)
        origen = copia
    lote_id = ventas_escaneo.procesar_pdf(origen)
    print(f"Lote #{lote_id} procesado (vinculacion real: {'SI' if config.VENTAS_ACTIVO else 'NO, modo prueba'}).")
    with db.get_conn() as conn:
        for d in conn.execute("SELECT * FROM ventas_docs WHERE lote_id = ?", (lote_id,)):
            print(f"  #{d['id']:<5} hojas {d['paginas']:<8} {d['estado']:<13} {d['file_path']}"
                  + (f"  [{d['error']}]" if d['error'] else ""))


def cmd_ventas_vincular(args):
    import ventas_escaneo
    db.init_db()
    doc = db.get_venta_doc(args.doc_id)
    if not doc or not doc["codigo_cliente"]:
        print("Documento no encontrado o sin albaran asignado.")
        sys.exit(1)
    if doc["estado"] == "linked":
        print("Ya estaba vinculado.")
        return
    ventas_escaneo.vincular_en_sage(args.doc_id)
    print(f"Vinculado {doc['ejercicio']}/{doc['serie']}/{doc['numero']} -> {doc['file_path']}")
    print("Comprueba en Sage 200: Centro de informacion del albaran > Documentos.")


def main():
    parser = argparse.ArgumentParser(description="Administracion de Albaranes Intec")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add-device", help="Da de alta un movil y genera su token")
    p.add_argument("name")
    p.set_defaults(func=cmd_add_device)

    p = sub.add_parser("list-devices", help="Lista los dispositivos dados de alta")
    p.set_defaults(func=cmd_list_devices)

    p = sub.add_parser("revoke-device", help="Revoca un dispositivo (ej. movil perdido)")
    p.add_argument("device_id", type=int)
    p.set_defaults(func=cmd_revoke_device)

    p = sub.add_parser("test-link", help="Prueba controlada de vinculacion real en Sage")
    p.add_argument("--tipo", choices=["compra", "venta"], required=True)
    p.add_argument("--codigo", required=True, help="CodigoProveedor o CodigoCliente en Sage")
    p.add_argument("--numero", required=True, help="NumeroAlbaran en Sage")
    p.add_argument("--archivo", required=True, help="Ruta local de un fichero de prueba a vincular")
    p.add_argument("--confirmar", action="store_true", help="Ejecuta el INSERT real (si no, es un dry-run)")
    p.set_defaults(func=cmd_test_link)

    p = sub.add_parser("ventas-analizar", help="Lee un PDF de albaranes de venta sin escribir nada")
    p.add_argument("archivo")
    p.set_defaults(func=cmd_ventas_analizar)

    p = sub.add_parser("ventas-procesar", help="Procesa un PDF de albaranes de venta ahora")
    p.add_argument("archivo")
    p.set_defaults(func=cmd_ventas_procesar)

    p = sub.add_parser("ventas-vincular", help="Vincula en Sage un documento de venta del panel")
    p.add_argument("doc_id", type=int)
    p.set_defaults(func=cmd_ventas_vincular)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
