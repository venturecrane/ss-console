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


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    monkeypatch.setattr(S, "proven", lambda run_dir=None: True)


class Doorway:
    """Answers by prompt: a picture read's text by page, a whose-page look by
    page. ``fail`` names what does not come back."""

    def __init__(self, texts=None, looks=None, fail=(), cost=0.0):
        self.texts, self.looks, self.fail = texts or {}, looks or {}, set(fail)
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
        assert system == whose_page.system(), system[:80]
        if "look" in self.fail:
            raise RuntimeError("the look did not come back")
        fid, _, rest = custom_id.removeprefix("exhibit-look-").rpartition("-p")
        subject = self.looks.get((fid, int(rest.split("-")[0])), "client")
        if subject == "off_list":
            return SimpleNamespace(text="a sentence, not the answer asked for", stop_reason="end_turn")
        return SimpleNamespace(text=json.dumps({"subject": subject, "basis": "name"}), stop_reason="end_turn")


class Pricing:
    """The rate card's row for every model: Opus 5.5's ($4 / $20 a million)."""

    def rate_for(self, _model):
        return SimpleNamespace(input_per_million_cents=400, output_per_million_cents=2000)


class Limits:
    """The job's limits: ``cap`` in USD, checked as ``limits.Limits`` checks it."""

    usd_per_scanned_page = 0.012

    def __init__(self, cap: float = 1000.0) -> None:
        self.cap, self.checked = cap, []

    def check_before_paid(self, *, projected_usd, spent_usd, stage, batch=False):
        from jobs.limits import LimitHold

        self.checked.append((round(projected_usd, 2), stage))
        if spent_usd + projected_usd > self.cap:
            raise LimitHold("per_job_cap_usd", f"over the cap before {stage}")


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
        budget=SimpleNamespace(refresh=lambda: 3.0 + doorway.spent), pricing=Pricing(), limits=Limits(),
    )  # fmt: skip


def _stage(tmp_path: Path, doorway: Doorway, files: list[K.File] | None = None, facts=None, usd=100.0):
    """The stage on a priced job (``usd``: the exhibits' price, as ``price`` wrote it)."""
    m = K.make(tmp_path, files if files is not None else K.main_files())
    X._atomic(m.data / S.PRICE, {"usd": usd})
    run = _run(m, tmp_path, doorway, facts)
    return m, run, S.stage(run, K.PLAN)


def _broker() -> Any:
    """The reply's renderer, imported where it is used: ``workspace_broker`` sits
    beside this package (operator/), on the path when pytest runs from there,
    and a test file importing this one's helpers runs from runners/jobs too."""
    from workspace_broker import delivered_exhibits, delivered_matter

    return delivered_exhibits, delivered_matter


def _reply(m: K.Matter, filed: list[str]) -> str:
    rec = S.built_record(m.data)
    X._atomic(m.data / X.BUILT, {**rec, "filed": filed})
    de, dm = _broker()
    return de.render({"exhibits": S.reply(m.data)}, dm._s)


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


def test_example_6_an_exhibit_left_with_nothing_is_not_made_and_the_reply_adds_no_sentence(main):
    m, _run_, rec, _ = main
    assert "E" not in {b["letter"] for b in rec["built"]} and rec["delivery"]["none"] == ["E"]
    assert "Exhibit E" not in _reply(m, ["A", "B", "D"])  # no new sentence to the firm (review r32)


def test_the_reply_names_only_exhibits_filed(main):
    """A built exhibit no response produced from is not filed and not named."""
    m, *_ = main
    text = _reply(m, ["A"])
    assert "Exhibit A (" in text and "Exhibit B (" not in text and "Exhibit D (" not in text


def test_a_held_job_has_no_exhibit_block_and_the_reply_says_nothing_of_exhibits(tmp_path):
    m, run, rec = _stage(tmp_path, Doorway(fail={"look"}))
    assert rec is None and S.reply(m.data) is None
    de, dm = _broker()
    assert de.render({}, dm._s) == ""
    # Review r32 (2026-12-02): nor do the attorney notes; a hold is SMD's, in no new words to the firm.
    # FALSIFIER: the notes carried "The exhibits: not attached to this delivery, ...".
    assert S.notes(m.data, K.xp.PRODUCTION) == []
    from jobs.drafting import endings

    assert endings.ending("exhibit_hold").message == "none" and "exhibit_hold" not in endings.FIRM_MESSAGES


