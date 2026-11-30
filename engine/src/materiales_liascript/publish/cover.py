"""Portada y pie de página de lo generado con liaex (PDF y ePub) y datos de la web.

La portada del PDF LaTeX (``fpvirtual.latex``) es la referencia: página A4
blanca, línea naranja a la izquierda con un punto, logo del Campus Digital FP
centrado arriba y, debajo, el módulo en mayúsculas, la unidad en naranja, el
autor y la fecha de publicación. Aquí se dibuja igual en SVG (medidas en mm,
las mismas de la plantilla) y se convierte con ``rsvg-convert`` (imagen de
Pandoc) en:

- **PDF (liaex)**: una página PDF vectorial que se antepone al PDF de liaex,
  cuyo pie (Chromium) lleva la unidad, la fecha de publicación y la página.
- **ePub (liaex)**: la imagen de portada (PNG) del libro. Un ePub no tiene
  páginas fijas ni pies: la fecha va en la portada y en la descripción.

La web (Pandoc) usa los mismos datos en su propia portada HTML (``web.html``).
"""

from __future__ import annotations

import base64
import html
import io
import re
from dataclasses import dataclass
from pathlib import Path

#: Colores de ``fpvirtual.latex`` (fpv-orange, fpv-darkgray, fpv-midgray).
NARANJA = "#F3970D"
GRIS_OSCURO = "#434343"
GRIS_MEDIO = "#808080"
FUENTE = "Source Sans 3"

#: fontconfig para rsvg-convert en la imagen de Pandoc: sin fuentes del
#: sistema, usa la Source Sans 3 de TeX Live (la de la plantilla).
FONTS_CONF = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>/opt/texlive/texdir/texmf-dist/fonts/opentype/adobe/sourcesans</dir>
  <dir>/usr/share/fonts</dir>
  <cachedir>/tmp/liamat-fontconfig</cachedir>
