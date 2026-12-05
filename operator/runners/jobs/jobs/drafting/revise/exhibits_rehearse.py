"""The $0 rehearsal of a revision that builds its exhibits (``exhibits_run``),
over one ask's saved matter, and its score.

``set_rehearse.py --book ... --exhibits <ask's matter folder>`` runs the job's
own exhibit stage between the base and the values (``book_rehearse``), with:

* the matter "pulled again" from the saved folder: ``write_asks.read_file``
  stood in for by a copy, and ``response_scope.scope`` by the saved
  ``scope.json`` (the job calls both by module attribute). The saved
  ``extracted.jsonl`` holds only the files the delivering job's own sets read,
  so scoping it again would drop the rest; its ``scope.json`` lists every file;
* every picture read from the supplied page-store copy only (read-only), and
  every whose-page look from the saved answers only (``exhibit-looks.json``).
  A page with neither is counted and left as the job leaves an unread page,
  never paid and never guessed;
* the delivery folder's listing from ``folder.json`` (the seat's own rows);
  every other seat call refuses, so nothing is filed (proof mode).

The ask's matter folder::

    scope.json corpus.json facts.json raw/ ...  the delivering job's data, as the pull left it
    folder.json      {"folder_id": "...", "files": [<the seat's list_files rows>]}   (optional)
    categories.json  {"<request no>": ["<category>", ...]}  what each request asks for  (optional)

:func:`score` reads what the run left and fails on any of: a production
phrase with no letter and no ``exhibit_unresolved``; index letters other than
the cited letters; a cited letter with no built PDF; a cited PDF holding no
document of the category asked (the request's ``categories.json`` entry, else
the firm's exhibit table: the plan's own categories, never the model's
answer); an output not byte-identical to its baseline; an exhibit outcome other
than the one expected.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

from .. import exhibit_index as xi, exhibit_plan as xp, exhibit_reads as R, exhibits as X
from ..rulebook import makers
from .prior import docx_to_md

Key = tuple[str, int]
#: What the job makes from the pull: never copied from the saved folder, so the rehearsal makes it again.
MADE = frozenset({X.OUT_DIR, X.BUILT, X.PAGE_MAP, xp.FILE, "exhibits-price.json"})
STORE_ENV, PROOF_ENV = "JOBS_TEXTCACHE_DIR", "JOBS_PROOF_RUN"
FOLDER, CATEGORIES = "folder.json", "categories.json"
_INDEX_LINE = re.compile(r"^\W*EXHIBIT\s+([A-Z]{1,2})\s*:", re.I | re.M)
OUTCOMES = ("built", "held", "none")


@dataclass
class Offline:
    """What the offline step could not answer at $0, and what it stood in for."""

    unread: set[Key] = field(default_factory=set)
    unlooked: set[Key] = field(default_factory=set)
    pulled: int = 0
    #: The firm's library lives on the seat: the file the index is laid in is never
    #: picked here, and the index is written as plain paragraphs, never laid out or format-checked.
    unpicked: int = 0
    unlaid: int = 0


class FolderSeat:
    """The seat as the rehearsal has it: the delivery folder's saved listing, and
    the bytes of a listed file the ask saved beside it (a row's ``local_path``,
    under the matter folder: a hand-filed index the folder guard reads); nothing else."""

    def __init__(self, rows: list[dict[str, Any]], root: Path | None = None) -> None:
        self.rows, self.root = rows, root

    def list_files(self, _matter_id: str) -> list[dict[str, Any]]:
        return [{k: v for k, v in r.items() if k != "local_path"} for r in self.rows]

    def _local(self, fid: str) -> Path | None:
        row = next((r for r in self.rows if str(r.get("id")) == fid and r.get("local_path")), None)
        return Path(self.root or ".") / str(row["local_path"]) if row else None

    def mint(self, _matter_id: str, file_ids: list[Any]) -> list[dict[str, Any]]:
        return [{"id": str(f), "url": f"rehearsal:{f}"} for f in file_ids if self._local(str(f)) is not None]

    def fetch(self, url: str, dest: Path, _size: Any) -> int:
        src = self._local(url.removeprefix("rehearsal:"))
        if src is None or not src.is_file():
            raise RuntimeError(f"rehearsal: no saved copy of {url}")
        shutil.copyfile(src, dest)
        return Path(dest).stat().st_size

    def folder_tree(self, _matter_id: str) -> list[dict[str, Any]]:
        return []

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"rehearsal: the seat's {name} is never called; nothing is filed")


def folder(matter: Path) -> tuple[str, list[dict[str, Any]]]:
    p = Path(matter) / FOLDER
    if not p.is_file():
        return "", []
    body = json.loads(p.read_text(encoding="utf-8"))
    return str(body.get("folder_id") or ""), list(body.get("files") or [])


def _copy_pull(matter: Path, d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    for p in sorted(Path(matter).iterdir()):
        t = d / p.name
        if p.name in MADE or p.name in (FOLDER, CATEGORIES) or t.exists() or t.is_symlink():
            continue
        if p.is_dir():
            t.symlink_to(p.resolve())  # the pulled files are read, never written: a link, not a copy of GBs
        else:
            shutil.copy2(p, t)


@contextmanager
def offline(matter: Path, page_store: Path | None) -> Iterator[Offline]:
    """The job's exhibit stage at $0 (module docstring), undone on the way out."""
    from .. import library_pick, response_scope
    from . import exhibits_run, write_asks

    off = Offline()

    def pick_base(_run: Any, **_kw: Any) -> None:
        off.unpicked += 1

    def lay_index(_run: Any, md: str, out: Path) -> Path:
        import docx

        out.parent.mkdir(parents=True, exist_ok=True)
        doc = docx.Document()
        for para in (p.strip() for p in md.split("\n\n")):
            if para:
                doc.add_paragraph(para)
        doc.save(str(out))
        off.unlaid += 1
        return out

    def read(self: R.Readers, pages: list[Key]) -> dict[Key, str]:
        have = self.stored(pages)
        off.unread |= {k for k in pages if k not in have}
        return have

    def looks(self: R.Readers, pages: list[Key], _client: str, _dob: str | None) -> dict[Key, str]:
        have = self.looked(pages)
        miss = {k for k in pages if k not in have}
        off.unlooked |= miss
        if miss:
            raise R.ReadFailed("look_failed", f"{len(miss)} whose-page look(s) have no saved answer (never paid)")
        return have

    def pull(_run: Any, d: Path) -> None:
        _copy_pull(matter, Path(d))
        off.pulled += 1

    real_scope = response_scope.scope

    def scope(data: Path, *a: Any, **kw: Any) -> dict[str, Any]:
        saved_rec = Path(matter) / response_scope.SCOPE
        if not saved_rec.is_file():
            return real_scope(data, *a, **kw)
        shutil.copy2(saved_rec, Path(data) / response_scope.SCOPE)
        return dict(json.loads(saved_rec.read_text(encoding="utf-8")))

    targets: list[tuple[Any, str, Any]] = [(R.Readers, "read", read), (R.Readers, "looks", looks),
                                           (write_asks, "read_file", pull), (response_scope, "scope", scope),
                                           (library_pick, "pick_base", pick_base),
                                           (exhibits_run, "_lay_index", lay_index)]  # fmt: skip
    saved = [(o, n, getattr(o, n)) for o, n, _f in targets]
    env = {k: os.environ.get(k) for k in (STORE_ENV, PROOF_ENV)}
    try:
        for o, n, f in targets:
            setattr(o, n, f)
        os.environ[PROOF_ENV] = "1"
        if page_store is not None:
            os.environ[STORE_ENV] = str(page_store)
        else:
            os.environ.pop(STORE_ENV, None)
        yield off
    finally:
        for o, n, f in saved:
            setattr(o, n, f)
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class FirmView:
    """The firm as the job reads it (every attribute the real one's), with the
    rehearsal's phrase book in place of its own."""

    def __init__(self, real: Any, book_path: Path, book_text: str) -> None:
        self._real, self._book, self._text = real, str(book_path), book_text
        self.data = {**real.data, "phrase_book": {"path": self._book, "stages": ["revise"]}}

    def read(self, rel: str) -> str:
        return self._text if rel == self._book else self._real.read(rel)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def firm_view(real: Any, book_path: Path, book_text: str) -> FirmView:
    return FirmView(real, book_path, book_text)


