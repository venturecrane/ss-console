"""Nothing a filed Word file carries comes from a document it was built from that is not this matter's own.

A draft is often built by starting from one of the firm's own filed documents: a form, or a finished example
from another matter. The words are rewritten; the file's hidden data is not. Word and the firm's case system
keep that data beside the words: the document properties (title, subject, author, company, a template path,
a hyperlink base), the case system's custom properties (the source matter's ids), the document variables a
form's answers are stored in, custom XML data parts, a picture of the source's first page (the thumbnail), its
tracked changes with their authors, and its comments. Drafts built that way were filed carrying another
matter's case-system ids (2026-12-23), because the filing scrub (``file_marks.scrub``) removed only marks of
ours, and nothing in the drafting or filing path reset a borrowed file.

WHERE THE FILE CAME FROM decides what is reset, and code knows it two ways (:func:`own`): the filing is a new
version of a file of this matter (``revises``), or the file's own hidden data names this matter's case-system
id. Either is this matter's own document, and keeps its own properties, variables, template, tracked changes
and comments (a revision the firm asked for as a redline among them). Anything else may be a library example
or another matter's file, and code cannot tell which; no code in this repository writes a custom property, a
document variable, a custom XML part, a tracked change or a comment into a document it files (the drafting
renderer, the form builder ``smokeball_connector/form_docx.py`` and the format step ``format_strict.py``, which
drops an example's tracked changes, set none), so every one such a file holds came from what it was built from.

* :func:`reset`: for every Word file, the thumbnail (with its relationship and content type) goes. For a file
  not this matter's own also every custom property, document variable, the attached template, the mail-merge
  link, every custom XML part and its data bindings, and every comment (its parts and its marks in the words);
  every describing word of the core and app properties is emptied, what stays said, not what goes: the clock
  stamps and the revision count (:data:`KEPT_CORE`), the program's name and the document's counts and flags
  (:data:`KEPT_APP`), and the hyperlink list only when every link in it is one the document itself shows.
  Tracked changes are resolved: an insertion's words kept, a deletion's dropped, a formatting change's old
  formatting dropped, so no struck text and no author survives. A field whose result Word reads from the data
  this empties (``word_elements.READING_FIELDS``) is locked, so it keeps the words it shows. Every other part, and every
  style and format part, is copied byte for byte; a file with nothing to reset comes back byte for byte.
* :func:`findings`: what refuses, two kinds. ``field_reads_removed_data`` (the lead's to fix): a file not this
  matter's own shows, in a field or a bound content control, words that the hidden data being removed holds:
  words of the document it was built from, which no scrub can rewrite. ``hidden_data_left`` (SMD's, never the
  lead's): after the reset a part still holds what it should have removed, read by parsing each part
  (namespace prefixes as written never matter). No unknown id is ever taken for another matter's.

Stdlib only, as the whole package is; parts are read with ``safe_xml`` and changed as bytes, so every part
this does not change is copied byte for byte. Element names are matched by local name with any prefix.
"""

from __future__ import annotations

import html
import io
import posixpath
import re
import zipfile

from records_contract import safe_xml, word_elements

#: A file not this matter's own shows words of the hidden data the filing removes: the lead types them plainly.
FIELD = "field_reads_removed_data"
#: The reset left what it should have removed: a defect of ours, sent to SMD, never the lead's to fix.
LEFT = "hidden_data_left"
CODES = (FIELD, LEFT)

