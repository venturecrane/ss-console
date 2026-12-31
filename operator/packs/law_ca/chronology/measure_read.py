"""One reading of the bar's measure: which visits, what the two readers are given and answer, and code's counts.

THE BASE IS CODE'S. A rate's base is the fact rows the method itself read for the sampled visits (the merge
step's rows), never a count a reader chose. The readers only return what the entry does NOT state (each fact
with its page) and which sentences their pages support (each with its page); code counts.

THE SAMPLE (``draw``). Candidates are the visits with an entry (an update writes only its new visits). Code orders
them by weighted sampling without replacement, the weight the visit's page count, seeded by the job's own fact
rows and the reading, so a resumed job draws the same visits and its settled runs replay free. Visits are taken
until their rows reach the rows wanted, within ``MAX_PAGES``. A visit longer than ``VISIT_PAGES`` is taken by a
seeded run of its consecutive whole chunks up to that many pages, its rows those citing a page taken, and is
named partial. A second reading may exclude visits (a disjoint sample).

THE READERS. Each chunk of a taken visit (the fact reading's own chunks, ``facts.reading.chunks``) is read by two
runs that see nothing of each other: ``a`` gets the entry's sentences in order, ``b`` last first, both numbered by
code. A run left with no usable answer twice drops its visit, which the draw replaces; it never voids the job.

THE COUNTS (``tally``), code alone:

* a fact is MISSED when both readers name it, not stated, on the same file and page (``measure_match``);
* a sentence is UNSUPPORTED when neither reader names a page of any chunk of its visit that supports it. Only
  sentences whose cited pages were all read count (on a partial visit, the others are left out).

THE PLANTED CONTROL (``plant``). One sentence that states exactly one value, a value stated nowhere else in its
entry, with a cited page the readers see printing it, is left out of the entry they are given. Each reader
must name a missed fact on one of its pages carrying that value; if either does not, the reading is void (a
hold, never a pass). Every missed fact on those pages carrying it then leaves the counts.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.chronology import common, entry_parts as EP, measure_match as MM
from packs.law_ca.chronology.facts import packet as PK
from packs.law_ca.chronology.visit_runs import Failed, Runs

#: The rows a reading of a job at or over this many rows aims for; a job under it is read whole.
FACTS_WANTED = 400
#: Every reading's page bound, and the most pages one visit gives it (a run of its whole chunks).
MAX_PAGES, VISIT_PAGES = 192, 48
READERS = ("a", "b")
ANSWER = "measure.json"
#: The bar: under this share of rows missed, and of sentences unsupported.
BAR = 0.01

Key = tuple[str, int]


@dataclass
class Visit:
    """One taken visit as the readers see it."""

    vid: str
    rows: int
    sentences: list[str]
    #: Each sentence's cited (file, page) pairs.
    cites: list[set[Key]]
    chunks: list[PK.AnyChunk]
    partial: bool = False
    planted: int | None = None
    shown: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chunks = [PK.view(c) for c in self.chunks]

    def pages(self) -> set[Key]:
        return {k for c in self.chunks for k in c.page_texts()}

    def judged(self) -> list[int]:
        """The sentences counted: shown, and every page they cite read."""
        read = self.pages()
        return [n for n in self.shown if not self.partial or (self.cites[n] and self.cites[n] <= read)]


def seed(merged: dict[str, Any], reading: str) -> int:
    """A reading's seed: the job's own fact rows (their kept file's digest) and the reading's name."""
    basis = f"{merged['rows'].get('sha256', '')}:measure:{reading}"
    return int(hashlib.sha256(basis.encode()).hexdigest()[:16], 16)


def order(weights: dict[str, int], rng: random.Random) -> list[str]:
    """Weighted sampling without replacement (each key ``u ** (1 / w)``), heaviest likeliest first."""
    keyed = sorted(((rng.random() ** (1.0 / max(w, 1)), vid) for vid, w in sorted(weights.items())), reverse=True)
    return [vid for _, vid in keyed]


def chunks_taken(chunks: list[tuple[Any, int]], room: int, rng: random.Random) -> tuple[list[Any], bool]:
    """A visit's chunks (text, pages) within ``room`` pages: all, or a seeded run of consecutive whole ones
    (none when not even one fits)."""
    if sum(n for _, n in chunks) <= room:
        return [t for t, _ in chunks], False
    for start in rng.sample(range(len(chunks)), len(chunks)):
        run, used = [], 0
        for text, n in chunks[start:]:
            if used + n > room:
                break
            run.append(text)
            used += n
        if run:
            return run, True
    return [], True


def split(entry: EP.Parts) -> tuple[list[str], list[set[Key]]]:
    """An entry's sentences in order, and each one's cited pages (its paragraph's citations)."""
    sents: list[str] = []
    cites: list[set[Key]] = []
    for _heading, para in entry.paragraphs():
        got = MM.sentences([para.bare()])
        cited = {(str(f), int(p)) for f, p in para.pages()}
        sents += got
        cites += [cited] * len(got)
    return sents, cites


def plant(visits: list[Visit], rng: random.Random) -> Visit | None:
    """One sentence left out of one taken entry's copy: it states exactly one value, stated nowhere else in its
    entry, and a cited page the readers see prints it."""
    able = []
    for v in visits:
        shown = {k: t for c in v.chunks for k, t in c.page_texts().items()}
        for n, s in enumerate(v.sentences):
            val = MM.numbers(s)
            others = [m for i, m in enumerate(v.sentences) if i != n and val & MM.numbers(m)]
            if len(val) == 1 and not others and any(val <= MM.numbers(shown[k]) for k in v.cites[n] if k in shown):
                able.append((v, n))
    if not able:
        return None
    v, n = able[rng.randrange(len(able))]
    v.planted = n
    return v


def entry_input(v: Visit, reader: str) -> str:
    """The entry as one reader reads it: numbered by code with no gap, the planted one left out; ``b`` last first."""
    v.shown = [n for n in range(len(v.sentences)) if n != v.planted]
    labelled = [(k + 1, n) for k, n in enumerate(v.shown)]
    shown = labelled if reader == "a" else list(reversed(labelled))
    return "".join(f"S{k}: {v.sentences[n]}\n" for k, n in shown)


def valid(data: Any, _attempt: int) -> dict[str, Any] | None:
    """The answer's shape, or None: ``missing`` of {fact, file, p} and ``supported`` of {s, file, p}."""
    if not isinstance(data, dict):
        return None
    miss, held = data.get("missing"), data.get("supported")
    if not isinstance(miss, list) or not isinstance(held, list):
        return None
    ok_m = all(isinstance(f, dict) and isinstance(f.get("fact"), str) and isinstance(f.get("file"), str)
               and type(f.get("p")) is int for f in miss)  # fmt: skip
    ok_s = all(isinstance(s, dict) and type(s.get("s")) is int and isinstance(s.get("file"), str)
               and type(s.get("p")) is int for s in held)  # fmt: skip
    if not (ok_m and ok_s):
        return None
    return {"missing": [{k: f[k] for k in ("fact", "file", "p")} for f in miss],
            "supported": [{k: s[k] for k in ("s", "file", "p")} for s in held]}  # fmt: skip


def visit_runs(runs: Runs, reading: str, v: Visit) -> list[tuple[str, list[Any], PK.AnyChunk, str]]:
    """(key, inputs, chunk, reader) of every run reading ``v`` makes, in order: each chunk by each reader."""
    out = []
    for c, chunk in enumerate(v.chunks):
        for r in READERS:
            reads = [runs.text_input("entry.txt", entry_input(v, r)), runs.text_input("pages.txt", chunk.text)]
            out.append((f"measure:{reading}:{v.vid}:{c}:{r}", reads, chunk, r))
    return out


def prefetch(runs: Runs, reading: str, visits: list[Visit], version: str) -> None:
    """The firm's half-price batch, when it batches the measure (``measure``): every run of the reading's taken
    visits asked at once, once the control is planted (each reader's entry is then fixed); ``read`` replays each."""
    if not runs.batches("measure"):
        return
    brief = common.brief("measure", version)
    runs.prefetch([a for v in visits for key, reads, _c, _r in visit_runs(runs, reading, v)
                   for a in runs.asked(key, brief, reads, ANSWER)])  # fmt: skip


def read(runs: Runs, reading: str, v: Visit, version: str) -> dict[str, list[dict[str, Any]]]:
    """Both readers' answers for every chunk of the visit, a page the chunk did not show dropped from each.
    ``Failed`` when a run left no usable answer twice (the caller drops the visit)."""
    brief = common.brief("measure", version)
    out: dict[str, list[dict[str, Any]]] = {r: [] for r in READERS}
    for key, reads, chunk, r in visit_runs(runs, reading, v):
        seen = set(chunk.page_texts())
        got = runs.run(key, brief, reads, ANSWER, common.MEASURE_CEILING_MICROS, valid=valid)
        miss = [f for f in (_named(chunk, x) for x in got["missing"]) if (f["file"], f["p"]) in seen]
        held = [s for s in (_named(chunk, x) for x in got["supported"]) if (s["file"], s["p"]) in seen]
        out[r].append({"missing": miss, "supported": held})
    return out


def _named(chunk: PK.AnyChunk, answer: dict[str, Any]) -> dict[str, Any]:
    """An answer's file as one of the chunk's own (``facts.packet.Chunk.resolve``); one it names no file of, as
    written (it is then on no page the chunk showed, and dropped)."""
    got = chunk.resolve(answer["file"])
    return {**answer, "file": got[1]} if got is not None else answer


def _supported(v: Visit, answers: list[dict[str, Any]]) -> set[int]:
    """The sentences (by index) a reader names a supporting page for, in any chunk of the visit."""
    number = {k + 1: n for k, n in enumerate(v.shown)}
    return {number[s["s"]] for a in answers for s in a["supported"] if s["s"] in number}


def _control(v: Visit, missed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The missed facts that are the planted sentence: on one of its cited pages, carrying its one value."""
    if v.planted is None:
        return []
    val, pages = MM.numbers(v.sentences[v.planted]), v.cites[v.planted]
    return [m for m in missed if (m["file"], m["p"]) in pages and val <= MM.numbers(m["fact"])]


@dataclass
class Count:
    """One reading's counts, as found."""

    visits: list[str] = field(default_factory=list)
    partial: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    pages: int = 0
    rows: int = 0
    missed: list[dict[str, Any]] = field(default_factory=list)
    sentences: int = 0
    wrong: list[dict[str, Any]] = field(default_factory=list)
    control: str = "none"

    def rates(self) -> tuple[float, float]:
        return len(self.missed) / max(self.rows, 1), len(self.wrong) / max(self.sentences, 1)

    def record(self) -> dict[str, Any]:
        miss, wrong = self.rates()
        return {
            "visits": len(self.visits), "partial": len(self.partial), "dropped": len(self.dropped),
            "pages": self.pages, "rows": self.rows, "missing": len(self.missed), "sentences": self.sentences,
            "wrong": len(self.wrong), "control": self.control, "missing_rate": round(miss, 4),
            "wrong_rate": round(wrong, 4),
        }  # fmt: skip


def tally(visits: list[Visit], answers: dict[str, dict[str, list[dict[str, Any]]]], count: Count) -> Count:
    """Code's arithmetic over both readers' answers (the module's THE COUNTS and THE PLANTED CONTROL)."""
    caught = dict.fromkeys(READERS, False)
    for v in visits:
        got = answers[v.vid]
        missed = {r: [f for a in got[r] for f in a["missing"]] for r in READERS}
        control = {r: _control(v, missed[r]) for r in READERS}
        for r in READERS:
            caught[r] = caught[r] or bool(control[r])
        real = {r: [m for m in missed[r] if m not in control[r]] for r in READERS}
        count.missed += [{"vid": v.vid, **a} for a, _b in MM.matched(real["a"], real["b"])]
        held = _supported(v, got["a"]) | _supported(v, got["b"])
        judged = v.judged()
        count.wrong += [{"vid": v.vid, "sentence": v.sentences[n]} for n in judged if n not in held]
        count.sentences += len(judged)
        count.rows += v.rows
        count.pages += len(v.pages())
        count.visits.append(v.vid)
        if v.partial:
            count.partial.append(v.vid)
    planted = any(v.planted is not None for v in visits)
    count.control = ("caught" if all(caught.values()) else "missed") if planted else "none"
    return count


def pooled(counts: list[Count]) -> Count:
    """Readings judged together, each as found."""
    out = Count()
    for c in counts:
        out.visits += c.visits
        out.partial += c.partial
        out.dropped += c.dropped
        out.missed += c.missed
        out.wrong += c.wrong
        out.pages, out.rows, out.sentences = out.pages + c.pages, out.rows + c.rows, out.sentences + c.sentences
    out.control = "caught" if counts and all(c.control == "caught" for c in counts) else "missed"
    return out


def take_visit(vid: str, texts: dict[str, EP.Parts], rows: list[Any], packets: list[PK.AnyPacket], hd: Any, room: int,
               rng: random.Random) -> Visit:  # fmt: skip
    """One visit as the readers will see it, within ``room`` pages (its entry as parts, or a text read as them)."""
    entry = texts[vid]
    sents, cites = split(EP.parse(entry, hd) if isinstance(entry, str) else entry)
    chunks = [(t, t.page_count()) for p in map(PK.view_packet, packets) for t in p.chunks()]
    taken, partial = chunks_taken(chunks, min(room, VISIT_PAGES) if room else VISIT_PAGES, rng)
    read = {k for t in taken for k in t.page_texts()}
    mine = [r for r in rows if not partial or any((str(f), int(p)) in read for _fid, f, p in r.cites)]
    return Visit(vid, len(mine), sents, cites, taken, partial)


def visits_for(task: dict[str, Any], texts: dict[str, Any], wanted: int, rng: random.Random,
               exclude: set[str]) -> list[str]:  # fmt: skip
    """The visit ids a reading draws, in order: every candidate (the caller stops at the rows wanted)."""
    have = {vid: n for vid, n in task["pages"].items() if vid in texts and vid not in exclude}
    return order(have, rng) if wanted else sorted(have)


__all__ = ["ANSWER", "BAR", "FACTS_WANTED", "MAX_PAGES", "READERS", "VISIT_PAGES", "Count", "Failed", "Visit",
           "entry_input", "order", "plant", "pooled", "read", "seed", "split", "take_visit", "tally", "valid",
           "visits_for"]  # fmt: skip
