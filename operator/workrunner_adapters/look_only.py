"""A new version whose body says what the live file's says: what else differs, named once for the lead.

WHY (2026-12-16). A revision with the body's words unchanged had to pass a proof that it repaired a format our own
check had flagged, so a look the firm asked for ("make the table text smaller", narrower margins) on a file the check
passed was refused every time. Code cannot tell what was asked; the lead can. So the lead is told once, in a line that
names by kind what differs beyond the body's formatting, and the same version sent again passes, as a format
difference does. The one refusal left is a version in which nothing differs.

This names things; it proves nothing. Each comparison is of whole parts, read as XML, so a file merely saved again
(revision ids, quotes, the order of its own lists) is the same file. No word of either file is in the line.
"""

from __future__ import annotations

import copy
import io
import json
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

# stdlib ElementTree because the jobs venv carries no defusedxml: every part is parsed by word_parts.parse after
# word_parts.part, which refuses a DOCTYPE or an entity and caps each part's size.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import word_parts
from packs.law_ca.documents.word_parts import parse, part

LOOK_ONLY, NOTHING = "body_words_unchanged", "conform_nothing_restyled"
DOCUMENT = "word/document.xml"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: What a plain save changes: the package's own list of types, and its record of who saved it and when.
SAVED = ("[Content_Types].xml", "docProps/core.xml", "docProps/app.xml")
#: The parts that hold only look.
LOOK = ("word/styles.xml", "word/theme/", "word/fontTable.xml", "word/webSettings.xml", "word/stylesWithEffects.xml")
#: The property lists that hold a story's formatting.
FORMATTING = ("pPr", "rPr", "tblPr", "tblGrid", "tblPrEx", "trPr", "tcPr", "sectPr")
#: The element names that begin a tracked change ("...Change": one of formatting).
TRACKED = ("ins", "del", "moveFrom", "moveTo", "cellIns", "cellDel", "cellMerge")
#: The stories apart from the body, by how their names begin, and what the line calls them.
STORIES = {"word/header": "header or footer", "word/footer": "header or footer",
           "word/footnotes.xml": "footnote or endnote", "word/endnotes.xml": "footnote or endnote"}  # fmt: skip
COMMENTS = "word/comments"
PICTURES, MARKS, OTHER = "pictures", "tracked changes or comments", "other parts"
PAGES = "which headers or footers the pages use"
BODY = "things in the body that are neither words nor formatting"
#: What the library's re-clean changes in a file (2026-12-23): a field's lock and its "update me" flag ...
UNLOOKED = ("fldLock", "dirty")
#: ... and the settings it removes: the document's variables, its attached template, its mail merge. Left out only
#: where a caller asks (``reclean=True``: document_start, telling which file a draft began from). The revision check
#: keeps them, because a field's lock or a mail merge can change what a reader sees once the fields update.
RESET = ("docVars", "attachedTemplate", "mailMerge")


class _File:
    """A Word file's parts: each one's XML, or its bytes where it is none."""

    def __init__(self, data: bytes) -> None:
        self.roots: dict[str, ElementTree.Element] = {}
        self.parts: dict[str, Any] = {}
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for name in z.namelist():
                info = z.getinfo(name)
                if info.file_size > word_parts.MAX_PART_BYTES:  # never read: told apart by its size and checksum
                    self.parts[name] = ("too large", info.file_size, info.CRC)
                    continue
                root = parse(part(z, name)) if name.endswith((".xml", ".rels")) else None
                if root is None:
                    self.parts[name] = z.read(name)
                    continue
                self.roots[name] = root
                same = sorted(str(sorted(r.items())) for r in root) if name.endswith(".rels") else _xml(root)
                self.parts[name] = same
        self.names = {n for n in self.parts if n not in SAVED}

    def marks(self) -> list[str]:
        """Every tracked change in every story, by kind, author and time, with the words it holds."""
        return [f"{el.tag}{el.get(f'{_W}author')}{el.get(f'{_W}date')}{_said(el)}"
                for name in sorted(self.roots) if name == DOCUMENT or name.startswith(tuple(STORIES))
                for el in self.roots[name].iter() if _name(el) in TRACKED or _name(el).endswith("Change")]  # fmt: skip

    def heads(self) -> list[str]:
        """The headers and footers each section names, and whether its first page has its own."""
        return [f"{_name(el)} {sorted(el.items())}" for el in self.roots[DOCUMENT].iter()
                if _name(el) in ("headerReference", "footerReference", "titlePg")]  # fmt: skip

    def pictures(self) -> list[str]:
        """Every picture's place in its story, and the file each relationship of a picture leads to."""
        drawn = [f"{n} {_xml(el)}" for n in sorted(self.roots) if n.startswith("word/") for el in self.roots[n].iter()
                 if _name(el) in ("drawing", "pict")]  # fmt: skip
        leads = [f"{n} {r.get('Id')} {r.get('Target')}" for n in sorted(self.roots) if n.endswith(".rels")
                 for r in self.roots[n] if str(r.get("Type")).endswith("/image")]  # fmt: skip
        return drawn + sorted(leads)


