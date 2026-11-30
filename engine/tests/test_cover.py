"""Portada y pie de lo generado con liaex (publish/cover.py)."""

from __future__ import annotations

import io

from pypdf import PdfReader, PdfWriter

from materiales_liascript.publish.cover import (
    cover_svg,
    epub_args,
    make_cover,
    material_header,
    pdf_footer_args,
    prepend_pdf,
    wrap,
)

CABECERA = """<!--
author:   Equipo DWES
title:    Título de la cabecera
language: es
-->

# UT04 — La capa de acceso a datos con PDO

Texto.

## Sección
"""


def test_titulo_y_autor_del_material() -> None:
    assert material_header(CABECERA) == ("UT04 — La capa de acceso a datos con PDO", "Equipo DWES")
    assert material_header("<!--\ntitle: Solo cabecera\n-->\nTexto") == ("Solo cabecera", None)
    assert material_header("Sin nada") == (None, None)


def test_modulo_como_titulo_y_unidad_como_subtitulo() -> None:
    cover = make_cover("UT04", "Desarrollo web", "Ana", "1 de diciembre de 2026")
    assert (cover.title, cover.subtitle, cover.unit) == ("Desarrollo web", "UT04", "UT04")
    sin_modulo = make_cover("UT04", "  ", None, "1 de diciembre de 2026")
    assert (sin_modulo.title, sin_modulo.subtitle, sin_modulo.author) == ("UT04", None, None)


def test_las_lineas_caben_en_el_ancho() -> None:
    tam = 30 * 25.4 / 72
    lineas = wrap("DESARROLLO WEB EN ENTORNO SERVIDOR", tam, 140)
    assert lineas == ["DESARROLLO WEB EN", "ENTORNO SERVIDOR"]
    assert wrap("", tam, 140) == [""]


def test_svg_de_la_portada() -> None:
    cover = make_cover("UT04 <PDO> & más", "Desarrollo web", "Ana Pérez", "1 de diciembre de 2026")
    svg = cover_svg(cover, b"\x89PNG")
    assert svg.startswith("<svg") and 'viewBox="0 0 210 297"' in svg
    assert ">DESARROLLO WEB<" in svg
    assert "UT04 &lt;PDO&gt; &amp; más" in svg  # texto escapado
    assert "Ana Pérez" in svg and "1 de diciembre de 2026" in svg
    assert "data:image/png;base64,iVBORw==" in svg


def test_pie_del_pdf_y_opciones_del_epub() -> None:
    cover = make_cover("UT04 <x>", "Módulo", "Ana", "1 de diciembre de 2026")
    args = pdf_footer_args(cover)
    pie = args[args.index("--pdf-footerTemplate") + 1]
    assert "UT04 &lt;x&gt;" in pie and "Publicado el 1 de diciembre de 2026" in pie
    assert args[args.index("--pdf-headerTemplate") + 1] == "<span></span>"
    epub = epub_args(cover, "/work/p.png", "FPVirtual Aragón")
    assert epub[epub.index("--epub-publisher") + 1] == "FPVirtual Aragón"
    assert "--epub-cover" not in epub_args(cover, None)
    assert epub[epub.index("--epub-title") + 1] == "Módulo — UT04 <x>"
    assert epub[epub.index("--epub-author") + 1] == "Ana"


def _pdf(paginas: int) -> bytes:
    writer = PdfWriter()
    for _ in range(paginas):
        writer.add_blank_page(595, 842)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_portada_delante_del_pdf() -> None:
    assert len(PdfReader(io.BytesIO(prepend_pdf(_pdf(1), _pdf(3)))).pages) == 4  # noqa: PLR2004
