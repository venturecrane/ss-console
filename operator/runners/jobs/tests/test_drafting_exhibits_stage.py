"""The exhibit stage's paid readings, holds and reply block, PR 2 (plan
2026-12-01, Examples 2 to 6; the holds of "Holds never take the responses down").

``exhibit_stage.stage`` runs on the PR 1 kit's matter with a scripted doorway:
every model answer is a value from a closed list, and code decides what it
means. Every name and number is invented (``exhibits_build_kit``).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import exhibits_build_kit as K
from jobs.drafting import exhibit_reads as R, exhibit_stage as S, exhibits as X
from jobs.stages import vision, whose_page
from workspace_broker import delivered_exhibits, delivered_matter


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    monkeypatch.setattr(S, "proven", lambda run_dir=None: True)


class Doorway:
    """Answers by prompt: a picture read's text by page, a kind batch per page
    label, a whose-page look by page. ``fail`` names what does not come back."""

    def __init__(self, texts=None, kinds=None, looks=None, fail=(), cost=0.0):
        self.texts, self.kinds, self.looks, self.fail = texts or {}, kinds or {}, looks or {}, set(fail)
        self.calls: list[str] = []
        #: USD each call adds to the job's ledger (``run.budget.refresh``).
        self.cost, self.spent = cost, 0.0

    def call(self, stage, *, model, system, messages, max_tokens, effort="", custom_id=""):
        self.calls.append(custom_id)
        self.spent += self.cost
        if system == vision.SYSTEM:
            if "read" in self.fail:
                raise RuntimeError("the read did not come back")
            fid, _, p = custom_id.removeprefix("exhibit-read-").rpartition("-p")
            return SimpleNamespace(text=self.texts[(fid, int(p))], stop_reason="end_turn")
        if system.startswith(R.KIND_SYSTEM):
            labels = [c["text"][5:-1] for c in messages[0]["content"] if c["type"] == "text"]
            body = {lbl: self.kinds.get(lbl, {"sender": "provider", "addressee": "client", "kind": "record"})
                    for lbl in labels}  # fmt: skip
            return SimpleNamespace(text=json.dumps(body), stop_reason="end_turn")
        assert system == whose_page.system(), system[:80]
        if "look" in self.fail:
            raise RuntimeError("the look did not come back")
        fid, _, rest = custom_id.removeprefix("exhibit-look-").rpartition("-p")
        subject = self.looks.get((fid, int(rest.split("-")[0])), "client")
        return SimpleNamespace(text=json.dumps({"subject": subject, "basis": "name"}), stop_reason="end_turn")


class Firm:
    def __init__(self, body: dict[str, Any]) -> None:
        self.data = {**body, "firm": {"display_name": K.FIRM_NAME}}

    def model(self, _stage: str) -> str:
        return "claude-sonnet-5-5"


def _run(m: K.Matter, tmp_path: Path, doorway: Doorway, facts: dict[str, Any] | None = None) -> Any:
    job_dir = tmp_path / "job"
    job_dir.mkdir(exist_ok=True)
    facts = facts if facts is not None else K.FACTS
    logs: list[str] = []
    return SimpleNamespace(
        data=m.data, doorway=doorway, firm=Firm(K.firm()), log=logs.append, logs=logs,
        job=SimpleNamespace(matter_id="m-1", job_dir=job_dir), _json=lambda _name: facts,
        budget=SimpleNamespace(refresh=lambda: 3.0 + doorway.spent),
    )  # fmt: skip


def _stage(tmp_path: Path, doorway: Doorway, files: list[K.File] | None = None, facts=None, usd=100.0):
    """The stage on a priced job (``usd``: the exhibits' price, as ``price`` wrote it)."""
    m = K.make(tmp_path, files if files is not None else K.main_files())
    X._atomic(m.data / S.PRICE, {"usd": usd})
    run = _run(m, tmp_path, doorway, facts)
    return m, run, S.stage(run, K.PLAN)


def _reply(m: K.Matter, filed: list[str]) -> str:
    rec = S.built_record(m.data)
    X._atomic(m.data / X.BUILT, {**rec, "filed": filed})
    return delivered_exhibits.render({"exhibits": S.reply(m.data)}, delivered_matter._s)


# ---- Examples 2 to 6: what is kept, what the reply says ---------------------------------------


#: The look's answers on the kit's matter: the two other-person pages inside
#: the client's chart (code sends them to it, never leaves them out) are the
#: other person's; the unidentified statement is nobody's.
LOOKS = {("1", 10): "other", ("1", 11): "other", ("4", 2): "none"}


@pytest.fixture
def main(tmp_path):
    """The kit's matter with the look's answers (``LOOKS``)."""
    door = Doorway(looks=LOOKS)
    m, run, rec = _stage(tmp_path, door)
    assert rec is not None and rec["hold"] is None, run.logs
    return m, run, rec, door


def test_example_2_another_persons_whole_chart_is_in_no_exhibit_and_the_reply_names_it_by_place(main):
    m, _run_, rec, _ = main
    a = next(b for b in rec["built"] if b["letter"] == "A")
    assert "2" not in {d["id"] for d in a["documents"]}
    other = [o for o in rec["delivery"]["other"] if o["whole"]]
    assert other == [{"letter": "A", "position": 2, "pages": 5, "whole": True}]
    text = _reply(m, ["A", "B", "D"])
    assert "A 5-page record set, the second document listed for Exhibit A, belongs to a different person" in text
    assert "Inpatient chart" not in text


def test_example_3_the_narrow_paperwork_is_left_out_and_counted_and_the_firms_letter_kept_for_review(main):
    m, _run_, rec, _ = main
    a = next(b for b in rec["built"] if b["letter"] == "A")
    assert a["documents"][0]["pages"][:2] == [2, 4]
    left = rec["delivery"]["by_letter"]["A"]["left_out"]
    assert left["cover"] == 1 and left["authorization"] == 1 and "request_letter" not in left
    text = _reply(m, ["A", "B", "D"])
    assert "fax and vendor cover sheets (1 page)" in text
    notes = "\n".join(S.notes(m.data, K.xp.PRODUCTION))
    assert "kept for your review: 3 pages naming the firm (letterhead, requests, firm paper)" in notes


def test_example_4_two_pages_of_another_person_inside_the_clients_chart_are_left_out_and_named(main):
    m, _run_, rec, _ = main
    a = next(b for b in rec["built"] if b["letter"] == "A")
    chart = next(d for d in a["documents"] if d["id"] == "1")
    assert 10 not in chart["pages"] and 11 not in chart["pages"]
    assert {"letter": "A", "position": 1, "pages": 2, "whole": False} in rec["delivery"]["other"]
    assert "Of the first document listed for Exhibit A, 2 pages showing a different person were left out." in _reply(
        m, ["A", "B", "D"]
    )


def test_example_5_a_statement_the_look_cannot_tie_to_anyone_is_kept_and_named_for_review(main):
    m, _run_, rec, door = main
    assert any(c.startswith("exhibit-look-4-p2") for c in door.calls)
    b = next(b for b in rec["built"] if b["letter"] == "B")
    assert 2 in b["documents"][0]["pages"]
    assert rec["delivery"]["review"] >= 1
    assert "Kept in the exhibits for your review, and named in the attorney notes:" in _reply(m, ["A", "B", "D"])


def test_example_6_an_exhibit_left_with_nothing_is_not_made_and_the_reply_says_so(main):
    m, _run_, rec, _ = main
    assert "E" not in {b["letter"] for b in rec["built"]} and rec["delivery"]["none"] == ["E"]
    assert "No Exhibit E was made." in _reply(m, ["A", "B", "D"])


def test_the_reply_names_only_exhibits_filed(main):
    """A built exhibit no response produced from is not filed and not named."""
    m, *_ = main
    text = _reply(m, ["A"])
    assert "Exhibit A (" in text and "Exhibit B (" not in text and "Exhibit D (" not in text


def test_a_held_job_has_no_exhibit_block_and_the_reply_says_nothing_of_exhibits(tmp_path):
    m, run, rec = _stage(tmp_path, Doorway(fail={"look"}))
    assert rec is None and S.reply(m.data) is None
    assert delivered_exhibits.render({}, delivered_matter._s) == ""


# ---- the paid readings -----------------------------------------------------------------------


def _scanned(tmp_path: Path, kind: dict[str, str], fail=()):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.record(2), K.SCANNED, K.record(3)])]  # fmt: skip
    door = Doorway(texts={("1", 3): K.record(5)}, kinds={"1.3": kind}, fail=fail)
    return (*_stage(tmp_path, door, files), door)


