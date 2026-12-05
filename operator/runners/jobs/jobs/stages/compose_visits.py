"""`map` in the visit-first form: one request per visit packet, the parts of a large visit in order. Paid.

``visit_cut`` wrote the packets (``runs/<unit>/visits.json``,
``visit-packets/NNN.txt``); this sends each as chunk NNN through the same
composer as every other chunk set (``compose.prepare``, ``compose_todo``,
``finish``), so resume by content hash, the refusal ladder, the unread-pages
record and the batch path are unchanged. The system prompt is the writer's
(``map-system``) with the visit lines added (``prompts/map-visit-system.md``).

A visit too large for one packet was cut into parts at section-cluster
boundaries. The parts are sent in rounds: part 1 of every visit (and every
residual window) first, then part 2 of each visit whose part 1 is written,
carrying the entry written so far and told to add only what it lacks, and
so on. A later part's text therefore depends on the earlier part's answer,
and its chunk hash with it: a resumed run whose earlier answers are kept
sends the same bytes again and recomposes nothing.

Code counts the entries in each packet's answer. Part 1 must hold exactly
one; a later part one or none (nothing to add). A part 1 the fact-list writer
marked as holding no medical fact (``compose_facts.NO_FACT``) holds none; a
hold names why when the writer recorded it (``compose_facts.read``, ``held``).

After the writing, the one re-cut pass (``medchron/visits/recut``) runs when
it has an input: a packet answer with a count other than one (its entries'
own date lines become moves), a writer's ``NOT-THIS-VISIT`` row, or a
residual window's entry on a visit's date and facility. Code moves a whole
section only where it finds another visit's heading date printed on it, and
joins same-date visits only on a shared encounter id or half their
shingles. The cut is rebuilt from the same files and saved index answers
($0), re-cut, and its packets written again; a packet whose text is
unchanged keeps its number and its map, and every other old packet's maps
are renamed ``.retired``. Only the new packets are composed. The re-cut runs
at most once per unit (``visit_recut.json`` records it). A count still
other than one after it holds the job at $0 (``EXIT_HELD``), naming the
packets in ``visit_holds.json``.

THE WRITER (``chronology.visit_writer``, recorded per unit by
``medchron/form.visit_writer``). `fact_list`, the default since 2026-12-04:
the visit packets go to ``compose_facts`` (each packet's facts as rows, joined
by code, the entry written once from the list), and only the residual windows
to the composer above, as prose. `prose`: every packet goes to the composer.
Either way the map files are the same shape, and the re-cut and the counts
that follow read them alike.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ..medchron import prompts
from ..medchron.visits import packets as K, record as R
from ..text_rules import DATE_HEAD, ENTRY_START
from . import visit_recut as RV
from .base import StageRun

#: Exit code: a packet's answer holds zero or several entries (HELD, ``medchron/dag``).
EXIT_HELD = 2
HOLDS = "visit_holds.json"
SO_FAR = (
    "[the entry written so far for this visit, from its earlier parts: state only what it does not; "
    "never repeat what it states]\n{entry}\n[end of the entry written so far]\n"
)


def applies(sr: StageRun, d: Path) -> bool:
    """The unit is in the visit-first form and ``visit_cut`` has written its packets."""
    return R.is_visit_first(sr.slug_dir, sr.unit.unit) and R.read(d) is not None


def system_prompt(base: str) -> str:
    return base.rstrip() + "\n\n" + prompts.raw("map-visit-system").strip() + "\n"


def map_texts(d: Path, i: int) -> list[str]:
    """Chunk `i`'s map texts: its whole map, else its parts in order."""
    from .compose import outputs_for

    whole, parts = outputs_for(d, i)
    paths = [whole] if whole.is_file() else parts
    return [p.read_text(encoding="utf-8") for p in paths if p.is_file()]


def entries_of(map_text: str) -> list[str]:
    from .assemble import section

    body = section(map_text, "ENTRIES")
    if not body or "none in this chunk" in body.lower()[:40]:
        return []
    return [c.strip() for c in ENTRY_START.split(body) if DATE_HEAD.match(c.strip())]


def _unread(map_text: str) -> bool:
    return "nothing extractable: not read" in map_text


def written_so_far(d: Path, rows: list[dict[str, Any]], vid: str, before: int) -> str:
    """The entry the visit's parts before part `before` wrote, in part order."""
    out = []
    for row in sorted((r for r in rows if r["vid"] == vid and r["part"] < before), key=lambda r: r["part"]):
        for txt in map_texts(d, int(row["i"])):
            out += entries_of(txt)
    return "\n\n".join(out)


