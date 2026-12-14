"""Code writes the firm's own formatting onto a drafted Word file, before the format check reads it.

WHY (2026-12-10). The format check (format_check.py) held every draft of its $0 proof on real firm requests:
the drafter is an agent writing python-docx, asked to copy the examples' spacing and underline by role, and
it does not, whatever the brief says. Formatting is deterministic, so it belongs in code (Law 18): after each
draft run (documents/job.py) code gives each body paragraph its role with the check's own role walk, takes
that role's values as the firm's examples settle them (format_check.firm_uses, the values the check compares
against) and writes them onto the paragraph. The check then passes by construction.

WHAT IT WRITES. On the paragraph's own properties (pPr): the spacing before and after, the line and its rule,
the left, right and first line indents, the alignment. On every run of a heading role (rPr): the underline.
Only a value that differs from what the paragraph already has is written, each in the place Word's schema
orders it. A role the check reads paragraph by paragraph (format_check.STRICT) is written on every paragraph;
any other role only on the paragraphs that carry the draft's own usual value for it, so a block quote or an
address line beside the body text keeps its own (the check reads such a role by its usual value, too).

WHAT IT NEVER DOES. It changes no text: no w:t is touched, no run or paragraph is added, moved or removed.
A role the examples split on is left as drafted, and the library step holds the job for SMD
(``format_role_ambiguous``). Every part but word/document.xml is copied byte for byte. A file it cannot
read, or a document part it cannot write back with every namespace prefix as it was, is returned unchanged,
and the check decides.

The standard library only, as format_check.py; parsing goes through its part reader, which refuses any
DOCTYPE or ENTITY and caps each part's size.
"""

from __future__ import annotations

import copy
import io
import re
import zipfile
from collections import Counter
from collections.abc import Callable
from typing import Any

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import format_numbering as fn
from packs.law_ca.documents import format_strict as strict
from packs.law_ca.documents import pleading_grid, reference

DOC = "word/document.xml"
_W = fc.W
#: A paragraph's properties in the order Word's schema requires them (ECMA-376 CT_PPr).
P_ORDER: tuple[str, ...] = tuple(
    (
        "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs "
        "suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi "
        "adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc textDirection "
        "textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange"
    ).split()
)
#: A run's properties in the order Word's schema requires them (ECMA-376 CT_RPr).
R_ORDER: tuple[str, ...] = tuple(
    (
        "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid "
        "vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText vertAlign rtl "
        "cs em lang eastAsianLayout specVanish oMath rPrChange"
    ).split()
)
#: Which element and attribute each layout name is written as, and the attributes that would override it.
_WRITES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "before": ("spacing", "before", ("beforeLines", "beforeAutospacing")),
    "after": ("spacing", "after", ("afterLines", "afterAutospacing")),
    "left": ("ind", "left", ("start", "leftChars", "startChars")),
    "right": ("ind", "right", ("end", "rightChars", "endChars")),
    "jc": ("jc", "val", ()),
}
_DECLARATION = re.compile(rb"^\s*<\?xml[^>]*\?>")
_START_TAG = re.compile(rb"<[^?!/][^>]*>")
_XMLNS = re.compile(rb'\sxmlns(?::([\w.-]+))?="([^"]*)"')


def apply(data: bytes, firm: fc.Firm, lib: strict.Library | None = None) -> bytes:
    """``data`` with the firm's formatting written on, or ``data`` itself when nothing is to change or code
    cannot write it back exactly. With ``lib`` (a kind held to strict.py's rule) each paragraph is made a copy
    of the firm's own instead (format_strict.write)."""
    if not firm.settled and lib is None:
        return data
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
        if any(info.file_size > fc.MAX_PART_BYTES for info in parts.infolist()):
            return data
    except (zipfile.BadZipFile, OSError):
        return data
    raw = fc.part(parts, DOC)
    root = fc.parse(raw)
    if raw is None or root is None:
        return data
    styles = fc.of_file(parts, root)  # its numbered paragraphs' labels too, as the check reads them
    across = _styles_across(parts, lib) if lib is not None else None
    if across is not None:  # the firm's style definitions: a copied paragraph renders as the firm's does
        styles = fc.of_file(parts, root, across[1])
    names = strict.prefixes(raw)
    numbered = _numbered(root)
    lists = fn.Numbering.of(parts)
    wrote = strict.write(root, names, styles, lib, lists) if lib is not None else _format(root, styles, firm)
    if not wrote and across is None:
        return data
    if any(p.find(f"{_W}pPr/{_W}numPr") is None for p in numbered):
        # A Word-numbered label ("REQUEST FOR ADMISSION NO. 1:") lives in numbering.xml, not in the words, so
        # the words check cannot see one lost. The writer never removes a paragraph's list number: the
        # draft goes on as drafted and strict's rule holds it before anything is filed.
        return data
    xml = _serialized(raw, root, lib.names if lib is not None else {})
    if xml is None:
        return data
    more = _lists(parts, lists) if lists.changed else {}
    if more is not None and across is not None:
        more[strict.STYLES] = across[0]
    return data if more is None else _zipped(parts, {DOC: xml, **more}) or data