def test_a_scanned_page_is_read_once_and_code_reads_its_text_like_any_page(tmp_path):
    m, run, rec, door = _scanned(tmp_path, {"sender": "provider", "addressee": "client", "kind": "record"})
    assert rec is not None and rec["hold"] is None, run.logs
    assert rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4]
    assert door.calls.count("exhibit-read-1-p3") == 1
    # A resumed job pays for nothing again.
    again = Doorway(texts={}, kinds={})
    R.Readers(m.data, again, X.sources(m.data), read_model="claude-sonnet-5-5", kind_model="", look_model="",
              firm="").read([("1", 3)])  # fmt: skip
    assert again.calls == []


def test_a_scanned_record_page_faxed_to_the_firm_is_kept(tmp_path):
    """Review 2026-12-02 finding 2: who sent or received a page never makes a
    record page the firm's paper. FALSIFIER: the old rule left page 3 out."""
    m, run, rec, _ = _scanned(tmp_path, {"sender": "provider", "addressee": "firm", "kind": "record"})
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs
    assert rec["delivery"]["left_out"] == {}


def test_a_scanned_page_the_kind_reader_calls_paperwork_is_kept_and_named_for_review(tmp_path):
    """Keep by default (2026-12-02): the reader's paperwork kinds are wider
    than the narrow text rules, which the read page's text already went
    through; only a reading's blank leaves."""
    m, run, rec, _ = _scanned(tmp_path, {"sender": "firm", "addressee": "provider", "kind": "request_letter"})
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs
    assert rec["delivery"]["left_out"] == {}
    row = next(r for r in json.loads((m.data / X.PAGE_MAP).read_text())["rows"] if r["page"] == 3)
    assert row["decision"] == "keep_named" and row["by_model"]
    assert "the firm's records request letters" in "\n".join(S.notes(m.data, K.xp.PRODUCTION))