def counts(d: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each visit packet whose answer holds a count of entries code does not accept."""
    from . import compose_facts as CF

    holds = []
    for row in rows:
        if row["kind"] != R.VISIT:
            continue
        allowed = {1} if int(row["part"]) == 1 else {0, 1}
        for txt in map_texts(d, int(row["i"])):
            if _unread(txt):
                continue
            n = K.entry_count(txt)
            if n not in allowed and not (n == 0 and CF.NO_FACT in txt):
                why = (CF.read(d, str(row["vid"])) or {}).get("held")
                holds.append({"i": row["i"], "vid": row["vid"], "part": row["part"], "entries": n,
                              **({"why": why} if why else {})})  # fmt: skip
    return holds


def _rows(d: Path) -> list[dict[str, Any]]:
    return [r for r in (R.read(d) or {}).get("packets") or [] if isinstance(r, dict)]


def run(sr: StageRun, d: Path, system: str, max_tokens: int) -> int:
    system = system_prompt(system)
    rows = _rows(d)
    sr.log(f"compose: {len(rows)} visit packets and residual windows (visit_cut), max_tokens={max_tokens}")
    if (d / HOLDS).is_file():  # a resume of a held map: never silently re-buy its entries (``map_resume``)
        from ..medchron import form as FORM
        from ..medchron.config import WRITER_FACTS
        from . import map_resume as MR

        sr = MR.guard(sr, d, rows, FORM.visit_writer(sr) == WRITER_FACTS)
    rc = _write(sr, d, rows, system, max_tokens)
    if rc:
        return rc
    if not (d / RV.RECORD).exists():
        if RV.run(sr, d, rows, counts(d, rows)):
            rows = _rows(d)
            rc = _write(sr, d, rows, system, max_tokens)
            if rc:
                return rc
    holds = counts(d, rows)
    p = d / HOLDS
    if holds:
        p.write_text(json.dumps(holds, indent=1) + "\n", encoding="utf-8")
        sr.log(f"MAP HELD {sr.unit.unit}: {len(holds)} visit packet(s) answered with a count of entries other than one")
        for h in holds[:8]:
            sr.log(
                f"  packet {h['i']} ({h['vid']} part {h['part']}): {h['entries']} entries"
                + (f": {h['why']}" if h.get("why") else "")
            )
        return EXIT_HELD
    p.unlink(missing_ok=True)
    return 0


def _write(sr: StageRun, d: Path, rows: list[dict[str, Any]], system: str, max_tokens: int) -> int:
    """The packets written by the unit's writer (see THE WRITER)."""
    from ..medchron import form as FORM
    from ..medchron.config import WRITER_FACTS
    from . import compose_facts as CF

    if FORM.visit_writer(sr) != WRITER_FACTS:
        return _compose(sr, d, rows, system, max_tokens)
    windows = [r for r in rows if r["kind"] != R.VISIT]
    rc = _compose(sr, d, windows, system, max_tokens) if windows else 0
    rc = CF.run(sr, d, rows) or rc
    prose = CF.prose_rows(d, rows)  # a visit with no row whose pages carry care (``compose_facts``)
    got = _compose(sr, d, prose, system, max_tokens) if prose else 0
    if prose and not got:
        _settle_prose(sr, d, prose)
    return got or rc


def _settle_prose(sr: StageRun, d: Path, prose: list[dict[str, Any]]) -> None:
    """A visit the prose writer was sent (``compose_facts.to_prose``) whose every map holds no entry: no medical
    fact after all (2026-12-05: a fax cover whose "Cc:" line read as a care heading). Recorded and left out as
    ``compose_facts`` leaves out a visit with no row, never a visit without an entry."""
    import re

    from . import compose_facts as CF
    from ..medchron.visits import fact_rows as FR

    by: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(prose, key=lambda r: int(r["part"])):
        by.setdefault(str(r["vid"]), []).append(r)
    for vid, mine in by.items():
        texts = [x for r in mine for x in map_texts(d, int(r["i"]))]
        if not texts or any(K.entry_count(x) for x in texts):
            continue
        # Pages the prose writer could not read are named unread in the Limitations already: never also "read".
        unread = any(_unread(x) for x in texts)
        pages: dict[str, set[int]] = {}
        for r in mine:
            for name, ps in FR.pages(R.packet_text(d, r)).items():
                pages.setdefault(name, set()).update(ps)
        from .compose import outputs_for

        whole, parts = outputs_for(d, int(mine[0]["i"]))
        first = whole if whole.is_file() else parts[0]
        body = first.read_text(encoding="utf-8")
        if not unread:
            first.write_text(re.sub(r"(?ms)^(##\s*ENTRIES\s*\n).*?(?=^##\s|\Z)",
                                    lambda m: f"{m.group(1)}{CF.NO_FACT}\n\n", body, count=1), encoding="utf-8")  # fmt: skip
        rec = {**(CF.read(d, vid) or {"vid": vid}), "no_fact": True, "prose_no_entry": True,
               "no_fact_pages": [] if unread else [[n, sorted(ps)] for n, ps in pages.items() if ps]}  # fmt: skip
        (d / CF.DIR / f"{vid}.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
        sr.log(f"compose: visit {vid}: the prose writer found no entry either; left out as holding no medical fact")


def _compose(sr: StageRun, d: Path, rows: list[dict[str, Any]], system: str, max_tokens: int) -> int:
    from . import compose as C

    agg = SimpleNamespace(truncated=[], refused=[], emptied=[], infra=False)
    last = max((int(r["parts"]) for r in rows), default=1)
    for part in range(1, last + 1):
        chunks = []
        for row in rows:
            if int(row["part"]) != part:
                continue
            text = R.packet_text(d, row)
            if part > 1:
                prev = [r for r in rows if r["vid"] == row["vid"] and int(r["part"]) == part - 1]
                if not prev or not C.produced(d, int(prev[0]["i"])):
                    sr.log(f"packet {row['i']}: part {part} of {row['vid']} waits for part {part - 1}")
                    continue
                text += "\n" + SO_FAR.format(entry=written_so_far(d, rows, row["vid"], part))
            chunks.append((int(row["i"]), text))
        todo = C.prepare(sr, d, chunks)
        sr.log(f"round {part}: {len(chunks) - len(todo)} packet(s) already composed, {len(todo)} to run")
        comp = C.compose_todo(sr, d, todo, system, max_tokens)
        agg.truncated += comp.truncated
        agg.refused += comp.refused
        agg.emptied += comp.emptied
        agg.infra = agg.infra or comp.infra
    return C.finish(sr, d, agg, [int(r["i"]) for r in rows])  # type: ignore[arg-type]
