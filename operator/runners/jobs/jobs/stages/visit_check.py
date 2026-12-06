"""`visit_check`: each visit's one entry checked against the pages of that visit.

Between ``merge`` and ``group``, visit-first form only (plan chron-visit-first,
step 4). Reads ``visits.json`` and the visit packets (``medchron/visits/
record``), ``entries.md`` and ``merged.md`` (assemble's single entries and
merge's joined ones, citations already ``(Exhibit N - p. M)``) and
``exhibit_map.json``. Code decides everything; the one paid call is a repair.

* Fabrication, per paragraph (``fabrication``): every number on a cited page;
  every negation with its object word in one sentence of a cited page; no
  positive finding a cited page states only negated; every citation a kept
  page of the visit. A number found only off the cited pages widens the
  citation to the kept pages printing its labelled clinical value
  (``values.clinical_values``, e.g. ``bp 142/88``), else to the first kept
  page whose numbers hold it. Not seen, by design: a change of wording with no number,
  negation, value or drug in it.
* Coverage (``coverage``): clinical values, drug names
  (``audit/anchors_drugs.txt``) and clinical negated findings (by the
  object's clinical words; never consent, financial, leaflet, form-field or
  instruction text, ``visit_check_negation``) the kept sections state and the
  entry does not. Grid lines (flowsheets,
  treatment logs) and home-medication lists are never items; set-aside
  prints are not kept sections, so they never are either.
* An entry no visit holds (a residual window's) gets the fabrication check
  against every page the packets carry, with the same widening, repair and
  hold; it skips coverage, having no visit sections to cover.
* The pure checks live in ``visit_check_rules``.
* Length (``medchron/visits/words``): a visit's entry over ``words.OVER``
  times the ceiling its packet stated is named in the repair request, told
  to remove repeats and administrative text only (it may drop a paragraph
  whose every number, negation, drug and finding word another paragraph
  states, and a shortened paragraph keeps every one it had). Still over
  after it is counted (``over_ceiling``), never held.
* One repair request per failing visit or residual entry (``visit-check-repair-system``): it
  names page ids, code writes the citations, and code re-checks every
  sentence it returns; a rejected one changes nothing. Answers are saved
  (``saved_answers``) under ``runs/<unit>/visit_answers/``.

What holds and what is reported (``levers.visit_check_hold``, HOLD_CLASSES;
default ``citation``, ``number``, ``repeats``): a citation of a page that is
not a kept, set-aside or addendum page of the visit; a number on no kept
page of the visit (one on another kept page widens the citation by code); a
visit with more than one entry, or a non-history visit with none. Negation,
"finding" and coverage problems are counted in ``reported_by_class`` and never
hold, unless the firm lists their class (``coverage`` then holds over
``visit_check_max_misses``). Which flags ask for the paid repair is its own
lever (``levers.visit_repair_on``, REPAIR_CLASSES; default ``citation``,
``number``, ``length``): a flag of another class is recorded, never asked.

Exits: 0 delivered (entries rewritten, a ``check`` counts row in visits.json);
2 held (a held class left after the repair, or a visit with no entry); 3 held
(a visit with more than one entry); 75 failed, resumable (a repair request
refused or cut off after its retries; saved answers kept). A held run leaves
the entries as merge wrote them. The record ``runs/<unit>/visit_check.json``
holds counts only, by class held and reported.

``python -m jobs.stages.visit_check measure <run dir>`` prints per visit the
fabrication problems and coverage misses by kind, residual entries on one line, $0, no model, and never a
word of the record (the threshold is set from it on the client workspace).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Hashable

from ..medchron.visits import words as W
from . import compose_facts as CF
from .visit_check_request import own_names, repair_request, request_pages, same_date, validator, with_cited
from .visit_check_rules import (
    CITES,
    FILE_CITE,
    TRAILING_CITES,
    Key,
    cite_text,
    cites_of,
    coverage,
    fabrication,
    items_of,
    key_pool,
    misses,
    negated_objects,
    number_keys,
    sentences,
    unfixable,
)


STAGE = "visit_check"
EXIT_HELD, EXIT_REPEAT, EXIT_INFRA = 2, 3, 75
#: Coverage misses a visit may keep after its repair (the firm's lever).
LEVER = "visit_check_max_misses"
DEFAULT_MAX_MISSES = 0
#: The classes a firm may set to hold (``levers.visit_check_hold``): a citation
#: of a page not the visit's; a number on no kept page of the visit; a visit
#: with more than one entry or a non-history visit with none; a negation; a
#: positive finding the cited pages state only negated; coverage misses over
#: ``visit_check_max_misses``. A class not held is reported, never held.
HOLD_CLASSES = ("citation", "number", "repeats", "negation", "finding", "coverage")
HOLD_LEVER = "visit_check_hold"
DEFAULT_HOLD = ("citation", "number", "repeats")
#: The flags that ask the model for a paid repair (``levers.visit_repair_on``); the others are recorded and
#: reported and never asked about. 2026-12-05: under the fact-list writer the coverage rule asked back what the
#: list leaves out on purpose and lengthened correct entries (105 repairs on one real job, most for coverage
#: or a finding); then 100 of 102 were for negation, 9 of 10 sampled false. So by default only a wrong citation
#: or number, or an entry over its ceiling, is. A ``bare_number`` (on another page only) is of the number class.
REPAIR_CLASSES = ("citation", "number", "negation", "finding", "coverage", "length")
REPAIR_LEVER = "visit_repair_on"
DEFAULT_REPAIR_ON = ("citation", "number", "length")
RECORD, ANSWERS, ORIG = "visit_check.json", "visit_answers", "visit_check"
FILES = ("entries.md", "merged.md")
PROMPT = "visit-check-repair-system"

__all__ = ["coverage", "fabrication", "run", "measure", "main"]


# ---- the stage's inputs ($0) -----------------------------------------------------------
@dataclass
class Entry:
    blocks: list[str]
    file: str
    vid: str = ""
    #: A HISTORY visit's entry, written by code from its own lines (``layout``): never checked or repaired.
    code: bool = False

    @property
    def text(self) -> str:
        return "\n\n".join(self.blocks)

    def paras(self) -> list[int]:
        return [i for i, b in enumerate(self.blocks) if i and CITES.search(b)]

    @property
    def iso(self) -> str:
        m = re.match(r"(\d{2})/(\d{2})/(\d{4})", self.blocks[0] if self.blocks else "")
        return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else ""

    @property
    def provider(self) -> str:
        lines = self.blocks[0].splitlines() if self.blocks else []
        return lines[1].split("|")[0].strip() if len(lines) > 1 else ""


def read_entries(text: str, file: str) -> list[Entry]:
    starts = [m.start() for m in re.finditer(r"(?m)^(?=\d{2}/\d{2}/\d{4}\s*(?:\(|$))", text)]
    chunks = [text[a:b] for a, b in zip(starts, starts[1:] + [len(text)])]
    return [Entry([b.strip() for b in re.split(r"\n\s*\n", c.strip()) if b.strip()], file) for c in chunks]


@dataclass
class VisitPages:
    vid: str
    date: str
    facility: str
    pages: dict[Key, str] = field(default_factory=dict)
    names: dict[Key, str] = field(default_factory=dict)  # page key -> its file name
    #: The visit's set-aside and addendum pages: a citation may name them; no text.
    also: set[Key] = field(default_factory=set)
    #: The word ceiling its packets stated (``words``); 0 when none was set.
    words: int = 0
    #: Pages no visit kept that print this visit's date (2026-12-05: the cut left some of a visit's own
    #: pages in the residual; its entry cites them truly). A citation of one counts as the visit's own.
    near: dict[Key, str] = field(default_factory=dict)


RESIDUAL = "residual"


def exhibit_ids(d: Path, exhibit: dict[str, int]) -> dict[str, int]:
    """{unit file id: exhibit number}. ``exhibit_map.json`` is keyed by the
    unit file's name joined to its extension (``assemble``), while a packet,
    ``visits.json`` and an entry's citation spell the file ``filing.full_name``
    (the extension once): a name that already ends in its extension is spelled
    two ways, so a packet's file is numbered by its id, never by its name."""
    from .coverage import file_key  # the exhibit map's own spelling

    units = Path(d).parent.parent / "units" / f"{Path(d).name}.json"
    try:
        rows = json.loads(units.read_text(encoding="utf-8")) if units.is_file() else []
    except (OSError, ValueError):
        rows = []
    out: dict[str, int] = {}
    for f in rows if isinstance(rows, list) else []:
        if not isinstance(f, dict) or f.get("id") is None:
            continue
        n = exhibit.get(file_key(f))
        if n is not None:
            out[str(f["id"])] = n
    return out