def test_a_read_that_does_not_come_back_holds_the_exhibits(tmp_path):
    m, run, rec, _ = _scanned(tmp_path, {}, fail={"read"})
    assert rec is None
    assert S.held(m.data) == "exhibit_hold: read_failed: 1 page read(s) did not come back"
    assert not (m.data / K.xp.FILE).exists() and (m.data / S.HELD_PLAN).is_file()


def test_a_look_that_does_not_come_back_holds_the_exhibits(tmp_path):
    m, run, rec = _stage(tmp_path, Doorway(fail={"look"}))
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: look_failed:")


def test_a_kind_answer_off_the_list_is_asked_twice_then_holds(tmp_path):
    m, run, rec, door = _scanned(tmp_path, {"sender": "firm", "addressee": "provider", "kind": "memo"})
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: batch_short:")
    assert sum(c.startswith("exhibit-kind-") for c in door.calls) == 2


def test_a_joint_matter_holds_before_any_reading(tmp_path):
    door = Doorway()
    facts = {**K.FACTS, "client_names": [K.CLIENT, "Second Client"]}
    m, run, rec = _stage(tmp_path, door, facts=facts)
    assert rec is None and S.held(m.data) == "exhibit_hold: a matter with more than one client" and door.calls == []


def test_an_exhibit_losing_most_of_its_record_pages_to_another_person_holds(tmp_path):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.other_page(1), K.other_page(2), K.other_page(3)])]  # fmt: skip
    m, run, rec = _stage(tmp_path, Doorway(), files)
    assert rec is None and "Exhibit A would lose 3 of the 4 pages" in str(S.held(m.data))


# ---- the price ------------------------------------------------------------------------------


