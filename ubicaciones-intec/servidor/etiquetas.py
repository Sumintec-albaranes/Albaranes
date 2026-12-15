"""Etiquetas de articulo para la Zebra ZD421 (ZPL nativo).

Rollo de 108 mm con 3 etiquetas de 33 x 11 mm por fila (1,5 mm de margen a
cada lado y 3 mm entre etiquetas). Cada etiqueta lleva ya impreso el logo
"intec" en vertical a la izquierda; se imprime a su derecha:

    +------+---------------------------+
    | i    | DESCRIPCION DEL ARTICULO  |   2 lineas
    | n    | QUE PUEDE OCUPAR DOS      |
    | t    |  ||| |||| | ||| || ||||   |   codigo de barras
    | e    |       8423552007976       |   numero legible
    +------+---------------------------+

Para ZPL una "etiqueta" es la fila entera (las 3). Las filas identicas
consecutivas se mandan una vez con ^PQ (copias).

El codigo de barras lo dibuja la propia impresora (^BC / ^BE). Aqui se
codifica igualmente para (1) saber el ancho exacto y elegir el grosor de
barra que cabe y (2) dibujar la vista previa en la app identica a lo que
saldra. En Code 128 se fuerzan los subconjuntos (>; >: >5 >6) para que la
impresora use exactamente la misma codificacion que la vista previa.

Medidas y ajustes en config.py (variables ETIQUETAS_* del .env).
"""

import math
import re
import socket
from pathlib import Path

import config


class ErrorEtiqueta(Exception):
    def __init__(self, codigo: str, mensaje: str, status: int = 422):
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje
        self.status = status


MAX_ETIQUETAS = 900          # por trabajo
MAX_ARTICULOS = 100

# --------------------------------------------------------------- Code 128 --
_C128 = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 "
    "221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 "
    "221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 "
    "212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 "
    "231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 "
    "231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
    "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 "
    "112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
    "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
    "214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 "
    "114131 311141 411131 211412 211214 211232 2331112"
).split()
_START_B, _START_C, _CODE_B, _CODE_C, _STOP = 104, 105, 100, 99, 106


def _anchos_a_modulos(anchos: str) -> str:
    """'2122' -> '1101' ... alternando barra (1) y espacio (0)."""
    out, barra = [], True
    for w in anchos:
        out.append(("1" if barra else "0") * int(w))
        barra = not barra
    return "".join(out)


def _segmentos_128(texto: str) -> list[tuple[str, str]]:
    """Divide en tramos B (texto) y C (parejas de digitos). Usa C en
    tramos de 4 o mas digitos (o todo el texto si es numerico)."""
    if texto.isdigit() and len(texto) >= 2:
        if len(texto) % 2 == 0:
            return [("C", texto)]
        return [("C", texto[:-1]), ("B", texto[-1])]
    segs: list[list] = []
    i = 0
    while i < len(texto):
        j = i
        while j < len(texto) and texto[j].isdigit():
            j += 1
        run = j - i
        if run >= 4:
            if run % 2:                      # el digito suelto va en B
                _add(segs, "B", texto[i])
                i += 1
            _add(segs, "C", texto[i:j])
            i = j
        else:
            _add(segs, "B", texto[i])
            i += 1
    return [(s, t) for s, t in segs]


def _add(segs, subset, txt):
    if segs and segs[-1][0] == subset:
        segs[-1][1] += txt
    else:
        segs.append([subset, txt])


