"""Rule keeper R2: a revision of production responses with no Index of Exhibits
gets the first draft's exhibit build (plan "Rule keeper R2", Examples 1 to 6).

Written BEFORE the build, as its answer key, by an agent that is not the
builder: these fail until ``revise/exhibits_run.py`` exists and ``set_run``
walks its stage. Nothing here is skipped or expected to fail.

Driven through the real ``ReviseSetRun`` over the versioned seat of
``test_drafting_revise_set``, given a folder (listed, and new files added to it)
so the exhibit PDFs and the stand-alone index are filed beside the responses
through ``filing.file_into_folder``. The firm-rules stage is the stand-in of
``test_drafting_revise_book`` (the ``stage`` fixture): it cites the exhibit
letters a real grid would choose, so these tests pin what code does with them.

THE SEAMS THE BUILDER IS HELD TO (each named in the plan):

* the matter is pulled again at $0 through ``revise.write_asks.read_file`` and
  ``response_scope.scope`` (plan, Design 4; ``write_asks.reread`` calls both).
  The ``matter`` fixture stands in for both, by module attribute, and lays out
  the pulled files as the pull leaves them; every page carries the client's
  name and date of birth, so code settles every page and the build is $0
  (the doorway's client refuses any call but the email read);
* the build's working directory is ``data/<exhibits_run.DIR>``, its exhibit
  plan ``exhibit_plan.FILE`` inside it (``_paired_index`` reads it);
* filing goes through ``jobs.filing.file_into_folder``, called by module
  attribute (it is spied on here).

Every name, number, page and sentence is invented (Example / Exampletown and
the exhibit kit's people).
"""

from __future__ import annotations

import hashlib
import io
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import pytest
import yaml

import exhibits_build_kit as K
from filing_kit import Killed
from test_drafting_revise_book import BOOK, NO_DOCS_RULE, Client, _index_file, _prod, stage  # noqa: F401 - stage is the pytest fixture these tests use
from test_drafting_revise_set import NAMES, SetSeat, response_doc, text_of, world  # noqa: F401 - world is the pytest fixture these tests use

from jobs.drafting import exhibit_index, exhibit_plan, exhibit_stage
from jobs.drafting.rulebook.types import Applied, StageResult