def test_the_price_counts_every_reading_the_stage_may_pay_for():
    rows = [
        {"needs_read": True, "whose": "unconfirmed", "kind": "record"},
        {"needs_read": True, "whose": "unconfirmed", "kind": "record", "unbuildable": True},
        {"whose": "unconfirmed", "kind": "record"},
        {"whose": "unconfirmed", "kind": "cover"},
        {"whose": "client", "kind": "record"},
    ]
    # Kinds and looks are each asked up to twice (review 2026-12-02): the price counts both asks.
    assert S.counts(rows, stored=0) == {"reads": 1, "kinds": 2, "looks": 4}
    assert S.counts(rows, stored=1) == {"reads": 0, "kinds": 2, "looks": 4}
    # A typed page is never sent to the kind reader: its kind is code's narrow rules (2026-12-02).
    assert S.counts([*rows, {"whose": "client", "kind": "record", "read": True}], stored=0)["kinds"] == 4


def test_a_model_with_no_rate_is_never_priced_at_zero():
    from jobs.budget import BudgetError

    class Pricing:
        def rate_for(self, model):
            raise BudgetError(f"no rate for {model}")

    with pytest.raises(BudgetError):
        R.price(Pricing(), 0.012, "a", "b", reads=1, kinds=1, looks=1)


# ---- review 2026-12-02: a page of the client's own records is never left out on a guess ---------


def _chart(tmp_path: Path, pages: list[Any], door: Doorway, usd: float = 100.0):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records", pages)]
    return _stage(tmp_path, door, files, usd=usd)


def _rows(m: K.Matter) -> dict[int, dict[str, Any]]:
    return {r["page"]: r for r in json.loads((m.data / X.PAGE_MAP).read_text())["rows"]}


def test_a_medication_record_shaped_like_an_index_goes_to_the_kind_reader_and_is_kept(tmp_path):
    """Finding 1: lines of times are not a word index. FALSIFIER: the old line
    rule called page 2 a vendor index and left it out with no reading."""
    med = K.medication_record()
    assert X.P.kind_of(med, "") == "record"
    door = Doorway(texts={("1", 2): med})  # its text layer reads as garbled, so it is read from the picture too
    m, run, rec = _chart(tmp_path, [K.record(1), med, K.record(2)], door)
    assert any(c.startswith("exhibit-kind-1.2") for c in door.calls), door.calls
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3], run.logs
    assert X.P.kind_of(K.word_index(1), "") == "vendor_index"  # a page that says it is an index still leaves


def test_typed_letters_invoices_and_settlement_statements_are_kept_and_no_kind_is_paid_for(tmp_path):
    """Keep by default (2026-12-02): a typed letter, an invoice not billed to
    the firm and a settlement statement are kept; the letter is named for
    review; an invoice billed to the firm is kept and named too (a lien
    provider bills the firm, re-read 2026-12-02). No typed page is sent to the
    kind reader. FALSIFIER: the old ``ask_kind`` paid for three kind reads and
    left pages 3 to 5 out."""
    door = Doorway()
    pages = [K.record(1), K.record(2), K.provider_letter(), K.typed_invoice(), K.settlement_statement(),
             K.vendor_invoice(), K.record(3)]  # fmt: skip
    m, run, rec = _chart(tmp_path, pages, door)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4, 5, 6, 7], run.logs
    assert rec["delivery"]["left_out"] == {} and _rows(m)[6]["decision"] == "keep_named"
    assert _rows(m)[3]["decision"] == "keep_named" and _rows(m)[3]["kind"] == "correspondence"
    assert not any(c.startswith("exhibit-kind-") for c in door.calls)


def test_one_wrong_birth_date_on_a_client_page_is_looked_at_never_made_another_persons(tmp_path):
    """Finding 4: page 1 names the client with a mistyped date of birth; pages
    2 to 4 carry only the record number. FALSIFIER: the old rule made page 1
    another person's and its record number carried the whole document out."""
    pages = [K.record(1, dob="09/09/1999")] + [K.record(n, dob=None) for n in (2, 3, 4)]
    door = Doorway()
    m, run, rec = _chart(tmp_path, pages, door)
    assert "other" not in {r["whose"] for r in _rows(m).values()}
    assert any(c.startswith("exhibit-look-1-p1") for c in door.calls)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs


def test_a_pdf_that_does_not_open_holds_before_anything_is_paid(tmp_path):
    """Finding 5b. FALSIFIER: the picture read opened it and raised, failing the job."""
    files = [*K.main_files(), K.File("9", "Broken scan.pdf", "/Medical/Clinic", "medical_records", blob=b"not a pdf")]
    door = Doorway(looks=LOOKS)
    m, run, rec = _stage(tmp_path, door, files)
    assert S.held(m.data) == ("exhibit_hold: 1 document(s) placed in an exhibit do not open as a PDF or picture: "
                              "Broken scan.pdf")  # fmt: skip
    assert rec is None and door.calls == []


def test_a_page_still_needing_a_read_after_the_readings_holds_instead_of_failing_the_job(tmp_path, monkeypatch):
    """Finding 5a: an exhibit left unbuilt for a page still needing a read was
    listed in the Index and failed the job at filing (``index_unpaired``).
    FALSIFIER: without the guard the stage builds the rest and returns a record."""
    monkeypatch.setattr(R.Readers, "read", lambda self, pages: {})
    m, run, rec, _ = _scanned(tmp_path, {})
    assert rec is None and S.held(m.data) == "exhibit_hold: 1 page(s) still need a read"
    assert S.manifest_rows(m.data, {"A"}) == []


def test_a_placed_file_that_was_not_pulled_holds_at_the_price_before_spend(tmp_path):
    """Finding 6a. FALSIFIER: the old price counted it, and the readings were paid around it."""
    m = K.make(tmp_path, K.main_files())
    m.paths["3"].unlink()
    door = Doorway()
    run = _run(m, tmp_path, door)
    assert S.price(run, {"usd": 1.0}, K.PLAN) is None
    assert S.held(m.data).startswith("exhibit_hold: 1 document(s) placed in an exhibit were not pulled: ")
    assert not (m.data / S.PRICE).exists() and door.calls == []


def test_an_empty_read_of_a_blank_scan_is_a_named_blank_not_a_hold(tmp_path):
    """Finding 6b. FALSIFIER: the old check held every exhibit after every read was paid."""
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.record(2), K.SCANNED, K.record(3)])]  # fmt: skip
    door = Doorway(texts={("1", 3): ""}, kinds={"1.3": {"sender": "none", "addressee": "none", "kind": "blank"}})
    m, run, rec = _stage(tmp_path, door, files)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 4], run.logs
    assert rec["delivery"]["left_out"] == {"blank": 1} and _rows(m)[3]["decision"] == "leave_out_named"


def test_scans_the_kind_reader_calls_cover_sheets_are_kept_and_named_never_lost(tmp_path):
    """Finding 7, under keep by default: three scans of the client's document
    the kind reader calls cover sheets stay in the exhibit, named."""
    kinds = {f"1.{n}": {"sender": "provider", "addressee": "firm", "kind": "cover"} for n in (2, 3, 4)}
    door = Doorway(texts={("1", n): K.record(n) for n in (2, 3, 4)}, kinds=kinds)
    m, run, rec = _chart(tmp_path, [K.record(1), K.SCANNED, K.SCANNED, K.SCANNED], door)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs
    assert {_rows(m)[n]["decision"] for n in (2, 3, 4)} == {"keep_named"}


def test_another_persons_pages_the_look_finds_count_toward_the_hold(tmp_path):
    """The hold's count, now that only a look leaves a client document's page
    out on a reading: three pages the look calls another person's in a
    document of four. FALSIFIER: without the look's pages counted, it builds."""
    pages = [K.record(1), K.record(2), K.unidentified_statement(), K.unidentified_statement(),
             K.unidentified_statement()]  # fmt: skip
    door = Doorway(looks={("1", n): "other" for n in (3, 4, 5)})
    m, run, rec = _chart(tmp_path, pages, door)
    assert rec is None and "Exhibit A would lose 3 of the 5 pages" in str(S.held(m.data)), run.logs