def code128(texto: str) -> tuple[str, str]:
    """-> (modulos '1101...', datos ZPL para ^BC en modo N)."""
    for ch in texto:
        if not (32 <= ord(ch) <= 126) or ch in "^~":
            raise ErrorEtiqueta("codigo_no_imprimible", f"El código «{texto}» tiene caracteres que no caben en un código de barras.")
    segs = _segmentos_128(texto)
    valores, zpl = [], []
    for n, (subset, txt) in enumerate(segs):
        if n == 0:
            valores.append(_START_C if subset == "C" else _START_B)
            zpl.append(">;" if subset == "C" else ">:")
        else:
            valores.append(_CODE_C if subset == "C" else _CODE_B)
            zpl.append(">5" if subset == "C" else ">6")
        if subset == "C":
            valores += [int(txt[k:k + 2]) for k in range(0, len(txt), 2)]
            zpl.append(txt)
        else:
            valores += [ord(c) - 32 for c in txt]
            zpl.append(txt.replace(">", "><"))
    check = (valores[0] + sum(i * v for i, v in enumerate(valores[1:], start=1))) % 103
    valores += [check, _STOP]
    return "".join(_anchos_a_modulos(_C128[v]) for v in valores), "".join(zpl)


# ----------------------------------------------------------------- EAN-13 --
_EAN_L = ["0001101", "0011001", "0010011", "0111101", "0100011",
          "0110001", "0101111", "0111011", "0110111", "0001011"]
_EAN_R = ["".join("1" if b == "0" else "0" for b in c) for c in _EAN_L]
_EAN_G = [c[::-1] for c in _EAN_R]
_EAN_PARIDAD = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
                "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def ean13_valido(s: str) -> bool:
    if not (len(s) == 13 and s.isdigit()):
        return False
    suma = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(s[:12]))
    return (10 - suma % 10) % 10 == int(s[12])


def ean13(s: str) -> str:
    par = _EAN_PARIDAD[int(s[0])]
    izq = "".join((_EAN_L if p == "L" else _EAN_G)[int(d)] for p, d in zip(par, s[1:7]))
    der = "".join(_EAN_R[int(d)] for d in s[7:13])
    return "101" + izq + "01010" + der + "101"


# ------------------------------------------------------------ geometria --
class Geo:
    """Medidas en puntos de la impresora a partir de los mm de config."""

    def __init__(self):
        self.dpmm = config.ETQ_DPI / 25.4
        self.ancho = config.ETQ_ANCHO_MM
        self.alto = config.ETQ_ALTO_MM
        self.cols = config.ETQ_COLUMNAS
        # el cabezal (104 mm) es mas estrecho que el rollo (108 mm) y el rollo
        # va centrado: x=0 del ZPL esta a (108-104)/2 mm del borde del rollo
        self.desfase = max(0.0, (config.ETQ_ANCHO_ROLLO_MM - config.ETQ_ANCHO_CABEZAL_MM) / 2)

    def d(self, mm: float) -> int:
        return int(round(mm * self.dpmm))

    def mm(self, dots: int) -> float:
        return round(dots / self.dpmm, 3)

    def x_etiqueta(self, col: int) -> float:
        """Borde izquierdo de la etiqueta `col` en mm desde el borde del rollo."""
        return config.ETQ_MARGEN_MM + col * (self.ancho + config.ETQ_SEPARACION_MM)

    # zona imprimible dentro de una etiqueta (mm, relativos a su borde)
    @property
    def x0(self):
        return config.ETQ_ZONA_LOGO_MM

    @property
    def util(self):
        return self.ancho - config.ETQ_ZONA_LOGO_MM - config.ETQ_MARGEN_DCHO_MM


# Disposicion vertical (mm desde el borde superior de la etiqueta)
TXT_Y1, TXT_Y2, TXT_ALTO = 0.45, 2.45, 1.9
BAR_Y, BAR_ALTO = 4.5, 3.8
NUM_Y, NUM_ALTO = 8.6, 1.6
LETRA_ANCHO = config.ETQ_LETRA_ANCHO_MM        # ancho del font 0 (calibrable)
LETRA_ANCHO_MIN = round(LETRA_ANCHO * 0.84, 2)  # si la descripcion no cabe
ZONA_SILENCIO_MM = 1.0       # blanco minimo a cada lado del codigo
MODULO_MAX_MM = 0.34         # grosor de barra maximo (EAN nominal 0,33)
MODULO_AVISO_MM = 0.16       # por debajo, avisar de que puede costar leerlo