FOLDER = "folder-0001"
RFP, SPECIAL, IDX = "file-rfp", "file-special", "file-idx"
JOB = "01JBBBBBBBBBBBBBBBBBBBBBBB"
PRIOR = "01JAAAAAAAAAAAAAAAAAAAAAAA"
#: The firm's exhibit table: A and B hold the matter's documents, E none (Example 2).
#: The index is its own document (A&P's ``index_alone: true``), and a job that
#: builds exhibits runs under its own limit (``job_cap_usd``), not the revision's $10.
TABLE: dict[str, Any] = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "Medical Bills", "categories": ["billing"]},
        {"letter": "E", "title": "Wage Loss", "categories": ["employment_wage"]},
    ],
    "build": True,
    "index_alone": True,
    "job_cap_usd": 120,
}
#: The matter's documents (Example 1, scaled down): Exhibit A two, Exhibit B one,
#: one the table places nowhere (left out), none of wage loss.
MATTER_FILES = [
    K.File("11", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", [K.record(1), K.record(2)]),
    K.File("12", "Desert Imaging report.pdf", "/Medical/Desert Imaging", "medical_records", [K.record(7)]),
    K.File("13", "Valley Ortho ledger.pdf", "/Medical/Valley Ortho", "billing",
           [K.record(9).replace("OFFICE VISIT", "ITEMIZED BILL")]),
    K.File("14", "Letter to Farmers 3-2.pdf", "/Insurance", "insurance", [K.record(10)]),
]  # fmt: skip
INDEX_NAME = exhibit_index.alone_name(NAMES["rfp"])
EXHIBITS = {"Exhibit A.pdf", "Exhibit B.pdf"}
#: What a response says once a letter is written in it (the stand-in grid's choice).
CITES = {
    "1": "Responding party will produce the documents attached as Exhibit A.",
    "2": "Responding party will produce the documents attached as Exhibits A and B.",
}
#: A change that names no exhibit: the revision still changes something when the exhibits hold.
PLAIN_3 = "No responsive documents exist."


# ---- the seat: the versioned files of ``SetSeat``, and their folder ----------------------------------
class FolderSeat(SetSeat):
    """The delivery folder ``FOLDER``: every file listed in it, a new file added
    to it (``add_file``), and the client's facts with a date of birth, so the
    exhibit pages are the client's by code. ``crash_after``: the process dies
    (``Killed``, a ``BaseException``) right after that many new files landed.
    ``events`` orders every write: ``("add", name)`` and ``("version", file id)``."""

    def __init__(self, files: dict[str, tuple[str, bytes]], hand: dict[str, tuple[str, bytes]] | None = None):
        super().__init__({**files, **(hand or {})})
        self.added: list[str] = []
        self.events: list[tuple[str, str]] = []
        self.crash_after: int | None = None

    @staticmethod
    def _split(name: str) -> tuple[str, str]:
        stem, dot, ext = name.rpartition(".")
        return (stem, "." + ext) if dot else (name, "")

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [
            {"id": fid, "name": self._split(n)[0], "ext": self._split(n)[1], "size": len(self.files[fid][-1]),
             "folderId": FOLDER, "deleted": False}
            for fid, n in self.names.items()
        ]  # fmt: skip

    def file_meta(self, matter_id: str, fid: str) -> dict:
        stem, ext = self._split(self.names[fid])
        return {**super().file_meta(matter_id, fid), "name": stem, "fileExtension": ext}

    def folder_tree(self, matter_id: str) -> list[dict[str, Any]]:
        return [{"id": FOLDER, "name": "Discovery Responses", "parentId": None}]

    def add_file(self, matter_id: str, folder_id: str, name: str, data: bytes) -> dict[str, Any]:
        assert folder_id == FOLDER, folder_id
        fid = f"new-{len(self.added) + 1}"
        self.names[fid], self.files[fid] = name, [data]
        self.added.append(name)
        self.events.append(("add", name))
        if self.crash_after is not None and len(self.added) >= self.crash_after:
            self.crash_after = None
            raise Killed(f"the machine stopped right after {name} landed")
        return {"fileId": fid}

    def add_file_version(self, matter_id, fid, data, **kw):
        got = super().add_file_version(matter_id, fid, data, **kw)
        self.events.append(("version", fid))
        return got

    def matter_facts(self, matter_id: str) -> dict:
        return {**super().matter_facts(matter_id), "client_name": K.CLIENT, "client_names": [K.CLIENT],
                "client_dob": K.CLIENT_DOB_ISO}  # fmt: skip


def _rfp_seat(hand: dict[str, tuple[str, bytes]] | None = None, rfp: bytes | None = None) -> FolderSeat:
    return FolderSeat(
        {SPECIAL: (NAMES["special"], response_doc("special")), RFP: (NAMES["rfp"], rfp or response_doc("rfp"))}, hand
    )


# ---- the matter's file, pulled again at $0 ----------------------------------------------------------
@pytest.fixture
def matter(monkeypatch):
    """The pull and the scope step stood in for (``write_asks.read_file``,
    ``response_scope.scope``): ``files`` laid out as the pull leaves them,
    ``pulls`` each directory pulled into, ``deleted`` the ids whose document was
    deleted on the matter after it was listed (no bytes come down)."""
    from jobs.drafting import response_scope
    from jobs.drafting.revise import write_asks

    got = SimpleNamespace(files=list(MATTER_FILES), pulls=[], deleted=set())

    def read_file(run: Any, d: Path) -> None:
        d = Path(d)
        got.pulls.append(d)
        raw = d / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        corpus = []
        for f in got.files:
            blob = K.pdf(f.pages)
            p = raw / f"{f.id}.pdf"
            if f.id not in got.deleted:
                p.write_bytes(blob)
            corpus.append({"id": f.id, "name": f.name, "folder": f.folder, "ext": ".pdf", "ok": True, "kind": "file",
                           "path": str(p), "sha256": hashlib.sha256(blob).hexdigest(), "pages": len(f.pages)})  # fmt: skip
        (d / "corpus.json").write_text(json.dumps(corpus, indent=1), encoding="utf-8")
        (d / "extracted.jsonl").write_text("", encoding="utf-8")

    def scope(data: Path, firm_data: Any, plan: Any, providers: Any = ()) -> dict[str, Any]:
        listed = [{"id": f.id, "name": f.name, "folder": f.folder, "category": f.category, "pages": len(f.pages),
                   "read": False} for f in got.files]  # fmt: skip
        rec = {"needed": [], "files": listed}
        (Path(data) / response_scope.SCOPE).write_text(json.dumps(rec, indent=1), encoding="utf-8")
        return rec

    monkeypatch.setattr(write_asks, "read_file", read_file)
    monkeypatch.setattr(response_scope, "scope", scope)
    return got


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    """The seat's exhibit lane-proof key, proven (``exhibit_stage.KEY``): the revision
    calls the first draft's own gate (plan, critic table: no second key)."""
    monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: True)