def _styles_across(parts: zipfile.ZipFile, lib: strict.Library) -> tuple[bytes, ElementTree.Element] | None:
    """The draft's styles part with the firm's definitions brought across (its defaults, and each of its styles
    in place of the draft's of the same id, the rest added), as bytes and parsed; None when they are the same
    already or either part cannot be read or written back exactly.

    WHY (2026-12-10, proof 5 of #4523). strict.py's rule compares a paragraph's own properties, and the format
    check its effective spacing: a body paragraph with no spacing of its own takes it from its style chain and
    the file's defaults. The writer copied the firm's own properties exactly, and 13 response drafts still
    rendered double spaced through the drafter's template, where the firm's single spacing came from the
    firm's styles. A copied paragraph now renders through the firm's own definitions."""
    raw = fc.part(parts, strict.STYLES)
    mine, theirs = fc.parse(raw), fc.parse(lib.styles_xml)
    if raw is None or mine is None or theirs is None:
        return None
    changed = False
    for el in theirs:
        if el.tag == f"{_W}docDefaults":
            old = mine.find(f"{_W}docDefaults")
            at = list(mine).index(old) if old is not None else 0
            same = old is not None and ElementTree.tostring(old) == ElementTree.tostring(el)
        elif el.tag == f"{_W}style":
            sid = el.get(f"{_W}styleId")
            old = next((s for s in mine.findall(f"{_W}style") if s.get(f"{_W}styleId") == sid), None)
            at = list(mine).index(old) if old is not None else len(mine)
            same = old is not None and ElementTree.tostring(old) == ElementTree.tostring(el)
        else:
            continue
        if same:
            continue
        if old is not None:
            mine.remove(old)
        mine.insert(at, copy.deepcopy(el))
        changed = True
    if not changed:
        return None
    xml = _serialized(raw, mine, strict.prefixes(lib.styles_xml or b""))
    return None if xml is None else (xml, mine)


def _lists(parts: zipfile.ZipFile, lists: fn.Numbering) -> dict[str, bytes] | None:
    """The numbering part with the lists the writer added, as its own file holds it; a draft that had none gets
    one, declared in its content types and its document's relationships. None when it cannot be written: the
    draft is left as it was, and the check decides."""
    if lists.root is None:
        return None
    if lists.raw is not None:
        xml = _serialized(lists.raw, lists.root, {})
        return None if xml is None else {fn.PART: xml}
    declared = fn.with_part(fc.part(parts, fn.TYPES), fc.part(parts, fn.RELS))
    if declared is None:
        return None
    return {fn.PART: fn.new_part(lists.root), fn.TYPES: declared[0], fn.RELS: declared[1]}


def documents(
    docs: list[dict[str, Any]],
    read: Callable[[dict[str, Any]], bytes],
    keep: Callable[[str, bytes], Any],
    refs: reference.References,
    most: int,
) -> list[dict[str, Any]]:
    """Each made Word file with the firm's formatting written on, kept again under its own name; any other file,
    one that could not be read, or one that comes out larger than ``most`` bytes, as it was. Each is written to
    its own reference (reference.py, the one both checks read): for a kind held to strict.py's rule, each
    paragraph made a copy of the firm's own (format_strict); else the format check's values by role."""
    out = []
    for doc in docs:
        data = read(doc) if str(doc.get("name", "")).lower().endswith(".docx") else b""
        ref = refs.of(data) if data else None
        new = apply(data, ref.firm, ref.lib) if ref is not None else data
        grid = pleading_grid.firm_grid(ref.examples) if ref is not None else None
        new = pleading_grid.lay(new, grid) if grid is not None else new  # on pleading paper: the firm's own grid
        out.append({**doc, **dict(keep(str(doc["name"]), new))} if new != data and len(new) <= most else doc)
    return out