def test_a_duplex_scans_blank_backs_do_not_count_toward_the_hold(tmp_path):
    """Re-read residual A: a reading's blank is not a client page lost.
    FALSIFIER: counted, three blank backs beside one record page hold the set."""
    blank = {"sender": "none", "addressee": "none", "kind": "blank"}
    door = Doorway(texts={("1", n): "" for n in (2, 3, 4)}, kinds={f"1.{n}": blank for n in (2, 3, 4)})
    m, run, rec = _chart(tmp_path, [K.record(1), K.SCANNED, K.SCANNED, K.SCANNED], door)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1], run.logs


def test_a_providers_letter_about_care_is_a_record_to_the_kind_reader():
    """Re-read residual B: a typed narrative report addressed to the firm now
    reaches the kind reader; its prompt says a provider's letter about care is
    a record, whoever it is addressed to."""
    assert "A letter or report by a provider about the patient's care" in R.KIND_SYSTEM
    assert "is record, whoever it is addressed to" in R.KIND_SYSTEM


def test_a_firm_never_pattern_never_removes_a_record_page_by_its_heading(tmp_path):
    """Finding 7: the firm's never rows are file-name patterns, applied to whole
    files at placement. FALSIFIER: applied to headings, the kit's insurance
    pattern took this client page out as correspondence."""
    page = (f"LETTER OF MEDICAL NECESSITY - Primary Insurance: Farmers Example\nPatient: {K.CLIENT}   "
            f"DOB: {K.CLIENT_DOB}   MRN: {K.CLIENT_MRN}\nThe patient needs physical therapy twice a week.\n")  # fmt: skip
    m, run, rec = _chart(tmp_path, [K.record(1), page], Doorway())
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2], run.logs


def test_code_certain_paperwork_does_not_count_toward_the_hold(main):
    """The kit chart leaves out 5 pages by the narrow rules (cover, e-signed
    authorization, word index, blank) and keeps 6: no hold."""
    _m, _run_, rec, _ = main
    assert rec["hold"] is None


# ---- release review 2026-12-02: the stage never takes the responses down, never spends past its price ----


def test_a_job_priced_before_the_switch_turned_on_holds_and_makes_no_reading(tmp_path):
    """Finding 6, and re-read round 3: a job in flight when the switch turns on
    had no price. It pays for nothing, and it HOLDS: with the firm's rule stop
    lifted, doing nothing sent the responses out with no exhibits and no page
    to SMD. FALSIFIER: returning None leaves ``held`` empty."""
    m = K.make(tmp_path, K.main_files())
    door = Doorway(looks=LOOKS)
    assert S.stage(_run(m, tmp_path, door), K.PLAN) is None
    assert door.calls == [] and S.held(m.data) == "exhibit_hold: the exhibits were not priced at scope"


def test_any_error_in_the_stage_holds_the_exhibits_by_its_class_name(tmp_path, monkeypatch):
    """Finding 2: an error outside the readers failed the job after the paid
    stages. FALSIFIER: without the last ``except`` the OSError propagates."""

    def full_disk(*_a, **_k):
        raise OSError("No space left on device")

    monkeypatch.setattr(X, "build", full_disk)
    m, run, rec = _stage(tmp_path, Doorway(looks=LOOKS))
    assert rec is None and S.held(m.data) == "exhibit_hold: the exhibit stage stopped on OSError"


def test_the_readings_stop_at_the_exhibits_own_price_and_keep_what_was_read(tmp_path):
    """Finding 3: the readers stopped only at the job's cap, so readings could
    spend the responses' budget. Each call costs 1 USD and the exhibits were
    priced at 0.50: the stage holds before the kind reader is paid, and the
    reads already back are recorded, so a resume pays for none of them.
    FALSIFIER: without the ceiling the kinds and looks run and a record comes back."""
    n = 6
    door = Doorway(texts={("1", p): K.record(p) for p in range(2, n + 2)}, cost=1.0)
    m, run, rec = _chart(tmp_path, [K.record(1)] + [K.SCANNED] * n, door, usd=0.5)
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: over_price: "), run.logs
    assert not any(c.startswith(("exhibit-kind-", "exhibit-look-")) for c in door.calls)
    read = [c for c in door.calls if c.startswith("exhibit-read-")]
    assert read and len(read) <= R.CONCURRENCY
    kept = R._jsonl(m.data / R.READS)
    asked = {(c.removeprefix("exhibit-read-").rpartition("-p")[0], int(c.rpartition("-p")[2])) for c in read}
    assert {(r["id"], r["page"]) for r in kept} == asked


