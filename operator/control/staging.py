"""Another matter's hidden values, taken out of each new Word file before it is checked.

A new document begins as a copy of one of the firm's finished papers, and brings that paper's hidden values with it:
the document's properties, its variables and the data the firm's own automation keeps in it. They are the old matter's.
``stage(row_home)`` is called once before every ``flow.run``, and blanks each hidden value that

- is the same, under the same name, as in the example the document was laid from (build.json ``starting``), and
- no other example on the shelf has under that name: a value two matters share is the firm's own, and stays.

Nothing here judges a value by how it looks: the firm's automation writes ids of its own into every paper. A value
that did not come from the example stays too, so a mark of ours is still there for the row that looks for it.

A place in the text can be tied to a hidden value, and Word then prints the value over the words. The ties go with
the values, and the words stay. A second pass over the same file changes nothing.
"""

from __future__ import annotations

import json
import os
import re
import zipfile
from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import unescape

#: (a value's name, the value) to whether it goes.
_Change = Callable[[str, str], bool]
_Said = set[tuple[str, str]]  # (a value's name, the value)

_LEAF = re.compile(r"<(?P<tag>[\w:.-]+)(?P<attrs>(?:\s[^<>]*)?)(?<!/)>(?P<text>[^<]+)</(?P=tag)>")
_ATTR = re.compile(r"""(?P<head>\s(?P<name>[\w:.-]+)\s*=\s*)(?P<q>["'])(?P<text>[^<]*?)(?P=q)""")
_TAG = re.compile(r"<[A-Za-z][^<>]*>")
_PROPERTY = re.compile(r"<(?P<tag>(?:\w+:)?property)\b(?P<attrs>[^<>]*)>(?P<body>.*?)</(?P=tag)>", re.S)
_VARIABLE = re.compile(r"<(?:\w+:)?docVar\b[^<>]*>")
_TIE = re.compile(r"<(?P<tag>(?:\w+:)?dataBinding)\b(?:[^<>]*/>|[^<>]*>.*?</(?P=tag)>)", re.S)
_PARTS = re.compile(r"<(?P<tag>(?:\w+:)?TitlesOfParts)\b.*?</(?P=tag)>", re.S)

#: What a document's properties say of the paper and who made it. The rest are counts, dates and the program's name.
_CORE = frozenset({"title", "subject", "creator", "keywords", "description", "lastModifiedBy", "category",
                   "contentStatus", "identifier"})  # fmt: skip
_APP = frozenset({"Company", "Manager", "HyperlinkBase"})
_DATA = re.compile(r"customXml/item\d+\.xml")
#: Data that says what may be kept, not what is: a list's schema, and Word's own list of sources.
_NO_VALUES = ("office/2006/metadata/contentType", "officeDocument/2006/bibliography")


def _local(tag: str) -> str:
    return tag.rpartition(":")[2]


def _plain(text: str) -> str:
    return unescape(text, {"&quot;": '"', "&apos;": "'"}).strip()


def _attribute(attrs: str, name: str) -> str:
    return next((_plain(m["text"]) for m in _ATTR.finditer(attrs) if _local(m["name"]) == name), "")


def _leaves(xml: str, prefix: str, theirs: _Change, only: frozenset[str] | None = None) -> str:
    def blank(m: re.Match[str]) -> str:
        name, text = _local(m["tag"]), _plain(m["text"])
        if not text or (only is not None and name not in only) or not theirs(f"{prefix}{name}", text):
            return m.group()
        return f"<{m['tag']}{m['attrs']}></{m['tag']}>"

    return _LEAF.sub(blank, xml)


def _attributes(xml: str, theirs: _Change) -> str:
    def tag(t: re.Match[str]) -> str:
        name = _local(re.split(r"[\s/>]", t.group()[1:], maxsplit=1)[0])

        def blank(m: re.Match[str]) -> str:
            text = _plain(m["text"])
            if m["name"].startswith("xmlns") or not text or not theirs(f"data:{name}@{_local(m['name'])}", text):
                return m.group()
            return f"{m['head']}{m['q']}{m['q']}"

        return _ATTR.sub(blank, t.group())

    return _TAG.sub(tag, xml)


def _custom(xml: str, theirs: _Change) -> str:
    """A property of words is left empty; one of a number or a date cannot be, and goes."""

    def one(m: re.Match[str]) -> str:
        leaf = _LEAF.search(m["body"])
        kind = _local(leaf["tag"]) if leaf else "bool"
        if (
            leaf is None
            or kind == "bool"
            or not theirs(f"custom:{_attribute(m['attrs'], 'name')}", _plain(leaf["text"]))
        ):
            return m.group()
        words = kind in ("lpwstr", "lpstr", "bstr")
        return m.group().replace(leaf.group(), f"<{leaf['tag']}></{leaf['tag']}>", 1) if words else ""

    return _PROPERTY.sub(one, xml)