def revised(data: bytes, ref: reference.Reference | None) -> bytes | str:
    """A revised document written as the firm's own paragraphs to its reference (reference.py), or why it is
    held: it is revised with the same guarantee it was first filed with (documents/revise/flow.py). A kind not
    held to strict.py's rule, or a document with no example, as it was."""
    if ref is None or ref.lib is None:
        return data
    written = apply(data, ref.firm, ref.lib)
    bad, _first = strict.offenders(written, ref.lib.ref)
    if bad:
        return "paragraphs unlike the firm's example: " + ", ".join(f"{n} {r}" for r, n in sorted(bad.items()))
    grid = pleading_grid.firm_grid(ref.examples)
    written = pleading_grid.lay(written, grid) if grid is not None else written
    off = pleading_grid.check(written, grid)  # a revision keeps the pleading paper's grid as the draft did
    return "pleading paper: " + "; ".join(off) if off else written


# -- writing the values -----------------------------------------------------------------------------------


def _format(root: ElementTree.Element, styles: fc.Styles, firm: fc.Firm) -> bool:
    """Write each settled role's values onto its paragraphs; True when anything changed."""
    by_role: dict[str, list[tuple[ElementTree.Element, fc.Para]]] = {}
    for p, para in fc.roles(root, styles):
        by_role.setdefault(para.role, []).append((p, para))
    split = {role for role, _prop in firm.unsettled}
    changed = False
    for role, members in by_role.items():
        if role in split:
            continue  # the library step holds the job: SMD's call, never code's guess
        if (role, fc.SPACING) in firm.settled:
            changed |= _layout(members, styles, firm, role)
        if (role, fc.UNDERLINE) in firm.settled:
            changed |= _underline(members, firm, role)
    return changed


def _targets(members: list[Any], values: list[Any], want: Any, strict: bool) -> list[Any]:
    """The members to write ``want`` on: every one that differs for a strict role, else those carrying the
    role's usual value when that is not the firm's."""
    usual = None if strict else fc.majority(Counter(values))
    return [m for m, v in zip(members, values, strict=True) if v != want and (strict or v == usual)]


def _layout(members: list[tuple[ElementTree.Element, fc.Para]], styles: fc.Styles, firm: fc.Firm, role: str) -> bool:
    strict = role in fc.STRICT
    lines = firm.settled[(role, fc.SPACING)]
    shape = firm.layout.get(role, {})
    line, rule = shape.get("line"), shape.get("lineRule") or "auto"
    if fc.lines_of(line) != lines:  # never a line the check would read otherwise
        line, rule = str(round(lines * fc.SINGLE)), "auto"
    paras = [p for p, _para in members]
    hits = _targets(paras, [para.spacing for _p, para in members], lines, strict)
    for p in hits:
        spacing = _child(_props(p, "pPr"), "spacing", P_ORDER)
        spacing.set(f"{_W}line", str(line))
        spacing.set(f"{_W}lineRule", rule)
    current = [fc.layout_of(p, styles) for p in paras]
    changed = bool(hits)
    for name in ("before", "after", "left", "right", "first", "jc"):
        if name not in shape:
            continue  # the examples split on it: left as drafted, never checked
        for p in _targets(paras, [c[name] for c in current], shape[name], strict):
            _write(p, name, shape[name])
            changed = True
    return changed


def _write(p: ElementTree.Element, name: str, value: str) -> None:
    if name == "first":  # one property: a first line indent, or a hanging one when negative
        ind = _child(_props(p, "pPr"), "ind", P_ORDER)
        for attr in ("firstLine", "hanging", "firstLineChars", "hangingChars"):
            ind.attrib.pop(f"{_W}{attr}", None)
        ind.set(f"{_W}{'hanging' if value.startswith('-') else 'firstLine'}", value.lstrip("-"))
        return
    tag, attr, overriding = _WRITES[name]
    el = _child(_props(p, "pPr"), tag, P_ORDER)
    for other in overriding:
        el.attrib.pop(f"{_W}{other}", None)
    el.set(f"{_W}{attr}", value)


def _underline(members: list[tuple[ElementTree.Element, fc.Para]], firm: fc.Firm, role: str) -> bool:
    want = bool(firm.settled[(role, fc.UNDERLINE)])
    kind = firm.layout.get(role, {}).get("u", "single") if want else "none"
    hits = _targets([p for p, _para in members], [para.underline for _p, para in members], want, role in fc.STRICT)
    for p in hits:
        for r in p.iter(f"{_W}r"):  # every run of the paragraph, as the check reads its words
            _child(_props(r, "rPr"), "u", R_ORDER).set(f"{_W}val", kind)
    return bool(hits)


