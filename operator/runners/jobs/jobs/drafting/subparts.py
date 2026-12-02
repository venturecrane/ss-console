"""The firm's indent for lettered subparts, ``format.layout.<class>.subpart_indent_in``.

A form interrogatory response lists its subparts "(a)", "(b)", "(c)" as
paragraphs of their own (``forms/render_body``). A firm that stated they sit
indented sets the key; ``briefpage.apply`` indents them in the same open and
save of the rendered file as the first page and signature rules (this module
never writes a file). Each body paragraph that starts with one of the form's
subpart letters AND sits under a form interrogatory label (``FORM INTERROGATORY NO.`` or its
response label, up to the next label of another kind or the closing) takes
that left indent. A lettered list in a special interrogatory or production
response, a numbered "(1)" line, a heading and every other paragraph keep the
renderer's properties. A firm without the key gets the renderer's bytes: the
file is not opened.

The form labels are read from the document, not from its set type, so the
renderer and the in-place editor of a filed file (``revise/inplace``) pick the
same paragraphs.
"""

from __future__ import annotations

import re
from typing import Any

KEY = "subpart_indent_in"


def _form_letters() -> str:
    """Every subpart letter the Judicial Council form uses (``forms/catalog``:
    DISC-001 runs "(a)" to "(g)"), so a roman "(i)" list is never one."""
    from .forms import catalog

    return "".join(sorted({k for i in catalog.load().interrogatories for k in i.letters}))


LETTERED = re.compile(rf"^\([{_form_letters()}]\)\s")
#: A form interrogatory, or the response to one (``forms/render_body.LABEL``).
_FORM = re.compile(r"^\W*(?:RESPONSE\s+TO\s+)?FORM\s+INTERROGATOR(?:Y|IES)\s+NO\b", re.I)
#: A label of another kind, or the closing: the form region ends there.
_OTHER = re.compile(
    r"^\W*(?:(?:RESPONSE\s+TO\s+)?(?:SPECIAL\s+INTERROGATOR|REQUESTS?\s+FOR\s+(?:PRODUCTION|ADMISSION)|DEMAND)"
    r"|DATED|DATE:|RESPECTFULLY|VERIFICATION|PROOF\s+OF\s+SERVICE|DECLARATION\s+OF\s+SERVICE)",
    re.I,
)


def indent_of(fmt: dict[str, Any], cls: str) -> float | None:
    """The class's subpart indent in inches, or None when the firm set none."""
    v = ((fmt.get("layout") or {}).get(cls) or {}).get(KEY)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def lettered(paragraphs: Any) -> list[Any]:
    """The lettered-subpart paragraphs under a form interrogatory label."""
    from .revise import layout as lay

    out, inside = [], False
    for p in paragraphs:
        text = p.text.strip()
        if _FORM.match(text):
            inside = True
        elif _OTHER.match(text):
            inside = False
        elif inside and LETTERED.match(text) and not lay.heading_level(p):
            out.append(p)
    return out


def indent(doc: Any, inches: float) -> None:
    """Indent the lettered subparts of an open document; the caller saves it
    (``briefpage.apply``, which already opens the rendered file once)."""
    from docx.shared import Inches

    for p in lettered(doc.paragraphs):
        p.paragraph_format.left_indent = Inches(inches)