# ---- the paid readings -----------------------------------------------------------------------


def _scanned(tmp_path: Path, text: str | None = None, fail=(), looks=None):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.record(2), K.SCANNED, K.record(3)])]  # fmt: skip
    door = Doorway(texts={("1", 3): K.record(5) if text is None else text}, fail=fail, looks=looks)
    return (*_stage(tmp_path, door, files), door)


def test_a_scanned_page_is_read_once_and_code_reads_its_text_like_any_page(tmp_path):
    """One paid reading for a scan whose text confirms the client: its read,
    no kind reading and no look (rehearsal 2, 2026-12-02: a read, a kind and a
    look, each asked twice, were priced for every scan)."""
    m, run, rec, door = _scanned(tmp_path)
    assert rec is not None and rec["hold"] is None, run.logs
    assert rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4]
    assert door.calls == ["exhibit-read-1-p3"]
    # A resumed job pays for nothing again.
    again = Doorway(texts={})
    R.Readers(m.data, again, X.sources(m.data), read_model="claude-sonnet-5-5", look_model="").read([("1", 3)])
    assert again.calls == []


def test_a_scanned_record_page_faxed_to_the_firm_is_kept(tmp_path):
    """Review 2026-12-02 finding 2: who sent or received a page never makes a
    record page the firm's paper and leaves it out."""
    faxed = f"FROM: VALLEY ORTHO HIM  TO: {K.FIRM_NAME}\n" + K.record(5)
    m, run, rec, _ = _scanned(tmp_path, faxed)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs
    assert rec["delivery"]["left_out"] == {}


def test_a_scanned_request_letter_is_kept_and_named_for_review_by_its_read_text(tmp_path):
    """A read page goes through the same narrow text rules as a typed page: the
    firm's request letter, read from a scan, is kept and named."""
    m, run, rec, _ = _scanned(tmp_path, K.request_letter())
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs
    assert rec["delivery"]["left_out"] == {}
    row = next(r for r in json.loads((m.data / X.PAGE_MAP).read_text())["rows"] if r["page"] == 3)
    assert row["decision"] == "keep_named" and row["kind"] in X.REVIEW, row


def test_a_read_that_does_not_come_back_holds_the_exhibits(tmp_path):
    m, run, rec, _ = _scanned(tmp_path, fail={"read"})
    assert rec is None
    assert S.held(m.data) == "exhibit_hold: read_failed: 1 page read(s) did not come back"
    assert not (m.data / K.xp.FILE).exists() and (m.data / S.HELD_PLAN).is_file()


def test_a_look_that_does_not_come_back_holds_the_exhibits(tmp_path):
    m, run, rec = _stage(tmp_path, Doorway(fail={"look"}))
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: look_failed:")


def test_a_look_answer_off_the_list_is_asked_once_as_priced_then_kept_and_named(tmp_path):
    """Review round 8: a look is priced as one ask, so it is asked once; an
    answer off the list keeps the page and names it, never left out.
    FALSIFIER: two asks spend past the price."""
    m, run, rec, door = _scanned(tmp_path, K.unidentified_statement(), looks={("1", 3): "off_list"})
    assert rec is not None and rec["hold"] is None, run.logs
    assert sum(c.startswith("exhibit-look-1-p3") for c in door.calls) == 1
    assert _rows(m)[3]["decision"] == "keep_named"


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


def test_the_price_counts_one_ask_of_each_reading_the_code_read_shows():
    """Rehearsal 2 (2026-12-02): a read, a kind and a look for every scan, each
    counted twice, priced 14 to 46 USD a matter. Now: a read for each page with
    no text, a look for each page with text code cannot tie to anyone, once."""
    rows = [
        {"needs_read": True, "whose": "unconfirmed", "kind": "record"},
        {"needs_read": True, "whose": "unconfirmed", "kind": "record", "unbuildable": True},
        {"whose": "unconfirmed", "kind": "record"},
        {"whose": "unconfirmed", "kind": "cover"},
        {"whose": "client", "kind": "record"},
        {"whose": "unconfirmed", "kind": "record", "read": True},
    ]
    assert S.counts(rows) == {"reads": 1, "looks": 2}
    got = R.price(Pricing(), 0.012, "m", reads=1000, looks=100)
    assert got["parts"] == {"reads": 12.0, "looks": 1.32} and got["usd"] == 13.32


