"""A record asking for one whole document gets the file whose NAME is that
document, whole, never pages of another file the page finder matched by its
text (2026-11-24, A&P: two jobs on one request each sent pages 2-5 of one
file, SMD rejected both, and the next job sent a different file, 17 pages,
whole, which SMD approved). A record asking for a part (a date, a page range)
is still cut. Every name and text here is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from jobs import proof_mode
from jobs.records import rank, search
from jobs.records.run import RecordsRun
from records_testkit import FakeFinderModel, FakeParseClient, FakeSmokeball, job_dir, pdf, setup_env


def _rec(asked: str, *, provider: str = "", dates: list[str] | None = None, pages: str = "") -> dict[str, Any]:
    return {
        "asked": asked,
        "hints": {"dates": dates or [], "provider": provider, "pages": pages},
        "for_another_person": False,
    }


def _first_section(what: str, secs: str) -> list[dict[str, Any]]:
    """A match that finds the record in ANY file it is asked of, on the file's
    first section: the page-level text hit that sent the wrong file."""
    sid = next(line.split(" | ")[0] for line in secs.splitlines() if " | " in line)
    return [{"asked": what, "found": True, "sections": [sid], "reason": sid}]


@pytest.fixture(autouse=True)
def _no_proof(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(proof_mode.PROOF_ENV, raising=False)


def _free(tmp_path: Path, data: bytes) -> None:
    """``data``'s every page already in the shared index (an earlier job read it)."""
    from smokeball_connector import page_finder as pf

    pre = tmp_path / "pre.pdf"
    pre.write_bytes(data)
    work = tmp_path / "pre-work"
    work.mkdir(exist_ok=True)
    pf.build_index(pre, work, window=None)


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sb: FakeSmokeball, rec: dict[str, Any], free: bytes | None = None
) -> tuple[RecordsRun, dict[str, Any], FakeFinderModel]:
    model = FakeFinderModel(match_fn=_first_section)
    env = setup_env(tmp_path, monkeypatch, model)
    if free is not None:
        _free(tmp_path, free)
        model.bodies.clear()
    r = RecordsRun(
        job_dir(tmp_path, request_text=f"Please send me {rec['asked']}."),
        inputs_dir=str(env["inputs"]),
        pricing=str(env["pricing"]),
        state_dir=env["state"],
        client=sb,
        model_client=FakeParseClient({"items": [rec]}),
        log=lambda _m: None,
    )
    return r, json.loads(r.run().to_json()), model


def test_the_one_file_named_as_the_document_goes_whole_over_a_free_files_text_hit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the free file (every page indexed, one word of the record in
    its name) was tried before the priced file whose name carries every word
    of the record, the match found the record on its first pages, and those
    pages of the wrong file were cut and sent (the 2026-11-24 shape)."""
    declaration, exhibits = pdf(17), pdf(10)
    sb = FakeSmokeball()
    wanted = sb.add(1, "Roe, Dana - Declaration signed.pdf", declaration)
    sb.add(2, "Roe hearing exhibits.pdf", exhibits)
    r, v, model = _run(tmp_path, monkeypatch, sb, _rec("the declaration of Dana Roe"), free=exhibits)
    assert v["verdict"] == "delivered", v
    (cut,) = v["cuts"]
    assert (cut["file_id"], cut["pages"], cut["page_count"]) == (wanted, "", 17)
    assert cut["sha256"] == hashlib.sha256(declaration).hexdigest()  # exactly as the matter holds it
    assert model.match_calls() == 1  # found in the named file: the free file is never asked


def test_a_file_named_as_the_document_that_does_not_hold_it_is_passed_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name can carry the record's words and more ("... index", "Subpoena
    for ..."): the page finder still confirms the document is in the file, and
    where it is not, the next file is tried and a part found there is cut."""
    sb = FakeSmokeball()
    index = sb.add(1, "Declaration of Dana Roe - index.pdf", pdf(4))
    chart = sb.add(2, "Roe chart.pdf", pdf(10))

    def only_in_the_chart(what: str, secs: str) -> list[dict[str, Any]]:
        if "DISCHARGE" in secs.upper():  # the chart's pages 5-10 (records_testkit.TRUTH)
            sid = next(ln.split(" | ")[0] for ln in secs.splitlines() if "discharge" in ln.casefold())
            return [{"asked": what, "found": True, "sections": [sid], "reason": sid}]
        return [{"asked": what, "found": False, "sections": [], "reason": "not here", "closest": []}]

    model = FakeFinderModel(match_fn=only_in_the_chart)
    env = setup_env(tmp_path, monkeypatch, model)
    rec = _rec("the declaration of Dana Roe")
    r = RecordsRun(
        job_dir(tmp_path, request_text="Please send me the declaration of Dana Roe."),
        inputs_dir=str(env["inputs"]),
        pricing=str(env["pricing"]),
        state_dir=env["state"],
        client=sb,
        model_client=FakeParseClient({"items": [rec]}),
        log=lambda _m: None,
    )
    v = json.loads(r.run().to_json())
    assert json.loads((r.data / search.ORDER).read_text())["1"] == [index, chart]
    assert v["verdict"] == "delivered", v
    assert [(c["file_id"], c["pages"]) for c in v["cuts"]] == [(chart, "5-10")]