def _number(name: str, fid: str, exhibit: dict[str, int], ids: dict[str, int]) -> Hashable:
    return ids.get(fid) or exhibit.get(name, name)


def _also(v: dict[str, Any], exhibit: dict[str, int], ids: dict[str, int] | None = None) -> set[Key]:
    rows = [*(v.get("aside") or []), *(v.get("addenda") or []), *(v.get("kept") or [])]
    return {(_number(str(r.get("file")), str(r.get("file_id")), exhibit, ids or {}), int(p))
            for r in rows for p in r.get("pages") or []}  # fmt: skip


def _read_packet(path: Path, exhibit: dict[str, int], v: VisitPages, ids: dict[str, int] | None = None) -> None:
    """A packet's page texts into `v`, keyed (exhibit, page) where the file is
    numbered: by the file id its header carries (``exhibit_ids``), else its name."""
    name, fid, page = "", "", 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"=== FILE: (.+?) \(fileId ([^)]*)\) ===", line):
            name, fid = m.group(1), m.group(2).strip()
        elif m := re.fullmatch(r"\[p\.(\d+)\]", line.strip()):
            page = int(m.group(1))
        elif name and page and not line.startswith("[visit "):
            k: Key = (_number(name, fid, exhibit, ids or {}), page)
            v.pages[k] = v.pages.get(k, "") + line + "\n"
            v.names[k] = name