def test_reads_this_matter_already_has_are_not_priced_and_their_text_decides_the_looks(tmp_path):
    """A page this job (or a chronology, through the page store) already read is
    read by code at the price: no read is priced for it, and no look when its
    text confirms the client."""
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.SCANNED, K.SCANNED, K.record(3)])]  # fmt: skip
    m = K.make(tmp_path, files)
    R._append(m.data / R.READS, {"id": "1", "page": 2, "text": K.record(4)})
    run = _run(m, tmp_path, Doorway())
    (m.data / "response-estimate.json").write_text(json.dumps({"usd": 1.0, "parts": {}}))
    priced = S.price(run, {"usd": 1.0}, K.PLAN)
    assert priced is not None and priced["pages"] == {"reads": 1, "looks": 0}, run.logs


def test_a_model_with_no_rate_is_never_priced_at_zero():
    from jobs.budget import BudgetError

    class NoRate:
        def rate_for(self, model):
            raise BudgetError(f"no rate for {model}")

    with pytest.raises(BudgetError):
        R.price(NoRate(), 0.012, "a", reads=1, looks=1)


# ---- review 2026-12-02: a page of the client's own records is never left out on a guess ---------


def _chart(tmp_path: Path, pages: list[Any], door: Doorway, usd: float = 100.0):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records", pages)]
    return _stage(tmp_path, door, files, usd=usd)


def _rows(m: K.Matter) -> dict[int, dict[str, Any]]:
    return {r["page"]: r for r in json.loads((m.data / X.PAGE_MAP).read_text())["rows"]}


def test_a_medication_record_shaped_like_an_index_is_read_and_kept(tmp_path):
    """Finding 1: lines of times are not a word index. FALSIFIER: the old line
    rule called page 2 a vendor index and left it out with no reading."""
    med = K.medication_record()
    assert X.P.kind_of(med, "") == "record"
    door = Doorway(texts={("1", 2): med})  # its text layer reads as garbled, so it is read from the picture too
    m, run, rec = _chart(tmp_path, [K.record(1), med, K.record(2)], door)
    assert "exhibit-read-1-p2" in door.calls, door.calls
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3], run.logs
    assert X.P.kind_of(K.word_index(1), "") == "vendor_index"  # a page that says it is an index still leaves


def test_typed_letters_invoices_and_settlement_statements_are_kept_and_no_kind_is_paid_for(tmp_path):
    """Keep by default (2026-12-02): a typed letter, an invoice not billed to
    the firm and a settlement statement are kept; the letter is named for
    review; an invoice billed to the firm is kept and named too (a lien
    provider bills the firm, re-read 2026-12-02). No typed page is read.
    FALSIFIER: the old ``ask_kind`` paid for three kind reads and left pages
    3 to 5 out."""
    door = Doorway()
    pages = [K.record(1), K.record(2), K.provider_letter(), K.typed_invoice(), K.settlement_statement(),
             K.vendor_invoice(), K.record(3)]  # fmt: skip
    m, run, rec = _chart(tmp_path, pages, door)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4, 5, 6, 7], run.logs
    assert rec["delivery"]["left_out"] == {} and _rows(m)[6]["decision"] == "keep_named"
    assert _rows(m)[3]["decision"] == "keep_named" and _rows(m)[3]["kind"] == "correspondence"
    assert not any(c.startswith("exhibit-read-") for c in door.calls)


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
    assert S.held(m.data) == ("exhibit_hold: 1 document(s) placed in an exhibit do not open as a PDF or picture "
                              "and their page count cannot be read: Broken scan.pdf")  # fmt: skip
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