CORE, APP, CUSTOM = "docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"
SETTINGS, SETTINGS_RELS, TYPES = "word/settings.xml", "word/_rels/settings.xml.rels", "[Content_Types].xml"
CUSTOM_XML, THUMBNAIL = "customXml/", "docProps/thumbnail"
#: The core properties that stay: when the file was made, saved and printed, and how often it was saved.
KEPT_CORE = frozenset({"created", "modified", "lastPrinted", "revision"})
#: The app properties that stay: the program that saved it and the document's own counts and flags. Its
#: hyperlink list (``HLinks``) stays only when every link in it is one the document shows (:func:`_links_shown`).
KEPT_APP = frozenset(
    {
        "Application", "AppVersion", "DocSecurity", "ScaleCrop", "LinksUpToDate", "SharedDoc",
        "HyperlinksChanged", "HeadingPairs", "TotalTime", "Pages", "Words", "Characters",
        "CharactersWithSpaces", "Lines", "Paragraphs",
    }
)  # fmt: skip
HLINKS = "HLinks"
#: The settings that link a file to data outside its words: a form's stored answers, its template, a merge.
LINK_SETTINGS = ("docVars", "attachedTemplate", "mailMerge")
#: A case-system id as the firm's system writes one: a GUID, with or without braces, any case.
CASE_ID = re.compile(r"(?i)(?<![0-9a-f-])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f-])")
#: The parts whose words a reader sees.
_STORY = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
#: The parts of a file's comments and of the people who wrote them or its tracked changes.
_COMMENTS = re.compile(r"word/(?:comments\w*|people)\.xml$")
_TEXT = re.compile(rb">([^<]+)<")
_REL = re.compile(
    rb"<"
    + word_elements.ANY
    + rb"Relationship\b[^>]*?/>|<"
    + word_elements.ANY
    + rb"Relationship\b[^>]*>.*?</"
    + word_elements.ANY
    + rb"Relationship>",
    re.S,
)
_TYPE_ENTRY = re.compile(rb"<" + word_elements.ANY + rb"Override\b[^>]*?/>")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# -- the properties ------------------------------------------------------------------------------------------------


def _blank_children(xml: bytes, kept: frozenset[str]) -> bytes:
    """Every top-level child of the part's root whose name is not in ``kept`` keeps its tag and loses its words."""
    try:
        names = {_local(el.tag) for el in safe_xml.parse(xml)}
    except safe_xml.Refused:
        return xml
    for name in sorted(names - kept):
        for _start, inner, close, _end in reversed(word_elements.spans(xml, name)):
            xml = xml[:inner] + _TEXT.sub(b"><", b">" + xml[inner:close] + b"<")[1:-1] + xml[close:]
    return xml


def _strings(el: safe_xml.Element) -> list[str]:
    return [(e.text or "").strip() for e in el.iter() if (e.text or "").strip()]


def _links_shown(parts: dict[str, bytes]) -> set[str]:
    """Every link the document shows: each hyperlink relationship's target of a story part, each bookmark."""
    out: set[str] = set()
    for name, xml in parts.items():
        if name.startswith("word/_rels/") and _STORY.match("word/" + name.rsplit("/", 1)[-1][: -len(".rels")]):
            for m in _REL.finditer(xml):
                if b"/hyperlink" in m.group(0) and (t := re.search(rb'\sTarget="([^"]*)"', m.group(0))):
                    out.add(html.unescape(t.group(1).decode("utf-8", "replace")))
        elif _STORY.match(name):
            p = word_elements.w_prefix(xml)
            marks = b"".join(xml[s:e] for s, _i, _c, e in word_elements.spans(xml, "bookmarkStart", p))
            out |= {html.unescape(v.decode()) for v in re.findall(rb"\s" + p + rb'name="([^"]*)"', marks)}
    return out


def _hlinks_shown(app: bytes, shown: set[str]) -> bool:
    try:
        lists = [el for el in safe_xml.parse(app) if _local(el.tag) == HLINKS]
    except safe_xml.Refused:
        return False
    return all(v.isdigit() or v in shown for el in lists for v in _strings(el))


# -- the package: parts, relationships, content types -------------------------------------------------------------


def _dropped(name: str, own: bool) -> bool:
    """Whether a part goes: the thumbnail always; for a file not this matter's own, its custom properties, custom
    XML data and comments too."""
    if name.startswith(THUMBNAIL):
        return True
    return not own and (name == CUSTOM or name.startswith(CUSTOM_XML) or bool(_COMMENTS.match(name)))


def _target(rels: str, target: str) -> str:
    """The part a relationship of ``rels`` targets, as a package name."""
    if target.startswith("/"):
        return target[1:]
    base = posixpath.dirname(posixpath.dirname(rels))
    return posixpath.normpath(posixpath.join(base, target))