def test_page_pictures_are_made_a_bounded_number_at_a_time(tmp_path, monkeypatch):
    """Finding 1: every page picture was made before the first call, so a large
    matter passed the lane's memory. FALSIFIER: rendering everything first
    holds all 40 pictures at once."""
    n = 40
    live = {"now": 0, "most": 0}
    real = vision.render_page

    def counted(*a, **k):
        live["now"] += 1
        live["most"] = max(live["most"], live["now"])
        return real(*a, **k)

    class Door(Doorway):
        def call(self, stage, **kw):
            live["now"] -= 1
            return super().call(stage, **kw)

    monkeypatch.setattr(vision, "render_page", counted)
    m = K.make(tmp_path, [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records", [K.SCANNED] * n)])
    door = Door(texts={("1", p): K.record(p) for p in range(1, n + 1)})
    readers = R.Readers(m.data, door, X.sources(m.data), read_model="claude-sonnet-5-5", kind_model="",
                        look_model="", firm="")  # fmt: skip
    assert len(readers.read([("1", p) for p in range(1, n + 1)])) == n
    assert 0 < live["most"] <= R.CHUNK < n


def test_an_index_listing_a_letter_not_built_is_index_unpaired(main):
    """Re-read round 3: the responses are rendered with that Index by now, so
    a hold would file responses whose Index claims an exhibit that is not
    there. It stays a failure SMD sees."""
    from jobs.drafting.outcome import DraftingFailed

    m, *_ = main
    with pytest.raises(DraftingFailed, match="index_unpaired: the index lists \\['A', 'Z'\\]"):
        S.manifest_rows(m.data, {"A", "Z"})


def test_a_restarted_stage_never_spends_the_exhibits_price_twice(tmp_path):
    """Release re-read: the stage's start spend is recorded once, at its first
    run. Each call costs 1 USD, the exhibits are priced at 2.5: the first run
    pays for three picture reads (inside the price when each began) and is
    stopped before the kind call (a release pause or a crash). The restart
    reuses the saved reads and measures from the SAME start, so it is already
    over the price and holds before paying again. FALSIFIER: a fresh start on
    the restart pays for the kind call, and the stage builds."""
    n = 3
    door = Doorway(texts={("1", p): K.record(p) for p in range(2, n + 2)}, cost=1.0)
    m = K.make(tmp_path, [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                                 [K.record(1)] + [K.SCANNED] * n)])  # fmt: skip
    X._atomic(m.data / S.PRICE, {"usd": 2.5})
    run = _run(m, tmp_path, door)

    class Paused(BaseException):
        pass

    real_kinds = R.Readers.kinds

    def pause(self, pages):
        raise Paused

    R.Readers.kinds = pause  # type: ignore[method-assign]
    try:
        with pytest.raises(Paused):
            S.stage(run, K.PLAN)
    finally:
        R.Readers.kinds = real_kinds  # type: ignore[method-assign]
    assert X._read(m.data / S.PRICE)["start_usd"] == 3.0 and door.spent == n
    assert S.stage(run, K.PLAN) is None
    assert str(S.held(m.data)).startswith("exhibit_hold: over_price: "), run.logs
    assert door.spent == n


def test_the_shared_page_reader_reads_a_picture_named_pdf_as_it_did(tmp_path):
    """Re-read round 3: ``pdf.PageImages`` sits under every lane's page read
    (demand, chronology, drafting). On a picture saved as ``.pdf`` it must
    neither raise nor end the process: it asks the per-page questions, as
    before the class. Run in a child process, so a segmentation fault fails
    this test instead of ending the suite."""
    import subprocess
    import sys

    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "a photo")
    path = tmp_path / "records.pdf"
    path.write_bytes(doc[0].get_pixmap(dpi=40).tobytes("png"))
    code = (
        "import sys\n"
        "from jobs.matter import pdf\n"
        "from jobs.matter.readable import vision_pages\n"
        "pages = pdf.record_layers(sys.argv[1])\n"
        "print(len(pages), vision_pages(sys.argv[1], [(p['page'], p['text']) for p in pages]))\n"
    )
    out = subprocess.run(  # noqa: S603 - the test's own fixed code and a tmp path, run in a child to survive a crash
        [sys.executable, "-c", code, str(path)], capture_output=True, text=True,
        cwd=Path(__file__).resolve().parents[1], timeout=120,
    )  # fmt: skip
    assert out.returncode == 0, (out.returncode, out.stderr[-400:])
    assert out.stdout.split()[0] == "1"


