"""A firm's document with fonts saved inside it is stocked without the font files
(``library_setup/fonts.py``): the 2026-12-09 chronology was 6.2 MB against the
seat's 4 MB package limit, about sixteen saved fonts of 1 to 1.3 MB each. The font
names stay; a file with no saved font comes back byte for byte. Made-up files."""

from __future__ import annotations

import io
import os
import zipfile

import docx
from lxml import etree

from tasks.library_setup import chronology_make as CM, stock as ST
from tasks.library_setup.fonts import drop_embedded_fonts

from test_chronology_library_stock import IDENTITY, _chronology

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FONT_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
FONTS = 6
FONT_BYTES = 900_000  # incompressible, so six of them pass the 4 MB limit as Word's do


def _with_saved_fonts(blob: bytes) -> bytes:
    """``blob`` with FONTS font files saved inside it, as Word's "Embed fonts in the file" writes them."""
    src = zipfile.ZipFile(io.BytesIO(blob))
    table = etree.fromstring(src.read("word/fontTable.xml"))
    font = table.find(f"{W}font")
    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']  # fmt: skip
    for i in range(FONTS):
        tag = ("embedRegular", "embedBold", "embedItalic", "embedBoldItalic")[i % 4]
        el = etree.SubElement(font if i < 4 else table.findall(f"{W}font")[1], f"{W}{tag}")
        el.set(f"{{{R_NS}}}id", f"rIdF{i}")
        el.set(f"{W}fontKey", "{00000000-0000-0000-0000-000000000000}")
        rels.append(f'<Relationship Id="rIdF{i}" Type="{FONT_REL}" Target="fonts/font{i}.odttf"/>')
    rels.append("</Relationships>")
    settings = etree.fromstring(src.read("word/settings.xml"))
    settings.insert(0, etree.Element(f"{W}saveSubsetFonts"))
    settings.insert(0, etree.Element(f"{W}embedTrueTypeFonts"))
    types = src.read("[Content_Types].xml").replace(
        b"</Types>",
        b'<Default Extension="odttf" ContentType="application/vnd.openxmlformats-officedocument.obfuscatedFont"/>'
        + b'<Override PartName="/word/fonts/font0.odttf" ContentType="application/vnd.openxmlformats-officedocument.obfuscatedFont"/>'
        + b"</Types>",
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as w:
        for info in src.infolist():
            raw = src.read(info.filename)
            raw = {
                "word/fontTable.xml": etree.tostring(table, xml_declaration=True, encoding="UTF-8"),
                "word/settings.xml": etree.tostring(settings, xml_declaration=True, encoding="UTF-8"),
                "[Content_Types].xml": types,
            }.get(info.filename, raw)
            w.writestr(info, raw)
        w.writestr("word/_rels/fontTable.xml.rels", "".join(rels))
        for i in range(FONTS):
            w.writestr(f"word/fonts/font{i}.odttf", os.urandom(FONT_BYTES))
    return out.getvalue()


def _names(blob: bytes) -> set[str]:
    return set(zipfile.ZipFile(io.BytesIO(blob)).namelist())


def _part(blob: bytes, name: str) -> bytes:
    return zipfile.ZipFile(io.BytesIO(blob)).read(name)


def test_saved_fonts_go_and_the_font_names_stay() -> None:
    source = _with_saved_fonts(_chronology())
    assert len(source) > 4 * 1024 * 1024
    names_before = [f.get(f"{W}name") for f in etree.fromstring(_part(source, "word/fontTable.xml"))]
    made, dropped = drop_embedded_fonts(source)
    assert dropped == FONTS
    assert len(made) < 1024 * 1024
    assert not [n for n in _names(made) if n.startswith("word/fonts/")]
    table = etree.fromstring(_part(made, "word/fontTable.xml"))
    assert [f.get(f"{W}name") for f in table] == names_before
    assert not [e for e in table.iter() if etree.QName(e).localname.startswith("embed")]
    assert b"relationships/font" not in _part(made, "word/_rels/fontTable.xml.rels")
    assert b"/word/fonts/" not in _part(made, "[Content_Types].xml")
    settings = _part(made, "word/settings.xml")
    assert b"embedTrueTypeFonts" not in settings and b"saveSubsetFonts" not in settings
    docx.Document(io.BytesIO(made))  # still opens as a Word document


def test_a_file_with_no_saved_font_is_returned_unchanged() -> None:
    blob = _chronology()
    assert drop_embedded_fonts(blob) == (blob, 0)


def test_the_chronology_base_is_made_under_the_package_limit() -> None:
    made = CM.make_chronology_base(_with_saved_fonts(_chronology()), IDENTITY)
    assert made.counts["embedded_fonts"] == FONTS
    assert len(made.data) < 4 * 1024 * 1024
    assert not [n for n in _names(made.data) if n.startswith("word/fonts/")]


def test_an_example_is_stocked_without_its_saved_fonts_and_its_words_whole() -> None:
    source = _with_saved_fonts(_chronology())
    example, answer = ST.example_made("medical_chronology", source, None)
    assert example is not None and answer["embedded_fonts_dropped"] == FONTS
    assert len(example.data) < 4 * 1024 * 1024
    assert _part(example.data, "word/document.xml") == _part(source, "word/document.xml")
