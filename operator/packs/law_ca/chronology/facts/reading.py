"""A visit's pages read as fact rows: the chunks, the reply parsed, the gap run's request. $0, no model.

Ported from the old route (``runners/tasks/tasks/medchron/visits/fact_chunks.py`` and the parse half of
``fact_rows.py``), unchanged in what it does; the parity test runs both on the same made-up packets until
the old route is removed.

THE OLD READER (2026-12-10). The kind no longer keeps a packet as a text: the cut builds it as a structure and
every step reads that (``facts.packet``). These text functions stay as the reader of a packet a job kept as a
text before then (``facts.packet.Legacy``), of the old route's packets (``chron_keymatch``) and of the parity
tests, and the carrier's text is held byte for byte to what they read on ordinary data.

THE PACKET. One visit's pages as one text: a ``[visit ...]`` line (the visit's date of service and
facility as code holds them), then each print under ``=== FILE: <file name> (fileId <id>) ===`` with
``[p.N]`` page marks. A block may carry ``[context ...]`` or ``[addendum: ...]`` lines under its header.

CHUNKS (``chunks``). A packet is read in chunks of at most ``PAGES`` pages (12, as scored on 2026-12-05):
cut at FILE and page boundaries, never inside a page; each opens with the packet's own ``[visit ...]``
line, and a chunk that starts inside a FILE block repeats that block's header and its marker lines, so
every row still cites the file it was read from. 0 reads the packet whole.

THE REPLY (``valid``). ``{"rows": [...], "codes", "billing", "conflicts", "left_out"}`` (a bare list is
read as its rows). A row is ``{cat, fact, neg, file, p}`` with its key (``concept, site, side, status,
value, when``); one that does not parse (an unknown category, no clause, no page of a file the chunk's
FILE headers name) is dropped and counted, never guessed at (``on_pages``, ``rows_of``). A row's page
comes from the chunk it was read in: a row on a page the chunk does not show is dropped, never kept
because another chunk shows that page.

THE GAP RUN (``gap_request``). After a chunk's facts run, one more run on the same pages lists the rows
found so far and asks only for the facts no listed row states.
"""

from __future__ import annotations

import json
import re
from typing import Any

from packs.law_ca.chronology.facts.rows import CATS, Row

#: Pages a chunk holds at most; 0 reads a packet whole.
PAGES = 12
#: A FILE header. The fileId runs to the header's last ") ===": the kind renders a file's name as its fileId
#: (``visit_steps.render``), and a firm's file name often holds a bracket ("Report (1).pdf").
_FILE = re.compile(r"^=== FILE: (.+?) \(fileId (.*)\) ===$")
_PAGE = re.compile(r"^\[p\.(\d+)\]")
_LISTED = "[rows already listed from these pages; return only facts none of them states]"


def _units(packet: str) -> tuple[str, list[tuple[str, str, str]]]:
    """(the packet's opening, [(FILE block head, page key, page text)]) in order."""
    lines = packet.splitlines()
    k = next((n for n, ln in enumerate(lines) if _FILE.match(ln.strip())), len(lines))
    opening, units = "\n".join(lines[:k]).rstrip() + "\n\n", []
    head: list[str] = []
    page: list[str] = []
    for ln in lines[k:]:
        if _FILE.match(ln.strip()) or _PAGE.match(ln.strip()):
            if page:
                units.append(("\n".join(head), f"{head[0]}|{page[0]}", "\n".join(page).rstrip()))
            head, page = ([ln] if _FILE.match(ln.strip()) else head), ([] if _FILE.match(ln.strip()) else [ln])
        elif page:
            page.append(ln)
        else:
            head.append(ln)
    if page:
        units.append(("\n".join(head), f"{head[0]}|{page[0]}", "\n".join(page).rstrip()))
    return opening, units


def chunks(packet: str, most: int = PAGES) -> list[str]:
    """The packet's extract chunks, each at most `most` pages; the packet itself when `most` is 0 or it fits."""
    opening, units = _units(packet)
    if most <= 0 or len({u[1] for u in units}) <= most:
        return [packet]
    out: list[list[tuple[str, str, str]]] = [[]]
    for u in units:
        if len({x[1] for x in out[-1]} | {u[1]}) > most:
            out.append([])
        out[-1].append(u)
    texts = []
    for group in out:
        body, cur = [], None
        for head, _key, text in group:
            if head != cur:
                body += ["", head] if body else [head]
                cur = head
            body.append(text)
        texts.append(opening + "\n".join(body).strip("\n") + "\n")
    return texts


def gap_request(chunk: str, rows: list[Row]) -> str:
    """The chunk's pages, then the rows found so far on them."""
    return f"{chunk.rstrip()}\n\n{listed_rows(rows)}"


def listed_rows(rows: list[Row]) -> str:
    """The rows found so far, under the line that says what they are (the gap request's second half)."""
    listed = [{"id": r.id, "cat": r.cat, "fact": r.fact} for r in rows]
    return f"{_LISTED}\n{json.dumps(listed, indent=1, ensure_ascii=False)}\n"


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


def page_texts(packet: str) -> dict[tuple[str, int], str]:
    """{(file name, page): the lines the packet gives that page}, each page as its ``[p.N]`` mark opens it: a
    page another visit shares holds only this packet's lines of it."""
    out: dict[tuple[str, int], str] = {}
    for head, _key, text in _units(packet)[1]:
        f, (mark, *rest) = _FILE.match(head.splitlines()[0].strip()), text.split("\n")
        p = _PAGE.match(mark.strip())
        if f and p:
            at, body = (f.group(1), int(p.group(1))), "\n".join([mark.strip()[p.end() :].strip(), *rest]).strip()
            out[at] = f"{out[at]}\n{body}" if at in out else body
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


def codes(replies: list[dict[str, Any]]) -> str:
    """The visit's ICD codes, as its replies print them, once each; ``--`` when none."""
    got = [str(c).strip() for r in replies for c in r.get("codes") or [] if isinstance(c, str) and str(c).strip()]
    return ", ".join(dict.fromkeys(got)) or "--"


__all__ = ["LISTS", "PAGES", "chunks", "codes", "gap_request", "headers", "key_fields", "on_pages", "pages",
           "rows_of", "valid"]  # fmt: skip