def attach(run: Any, real_firm: Any, matter: Path, client: Any, pricing: str | Path | None, book_path: Path) -> None:
    """Give a book rehearsal's run what the exhibit stage reads: the firm, a
    paid session over the recorded client ($0: no call reaches a vendor), the
    job, the facts, the folder's listing and a seat that files nothing."""
    from ... import paid

    run.firm = firm_view(real_firm, book_path, book_path.read_text(encoding="utf-8"))
    b = real_firm.data["budget"]
    caps = paid.Caps(cap_usd=float(b["per_job_cap_usd"]), monthly_budget_usd=float(b["monthly_budget_usd"]),
                     usd_per_scanned_page=float(b["usd_per_scanned_page"]))  # fmt: skip
    session = paid.open_session(run.data, caps, pricing=pricing, client=client,
                                usd_per_million_chars=float(b.get("usd_per_million_chars") or 1.0), log=run.log)  # fmt: skip
    run.pricing, run.budget, run.limits, run.doorway = session.pricing, session.budget, session.limits, session.doorway
    facts_src = Path(matter) / "facts.json"
    facts = json.loads(facts_src.read_text(encoding="utf-8")) if facts_src.is_file() else {}
    (run.data / "facts.json").write_text(json.dumps(facts, indent=1), encoding="utf-8")
    folder_id, rows = folder(matter)
    matter_id = str(facts.get("matter_id") or "rehearsal")
    job_dir = run.data.parent / "job"
    job_dir.mkdir(parents=True, exist_ok=True)
    run.job = SimpleNamespace(request_text=run.job.request_text, matter_id=matter_id, file_to_id=matter_id,
                              job_dir=job_dir, data=run.data, cap_cents=None, month_cents_used=None,
                              slug="rehearsal", document_class=run.cls)  # fmt: skip
    run.revise = {**run.revise, "folder_id": folder_id}
    run.units = [{**u, "folder_id": folder_id} for u in run.units]
    run.seat, run.dview, run.notes = FolderSeat(rows, Path(matter)), None, []