@pytest.fixture
def filed(monkeypatch):
    """Every call of ``filing.file_into_folder``: (folder id, the manifest's names)."""
    from jobs import filing

    calls: list[tuple[str, list[str]]] = []
    real = filing.file_into_folder

    def spy(seat, matter_id, folder_id, manifest, *a, **kw):
        calls.append((str(folder_id), [str(m["name"]) for m in manifest]))
        return real(seat, matter_id, folder_id, manifest, *a, **kw)

    monkeypatch.setattr(filing, "file_into_folder", spy)
    return calls


# ---- the job -----------------------------------------------------------------------------------------
def _inputs(root: Path, table: dict[str, Any] | None) -> Path:
    """The firm's inputs with the revise stage on and, when given, the exhibit table."""
    from drafting_testkit import make_inputs

    make_inputs(root, **({"response_scope": {"exhibits": table}} if table is not None else {}))
    cfg = root / "drafting-firm.yaml"
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    (root / "phrase-book.json").write_text(json.dumps(BOOK), encoding="utf-8")
    data["inputs"]["phrase-book.json"] = hashlib.sha256((root / "phrase-book.json").read_bytes()).hexdigest()
    data["phrase_book"] = {"path": "phrase-book.json", "stages": ["revise"]}
    cfg.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return root


def _units(seat: FolderSeat, fids: tuple[str, ...]) -> list[dict[str, Any]]:
    kinds = {NAMES["special"]: "special_interrogatories", NAMES["rfp"]: "requests_for_production"}
    return [
        {"file_id": fid, "name": seat.names[fid], "size": len(seat.files[fid][0]),
         "sha256": hashlib.sha256(seat.files[fid][0]).hexdigest(), "set_type": kinds.get(seat.names[fid], ""),
         "prior_job_id": PRIOR, "folder_id": FOLDER}
        for fid in fids
    ]  # fmt: skip


def _job(world: Path, seat: FolderSeat, *, table: dict[str, Any] | None = TABLE, units: tuple[str, ...] = (SPECIAL, RFP),
         request: str = "Please revise the production responses with all firm rules.", job: str = JOB):  # fmt: skip
    """The real ``ReviseSetRun`` on ``seat``, not yet run; ``client`` its doorway's."""
    from drafting_testkit import envelope
    from jobs_testkit import PRICING
    from test_firm_wording import _store

    from jobs.drafting.revise.set_run import ReviseSetRun

    _store(world / "spec", [NO_DOCS_RULE])
    jd = world / "jobs" / job
    jd.mkdir(parents=True, exist_ok=True)
    block = {"prior_job_id": PRIOR, "folder_id": FOLDER, "units": _units(seat, units)}
    env = {**envelope(job_id=jd.name, cls="discovery_response"), "request_text": request, "slug": "example",
           "month_cents_used": 0, "allowance_remaining": 0, "revise": block}  # fmt: skip
    (jd / "job.json").write_text(json.dumps(env))
    (world / "pricing.json").write_text(json.dumps(PRICING))
    client = Client([])
    run = ReviseSetRun(jd, inputs_dir=str(_inputs(world / f"inputs-{job}", table)),
                       pricing=str(world / "pricing.json"), seat_factory=lambda: seat, client=client,
                       log=lambda _m: None)  # fmt: skip
    return run, client


def _run(world: Path, seat: FolderSeat, **kw: Any):
    run, client = _job(world, seat, **kw)
    return run.run(), client, run


def _cites(cites: dict[str, str]):
    """The stand-in grid's answer: each named response's no-documents sentence
    replaced by ``cites[n]``, applied for the firm's rule."""

    def plan(doc):
        md, applied = doc.md, []
        for n, words in cites.items():
            md = md.replace(f"answers item {n}. No documents exist.", f"answers item {n}. {words}", 1)
            applied.append(Applied("rule:wr-plain", n))
        return StageResult(md=md, applied=tuple(applied))

    return plan