def test_a_locked_file_holds_at_the_price_before_spend_naming_its_pages(tmp_path):
    """Rehearsal 6 (2026-12-02): a placed file that does not open holds the
    job at the price, before any read, look or price is written, with a row
    per page for the person who reads it. FALSIFIER: without the price's
    ``cannot_read`` check the locked file's pages are priced as reads."""
    import pymupdf

    doc = pymupdf.open()
    for n in range(4):
        doc.new_page().insert_text((50, 50), f"VALLEY CLINIC page {n + 1}")
    locked = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o-invented", user_pw="u-invented")
    doc.close()
    files = [*K.main_files(), K.File("9", "Clinic export.pdf", "/Medical/Clinic", "medical_records", blob=locked)]
    m = K.make(tmp_path, files)
    door = Doorway(looks=LOOKS)
    run = _run(m, tmp_path, door)
    assert S.price(run, {"usd": 1.0}, K.PLAN) is None
    assert S.held(m.data) == ("exhibit_hold: 1 document(s) placed in an exhibit do not open as a PDF or picture "
                              "(4 page(s) for a person to read): Clinic export.pdf")  # fmt: skip
    assert not (m.data / S.PRICE).exists() and door.calls == []


def test_an_empty_read_of_a_marked_picture_is_kept_and_looked_at_not_a_hold(tmp_path):
    """Finding 6b: a picture whose read comes back empty (a photo, a faint
    form) is kept and looked at, never a hold and never called blank on a
    read. FALSIFIER: the old check held every exhibit after every read was paid."""
    m, run, rec, door = _scanned(tmp_path, "", looks={("1", 3): "none"})
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4], run.logs
    assert _rows(m)[3]["decision"] == "keep_named" and "exhibit-look-1-p3-1" in door.calls


def test_another_persons_pages_the_look_finds_count_toward_the_hold(tmp_path):
    """The hold's count, now that only a look leaves a client document's page
    out on a reading: three pages the look calls another person's in a
    document of four. FALSIFIER: without the look's pages counted, it builds."""
    pages = [K.record(1), K.record(2), K.unidentified_statement(), K.unidentified_statement(),
             K.unidentified_statement()]  # fmt: skip
    door = Doorway(looks={("1", n): "other" for n in (3, 4, 5)})
    m, run, rec = _chart(tmp_path, pages, door)
    assert rec is None and "Exhibit A would lose 3 of the 5 pages" in str(S.held(m.data)), run.logs


def test_a_blank_scan_is_found_from_its_ink_at_no_cost_and_left_out_named(tmp_path):
    """Rehearsal 2 (2026-12-02): a blank back is found from the picture's ink by
    code, with no read and no look, and left out named. Rehearsal 7: the ink
    line is measured, so it does not count toward the hold. FALSIFIER: without
    the ink check the page is read."""
    door = Doorway()
    m, run, rec = _chart(tmp_path, [K.record(1), K.record(2), K.record(3), K.BLANK_SCAN], door)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3], run.logs
    assert door.calls == [] and rec["delivery"]["left_out"] == {"blank": 1}
    row = _rows(m)[4]
    assert (row["decision"], row["by_ink"], X.certain(row)) == ("leave_out_named", True, True)


def test_untrusted_ink_blanks_count_toward_the_hold(tmp_path, monkeypatch):
    """The switch's other side: three ink-blank backs beside one record page
    are three of four pages lost, and the set holds for SMD."""
    monkeypatch.setattr(X, "INK_BLANK_TRUSTED", False)
    m, run, rec = _chart(tmp_path, [K.record(1), K.BLANK_SCAN, K.BLANK_SCAN, K.BLANK_SCAN], Doorway())
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold"), run.logs


def test_ink_blanks_do_not_count_toward_the_hold(tmp_path):
    """Rehearsal 7 (2026-12-02): of 21 ink-blank pages the hand left out 20, so
    the ink line is trusted: the same three backs are left out named and the
    page is built. FALSIFIER: with ``INK_BLANK_TRUSTED`` False this holds."""
    assert X.INK_BLANK_TRUSTED is True
    m, run, rec = _chart(tmp_path, [K.record(1), K.BLANK_SCAN, K.BLANK_SCAN, K.BLANK_SCAN], Doorway())
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1], run.logs
    assert rec["delivery"]["left_out"] == {"blank": 3}
    assert {(_rows(m)[n]["decision"], X.certain(_rows(m)[n])) for n in (2, 3, 4)} == {("leave_out_named", True)}