# anchura aproximada de cada caracter del font 0 de Zebra, en fracciones del
# ancho de letra (solo para partir la descripcion en dos lineas)
_ESTRECHOS = set(" .,:;'!|iIl1()[]/-")
_ANCHOS = set("MWmw@%&")


def _ancho_txt(s: str, w: float) -> float:
    return sum(w * (0.36 if c in _ESTRECHOS else 0.86 if c in _ANCHOS else 0.6) for c in s)


def _limpiar_txt(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("^", " ").replace("~", " ")).strip()


def partir_descripcion(desc: str, ancho_mm: float, letra_mm: float) -> tuple[list[str], bool]:
    """Parte en 2 lineas por palabras; lo que no cabe se corta.
    -> (lineas, cabe_entera)"""
    limpio = _limpiar_txt(desc)
    palabras = limpio.split(" ")
    lineas, actual = [], ""
    for p in palabras:
        prueba = (actual + " " + p).strip()
        if _ancho_txt(prueba, letra_mm) <= ancho_mm or not actual:
            actual = prueba
        else:
            lineas.append(actual)
            actual = p
    if actual:
        lineas.append(actual)
    lineas = lineas[:2] or [""]
    # palabra suelta mas larga que la linea: cortar a lo que quepa
    out = []
    for ln in lineas:
        while ln and _ancho_txt(ln, letra_mm) > ancho_mm:
            ln = ln[:-1]
        out.append(ln.rstrip())
    return out, " ".join(out) == limpio


# ------------------------------------------------------ elegir el codigo --
SIMBOLOGIAS = ("auto", "articulo", "ean")


def elegir_codigo(art: dict, modo: str) -> tuple[str, str, str]:
    """-> (simbologia 'EAN-13' | 'Code 128', valor, aviso)."""
    ean = (art.get("ean") or "").strip()
    codigo = art["codigo"]
    if modo == "articulo":
        return "Code 128", codigo, ""
    if ean13_valido(ean):
        return "EAN-13", ean, ""
    if modo == "ean":
        if ean:
            return "Code 128", ean, "El EAN no es un EAN-13 válido: se imprime como Code 128."
        return "Code 128", codigo, "No tiene EAN: se imprime el código de artículo."
    return "Code 128", codigo, ""


