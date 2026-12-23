"""THE INDEPENDENT READER INSIDE THE CHECK (2026-12-21): every filed document's statements read against the source
pages they rest on by models that did not write it. result_check.run calls :func:`check` last, only when it found
nothing else (nothing is paid to read a document already going back).

WHY. The job runner trusted the lead's own judgment of its work: a delivered letter stated an amount the page prints
as PAID as the amount BILLED. The number is in the sources, so the sweep's "amount no source gives" passed it.

WHAT IS READ. The sweep's paragraphs of each Word file (a new document's all, a revision's changed ones, a
chronology matched to a measured run only those changed from the run's file), split into statements and placed on
pages (verify_statements.py); a bare value in a table cell is said with its row and column labels (verify_tables.py),
so a figure is read under the heading it was put under. Reader A reads each distinct page once per twelve statements resting on it; reader B,
another model, re-reads in reverse order every statement no page ``states``. Only a negative both readers give on
the same page counts, and only one finding refuses: ``fact_differs_from_page``, when both say ``differs`` on a page
the document's own passed claim or bill cites for that statement, about a part that page was cited for. A statement no claim covers that holds an
amount or a date is read on EVERY page that prints its figure, and only when the whole record is saved with text
and the figure can have come from nowhere else (verify_found.py); it is refused only when both readers say
``differs`` about the amount or date on every one of those pages: no page gives the figure the role the sentence
gives it. One page that states it, or is silent, refuses nothing; the lead clears a refusal by citing the
page that states it. Any other statement no claim covers is read nowhere.

PICTURE PAGES (verify_pictures.py). A placed page whose only text is the lead's own reading, or that has no text, is
read by both readers from its picture, rendered from the fetched source file, never from the lead's reading; a page
whose own text layer does not account for it (a header over a scan) from its picture and that layer; its
finding carries ``"read_from": "picture"``. A page no picture can be had of is read as before (a page with no text
is then not read, result_cites' ``quote_unchecked`` note stands for it) with the note ``picture_not_shown``.

EVERY AMOUNT HAS A SOURCE (verify_carried.py). Before anything is read, a dollar amount no bill, claim or sum of
the lead's carries is the finding ``amount_has_no_source`` (never for a chronology): the lead names its page, and the
readers then read it there.

THE CONTROL. One statement per document is planted with one value swapped for another the same page prints
(verify_statements ``plant``) and read by reader A beside the rest; A answering ``states`` for it is asked once
more, and twice sets that document's reading aside: the note ``verify_control_missed``, never a refusal. The control is never read by B and
never a finding.

SIDE BY SIDE (verify_pool.py). A document's chunks are read ``verify_pool.AT_ONCE`` at a time: the control's chunk
first and alone, then reader A on the rest, then reader B; documents one after another. What stops a read stops it
there: no call starts after it, the running ones finish and are cached, and the first failure is raised.

THE CACHE. Each verdict as it lands, in ``<home>/verified.json`` by sha256 of (brief version, model, statement,
page): hashes, verdict and part words and a count, never a statement's or a page's words. The filing check after
the lead's own makes no call; an interrupted run resumes; a revision reads only its changed paragraphs.

SPEND AND ITS LIMITS. Reserved before the first call (``worker-runs/verify-<n>.given``, the summed projection) and
settled from the readers' ledger, so the conversation's runaway stop counts it. When prepare_reads
``side_ceiling`` does not cover the projection the document is not read: the note ``verify_over_cap``, never a
refusal. ``facts_not_verified`` (``fixable: false``) when a reader is unreachable, its answer unreadable, or the work
not finished inside the wall bound: the filing waits, and only for a while (verify_wait.py), then goes on unread
with the note ``verify_unreached``. Only a statement two readers found wrong holds a filing.
No call at all under ``replay``, in a rehearsal (row_recipe ``refused``), while a person holds the row, or with the
switch off (``ops-machine/workspaces.json`` ``workspaces.<slug>.monitor.verify``): nothing added, nothing written.
Any other failure of this code is the note ``verify_crashed`` and ``verify`` skipped: the filing goes on as before.

    python -m workrunner_adapters.result_verify dry <row home> --result <result.json> [--key <key file>]

reads nothing with a model and prints counts only (verify_dry.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import fcntl
import functools
import json
import os
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workrunner_adapters import (
    prepare_reads,
    still_ours,
    verify_carried,
    verify_found,
    verify_pictures,
    verify_pool,
    verify_reader,
    verify_tables,
    verify_wait,
)
from workrunner_adapters import verify_statements as vs
from workrunner_adapters.result_cites import _HEAD, FILED, Saved

CODES = ("fact_differs_from_page", "facts_not_verified")
VERIFIED = "verified.json"
#: The wall bound: work not finished by then is ``facts_not_verified``, its verdicts so far kept in the cache.
WALL_S = 480.0
#: At most this many statements in one call.
EACH = 12
WORKSPACES = Path(__file__).resolve().parents[1] / "ops-machine" / "workspaces.json"
SAY = {
    "fact_differs_from_page": "A fact in this paragraph is not what the page it rests on prints. Correct it to what the "
    "page prints, name the page that states it in claims, or take it out.",
    "facts_not_verified": "The document's facts could not be read against their pages now; nothing to change.",
}
Read = Callable[..., list[Any]]


def enabled(slug_file: Path = still_ours.SLUG_FILE, workspaces: Path = WORKSPACES) -> bool:
    """The switch: this workspace's ``monitor.verify`` is true. False on a missing or unreadable slug file or
    workspaces.json, an unknown slug, or anything malformed."""
    try:
        slug = slug_file.read_text(encoding="utf-8").strip()
        doc = json.loads(workspaces.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    spaces = doc.get("workspaces") if isinstance(doc, dict) else None
    space = spaces.get(slug) if isinstance(spaces, dict) and slug else None
    monitor = space.get("monitor") if isinstance(space, dict) else None
    return isinstance(monitor, dict) and monitor.get("verify") is True


# -- the plan: statements on pages ---------------------------------------------------------------------------


@dataclass
class Item:
    st: vs.Statement
    places: list[vs.Place]
    cited: dict[tuple[str, int], frozenset[str]] = field(default_factory=dict)  # the parts each page is cited for


@dataclass
class Doc:
    name: str
    items: list[Item]
    control: tuple[vs.Place, tuple[str, ...]] | None = None  # its page, and a second planting for the retry
    loose: list[Item] = field(default_factory=list)  # statements placed on no page: never read


@dataclass
class Plan:
    docs: list[Doc]
    pages: dict[str, list[str]]
    paragraphs: int = 0
    claims: list[dict[str, Any]] = field(default_factory=list)
    #: The pages as the readers get them: each picture page's text replaced by its token (verify_pictures.py).
    shown: dict[str, list[str]] = field(default_factory=dict)
    pictures: dict[str, verify_pictures.Picture] = field(default_factory=dict)
    counts: Any = field(default_factory=dict)  # verify_pictures.find's counts
    #: The read's open source files (closed when the check ends), and the pictures that failed to render at call time.
    docs_open: verify_pictures.Renderer = field(default_factory=verify_pictures.Renderer)
    unshown: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.shown = self.shown or self.pages  # a plan made with no pictures shows its pages as they are


def sources(home: Path, saved: Saved) -> tuple[dict[str, list[str]], dict[str, str]]:
    """(every unwalled file's saved page texts by its name, each file id and name to that name). A claim may name a
    file by id while its text is saved by name, or the reverse: both resolve to one file and its merged pages."""
    alias: dict[str, str] = {}
    prep = saved.prep
    for name, entry in (prep.files if prep is not None else {}).items():
        alias[name] = name
        if entry.get("file_id"):
            alias[str(entry["file_id"])] = name
    root = home / "pages"
    for folder in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        if folder.name.startswith(FILED):
            continue
        heads = [h for p in sorted(folder.glob("*.txt")) if (h := _HEAD.match(p.read_text(errors="replace")))]
        name = alias.get(folder.name) or (heads[0].group("name").strip() if heads else folder.name)
        alias.setdefault(name, name)
        alias[folder.name] = alias[name]
    for key in saved.read:
        if not key.startswith(FILED):
            alias.setdefault(key, key)
    pages: dict[str, list[str]] = {}
    for key, name in alias.items():
        if saved.walled(name):
            continue
        have, more = pages.get(name, []), saved.pages(key)
        size = max(len(have), len(more))
        have, more = have + [""] * (size - len(have)), more + [""] * (size - len(more))
        pages[name] = [a if a.strip() else b for a, b in zip(have, more, strict=True)]
    return pages, alias


def _claims(good: dict[str, list[Any]], alias: dict[str, str], pages: dict[str, list[str]]) -> list[dict[str, Any]]:
    out = []
    for c in [*good.get("claims", []), *good.get("bills", [])]:
        if isinstance(c, dict) and isinstance(c.get("file"), str):
            name = alias.get(c["file"], c["file"])
            out += [{**c, "file": name}] if name in pages else []
    return out


def plan(home: Path, row: dict[str, Any], files: Sequence[Any], saved: Saved, good: dict[str, list[Any]],
         bases: dict[str, bytes]) -> Plan:  # fmt: skip
    """Every Word file's statements, each on its pages, and each document's control."""
    from workrunner_adapters import result_format
    from workrunner_adapters import result_sweep as rs
    from workrunner_adapters.result_check import _changed, _texts
    from workrunner_adapters.result_drafts import word

    pages, alias = sources(home, saved)
    claims = _claims(good, alias, pages)
    firm = [rs.text_of(p.read_bytes()) for p in result_format.examples(home, row)] + _texts(home / "inputs" / "base")
    out = Plan([], pages, claims=claims)
    whole = verify_found.complete(saved, pages)
    other = verify_found.elsewhere(home, row, good, saved.prep) if whole else None
    placed: list[tuple[Any, list[Item], dict[tuple[str, int], Any]]] = []
    for f in (f for f in files if word(f.name)):
        paras, _dropped = _changed(f, f.base if f.base is not None else bases.get(f.src))
        out.paragraphs += len(paras)
        labs = {(f.name, n): w for n, w in verify_tables.labels(f.data).items()}
        items = [
            Item(s, vs.place(s, claims), vs.cited(s, claims))
            for s in vs.statements([(f.name, p) for p in paras], [*firm], labs)
        ]
        for item in [i for i in items if not i.places and other is not None]:
            got, parts = verify_found.found(
                item.st, pages, other or (set(), set(), None)
            )  # no claim covers it: every page that prints it
            item.places, item.cited = got, {(p.source, p.page): parts for p in got}
        placed.append((f, items, labs))
    every = {(p.source, p.page) for _f, items, _l in placed for i in items for p in i.places}
    out.pictures, out.counts = verify_pictures.find(home, saved, pages, alias, every, out.docs_open)
    out.shown = verify_pictures.shown(pages, out.pictures)
    blank = {at for pic in out.pictures.values() if pic.kind == "blank" for at in pic.at}
    for f, items, labs in placed:
        for item in items:  # a table figure is read only on a page that prints its row's label: a bill is matched by
            # its amount alone, and the same amount on another provider's page is not this row's
            beside = labs.get((item.st.file, item.st.paragraph), ("", ""))[0] if item.st.part == "body" else ""
            words = set(re.findall(r"[a-z]{3,}", beside.lower()))
            if words and item.st.text.startswith(beside):
                item.places = [
                    p
                    for p in item.places
                    if p.how == "found"
                    or (p.source, p.page) in blank
                    or words <= set(re.findall(r"[a-z]{3,}", text_at(pages, p).lower()))
                ]  # a found page is never dropped: only all of them together settle the figure; nor a picture
        doc = Doc(f.name, [i for i in items if i.places], loose=[i for i in items if not i.places])
        doc.control = _control(doc, out.pages, hashlib.sha256(f.data).hexdigest(), out.shown)
        out.docs.append(doc)
    return out


def text_at(pages: dict[str, list[str]], place: vs.Place) -> str:
    got = pages.get(place.source, [])
    return got[place.page - 1] if 1 <= place.page <= len(got) else ""


def _control(doc: Doc, pages: dict[str, list[str]], seed: str, shown: dict[str, list[str]] | None = None
             ) -> tuple[vs.Place, tuple[str, ...]] | None:  # fmt: skip
    """The document's control: a placed statement with one value swapped for another its page prints, chosen by
    ``seed``, and a second such swap where the page offers one (a swap may happen to be true of the page: the retry
    plants another, so one true by chance does not void the reading). On a page with text where there is one, else
    on a picture page (``shown``), its values swapped for ones the lead's reading of it does not print."""
    from workrunner_adapters import result_sweep as rs

    valued = sorted(  # of one amount or date only: with two, a page that states the other may be said to state it
        (i for i in doc.items if i.st.valued and len(rs.cents(i.st.text)) + len(rs.dates(i.st.text)) == 1),
        key=lambda i: hashlib.sha256(f"{seed}{i.st.text}".encode()).hexdigest(),
    )
    for pictured in (False, True):
        for item in valued:
            for p in item.places:
                if verify_pictures.is_token(text_at(shown or pages, p)) != pictured:
                    continue
                if (pictured or text_at(pages, p).strip()) and (made := vs.plants(item.st, text_at(pages, p), seed)):
                    return p, tuple(made[:2])
    return None


def chunks(doc: Doc, pages: dict[str, list[str]]) -> list[tuple[vs.Place, list[int]]]:
    """Each page with text and the items resting on it, at most :data:`EACH` a chunk; the control's page first."""
    on: dict[tuple[str, int], tuple[vs.Place, list[int]]] = {}
    for i, item in enumerate(doc.items):
        for p in item.places:
            if text_at(pages, p).strip():
                on.setdefault((p.source, p.page), (p, []))[1].append(i)
    first = (doc.control[0].source, doc.control[0].page) if doc.control else None
    order = sorted(on, key=lambda k: k != first)
    return [(on[k][0], on[k][1][a : a + EACH]) for k in order for a in range(0, len(on[k][1]), EACH)]


# -- the cache ---------------------------------------------------------------------------------------------


class Cache:
    """``<home>/verified.json``: verdicts by the hash of what was read, and how many calls were made."""

    def __init__(self, home: Path) -> None:
        self.path = home / VERIFIED
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        got = doc.get("verdicts") if isinstance(doc, dict) else None
        self.verdicts: dict[str, list[str]] = {
            k: v for k, v in (got or {}).items() if isinstance(v, list) and len(v) == 2 and v[0] in verify_reader.VERDICTS
        } if isinstance(got, dict) else {}  # fmt: skip
        calls = doc.get("calls") if isinstance(doc, dict) else 0
        self.calls = calls if type(calls) is int else 0
        self._lock = threading.Lock()  # the read's calls run side by side (verify_pool.py): one writer at a time

    @staticmethod
    def key(model: str, statement: str, page: str) -> str:
        return hashlib.sha256(json.dumps([verify_reader.BRIEF_VERSION, model, statement, page]).encode()).hexdigest()

    def get(self, model: str, statement: str, page: str) -> verify_reader.Verdict | None:
        with self._lock:
            v = self.verdicts.get(self.key(model, statement, page))
        return verify_reader.Verdict(v[0], v[1]) if v else None

    def known(self, model: str, statement: str, page: str) -> verify_reader.Verdict:
        """A verdict this run has put; KeyError when it is not there."""
        with self._lock:
            v = self.verdicts[self.key(model, statement, page)]
        return verify_reader.Verdict(v[0], v[1])

    def count(self) -> None:
        """One call made."""
        with self._lock:
            self.calls += 1

    def put(self, model: str, got: list[tuple[str, str, verify_reader.Verdict]]) -> None:
        with self._lock, open(self.path.with_name(f".{self.path.name}.lock"), "w") as lock:
            for statement, page, v in got:
                self.verdicts[self.key(model, statement, page)] = [v.verdict, v.part]
            fcntl.flock(lock, fcntl.LOCK_EX)  # another check of this row may be writing: keep its verdicts too
            other = Cache(self.path.parent)
            self.verdicts = {**other.verdicts, **self.verdicts}
            self.calls = max(self.calls, other.calls)
            mine = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            mine.write_text(json.dumps({"verdicts": self.verdicts, "calls": self.calls}, indent=0), encoding="utf-8")
            os.replace(mine, self.path)  # whole or not at all: a reader never sees half a file


# -- the run -----------------------------------------------------------------------------------------------


class _Late(Exception):
    """The wall bound passed before the work was done."""


@dataclass
class Run:
    home: Path
    read: Read
    cache: Cache
    models: tuple[str, str]
    deadline: float
    clock: Callable[[], float]
    gate: Callable[[], None] = lambda: None
    spent: list[float] = field(default_factory=list)
    #: The chunks' calls side by side, and the first failure among them (verify_pool.py).
    pool: verify_pool.Pool = field(default_factory=verify_pool.Pool)
    #: The plan's pictures, the files they are drawn from, and the pictures that failed to render (shared with it).
    pictures: dict[str, verify_pictures.Picture] = field(default_factory=dict)
    docs_open: verify_pictures.Renderer = field(default_factory=verify_pictures.Renderer)
    unshown: set[str] = field(default_factory=set)
    #: Verdicts given here and never cached: ``silent`` for a picture that would not render at call time.
    local: dict[tuple[str, str, str], verify_reader.Verdict] = field(default_factory=dict)

    def known(self, model: str, statement: str, page: str) -> verify_reader.Verdict:
        return self.local.get((model, statement, page)) or self.cache.known(model, statement, page)

    def picture(self, page: str) -> str | None:
        """The picture of a picture page's token, rendered now; None when it does not render (and not tried again)."""
        known = page in self.pictures and page not in self.unshown
        got = verify_pictures.render(self.pictures[page], self.docs_open) if known else None
        if got is None:
            self.unshown.add(page)
        return got

    def ask(self, model: str, page: str, entries: list[tuple[str, str]], *, control: tuple[str, ...] | None = None
            ) -> list[verify_reader.Verdict] | None:  # fmt: skip
        """Each entry's verdict, from the cache where it is there, the rest in one call (the control beside them,
        tried twice); None when the control was answered ``states`` twice (a void reading)."""
        known = [self.cache.get(model, s, page) for s, _b in entries]
        todo = [i for i, v in enumerate(known) if v is None]
        need = bool(todo) or bool(control and not any(self.cache.get(model, c, page) for c in control))
        image = self.picture(page) if verify_pictures.is_token(page) and need else None
        if verify_pictures.is_token(page) and need and image is None:
            silent = verify_reader.Verdict("silent", "other")  # not shown: answered here, never cached
            self.local |= {(model, entries[i][0], page): silent for i in todo}
            return [v or silent for v in known]
        if control and (todo or not any(self.cache.get(model, c, page) for c in control)):
            for planted in (*control, *control)[:2]:
                got = self._call(model, page, [*(entries[i] for i in todo), (planted, "")], image)
                if got[-1].verdict != "states":
                    self.cache.put(
                        model,
                        [
                            (planted, page, got[-1]),
                            *((entries[i][0], page, v) for i, v in zip(todo, got, strict=False)),
                        ],
                    )
                    break
            else:
                return None
        elif todo:
            got = self._call(model, page, [entries[i] for i in todo], image)
            self.cache.put(model, [(entries[i][0], page, v) for i, v in zip(todo, got, strict=True)])
        return [v or self.cache.known(model, s, page) for v, (s, _b) in zip(known, entries, strict=True)]

    def _may_start(self) -> None:
        if self.clock() > self.deadline:
            raise _Late
        self.gate()

    def _call(self, model: str, page: str, entries: list[tuple[str, str]], image: str | None = None
              ) -> list[verify_reader.Verdict]:  # fmt: skip
        self.pool.start(self._may_start)  # no call starts once one failed, the wall passed or the gate refused
        try:
            shown: dict[str, str] = {"picture": image} if image is not None else {}  # a reader of text takes none
            if image is not None and (layer := self.pictures[page].layer):
                shown["layer"] = layer  # a thin page: its file's own text layer beside its picture
            got = self.read(page, [s for s, _b in entries], [b for _s, b in entries], model=model, home=self.home,
                            **shown)  # fmt: skip
        finally:
            self.pool.done()
        self.cache.count()
        if (
            not isinstance(got, list)
            or len(got) != len(entries)
            or not all(getattr(v, "verdict", None) in verify_reader.VERDICTS for v in got)
        ):
            raise verify_reader.Unavailable("answer_shape")
        return [verify_reader.Verdict(str(v.verdict), str(v.part)) for v in got]


def _a_verdicts(
    run: Run, doc: Doc, pages: dict[str, list[str]]
) -> dict[tuple[int, vs.Place], verify_reader.Verdict] | None:
    """Reader A's verdicts; the control's chunk read first and alone, so a void reading pays for nothing more,
    then every other chunk side by side (verify_pool.py). None when the control was answered ``states`` twice."""
    out: dict[tuple[int, vs.Place], verify_reader.Verdict] = {}
    control, first, rest = doc.control, [], []
    for p, idx in chunks(doc, pages):
        planted = control[1] if control and (control[0].source, control[0].page) == (p.source, p.page) else None
        control = None if planted else control
        (first if planted else rest).append((p, idx, planted))

    def ask(page: str, entries: list[tuple[str, str]], planted: tuple[str, ...] | None) -> list[Any] | None:
        return run.ask(run.models[0], page, entries, control=planted)

    for batch in (first, rest):
        todo = [
            (text_at(pages, p), [(doc.items[i].st.text, doc.items[i].st.before) for i in idx], c) for p, idx, c in batch
        ]
        known = functools.partial(run.known, run.models[0])
        for (p, idx, _c), got in zip(batch, verify_pool.once_each(run.pool, ask, known, todo), strict=True):
            if got is None:
                return None
            out |= {(i, p): v for i, v in zip(idx, got, strict=True)}
    return out


def _b_verdicts(run: Run, doc: Doc, pages: dict[str, list[str]], a: dict[tuple[int, vs.Place], Any]
                ) -> dict[tuple[int, vs.Place], verify_reader.Verdict]:  # fmt: skip
    """Reader B's verdicts, every chunk side by side once reader A is back for the whole document (a statement
    on several pages is skipped by B when A found ANY of them ``states``)."""
    stated = {i for (i, _p), v in a.items() if v.verdict == "states"}
    out: dict[tuple[int, vs.Place], verify_reader.Verdict] = {}
    todo = [(p, want) for p, idx in chunks(doc, pages) if (want := [i for i in idx if i not in stated][::-1])]

    def ask(page: str, entries: list[tuple[str, str]], _planted: tuple[str, ...] | None) -> list[Any] | None:
        return run.ask(run.models[1], page, entries)

    chunked = [(text_at(pages, p), [(doc.items[i].st.text, doc.items[i].st.before) for i in want], None)
               for p, want in todo]  # fmt: skip
    known = functools.partial(run.known, run.models[1])
    for (p, want), got in zip(todo, verify_pool.once_each(run.pool, ask, known, chunked), strict=True):
        out |= {(i, p): v for i, v in zip(want, got or [], strict=False)}
    return out


def decide(doc: Doc, a: dict[tuple[int, vs.Place], Any], b: dict[tuple[int, vs.Place], Any],
           shown: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """The findings both readers agree on (module doc), one per statement, the same finding once; one read from a
    picture page (``shown``) says so."""
    out: list[dict[str, Any]] = []
    for i, item in enumerate(doc.items):
        if any(a.get((i, p)) is not None and a[(i, p)].verdict == "states" for p in item.places):
            continue
        both = [(p, a[(i, p)], b[(i, p)]) for p in item.places if (i, p) in a and (i, p) in b]
        wrong = [(p, x) for p, x, y in both if x.verdict == y.verdict == "differs"
                 and {x.part, y.part} <= item.cited.get((p.source, p.page), frozenset())]  # fmt: skip
        if verify_found.all_found(item.places) and len(wrong) < len(item.places):
            wrong = []  # no claim cites a page for it: only EVERY page that prints the figure, each differing, refuses
        hit = ("fact_differs_from_page", *wrong[0]) if wrong else None
        if hit is not None:
            code, p, x = hit
            found = {"code": code, "file": doc.name, "part": item.st.part, "paragraph": item.st.paragraph,
                     "reference": p.source, "page": p.page, "what": x.part, "say": SAY[code]}  # fmt: skip
            if verify_pictures.is_token(text_at(shown or {}, p)):
                found |= {"read_from": "picture", "say": f"{SAY[code]} {verify_pictures.SAY}"}
            out += [] if found in out else [found]
    return out


def _unverified(name: str) -> dict[str, Any]:
    return {"code": "facts_not_verified", "file": name, "fixable": False, "say": SAY["facts_not_verified"]}


def projected(cache: Cache, models: tuple[str, str], pl: Plan) -> float:
    """The most the calls still to make can cost: reader A on every statement not in the cache, and reader B on
    every statement of those pages no cached A verdict already ``states``; the control's chunk at both of its
    tries (Run.ask asks it once more when the first planting is answered ``states``)."""
    total = 0.0
    for doc in pl.docs:
        control = doc.control
        for p, idx in chunks(doc, pl.shown):
            page = text_at(pl.shown, p)
            got = pl.pictures.get(page)  # a projection of text takes no picture
            pic = {"picture": True, "layer": got.layer if got else ""} if verify_pictures.is_token(page) else {}
            texts = [doc.items[i].st.text for i in idx]
            todo = [t for t in texts if cache.get(models[0], t, page) is None]
            planted: tuple[str, ...] = ()
            if control is not None and (control[0].source, control[0].page) == (p.source, p.page):
                planted, control = control[1], None  # beside the page's first chunk only, as _a_verdicts plants it
            if planted and (todo or not any(cache.get(models[0], c, page) for c in planted)):
                tries = (*planted, *planted)[:2]
                total += sum(verify_reader.project(page, [*todo, c], models[0], **pic) for c in tries)
                todo = []
            if todo:
                total += verify_reader.project(page, todo, models[0], **pic)
            done = {t for t in texts if (v := cache.get(models[0], t, page)) is not None and v.verdict == "states"}
            more = [t for t in texts if t not in done and cache.get(models[1], t, page) is None]
            total += verify_reader.project(page, more, models[1], **pic) if more else 0.0
    return total


def check(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Saved,
          good: dict[str, list[Any]], bases: dict[str, bytes], *, replay: bool, read: Read = verify_reader.read,
          wall_s: float = WALL_S, clock: Callable[[], float] = time.monotonic, asked: list[int] | None = None,
          ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    """(findings, notes, skipped) of the independent reading (module doc). ``asked`` is given how many items were
    read (check_refuse ``not_read``). A way out that reads nothing says so, as the checking agent's do
    (check_exits.py): nothing more is paid, and the filing is told."""
    from workrunner_adapters import check_exits
    from workrunner_adapters.check_questions import Ctx

    ctx = Ctx(home, row, result, files, saved, good, bases or {})
    try:
        return _check(home, row, result, files, saved, good, bases or {}, replay=replay, read=read, wall_s=wall_s,
                      clock=clock, asked=asked if asked is not None else [], ctx=ctx)  # fmt: skip
    except still_ours.RowHeld:
        return check_exits.unread(ctx, check_exits.HELD)
    except still_ours.RowClosed:
        return check_exits.unread(ctx, check_exits.CLOSED)
    except prepare_reads.Unreachable:
        return [], [{"code": UNREACHED}], ["verify"]  # the seat did not answer: noted, never a silent pass
    except Exception:  # noqa: BLE001 - a fault of this code never blocks the filing: noted, the check goes on as before
        return [], [{"code": "verify_crashed"}], ["verify"]


def unsourced(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Saved,
              good: dict[str, list[Any]], bases: dict[str, bytes], pl: Plan) -> list[dict[str, Any]]:  # fmt: skip
    """The paragraphs that state a dollar amount the lead named no source for, then those whose fact only a claim
    that names someone covers (verify_carried.py)."""
    from workrunner_adapters import result_sweep as rs
    from workrunner_adapters.result_drafts import word

    have = verify_carried.carried(good, result, verify_found.elsewhere(home, row, good, saved.prep)[0])
    every = [i.st for doc in pl.docs for i in [*doc.items, *doc.loose]]
    lane = str((row.get("envelope") or {}).get("lane") or "")
    words = [f for f in files if word(f.name)]
    was = {f.name: f.base if f.base is not None else bases.get(f.src) for f in words}
    own = {n: rs.cents(rs.text_of(b)) for n, b in was.items() if b}  # a revision's live file states its own amounts
    barred = [f.name for f in words if f.base is None and bases.get(f.src)]  # the chronology bar matched it
    held = [i.st for doc in pl.docs for i in doc.items]  # a claim covers it
    texts = verify_found.other_texts(home, row, saved.prep)
    free = frozenset(k for t in texts for k in vs.page_keys(t)) | {("c", str(c)) for c in have}
    theirs = {n: vs.page_keys(rs.text_of(b)) for n, b in was.items() if b}
    today = rs.firm_today(str(getattr(saved.prep, "timezone", "") or ""))

    def near(iso: str) -> bool:  # the firm's day unknown: a date alone is never held
        return today is None or abs((dt.date.fromisoformat(iso) - today).days) <= verify_found.NEAR_DAYS

    return [*verify_carried.findings(every, have, lane, own, barred),
            *verify_carried.named_only(held, pl.claims, lane, barred, free, theirs, near)]  # fmt: skip


def _check(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Saved, good: dict[str, list[Any]],
           bases: dict[str, bytes], *, replay: bool, read: Read, wall_s: float, clock: Callable[[], float],
           asked: list[int], ctx: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    from workrunner_adapters import check_exits
    from workrunner_adapters.row_recipe import refused

    if replay or not enabled():
        return [], [], []
    if refused(home):
        return check_exits.unread(ctx, check_exits.REHEARSAL)
    gate = still_ours.Gate(None, home.name, still_ours.ops_home(home))
    gate()  # a person holds the row: no call at all
    pl = plan(home, row, files, saved, good, bases)
    asked.append(sum(len(doc.items) for doc in pl.docs))
    try:
        found, notes, skipped = _read_plan(home, row, result, files, saved, good, bases, pl, read=read,
                                           wall_s=wall_s, clock=clock, gate=gate)  # fmt: skip
    finally:
        pl.docs_open.close()
    later = sum(len(pl.pictures[t].at) for t in pl.unshown if t in pl.pictures)  # failed to render at call time
    return found, [*notes, *verify_pictures.notes(pl.counts, later)], skipped  # a note, never a hold


def _shows(pl: Plan) -> dict[str, Any]:
    """What a Run shares with its plan to show pictures."""
    return {"pictures": pl.pictures, "docs_open": pl.docs_open, "unshown": pl.unshown}


def _read_plan(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Saved,
               good: dict[str, list[Any]], bases: dict[str, bytes], pl: Plan, *, read: Read, wall_s: float,
               clock: Callable[[], float], gate: Callable[[], None]
               ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    if found := unsourced(home, row, result, files, saved, good, bases, pl):
        return found, [], []  # back to the lead before anything is paid to read it
    if not any(doc.items for doc in pl.docs):  # no statement holds a cited page: run's guard says what that left
        return [], [], []
    started, models, cache = clock(), verify_reader.models(), Cache(home)
    limit = projected(cache, models, pl)
    if limit <= 0:
        return _answer(home, _read_all(Run(home, read, cache, models, started + wall_s, clock, gate, **_shows(pl)),
                                       pl))  # fmt: skip
    if prepare_reads.side_ceiling(home) < limit:  # not read, and never a reason a document is not filed
        return [], [{"code": "verify_over_cap"}], ["verify"]
    purse = prepare_reads.Purse(limit, gate)
    held = prepare_reads.reserve(home, "verify", limit)
    purse.watch(verify_reader.ledger_path(home))
    try:
        with verify_wait.cut_short(_Late):
            return _answer(
                home,
                _read_all(
                    Run(home, read, cache, models, started + wall_s, clock, purse.still_ours, **_shows(pl)), pl
                ),  # fmt: skip
            )
    finally:
        prepare_reads.settle(held, purse.spent)


#: The note a document leaves when reader A passed its control twice. Its reading is not trusted and not counted,
#: and the filing goes on as it did before this check existed: a control true by chance (the swapped-in value the
#: page prints may itself be right) must not hold a good document, and ``skipped`` shows it was not read.
CONTROL_MISSED = "verify_control_missed"


#: The note when a read that could not be had is set aside (verify_wait.py): the filing goes on unread.
UNREACHED = "verify_unreached"


def _answer(home: Path, read: tuple[list[dict[str, Any]], bool, bool]
            ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    found, missed, permanent = read
    notes = [{"code": CONTROL_MISSED}] if missed else []
    if any(f["code"] == "facts_not_verified" for f in found):
        if verify_wait.over(home, permanent):
            found = [f for f in found if f["code"] != "facts_not_verified"]
            notes.append({"code": UNREACHED})
    else:
        verify_wait.clear(home)
    return found, notes, (["verify"] if notes else [])


def _read_all(run: Run, pl: Plan) -> tuple[list[dict[str, Any]], bool, bool]:
    """(findings, whether a document's control was passed twice and its reading set aside, whether the reader
    failed in a way waiting will not clear)."""
    out: list[dict[str, Any]] = []
    missed = False
    for n, doc in enumerate(pl.docs):
        if not doc.items:
            continue
        try:
            a = _a_verdicts(run, doc, pl.shown)
            if a is None:  # the control answered as stated twice: this document's reading is set aside
                missed = True
                continue
            out += decide(doc, a, _b_verdicts(run, doc, pl.shown, a), pl.shown)
        except (verify_reader.Unavailable, _Late) as exc:  # unreachable or out of time: this and every later one
            return out + [_unverified(d.name) for d in pl.docs[n:] if d.items], missed, getattr(exc, "permanent", False)
    return out, missed, False


def main(argv: Sequence[str] | None = None) -> int:
    from workrunner_adapters.verify_dry import main as dry

    return dry(argv)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CODES", "VERIFIED", "Cache", "check", "decide", "enabled", "main", "plan", "sources"]