# ---- what the run left ---------------------------------------------------------------------
def built_records(data: Path) -> list[dict[str, Any]]:
    return [r for p in sorted(Path(data).rglob(X.BUILT)) if isinstance(r := X._read(p), dict)]


def outcome(recs: list[dict[str, Any]]) -> str:
    if any(r.get("hold") for r in recs):
        return "held"
    return "built" if any(r.get("built") for r in recs) else "none"


def index_letters(data: Path) -> list[str] | None:
    """The letters the stand-alone index the run made lists: its Word file,
    else its markdown, else its record; None when the run made no index."""
    data = Path(data)
    docs = sorted(data.rglob("* - Index of Exhibits.docx"))
    if docs:
        return sorted({m.upper() for d in docs for m in _INDEX_LINE.findall(docx_to_md(d))})
    mds = sorted(data.rglob(xi.ALONE_MD))
    if mds:
        return sorted({m.upper() for p in mds for m in _INDEX_LINE.findall(p.read_text(encoding="utf-8"))})
    recs = sorted(data.rglob(xi.RECORD))
    if recs:
        return sorted(xi.listed([p.parent for p in recs]))
    return None


def slot_keys(book: Any) -> frozenset[str]:
    """The phrase book's production phrases: the entries with an exhibit slot."""
    return frozenset(k for k, e in book.entries.items() if makers._SLOT.search(e.text))