def test_a_picture_saved_with_a_pdf_name_holds_by_name_and_never_ends_the_process(tmp_path):
    """Rehearsal 2026-12-02: a non-PDF file named .pdf ended the process with a
    segmentation fault (``pdf.PageImages`` asked it a PDF question). FALSIFIER:
    without ``pdf.refuse_not_pdf`` this test process dies."""
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "a photo")
    png = doc[0].get_pixmap(dpi=40).tobytes("png")
    files = [*K.main_files(), K.File("9", "Photo of the scene.pdf", "/Medical/Clinic", "medical_records", blob=png)]
    door = Doorway(looks=LOOKS)
    m, run, rec = _stage(tmp_path, door, files)
    assert rec is None and str(S.held(m.data)).endswith("do not open as a PDF or picture: Photo of the scene.pdf")
    assert door.calls == []


def test_the_notes_print_each_left_out_kind_in_the_replys_words(main):
    """Wording: the notes printed raw labels ("firm paper", "other"); they now
    use the reply's words, and the two maps cannot drift apart."""
    m, *_ = main
    assert {k: v for k, v in S.LEFT_WORDS.items() if k != "other"} == delivered_exhibits.LEFT_WORDS
    text = "\n".join(S.notes(m.data, K.xp.PRODUCTION))
    assert "fax and vendor cover sheets" in text and "1 cover" not in text


def test_the_reply_counts_only_the_exhibits_filed(main):
    """Reply counts: pages left out of, and kept for review in, an exhibit no
    response produced from were counted. FALSIFIER: the old reply kept the
    totals over every built exhibit, so B's review page showed with only A filed."""
    m, _run_, rec, _ = main
    by = rec["delivery"]["by_letter"]
    assert by["B"]["review"] >= 1
    rec2 = S.built_record(m.data)
    X._atomic(m.data / X.BUILT, {**rec2, "filed": ["A"]})
    d = S.reply(m.data)
    assert d["review"] == by["A"]["review"] and d["left_out"] == by["A"]["left_out"]


def test_a_firm_page_rule_that_matches_every_page_of_a_client_document_holds(tmp_path):
    """Re-read 2026-12-02: a firm rule meant for a vendor's order sheet, written
    on a word the vendor prints on every page it delivers, left every page of
    the client's chart out as a cover sheet, exempt from the hold. Pages a
    firm rule leaves out count toward the hold. FALSIFIER: with firm-rule
    pages counted as certain the stage builds an empty Exhibit A."""
    door = Doorway(looks=LOOKS)
    stamp = "Copies produced by Example Copy Service"
    pages = [f"{stamp}\n{K.record(n)}" for n in range(1, 5)]
    m = K.make(tmp_path, [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records", pages)])
    X._atomic(m.data / S.PRICE, {"usd": 100.0})
    run = _run(m, tmp_path, door)
    run.firm.data["response_scope"]["exhibits"]["pages"] = [{"class": "cover", "lines": 200, "phrase": stamp}]
    assert S.stage(run, K.PLAN) is None
    assert str(S.held(m.data)).startswith("exhibit_hold: Exhibit A would lose 4 of the 4 pages"), S.held(m.data)
    held_rows = json.loads((m.data / S.HELD_MAP).read_text())["rows"]
    assert {(r["kind"], r.get("by_firm_rule")) for r in held_rows} == {("cover", True)}