def visit_pages(run_dir: Path, rec: dict[str, Any], exhibit: dict[str, int]) -> dict[str, VisitPages]:
    """Each visit's kept page texts from its packets; under RESIDUAL, every page
    any packet carries (what a residual entry may cite)."""
    ids = exhibit_ids(Path(run_dir), exhibit)
    ceil = rec.get(W.KEY) or {}
    out = {str(v["vid"]): VisitPages(str(v["vid"]), str(v["date"]), str(v.get("facility") or ""),
                                     also=_also(v, exhibit, ids), words=int(ceil.get(str(v["vid"])) or 0))
           for v in rec.get("visits") or []}  # fmt: skip
    every = VisitPages(RESIDUAL, "", "")
    for row in rec.get("packets") or []:
        path = Path(run_dir) / str(row["file"])
        _read_packet(path, exhibit, every, ids)
        v = out.get(str(row.get("vid") or ""))
        if v is not None and row.get("kind") == "visit":
            _read_packet(path, exhibit, v, ids)
    out[RESIDUAL] = every
    kept = {k for vid, v in out.items() if vid != RESIDUAL for k in v.pages}
    unkept = {k: t for k, t in every.pages.items() if k not in kept}
    pools = {k: key_pool(t) for k, t in unkept.items()}
    for v in out.values():
        if v.vid != RESIDUAL and v.date:
            v.near = same_date(unkept, v.date, pools)
    return out


def packet_names(d: Path, ids: dict[str, int]) -> dict[str, int]:
    """{file name as packets spell it: exhibit}, from ``visits.json``'s rows (name and id)."""
    from ..medchron.visits import record as R

    rec = R.read(Path(d)) or {}
    rows = [w for v in rec.get("visits") or [] for w in (v.get("kept") or []) + (v.get("aside") or [])]
    rows += list(rec.get("residual") or [])
    return {str(r.get("file")): ids[str(r.get("file_id"))] for r in rows if str(r.get("file_id")) in ids}


def exhibit_cites(text: str, alias: dict[str, Hashable]) -> str:
    """Each ``(FILE: name, p. N)`` in a repair's text whose name numbers
    (``alias``) rewritten as ``(Exhibit K - p. N)``, as first-pass cites are."""

    def one(m: re.Match) -> str:
        keys = cites_of(m.group(0), alias)
        return cite_text(keys) if keys and all(isinstance(k, int) for k, _ in keys) else m.group(0)

    return FILE_CITE.sub(one, text or "")