def _sent(seat: FolderSeat, fid: str) -> list[str]:
    return text_of(seat.files[fid][-1])


def _added(seat: FolderSeat, name: str) -> bytes:
    (fid,) = [f for f, n in seat.names.items() if n == name and f.startswith("new-")]
    return seat.files[fid][-1]


def _index_text(seat: FolderSeat) -> str:
    return "\n".join(text_of(_added(seat, INDEX_NAME))).upper()


def _pages(blob: bytes) -> int:
    import pymupdf

    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        return len(doc)


def _notes(run: Any) -> str:
    from jobs.drafting.revise import set_run

    return (run.data / set_run.NOTES).read_text(encoding="utf-8")


# ---- the stage: where it sits, and when it runs -----------------------------------------------------
def test_the_exhibit_stage_runs_after_the_base_and_before_the_grid_names_any_letter():
    """``revise-exhibits`` is a stage of the set walk (a release-pause safe point,
    ``DraftingRun._stage``), after every base check and before the values the
    grid writes letters in. FALSIFIER: the stage after ``revise-values`` lets a
    letter be written before code knows which PDFs exist."""
    from jobs.drafting.revise import set_run

    s = list(set_run.STAGES)
    assert "revise-exhibits" in s, s
    assert s.index("revise-base") < s.index("revise-exhibits") < s.index("revise-values"), s


def test_the_exhibit_stage_is_a_safe_point_the_release_pause_checks(world, stage, matter, monkeypatch):
    """The stage start is a release-pause safe point: the walk's own
    ``stop_request.check`` is called with the stage's name."""
    from jobs import stop_request

    seen: list[str] = []
    real = stop_request.check
    monkeypatch.setattr(stop_request, "check", lambda name, *a, **kw: (seen.append(name), real(name, *a, **kw))[1])
    stage.plans["requests_for_production"] = _cites(CITES)
    v, _c, _r = _run(world, _rfp_seat())
    assert "revise-exhibits" in seen, seen
    assert v.outcome == "delivered", (v.stage, v.reason)


def _bases(run: Any, seat: FolderSeat, *, scoped: bool = True) -> None:
    """Every unit's base as ``revise-base`` leaves it, read by the real reader
    (``set_units.read_base``) from the seat's file, index files paired by the
    real pairing (``book_run.pair_indexes``); ``scoped`` False: the production
    responses are out of the request's scope."""
    from jobs.drafting.revise import book_run, index_fix, set_units as su

    for k, u in enumerate(run.units):
        d = run._udir(k)
        (d / "filed.docx").write_bytes(seat.files[u["file_id"]][-1])
        md, doc = su.read_base(d / "filed.docx", d, u["set_type"] or None)
        (d / "base.md").write_text(md, encoding="utf-8")
        index = bool(doc.is_index)
        rec = {"file_id": u["file_id"], "name": u["name"], "version": f"{u['file_id']}-v1", "sha256": u["sha256"],
               "set_type": "" if index else doc.set_type, "numbers": [] if index else doc.numbers,
               "in_scope": not index and (scoped or doc.set_type != index_fix.PRODUCTION),
               **({"index": True} if index else {})}  # fmt: skip
        run._uwrite(k, "base.json", rec)
    book_run.pair_indexes(run)


@pytest.mark.parametrize(
    "case,want",
    [("no_index", True), ("build_off", False), ("no_table", False), ("not_proven", False),
     ("production_not_in_scope", False), ("paired_index_file", False), ("index_in_the_document", False)],
)  # fmt: skip
def test_it_runs_only_for_a_production_response_in_scope_with_no_index(world, case, want, monkeypatch):
    """Design 1: the firm's build on and proven, a production response in scope,
    and no index of its own and none paired. FALSIFIER: build for a set that
    already pairs an index and the firm gets a second set of exhibits."""
    from jobs.drafting.revise import exhibits_run

    if case == "not_proven":
        monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: False)
    table = None if case == "no_table" else {**TABLE, "build": case != "build_off"}
    seat, units = _rfp_seat(), (SPECIAL, RFP)
    if case in ("paired_index_file", "index_in_the_document"):
        seat, units = _paired(case)
    run, _client = _job(world, seat, table=table, units=units)
    _bases(run, seat, scoped=case != "production_not_in_scope")
    assert exhibits_run.wanted(run) is want


