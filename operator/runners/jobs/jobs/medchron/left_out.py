"""The administrative pages the map writer left out, as a value code can
check (``chronology.admin_pages: omit``).

WHY (2026-12-02). The firm asked for administrative pages (consent,
registration, insurance, privacy and release forms, signature and attestation
pages, patient-rights notices) to be left out of the entries, and for every
clinical page to stay. Whether a page is administrative is the writer's
decision (the design critique of the visit-once plan, issue 7). Without a
record of what it left out, a missing fact cannot be told from an omission by
rule, the Limitations sentence would assert a class was left out whether or
not one was, and the entry read would add the left-out pages back. So in the
omit form the writer returns, per window, a LEFT-OUT block listing each page
it left out and its class, from a closed list:

    ## LEFT-OUT
    <class> | (FILE: <file name>, p. <x>)      or  p. <x>-<y>
    none in this chunk                          when it left out nothing

Code (``split``) takes the block off the map before the map is written, so
every reader downstream sees the five blocks it always saw, and saves the
rows beside the map (``map-XX[-k].left_out.json``). A reply in the omit form
with no block, a malformed line, or a class outside the list is refused like
an emptied reply; so is a window that itemizes nothing and lists nothing
(``accounts_nothing``). The Limitations sentence names only the classes the
rows hold (``stages/limitations_rules._admin_left_out_lines``), and an
entry-read ``omitted`` finding on a listed page is discarded
(``exhibit_pages``, ``update/entry_read.parse``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import wording

BLOCK = "## LEFT-OUT"
#: The closed list of administrative pages the omit-form rule leaves out
#: (``prompts/depth-rule-admin-omitted.md``), each with the words the Limitations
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
_NONE = re.compile(r"^\s*none(?: in this chunk| observed)?\.?\s*$", re.I)
_LINE = re.compile(
    r"^\s*[-*]?\s*`?(?P<cls>[a-z_]+)`?\s*\|\s*\(FILE:\s*(?P<file>.+?),\s*pp?\.\s*(?P<a>\d+)"
    r"(?:\s*-\s*(?P<b>\d+))?\s*\)\s*$"
)
#: A run longer than this is not a page list (a misread line), so it is refused.
MAX_RUN = 2000


class Malformed(ValueError):
    """The omit-form reply carries no LEFT-OUT block, or a line code cannot read."""


def strip_block(text: str) -> tuple[str, str | None]:
    """(the map without its LEFT-OUT block, the block's body or None)."""
    at = text.find(BLOCK)
    if at < 0:
        return text, None
    nxt = text.find("\n## ", at + len(BLOCK))
    end = len(text) if nxt < 0 else nxt + 1
    return (text[:at] + text[end:]).rstrip("\n") + "\n", text[at + len(BLOCK) : end]


def split(text: str) -> tuple[str, list[dict[str, Any]] | None]:
    """(the map without its LEFT-OUT block, the rows), rows None when the
    reply carries no block. Raises ``Malformed`` on a line that is not a row
    or a class outside ``CLASSES``."""
    rest, body = strip_block(text)
    if body is None:
        return text, None
    rows: list[dict[str, Any]] = []
    for line in body.splitlines():
        if not line.strip() or _NONE.match(line):
            continue
        m = _LINE.match(line)
        if m is None:
            raise Malformed(f"a LEFT-OUT line is not `<class> | (FILE: <name>, p. <x>)`: {line.strip()[:120]}")
        cls = m.group("cls")
        if cls not in CLASSES:
            raise Malformed(f"a LEFT-OUT class is not one of {sorted(CLASSES)}: {cls}")
        a = int(m.group("a"))
        b = int(m.group("b") or a)
        if b < a or b - a > MAX_RUN:
            raise Malformed(f"a LEFT-OUT page run is not a run: {line.strip()[:120]}")
        rows += [{"file": m.group("file").strip(), "page": p, "class": cls} for p in range(a, b + 1)]
    return rest, rows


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
    """Why an omit-form reply is refused, or None (``split``, ``accounts_nothing``)."""
    try:
        rest, rows = split(text)
    except Malformed as exc:
        return str(exc)
    if rows is None:
        return "the reply carries no LEFT-OUT block"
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


def write_map(d: Path, map_name: str, text: str, omit: bool) -> str:
    """Write a map reply: in the omit form its LEFT-OUT block is saved beside
    the map and taken off it (a reply ``problem`` refuses never reaches here).
    Returns the text written. The include form writes the reply as it came.
    A reply that ran out (``max_tokens``, which repair sets aside) can carry a
    cut-off block: it is taken off and nothing is recorded as left out."""
    if omit:
        try:
            text, rows = split(text)
        except Malformed:
            text, rows = strip_block(text)[0], []
        save(d, map_name, rows or [])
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


def _stem(name: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]{1,5}$", "", str(name).strip())


def exhibit_pages(slug_dir: Path, unit: str) -> set[tuple[int, int]]:
    """The current exhibit pages (exhibit, page) the unit's maps left out,
    through ``out/<unit>/page_map.json`` and the strip's drops. Anything that
    cannot be resolved is left out of the set, so a finding on it is kept."""
    rows = rows_of(Path(slug_dir) / "runs" / unit)
    if not rows:
        return set()
    try:
        from .audit.page_text import PageIndex

        idx = PageIndex(Path(slug_dir), unit)
    except (OSError, ValueError, KeyError):
        return set()
    want: dict[str, set[int]] = {}
    for r in rows:
        want.setdefault(_stem(r["file"]), set()).add(int(r["page"]))
    out: set[tuple[int, int]] = set()
    for e in idx.page_map:
        for f in e.get("files") or []:
            if "start_page" not in f:
                continue
            pages = want.get(_stem(f.get("file") or ""))
            for p in pages or ():
                if 1 <= p <= int(f.get("pages") or 0):
                    cur = idx.current_page(int(e["exhibit"]), int(f["start_page"]) + p - 1)
                    if cur is not None:
                        out.add((int(e["exhibit"]), cur))
    return out