VALLEY = "Valley Imaging"
BIG = "Valley Imaging MRI records 2024-2026.pdf"
LTR = "MRI report request letter to Valley Imaging.pdf"
RPT = "Valley Imaging MRI report 2025-03-04.pdf"
NOTES = "Attorney notes re MRI report - privileged.pdf"
SMD = "SMD internal notes MRI.pdf"


def _mri() -> dict[str, Any]:
    return _rec("the MRI report from Valley Imaging", provider=VALLEY)


def _order(r: RecordsRun) -> list[str]:
    return json.loads((r.data / search.ORDER).read_text())["1"]


def test_the_report_named_as_itself_is_tried_first_and_goes_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 11-24 shape: the file whose name IS the document (its words, its
    provider, a date) is tried before the records set and the request letter
    that also carry "MRI", and a find in it sends it whole."""
    sb = FakeSmokeball()
    big = sb.add(1, BIG, pdf(40))
    ltr = sb.add(2, LTR, pdf(2))
    rpt = sb.add(3, RPT, pdf(17))
    r, v, model = _run(tmp_path, monkeypatch, sb, _mri())
    assert _order(r)[:3] == [rpt, big, ltr]
    (cut,) = v["cuts"]
    assert (cut["file_id"], cut["pages"], cut["page_count"]) == (rpt, "", 17)
    assert model.match_calls() == 1


def test_a_records_set_named_for_the_report_is_cut_to_the_matched_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (review F1): "the MRI report" came down to the one word "mri",
    so a records set carrying it went out whole. It is tried first, but its
    name is not the report, and the find covers 4 of its 10 pages: cut."""
    sb = FakeSmokeball()
    big = sb.add(1, BIG, pdf(10))
    sb.add(2, LTR, pdf(2))
    _r, v, _model = _run(tmp_path, monkeypatch, sb, _mri())
    assert [(c["file_id"], c["pages"]) for c in v["cuts"]] == [(big, "1-4")]


def test_a_find_covering_most_of_a_named_file_sends_it_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A find covering 80% of a fully read file named for the document (4 of
    5 pages) is the file: whole."""
    sb = FakeSmokeball()
    big = sb.add(1, BIG, pdf(5))
    _r, v, _model = _run(tmp_path, monkeypatch, sb, _mri())
    assert [(c["file_id"], c["pages"], c["page_count"]) for c in v["cuts"]] == [(big, "", 5)]


def test_internal_papers_are_never_candidates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (review F2): attorney notes and SMD's own notes carrying the
    record's words were candidates, and could be found and sent."""
    sb = FakeSmokeball()
    sb.add(1, NOTES, pdf(3))
    sb.add(2, SMD, pdf(2))
    big = sb.add(3, BIG, pdf(10))
    r, v, _model = _run(tmp_path, monkeypatch, sb, _rec("the MRI report"))
    assert _order(r) == [big]
    assert [c["file_id"] for c in v["cuts"]] == [big]


