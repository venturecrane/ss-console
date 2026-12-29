"""A firm's document whose header line is wrapped in a web link is stocked with the
line kept and the link gone (``library_setup/links.py``): the 2026-12-09 chronology
base was refused by the root writer for one header hyperlink ("an external link").
Made-up files."""

from __future__ import annotations

import io
import zipfile

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from tasks.library_setup import chronology_make as CM
from tasks.library_setup.links import drop_external_links

from test_chronology_library_stock import FIRM, IDENTITY, _blank_form, _chronology

URL = "https://www.example.com/"


def _with_header_link(blob: bytes) -> bytes:
    """``blob`` with its header's firm-name line wrapped in a web link, as Word saves one."""
    d = docx.Document(io.BytesIO(blob))
    header = d.sections[0].header
    p = header.paragraphs[0]
    rid = header.part.relate_to(URL, RT.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), rid)
    for run in list(p._p.findall(qn("w:r"))):
        link.append(run)
    p._p.append(link)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _parts(blob: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_the_link_goes_and_the_header_line_stays_with_its_run() -> None:
    source = _with_header_link(_chronology())
    assert any(b'TargetMode="External"' in v for n, v in _parts(source).items() if n.endswith(".rels"))
    made, dropped = drop_external_links(source)
    assert dropped == 1
    parts = _parts(made)
    assert not any(b'TargetMode="External"' in v for n, v in parts.items() if n.endswith(".rels"))
    header = next(v for n, v in parts.items() if n.startswith("word/header") and n.endswith(".xml"))
    assert b"hyperlink" not in header and FIRM.encode() in header.replace(b"&amp;", b"&")
    assert docx.Document(io.BytesIO(made)).sections[0].header.paragraphs[0].text == FIRM


def test_a_file_with_no_external_link_is_returned_unchanged() -> None:
    blob = _chronology()
    assert drop_external_links(blob) == (blob, 0)


def test_the_chronology_base_from_a_linked_header_passes_the_root_writers_check() -> None:
    made = CM.make_chronology_base(_with_header_link(_chronology()), IDENTITY)
    checked = _blank_form().check(made.data, made.fixed_strings)
    assert checked.ok, checked.problems
    assert FIRM in made.fixed_strings