def preparar_etiqueta(art: dict, modo: str, geo: Geo | None = None) -> dict:
    """Calcula todo lo que lleva una etiqueta (posiciones en mm relativas a
    la etiqueta). Sirve para la vista previa y para generar el ZPL."""
    geo = geo or Geo()
    simb, valor, aviso = elegir_codigo(art, modo)
    if simb == "EAN-13":
        modulos, datos_zpl = ean13(valor), valor[:12]
    else:
        modulos, datos_zpl = code128(valor)

    util_d = geo.d(geo.util)
    hueco_d = util_d - 2 * geo.d(ZONA_SILENCIO_MM)
    m = min(hueco_d // len(modulos), max(1, int(MODULO_MAX_MM * geo.dpmm)))
    if m < 1:
        raise ErrorEtiqueta("no_cabe", f"El código {valor} es demasiado largo para la etiqueta.")
    modulo_mm = geo.mm(m)
    if modulo_mm < MODULO_AVISO_MM:
        consejo = ""
        if simb == "Code 128" and ean13_valido((art.get("ean") or "").strip()):
            consejo = " Imprímelo con el EAN (modo Automático)."
        elif simb == "Code 128":
            consejo = " Este artículo no tiene EAN-13."
        aviso = (aviso + " " if aviso else "") + (
            f"Código muy largo para la etiqueta (barra de {modulo_mm:.2f} mm): puede costar leerlo.{consejo}")
    ancho_bar_d = len(modulos) * m
    bar_x_d = geo.d(geo.x0) + (util_d - ancho_bar_d) // 2

    letra_alto, letra_ancho = TXT_ALTO, LETRA_ANCHO
    lineas, entera = partir_descripcion(art.get("descripcion", ""), geo.util, letra_ancho)
    if not entera:                     # no cabe: letra algo mas estrecha
        letra_ancho = LETRA_ANCHO_MIN
        lineas, _ = partir_descripcion(art.get("descripcion", ""), geo.util, letra_ancho)

    return {
        "codigo": art["codigo"],
        "descripcion": art.get("descripcion", ""),
        "simbologia": simb,
        "valor": valor,
        "aviso": aviso,
        "modulo_mm": modulo_mm,
        "_zpl_datos": datos_zpl,
        "_m": m,
        "vista": {
            "ancho": geo.ancho, "alto": geo.alto, "zona_logo": geo.x0,
            "texto": [{"x": geo.x0, "y": y, "alto": letra_alto, "ancho_letra": letra_ancho, "texto": t}
                      for y, t in zip((TXT_Y1, TXT_Y2), lineas)],
            "barras": {"x": geo.mm(bar_x_d), "y": BAR_Y, "alto": BAR_ALTO, "modulo": modulo_mm, "modulos": modulos},
            "numero": {"x": geo.x0, "ancho": geo.util, "y": NUM_Y, "alto": NUM_ALTO, "texto": valor},
        },
    }


# -------------------------------------------------------------------- ZPL --
def _zpl_etiqueta(et: dict, col: int, geo: Geo) -> str:
    ox = geo.x_etiqueta(col) - geo.desfase + config.ETQ_AJUSTE_X_MM   # mm sobre el cabezal
    v = et["vista"]
    out = []
    for t in v["texto"]:
        if t["texto"]:
            out.append(f"^FO{geo.d(ox + t['x'])},{geo.d(t['y'])}"
                       f"^A0N,{geo.d(t['alto'])},{geo.d(t['ancho_letra'])}^FD{t['texto']}^FS")
    b = v["barras"]
    alto_b = geo.d(b["alto"])
    if et["simbologia"] == "EAN-13":
        cod = f"^BEN,{alto_b},N,N"
    else:
        cod = f"^BCN,{alto_b},N,N,N,N"
    out.append(f"^FO{geo.d(ox + b['x'])},{geo.d(b['y'])}^BY{et['_m']}{cod}^FD{et['_zpl_datos']}^FS")
    n = v["numero"]
    out.append(f"^FO{geo.d(ox + n['x'])},{geo.d(n['y'])}^A0N,{geo.d(n['alto'])},{geo.d(n['alto'] * 0.85)}"
               f"^FB{geo.d(n['ancho'])},1,0,C^FD{n['texto']}^FS")
    return "\n".join(out)


def _zpl_fila(fila: tuple, por_id: dict, copias: int, geo: Geo) -> str:
    cab = [
        "^XA", "^CI28",
        f"^PW{geo.d(config.ETQ_ANCHO_CABEZAL_MM)}",
        f"^LL{geo.d(geo.alto)}",
        "^LH0,0",
        f"^LT{max(-120, min(120, geo.d(config.ETQ_AJUSTE_Y_MM)))}",
        "^POI" if config.ETQ_INVERTIDA else "^PON",
        f"^PR{config.ETQ_VELOCIDAD}",
    ]
    if config.ETQ_OSCURIDAD:
        cab.append(f"~SD{config.ETQ_OSCURIDAD:02d}")
    cuerpo = [_zpl_etiqueta(por_id[eid], col, geo) for col, eid in enumerate(fila) if eid is not None]
    return "\n".join(cab + cuerpo + [f"^PQ{copias},0,1,Y", "^XZ"])


def preparar_trabajo(items: list[dict], articulos: dict[str, dict], modo: str) -> dict:
    """items: [{codigo, cantidad}] en el orden en que se quieren imprimir.
    articulos: codigo -> {codigo, descripcion, ean} leidos de Sage."""
    if modo not in SIMBOLOGIAS:
        modo = "auto"
    geo = Geo()
    etiquetas, secuencia, faltan = [], [], []
    por_id = {}
    for it in items:
        art = articulos.get(it["codigo"])
        if not art:
            faltan.append(it["codigo"])
            continue
        et = preparar_etiqueta(art, modo, geo)
        et["cantidad"] = it["cantidad"]
        eid = len(etiquetas)
        etiquetas.append(et)
        por_id[eid] = et
        secuencia += [eid] * it["cantidad"]

    total = len(secuencia)
    if total > MAX_ETIQUETAS:
        raise ErrorEtiqueta("demasiadas", f"Máximo {MAX_ETIQUETAS} etiquetas por impresión.")
    filas = [tuple(secuencia[i:i + geo.cols]) for i in range(0, total, geo.cols)]
    if filas and len(filas[-1]) < geo.cols:
        filas[-1] = filas[-1] + (None,) * (geo.cols - len(filas[-1]))

    bloques = []                       # filas identicas seguidas -> ^PQ
    for f in filas:
        if bloques and bloques[-1][0] == f:
            bloques[-1][1] += 1
        else:
            bloques.append([f, 1])
    zpl = "\n".join(_zpl_fila(f, por_id, n, geo) for f, n in bloques)

    for et in etiquetas:
        et.pop("_zpl_datos", None)
        et.pop("_m", None)
    return {
        "etiquetas": etiquetas,
        "no_encontrados": faltan,
        "total": total,
        "filas": len(filas),
        "en_blanco": len(filas) * geo.cols - total,
        "columnas": geo.cols,
        "dpi": config.ETQ_DPI,
        "impresora": bool(config.ETQ_IMPRESORA),
        "zpl": zpl,
    }


# ----------------------------------------------------------------- enviar --
_IP = re.compile(r"^(?:tcp:)?([\w.-]+?)(?::(\d+))?$")


def enviar(zpl: str) -> str:
    """Manda el ZPL a la impresora configurada en ETIQUETAS_IMPRESORA:
      ZEBRA                 -> impresora de Windows del servidor (nuestro caso; reenvia a \\\\ALM4\\Z_ENTRADAS)
      \\\\PC-ALMACEN\\ZEBRA    -> USB en un PC, compartida en red
      192.168.1.50          -> red, puerto 9100 (ZD421 con tarjeta de red)
      tcp:zebra-almacen:9100
      archivo:C:\\ruta\\salida.zpl   -> para pruebas
    """
    dest = config.ETQ_IMPRESORA.strip()
    if not dest:
        raise ErrorEtiqueta("impresora_no_configurada",
                            "No hay impresora de etiquetas configurada en el servidor (ETIQUETAS_IMPRESORA).", 503)
    datos = zpl.encode("utf-8")
    if dest.lower().startswith("archivo:"):
        ruta = Path(dest[8:])
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(datos)
        return f"fichero {ruta}"

    es_red = dest.lower().startswith("tcp:") or re.match(r"^\d{1,3}(\.\d{1,3}){3}(:\d+)?$", dest)
    if es_red:
        host, puerto = _IP.match(dest).groups()
        try:
            with socket.create_connection((host, int(puerto or 9100)), timeout=6) as s:
                s.sendall(datos)
        except OSError as e:
            raise ErrorEtiqueta("impresora_no_responde",
                                f"La impresora {host} no responde. ¿Está encendida y en red? ({e})", 502)
        return f"red {host}"

    if dest.startswith("\\\\"):
        return _enviar_compartida(dest, datos)

    try:
        import win32print  # pywin32, solo Windows
    except ImportError:
        raise ErrorEtiqueta("impresora_no_configurada", "Falta pywin32 para imprimir en una impresora de Windows.", 503)
    try:
        h = win32print.OpenPrinter(dest)
    except Exception as e:  # noqa: BLE001 - pywintypes.error
        raise ErrorEtiqueta("impresora_no_responde", f"No encuentro la impresora de Windows «{dest}» ({e}).", 502)
    try:
        win32print.StartDocPrinter(h, 1, ("Etiquetas Ubicaciones Intec", None, "RAW"))
        try:
            win32print.StartPagePrinter(h)
            win32print.WritePrinter(h, datos)
            win32print.EndPagePrinter(h)
        finally:
            win32print.EndDocPrinter(h)
    finally:
        win32print.ClosePrinter(h)
    return f"windows {dest}"


_conectado: set[str] = set()


def _autenticar_equipo(equipo: str):
    """Abre la sesion SMB con el PC de la impresora usando credenciales
    explicitas (ETIQUETAS_USUARIO/_PASSWORD). Igual que en el backend de
    albaranes: desde un servicio, `net use` no es fiable; la API si."""
    if not config.ETQ_USUARIO or equipo in _conectado:
        return
    import win32wnet  # pywin32
    try:
        win32wnet.WNetAddConnection2(0, None, f"\\\\{equipo}\\IPC$", None,
                                     config.ETQ_USUARIO, config.ETQ_PASSWORD, 0)
    except Exception as e:  # noqa: BLE001 - ya conectado, etc.
        import logging
        logging.getLogger("etiquetas").warning("Conexion a \\\\%s: %s", equipo, e)
    _conectado.add(equipo)


def _enviar_compartida(dest: str, datos: bytes) -> str:
    """Impresora USB de un PC, compartida en red (\\\\PC\\ZEBRA). Se escribe el
    ZPL tal cual en el recurso compartido, como un `copy /b fichero \\\\PC\\ZEBRA`:
    el PC lo encola en RAW y la Zebra lo interpreta. No hace falta instalar
    driver en el servidor."""
    equipo = dest.lstrip("\\").split("\\", 1)[0]
    _autenticar_equipo(equipo)
    try:
        with open(dest, "wb") as f:
            f.write(datos)
        return f"compartida {dest}"
    except OSError as e:
        err = e
    # alternativa: a traves del spooler de Windows
    try:
        import win32print
        h = win32print.OpenPrinter(dest)
        try:
            win32print.StartDocPrinter(h, 1, ("Etiquetas Ubicaciones Intec", None, "RAW"))
            try:
                win32print.WritePrinter(h, datos)
            finally:
                win32print.EndDocPrinter(h)
        finally:
            win32print.ClosePrinter(h)
        return f"compartida (spooler) {dest}"
    except Exception:  # noqa: BLE001
        pass
    acceso = getattr(err, "winerror", None) in (5, 1326, 1244) or isinstance(err, PermissionError)
    raise ErrorEtiqueta(
        "impresora_no_responde",
        f"No se puede imprimir en {dest}: "
        + ("acceso denegado (revisa ETIQUETAS_USUARIO o la cuenta del servicio)." if acceso
           else f"¿está encendido el PC {equipo} y la impresora compartida? ({err})"),
        502,
    )


def zpl_calibrado() -> str:
    """Fila de prueba: marco de cada etiqueta y zona del logo, para ajustar
    ETIQUETAS_AJUSTE_X_MM / _Y_MM y ETIQUETAS_ZONA_LOGO_MM."""
    geo = Geo()
    cab = ["^XA", "^CI28", f"^PW{geo.d(config.ETQ_ANCHO_CABEZAL_MM)}", f"^LL{geo.d(geo.alto)}", "^LH0,0",
           f"^LT{max(-120, min(120, geo.d(config.ETQ_AJUSTE_Y_MM)))}",
           "^POI" if config.ETQ_INVERTIDA else "^PON"]
    out = []
    for col in range(geo.cols):
        ox = geo.x_etiqueta(col) - geo.desfase + config.ETQ_AJUSTE_X_MM
        # marco 0,5 mm hacia dentro del borde de la etiqueta
        out.append(f"^FO{geo.d(ox + 0.5)},{geo.d(0.5)}^GB{geo.d(geo.ancho - 1)},{geo.d(geo.alto - 1)},2^FS")
        # linea donde empieza la zona imprimible (tras el logo)
        out.append(f"^FO{geo.d(ox + geo.x0)},{geo.d(0.5)}^GB2,{geo.d(geo.alto - 1)},2^FS")
        out.append(f"^FO{geo.d(ox + geo.x0 + 1)},{geo.d(3.5)}^A0N,{geo.d(2.4)},{geo.d(2.0)}^FDPRUEBA {col + 1}^FS")
    return "\n".join(cab + out + ["^PQ1,0,1,Y", "^XZ"])
