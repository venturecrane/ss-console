"""A revision that asks for formatting: the delivered document written again in the firm's own formatting, with
what the attorney asked for on the part they named.

WHY (2026-12-13/14). Every revision request that spoke of formatting was refused before any work and held for SMD
(named.py): two of the seven revisions the firm's workspace sat were formatting alone, and both waited on a
person. Formatting is deterministic, so code makes it (Law 18), as it does for a first draft (format_apply.py).
Only a request two reads agree asks for formatting and nothing else reaches here (format_reads.py).

WHAT IT DOES. ``targets``: one format target per delivered document of the sets the request names, else per
delivered document. ``reformat``:

1. the document written to its reference, the firm's own examples the first draft was written to (reference.py):
   for a kind held to strict.py's rule each paragraph made a copy of the firm's own (``format_apply.revised``),
   for any other the format check's values by role (``format_apply.apply``);
2. then the attorney's own instruction, which is the firm's and wins over the examples, but only for the property
   it names (line spacing: single, one and a half, double; underlining: on or off), only on the part it names
   (the caption's paragraphs, from the first paragraph to the last caption field, units.py; else the text's
   paragraphs for spacing and the headings for underlining), each paragraph's own property written (``_set``);
3. PROVEN before anything is kept: every paragraph's words and the list number Word shows on it exactly as
   before; the named property on the named part as asked; and the rest byte for byte as delivered.

SCOPE (Captain's call, 2026-12-14): a formatting revision changes only what was asked. Step 1 runs only for an ask
of the formatting as the examples have it ("fix the formatting"), and only then is the rest proven against the
examples (format_check.off). A specific ask writes step 2 alone, and a document with none of its parts is left
untouched, never filed again; a firm document drifted from its examples never blocks a later specific ask.

The note beside it says what was applied as asked (``NOTE_CODES``, each a fixed sentence shared by every kind,
revise/notes.toml). It is filed as a new version of the delivered file, checked against the version the job laid
out.

WHAT IT NEVER DOES. It never guesses: the firm's examples split on a role holds ``format_role_ambiguous``; a value
code cannot write never reaches here (the two reads hold it, format_decided.py); no example at all holds ``revise_format_no_example``; nothing to change holds ``revise_format_no_change``, never an
identical copy filed. It changes no words: no w:t is touched, and the proof refuses a document whose words or list
numbers moved anyway.
"""

from __future__ import annotations

import io
import re
import zipfile
import itertools
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.documents import format_apply, format_check, reference, rendered
from packs.law_ca.documents.revise.format_decided import Asked
from packs.law_ca.documents.word_parts import part
from packs.law_ca.wordxml import WordError, read_xml, spans, text_of, with_xml

#: The unit a format target names: the whole document's formatting, never a part of its words.
FORMAT = "format"
NO_CHANGE = "revise_format_no_change"
NO_EXAMPLE = "revise_format_no_example"
STOPS = (NO_CHANGE, NO_EXAMPLE)
#: The note's code for each (part, property) applied as asked: a fixed sentence in each kind's notes.toml.
NOTE_CODES = {
    ("caption", "spacing"): "format_as_asked_caption_spacing",
    ("caption", "underline"): "format_as_asked_caption_underline",
    ("document", "spacing"): "format_as_asked_document_spacing",
    ("document", "underline"): "format_as_asked_document_underline",
}
#: The roles a line spacing is asked of when no part is named (the text); underlining is asked of the headings.
TEXT_ROLES = (format_check.REQUEST_TEXT, format_check.RESPONSE_TEXT, format_check.BODY)
_NEAR = 0.25
#: A paragraph's properties after w:spacing, in Word's schema order (format_apply.P_ORDER): spacing goes before.
_AFTER_SPACING = format_apply.P_ORDER[format_apply.P_ORDER.index("spacing") + 1 :]
_AFTER_U = format_apply.R_ORDER[format_apply.R_ORDER.index("u") + 1 :]


