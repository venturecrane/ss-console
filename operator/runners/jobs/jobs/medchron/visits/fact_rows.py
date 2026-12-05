"""The fact-list writer's extract: one packet's reply read as rows, and the
packet's map file written from it. $0, no model.

WHY (2026-12-04). Three real runs showed one prose request per visit cannot
be both complete and free of repeats: a tight word limit dropped medical
facts, a loose one repeated them. So each packet's pages are first listed as
rows (``prompts/visit-extract-system.md``), code joins the rows of every
packet of the visit (``facts_merge``), and the entry is written once from the
joined list (``fact_write``), never from the pages.

THE REPLY. ``{"rows": [...], "codes", "billing", "conflicts", "left_out"}``
(a bare list is read as its rows). A row is ``{cat, fact, neg, file, p}``; one
that does not parse (an unknown category, no clause, no page of a file the
packet's FILE headers name) is dropped and counted, never guessed at. A reply
that is not that shape is not valid (``valid``): ``saved_answers.ask`` asks
once more, then the stage fails resumable.

THE MAP FILE. Every packet gets the five blocks every map has (and the
LEFT-OUT block in the omit form, ``medchron/left_out``), so assemble, the
re-cut, coverage and the Limitations sentence read it unchanged. ENTRIES holds
the visit's one entry in its first part's map and ``none in this chunk`` in a
later part's; INDEX the entry's line with the visit's codes; BILLING-DATES and
CONFLICTS the packet's own lines; FILES-SEEN each FILE header of the packet,
``entries: 1`` for a file a row cites (every row's pages are cited in the
entry), else why nothing was taken.
"""

from __future__ import annotations

import re
from typing import Any

from ...stages.visit_check_rules import page_spec
from .facts_merge import CATS, Row

_FILE = re.compile(r"^=== FILE: (.+?) \(fileId ([^)]*)\) ===$")
_PAGE = re.compile(r"^\[p\.(\d+)\]")
#: Names a reply may use for a category.
SYNONYMS = {
    "hpi": "history", "allergy": "history", "allergies": "history", "symptom": "complaint", "symptoms": "complaint",
    "ros": "complaint", "examination": "exam", "vitals": "vital", "results": "result", "lab": "result",
    "imaging": "result", "diagnosis": "impression", "assessment": "impression", "medications": "medication",
    "procedure": "treatment", "instructions": "plan", "follow-up": "plan",
}  # fmt: skip
LISTS = ("codes", "billing", "conflicts", "left_out")


def headers(packet: str) -> list[tuple[str, str, str]]:
    """(header line, file name, file id) for each FILE header of the packet, in order, once each."""
    out: list[tuple[str, str, str]] = []
    for line in (packet or "").splitlines():
        m = _FILE.match(line.strip())
        if m and all(h[1] != m.group(1) for h in out):
            out.append((line.strip(), m.group(1), m.group(2)))
    return out


def pages(packet: str) -> dict[str, set[int]]:
    """{file name: the pages its ``[p.N]`` marks give}."""
    out: dict[str, set[int]] = {}
    name = ""
    for line in (packet or "").splitlines():
        if m := _FILE.match(line.strip()):
            name = m.group(1)
            out.setdefault(name, set())
        elif name and (m := _PAGE.match(line.strip())):
            out[name].add(int(m.group(1)))
    return out


def valid(data: Any, _attempt: int = 0) -> dict[str, Any] | None:
    """The reply as ``{"rows": [...], <lists>}``, or None when it is not that shape."""
    if isinstance(data, list):
        data = {"rows": data}
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return None
    out = {"rows": data["rows"]}
    for k in LISTS:
        v = data.get(k)
        out[k] = [x for x in v if isinstance(x, (str, dict))] if isinstance(v, list) else []
    return out


def _cat(raw: Any) -> str | None:
    c = str(raw or "").strip().lower()
    return c if c in CATS else SYNONYMS.get(c)


def _pages(raw: Any) -> list[int]:
    out: list[int] = []
    for x in raw if isinstance(raw, list) else [raw]:
        s = str(x).strip()
        if m := re.fullmatch(r"(\d+)\s*-\s*(\d+)", s):
            a, b = int(m.group(1)), int(m.group(2))
            out += list(range(a, b + 1)) if 0 <= b - a <= 50 else []
        elif s.isdigit():
            out.append(int(s))
    return out


#: The closed values of a row's key fields; anything else reads as "".
SIDES = frozenset({"left", "right", "bilateral"})
STATUSES = frozenset({"present", "absent", "historical", "family", "planned", "given", "ordered", "stopped",
                      "continued"})  # fmt: skip


def _field(raw: dict[str, Any], name: str, lower: bool = True) -> str:
    got = raw.get(name)
    text = " ".join(got.split()) if isinstance(got, str) else ""
    return text.lower() if lower else text


