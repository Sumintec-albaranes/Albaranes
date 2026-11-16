"""Lectura del codigo de barras de los albaranes de venta escaneados.

Sage imprime bajo la cabecera de cada hoja del albaran de venta un Code128
con el texto "Ejercicio/Serie/Numero" (ej. "2026/CRE/19228"). Ese texto es
la clave exacta de CabeceraAlbaranCliente, asi que no hace falta OCR.

Los escaneos reales traen rayas verticales (cristal del alimentador sucio)
que cruzan las barras, y la lectura directa de la pagina entera falla casi
siempre. Lo que funciona (probado con el lote PRUEBA 02-11-26: 6 de 7 hojas
frente a 1 de 7 con lectura directa) es recortar la zona del codigo y leerla
franja a franja con varios umbrales: basta con que UNA linea horizontal
atraviese el codigo sin pasar por una raya. El Code128 lleva digito de
control, asi que una mala lectura da "ilegible", no un numero equivocado.
"""

import re
from dataclasses import dataclass

import pypdfium2 as pdfium
import zxingcpp
from PIL import Image, ImageOps

PATRON = re.compile(r"^(\d{4})/([A-Z0-9]{1,10})/(\d{1,9})$")

# Zona de la hoja (fracciones del ancho/alto) donde Sage imprime el codigo,
# con margen de sobra por si la hoja entra desplazada.
ZONA = (0.0, 0.12, 0.65, 0.35)  # izq, arriba, der, abajo

RENDER_DPI = 300


@dataclass
class Codigo:
    texto: str
    ejercicio: int
    serie: str
    numero: int


@dataclass
class LecturaPagina:
    indice: int  # 0-based
    codigo: Codigo | None
    girada_180: bool = False


def _parse(texto: str) -> Codigo | None:
    m = PATRON.match(texto.strip())
    if not m:
        return None
    return Codigo(texto=texto.strip(), ejercicio=int(m.group(1)), serie=m.group(2), numero=int(m.group(3)))


def _leer(img: Image.Image) -> Codigo | None:
    for res in zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.Code128, try_rotate=False):
        codigo = _parse(res.text)
        if codigo:
            return codigo
    return None


def _leer_zona(zona: Image.Image) -> Codigo | None:
    # 1) intento rapido con la zona entera
    codigo = _leer(ImageOps.expand(zona, border=40, fill=255))
    if codigo:
        return codigo
    # 2) franja a franja, con varios umbrales de blanco/negro
    alto_franja, paso = 8, 6
    for y in range(0, zona.height - alto_franja, paso):
        franja = zona.crop((0, y, zona.width, y + alto_franja)).resize((zona.width, 60))
        for umbral in (100, 140, 180):
            bn = franja.point(lambda v, t=umbral: 255 if v > t else 0)
            codigo = _leer(ImageOps.expand(bn, border=40, fill=255))
            if codigo:
                return codigo
    return None


def _zona(img: Image.Image) -> Image.Image:
    w, h = img.size
    l, t, r, b = ZONA
    return img.crop((int(w * l), int(h * t), int(w * r), int(h * b)))


def leer_pagina(img: Image.Image) -> tuple[Codigo | None, bool]:
    """Devuelve (codigo, girada_180). Prueba tambien la hoja boca abajo y
    pequenas inclinaciones."""
    img = img.convert("L")
    for girada in (False, True):
        base = img.rotate(180) if girada else img
        zona = _zona(base)
        for angulo in (0, -0.8, 0.8):
            z = zona.rotate(angulo, resample=Image.BICUBIC, fillcolor=255) if angulo else zona
            codigo = _leer_zona(z)
            if codigo:
                return codigo, girada
    return None, False


def renderizar(pdf: pdfium.PdfDocument, indice: int, dpi: int = RENDER_DPI) -> Image.Image:
    return pdf[indice].render(scale=dpi / 72).to_pil()


def leer_pdf(ruta: str) -> list[LecturaPagina]:
    pdf = pdfium.PdfDocument(ruta)
    try:
        resultado = []
        for i in range(len(pdf)):
            codigo, girada = leer_pagina(renderizar(pdf, i))
            resultado.append(LecturaPagina(indice=i, codigo=codigo, girada_180=girada))
        return resultado
    finally:
        pdf.close()


@dataclass
class Grupo:
    paginas: list[int]  # indices 0-based
    codigo: Codigo | None
    giradas: list[int]  # indices que hay que girar 180 al guardar


def agrupar(lecturas: list[LecturaPagina]) -> list[Grupo]:
    """Junta hojas consecutivas con el mismo codigo (albaranes de varias
    hojas: Sage imprime el codigo en todas). Una hoja ilegible se une al
    albaran solo si la hoja anterior Y la siguiente tienen ese mismo codigo;
    si no, queda sola para revision manual."""
    codigos = [l.codigo.texto if l.codigo else None for l in lecturas]

    # rellenar huecos ilegibles encajados entre dos hojas del mismo albaran
    rellenos = list(codigos)
    i = 0
    while i < len(rellenos):
        if rellenos[i] is None:
            j = i
            while j < len(rellenos) and rellenos[j] is None:
                j += 1
            antes = rellenos[i - 1] if i > 0 else None
            despues = rellenos[j] if j < len(rellenos) else None
            if antes and antes == despues:
                for k in range(i, j):
                    rellenos[k] = antes
            i = j
        else:
            i += 1

    grupos: list[Grupo] = []
    for lec, clave in zip(lecturas, rellenos):
        girar = [lec.indice] if lec.girada_180 else []
        if clave is not None and grupos and grupos[-1].codigo and grupos[-1].codigo.texto == clave:
            grupos[-1].paginas.append(lec.indice)
            grupos[-1].giradas += girar
            continue
        codigo = lec.codigo if lec.codigo else (_parse(clave) if clave else None)
        grupos.append(Grupo(paginas=[lec.indice], codigo=codigo, giradas=girar))
    return grupos