class Held(Exception):
    """A formatting revision code will not make: held for SMD under ``code``."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def _paragraphs(data: bytes) -> list[tuple[str, str | None]]:
    """Each paragraph's words and the label Word shows at its start (its list number, rendered.py, from the
    file's own numbering.xml; None for a paragraph with none), in order."""
    xml = read_xml(data)
    try:
        numbering = part(zipfile.ZipFile(io.BytesIO(data)), rendered.PART)
    except (zipfile.BadZipFile, OSError) as exc:
        raise WordError(f"not a Word file: {type(exc).__name__}") from None
    bodies = [xml[sp.start : sp.end] for sp in spans(xml, "w:p")]
    shown = rendered.labels((rendered.chunk_key(b) for b in bodies), rendered.levels(numbering))
    return [(text_of(b), lab.text if lab is not None else None) for b, lab in zip(bodies, shown, strict=True)]


def proven(before: bytes, after: bytes) -> str:
    """Why ``after`` is not ``before`` in another formatting: a paragraph's words or list numbering moved; ""."""
    try:
        was, now = _paragraphs(before), _paragraphs(after)
    except WordError as exc:
        return f"the written document cannot be read: {exc}"
    if len(was) != len(now):
        return f"{len(was)} paragraphs became {len(now)}"
    for n, ((words, label), (words_now, label_now)) in enumerate(zip(was, now), 1):
        if words != words_now:
            return f"the words of paragraph {n} changed"
        if label != label_now:
            return f"the list number Word shows on paragraph {n} changed"
    return ""


# ---- the part asked of, and its property written ---------------------------------------------------------------


def _read(data: bytes) -> tuple[Any, Any, list[Any]]:
    got = format_check._read(data)
    if got is None:
        raise Held(format_check.CODE, "the document cannot be read")
    root, styles = got
    return root, styles, list(root.iter(f"{format_check.W}p"))


CAPTION_EVIDENCE = ("court", "case_number")


def caption_evidence(data: bytes) -> tuple[bool, str]:
    """Whether the document has a caption, and how that was found, as a code: a caption is a court line or a case
    number read as caption fields (units.py), ``fields:<names>``. A title alone (an all-capital line naming a brief,
    memorandum, requests or responses) is any document's heading, never a caption: ``title_only``; ``none``."""
    from packs.law_ca.documents.revise import units as units_mod

    names = sorted(c.label for c in units_mod.read(data).units if c.kind == "caption")
    if any(n in CAPTION_EVIDENCE for n in names):
        return True, "fields:" + "+".join(names)
    return False, "title_only" if names else "none"


def part_paragraphs(data: bytes, ask: Asked) -> list[int]:
    """The paragraphs (by their place among all of the document's paragraphs) a value is asked of: the caption's,
    from the first paragraph to its last caption field; the headings'; the text's (body); and for the whole
    document, the text's for spacing and the headings' for underlining."""
    from packs.law_ca.documents.revise import units as units_mod

    xml = read_xml(data)
    all_spans = spans(xml, "w:p")
    if ask.part == "caption":
        found, _how = caption_evidence(data)
        if not found:
            return []
        u = units_mod.read(data)
        end = max(u.region(c.id).end for c in u.units if c.kind == "caption")
        return [i for i, sp in enumerate(all_spans) if sp.end <= end]
    root, styles, paras = _read(data)
    if len(paras) != len(all_spans):
        raise Held(format_check.CODE, "the document's paragraphs could not be read the same way twice")
    headings = ask.part == "headings" or (ask.part != "body" and ask.prop == "underline")
    wanted = (lambda r: r.endswith("headings")) if headings else (lambda r: r in TEXT_ROLES)
    ids = {id(p) for p, para in format_check.roles(root, styles) if wanted(para.role)}
    return [i for i, p in enumerate(paras) if id(p) in ids]


def _spaced(p: str, lines: float) -> str:
    """A paragraph's XML with its own line spacing set to ``lines`` (its before and after kept)."""
    attrs = f'w:line="{round(240 * lines)}" w:lineRule="auto"'
    opened = re.match(r"<w:p\b[^>]*>", p)
    assert opened is not None
    m = re.search(r"<w:pPr\s*/>|<w:pPr>(.*?)</w:pPr>", p, re.S)
    if m is None:
        return f"{p[: opened.end()]}<w:pPr><w:spacing {attrs}/></w:pPr>{p[opened.end() :]}"
    inner = m.group(1) or ""
    head, rpr = (inner.split("<w:rPr", 1) + [""])[:2]
    rpr = f"<w:rPr{rpr}" if rpr else ""
    found = re.search(r"<w:spacing\b([^>]*?)/>", head)
    if found:
        kept = re.sub(r'\s+w:(?:line|lineRule)="[^"]*"', "", found.group(1))
        head = head.replace(found.group(0), f"<w:spacing{kept} {attrs}/>", 1)
    else:
        at = min((head.find(f"<w:{tag}") for tag in _AFTER_SPACING if f"<w:{tag}" in head), default=len(head))
        head = f"{head[:at]}<w:spacing {attrs}/>{head[at:]}"
    return f"{p[: m.start()]}<w:pPr>{head}{rpr}</w:pPr>{p[m.end() :]}"