def _variables(xml: str, theirs: _Change) -> str:
    def one(m: re.Match[str]) -> str:
        name, text = _attribute(m.group(), "name"), _attribute(m.group(), "val")
        if not text or not theirs(f"variable:{name}", text):
            return m.group()
        return _ATTR.sub(
            lambda a: f"{a['head']}{a['q']}{a['q']}" if _local(a["name"]) == "val" else a.group(), m.group()
        )

    return _VARIABLE.sub(one, xml)


def _part(name: str, xml: str, theirs: _Change) -> str:
    """One part with each hidden value ``theirs`` names blanked."""
    if name == "docProps/core.xml":
        return _leaves(xml, "core:", theirs, _CORE)
    if name == "docProps/app.xml":
        titles = _PARTS.sub(lambda m: _leaves(m.group(), "title:", theirs), xml)
        return _leaves(titles, "app:", theirs, _APP)
    if name == "docProps/custom.xml":
        return _custom(xml, theirs)
    if name == "word/settings.xml":
        return _variables(xml, theirs)
    if _DATA.fullmatch(name) and not any(n in xml for n in _NO_VALUES):
        return _attributes(_leaves(xml, "data:", theirs), theirs)
    return xml


def _open(data: bytes) -> list[tuple[zipfile.ZipInfo, bytes]] | None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            return [(i, z.read(i)) for i in z.infolist()]
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
        return None


def _text(xml: bytes) -> str | None:
    """None for a part not in UTF-8: it is copied as it is."""
    try:
        return xml.decode("utf-8")
    except UnicodeDecodeError:
        return None


def hidden(data: bytes) -> _Said:
    """Every hidden value of a Word file, by its name; none when it is not one."""
    found: _Said = set()

    def keep(name: str, value: str) -> bool:
        found.add((name, value))
        return False

    for info, xml in _open(data) or []:
        if (said := _text(xml)) is not None:
            _part(info.filename, said, keep)
    return found


def clean(data: bytes, starting: bytes, others: list[bytes]) -> bytes:
    """The file with the values only its starting example has blanked; the same bytes when it has none of them."""
    parts = _open(data)
    if parts is None:
        return data
    theirs = hidden(starting).difference(*(hidden(o) for o in others if o != starting))
    done: dict[str, bytes] = {}
    for info, xml in parts:
        said = _text(xml)
        if (
            said is not None
            and (now := _part(info.filename, said, lambda name, value: (name, value) in theirs)) != said
        ):
            done[info.filename] = now.encode("utf-8")
    if not done:
        return data
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info, xml in parts:
            said = _text(xml) if re.fullmatch(r"word/[^/]+\.xml", info.filename) else None
            if info.filename not in done and said is not None and "dataBinding" in said:
                xml = _TIE.sub("", said).encode("utf-8")
            z.writestr(info, done.get(info.filename, xml), compress_type=info.compress_type)
    return out.getvalue()


def _json(path: Path) -> dict[str, Any]:
    """What is there, if it is in form. A result or a record that is not is the checklist's to say, not this step's."""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _entries(said: dict[str, Any]) -> list[dict[str, Any]]:
    files = said.get("files")
    return [f for f in files if isinstance(f, dict)] if isinstance(files, list) else []


def _within(home: Path, said: Any) -> Path | None:
    path = (home / str(said or "")).resolve()
    return path if path.is_relative_to(home.resolve()) and path.is_file() else None


def _laid(home: Path) -> Iterator[tuple[str, Path, Path, list[Path]]]:
    """(name, the file, the example it began as, the shelf) of every new document. An exhibit is the matter's page,
    and a new version of a live file has that file's own values."""
    built = {str(e.get("name")): e for e in _entries(_json(home / "build.json"))}
    for f in _entries(_json(home / "result.json")):
        said = built.get(str(f.get("name")), {})
        path, start = _within(home, f.get("path")), _within(home, said.get("starting"))
        if path and start and path != start and said.get("exhibit") is not True and not f.get("revises"):
            shelf = said.get("examples")
            yield str(f["name"]), path, start, [p for x in shelf or [] if (p := _within(home, x))]


def stage(row_home: Path) -> list[str]:
    """The names of the files changed."""
    changed = []
    for name, path, start, shelf in _laid(row_home):
        data = path.read_bytes()
        now = clean(data, start.read_bytes(), [p.read_bytes() for p in shelf])
        if now != data:
            half = path.with_name(f".{path.name}.staging")
            half.write_bytes(now)
            os.replace(half, path)
            changed.append(name)
    return changed


__all__ = ["clean", "hidden", "stage"]
