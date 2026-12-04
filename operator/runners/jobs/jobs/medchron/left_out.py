"""The administrative pages the map writer left out, as a value code can
read (``chronology.admin_pages: omit``).

WHY (2026-12-02). The firm asked for administrative pages (consent,
registration, insurance, privacy and release forms, signature and attestation
pages, patient-rights notices) to be left out of the entries, and for every
clinical page to stay. Whether a page is administrative is the writer's
decision (the design critique of the visit-once plan, issue 7; that plan's
stage is replaced by visit-first, and the decision stands). Without a
record of what it left out, the Limitations sentence would assert a class
was left out whether or not one was. So in the omit form the writer returns,
per window, a LEFT-OUT block listing each page it left out and its class,
from a closed list:

    ## LEFT-OUT
    <class> | (FILE: <file name>, p. <x>)      or  p. <x>-<y>
    none in this chunk                          when it left out nothing

Code (``split``) takes the block off the map before the map is written, so
every reader downstream sees the five blocks it always saw, and saves the
rows beside the map (``map-XX[-k].left_out.json``). The rows feed one thing:
the Limitations sentence, which names only the classes they hold
(``stages/limitations_rules._admin_left_out_lines``). They never filter a
reviewer's findings: a finding that a fact is missing names a clinical fact,
which the rule keeps wherever it is printed (the bug review of PR 4314).

The list is read leniently, because it decides nothing but that sentence: a
line code cannot read, a class outside the list, or a file the window's
headers do not name exactly once records nothing; it never empties the map.
A map is refused only when it accounts for nothing (``accounts_nothing``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import wording

BLOCK = "## LEFT-OUT"
#: The closed list of administrative pages the omit-form rule leaves out
#: (``prompts/admin-pages-left-out.md``), each with the words the Limitations
#: sentence uses for it.
CLASSES: dict[str, str] = wording.ADMIN_LEFT_OUT_CLASSES
#: The map prompt's block, filled into ``{{LEFT_OUT_BLOCK}}`` in the omit form
#: only (the include form's prompt is byte-identical to before the setting).
INSTRUCTION = (
    "\n\n" + BLOCK + "\n(a sixth block, always present in this chronology's form: one line for each page or run of "
    "pages of one file that the DEPTH rule had you leave out as administrative, as `<class> | (FILE: <file name>, "
    "p. <x>)` or `<class> | (FILE: <file name>, p. <x>-<y>)`, the class exactly one of "
    + ", ".join(f"`{c}`" for c in CLASSES)
    + "; never list a clinical page; `none in this chunk` if you left nothing out)"
)
_NONE = re.compile(r"^\s*[-*]?\s*none(?: in this chunk| observed)?\.?\s*$", re.I)
_LINE = re.compile(
    r"^\s*[-*]?\s*`?(?P<cls>[a-z_]+)`?\s*\|\s*\(FILE:\s*(?P<file>.+?),\s*pp?\.\s*(?P<a>\d+)"
    r"(?:\s*[-–—]\s*(?P<b>\d+))?\s*\)\s*$"
)
#: A run longer than this is not a page list (a misread line): it records nothing.
MAX_RUN = 2000


def strip_block(text: str) -> tuple[str, str | None]:
    """(the map without its LEFT-OUT block, the block's body or None)."""
    at = text.find(BLOCK)
    if at < 0:
        return text, None
    nxt = text.find("\n## ", at + len(BLOCK))
    end = len(text) if nxt < 0 else nxt + 1
    return (text[:at] + text[end:]).rstrip("\n") + "\n", text[at + len(BLOCK) : end]


def split(text: str) -> tuple[str, list[dict[str, Any]]]:
    """(the map without its LEFT-OUT block, the rows it lists). A line that
    is not a row, a class outside ``CLASSES`` or a run that is not one
    records nothing."""
    rest, body = strip_block(text)
    rows: list[dict[str, Any]] = []
    for line in (body or "").splitlines():
        m = _LINE.match(line)
        if m is None or m.group("cls") not in CLASSES:
            continue
        a = int(m.group("a"))
        b = int(m.group("b") or a)
        if b < a or b - a > MAX_RUN:
            continue
        rows += [{"file": m.group("file").strip(), "page": p, "class": m.group("cls")} for p in range(a, b + 1)]
    return rest, rows


def _files(source: str) -> list[tuple[str, str | None]]:
    """(name, fileId) for each distinct FILE header in the window's text."""
    from ..stages.chunking import FILE_PARTS

    out: list[tuple[str, str | None]] = []
    for line in source.splitlines():
        m = FILE_PARTS.match(line.strip())
        if m and (m.group("name"), m.group("id")) not in out:
            out.append((m.group("name").strip(), m.group("id")))
    return out


def resolve(rows: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    """Each row tied to the one file of the window it names, with that file's
    id (``stages/fileref``: a name, or a name with its id marker). A row
    naming no file of the window, or a name two files share with no id to
    tell them apart, adds nothing."""
    from ..stages import fileref

    files = _files(source)
    ids = {i for _n, i in files if i}
    out: list[dict[str, Any]] = []
    for r in rows:
        name, fid = fileref.parse(r["file"], ids)
        hits = [(n, i) for n, i in files if (i == fid if fid else n == name)]
        if len(hits) == 1:
            out.append({**r, "file": hits[0][0], "file_id": hits[0][1]})
    return out


def _section(text: str, heading: str) -> str:
    at = text.find(heading)
    if at < 0:
        return ""
    nxt = text.find("\n## ", at + len(heading))
    return text[at + len(heading) : len(text) if nxt < 0 else nxt]


def _empty(section: str) -> bool:
    return all(not ln.strip() or _NONE.match(ln) for ln in section.splitlines())


def accounts_nothing(map_text: str, rows: list[dict[str, Any]]) -> bool:
    """True when a window itemizes nothing and lists nothing: no entry, no
    billing date, no LEFT-OUT row, and no FILES-SEEN line saying why its
    pages hold nothing (`nothing extractable`, `no dated encounter`)."""
    if rows or not _empty(_section(map_text, "## ENTRIES")) or not _empty(_section(map_text, "## BILLING-DATES")):
        return False
    seen = _section(map_text, "## FILES-SEEN").lower()
    return "nothing extractable" not in seen and "no dated encounter" not in seen


def problem(text: str) -> str | None:
    """Why an omit-form reply is refused (it accounts for nothing), or None."""
    rest, rows = split(text)
    if accounts_nothing(rest, rows):
        return "the window itemizes nothing and lists nothing left out"
    return None


def record_path(d: Path, map_name: str) -> Path:
    """``map-03-2.md`` -> ``map-03-2.left_out.json``."""
    return Path(d) / (map_name[: -len(".md")] + ".left_out.json")


def save(d: Path, map_name: str, rows: list[dict[str, Any]]) -> None:
    p = record_path(d, map_name)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


def write_map(d: Path, map_name: str, text: str, omit: bool, source: str = "") -> str:
    """Write a map reply. In the omit form its LEFT-OUT block is taken off
    and its rows, resolved against the window's text `source` (``resolve``),
    are saved beside the map. Returns the text written. The include form
    writes the reply as it came."""
    if omit:
        text, rows = split(text)
        save(d, map_name, resolve(rows, source))
    else:
        record_path(d, map_name).unlink(missing_ok=True)
    (Path(d) / map_name).write_text(text, encoding="utf-8")
    return text


def rows_of(run_dir: Path) -> list[dict[str, Any]]:
    """Every row the unit's live maps left out (a record whose map is gone,
    set aside as truncated or cleared for a recompose, is not counted)."""
    out: list[dict[str, Any]] = []
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        return out
    for p in sorted(run_dir.glob("map-*.left_out.json")):
        if not (run_dir / (p.name[: -len(".left_out.json")] + ".md")).is_file():
            continue
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out += [r for r in rows if isinstance(r, dict) and r.get("class") in CLASSES and r.get("file")]
    return out


def classes_left_out(run_dir: Path) -> list[str]:
    """The classes the unit's maps actually left out, in ``CLASSES`` order."""
    got = {r["class"] for r in rows_of(run_dir)}
    return [c for c in CLASSES if c in got]