def _underlined(p: str, on: bool) -> str:
    """A paragraph's XML with every run that carries words underlined (or not)."""
    u = '<w:u w:val="single"/>' if on else '<w:u w:val="none"/>'

    def run(m: re.Match[str]) -> str:
        r = m.group(0)
        if "<w:t" not in r:
            return r
        rp = re.search(r"<w:rPr\s*/>|<w:rPr>(.*?)</w:rPr>", r, re.S)
        if rp is None:
            return re.sub(r"^<w:r\b[^>]*>", lambda o: f"{o.group(0)}<w:rPr>{u}</w:rPr>", r, count=1)
        inner = re.sub(r"<w:u\b[^>]*/>", "", rp.group(1) or "")
        at = min((inner.find(f"<w:{tag}") for tag in _AFTER_U if f"<w:{tag}" in inner), default=len(inner))
        return f"{r[: rp.start()]}<w:rPr>{inner[:at]}{u}{inner[at:]}</w:rPr>{r[rp.end() :]}"

    return re.sub(r"<w:r\b(?:(?!<w:r\b).)*?</w:r>", run, p, flags=re.S)


def _set(data: bytes, ask: Asked, where: list[int]) -> bytes:
    """``data`` with the asked value written on each paragraph of ``where``."""
    xml = read_xml(data)
    ps = spans(xml, "w:p")
    out, at = [], 0
    for i in sorted(where):
        sp = ps[i]
        body = xml[sp.start : sp.end]
        new = _spaced(body, _lines(ask)) if ask.prop == "spacing" else _underlined(body, bool(ask.value))
        out += [xml[at : sp.start], new]
        at = sp.end
    out.append(xml[at:])
    return with_xml(data, "".join(out))


def _lines(ask: Asked) -> float:
    """A spacing ask's lines. Only an ask with a value is written or checked (_placed): one without is a fault."""
    if ask.value is None:
        raise Held(format_check.CODE, f"asked_without_value:{ask.part}_{ask.prop}")
    return float(ask.value)


def _off(data: bytes, ask: Asked, where: list[int]) -> list[int]:
    """The paragraphs of ``where`` that do not have the asked value, as Word reads it (format_check)."""
    root, styles, paras = _read(data)
    out = []
    for i in where:
        p = paras[i]
        if ask.prop == "spacing":
            if abs(format_check.spacing_of(p, styles) - _lines(ask)) > _NEAR:
                out.append(i)
        else:
            runs = [r for r, text in format_check._runs(p) if text.strip()]
            if runs and any(format_check._underlined(r, p, styles) != bool(ask.value) for r in runs):
                out.append(i)
    return out


def _holds(data: bytes, ask: Asked, where: list[int]) -> bool:
    """Whether every paragraph of ``where`` has the asked value, as Word reads it (format_check)."""
    return not _off(data, ask, where)


def _only_effective(data: bytes, written: bytes, ref: reference.Reference) -> tuple[bytes, str]:
    """``written`` with the delivered XML kept on every paragraph whose formatting it did not move in effect
    (format_effect.py), and why any rewritten paragraph was not, as a code. A paragraph that would break a strict
    kind's rule put back (format_strict) is kept as written: ``strict_offenders:<n>``."""
    from packs.law_ca.documents import format_strict
    from packs.law_ca.documents.revise import format_effect

    keep: set[int] = set()

    def said(why: str) -> str:  # the strict rule's kept paragraphs are always named, even when none was put back
        return ";".join(c for c in (why, f"strict_offenders:{len(keep)}" if keep else "") if c)

    for _ in range(3):
        back, why = format_effect.restored(data, written, frozenset(keep))
        if back is written or ref.lib is None:
            return back, said(why)
        bad = {i for idx in format_strict.offenders(back, ref.lib.ref)[1].values() for i in idx}
        if not bad:
            return back, said(why)
        keep |= bad
    return written, said("") + ":unsettled"