def refused(data: Path, k: int) -> set[str]:
    """The responses of document ``k`` the job left as filed because a letter had no PDF."""
    from . import exhibits_run

    got = X._read(Path(data) / exhibits_run.DIR / exhibits_run.REFUSED)
    rows = got.get(f"{k:02d}") if isinstance(got, dict) else None
    return {str(r[0]) for r in rows or []}


def unit_facts(run: Any, k: int, slots: frozenset[str]) -> dict[str, Any]:
    """One document's production phrases, unresolved rows and cited letters, from what the run left."""
    from . import book_run

    base = run._ujson(k, "base.json") or {}
    rec = run._ujson(k, "render.json") or {}
    md = docx_to_md(Path(rec["out"])) if rec.get("out") else (run._udir(k) / "base.md").read_text(encoding="utf-8")
    stage = run._ujson(k, book_run.STAGE_FILE) or {}
    cited = {n: ls for n, ls in xi.produced(md).items() if ls} if base.get("set_type") == xp.PRODUCTION else {}
    unresolved = {str(x["item"]) for x in stage.get("left") or [] if x.get("reason") == makers.EXHIBIT}
    unresolved |= refused(run.data, k)  # a letter with no PDF the job dropped (``exhibits_run.refuse``)
    applied = [a for a in stage.get("applied") or [] if a.get("key") in slots and str(a["item"]) not in unresolved]
    lettered = sum(bool(cited.get(int(re.sub(r"\D", "", str(a["item"])) or 0))) for a in applied)
    return {"document": run.dirs[k].name, "out": rec.get("out") or str(run.dirs[k] / "base.docx"),
            "phrases": len(applied) + len(unresolved), "with_letter": lettered,
            "unresolved": sorted(unresolved),
            "cited": {str(n): ls for n, ls in sorted(cited.items())}}  # fmt: skip


def expected(matter: Path, firm_data: dict[str, Any] | None) -> Callable[[str, str], tuple[set[str], str]]:
    """(the categories a cite of ``letter`` for request ``n`` must hold one of, and their source)."""
    p = Path(matter) / CATEGORIES
    asked = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    table = xp.table(firm_data)
    letters = table.by_letter() if table is not None else {}

    def of(n: str, letter: str) -> tuple[set[str], str]:
        if n in asked:
            return set(asked[n]), "request"
        e = letters.get(letter)
        return (set(e.categories), "table") if e is not None else (set(), "table")

    return of


def file_categories(matter: Path) -> dict[str, str]:
    p = Path(matter) / "scope.json"
    if not p.is_file():
        return {}
    return {str(f["id"]): str(f.get("category") or "") for f in json.loads(p.read_text(encoding="utf-8"))["files"]}