def test_order_puts_the_fewest_extra_words_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    setup_env(tmp_path, monkeypatch, FakeFinderModel())
    files = {
        "big": {"name": BIG, "page_count": 900, "sha256": "b" * 64},
        "ltr": {"name": LTR, "page_count": 2, "sha256": "c" * 64},
        "rpt": {"name": RPT, "page_count": 6, "sha256": "d" * 64},
        "other": {"name": "Valley Imaging billing.pdf", "page_count": 1, "sha256": "e" * 64},
    }
    ids = ["other", "big", "ltr", "rpt"]
    rec = _rec("the MRI report")
    named = search.named_for(rec, ids, files)
    assert named == {"big": 3, "ltr": 5, "rpt": 2}
    assert search.order(ids, files, {i: 1 for i in ids}, named) == ["rpt", "big", "ltr", "other"]


def test_a_partly_read_file_is_never_sent_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (review F3): a find on the read pages of a partly read file
    named as the document went out whole."""
    setup_env(tmp_path, monkeypatch, FakeFinderModel())
    meta = {"name": RPT, "page_count": 17, "sha256": "f" * 64}  # nothing in its index: unread
    out = {
        "pageCount": 17,
        "counts": {"pages": 17, "read": 4, "unreadable": 0, "notReached": 13},
        "items": [{"asked": "the MRI report", "found": True, "ranges": [{"pages": "1-4"}]}],
    }
    assert search.whole_or_cut(_mri(), meta, out) is out


def test_a_whole_document_over_the_email_limit_goes_as_its_matched_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (review a): the document by its name, over the size one
    email carries, went whole into the cut, which held the job and sent
    nothing. It now goes as the pages the match named, as before."""
    from smokeball_connector import matter_files as mf

    declaration = pdf(17)
    monkeypatch.setattr(mf, "MAX_FILE_BYTES", len(declaration) - 1)
    sb = FakeSmokeball()
    wanted = sb.add(1, "Roe, Dana - Declaration signed.pdf", declaration)
    _r, v, _model = _run(tmp_path, monkeypatch, sb, _rec("the declaration of Dana Roe"))
    assert v["verdict"] == "delivered", v
    assert [(c["file_id"], c["pages"]) for c in v["cuts"]] == [(wanted, "1-4")]