def _code(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return {True: "on", False: "off", None: "none"}[value]
    return f"{float(value):g}"


def _rest_unlike(data: bytes, firm: format_check.Firm, skip: set[int]) -> str:
    """How the paragraphs outside ``skip`` differ from the firm's examples (format_check.off), as codes: each
    property and role, the examples' value and the values found (``spacing:body paragraphs:expected=1:actual=2``);
    "" when none do. Never a paragraph's words."""
    root, styles, paras = _read(data)
    over = {id(paras[i]) for i in skip}
    rest = [para for p, para in format_check.roles(root, styles) if id(p) not in over]
    found = format_check.off(rest, firm)
    out = []
    for role, prop in sorted(found):
        seen = sorted({_code(getattr(p, prop)) for p in rest if p.role == role})
        out.append(f"{prop}:{role}:expected={_code(firm.settled.get((role, prop)))}:actual={'|'.join(seen)}")
    return "; ".join(out)


def read_back(data: bytes, ask: Asked, where: list[int]) -> str:
    """The asked property on the asked part as Word reads it now, as a code: ``caption_spacing=2`` (each value found,
    joined by |), ``headings_underline=off``; ``<part>_<property>=absent`` when the part has no paragraph here."""
    if not where:
        return f"{ask.part}_{ask.prop}=absent"
    if ask.prop not in ("spacing", "underline"):
        return f"{ask.part}_{ask.prop}=as_examples"
    root, styles, paras = _read(data)
    if ask.prop == "spacing":
        found = sorted({_code(format_check.spacing_of(paras[i], styles)) for i in where})
    else:
        found = sorted({
            _code(format_check._underlined(r, paras[i], styles))
            for i in where for r, text in format_check._runs(paras[i]) if text.strip()
        })  # fmt: skip
    return f"{ask.part}_{ask.prop}={'|'.join(found) or 'none'}"


def _placed(name: str, data: bytes, asks: list[Asked], done: Reformatted) -> list[tuple[Asked, list[int]]]:
    """The asks with a value to write, each with its paragraphs, in the order they are written: on one property a
    broader part first and a part it strictly contains after it. Two asks of one property with different values
    whose paragraphs overlap otherwise are held (which wins is not the request's to read). Asks of a part this
    document lacks go to ``done.absent``; asks as the examples have it are only read back."""
    placed: list[tuple[Asked, list[int]]] = []
    for ask in asks:
        where = part_paragraphs(data, ask)
        if not where:
            done.absent.append(ask)
            done.read_back.append(read_back(data, ask, where))
        elif ask.value is None:
            done.read_back.append(read_back(data, ask, where))
        else:
            placed.append((ask, where))
    for (a, wa), (b, wb) in itertools.combinations(placed, 2):
        x, y = set(wa), set(wb)
        if a.prop == b.prop and a.value != b.value and x & y and not (x < y or y < x):
            raise Held(format_check.CODE, f"{name}: asks_overlap:{a.part}_{a.prop}|{b.part}_{b.prop}")
    return sorted(placed, key=lambda aw: (aw[0].prop, -len(aw[1])))


@dataclass
class Reformatted:
    """A document written again: its bytes (None: already so), the note codes applied as asked, each ask's
    read-back (``read_back``), and the asks whose part this document does not have (applied elsewhere, or held
    by format_pass when no document has it)."""

    data: bytes | None
    notes: list[str] = field(default_factory=list)
    read_back: list[str] = field(default_factory=list)
    absent: list[Asked] = field(default_factory=list)
    untouched: bool = False
    restore: str = ""  # why a rewritten paragraph kept its new XML (format_effect.restored); "": none


def _outside_moved(before: bytes, after: bytes, where: set[int]) -> str:
    """Why ``after`` is not ``before`` everywhere outside the paragraphs ``where`` (each other part of the file,
    each other paragraph, and everything between paragraphs, byte for byte), as a code; "" when nothing else
    moved."""
    with zipfile.ZipFile(io.BytesIO(before)) as a, zipfile.ZipFile(io.BytesIO(after)) as b:
        if sorted(a.namelist()) != sorted(b.namelist()):
            return "outside_changed:parts"
        moved = [n for n in a.namelist() if n != "word/document.xml" and a.read(n) != b.read(n)]
    if moved:
        return "outside_changed:part"
    was, now = read_xml(before), read_xml(after)
    ps, qs = spans(was, "w:p"), spans(now, "w:p")
    if len(ps) != len(qs):
        return "outside_changed:paragraph_count"
    at_a = at_b = 0
    for i, (p, q) in enumerate(zip(ps, qs)):
        if was[at_a : p.start] != now[at_b : q.start]:
            return f"outside_changed:between:{i}"
        if i not in where and was[p.start : p.end] != now[q.start : q.end]:
            return f"outside_changed:paragraph:{i}"
        at_a, at_b = p.end, q.end
    return "" if was[at_a:] == now[at_b:] else "outside_changed:end"


# ---- the whole --------------------------------------------------------------------------------------------------


def reformat(name: str, data: bytes, ref: reference.Reference | None, asks: list[Asked]) -> Reformatted:
    """``data`` with what the request asked and nothing else, proven. A specific ask (a value of spacing or
    underlining on a named part) writes that property on that part only: the proof is the asked value on the
    part and everything else byte for byte as delivered. Only an ask of the formatting as the examples have it
    ("fix the formatting": a value of None) brings the document to the firm's examples, proven against them.
    A document with none of the asked parts is ``untouched`` and never filed again. Raises Held, its reason in
    codes."""
    general = any(a.value is None for a in asks)
    if general:
        if ref is None or not ref.examples:
            raise Held(NO_EXAMPLE, f"{name}: no example of the firm's to take its formatting from")
        if ref.firm.unsettled:
            raise Held(format_check.UNSETTLED, f"{name}: {format_check.unsettled_why(ref.firm)}")
        written = format_apply.revised(data, ref) if ref.lib is not None else format_apply.apply(data, ref.firm)
        if isinstance(written, str):
            raise Held(format_check.CODE, f"{name}: {written}")
        written, restore = _only_effective(data, written, ref)
    else:
        written, restore = data, ""
    done = Reformatted(None, restore=restore)
    placed = _placed(name, written, asks, done)
    if not general and not placed:
        done.untouched = True
        return done
    for ask, where in placed:  # a paragraph already showing the asked value is left as it is
        written = _set(written, ask, _off(written, ask, where))
    skip: set[int] = set()
    for i, (ask, where) in enumerate(placed):  # every ask re-checked on its own paragraphs once all are written
        own = sorted(set(where) - {j for later, w in placed[i + 1 :] if later.prop == ask.prop for j in w})
        if not _holds(written, ask, own):
            raise Held(format_check.CODE, f"{name}: asked_not_written:{read_back(written, ask, own)}")
        done.read_back.append(read_back(written, ask, own))
        done.notes.append(NOTE_CODES[("caption" if ask.part == "caption" else "document", ask.prop)])
        skip |= set(where)
    moved = proven(data, written)
    if moved:
        raise Held(format_check.CODE, f"{name}: written again, {moved}")
    if general:
        unlike = _rest_unlike(written, ref.firm, skip) if ref is not None and ref.firm.settled else ""
        if unlike:
            raise Held(format_check.CODE, f"{name}: rest_unlike_examples:{unlike}"[:300])
    else:
        outside = _outside_moved(data, written, skip)
        if outside:
            raise Held(format_check.CODE, f"{name}: {outside}")
    done.data = None if written == data else written
    done.untouched = done.data is None
    return done


def targets(docs: dict[str, Any], named_files: set[str]) -> list[Any]:
    """One format target per delivered document the request names by its kind of set (``named_files``), else per
    delivered document."""
    from packs.law_ca.documents.revise.named import Target

    files = sorted(named_files) if named_files else sorted(docs)
    return [Target(f, FORMAT, "whole") for f in files]


__all__ = ["CAPTION_EVIDENCE", "Reformatted", "caption_evidence", "read_back", "FORMAT", "NOTE_CODES", "NO_CHANGE", "NO_EXAMPLE", "STOPS", "Held", "part_paragraphs", "proven",
           "reformat", "targets"]  # fmt: skip