def test_a_scan_with_one_thin_grey_pen_line_is_not_blank_and_is_read(tmp_path):
    """Review round 8: at 50 dpi a pen stroke averaged lighter than the dark
    line and a handwritten page counted as empty. FALSIFIER: at 50 dpi and
    128 this page is blank, left out, and never read."""
    door = Doorway(texts={("1", 2): K.record(2)})
    m, run, rec = _chart(tmp_path, [K.record(1), K.PEN_SCAN, K.record(3)], door)
    assert "exhibit-read-1-p2" in door.calls and not _rows(m)[2].get("by_ink"), run.logs
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3]


@pytest.mark.parametrize(
    "page",
    [
        # Another person sharing the client's surname, labelled as the patient, no date of birth.
        "PROGRESS NOTE\nPatient: Jordan Testerman\nSeen for a sore throat. Rest and fluids.\n",
        # The client's first name with another surname, labelled as the patient.
        "PROGRESS NOTE\nPatient: Avery Mullins\nSeen for a sore throat. Rest and fluids.\n",
        # Another person's page whose only mention of the client is as guarantor.
        f"MULLINS, ROWAN\nGuarantor: {K.CLIENT}\nSeen for a sore throat. Rest and fluids.\n",
        # Round 9: a hyphenated surname that continues the client's, either order.
        K.client_note(2, "Patient: Avery Testerman-Mullins"),
        K.client_note(2, "Mullins-Testerman, Avery"),
        # Round 9: the client's whole name, but not as the page's subject.
        K.other_note("MULLINS, ROWAN", f"cc: {K.CLIENT}"),
        K.other_note("MULLINS, ROWAN", f"Referred by: {K.CLIENT}"),
        K.other_note("TESTERMAN, JORDAN", f"Responsible party: {K.CLIENT}"),
        K.other_note("TESTERMAN, JORDAN", f"Accompanied by {K.CLIENT}"),
        K.other_note("TESTERMAN, JORDAN", f"Guardian: {K.CLIENT}"),
    ],
    ids=["other-first-client-surname", "client-first-other-surname", "client-as-guarantor",
         "hyphenated-after", "hyphenated-before", "cc", "referred-by", "responsible-party",
         "accompanied-by", "guardian"],
)  # fmt: skip
def test_a_page_naming_the_client_only_in_part_or_as_a_payer_is_looked_at_not_kept_by_neighbours(tmp_path, page):
    """Review rounds 8 and 9: the neighbour rule took any one of the client's
    names, then the full name anywhere, so each of these, between two of the
    client's pages, was kept unlooked. The client must be the page's own
    subject. FALSIFIER: the round-8 rule asks no look for each round-9 input."""
    door = Doorway(looks={("1", 2): "other"})
    m, run, rec = _chart(tmp_path, [K.record(1), page, K.record(3)], door)
    assert "exhibit-look-1-p2-1" in door.calls, (door.calls, _rows(m)[2])
    assert not _rows(m)[2].get("by_neighbours")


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
    priced at 0.50: the stage holds before the reads are all paid, and the
    reads already back are recorded, so a resume pays for none of them.
    FALSIFIER: without the ceiling every read runs and a record comes back."""
    n = 6
    door = Doorway(texts={("1", p): K.record(p) for p in range(2, n + 2)}, cost=1.0)
    m, run, rec = _chart(tmp_path, [K.record(1)] + [K.SCANNED] * n, door, usd=0.5)
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: over_price: "), run.logs
    assert not any(c.startswith("exhibit-look-") for c in door.calls)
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
    readers = R.Readers(m.data, door, X.sources(m.data), read_model="claude-sonnet-5-5", look_model="")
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
    stopped before the looks (a release pause or a crash). The restart reuses
    the saved reads and measures from the SAME start, so it is already over the
    price and holds before paying again. FALSIFIER: a fresh start on the
    restart pays for the looks, and the stage builds."""
    n = 3
    door = Doorway(texts={("1", p): K.unidentified_statement() for p in range(2, n + 2)}, cost=1.0)
    m = K.make(tmp_path, [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                                 [K.record(1)] + [K.SCANNED] * n)])  # fmt: skip
    X._atomic(m.data / S.PRICE, {"usd": 2.5})
    run = _run(m, tmp_path, door)

    class Paused(BaseException):
        pass

    real_looks = R.Readers.looks

    def pause(self, *_a):
        raise Paused

    R.Readers.looks = pause  # type: ignore[method-assign]
    try:
        with pytest.raises(Paused):
            S.stage(run, K.PLAN)
    finally:
        R.Readers.looks = real_looks  # type: ignore[method-assign]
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
    assert rec is None and str(S.held(m.data)).endswith(
        "do not open as a PDF or picture (1 page(s) for a person to read): Photo of the scene.pdf"
    )
    assert door.calls == []


