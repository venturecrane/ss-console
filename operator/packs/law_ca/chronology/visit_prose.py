"""A visit whose fact reading returned no row while a page of it carries care, written as prose. $0 itself.

The old route's rule (``runners/tasks/tasks/stages/compose_facts.py``, A VISIT WITH NO ROW, and
``compose_visits._write``/``_settle_prose``): a real note may hold a fact the fact reading missed, so the visit
goes to the old route's prose writer instead of being left out. Its brief (``prose``) is that writer's own
words: the map prompt as the firm's settings filled it (``map-system`` with ``map-visit-system``), its heading
menu and word for the incident filled from the firm's form here.

One run per packet part, in order (key ``prose:<vid>.<part>``), the request ``inputs/request.txt``: the packet,
and for a later part the entry written so far (``SO_FAR``), as the old route asked. The answer is the map's five
blocks (``map.md``). Code reads its ENTRIES block (``entries_of``):

* one entry (a part may also have none, when it adds nothing): its first two lines are written again
  from the visit's key, date of service and facility (``rewrite``), and a later part's body is joined to the
  entry so far. The entry then goes through the page check (``pagecheck.run_visit``, with its one repair run)
  at ``check``. A prose entry is the only one checked there while ``visit_write.PAGE_CHECK`` is off: it has no
  rows, so nothing else checks its numbers against its pages.
* no entry at all: the visit holds no medical fact after all (the old route's ``_settle_prose``), and it is
  listed as such in the review notes.
* any other count: the old route held the map; here the job goes to help naming the visit.
"""

from __future__ import annotations

import json
import re
from typing import Any

from packs.law_ca.chronology import common, repeats, values
from packs.law_ca.chronology.visit_runs import Failed, Runs

SO_FAR = (
    "[the entry written so far for this visit, from its earlier parts: state only what it does not; "
    "never repeat what it states]\n{entry}\n[end of the entry written so far]\n"
)
ENTRY_LINE = re.compile(r"(?m)^\s*\d{2}/\d{2}/\d{4}\s*$")
ENTRY_START = re.compile(r"(?m)^(?=\d{2}/\d{2}/\d{4}\s*(?:\(|$))")
DATE_HEAD = re.compile(r"^(\d{2})/(\d{2})/(\d{4})")
MENU, INCIDENT = "{{HEADING_MENU}}", "{{WORDING:SUBJECT_INCIDENT}}"


def brief(version: str, headings: list[str], incident: str) -> str:
    """The prose writer's brief with the firm's heading menu (a JSON list, each heading one quoted string: a
    firm heading can hold a slash) and its word for the incident."""
    menu = json.dumps(list(headings), ensure_ascii=False)
    return common.brief("prose", version).replace(MENU, menu).replace(INCIDENT, incident)


def section(txt: str, name: str) -> str:
    m = re.search(rf"##\s*{name}\s*\n(.*?)(?=\n##\s|\Z)", txt, re.S)
    return m.group(1).strip() if m else ""


def entry_count(answer_text: str) -> int:
    """The entries in an answer's ``## ENTRIES`` block."""
    m = re.search(r"(?ms)^##\s*ENTRIES\s*$(.*?)(?=^##\s|\Z)", answer_text or "")
    return len(ENTRY_LINE.findall(m.group(1))) if m else 0


def entries_of(map_text: str) -> list[str]:
    body = section(map_text, "ENTRIES")
    if not body or "none in this chunk" in body.lower()[:40]:
        return []
    return [c.strip() for c in ENTRY_START.split(body) if DATE_HEAD.match(c.strip())]


def rewrite(text: str, date: str | None, facility: str, no_date: str) -> str:
    """The entry's first two lines written again from the visit's key: its date of service and its facility."""
    lines = text.splitlines()
    first = values.us_date(date) if date else no_date
    lines[0] = first + lines[0][10:] if len(lines[0]) >= 10 and date else first
    if facility and len(lines) > 1:
        head = lines[1]
        lines[1] = f"{facility} |{head.split('|', 1)[1]}" if "|" in head else f"{facility} | {head.strip()}"
    return "\n".join(lines)


class Held(Exception):
    """A part's answer held a count of entries code does not accept."""


def _text(ctx: Any, runs: Runs, key: str, brief_text: str, request: str) -> str:
    """One prose run's map.md; ``Failed`` when two runs left none."""
    for n, k in enumerate((key, f"{key}:again")):
        reply = ctx.work(k, brief_text, reads=[runs.text_input("request.txt", request)],
                         timeout_s=common.WRITE_TIMEOUT_S, max_cost_micros=common.VISIT_WRITE_CEILING_MICROS)  # fmt: skip
        runs.spent += common.usage(reply)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            raise Failed(k, str(reply.get("error_code") or "failed"))
        ref = next((f for f in reply.get("files") or [] if f.get("name") == "map.md"), None)
        if ref is not None:
            return ctx.kept(ref).decode("utf-8", errors="replace")
        if n == 0:
            runs.again.append(key)
    raise Failed(key, "no usable map.md, twice")


def write(ctx: Any, runs: Runs, v: dict[str, Any], packets: list[Any], brief_text: str, no_date: str) -> str | None:
    """The visit's entry from its packets, or None when the writer found no medical fact; ``Held`` on a count
    of entries code does not accept."""
    frags: list[dict[str, Any]] = []
    asked: list[str] = []  # the entries as the earlier parts wrote them: what a later part is shown
    for part, packet in enumerate(packets, 1):
        so_far = "\n\n".join(asked)
        request = packet.text() + ("\n" + SO_FAR.format(entry=so_far) if part > 1 else "")
        answer = _text(ctx, runs, f"prose:{v['vid']}.{part}", brief_text, request)
        n = entry_count(answer)
        if n not in (0, 1):  # none: no medical fact in this part (the old route's ``_settle_prose``)
            raise Held(f"the prose writer's answer for part {part} holds {n} entries, not one")
        got = entries_of(answer)
        asked += got
        if got:
            frags.append({"text": rewrite(got[0], v["date"], v["facility"], no_date)})
    if not frags:
        return None
    repeats.drop_repeats(frags)  # as the old route's assembly did, over the visit's fragments in order
    kept = [f["text"] for f in frags if f["text"]]
    return "\n\n".join([kept[0], *("\n".join(t.splitlines()[2:]).strip() for t in kept[1:])])
