"""A first draft of discovery responses is laid on the firm's own filed
responses to an earlier set on the same matter, ahead of the library's file
and the pin (``jobs/drafting/matter_base.py``, ``library_pick.pick_base``).
Every name, number and date is made up."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import docx
import pytest

import library_testkit as lt
from jobs.drafting import firm_frame as F, library_pick, matter_base as MB
from jobs.drafting.served import PLAN
from jobs.drafting.served_docs import Doc, docs as matter_docs
from jobs.library_setup import frame_make as FM
from operator_connector_sdk.library import NONE_ACCEPTED, Resolution
from operator_connector_sdk.library.caller import (
    DRAFTING_JOB,
    MATTER_PAPER,
    PINNED,
    BaseUsed,
    build_record,
    record_problems,
)
from test_firm_frame import BLOCKS, CLIENT, DRAFT, IDENTITY, OTHER_SIDE, _paper, _real_run

#: The pinned file's opening: another matter's paper, an arbitration's labels and a short statement.
OLD_PRELIM = f'Claimant {CLIENT} ("Responding Party") responds to the Special Interrogatories, Set ONE.'
OWN = "matter-own-1"


def _text(blob: bytes) -> str:
    d = docx.Document(io.BytesIO(blob))
    return "\n".join(p.text for p in d.paragraphs)


def _put(data: Path, docs: list[tuple[str, str, bytes, str]]) -> None:
    """The matter pull's records for ``docs``: (id, name, Word bytes, listed date)."""
    data.mkdir(parents=True, exist_ok=True)
    rows, corpus, listing = [], [], []
    for doc_id, name, blob, listed in docs:
        word = data / f"{doc_id}.docx"
        word.write_bytes(blob)
        tp = data / f"{doc_id}.txt"
        tp.write_text("[p.1]\n" + _text(blob) + "\n", encoding="utf-8")
        rows.append({"id": doc_id, "name": name, "folder": "Discovery", "text_path": str(tp), "ext": ".docx"})
        corpus.append({"id": doc_id, "sha256": hashlib.sha256(blob).hexdigest(), "path": str(word)})
        listing.append({"id": doc_id, "created": listed})
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (data / "corpus.json").write_text(json.dumps(corpus), encoding="utf-8")
    (data / "manifest.json").write_text(json.dumps(listing), encoding="utf-8")
    (data / "facts.json").write_text(json.dumps({"client_names": [CLIENT]}), encoding="utf-8")


def _lists():
    return IDENTITY, BLOCKS


def _fresh(run) -> None:
    """The job's one answer per run forgotten: the job below already ran once on the pin alone."""
    for memo in (library_pick._MEMO, library_pick._RANKED):
        if hasattr(run, memo):
            delattr(run, memo)


def test_the_firms_filed_responses_on_the_matter_are_found_and_made_into_the_drafts_paper(tmp_path):
    data = tmp_path / "data"
    _put(data, [(OWN, "Responses to SROGs Set One.docx", _paper(), "2026-05-01")])
    got = MB.choose(data, [CLIENT], _lists)
    assert got is not None and got.doc_id == OWN and got.set_type == "special_interrogatories"
    frame = F.read(got.data)
    assert frame is not None and any("hereby responds" in t for t, _h in frame.blocks[F.FRONT])
    record = json.loads((data / MB.RECORD).read_text())
    assert record["used"]["doc_id"] == OWN and record["filed_papers"] == 1 and record["passed_over"] == []
    assert CLIENT not in (data / MB.RECORD).read_text()  # ids and codes only


def test_a_draft_a_paper_never_served_and_the_other_sides_response_are_not_the_firms_paper(tmp_path):
    data = tmp_path / "data"
    no_proof = _no_proof_paper()
    theirs = _paper(responding=f"Defendant {OTHER_SIDE}")
    _put(
        data,
        [
            ("d-1", "DRAFT Responses to SROGs Set One.docx", _paper(), "2026-05-01"),
            ("d-2", "Responses to SROGs Set One.docx", no_proof, "2026-05-02"),
            ("d-3", "Their Responses.docx", theirs, "2026-05-03"),
        ],
    )
    assert MB.filed_responses(matter_docs(data), [CLIENT]) == []
    assert MB.choose(data, [CLIENT], _lists) is None
    assert not (data / MB.RECORD).exists()  # a matter with none leaves the job as it was


def _no_proof_paper() -> bytes:
    d = docx.Document(io.BytesIO(_paper()))
    for p in d.paragraphs:
        if p.text in ("PROOF OF SERVICE", "I, Sam Server, served the foregoing.") or p.text.startswith("DATED"):
            p.text = ""
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_a_paper_the_operator_wrote_is_passed_over_for_the_next(tmp_path):
    data = tmp_path / "data"
    _put(
        data,
        [
            ("ours", "Responses to SROGs Set Two.docx", _paper(author="SMD Operator"), "2026-06-01"),
            (OWN, "Responses to SROGs Set One.docx", _paper(), "2026-05-01"),
        ],
    )
    got = MB.choose(data, [CLIENT], _lists)
    assert got is not None and got.doc_id == OWN
    record = json.loads((data / MB.RECORD).read_text())
    assert record["passed_over"] == [{"doc_id": "ours", "code": "operator_authored"}]