def _name(el: ElementTree.Element) -> str:
    return el.tag.removeprefix(_W)


def _xml(root: ElementTree.Element, drop: tuple[str, ...] = (), *, reclean: bool = False) -> str:
    """An element's XML in one form however it was written, without its revision ids and the elements in ``drop``;
    with ``reclean``, also without what the library's re-clean changes (``UNLOOKED`` flags, ``RESET`` settings)."""
    flags, gone = (UNLOOKED, RESET) if reclean else ((), ())
    root = copy.deepcopy(root)
    for el in list(root.iter()):
        for key in [k for k in el.attrib if "rsid" in k or k.rpartition("}")[2] in flags]:
            del el.attrib[key]
        for child in [c for c in el if _name(c) in ("rsids", *gone, *drop)]:
            el.remove(child)
    return ElementTree.canonicalize(ElementTree.tostring(root, encoding="unicode"))


def _words(el: ElementTree.Element) -> list[list[str]]:
    """Each paragraph's words, run by run, the empty paragraphs in."""
    return [_said(p) for p in el.iter(f"{_W}p")]


def _said(el: ElementTree.Element) -> list[str]:
    return [t.text or "" for t in el.iter() if t.tag == f"{_W}t" or t.tag == f"{_W}delText"]


def _left(root: ElementTree.Element) -> str:
    """A story without its formatting and its pictures."""
    return _xml(root, (*FORMATTING, "drawing", "pict"))


def _leads(root: ElementTree.Element) -> list[str]:
    """What a part leads to, but for its pictures."""
    return sorted(str(sorted(r.items())) for r in root if not str(r.get("Type")).endswith("/image"))


def _differs(was: _File, now: _File) -> list[str]:
    """The kinds of thing that differ beyond the body's formatting, each once."""
    found = [MARKS] if was.marks() != now.marks() else []
    found += [PICTURES] if was.pictures() != now.pictures() else []
    found += [PAGES] if was.heads() != now.heads() else []
    other = []
    for name in sorted(was.names | now.names):
        if was.parts.get(name) == now.parts.get(name) or name.startswith(LOOK):
            continue
        story = next((says for begins, says in STORIES.items() if name.startswith(begins)), None)
        a, b = was.roots.get(name), now.roots.get(name)
        if name.startswith((COMMENTS, "word/media/")):
            found.append(MARKS if name.startswith(COMMENTS) else PICTURES)
        elif a is None or b is None:
            other.append(name)
        elif name.endswith(".rels"):
            other += [name] if _leads(a) != _leads(b) else []
        elif story is not None and _words(a) != _words(b):
            found.append(f"{story} words")
        elif name != DOCUMENT and story is None:
            other.append(name)
        elif not found and _left(a) != _left(b):  # a tracked change or a picture named above is in here too
            found.append(BODY if name == DOCUMENT else f"{story} content")
    return [*dict.fromkeys(found), *([f"{OTHER} ({', '.join(other)})"] if other else [])]


def line(new: bytes, live: bytes) -> str | None:
    """What the lead is told of a new version whose body says what the live file's says; "" when nothing in it
    differs, None when the body's words do (a revision of the words, checked as one)."""
    was, now = _File(live), _File(new)
    if {n: was.parts[n] for n in was.names} == {n: now.parts[n] for n in now.names}:
        return ""
    if _words(was.roots[DOCUMENT]) != _words(now.roots[DOCUMENT]):
        return None
    found = _differs(was, now)
    beyond = f"These differ from it too: {'; '.join(found)}." if found else "Only the look changed."
    return f"The body's words are the same as the live file. {beyond} Confirm that is what was asked, or put it back."


def findings(
    check_json: Path, files: list[tuple[str, bytes, bytes]], scrub: Callable[[bytes], bytes]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(findings, notes) on each new version of a live Word file (its name, its bytes as held, the live bytes). A
    version in which nothing differs refuses every time; any other whose body's words are the same refuses once, and
    the same file name sent again is the lead's word that it is what was asked. ``scrub``: the filing scrub, which the
    held bytes have had."""
    try:
        last = json.loads(check_json.read_text(encoding="utf-8"))
        told = {
            f.get("file") for key in ("findings", "notes") for f in last.get(key) or [] if f.get("code") == LOOK_ONLY
        }
    except (OSError, ValueError, AttributeError):
        told = set()
    found: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for name, data, live in files:
        try:
            said = line(data, scrub(live))
        except (zipfile.BadZipFile, KeyError, OSError, ValueError):
            continue  # a file code cannot read is the Word check's to name
        if said == "":
            found.append({"code": NOTHING, "file": name})
        elif said:
            (notes if name in told else found).append({"code": LOOK_ONLY, "file": name, "say": said})
    return found, notes


__all__ = ["LOOK_ONLY", "NOTHING", "RESET", "UNLOOKED", "findings", "line"]