# ---- Example 1: delivered with exhibits and an index -------------------------------------------------
def test_example_1_the_exhibits_and_the_index_are_filed_first_then_the_responses(world, stage, matter, filed):
    """The production responses had no index. The letters are written in, the
    exhibit PDFs and the stand-alone index filed into the delivery folder as new
    files FIRST, then the response versions; delivered, no code; the notes name
    every document in every exhibit; the new files are in the delivery proof so a
    later revision pairs them. $0: every page is the client's by code and no
    model is asked anything but the email. FALSIFIER: today the letters go out
    with no PDF and no index (the R1 ending)."""
    stage.plans["requests_for_production"] = _cites(CITES)
    seat = _rfp_seat()
    v, client, run = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not v.reason or "exhibit" not in str(v.reason), v.reason
    # the stage read the plan's letters: its document carried an index region (``_paired_index``'s fallback)
    (doc,) = [d for d in stage.seen if d.doc_type == "requests_for_production"]
    assert "INDEX OF EXHIBITS" in doc.md and "EXHIBIT A" in doc.md.upper() and "EXHIBIT B" in doc.md.upper()
    # filed: each new file once, all before the first response version, through file_into_folder
    assert Counter(seat.added) == Counter([*EXHIBITS, INDEX_NAME]), seat.added
    first_version = next(i for i, e in enumerate(seat.events) if e[0] == "version")
    assert all(i < first_version for i, e in enumerate(seat.events) if e[0] == "add"), seat.events
    assert any(folder == FOLDER and set(names) >= {*EXHIBITS, INDEX_NAME} for folder, names in filed), filed
    # the letters in the responses, and the index lists exactly the letters cited
    rfp = _sent(seat, RFP)
    assert f"Responding party answers item 1. {CITES['1']}" in rfp
    assert f"Responding party answers item 2. {CITES['2']}" in rfp
    assert "Responding party answers item 3. No documents exist." in rfp
    index = _index_text(seat)
    assert "EXHIBIT A" in index and "EXHIBIT B" in index and "EXHIBIT E" not in index, index
    assert "VALLEY ORTHO RECORDS.PDF" in index and "VALLEY ORTHO LEDGER.PDF" in index
    assert "LETTER TO FARMERS" not in index  # placed in no exhibit
    # each PDF: a cover, then each kept page
    assert _pages(_added(seat, "Exhibit A.pdf")) == 1 + 3 and _pages(_added(seat, "Exhibit B.pdf")) == 1 + 1
    # the notes list every document in every exhibit
    notes = _notes(run)
    for name in ("Valley Ortho records.pdf", "Desert Imaging report.pdf", "Valley Ortho ledger.pdf"):
        assert name in notes, notes
    # the delivery proof carries the new files: a later revision pairs them and never builds again
    proven = {str(f.get("name")) for f in v.proof["files"]}
    assert proven >= {*EXHIBITS, INDEX_NAME}, proven
    assert len(client.calls) == 1  # the email read only: the exhibits cost nothing here
    assert len(matter.pulls) == 1


# ---- Example 2: a cited letter with no document -----------------------------------------------------
def test_example_2_a_letter_with_no_document_leaves_that_response_as_filed_and_names_it(world, stage, matter):
    """FALSIFIER (plan, Verification): a keyed letter with no document ends
    ``exhibit_unresolved``. The grid wrote Exhibit E (wage loss) and the matter
    holds no wage document: code refuses the letter, response 3 stays as filed,
    the notes name the letter, and A, B and the index are filed. FALSIFIER: file
    the letter as written and the firm reads "Exhibit E" with no Exhibit E."""
    stage.plans["requests_for_production"] = _cites({**CITES, "3": "Responding party will produce Exhibit E."})
    seat = _rfp_seat()
    v, _client, run = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert "exhibit_unresolved" in str(v.reason), v.reason
    rfp = _sent(seat, RFP)
    assert "Responding party answers item 3. No documents exist." in rfp  # as filed
    assert not any("Exhibit E" in p for p in rfp), rfp
    assert f"Responding party answers item 1. {CITES['1']}" in rfp
    assert Counter(seat.added) == Counter([*EXHIBITS, INDEX_NAME]), seat.added
    assert "EXHIBIT E" not in _index_text(seat)
    assert "Exhibit E" in _notes(run)