def score(
    units: list[dict[str, Any]],
    index: list[str] | None,
    recs: list[dict[str, Any]],
    categories: dict[str, str],
    want: Callable[[str, str], tuple[set[str], str]],
    baseline: Path | None = None,
    expect: str | None = None,
    off: Offline | None = None,
) -> dict[str, Any]:
    """The ask's exhibit score (module docstring); ``ok`` False on any mismatch, each named in ``mismatches``."""
    miss: list[str] = []
    total, lettered = sum(u["phrases"] for u in units), sum(u["with_letter"] for u in units)
    unresolved = [{"document": u["document"], "item": i} for u in units for i in u["unresolved"]]
    if lettered + len(unresolved) != total:
        miss.append(
            f"{total - lettered - len(unresolved)} production phrase(s) with no letter and no exhibit_unresolved"
        )
    if unresolved:  # the plan's pass line: every production phrase carries a built letter
        miss.append(f"{len(unresolved)} exhibit_unresolved row(s): a response names an exhibit with no document")
    cited = sorted({x for u in units for ls in u["cited"].values() for x in ls})
    listed = index or []
    if sorted(listed) != cited:
        miss.append(f"the index lists {listed or 'nothing'}, the responses cite {cited or 'nothing'}")
    pdfs: dict[str, list[str]] = {}
    for r in recs:
        for b in r.get("built") or []:
            if Path(str(b.get("path"))).is_file():
                pdfs[str(b["letter"])] = [str(d["id"]) for d in b.get("documents") or []]
    nopdf = [x for x in cited if x not in pdfs]
    if nopdf:
        miss.append(f"cited with no built PDF: {', '.join(nopdf)}")
    checks = []
    for u in units:
        for n, ls in u["cited"].items():
            for x in ls:
                if x not in pdfs:
                    continue
                need, basis = want(n, x)
                found = sorted({categories.get(i, "") for i in pdfs[x]})
                ok = bool(need & set(found))
                checks.append({"document": u["document"], "request": n, "letter": x, "ok": ok, "basis": basis,
                               "expected": sorted(need), "found": found})  # fmt: skip
                if not ok:
                    miss.append(
                        f"{u['document']} request {n}: Exhibit {x} holds no {' or '.join(sorted(need)) or 'asked'} document"
                    )
    same: dict[str, bool | None] = {}
    if baseline is not None:
        for u in units:
            b = Path(baseline) / f"{u['document']}.docx"
            same[u["document"]] = b.is_file() and b.read_bytes() == Path(u["out"]).read_bytes()
            if not same[u["document"]]:
                miss.append(
                    f"{u['document']}: not byte-identical to its baseline" + ("" if b.is_file() else " (none given)")
                )
    got = outcome(recs)
    if expect is not None and got != expect:
        miss.append(f"the exhibits ended {got}, expected {expect}")
    return {
        "outcome": got, "hold": next((r["hold"] for r in recs if r.get("hold")), None),
        "phrases": {"total": total, "with_letter": lettered}, "unresolved": unresolved,
        "index": listed, "made_index": index is not None, "cited": cited, "pdfs": sorted(pdfs),
        "categories": checks, "baseline": same,
        "pages_needing_read": len(off.unread) if off else 0, "looks_unanswered": len(off.unlooked) if off else 0,
        "index_laid_out": not (off and (off.unpicked or off.unlaid)),
        "mismatches": miss, "ok": not miss,
    }  # fmt: skip


@dataclass
class ExhibitStep:
    """The exhibit stage inside a book rehearsal (``book_rehearse.rehearse``'s ``exhibits``).
    Run inside :func:`offline`, whose :class:`Offline` it is given."""

    matter: Path
    firm: Any
    book_path: Path
    off: Offline
    pricing: str | Path | None = None
    baseline: Path | None = None
    expect: str | None = None

    def attach(self, run: Any, client: Any) -> None:
        attach(run, self.firm, self.matter, client, self.pricing, self.book_path)

    def before_values(self, run: Any) -> None:
        """The job's own stage, between the base checks and the values (plan, "When it runs")."""
        from . import exhibits_run

        if exhibits_run.wanted(run):
            exhibits_run.build(run)

    def after_render(self, run: Any) -> None:
        """The index from the letters the rendered responses cite, when the stage writes it after the render."""
        from . import exhibits_run

        after = getattr(exhibits_run, "index", None)
        if callable(after):
            after(run)

    def score(self, run: Any, book: Any) -> dict[str, Any]:
        slots = slot_keys(book)
        units = [unit_facts(run, k, slots) for k in run._scoped()]
        return score(units, index_letters(run.data), built_records(run.data), file_categories(self.matter),
                     expected(self.matter, run.firm.data), self.baseline, self.expect, self.off)  # fmt: skip


__all__ = ["ExhibitStep", "FolderSeat", "Offline", "attach", "built_records", "expected", "file_categories", "firm_view",
           "index_letters", "offline", "outcome", "score", "slot_keys", "unit_facts"]  # fmt: skip