def test_the_notes_print_each_left_out_kind_in_the_replys_words(main):
    """Wording: the notes printed raw labels ("firm paper", "other"); they now
    use the reply's words, and the two maps cannot drift apart."""
    m, *_ = main
    assert {k: v for k, v in S.LEFT_WORDS.items() if k != "other"} == _broker()[0].LEFT_WORDS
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


# ---- rehearsal 2 (2026-12-02): the looks a read adds are priced before any look ----------------


def _unnamed_scans(tmp_path: Path, cap: float, usd: float):
    """Three scans whose read text ties to no one: each needs a look after its read."""
    door = Doorway(texts={("1", p): K.unidentified_statement() for p in (2, 3, 4)}, looks={})
    m = K.make(tmp_path, [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                                 [K.record(1), K.SCANNED, K.SCANNED, K.SCANNED])])  # fmt: skip
    X._atomic(m.data / S.PRICE, {"usd": usd, "parts": {"reads": usd, "looks": 0.0}, "pages": {"reads": 3, "looks": 0}})
    # The job is estimated at 5 USD plus the exhibits; 3 USD is spent before the stage (``_run``).
    (m.data / "response-estimate.json").write_text(json.dumps({"usd": 5.0 + usd, "parts": {"exhibits": usd}}))
    run = _run(m, tmp_path, door)
    run.limits = Limits(cap=cap)
    return m, run, door


def test_looks_a_read_adds_past_the_price_are_held_against_the_cap_before_any_look(tmp_path):
    """Three reads priced at 0.04 USD, then three looks the read text needs
    (0.04 USD more): the job's cap would be passed, so the exhibits hold and no
    look is paid. FALSIFIER: without ``reprice`` the looks are paid past the
    price (or stop mid-way at the ceiling)."""
    m, run, door = _unnamed_scans(tmp_path, cap=5.05, usd=0.04)
    assert S.stage(run, K.PLAN) is None
    assert str(S.held(m.data)).startswith("exhibit_hold: over the cap before the looks"), run.logs
    assert sum(c.startswith("exhibit-read-") for c in door.calls) == 3
    assert not any(c.startswith("exhibit-look-") for c in door.calls)


def test_looks_a_read_adds_inside_the_cap_raise_the_price_and_the_estimate_then_run(tmp_path):
    m, run, door = _unnamed_scans(tmp_path, cap=1000.0, usd=0.04)
    rec = S.stage(run, K.PLAN)
    assert rec is not None and rec["hold"] is None, run.logs
    priced = X._read(m.data / S.PRICE)
    assert priced["usd"] == 0.08 and priced["looks_after_reads"] == 3
    est = json.loads((m.data / "response-estimate.json").read_text())
    assert est["usd"] == 5.08 and est["parts"]["exhibits"] == 0.08
    assert sum(c.startswith("exhibit-look-") for c in door.calls) == 3
    # A restart raises nothing twice.
    S.reprice(run, m.data, 3)
    assert X._read(m.data / S.PRICE)["usd"] == 0.08


@pytest.mark.parametrize("head", [f"Patient: {K.CLIENT}", "TESTERMAN, AVERY Q."], ids=["patient-label", "header"])
def test_a_typed_note_naming_the_client_between_the_clients_pages_is_kept_with_no_look(tmp_path, head):
    """Rehearsal 2 (2026-12-02): up to 436 looks a matter went to typed pages
    that name the client without a date of birth. A page whose subject is the
    client, by a Patient label or as its header (middle initial and all),
    still qualifies. FALSIFIER: without the neighbour rule page 2 is looked at."""
    door = Doorway()
    m, run, rec = _chart(tmp_path, [K.record(1), K.client_note(2, head), K.record(3)], door)
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 3], run.logs
    assert door.calls == [] and _rows(m)[2]["whose"] == "client" and _rows(m)[2]["decision"] == "keep"