# ---- Example 3: the folder already holds hand-filed exhibits -----------------------------------------
def _hand_index() -> bytes:
    d = docx.Document()
    for line in ("PLAINTIFF'S INDEX OF EXHIBITS", "EXHIBIT A: Medical Records",
                 "1. Valley Ortho records.pdf (Request No. 1)"):  # fmt: skip
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_example_3_a_hand_filed_index_is_paired_by_name_and_nothing_is_built(world, stage, matter):
    """SMD filed "Exhibit A - Records.pdf" and an index named as the responses'
    stand-alone index (``exhibit_index.alone_name``): the index pairs by name,
    the grid reads its letters, and nothing is pulled, built or filed new.
    FALSIFIER: no folder guard and the firm gets a second Exhibit A."""
    hand = {"hand-ex": ("Exhibit A - Records.pdf", K.pdf([K.record(1)])), "hand-ix": (INDEX_NAME, _hand_index())}
    stage.plans["requests_for_production"] = _cites({"1": CITES["1"]})
    seat = _rfp_seat(hand)
    v, _client, _run_ = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert "exhibit_hold" not in str(v.reason or ""), v.reason
    assert matter.pulls == [] and seat.added == [], (matter.pulls, seat.added)
    (doc,) = [d for d in stage.seen if d.doc_type == "requests_for_production"]
    assert "EXHIBIT A" in doc.md.upper()  # the hand index's letters reached the grid
    assert f"Responding party answers item 1. {CITES['1']}" in _sent(seat, RFP)


@pytest.mark.parametrize(
    "hand",
    [
        # exhibits filed by hand and no index at all
        {"hand-ex": ("Exhibit A - Records.pdf", K.pdf([K.record(1)]))},
        # an index the pairing cannot read: a PDF, under the stand-alone index's own stem
        {"hand-ex": ("Exhibit A - Records.pdf", K.pdf([K.record(1)])),
         "hand-ix": (INDEX_NAME.removesuffix(".docx") + ".pdf", K.pdf(["INDEX OF EXHIBITS\nEXHIBIT A"]))},
    ],
    ids=["exhibits-no-index", "index-it-cannot-read"],
)  # fmt: skip
def test_example_3_hand_filed_exhibits_it_cannot_pair_hold_before_any_spend(world, stage, matter, hand):
    """Exhibits already filed by hand that no readable index pairs: the
    exhibits hold (``exhibit_hold``) before anything is pulled or paid, nothing
    new is filed, and the revision is delivered as R1 delivers it: the change
    that names no exhibit is made, and no letter is written without its PDF."""
    stage.plans["requests_for_production"] = _cites({"1": CITES["1"], "3": PLAIN_3})
    seat = _rfp_seat(hand)
    v, client, _r = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert "exhibit_hold" in str(v.reason), v.reason
    assert matter.pulls == [] and seat.added == [], (matter.pulls, seat.added)
    rfp = _sent(seat, RFP)
    assert f"Responding party answers item 3. {PLAIN_3}" in rfp
    assert not any("Exhibit A" in p for p in rfp), rfp  # no letter without its PDF
    assert len(client.calls) == 1


# ---- Example 4: over the exhibit limit ---------------------------------------------------------------
def _priced_at(monkeypatch, usd: float) -> None:
    from jobs.drafting import exhibit_reads

    real = exhibit_reads.price

    def at(*a, **kw):
        return {**real(*a, **kw), "usd": usd}

    monkeypatch.setattr(exhibit_reads, "price", at)


def test_example_4_over_the_exhibit_limit_the_exhibits_hold_and_the_revision_is_delivered(
    world, stage, matter, monkeypatch
):
    """The reading costs more than the firm's exhibit limit: the exhibits hold
    before any spend, nothing new is filed, no letter is written without its
    PDF, and the revision is still delivered (never ``over_cap`` for the whole
    revision: ``_estimate_set`` prices no exhibit). SMD is paged by the hourly
    check (``exhibit_hold`` is ``smd_noted``)."""
    from bin.lib import work_health_drafting as triage

    _priced_at(monkeypatch, 1_000.0)
    stage.plans["requests_for_production"] = _cites({**CITES, "3": PLAIN_3})
    seat = _rfp_seat()
    v, client, _r = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert "exhibit_hold" in str(v.reason) and "over_cap" not in str(v.reason), v.reason
    assert triage.TRIAGE["exhibit_hold"] == "smd_noted"
    assert seat.added == []
    rfp = _sent(seat, RFP)
    assert f"Responding party answers item 3. {PLAIN_3}" in rfp
    assert not any("Exhibit" in p for p in rfp), rfp
    assert len(client.calls) == 1