def test_none_usable_leaves_the_librarys_file_and_records_why(tmp_path):
    data = tmp_path / "data"
    _put(data, [("ours", "Responses to SROGs Set One.docx", _paper(author="SMD Operator"), "2026-06-01")])
    assert MB.choose(data, [CLIENT], _lists) is None
    record = json.loads((data / MB.RECORD).read_text())
    assert record["used"] is None and record["passed_over"][0]["code"] == "operator_authored"


def test_the_firms_lists_unreadable_leaves_the_librarys_file(tmp_path):
    data = tmp_path / "data"
    _put(data, [(OWN, "Responses to SROGs Set One.docx", _paper(), "2026-05-01")])

    def broken():
        raise RuntimeError("roster")

    assert MB.choose(data, [CLIENT], broken) is None
    assert json.loads((data / MB.RECORD).read_text())["why"] == "RuntimeError"


def _filed(doc_id: str, kind: str, asking: str, listed: str) -> MB.Filed:
    return MB.Filed(Doc(doc_id, doc_id, "", {1: ""}, listed, None), kind, 1, asking)


def test_the_same_kind_and_asking_party_comes_first_then_the_same_kind_then_the_latest():
    owed = [{"set_type": "requests_for_production", "propounding_party": f"Defendant {OTHER_SIDE}"}]
    filed = [
        _filed("other-kind-new", "special_interrogatories", f"Defendant {OTHER_SIDE}", "2026-07-01"),
        _filed("same-kind-other-party", "requests_for_production", "Defendant SOMEONE ELSE", "2026-06-01"),
        _filed("same-kind-same-party", "requests_for_production", f"Defendant {OTHER_SIDE}", "2026-01-01"),
    ]
    assert [f.doc.id for f in MB.ranked(filed, owed)] == [
        "same-kind-same-party",
        "same-kind-other-party",
        "other-kind-new",
    ]
    assert [f.doc.id for f in MB.ranked(filed, [])][0] == "other-kind-new"  # no plan yet: the latest


def test_the_record_accepts_the_matters_paper_and_names_the_pin_it_replaced():
    res = Resolution(NONE_ACCEPTED, "discovery_response")
    used = BaseUsed.of(MATTER_PAPER, b"own", name="the matter's filed paper x", contract="styles")
    pin = BaseUsed.of(PINNED, b"pin", name="pin.docx", contract="styles")
    rec = build_record(DRAFTING_JOB, res, used, overridden=pin)
    assert record_problems(rec) == [] and rec["base"]["source"] == MATTER_PAPER
    with pytest.raises(ValueError, match="must name its sha256"):
        build_record(DRAFTING_JOB, res, BaseUsed(MATTER_PAPER))
    with pytest.raises(ValueError, match="nothing may be started"):
        build_record(DRAFTING_JOB, Resolution("refused", "discovery_response", "x"), used)


def test_the_drafting_job_lays_the_draft_on_the_matters_own_paper_ahead_of_the_pin(tmp_path, monkeypatch):
    """The 2026-12-04 hand rebuild, invented: the pin is another matter's paper
    (an arbitration's labels, a short statement); the matter holds the firm's
    filed responses to set one. The draft takes the matter's paper and its words."""
    monkeypatch.setattr(MB, "_firm_lists", _lists)
    pin = FM.make_frame("discovery_response", _paper(prelim=OLD_PRELIM), IDENTITY, BLOCKS).data
    run = _real_run(tmp_path, monkeypatch, pin)
    _put(run.data, [(OWN, "Responses to SROGs Set One.docx", _paper(), "2026-05-01")])
    (run.data / PLAN).write_text(json.dumps({"sets": [{"set_type": "special_interrogatories"}]}), encoding="utf-8")
    _fresh(run)
    made_in = library_pick.pick_base(run)
    assert made_in.matter_doc == OWN and made_in.styles != pin
    rec = lt.record(run.data)
    assert rec["base"]["source"] == MATTER_PAPER and rec["overridden"]["source"] == PINNED
    from jobs.drafting.finish import Unit

    out = F.at_gate(run, Unit("", "", "special_interrogatories", None, run.data), DRAFT)
    assert "hereby responds" in out and "Claimant" not in out
    fmt, _paper_kind, ranked_in = library_pick.ranked(run)
    assert ranked_in.precedence is None  # nothing accepted is laid, so no order is decided


def test_a_matter_with_no_filed_responses_is_drafted_on_the_pin_as_before(tmp_path, monkeypatch):
    monkeypatch.setattr(MB, "_firm_lists", _lists)
    pin = FM.make_frame("discovery_response", _paper(), IDENTITY, BLOCKS).data
    run = _real_run(tmp_path, monkeypatch, pin)
    _fresh(run)
    made_in = library_pick.pick_base(run)
    assert made_in.styles == pin and made_in.matter_doc is None
    assert lt.record(run.data)["base"]["source"] == PINNED
    assert not (run.data / MB.RECORD).exists()
