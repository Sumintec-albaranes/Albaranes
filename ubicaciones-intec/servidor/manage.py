"""CLI de administracion:

  python manage.py add-device "PDA Almacen 1"
  python manage.py list-devices
  python manage.py revoke-device 3
  python manage.py historial [--articulo 0410001284] [--limite 50]
  python manage.py check-sage

  # Carga masiva (sin --confirmar solo SIMULA y deja un informe CSV en data/)
  python manage.py cargar-desde-stock [--confirmar] [--crear] [--sobrescribir]
  python manage.py cargar-csv ubicaciones.csv [--confirmar] [--crear] [--sobrescribir]
"""

import argparse

import auth
import db
import sage


def cmd_add_device(args):
    token = auth.generate_token()
    device_id = db.insert_device(args.name, auth.hash_token(token))
    print(f"Dispositivo #{device_id} '{args.name}' creado.")
    print(f"Clave de acceso (copiar en Ajustes de la app; no se volvera a mostrar):\n\n  {token}\n")


def cmd_list_devices(args):
    for d in db.list_devices():
        estado = "REVOCADO" if d["revoked_at"] else "activo"
        print(f"#{d['id']:<4} {d['name']:<28} {estado:<10} creado {d['created_at']}")


def cmd_revoke_device(args):
    db.revoke_device(args.device_id)
    print(f"Dispositivo #{args.device_id} revocado.")


def cmd_historial(args):
    for h in reversed(db.list_historial(codigo_articulo=args.articulo, limit=args.limite)):
        hueco = "principal " if h["hueco"] == 1 else "secundaria"
        creada = " (ubicacion creada)" if h["ubicacion_creada"] else ""
        print(f"{h['fecha']}  {h['codigo_articulo']:<14} {hueco} {h['anterior'] or '-':>12} -> "
              f"{h['nueva'] or '-':<12}{creada}  [{h['operario'] or '?'} / {h['dispositivo']}]")


def cmd_check_sage(args):
    sage.ping()
    print("Conexion con Sage OK.")
    arts = sage.buscar_articulos(args.articulo) if args.articulo else []
    for a in arts[:5]:
        print(f"  {a['codigo']:<14} {a['descripcion'][:50]:<50} ubic: {a['ubicacion'] or '-'} / {a['ubicacion2'] or '-'}")


def _carga(propuestas, args, prefijo, etiqueta):
    import carga
    print(f"{len(propuestas)} propuestas leidas. Comparando con Sage...")
    plan = carga.planificar(propuestas, sobrescribir=args.sobrescribir, crear=args.crear)
    for estado, n in sorted(carga.resumen(plan).items()):
        print(f"  {estado:<32} {n:>7}")
    informe = carga.guardar_informe(plan, prefijo)
    print(f"Informe detallado: {informe}")
    a_aplicar = sum(1 for p in plan if p["estado"].startswith("aplicar"))
    if not args.confirmar:
        print(f"\nSIMULACION: no se ha escrito nada en Sage. Se aplicarian {a_aplicar} cambios."
              "\nRevisa el informe y repite con --confirmar para escribirlos.")
        return
    print(f"\nEscribiendo {a_aplicar} cambios en Sage...")
    hechas = carga.aplicar(plan, etiqueta=etiqueta)
    informe = carga.guardar_informe(plan, prefijo + "_resultado")
    print(f"Hecho: {hechas} articulos actualizados. Resultado: {informe}")


def cmd_cargar_stock(args):
    import carga
    _carga(carga.desde_stock(), args, "carga_stock", "desde stock")


def cmd_cargar_csv(args):
    import carga
    _carga(carga.desde_csv(args.fichero), args, "carga_csv", f"csv {args.fichero}")


def main():
    db.init_db()
    p = argparse.ArgumentParser(description="Administracion de Ubicaciones Intec")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("add-device"); s.add_argument("name"); s.set_defaults(fn=cmd_add_device)
    s = sub.add_parser("list-devices"); s.set_defaults(fn=cmd_list_devices)
    s = sub.add_parser("revoke-device"); s.add_argument("device_id", type=int); s.set_defaults(fn=cmd_revoke_device)
    s = sub.add_parser("historial"); s.add_argument("--articulo"); s.add_argument("--limite", type=int, default=50)
    s.set_defaults(fn=cmd_historial)
    s = sub.add_parser("check-sage"); s.add_argument("--articulo"); s.set_defaults(fn=cmd_check_sage)

    for nombre, fn in (("cargar-desde-stock", cmd_cargar_stock), ("cargar-csv", cmd_cargar_csv)):
        s = sub.add_parser(nombre)
        if nombre == "cargar-csv":
            s.add_argument("fichero", help="CSV: codigo;ubicacion[;ubicacion2]")
        s.add_argument("--confirmar", action="store_true", help="escribir de verdad en Sage (sin esto, solo simula)")
        s.add_argument("--sobrescribir", action="store_true", help="pisar ubicaciones ya rellenas con otro valor")
        s.add_argument("--crear", action="store_true", help="dar de alta ubicaciones nuevas de 8 o 10 numeros")
        s.set_defaults(fn=fn)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