def _fkey(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def match(
    entries: list[Entry],
    visits: dict[str, VisitPages],
    alias: dict[str, Hashable],
    labels: dict[str, str] | None = None,
) -> None:
    """Each entry's visit: the same-date visit whose provider line assemble
    wrote from that visit's packet (``labels``, by visit id; its facility
    when no label was recorded), the one holding most of its citations when
    two share the line; else the same-date visit holding more than half its
    citations; else none (a residual entry)."""
    labels = labels or {}
    for e in entries:
        if e.code:
            continue
        same = [v for k, v in visits.items() if k != RESIDUAL and v.date == e.iso]
        cites = cites_of(e.text, alias)
        hit = [
            v
            for v in same
            if (labels.get(v.vid) or v.facility) and _fkey(labels.get(v.vid) or v.facility) == _fkey(e.provider)
        ]
        if len(hit) > 1:
            hit = sorted(hit, key=lambda v: -len(cites & set(v.pages)))
        if not hit:
            best = max(same, key=lambda v: len(cites & set(v.pages)), default=None)
            hit = [best] if best is not None and cites and len(cites & set(best.pages)) * 2 > len(cites) else []
        e.vid = hit[0].vid if hit else ""


# ---- one visit's check and repair ----------------------------------------------------------
@dataclass
class Result:
    problems: list[dict] = field(default_factory=list)
    missed: list[tuple[str, str]] = field(default_factory=list)
    widened: int = 0
    repaired: bool = False
    accepted: int = 0
    rejected: int = 0
    #: The entry's words, and the ceiling it is over (0: within it, or none set).
    words: int = 0
    long: int = 0
    dropped: int = 0
    #: Paragraphs with a held flag the repair removed: no page of the visit states them.
    removed: int = 0
    #: The repair request was too large for the model and never sent: the entry stands as code checked it.
    unsent: bool = False


def _rewidth(e: Entry, problems: list[dict], alias: dict[str, Hashable]) -> int:
    """Widen each paragraph's citation to the pages its labelled values sit on."""
    paras, n = e.paras(), 0
    for i in sorted({p["para"] for p in problems if p.get("widen_to")}):
        b = e.blocks[paras[i]]
        add = {tuple(k) for p in problems if p["para"] == i and p.get("widen_to") for k in p["widen_to"]}
        body = TRAILING_CITES.sub("", b)
        e.blocks[paras[i]] = f"{body} {cite_text(cites_of(b, alias) | add)}"
        n += 1
    return n


def check(e: Entry, v: VisitPages, alias: dict[str, Hashable], cover: bool = True) -> Result:
    """Fabrication (citations widened in place); coverage only for a visit's entry."""
    alias = own_names(v, alias)
    paras = [e.blocks[i] for i in e.paras()]
    seen = with_cited(e, v, alias) if cover else v
    r = Result(problems=fabrication(paras, seen.pages, alias, v.also, bare=cover))
    r.widened = _rewidth(e, r.problems, alias)
    r.problems = unfixable(r.problems)
    r.missed = misses(e.text, v.pages.values()) if cover else []
    limit = v.words if cover else W.cited_ceiling(e.text)  # a window's entry: by the pages it cites
    if limit:
        r.words = W.count(e.text)
        r.long = limit if W.over(r.words, limit) else 0
    return r


def held(r: Result, hold: tuple[str, ...], max_misses: int) -> bool:
    """A problem of a held class left after the repair; every other class is reported."""
    return any(p["kind"] in hold for p in r.problems) or ("coverage" in hold and len(r.missed) > max_misses)


def by_class(results: list[Result], hold: tuple[str, ...], keep: bool) -> dict[str, int]:
    """Problems left after the repair by class: the held classes (`keep`) or the reported ones."""
    n = Counter(p["kind"] for r in results for p in r.problems)
    n["coverage"] = sum(len(r.missed) for r in results)
    return {k: c for k, c in sorted(n.items()) if c and (k in hold) == keep}


def apply_repair(
    e: Entry,
    v: VisitPages,
    reply: dict[str, list],
    alias: dict[str, Hashable],
    r: Result,
    hold: tuple[str, ...] = DEFAULT_HOLD,
    bare: bool = True,
) -> None:
    """Each returned paragraph re-checked by code (`bare` as ``check``'s `cover`: a residual entry's
    value off its cited pages is a flag here too, so stripping it is a flagged loss, 2026-12-05): one with a problem of a held
    class, or more reported problems than the paragraph it replaces, changes nothing.
    A ``(FILE: name, ...)`` cite in a returned text numbers as this visit's own
    page of that name does (its packet's file id), else as ``alias``."""
    paras = e.paras()
    own = alias = own_names(v, alias)

    def problems(text: str) -> list[dict]:
        return unfixable(fabrication([text], v.pages, alias, v.also, bare=bare))

    def ok(text: str, before: str = "") -> bool:
        got = problems(text)
        if before and r.long and not keeps(before, text, problems(before)):
            return False  # a shortened paragraph keeps every number, negation, drug and finding it had
        return not any(p["kind"] in hold for p in got) and len(got) <= (len(problems(before)) if before else 0)

    for row in reply["replace"]:
        text = f"{exhibit_cites(row['t'], own)} {cite_text(row['pages'])}"
        if ok(text, e.blocks[paras[int(row["id"][1:]) - 1]]):
            e.blocks[paras[int(row["id"][1:]) - 1]] = text
            r.accepted += 1
        else:
            r.rejected += 1
    adds: list[tuple[int, str]] = []
    for row in reply["add"]:
        text = f"{exhibit_cites(row['t'], own)} {cite_text(row['pages'])}"
        at = paras[int(row["id"][1:]) - 1] if row["id"] else len(e.blocks) - 1
        if ok(text):
            adds.append((at, text))
            r.accepted += 1
        else:
            r.rejected += 1
    asked = [paras[int(x[1:]) - 1] for x in reply.get("drop") or []]
    # A paragraph with a held flag may be removed: no page of the visit states it (re-cite or remove).
    unsupported = [i for i in asked if any(p["kind"] in hold for p in problems(e.blocks[i]))]
    gone = droppable(e, [i for i in asked if i not in unsupported]) if r.long else []
    r.dropped += len(gone)
    r.removed += len(unsupported)
    r.rejected += len(asked) - len(gone) - len(unsupported)
    gone += unsupported
    for i in gone:
        e.blocks[i] = ""  # emptied in place, so the added paragraphs' places hold
    for at, text in sorted(adds, key=lambda a: -a[0]):
        e.blocks.insert(at + 1, text)
    e.blocks = [b for b in e.blocks if b]


_TERM = re.compile(r"[A-Za-z][A-Za-z\-]+")


def terms(text: str) -> set[str]:
    """A paragraph's drugs (``items_of``'s drug items) and finding words
    (``visit_check_negation.clinical_word``, by stem): what a shortening keeps
    beside the numbers and negations (2026-12-04)."""
    from . import visit_check_negation as N

    plain = CITES.sub(" ", text)
    drugs = {label.split(" ", 1)[1] for label in items_of(plain) if label.startswith("drug ")}
    return drugs | {N.stem(w.lower()) for w in _TERM.findall(plain) if N.clinical_word(w)}


def _facts(text: str) -> tuple[set[str], set[tuple[str, ...]], set[str]]:
    """A paragraph's numbers, negated objects, drugs and finding words (what a shortening must keep)."""
    negs = {o for s in sentences(CITES.sub(" ", text)) for o in negated_objects(s)}
    return set(number_keys(text)), negs, terms(text)


def keeps(before: str, after: str, flagged: list[dict]) -> bool:
    """`after` states every number, negation, drug and finding word `before`
    did, but the ones a check flagged as not on the pages."""
    bad = {str(p["item"]) for p in flagged}
    n0, g0, t0 = _facts(before)
    n1, g1, t1 = _facts(after)
    bad_terms = set().union(*(terms(b) for b in bad)) if bad else set()
    lost_numbers = {k.removeprefix("t ") for k in n0 - n1} <= bad
    return lost_numbers and all(" ".join(o) in bad for o in g0 - g1) and t0 - t1 <= bad_terms


def droppable(e: Entry, blocks: list[int]) -> list[int]:
    """The blocks (of `blocks`) whose every number, negation, drug and finding
    word another kept paragraph of the entry states: a drop never loses one."""
    out: list[int] = []
    for i in blocks:
        rest = [e.blocks[j] for j in e.paras() if j != i and j not in out]
        n, g, t = _facts(e.blocks[i])
        have_n, have_g, have_t = _facts("\n\n".join(rest))
        if n <= have_n and g <= have_g and t <= have_t:
            out.append(i)
    return out


def run_visit(
    e: Entry,
    v: VisitPages,
    alias: dict[str, Hashable],
    ask: Any,
    key: str,
    cover: bool = True,
    hold: tuple[str, ...] = DEFAULT_HOLD,
    repair_on: tuple[str, ...] = DEFAULT_REPAIR_ON,
) -> Result:
    """Check; if a flag of a class in `repair_on` is up, one repair request
    naming those flags (`ask(user, validate, key)`); check again. Every flag
    is recorded either way."""
    from ..request_size import RequestTooLarge

    r = check(e, v, alias, cover)
    asked = replace(r, problems=[p for p in r.problems if p["kind"].removeprefix("bare_") in repair_on],
                    missed=r.missed if "coverage" in repair_on else [],
                    long=r.long if "length" in repair_on else 0)  # fmt: skip
    if not asked.problems and not asked.missed and not asked.long:
        return r
    seen = with_cited(e, v, alias) if cover else v
    rv = request_pages(e, seen, alias, cover, asked.problems)
    try:
        reply = ask(repair_request(e, rv, asked), validator(e, rv), key)
    except RequestTooLarge:  # never sent, nothing billed: the entry stands as code checked it, and is counted
        r.unsent = True
        return r
    done = Result(repaired=True, long=asked.long)
    apply_repair(e, seen, reply, alias, done, hold, bare=cover)
    after = check(e, v, alias, cover)
    after.repaired, after.accepted, after.rejected, after.dropped = True, done.accepted, done.rejected, done.dropped
    after.removed = done.removed
    after.widened += r.widened
    return after


# ---- the stage ------------------------------------------------------------------------------
def _atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _wrote(d: Path, name: str) -> Path:
    """The sha256 of what this stage last wrote over ``name`` (``run``)."""
    return d / ORIG / f"{name}.wrote"


def originals(d: Path, keep: bool) -> dict[str, str]:
    """entries.md and merged.md as merge left them: saved the first time, so a
    resume of this stage asks the same requests of the same text it already
    repaired. The copy holds only while the file on disk is that copy or this
    stage's own rewrite of it (``_wrote``). Anything else means assemble or
    merge ran again (a redo from map down, 2026-12-06): the saved copy is the
    earlier assembly, and reading it threw away every changed visit and carried
    the earlier exhibit citations into the document, so it is saved again from
    the file as it stands."""
    out = {}
    for name in FILES:
        saved, cur = d / ORIG / f"{name}.orig", d / name
        now = cur.read_text(encoding="utf-8") if cur.is_file() else ""
        if saved.is_file():
            ours = {_sha(saved.read_text(encoding="utf-8"))}
            if _wrote(d, name).is_file():
                ours.add(_wrote(d, name).read_text(encoding="utf-8").strip())
            if _sha(now) not in ours:
                if not keep:
                    out[name] = now
                    continue
                saved.unlink()
                _wrote(d, name).unlink(missing_ok=True)
        if not saved.is_file() and keep:
            saved.parent.mkdir(parents=True, exist_ok=True)
            _atomic(saved, now)
        out[name] = saved.read_text(encoding="utf-8") if saved.is_file() else now
    return out


@dataclass
class Plan:
    entries: list[Entry]
    visits: dict[str, VisitPages]
    alias: dict[str, Hashable]
    repeats: list[str]
    empty: list[str]


def plan(d: Path, rec: dict[str, Any], keep: bool) -> Plan:
    exhibit = {str(k): int(n) for k, n in json.loads((d / "exhibit_map.json").read_text(encoding="utf-8")).items()} \
        if (d / "exhibit_map.json").is_file() else {}  # fmt: skip
    alias: dict[str, Hashable] = dict(exhibit)
    # A page's file name as the packet spells it (``filing.full_name``) numbers
    # like its exhibit-map spelling, where the two differ and the name is free.
    for name, n in packet_names(d, exhibit_ids(d, exhibit)).items():
        alias.setdefault(name, n)
    src = originals(d, keep)
    entries = [e for name in FILES for e in read_entries(src[name], name)]
    visits = visit_pages(d, rec, exhibit)
    # The fact-list writer measured its own length against its rows (``compose_facts``).
    for v in visits.values() if CF.facts_form(d) else ():
        v.words = 0
    from ..medchron.visits import layout as LY

    # A HISTORY visit has no packet and its entry is code's: neither is a visit to check.
    keys = LY.history_keys(d)
    for e in entries:
        e.code = LY.key(e.text) in keys
    for r in LY.history_rows(d):
        visits.pop(str(r["vid"]), None)
    from .assemble_visits import read_labels

    match(entries, visits, alias, read_labels(d))
    n = Counter(e.vid for e in entries if e.vid)
    return Plan(entries, visits, alias, sorted(k for k, c in n.items() if c > 1),
                sorted(k for k in visits if k != RESIDUAL and not n.get(k) and not (CF.read(d, k) or {}).get("no_fact")))  # fmt: skip


def checks(p: Plan) -> list[tuple[str, Entry, VisitPages, bool]]:
    """(answer key, entry, its pages, check coverage) for every entry: a visit's
    entry against its kept pages; a residual entry against every packet page,
    fabrication only (it has no visit sections to cover)."""
    out, n = [], 0
    for e in p.entries:
        if e.code:
            continue
        if e.vid:
            out.append((e.vid, e, p.visits[e.vid], True))
        else:
            n += 1
            out.append((f"{RESIDUAL}-{n:04d}", e, p.visits[RESIDUAL], False))
    return out


def counts(
    p: Plan, results: dict[str, Result], max_misses: int, hold: tuple[str, ...] = DEFAULT_HOLD
) -> dict[str, Any]:
    rs = list(results.values())
    res = [r for k, r in results.items() if k.startswith(RESIDUAL)]
    return {
        "hold": list(hold), "held_by_class": by_class(rs, hold, True), "reported_by_class": by_class(rs, hold, False),
        "visits": len(p.visits) - 1, "checked": len(rs) - len(res), "residual_checked": len(res),
        "residual_held": sum(held(r, hold, max_misses) for r in res), "repeated_visits": len(p.repeats),
        "visits_without_entry": len(p.empty), "repaired": sum(r.repaired for r in rs),
        "accepted": sum(r.accepted for r in rs), "rejected": sum(r.rejected for r in rs),
        "widened": sum(r.widened for r in rs), "fabrication_left": sum(len(r.problems) for r in rs),
        "fabrication_by_kind": dict(Counter(x["kind"] for r in rs for x in r.problems)),
        "misses_left": sum(len(r.missed) for r in rs), "max_misses": max_misses,
        "misses_by_kind": dict(Counter(k for r in rs for k, _ in r.missed)),
        "held": sum(held(r, hold, max_misses) for r in rs),
        "over_ceiling": sum(bool(r.long) for r in rs), "dropped_for_length": sum(r.dropped for r in rs),
        "removed_unsupported": sum(r.removed for r in rs),
        "repair_too_large": sum(r.unsent for r in rs),
    }  # fmt: skip


def held_visits(p: Plan, results: dict[str, Result], hold: tuple[str, ...], max_misses: int) -> list[dict]:
    """Each held visit (or residual entry) by id, date and the held classes left on it, so it can be
    fixed by hand: ids, dates and class names only, never a word of the record."""
    out = [{"visit": k, "date": p.visits[k].date if k in p.visits else "",
            "classes": sorted({x["kind"] for x in r.problems if x["kind"] in hold}
                              | ({"coverage"} if "coverage" in hold and len(r.missed) > max_misses else set()))}
           for k, r in results.items() if held(r, hold, max_misses)]  # fmt: skip
    return out + [{"visit": k, "date": p.visits[k].date, "classes": ["no entry"]} for k in p.empty]


def run(sr: Any) -> int:
    from ..limits import LimitHold
    from ..medchron.visits import record as R
    from . import saved_answers as SA

    d = Path(sr.slug_dir) / "runs" / sr.unit.unit
    rec = R.read(d) if R.is_visit_first(sr.slug_dir, sr.unit.unit) else None
    if rec is None:
        sr.log(f"visit_check {sr.unit.unit}: not the visit-first form; nothing to check")
        return 0
    max_misses = int(sr.cfg.get("levers", LEVER, DEFAULT_MAX_MISSES) or 0)
    hold = tuple(sr.cfg.get("levers", HOLD_LEVER) or DEFAULT_HOLD)
    repair_on = tuple(sr.cfg.get("levers", REPAIR_LEVER) or DEFAULT_REPAIR_ON)
    p = plan(d, rec, keep=True)

    def record(extra: dict[str, Any], results: dict[str, Result]) -> dict[str, Any]:
        row = {**counts(p, results, max_misses, hold), **extra}
        _atomic(d / RECORD, json.dumps(row, indent=1) + "\n")
        return row

    if p.repeats and "repeats" in hold:
        record({"held": "a visit has more than one entry"}, {})
        sr.log(f"visit_check: HELD, {len(p.repeats)} visit(s) with more than one entry")
        return EXIT_REPEAT
    ask = _asker(sr, d, SA)
    results: dict[str, Result] = {}
    for key, e, v, cover in checks(p):
        try:
            results[key] = run_visit(e, v, p.alias, ask, key, cover, hold, repair_on)
            results[key].problems += CF.held_numbers(d, key)  # stray after the fact-list repair
        except LimitHold:
            raise
        except SA.AskFailed as exc:
            record({"failed": exc.reason, "failed_visit": key}, results)
            sr.log(f"visit_check: FAILED (resumable) on {key}: the repair request {exc.reason}")
            return EXIT_INFRA
    row = record({}, results)
    if row["held"] or (p.empty and "repeats" in hold):
        named = held_visits(p, results, hold, max_misses)
        record({"held": "a held class left after the repair, or a visit with no entry", "held_visits": named},
               results)  # fmt: skip
        sr.log(f"visit_check: HELD, {row['held']} visit(s) or residual entries fail "
               f"({row['held_by_class']}), {len(p.empty)} visit(s) without an entry")  # fmt: skip
        for h in named[:20]:
            sr.log(f"  held {h['visit']} {h['date']}: {', '.join(h['classes'])}")
        return EXIT_HELD
    if row["reported_by_class"]:
        sr.log(f"visit_check: reported, not held: {row['reported_by_class']}")
    for name in FILES:
        text = "\n\n".join(e.text for e in p.entries if e.file == name)
        body = text + "\n\n" if text else ""
        # The stamp first: a kill between the two leaves the original on disk,
        # which still matches the saved copy (``originals``).
        _atomic(_wrote(d, name), _sha(body) + "\n")
        _atomic(d / name, body)
    rec["check"] = row
    _atomic(d / R.NAME, json.dumps(rec, indent=1) + "\n")
    sr.log(f"visit_check: delivered; {row['checked']} visits checked, {row['repaired']} repaired, "
           f"{row['widened']} citations widened")  # fmt: skip
    return 0


def _asker(sr: Any, d: Path, SA: Any) -> Any:
    from .. import llm
    from ..request_size import RequestTooLarge
    from ..medchron import form as FORM, prompts

    state: dict[str, Any] = {}

    def ask(user: str, validate: Any, key: str) -> Any:
        if not state:
            state["system"] = prompts.load(PROMPT, sr.cfg, admin_pages=FORM.of(sr))
            state["model"] = llm.model_for(sr.cfg, "composition")
        return SA.ask(sr.doorway, state["system"], state["model"], user, d / ANSWERS, stage=STAGE, kind="repair",
                      key=key, validate=validate, log=sr.log, reraise=(RequestTooLarge,))  # fmt: skip

    return ask


# ---- measure ($0, no model, no record words) ------------------------------------------------
def measure(run_dir: Path) -> list[str]:
    from ..medchron.visits import record as R

    d = Path(run_dir)
    rec = R.read(d)
    if rec is None:
        return [f"no {R.NAME} in {d.name}: not the visit-first form"]
    p = plan(d, rec, keep=False)
    out = [f"unit {d.name}: {len(p.visits) - 1} visits, {len(p.entries)} entries "
           f"({sum(1 for e in p.entries if not e.vid and not e.code)} residual), {len(p.repeats)} visits with >1 entry, "
           f"{len(p.empty)} without an entry"]  # fmt: skip
    per: list[int] = []
    tot_f, tot_m, res_f = Counter(), Counter(), Counter()
    res_n = res_bad = res_widened = res_words = vis_words = 0
    for key, e, v, cover in checks(p):
        r = check(Entry(list(e.blocks), e.file, e.vid), v, p.alias, cover)
        f, m = Counter(x["kind"] for x in r.problems), Counter(k for k, _ in r.missed)
        if not cover:
            res_n, res_bad, res_widened, res_f = res_n + 1, res_bad + bool(f), res_widened + r.widened, res_f + f
            res_words += W.count(e.text)
            continue
        tot_f, tot_m, vis_words = tot_f + f, tot_m + m, vis_words + W.count(e.text)
        per.append(len(r.missed))
        out.append(f"{key}: pages {len(v.pages)}, widened {r.widened}, fabrication "
                   f"{dict(sorted(f.items())) or 0}, coverage misses {dict(sorted(m.items())) or 0}")  # fmt: skip
    out.append(f"residual: {res_n} entries, {res_bad} with a fabrication problem, widened {res_widened}, "
               f"fabrication {dict(sorted(res_f.items())) or 0}")  # fmt: skip
    out.append(f"words: visits {vis_words}, residual windows {res_words}")
    hist = Counter(per)
    out.append(f"total fabrication {dict(sorted(tot_f.items()))}, coverage misses {dict(sorted(tot_m.items()))}")
    out.append("visits by misses: " + ", ".join(f"{k}: {hist[k]}" for k in sorted(hist)))
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m jobs.stages.visit_check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="per visit, fabrication problems and coverage misses by kind; $0")
    m.add_argument("run_dir", type=Path)
    a = ap.parse_args(argv)
    print("\n".join(measure(a.run_dir)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