def _drop_rels(rels: str, xml: bytes, gone: set[str], used: bytes | None = None) -> bytes:
    """A relationships part without each relationship that targets a part that goes, or (``used``: the part the
    relationships belong to) that the part no longer names by its id."""

    def keep(m: re.Match[bytes]) -> bytes:
        rel = m.group(0)
        target = re.search(rb'\sTarget="([^"]*)"', rel)
        external = re.search(rb'\sTargetMode="External"', rel)
        if target and not external and _target(rels, html.unescape(target.group(1).decode())) in gone:
            return b""
        rid = re.search(rb'\sId="([^"]*)"', rel)
        if used is not None and rid and b'"' + rid.group(1) + b'"' not in used:
            return b""
        return rel

    return _REL.sub(keep, xml)


def _drop_types(xml: bytes, gone: set[str]) -> bytes:
    def keep(m: re.Match[bytes]) -> bytes:
        name = re.search(rb'\sPartName="/?([^"]*)"', m.group(0))
        return b"" if name and name.group(1).decode() in gone else m.group(0)

    return _TYPE_ENTRY.sub(keep, xml)


# -- the reset -----------------------------------------------------------------------------------------------------


def _reset_part(name: str, xml: bytes, shown: set[str]) -> bytes:
    """A part of a file not this matter's own, as filed."""
    if name == CORE:
        return _blank_children(xml, KEPT_CORE)
    if name == APP:
        return _blank_children(xml, KEPT_APP | ({HLINKS} if _hlinks_shown(xml, shown) else set()))
    if name == SETTINGS:
        for setting in LINK_SETTINGS:
            xml = word_elements.edit(xml, setting, keep_inner=False, p=word_elements.w_prefix(xml))
        return xml
    if _STORY.match(name):
        return _story(name, xml)
    return xml


def _story(name: str, xml: bytes) -> bytes:
    resolved = word_elements.resolved(xml)
    return word_elements.lock(resolved, list(word_elements.fields(name, resolved)))


def _parts(data: bytes) -> tuple[list[zipfile.ZipInfo], dict[str, bytes]] | None:
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        infos = src.infolist()
        parts = {i.filename: src.read(i.filename) for i in infos}
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError):
        return None
    return (infos, parts) if "word/document.xml" in parts else None


def reset(data: bytes, own: bool = False) -> bytes:
    """The Word file as filed (module doc): ``own`` when it is this matter's own document (:func:`own`). The same
    bytes when there is nothing to reset, or when the bytes are not a readable Word package. Every other part is
    copied byte for byte, in its order."""
    read = _parts(data)
    if read is None:
        return data
    infos, parts = read
    gone = {n for n in parts if _dropped(n, own)}
    shown = _links_shown(parts)
    fixed: dict[str, bytes] = {}
    for n, b in parts.items():
        if n in gone:
            continue
        if not own and n.endswith(".xml"):
            b = _reset_part(n, b, shown)
        if n.endswith(".rels"):
            b = _drop_rels(n, b, gone)
        if n == TYPES:
            b = _drop_types(b, gone)
        fixed[n] = b
    if SETTINGS_RELS in fixed:
        fixed[SETTINGS_RELS] = _drop_rels(SETTINGS_RELS, fixed[SETTINGS_RELS], gone, used=fixed.get(SETTINGS, b""))
    if not gone and all(fixed[n] == parts[n] for n in parts):
        return data
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in infos:
            if info.filename in fixed:
                out.writestr(info, fixed[info.filename], compress_type=info.compress_type)
    return buf.getvalue()


# -- what the file holds, read by parsing --------------------------------------------------------------------------