</fontconfig>
"""

_PT = 25.4 / 72  # mm por punto


@dataclass(frozen=True)
class Cover:
    """Datos de la portada.

    ``title`` es el módulo (o la unidad, si no hay módulo) y ``subtitle`` la
    unidad cuando el título es el módulo, como en el PDF LaTeX.
    """

    title: str
    subtitle: str | None
    author: str | None
    date: str
    #: La unidad (título del material), para el pie del PDF y el ePub.
    unit: str


def material_header(text: str) -> tuple[str | None, str | None]:
    """``(título, autor)`` del material.

    El título es el del primer ``# `` (como el lector LiaScript) o, si no hay,
    el ``title:`` de la cabecera; el autor, el ``author:`` de la cabecera
    (comentario HTML inicial).
    """
    header = ""
    match = re.match(r"\s*<!--(.*?)-->", text, re.DOTALL)
    if match:
        header = match.group(1)
        text = text[match.end() :]
    heading = re.search(r"^#\s+(.+?)\s*#*\s*$", text, re.MULTILINE)
    title = heading.group(1).strip() if heading else _header_value(header, "title")
    return title, _header_value(header, "author")


def _header_value(header: str, key: str) -> str | None:
    match = re.search(rf"^\s*{key}\s*:\s*(.+?)\s*$", header, re.MULTILINE)
    return match.group(1) if match else None


def make_cover(unit: str, module: str | None, author: str | None, date: str) -> Cover:
    """Portada con el módulo como título y la unidad como subtítulo (o solo la unidad)."""
    module = (module or "").strip() or None
    return Cover(
        title=module or unit,
        subtitle=unit if module else None,
        author=(author or "").strip() or None,
        date=date,
        unit=unit,
    )


# -- SVG -----------------------------------------------------------------------

#: Anchura aproximada (en em) de los caracteres de Source Sans 3, para partir
#: las líneas: el SVG no reparte texto solo.
_ANCHOS = {
    " ": 0.2,
    "—": 1.0,
    "–": 0.5,  # noqa: RUF001 - la raya media es un carácter más
    ".": 0.25,
    ",": 0.25,
    ":": 0.25,
    ";": 0.25,
    "i": 0.25,
    "l": 0.25,
    "j": 0.25,
    "I": 0.27,
    "f": 0.3,
    "t": 0.33,
    "r": 0.33,
    "m": 0.82,
    "w": 0.72,
    "M": 0.85,
    "W": 0.9,
}


def _ancho(texto: str, tam: float) -> float:
    total = 0.0
    for c in texto:
        if c in _ANCHOS:
            total += _ANCHOS[c]
        elif c.isupper():
            total += 0.6
        elif c.isdigit():
            total += 0.5
        else:
            total += 0.49
    return total * tam


def wrap(texto: str, tam: float, ancho: float) -> list[str]:
    """Parte ``texto`` en líneas que caben en ``ancho`` (mm) con letra de ``tam`` mm."""
    lineas: list[str] = []
    actual = ""
    for palabra in texto.split():
        prueba = f"{actual} {palabra}".strip()
        if actual and _ancho(prueba, tam) > ancho:
            lineas.append(actual)
            actual = palabra
        else:
            actual = prueba
    if actual:
        lineas.append(actual)
    return lineas or [""]


def cover_svg(cover: Cover, logo_png: bytes) -> str:
    """Portada A4 en SVG (unidades: mm), con el logo incrustado."""
    x, ancho = 45.0, 140.0
    y = 135.0
    partes: list[str] = []

    def bloque(texto: str, pt: float, interlineado: float, color: str, peso: int = 400) -> None:
        nonlocal y
        tam = pt * _PT
        for linea in wrap(texto, tam, ancho):
            y += interlineado * _PT
            partes.append(
                f'<text x="{x}" y="{y - (interlineado - pt) * _PT:.2f}" font-size="{tam:.2f}" '
                f'font-weight="{peso}" fill="{color}">{html.escape(linea)}</text>'
            )

    bloque(cover.title.upper(), 30, 36, GRIS_OSCURO, 600)
    if cover.subtitle:
        y += 8
        bloque(cover.subtitle, 20, 25, NARANJA)
    if cover.author:
        y += 14
        bloque(cover.author, 14, 18, GRIS_OSCURO)
    y += 3
    bloque(cover.date, 12, 16, GRIS_MEDIO)

    logo = base64.b64encode(logo_png).decode("ascii")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'width="210mm" height="297mm" viewBox="0 0 210 297">'
        '<rect width="210" height="297" fill="#fff"/>'
        f'<line x1="10.67" y1="0" x2="10.67" y2="297" stroke="{NARANJA}" stroke-width="1.06"/>'
        f'<circle cx="10.67" cy="58.92" r="1.65" fill="{NARANJA}"/>'
        f'<image x="67.5" y="30" width="85" height="85" xlink:href="data:image/png;base64,{logo}"/>'
        f'<g font-family="{FUENTE}, sans-serif">{"".join(partes)}</g>'
        "</svg>"
    )


def logo_png(theme_dir: Path) -> bytes:
    """Logo de la plantilla (``fpvirtual/logo-cdfp.png``)."""
    return (theme_dir / "fpvirtual" / "logo-cdfp.png").read_bytes()


# -- PDF y ePub de liaex -------------------------------------------------------


def pdf_footer_args(cover: Cover) -> list[str]:
    """Opciones de liaex para el pie de cada página del PDF (Chromium).

    Unidad a la izquierda, fecha de publicación en el centro y número de
    página a la derecha; sin cabecera (la de Chromium pondría la URL).
    """
    pie = (
        '<div style="box-sizing:border-box;width:100%;margin:0 12mm;padding-top:2mm;'
        "border-top:0.5px solid #ccc;display:flex;justify-content:space-between;gap:6mm;"
        f"font-family:'{FUENTE}',sans-serif;font-size:8px;color:{GRIS_MEDIO}\">"
        f"<span>{html.escape(cover.unit)}</span>"
        f"<span>Publicado el {html.escape(cover.date)}</span>"
        '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span>'
        "</div>"
    )
    return [
        "--pdf-displayHeaderFooter",
        "--pdf-headerTemplate",
        "<span></span>",
        "--pdf-footerTemplate",
        pie,
        "--pdf-margin-top",
        "12mm",
        "--pdf-margin-bottom",
        "18mm",
    ]


def epub_args(cover: Cover, cover_path: str | None, publisher: str | None = None) -> list[str]:
    """Opciones de liaex para el ePub: portada (si la hay), título, autor,
    editorial, idioma y fecha de publicación (en la descripción)."""
    titulo = cover.unit if not cover.subtitle else f"{cover.title} — {cover.unit}"
    args = ["--epub-cover", cover_path] if cover_path else []
    args += [
        "--epub-title",
        titulo,
        "--epub-language",
        "es",
        "--epub-toc-title",
        "Índice",
        "--epub-description",
        f"Publicado el {cover.date}",
    ]
    if cover.author:
        args += ["--epub-author", cover.author]
    if publisher:
        args += ["--epub-publisher", publisher]
    return args


def prepend_pdf(cover_pdf: bytes, pdf: bytes) -> bytes:
    """``pdf`` con ``cover_pdf`` delante (marcadores y enlaces se conservan)."""
    from pypdf import PdfWriter  # noqa: PLC0415 - solo al generar PDF con liaex

    writer = PdfWriter()
    writer.append(io.BytesIO(cover_pdf))
    writer.append(io.BytesIO(pdf))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