def _numbered(root: ElementTree.Element) -> list[ElementTree.Element]:
    """The paragraphs that carry a list number: Word shows each one's number as a label."""
    return [p for p in root.iter(f"{_W}p") if p.find(f"{_W}pPr/{_W}numPr") is not None]


def _props(el: ElementTree.Element, tag: str) -> ElementTree.Element:
    """A paragraph's pPr or a run's rPr, made as its first child when it has none."""
    found = el.find(f"{_W}{tag}")
    if found is None:
        found = ElementTree.Element(f"{_W}{tag}")
        el.insert(0, found)
    return found


def _child(parent: ElementTree.Element, tag: str, order: tuple[str, ...]) -> ElementTree.Element:
    """``parent``'s ``tag`` child, made in the place ``order`` gives it when it has none."""
    found = parent.find(f"{_W}{tag}")
    if found is not None:
        return found
    rank = order.index(tag)
    at = len(parent)
    for i, child in enumerate(parent):
        name = child.tag[len(_W) :] if child.tag.startswith(_W) else ""
        if name in order and order.index(name) > rank:
            at = i
            break
    made = ElementTree.Element(f"{_W}{tag}")
    parent.insert(at, made)
    return made


# -- writing the part back -------------------------------------------------------------------------------


def _prefixes(raw: bytes) -> dict[str, str] | None:
    """Every namespace prefix the part declares, by prefix; None when one prefix names two namespaces, one
    namespace has two prefixes, or the part has a default namespace: what a rewrite could not keep exactly."""
    found: dict[str, str] = {}
    try:
        for _event, item in ElementTree.iterparse(io.BytesIO(raw), events=("start-ns",)):
            if not isinstance(item, tuple):
                continue  # only start-ns was asked for: each is a (prefix, namespace) pair
            prefix, uri = str(item[0]), str(item[1])
            if not prefix or found.get(prefix, uri) != uri:
                return None
            found[prefix] = uri
    except ElementTree.ParseError:
        return None
    return found if len(set(found.values())) == len(found) else None


def _serialized(raw: bytes, root: ElementTree.Element, extra: dict[str, str]) -> bytes | None:
    """The changed part as bytes, its declaration, prefixes and root declarations as they were; None when that
    cannot be kept exactly (an encoding other than UTF-8, a prefix the standard library would rename)."""
    declared = _DECLARATION.match(raw)
    head = declared.group(0) if declared else b""
    if re.search(rb"encoding\s*=\s*[\"'](?!utf-8[\"'])", head, re.IGNORECASE):
        return None
    prefixes = _prefixes(raw)
    if prefixes is None:
        return None
    # A namespace a copied element of the firm's carries that the draft never declared: its example's prefix.
    for uri, prefix in extra.items():
        if prefix and uri not in prefixes.values() and prefix not in prefixes:
            prefixes[prefix] = uri
    for prefix, uri in prefixes.items():
        try:
            ElementTree.register_namespace(prefix, uri)
        except ValueError:
            continue  # a reserved "ns0"-like prefix: fine unused, refused below when the part uses it
    text = ElementTree.tostring(root, encoding="unicode").encode("utf-8")
    old, new = _START_TAG.search(raw[len(head) :]), _START_TAG.search(text)
    if old is None or new is None or new.start() != 0:
        return None
    written = {m.group(1).decode(): m.group(2).decode() for m in _XMLNS.finditer(new.group(0))}
    if any(prefixes.get(prefix) != uri for prefix, uri in written.items()):
        return None  # a prefix the original did not use for that namespace
    # Declarations the original root carried that nothing uses (mc:Ignorable names them): kept as they were.
    kept = b"".join(m.group(0) for m in _XMLNS.finditer(old.group(0)) if (m.group(1) or b"").decode() not in written)
    tag = new.group(0)
    end = len(tag) - (2 if tag.endswith(b"/>") else 1)
    between = raw[len(head) : len(head) + old.start()]
    return head + between + tag[:end] + kept + tag[end:] + text[new.end() :]


def _zipped(parts: zipfile.ZipFile, new: dict[str, bytes]) -> bytes | None:
    """The file with the parts in ``new`` replaced (or added, after the rest) and every other part, and its
    order, byte for byte."""
    out = io.BytesIO()
    try:
        with zipfile.ZipFile(out, "w") as z:
            for info in parts.infolist():
                z.writestr(info, new.get(info.filename, b"") or parts.read(info))
            for name in [n for n in new if n not in parts.namelist()]:
                z.writestr(name, new[name], zipfile.ZIP_DEFLATED)
            z.comment = parts.comment
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    return out.getvalue()
