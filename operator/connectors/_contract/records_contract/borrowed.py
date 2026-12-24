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
version of a file of this matter (``revises``), or the file's own hidden data names this matter's case-system id.
Either is this matter's own document, and keeps its own properties, variables, template, tracked changes and
comments (a revision the firm asked for as a redline among them). Matching the firm's accepted library base never
makes a file own (a base can itself still carry another matter's ids, variables or struck text): it clears only the
refusal of a field showing removed data, and only when the same field (its kind and the name it reads) of a base
shows the same words (``bases``: the files accepted into the firm's Document Library as bases, read from the
library's accepted record, never a kept example of another matter). The base's SHOWN words are compared, never its
hidden data, so a base the reset cleaned and a raw one excuse alike: a firm's footer showing its name through a
property files, the field locked to the words it shows.

MARKUP MADE IN THIS JOB is kept by the one rule code can decide: a tracked change or comment dated at or after the
row's start (``since``, Word's own ``w:date`` stamp) was made in this job; one dated before, or with no date, came
with the source and is removed. What is removed is never silent: :func:`notes` counts it ("N tracked changes and
M comments"), which the lead's check and the job's note to the attorney read. Anything else may be a library example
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
* :func:`findings`: what refuses, two kinds. ``field_reads_removed_data`` (the lead's to fix): a field or a bound
  content control shows another matter's case-system id (:data:`CASE_ID`, this matter's own excepted), in any file;
  or, in a file not this matter's own, shows words that the hidden data being removed holds (words of the document
  it was built from, which no scrub can rewrite) where no accepted base's same field shows the same words. A
  starting paper that is another matter's finished document is never in ``bases``, so it never excuses
  (review of #4869, 2026-12-24: a footer showing another matter's client name through a custom property).
  ``hidden_data_left`` (SMD's, never the lead's): after the reset a part still holds what it should have removed,
  read by parsing each part (namespace prefixes as written never matter). No unknown id is ever taken for another
  matter's.

Stdlib only, as the whole package is; parts are read with ``safe_xml`` and changed as bytes, so every part
this does not change is copied byte for byte. Element names are matched by local name with any prefix.
"""

from __future__ import annotations

import functools
import html
import io
import posixpath
import re
import zipfile

from records_contract import ole, safe_xml, word_elements, word_parts

#: A field shows hidden data the filing removes, or another matter's case-system id: the lead types them plainly.
FIELD = "field_reads_removed_data"
#: The reset left what it should have removed: a defect of ours, sent to SMD, never the lead's to fix.
LEFT = "hidden_data_left"
CODES = (FIELD, LEFT)
#: Tracked changes and comments a file not this matter's own came with, removed by the reset: a counted note, for
#: the lead and the check to read, never a refusal and never silent.
NOTE = "source_markup_removed"

CORE, APP, CUSTOM = "docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"
TYPES = word_parts.TYPES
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
#: Which parts hold words, settings, comments or another Word file: read from the package (records_contract.word_parts).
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
_DATE = re.compile(rb'\s(?:[\w.-]+:)?date="([^"]+)"')
_ID = re.compile(rb'\s(?:[\w.-]+:)?id="([^"]+)"')
_COMMENT_TAG = re.compile(rb"<(?:[\w.-]+:)?comment")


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


def _links_shown(parts: dict[str, bytes], m: word_parts.Parts) -> set[str]:
    """Every link the document shows: the target of each hyperlink relationship a story part names, each bookmark."""
    out: set[str] = set()
    for name in m.story:
        for link in _REL.finditer(parts.get(word_parts.rels_of(name), b"")):
            rid = re.search(rb'\sId="([^"]*)"', link.group(0))
            named = rid is not None and _shown(rid.group(1), parts.get(name, b""))
            if named and b"/hyperlink" in link.group(0) and (t := re.search(rb'\sTarget="([^"]*)"', link.group(0))):
                out.add(html.unescape(t.group(1).decode("utf-8", "replace")))
        if xml := parts.get(name):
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


# -- the markup made in this job ----------------------------------------------------------------------------------


def _after(tag: bytes, since: str) -> bool:
    """Whether a mark's own date (``w:date``, Word's UTC stamp) is at or after ``since`` (the row's start)."""
    d = _DATE.search(tag)
    return bool(since and d and d.group(1).decode("ascii", "replace")[:19] >= since[:19])


def _ours_comments(parts: dict[str, bytes], since: str, m: word_parts.Parts) -> dict[str, set[bytes]]:
    """For each comments part, the ids of its comments written at or after ``since``: the job's own."""
    out: dict[str, set[bytes]] = {}
    for name in m.comments if since else ():
        xml = parts[name]
        tags = [xml[s:i] for s, i, _c, _e in word_elements.spans(xml, "comment", word_elements.w_prefix(xml))]
        if ids := {g.group(1) for t in tags if _after(t, since) and (g := _ID.search(t))}:
            out[name] = ids
    return out


def _kept(since: str, ids: set[bytes]) -> word_elements.Kept | None:
    """What of a part's markup is the job's own and kept: a tracked change dated at or after ``since``, and the
    marks of a comment that is (by its id, in the part's own comments). None: nothing is."""
    if not since:
        return None

    def kept(tag: bytes) -> bool:
        if _COMMENT_TAG.match(tag):
            got = _ID.search(tag)
            return bool(got and got.group(1) in ids)
        return _after(tag, since)

    return kept


def _kept_in(name: str, since: str, m: word_parts.Parts, ours: dict[str, set[bytes]]) -> word_elements.Kept | None:
    """The kept rule of a story part (its own comments part's ids) or of a comments part (its ids)."""
    return _kept(since, ours.get(m.comments_of.get(name, name), set()))


def _markup(parts: dict[str, bytes], since: str, m: word_parts.Parts) -> tuple[int, int]:
    """(tracked changes, comments) the file holds that are not the job's own (written before ``since``)."""
    ours = _ours_comments(parts, since, m)
    changes = sum(word_elements.changes(parts[n], _kept_in(n, since, m, ours)) for n in m.story)
    comments = 0
    for name in m.comments:
        xml = parts[name]
        tags = [xml[s:i] for s, i, _c, _e in word_elements.spans(xml, "comment", word_elements.w_prefix(xml))]
        comments += sum(1 for t in tags if not ((g := _ID.search(t)) and g.group(1) in ours.get(name, set())))
    return changes, comments


def removed(data: bytes, own: bool = False, since: str = "") -> tuple[int, int]:
    """(tracked changes, comments) :func:`reset` removes from the file: none from this matter's own."""
    read = _parts(data)
    if own or read is None:
        return (0, 0)
    changes, comments = _markup(read[1], since, word_parts.read(read[1]))
    for name in word_parts.read(read[1]).packages:  # a Word file held inside this one is reset as a file
        inner = removed(read[1][name], own, since)
        changes, comments = changes + inner[0], comments + inner[1]
    return changes, comments


# -- the package: parts, relationships, content types -------------------------------------------------------------


def _dropped(name: str, own: bool, m: word_parts.Parts, ours: dict[str, set[bytes]]) -> bool:
    """Whether a part goes: the thumbnail always; for a file not this matter's own, its custom properties, custom
    XML data and comments too (a folder's comments kept where the job wrote one of its own there, ``ours``)."""
    if name.startswith(THUMBNAIL):
        return True
    mine = any(posixpath.dirname(c) == posixpath.dirname(name) for c in ours)
    return not own and (name == CUSTOM or name.startswith(CUSTOM_XML) or (name in m.comments and not mine))


def _drop_rels(rels: str, xml: bytes, gone: set[str], used: bytes | None = None) -> bytes:
    """A relationships part without each relationship that targets a part that goes, or (``used``: the part the
    relationships belong to) that the part no longer names by its id."""

    def keep(m: re.Match[bytes]) -> bytes:
        rel = m.group(0)
        target = re.search(rb'\sTarget="([^"]*)"', rel)
        external = re.search(rb'\sTargetMode="External"', rel)
        if target and not external and word_parts.target(rels, html.unescape(target.group(1).decode())) in gone:
            return b""
        rid = re.search(rb'\sId="([^"]*)"', rel)
        if used is not None and rid and b'"' + rid.group(1) + b'"' not in used:
            return b""
        return rel

    return _REL.sub(keep, xml)


def _externals(xml: bytes) -> list[tuple[bytes, bytes, str]]:
    """(the relationship, its id, its type) of each relationship of ``xml`` that leaves the package."""
    out = []
    for m in _REL.finditer(xml):
        rel = m.group(0)
        if re.search(rb'\sTargetMode="External"', rel):
            rid, kind = re.search(rb'\sId="([^"]*)"', rel), re.search(rb'\sType="([^"]*)"', rel)
            out.append((rel, rid.group(1) if rid else b"", kind.group(1).decode("utf-8", "replace") if kind else ""))
    return out


def _shown(rid: bytes, owner: bytes) -> bool:
    """Whether the part a relationship belongs to names it by its id."""
    return bool(rid) and b'"' + rid + b'"' in owner


def _drop_links(xml: bytes, owner: bytes) -> bytes:
    """A relationships part without each link out of the package that its part never names: an unshown target is
    hidden data like any other (a template's or another matter's path), and goes from a file not this matter's own."""
    for rel, rid, _kind in _externals(xml):
        if not _shown(rid, owner):
            xml = xml.replace(rel, b"", 1)
    return xml


def _link_left(parts: dict[str, bytes]) -> list[str]:
    """What a file not this matter's own still links to that it should not: a link out of the package its part never
    names, or one it uses for something other than a hyperlink the reader sees whose target carries a case-system id
    (a linked picture or object named for another matter). A hyperlink the document shows is the document's."""
    out = []
    for rels, xml in sorted(parts.items()):
        if not rels.endswith(".rels"):
            continue
        owner = parts.get(word_parts.owner_of(rels), b"")
        for rel, rid, kind in _externals(xml):
            if not _shown(rid, owner):
                out.append(f"an external link the document does not show ({rels})")
            elif not kind.endswith("/hyperlink") and CASE_ID.search(html.unescape(rel.decode("utf-8", "replace"))):
                out.append(f"an external link naming a case-system id ({rels})")
    return out


def _objects_left(parts: dict[str, bytes], m: word_parts.Parts, own_file: bool, since: str) -> list[str]:
    """What the embedded OLE objects carry that the filing cannot reset (records_contract.ole): a Word file inside
    one is read by the same rule, a Word 97 file inside one of a file not this matter's own cannot be reset, and an
    object that cannot be read safely is never filed unread."""
    out = []
    for name in sorted(m.objects):
        found = ole.read(parts[name])
        if found is None:
            out.append(f"{name}: an embedded object that could not be read")
            continue
        for stream, package in found.packages:
            out += [f"{name}/{stream}: {what}" for what in left(package, own_file, since)]
        out += [f"{name}: a Word 97 file inside, which cannot be reset" for _w in found.word97 if not own_file]
    return out


def _drop_types(xml: bytes, gone: set[str]) -> bytes:
    def keep(m: re.Match[bytes]) -> bytes:
        name = re.search(rb'\sPartName="/?([^"]*)"', m.group(0))
        return b"" if name and name.group(1).decode() in gone else m.group(0)

    return _TYPE_ENTRY.sub(keep, xml)


# -- the reset -----------------------------------------------------------------------------------------------------


def _reset_part(name: str, xml: bytes, shown: set[str], m: word_parts.Parts, kept: word_elements.Kept | None = None
                ) -> bytes:  # fmt: skip
    """A part of a file not this matter's own, as filed: ``kept`` keeps the job's own markup."""
    if name == CORE:
        return _blank_children(xml, KEPT_CORE)
    if name == APP:
        return _blank_children(xml, KEPT_APP | ({HLINKS} if _hlinks_shown(xml, shown) else set()))
    if name in m.settings:
        for setting in LINK_SETTINGS:
            xml = word_elements.edit(xml, setting, keep_inner=False, p=word_elements.w_prefix(xml))
        return xml
    if name in m.story:
        return _story(name, xml, kept)
    if name in m.comments and kept is not None:
        return word_elements.edit(xml, "comment", keep_inner=False, p=word_elements.w_prefix(xml), kept=kept)
    return xml


def _story(name: str, xml: bytes, kept: word_elements.Kept | None = None) -> bytes:
    resolved = word_elements.resolved(xml, kept)
    return word_elements.lock(resolved, list(word_elements.fields(name, resolved)))


def _parts(data: bytes) -> tuple[list[zipfile.ZipInfo], dict[str, bytes]] | None:
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        infos = src.infolist()
        parts = {i.filename: src.read(i.filename) for i in infos}
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError):
        return None
    return (infos, parts) if "word/document.xml" in parts else None


def reset(data: bytes, own: bool = False, since: str = "") -> bytes:
    """The Word file as filed (module doc): ``own`` when it is this matter's own document (:func:`own`); ``since``
    the row's start, when known: a tracked change or comment of a file not this matter's own dated at or after it
    is the job's own and kept. The same bytes when there is nothing to reset, or when the bytes are not a readable
    Word package. Every other part is copied byte for byte, in its order."""
    read = _parts(data)
    if read is None:
        return data
    infos, parts = read
    m = word_parts.read(parts)
    ours = {} if own else _ours_comments(parts, since, m)
    gone = {n for n in parts if _dropped(n, own, m, ours)}
    shown = _links_shown(parts, m)
    fixed: dict[str, bytes] = {}
    for n, b in parts.items():
        if n in gone:
            continue
        if n in m.packages:
            b = reset(b, own=own, since=since)  # a Word file inside this one, reset as a file
        elif not own and n.endswith(".xml"):
            b = _reset_part(n, b, shown, m, _kept_in(n, since, m, ours))
        if n.endswith(".rels"):
            b = _drop_rels(n, b, gone)
        if n == TYPES:
            b = _drop_types(b, gone)
        fixed[n] = b
    for s in m.settings:  # a settings part's template link goes with the setting that named it
        if (rels := word_parts.rels_of(s)) in fixed:
            fixed[rels] = _drop_rels(rels, fixed[rels], gone, used=fixed.get(s, b""))
    for rels in [n for n in fixed if n.endswith(".rels")] if not own else []:  # links out its parts never name
        fixed[rels] = _drop_links(fixed[rels], fixed.get(word_parts.owner_of(rels), b""))
    if not gone and all(fixed[n] == parts[n] for n in parts):
        return data
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in infos:
            if info.filename in fixed:
                out.writestr(info, fixed[info.filename], compress_type=info.compress_type)
    return buf.getvalue()


# -- what the file holds, read by parsing --------------------------------------------------------------------------


def _pairs(parts: dict[str, bytes], m: word_parts.Parts | None = None) -> set[tuple[str, str, str]]:
    """Every value the file's hidden data holds that a reset of a file not this matter's own removes, with where it
    is held: (part, property, value). Its describing properties (not a kept stamp or count), its custom properties,
    document variables and custom XML data."""
    out: set[tuple[str, str, str]] = set()
    m = m or word_parts.read(parts)
    for name, xml in parts.items():
        kept = {CORE: KEPT_CORE, APP: KEPT_APP | {HLINKS}}.get(name, frozenset())
        try:
            if name in (CORE, APP, CUSTOM) or name.startswith(CUSTOM_XML):
                part = CUSTOM_XML if name.startswith(CUSTOM_XML) else name
                for el in safe_xml.parse(xml):
                    key = el.attrib.get("name") or _local(el.tag)
                    out |= {(part, key, t) for t in _strings(el)} if _local(el.tag) not in kept else set()
            elif name in m.settings:
                for el in safe_xml.parse(xml).iter():
                    if _local(el.tag) == "docVar":
                        got = {_local(k): v.strip() for k, v in el.attrib.items()}
                        out |= {(name, got.get("name", ""), got["val"])} if got.get("val") else set()
        except safe_xml.Refused:
            continue
    return out


def _hidden(parts: dict[str, bytes]) -> set[str]:
    return {_fold(v) for _p, _k, v in _pairs(parts)}


def _fields_shown(parts: dict[str, bytes]) -> set[tuple[str, str, str]]:
    """Each reading field and bound control of a package's story parts: (kind, the name it reads, its words)."""
    out = set()
    for name in word_parts.read(parts).story:
        if xml := parts.get(name):
            for f in [*word_elements.fields(name, xml), *word_elements.bound(name, xml)]:
                out.add((f.kind, f.reads.casefold(), _fold(f.shows)))
    return out


@functools.lru_cache(maxsize=4)
def _base_shown(bases: tuple[bytes, ...]) -> frozenset[tuple[str, str, str]]:
    """What the fields of the firm's accepted library bases show, as a reader sees them: the words survive the
    reset (it locks every such field), so a cleaned base and a raw base give the same answer."""
    return frozenset(x for b in bases if (read := _parts(b)) is not None for x in _fields_shown(read[1]))


def own(data: bytes, matter: str, revises: bool = False) -> bool:
    """Whether the file is this matter's own document: a new version of one of its files, or a file whose own hidden
    data names this matter's case-system id. A file matching the firm's library base is never own by that alone:
    a base can itself still carry another matter's data."""
    if revises:
        return True
    read = _parts(data)
    if read is None:
        return False
    pairs = _pairs(read[1])
    want = matter.strip().strip("{}").casefold()
    return bool(want) and want in {m.group(0).casefold() for _p, _k, v in pairs for m in CASE_ID.finditer(v)}


def _names(xml: bytes, ns: bytes = word_elements.W_NS) -> set[str]:
    """The local names of every element of the part in namespace ``ns`` (Word's own unless named)."""
    want = "{" + ns.decode()
    return {_local(el.tag) for el in safe_xml.parse(xml).iter() if el.tag.startswith(want)}


def left(data: bytes, own_file: bool = False, since: str = "") -> list[str]:
    """What a file as filed still holds that :func:`reset` removes, each named; [] when nothing is left. Read by
    parsing every part it could be in, so a part written with any namespace prefix is read the same."""
    read = _parts(data)
    if read is None:
        return []
    parts = read[1]
    m = word_parts.read(parts)
    out: list[str] = ["thumbnail"] if any(n.startswith(THUMBNAIL) for n in parts) else []
    for name in sorted(m.packages):  # a Word file inside this one is read as a file
        out += [f"{name}: {what}" for what in left(parts[name], own_file, since)]
    out += _objects_left(parts, m, own_file, since)
    if own_file:
        return out
    out += _link_left(parts)
    try:
        if any(n == CUSTOM or n.startswith(CUSTOM_XML) for n in parts):
            out.append("custom properties or custom XML data")
        changes, comments = _markup(parts, since, m)
        ours = _ours_comments(parts, since, m)
        if comments or (not ours and m.comments):
            out.append("comments")
        if any(_names(parts[s]) & set(LINK_SETTINGS) for s in m.settings):
            out.append("document variables, template or mail merge")
        if _pairs(parts, m):
            out.append("document properties")
        story = set().union(*(_names(parts[n]) for n in m.story))
        if changes or (not ours and any(n.startswith("comment") for n in story)):
            out.append("tracked changes or comment marks")
        if "dataBinding" in story:
            out.append("data bindings")
        if (
            APP in parts
            and HLINKS in {_local(el.tag) for el in safe_xml.parse(parts[APP])}
            and not _hlinks_shown(parts[APP], _links_shown(parts, m))
        ):
            if any(_strings(el) for el in safe_xml.parse(parts[APP]) if _local(el.tag) == HLINKS):
                out.append("hyperlinks the document does not show")
    except safe_xml.Refused:
        out.append("a part that could not be read")
    return out


def other_ids(text: str, matter: str) -> set[str]:
    """The case-system ids in ``text`` that are not this matter's own."""
    return {i.casefold() for i in CASE_ID.findall(text)} - {matter.casefold()}


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def findings(data: bytes, matter: str, revises: bool = False, bases: tuple[bytes, ...] = (), since: str = ""
             ) -> list[dict[str, object]]:  # fmt: skip
    """What refuses the Word file (module doc): ``{"code", "what"}`` each, ``"fixable": False`` on what the lead
    cannot fix. ``data``: the file as made, our own marks scrubbed; ``bases``: the firm's accepted library bases of
    the paper's slot. [] for bytes that are not a Word package."""
    read = _parts(data)
    if read is None:
        return []
    mine = own(data, matter, revises)
    out: list[dict[str, object]] = []
    removed_words = set() if mine else _hidden(read[1])
    firm = _base_shown(tuple(bases)) if removed_words else frozenset()
    for name in sorted(word_parts.read(read[1]).story):
        if xml := read[1][name]:
            for f in [*word_elements.fields(name, xml), *word_elements.bound(name, xml)]:
                shows = (f.kind, f.reads.casefold(), _fold(f.shows))
                if other_ids(f.shows, matter) or (shows[2] and shows[2] in removed_words and shows not in firm):
                    out.append({"code": FIELD, "what": f"{name} ({f.reads})"})
    gone = left(reset(data, own=mine, since=since), own_file=mine, since=since)
    if gone:
        out.append({"code": LEFT, "what": ", ".join(gone), "fixable": False})
    return out


def notes(data: bytes, matter: str, revises: bool = False, bases: tuple[bytes, ...] = (), since: str = ""
          ) -> list[dict[str, object]]:  # fmt: skip
    """The counted note of what markup the reset removes from a file not this matter's own (:data:`NOTE`): the
    tracked changes and comments it came with, never the job's own (dated at or after ``since``). [] for none."""
    del bases  # what the reset removes does not depend on the base: a base can carry another matter's markup
    changes, comments = removed(data, own(data, matter, revises), since)
    if not changes and not comments:
        return []
    what = f"{changes} tracked changes and {comments} comments"
    return [{"code": NOTE, "what": what, "say": f"Removed before filing: {what} the file this was built from carried."}]


__all__ = [
    "CASE_ID", "CODES", "FIELD", "KEPT_APP", "KEPT_CORE", "LEFT", "LINK_SETTINGS", "NOTE", "findings",
    "left", "notes", "other_ids", "own", "removed", "reset",
]  # fmt: skip