@pytest.mark.parametrize("usd,builds", [(15.0, True), (150.0, False)], ids=["under-the-exhibit-limit", "over-it"])
def test_the_exhibits_run_under_the_firms_exhibit_limit_not_the_revisions_cap(
    world, stage, matter, monkeypatch, usd, builds
):
    """Design 3: the exhibit part runs under ``exhibit_plan.job_cap`` ($120 here:
    the firm file requires at least the per-job cap), not the revision's $10 cap
    (``revise/run.REVISE_CAP_USD``). $15 of readings builds; $150 holds. FALSIFIER: price the exhibits under the revision's cap and
    every real matter's exhibits hold (measured $11.70 and $12.70 on two)."""
    from jobs.drafting.revise import run as revise_run

    assert revise_run.REVISE_CAP_USD < 15.0 < exhibit_plan.job_cap({"response_scope": {"exhibits": TABLE}}) < 150.0
    _priced_at(monkeypatch, usd)
    stage.plans["requests_for_production"] = _cites(CITES)
    seat = _rfp_seat()
    v, _client, _r = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert ("exhibit_hold" not in str(v.reason or "")) is builds, v.reason
    assert (Counter(seat.added) == Counter([*EXHIBITS, INDEX_NAME])) is builds, seat.added


# ---- Example 5: an index already pairs ----------------------------------------------------------------
_IN_DOC = ["INDEX OF EXHIBITS", "EXHIBIT A: SAMPLE RECORDS", "1. Records of Example Clinic (Request No. 1)"]


def _paired(kind: str) -> tuple[FolderSeat, tuple[str, ...]]:
    if kind == "index_in_the_document":
        return _rfp_seat(rfp=_prod({}, _IN_DOC)), (SPECIAL, RFP)
    seat = _rfp_seat(rfp=_prod({}, None))
    seat.names[IDX], seat.files[IDX] = INDEX_NAME, [_index_file()]
    return seat, (SPECIAL, RFP, IDX)


@pytest.mark.parametrize("kind", ["index_in_the_document", "index_file_paired"])
def test_example_5_an_index_already_paired_builds_nothing_and_files_what_it_files_today(world, stage, matter, kind):
    """Nothing is pulled, built or filed new, and every file sent is byte for
    byte what the same request sends with the build switched off. FALSIFIER: a
    set that pairs an index gets a second set of exhibits."""
    stage.plans["requests_for_production"] = lambda doc: StageResult(
        md=doc.md.replace("Responding party answers item 2.", "Responding party answers item 2. None.", 1),
        applied=(Applied("rule:wr-plain", "2"),),
    )
    on, units = _paired(kind)
    v_on, _c, _r = _run(world, on, units=units)
    off, units = _paired(kind)
    v_off, _c, _r = _run(world, off, units=units, table={**TABLE, "build": False}, job="01JCCCCCCCCCCCCCCCCCCCCCCC")
    assert (v_on.outcome, v_on.reason) == (v_off.outcome, v_off.reason), (v_on.reason, v_off.reason)
    assert v_on.outcome == "delivered", (v_on.stage, v_on.reason)
    assert matter.pulls == [] and on.added == [], (matter.pulls, on.added)
    assert on.sent == off.sent and on.sent, (on.sent, off.sent)
    for fid in on.sent:
        assert on.files[fid][-1] == off.files[fid][-1], fid


# ---- Example 6: a stop after Exhibit A was filed ------------------------------------------------------
@pytest.mark.parametrize(
    "crash_after", [1, 2, 3], ids=["after-the-first-upload", "after-the-second", "after-the-third"]
)
def test_example_6_a_stop_after_each_upload_resumes_and_files_each_file_once(world, stage, matter, crash_after):
    """The machine stops right after the Nth new file landed (a release): the
    resume reads what landed back from its record (``filing.file_into_folder``:
    intent written before each send, read back by size and hash, never re-sent)
    and files the rest. Every exhibit and the index are in the folder exactly
    once, and the production responses get exactly one new version. FALSIFIER:
    file by listing alone and the lagging listing sends a second Exhibit A."""
    stage.plans["requests_for_production"] = _cites(CITES)
    seat = _rfp_seat()
    seat.crash_after = crash_after
    with pytest.raises(Killed):
        _run(world, seat)
    assert len(seat.added) == crash_after
    v, _client, _r = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert Counter(seat.added) == Counter([*EXHIBITS, INDEX_NAME]), seat.added
    assert len(seat.files[RFP]) == 2, len(seat.files[RFP])
    assert len(matter.pulls) == 1  # the resume pulls nothing again