def test_a_named_file_over_the_email_limit_goes_as_its_matched_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same for a request naming the file outright (``named.py``)."""
    from smokeball_connector import matter_files as mf

    declaration = pdf(17)
    monkeypatch.setattr(mf, "MAX_FILE_BYTES", len(declaration) - 1)
    sb = FakeSmokeball()
    wanted = sb.add(1, "Roe Declaration signed.pdf", declaration)
    _r, v, _model = _run(tmp_path, monkeypatch, sb, _rec("Roe Declaration signed.pdf"))
    assert v["verdict"] == "delivered", v
    assert [(c["file_id"], c["pages"]) for c in v["cuts"]] == [(wanted, "1-4")]


def test_a_part_of_a_document_is_still_cut_from_the_file_named_for_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sb = FakeSmokeball()
    f = sb.add(1, "Northside Clinic records.pdf", pdf(10))
    rec = _rec("the 3/3/2021 Northside Clinic visit", provider="Northside Clinic", dates=["3/3/2021"])
    _r, v, _model = _run(tmp_path, monkeypatch, sb, rec)
    assert [(c["file_id"], c["pages"], c["page_count"]) for c in v["cuts"]] == [(f, "1-4", 4)]


def test_names_the_document_is_code_and_never_a_part() -> None:
    name = "Roe, Dana - Declaration signed 2026.pdf"
    assert rank.names_the_document(_rec("the declaration of Dana Roe"), name)
    assert rank.is_the_document(_rec("the declaration of Dana Roe"), name)
    assert rank.names_the_document(_rec("the declarations of Dana Roe"), name)  # plurals aside
    # A word the name lacks: not named for it.
    assert not rank.names_the_document(_rec("the declaration of Dana Roe"), "Roe hearing exhibits.pdf")
    assert not rank.names_the_document(_rec("the MRI report", provider="Eastgate Imaging"), "MRI report.pdf")
    # A part of a document is cut, never sent whole.
    assert not rank.names_the_document(_rec("the declaration of Dana Roe", dates=["3/2/2024"]), name)
    assert not rank.names_the_document(_rec("the declaration of Dana Roe", pages="2-5"), name)
    assert not rank.names_the_document(_rec("pages 2-5 of the declaration of Dana Roe"), name)
    # Every document of a kind is never one file; stop words alone name nothing.
    assert not rank.names_the_document({**_rec("every declaration of Dana Roe"), "every": True}, name)
    assert not rank.names_the_document(_rec("the records"), "Records.pdf")


def test_the_mri_report_is_only_a_file_named_the_mri_report() -> None:
    """FALSIFIER (review F1 repros): each of these counted as the document."""
    plain = {"asked": "the MRI report"}
    for name in (BIG, LTR, NOTES, SMD):
        assert not rank.is_the_document(plain, name), name
        assert not rank.is_the_document(_mri(), name), name
    banner = "Banner Health medical records and bills (complete).pdf"
    assert not rank.is_the_document(_rec("the Banner bills"), banner)
    assert rank.is_the_document(_mri(), RPT)
    assert not rank.is_the_document(plain, RPT)  # "Valley Imaging" is extra when the record names no provider
    assert rank.is_the_document(_rec("the Banner bills"), "Banner bills final copy.pdf")


def test_internal_papers_unless_the_request_names_them() -> None:
    plain = {"asked": "the MRI report"}
    assert rank.internal(NOTES, plain) and rank.internal(SMD, plain)
    assert not rank.names_the_document(plain, NOTES) and not rank.names_the_document(plain, SMD)
    for name in ("Roe work product memo.pdf", "Memo to file - MRI.pdf", "MRI report DRAFT.pdf"):
        assert rank.internal(name, plain), name
    assert not rank.internal(NOTES, {"asked": "the attorney notes re the MRI report, privileged"})
    assert not rank.internal("Valley Internal Medicine records.pdf", plain)
    rows = [{"id": "1", "name": NOTES, "fileExtension": "pdf"}, {"id": "2", "name": BIG, "fileExtension": "pdf"}]
    assert [fid for fid, _ in rank.rank(rows, plain)] == ["2"]


def test_a_name_without_the_kind_asked_for_is_never_named_whole() -> None:
    """FALSIFIER (re-review F1): ``names_whole`` dropped "report", "records",
    "note" as filler, so "the MRI report" named a 40-page "MRI Records.pdf"
    and "the ER visit note" named "ER Records.pdf", each sent whole."""
    for asked, label in (
        ("the MRI report", "MRI Records.pdf"),
        ("the MRI report", "MRI.pdf"),
        ("the MRI report", "MRI"),
        ("the Valley Imaging MRI report", "Valley Imaging MRI Records.pdf"),
        ("the ER visit note", "ER Records.pdf"),
        ("the MRI report", "MRI Report Request.pdf"),
    ):
        assert not rank.names_whole(_rec(asked), label), (asked, label)
    assert rank.names_whole(_rec("the ER records"), "ER Records.pdf")
    assert rank.names_whole(_rec("the MRI report"), "MRI Report.pdf")


def test_the_mri_report_is_cut_from_a_file_called_mri_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sb = FakeSmokeball()
    f = sb.add(1, "MRI Records.pdf", pdf(10))
    _r, v, _model = _run(tmp_path, monkeypatch, sb, _rec("the MRI report"))
    assert [(c["file_id"], c["pages"]) for c in v["cuts"]] == [(f, "1-4")]


def test_the_one_pdf_of_a_named_folder_is_never_an_internal_paper(monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (re-review F1): "the Banner records" named the folder "Banner",
    whose one PDF was "Attorney notes re Banner.pdf", and it went whole."""
    from smokeball_connector import matter_files as mf

    from jobs.records import named

    rows = [{"id": "f1", "name": "Attorney notes re Banner.pdf", "fileExtension": "pdf", "folderId": "d1"}]
    monkeypatch.setattr(mf, "_all_files", lambda _c, _m: (rows, True))
    monkeypatch.setattr(mf, "_folder_paths", lambda _c, _m: {"d1": "Medical/Banner"})
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))

    class Run:
        client = object()

        def _fetch(self, _mid: str, _fid: str, _files: dict[str, Any]) -> bool:
            raise AssertionError("an internal paper is never fetched to be sent whole")

    assert named.named_file(Run(), "m1", _rec("the Banner records"), {}) is None
    rows[0]["name"] = "Banner records.pdf"
    fetched: list[str] = []

    class Run2(Run):
        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            fetched.append(fid)
            files[fid] = {"size": 10}
            return True

    assert named.named_file(Run2(), "m1", _rec("the Banner records"), {}) == "f1" and fetched == ["f1"]