def key_of(raw: dict[str, Any]) -> dict[str, str]:
    """The row's canonical key (``facts_merge`` compares it exactly); a missing or unknown field is ""."""
    side, status = _field(raw, "side"), _field(raw, "status")
    return {"concept": _field(raw, "concept"), "site": _field(raw, "site"), "side": side if side in SIDES else "",
            "status": status if status in STATUSES else "", "value": _field(raw, "value", lower=False),
            "when": _field(raw, "when", lower=False)}  # fmt: skip


def key_fields(r: Row) -> dict[str, str]:
    """A row's canonical key as a dict, for the visit's record."""
    return {"concept": r.concept, "site": r.site, "side": r.side, "status": r.status, "value": r.value,
            "when": r.when}  # fmt: skip


def row_of(raw: Any, ids: dict[str, str], have: dict[str, set[int]], n: int, label: str) -> Row | None:
    """One reply row, or None when it does not parse."""
    if not isinstance(raw, dict):
        return None
    cat, fact = _cat(raw.get("cat") or raw.get("c")), str(raw.get("fact") or raw.get("t") or "").strip()
    name = str(raw.get("file") or "").strip()
    ps = [p for p in dict.fromkeys(_pages(raw.get("p"))) if p in have.get(name, set())]
    if cat is None or not fact or not ps:
        return None
    cites = tuple((ids[name], name, p) for p in ps)
    return Row(f"{label}.{n}", cat, fact, raw.get("neg") is True, cites, **key_of(raw))


def rows_of(reply: dict[str, Any], packet: str, label: str) -> tuple[list[Row], int]:
    """(the reply's rows, how many did not parse). `label` prefixes each row's id."""
    ids = {name: fid for _, name, fid in headers(packet)}
    have = pages(packet)
    got = [row_of(r, ids, have, n, label) for n, r in enumerate(reply.get("rows") or [], 1)]
    return [r for r in got if r is not None], sum(r is None for r in got)


def on_pages(raw_rows: list[Any], text: str) -> tuple[list[Any], int]:
    """(the reply rows that parse against the pages `text` shows, how many do not): a chunk's row on a page
    the chunk does not show is dropped and counted, never kept because another chunk shows that page."""
    ids = {name: fid for _, name, fid in headers(text)}
    have = pages(text)
    keep = [r for n, r in enumerate(raw_rows, 1) if row_of(r, ids, have, n, "c") is not None]
    return keep, len(raw_rows) - len(keep)


def _lines(items: list[Any], empty: str) -> str:
    out = [str(x).strip() for x in items if isinstance(x, str) and str(x).strip()]
    return "\n".join(out) if out else empty


def _left_out(items: list[Any]) -> str:
    out = []
    for x in items:
        if not isinstance(x, dict):
            continue
        ps = sorted(set(_pages(x.get("p"))))
        if ps and x.get("file"):  # one line a run: ``left_out.split`` reads one page or one range a line
            out += [f"{x.get('class')} | (FILE: {x['file']}, p. {span})" for span in page_spec(ps).split(", ")]
    return "\n".join(out) if out else "none in this chunk"


def seen(packet: str, reply: dict[str, Any], cited: set[str]) -> str:
    """The FILES-SEEN block: each FILE header with what was taken from it."""
    bills = " ".join(str(b) for b in reply.get("billing") or [])
    gone = {str(x.get("file")) for x in reply.get("left_out") or [] if isinstance(x, dict)}
    out = []
    for line, name, _ in headers(packet):
        n = bills.count(f"FILE: {name},")
        if name in cited:
            what = "entries: 1"
        elif n:
            what = f"entries: 0, billing-dates: {n}"
        elif name in gone:
            what = "nothing extractable: administrative pages only"
        else:
            what = "nothing extractable: no medical fact of this visit"
        out.append(f"{line} | {what}")
    return "\n".join(out)


def map_text(packet: str, reply: dict[str, Any], entry: str, index: str, cited: set[str], omit: bool) -> str:
    """The packet's map file (see the module's THE MAP FILE)."""
    blocks = [
        "## ENTRIES\n" + (entry or "none in this chunk"),
        "## INDEX\n" + (index or "none in this chunk"),
        "## BILLING-DATES\n" + _lines(reply.get("billing") or [], "none in this chunk"),
        "## CONFLICTS / REFERENCED-BUT-ABSENT\n" + _lines(reply.get("conflicts") or [], "none observed"),
        "## FILES-SEEN\n" + seen(packet, reply, cited),
    ]
    if omit:
        blocks.append("## LEFT-OUT\n" + _left_out(reply.get("left_out") or []))
    return "\n\n".join(blocks) + "\n"


def codes(replies: list[dict[str, Any]]) -> str:
    """The visit's ICD codes, as its replies print them, once each; ``--`` when none."""
    got = [str(c).strip() for r in replies for c in r.get("codes") or [] if isinstance(c, str) and str(c).strip()]
    return ", ".join(dict.fromkeys(got)) or "--"


__all__ = ["codes", "headers", "map_text", "pages", "rows_of", "seen", "valid"]