def _hidden(parts: dict[str, bytes]) -> list[str]:
    """Every value the file's hidden data holds that a reset of a file not this matter's own removes: its
    describing properties (not a kept stamp or count), its custom properties, document variables and custom XML
    data."""
    out: list[str] = []
    for name, xml in parts.items():
        kept = {CORE: KEPT_CORE, APP: KEPT_APP | {HLINKS}}.get(name, frozenset())
        try:
            if name in (CORE, APP, CUSTOM) or name.startswith(CUSTOM_XML):
                root = safe_xml.parse(xml)
                out += [t for el in root if _local(el.tag) not in kept for t in _strings(el)]
            elif name == SETTINGS:
                out += [
                    v
                    for el in safe_xml.parse(xml).iter()
                    if _local(el.tag) == "docVar"
                    for k, v in el.attrib.items()
                    if _local(k) == "val" and v.strip()
                ]
        except safe_xml.Refused:
            continue
    return [v.strip() for v in out if v.strip()]


def own(data: bytes, matter: str, revises: bool = False) -> bool:
    """Whether the file is this matter's own document: a new version of one of its files, or a file whose own
    hidden data names this matter's case-system id."""
    if revises:
        return True
    want = matter.strip().strip("{}").casefold()
    read = _parts(data)
    if not want or read is None:
        return False
    return want in {m.group(0).casefold() for v in _hidden(read[1]) for m in CASE_ID.finditer(v)}


def _names(xml: bytes, ns: bytes = word_elements.W_NS) -> set[str]:
    """The local names of every element of the part in namespace ``ns`` (Word's own unless named)."""
    want = "{" + ns.decode()
    return {_local(el.tag) for el in safe_xml.parse(xml).iter() if el.tag.startswith(want)}


def left(data: bytes, own_file: bool = False) -> list[str]:
    """What a file as filed still holds that :func:`reset` removes, each named; [] when nothing is left. Read by
    parsing every part it could be in, so a part written with any namespace prefix is read the same."""
    read = _parts(data)
    if read is None:
        return []
    parts = read[1]
    out: list[str] = ["thumbnail"] if any(n.startswith(THUMBNAIL) for n in parts) else []
    if own_file:
        return out
    try:
        if any(n == CUSTOM or n.startswith(CUSTOM_XML) for n in parts):
            out.append("custom properties or custom XML data")
        if any(_COMMENTS.match(n) for n in parts):
            out.append("comments")
        if SETTINGS in parts and _names(parts[SETTINGS]) & set(LINK_SETTINGS):
            out.append("document variables, template or mail merge")
        if _hidden(parts):
            out.append("document properties")
        story = set().union(*(_names(b) for n, b in parts.items() if _STORY.match(n)))
        if story & {*word_elements.DROPPED, *word_elements.UNWRAPPED} - {"dataBinding"}:
            out.append("tracked changes or comment marks")
        if "dataBinding" in story:
            out.append("data bindings")
        if (
            APP in parts
            and HLINKS in {_local(el.tag) for el in safe_xml.parse(parts[APP])}
            and not _hlinks_shown(parts[APP], _links_shown(parts))
        ):
            if any(_strings(el) for el in safe_xml.parse(parts[APP]) if _local(el.tag) == HLINKS):
                out.append("hyperlinks the document does not show")
    except safe_xml.Refused:
        out.append("a part that could not be read")
    return out


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def findings(data: bytes, matter: str, revises: bool = False) -> list[dict[str, object]]:
    """What refuses the Word file (module doc): ``{"code", "what"}`` each, ``"fixable": False`` on what the lead
    cannot fix. ``data``: the file as made, before the filing scrub. [] for bytes that are not a Word package."""
    read = _parts(data)
    if read is None:
        return []
    mine = own(data, matter, revises)
    out: list[dict[str, object]] = []
    if not mine:
        values = {_fold(v) for v in _hidden(read[1])}
        for name, xml in read[1].items():
            if _STORY.match(name):
                for f in [*word_elements.fields(name, xml), *word_elements.bound(name, xml)]:
                    if _fold(f.shows) and _fold(f.shows) in values:
                        out.append({"code": FIELD, "what": f"{name} ({f.reads})"})
    gone = left(reset(data, own=mine), own_file=mine)
    if gone:
        out.append({"code": LEFT, "what": ", ".join(gone), "fixable": False})
    return out


__all__ = [
    "CASE_ID", "CODES", "FIELD", "KEPT_APP", "KEPT_CORE", "LEFT", "LINK_SETTINGS", "findings",
    "left", "own", "reset",
]  # fmt: skip