def test_internal_emails_are_never_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (re-review F2): an email whose subject marked it internal was
    a match by its words like any other."""
    from jobs.records import candidates, emails

    mails = {
        "e1": {"subject": "Attorney notes re Banner bills", "body": "Banner bills attached"},
        "e2": {"subject": "Banner bills", "body": "Banner bills attached"},
        "e3": {"subject": "FW: bills", "body": "Banner bills attached"},
    }
    rows = [
        {"id": "e1", "name": "Attorney notes re Banner bills.msg", "fileExtension": "msg"},
        {"id": "e2", "name": "Banner bills.msg", "fileExtension": "msg"},
        {"id": "e3", "name": "SMD internal - Banner.msg", "fileExtension": "msg"},
    ]
    monkeypatch.setattr(candidates, "email_raw", lambda _run, _mid, fid: fid)
    monkeypatch.setattr(emails, "read", lambda fid: mails[fid])
    hits = candidates.email_hits(object(), "m1", rows, _rec("the Banner bills"))
    assert [fid for fid, _ in hits] == ["e2"]
    every = {**_rec("every Banner bill"), "every": True}
    assert [fid for fid, _ in candidates.email_hits(object(), "m1", rows, every)] == ["e2"]


def test_a_clinics_own_words_are_not_internal() -> None:
    """FALSIFIER (re-review F3): "Notes Re-Evaluation" read as "notes re" and
    "Internal Med" as "internal", so a clinic's own records were never found."""
    assert not rank.internal("PT Progress Notes Re-Evaluation 2025.pdf", _rec("the PT progress notes"))
    assert not rank.internal("Banner Internal Med Records.pdf", _rec("the Banner records"))
    assert not rank.internal("SMDurgan intake.pdf", _rec("the intake"))
    rows = [
        {"id": "1", "name": "PT Progress Notes Re-Evaluation 2025.pdf", "fileExtension": "pdf"},
        {"id": "2", "name": "Banner Internal Med Records.pdf", "fileExtension": "pdf"},
    ]
    assert [fid for fid, _ in rank.rank(rows, _rec("the PT progress notes"))] == ["1"]
    assert [fid for fid, _ in rank.rank(rows, _rec("the Banner records"))] == ["2"]
    assert rank.internal("Attorney notes re: Banner.pdf", _rec("the Banner records"))
    assert rank.internal("Notes re Banner call.pdf", _rec("the Banner records"))