# ---- the falsifier: a deleted source document ---------------------------------------------------------
def test_a_source_document_deleted_on_the_matter_holds_the_exhibits_and_files_no_letter(world, stage, matter):
    """FALSIFIER (plan, Verification): a deleted source document must end
    ``exhibit_hold``. The ledger was listed and then deleted on the matter, so
    its bytes never came down: the exhibits hold before any spend, no PDF or
    index is filed, no letter is written, and the change that names no exhibit
    is still delivered. FALSIFIER: build the exhibits it can and Exhibit B is
    filed short of the firm's bill."""
    matter.deleted.add("13")
    stage.plans["requests_for_production"] = _cites({**CITES, "3": PLAIN_3})
    seat = _rfp_seat()
    v, client, _r = _run(world, seat)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert "exhibit_hold" in str(v.reason), v.reason
    assert seat.added == []
    rfp = _sent(seat, RFP)
    assert f"Responding party answers item 3. {PLAIN_3}" in rfp
    assert not any("Exhibit" in p for p in rfp), rfp
    assert len(client.calls) == 1


# ---- ``_paired_index`` falls back to the plan ---------------------------------------------------------
def test_the_paired_index_falls_back_to_a_region_read_from_the_plan_file_each_time(world):
    """Design 5: with no paired index file, ``book_run._paired_index`` gives the
    grid a region built from the exhibit build's plan, read from the plan file
    on every call (no stored key): the plan changed, the region changes; the
    plan gone, no region. FALSIFIER: a region cached at first read offers a
    letter the build later dropped."""
    from jobs.drafting.revise import book_run, exhibits_run

    seat = _rfp_seat()
    run, _client = _job(world, seat)
    _bases(run)
    d = run.data / exhibits_run.DIR
    d.mkdir(parents=True, exist_ok=True)

    def plan(letters: list[tuple[str, str, str]]) -> None:
        rec = {"exhibits": [{"letter": x, "title": t, "categories": [], "files": [{"id": f"f{x}", "name": n,
                                                                                    "category": "medical_records"}]}
                            for x, t, n in letters], "left_out": []}  # fmt: skip
        (d / exhibit_plan.FILE).write_text(json.dumps(rec), encoding="utf-8")

    plan([("A", "Medical Records", "Valley Ortho records.pdf"), ("B", "Medical Bills", "Valley Ortho ledger.pdf")])
    first = book_run._paired_index(run, 1).upper()
    assert "INDEX OF EXHIBITS" in first and "EXHIBIT A" in first and "EXHIBIT B" in first, first
    plan([("A", "Medical Records", "Valley Ortho records.pdf")])
    second = book_run._paired_index(run, 1).upper()
    assert "EXHIBIT A" in second and "EXHIBIT B" not in second, second
    (d / exhibit_plan.FILE).unlink()
    assert book_run._paired_index(run, 1) == ""
    assert book_run._paired_index(run, 0) == ""  # never for a document that is not the production set


# ---- R1's row, its meaning now: the build off, a set with no index files as R1 files it ----------------
def test_with_the_exhibit_build_off_a_set_with_no_index_files_as_r1_files_it(world, stage, matter):
    """Rule keeper R1's ``rule_no_index_production_set_files`` (lifecycle row):
    for a firm whose exhibit build is off (or not proven on its seat), a
    production set with no index still files its change, the letters left as
    the firm-rules stage leaves them; nothing is pulled or built and no file is
    added. FALSIFIER: build exhibits for a firm that never switched them on."""
    from jobs.drafting.revise import exhibits_run

    stage.plans["requests_for_production"] = _cites({"3": PLAIN_3})
    seat = _rfp_seat()
    run, _client = _job(world, seat, table={**TABLE, "build": False})
    v = run.run()
    assert exhibits_run.wanted(run) is False
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert matter.pulls == [] and seat.added == []
    assert f"Responding party answers item 3. {PLAIN_3}" in _sent(seat, RFP)
