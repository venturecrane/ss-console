"""The revision's proof, held to the leaves an ask names (drafting/revise).

The $0 rehearsal on a real request (2026-11-04) found: a brief saved in Word
could not be revised at all, because the package's content-types listing was
compared in order; an ask laid the caption's rule at a default weight over the
filed one; an ask already met still rewrote its elements; a change inside any
touched element passed the proof; and the notes carried from the filed draft
lost their numbering. Each test here fails on the code before.

Every name, number and sentence is invented (Example / Exampletown), and no
test makes a model call: the doorways are scripted.
"""

from __future__ import annotations

import io
import zipfile

from lxml import etree
from test_drafting_revise import BRIEF
from test_drafting_revise_layout import _render, fmt  # noqa: F401 - fmt is a pytest fixture, used by name


def _reordered(blob: bytes) -> bytes:
    """The package as Word writes it: the same content types and relationships
    in another order than the one python-docx saves them in."""
    src, out = zipfile.ZipFile(io.BytesIO(blob)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in src.namelist():
            data = src.read(n)
            if n == "[Content_Types].xml" or n.endswith(".rels"):
                root = etree.fromstring(data)
                for child in list(root):
                    root.remove(child)
                    root.insert(0, child)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            z.writestr(n, data)
    return out.getvalue()


# ---- N7 ------------------------------------------------------------------------------


def test_n7_a_content_type_really_lost_is_still_a_difference(tmp_path, fmt) -> None:
    """The set compare must not become no compare."""
    from tasks.drafting.revise import xmlproof

    blob = _render(BRIEF, tmp_path / "filed.docx", fmt).read_bytes()
    src, out = zipfile.ZipFile(io.BytesIO(blob)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in src.namelist():
            data = src.read(n)
            if n == "[Content_Types].xml":
                root = etree.fromstring(data)
                root.remove(root[-1])
                data = etree.tostring(root)
            z.writestr(n, data)
    assert xmlproof.parts_differ(blob, _reordered(blob)) == []
    assert xmlproof.parts_differ(blob, out.getvalue()) == ["[Content_Types].xml"]
