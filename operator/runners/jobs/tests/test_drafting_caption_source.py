"""2026-11-23: a discovery request named four individual defendants; the
caption was read from a filing's fee summary, whose short caption printed one
of them, because the summary's name carried "Complaint" and a later date than
the complaint. The party plan stopped after the job was paid.

Two rules, as falsifiers: a filing's paperwork never outranks a pleading, a
summons or a notice; and when the caption read omits a party the request names
that the matter record holds, the stage reads the next court document. A name in
neither still stops (``parties``). Invented names throughout.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drafting_testkit import CAPTION, CAPTION_JSON, COMPLAINT
from jobs.drafting import caption, caption_read, caption_stage, parties

FOUR = ["QUILLFEATHER, ORSON", "MARROWDALE, PETRA", "VANTREKKER, HOLLIS", "ZEBULON-ASH, WREN"]
REQUEST = (
    "Please prepare special interrogatories, requests for admission and requests for production to "
    "Orson Quillfeather, Petra Marrowdale, Hollis Vantrekker and Wren Zebulon-Ash."
)
RECORD = {
    "parties": [
        {"side": "client", "name": "Gamma Example"},
        *({"side": "other", "name": n} for n in ("Orson Quillfeather", "Petra Marrowdale", "Hollis Vantrekker")),
        {"side": "other", "name": "Wren Zebulon-Ash"},
    ]
}


def _files(tmp_path: Path, names: list[str]) -> None:
    rows = []
    for i, name in enumerate(names):
        src, txt = tmp_path / f"{i}.pdf", tmp_path / f"{i}.txt"
        src.write_bytes(b"%PDF")
        txt.write_text(COMPLAINT, encoding="utf-8")
        rows.append({"id": str(i), "name": name, "text_path": str(txt), "source_path": str(src)})
    (tmp_path / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def _picked(tmp_path: Path, names: list[str]) -> list[str]:
    _files(tmp_path, names)
    return [f"{d['name']} ({d['kind']})" for d in caption.source_documents(tmp_path)]


def test_a_fee_summary_never_outranks_the_complaint_it_names(tmp_path):
    got = _picked(tmp_path, ["Complaint 2-1-26", "Complaint Fee Summary 2-3-26", "Filing Receipt 2-3-26"])
    assert got[0] == "Complaint 2-1-26 (pleading)"
    assert set(got[1:]) == {"Complaint Fee Summary 2-3-26 (filing)", "Filing Receipt 2-3-26 (filing)"}


def test_a_summons_outranks_a_notice_and_a_fee_summary_is_read_only_when_alone(tmp_path):
    assert _picked(tmp_path, ["Notice of Hearing 3-1-26", "Summons 2-1-26"])[0] == "Summons 2-1-26 (summons)"
    assert _picked(tmp_path, ["Complaint Fee Summary 2-3-26"]) == ["Complaint Fee Summary 2-3-26 (filing)"]
    assert caption.source_document(tmp_path)["kind"] == "filing"


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Complaint for Damages and Attorney Fees.pdf", "pleading"),  # a fee word in a pleading's title
        ("First Amended Complaint; Proof of Service.pdf", "pleading"),  # service attached to the pleading
        ("Summons and Complaint.pdf", "pleading"),  # never a summons below an answer
        ("Answer to Complaint; Proof of Service.pdf", "answer"),
        ("Complaint Fee Summary.pdf", "filing"),  # the 11-23 paper: its paperwork words win
        ("Complaint Filing Receipt.pdf", "filing"),
        ("Proof of Service of Summons.pdf", "filing"),  # paperwork: the POS form prints a short title
        ("Summons on Complaint.pdf", "pleading"),
        ("Summons.pdf", "summons"),
        ("Proof of Service.pdf", "filing"),
        ("Motion for Attorney Fees.pdf", "filing"),
        ("Notice of Hearing.pdf", "notice"),
    ],
)
def test_a_pleading_or_answer_word_wins_over_a_fee_or_summons_word(name, kind):
    assert caption._kind(name) == kind


def test_summons_and_complaint_outranks_an_answer(tmp_path):
    got = _picked(tmp_path, ["Answer 4-1-26", "Summons and Complaint 2-1-26"])
    assert got[0] == "Summons and Complaint 2-1-26 (pleading)"


def _got(defendants: list[str]) -> dict[str, Any]:
    cap = caption_read.parse(json.dumps({**CAPTION, "defendants": defendants}))
    return {"caption": cap, "text_chars": len(COMPLAINT), "text": COMPLAINT}


def _choose(tmp_path: Path, names: list[str], reads: dict[str, dict[str, Any]], request: str = REQUEST):
    _files(tmp_path, names)
    asked: list[str] = []

    def read(doc: dict[str, Any]) -> dict[str, Any]:
        asked.append(doc["name"])
        return reads[doc["name"]]

    doc, _got_, fields = caption_stage.choose(tmp_path, read, RECORD, request, ("firm.example",))
    return (doc or {}).get("name"), [v["value"] for v in fields.get("defendants") or []], asked


def test_a_caption_short_of_a_named_record_party_reads_the_next_document(tmp_path):
    reads = {"Complaint Fee Summary 2-3-26": _got(FOUR[:1]), "Summons 2-1-26": _got(["; ".join(FOUR)])}
    name, defendants, asked = _choose(tmp_path, list(reads), reads)
    assert asked == ["Summons 2-1-26"]  # ranked first now: the fee summary is never read
    # The real shape: the short caption ranks first (no pleading in the file), so the next is read.
    reads = {"Notice of Hearing 3-1-26": _got(FOUR[:1]), "Summons 2-1-26": _got(["; ".join(FOUR)])}
    name, defendants, asked = _choose(tmp_path, list(reads), reads)
    assert asked == ["Summons 2-1-26"]
    reads = {"Order 3-1-26": _got(FOUR[:1]), "Notice of Hearing 2-1-26": _got(["; ".join(FOUR)])}
    name, defendants, asked = _choose(tmp_path, list(reads), reads)
    assert asked == ["Order 3-1-26", "Notice of Hearing 2-1-26"] and name == "Notice of Hearing 2-1-26"
    assert parties.resolve(REQUEST, defendants).planned == FOUR


def test_one_read_when_the_caption_prints_every_named_party_or_the_request_names_none_off_it(tmp_path):
    reads = {"Complaint 2-1-26": _got(["; ".join(FOUR)]), "Summons 2-1-26": _got(FOUR[:1])}
    assert _choose(tmp_path, list(reads), reads)[2] == ["Complaint 2-1-26"]
    short = {"Complaint 2-1-26": _got(FOUR[:1]), "Summons 2-1-26": _got(["; ".join(FOUR)])}
    assert _choose(tmp_path, list(short), short, "SROG to Orson Quillfeather.")[2] == ["Complaint 2-1-26"]


def test_a_name_in_neither_the_caption_nor_the_record_reads_nothing_more_and_still_stops(tmp_path):
    reads = {"Complaint 2-1-26": _got(FOUR[:2]), "Summons 2-1-26": _got(["; ".join(FOUR)])}
    request = "SROG to Ingrid Halvorsen."
    name, defendants, asked = _choose(tmp_path, list(reads), reads, request)
    assert asked == ["Complaint 2-1-26"]
    with pytest.raises(parties.PartyUnknown, match="names none"):
        parties.resolve(request, defendants)


def test_an_unread_next_document_never_replaces_a_read_one(tmp_path):
    reads = {"Order 3-1-26": _got(FOUR[:1]), "Notice of Hearing 2-1-26": {"unread": "page 1 could not be rendered"}}
    name, defendants, asked = _choose(tmp_path, list(reads), reads)
    assert name == "Order 3-1-26" and defendants == FOUR[:1] and len(asked) == 2


def test_each_document_read_is_cached_on_its_own_and_an_unkeyed_read_is_never_reused(tmp_path):
    (tmp_path / "caption-read.json").write_text(json.dumps(_got(FOUR[:1])), encoding="utf-8")
    a, b = {"id": "a", "name": "Complaint"}, {"id": "b", "name": "Summons"}
    assert caption_read.cached(tmp_path, a) is None
    caption_read.save(tmp_path, a, _got(FOUR))
    assert caption_read.cached(tmp_path, a) == _got(FOUR) and caption_read.cached(tmp_path, b) is None


# ---- 2026-11-30: a matter with no court paper (an arbitration) ---------------------------------
# The caption is printed only on page 1 of the discovery sets served on our client. With no
# complaint, answer, summons or notice in the file, the stage reads the served set the job
# planned, ranked below every court paper. Invented names and numbers throughout.

RFP_NAME = "Respondent's Request for Production of Documents, Set One 10-1-26.pdf"
INSURER = "EPSILON MUTUAL INSURANCE COMPANY"
RFP_CAPTION = {
    "document_title": "RESPONDENT'S REQUEST FOR PRODUCTION OF DOCUMENTS, SET ONE",
    "case_number": "ARB-0042-EX",
    "court_name": "BEFORE THE EXAMPLE ARBITRATION FORUM",
    "county": None,
    "courthouse_or_branch": None,
    "plaintiffs": ["GAMMA EXAMPLE"],
    "defendants": [INSURER],
    "attorney": {"name": "ZETA COUNSEL", "state_bar_number": "000777", "email": "zeta@insurer.example"},
}
RFP_PAGE = (
    "ZETA COUNSEL (SBN 000777)\nzeta@insurer.example\nAttorneys for Respondent\n"
    "BEFORE THE EXAMPLE ARBITRATION FORUM\nIn the Matter of the Arbitration Between\n"
    "GAMMA EXAMPLE,\nClaimant,\nv.\nEPSILON MUTUAL INSURANCE COMPANY,\nRespondent.\nCase No. ARB-0042-EX\n"
    "RESPONDENT'S REQUEST FOR PRODUCTION OF DOCUMENTS, SET ONE\n"
    "PROPOUNDING PARTY: Respondent EPSILON MUTUAL INSURANCE COMPANY\nRESPONDING PARTY: Claimant GAMMA EXAMPLE\nSET NO.: ONE\n"
)
#: The record's other side is the uninsured driver, a person the served set's caption never names.
UM_RECORD = {
    "case_number": "",
    "court": None,
    "county": None,
    "parties": [{"side": "client", "name": "Gamma Example"}, {"side": "other", "name": "Kappa Driverson"}],
    "attorney_email": None,
}


class _NoWrites:
    """A connector client that must never be called: a served set's caption corrects nothing."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the matter record was written through {name}")


def _arbitration(tmp_path: Path, with_complaint: bool = False) -> Path:
    from jobs.drafting import served

    data = tmp_path / "job" / "data"
    data.mkdir(parents=True)
    docs = [("rfp1", RFP_NAME, RFP_PAGE), ("med1", "ER Record 9-1-26.pdf", "Triage note. No caption.")]
    if with_complaint:
        docs.append(("c1", "Complaint 2-1-26.pdf", COMPLAINT))
    rows = []
    for i, name, text in docs:
        src, txt = data / f"{i}.pdf", data / f"{i}.txt"
        src.write_bytes(b"%PDF")
        txt.write_text(text, encoding="utf-8")
        rows.append({"id": i, "name": name, "text_path": str(txt), "source_path": str(src)})
    (data / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    # The frozen plan's rows, read for their source only: a form set's request_count may be null.
    plan = {
        "sets": [
            {"set_type": "form_interrogatories", "source": "fi1", "request_count": None},
            {"set_type": "requests_for_production", "source": "rfp1", "request_count": 3},
        ]
    }
    (data / served.PLAN).write_text(json.dumps(plan), encoding="utf-8")
    pad = "\n" + "Definitions and instructions follow. " * 8  # a real text layer: values verify
    rfp = {"caption": caption_read.parse(json.dumps(RFP_CAPTION)), "text_chars": 600, "text": RFP_PAGE + pad}
    caption_read.save(data, {"id": "rfp1"}, rfp)
    c1 = {"caption": caption_read.parse(CAPTION_JSON), "text_chars": len(COMPLAINT), "text": COMPLAINT}
    caption_read.save(data, {"id": "c1"}, c1)
    return data


def _stage(tmp_path: Path, data: Path) -> dict[str, Any]:
    from operator_connector_sdk.library import roster as roster_mod

    from drafting_testkit import DraftingSeat, make_inputs
    from jobs.drafting import firm as firm_mod

    seat = DraftingSeat([], [], {}, record=UM_RECORD)
    seat.client = _NoWrites()
    firm = firm_mod.load(str(make_inputs(tmp_path / "inputs")))

    class Doorway:
        def call(self, *_a: Any, **_k: Any) -> Any:
            raise AssertionError("every read is cached: no model is called")

    return caption_stage.run(
        data, Doorway(), firm, seat, "m1", {"client_names": ["Gamma Example"]}, "", lambda _s: None,
        roster=roster_mod.Roster(status=roster_mod.ABSENT),
    )  # fmt: skip


def test_an_arbitration_with_no_court_paper_takes_its_caption_from_the_served_set(tmp_path):
    data = _arbitration(tmp_path)
    assert caption.source_documents(data) == []  # no court paper: the old stage stopped here
    assert [d["id"] for d in caption.served_documents(data)] == ["rfp1"]  # the form set's file is not in the pull
    cap = _stage(tmp_path, data)
    assert cap["source"] == RFP_NAME and cap["kind"] == caption.SERVED and cap["none_because"] == ""
    f = cap["fields"]
    assert f["case_number"]["value"] == "ARB-0042-EX" and f["case_number"]["verified"]
    assert f["court_name"]["value"] == "BEFORE THE EXAMPLE ARBITRATION FORUM"
    # The propounding side's attorney block is never ours.
    assert "attorney" not in f and "attorney_email" not in f
    # Reported, never written: the other side's paper corrects nothing in the matter record.
    assert [d["field"] for d in cap["discrepancies"]] == ["case_number"] and cap["corrections"] == []
    assert not (data / "caption-writes.jsonl").exists()
    # The other side is the party the caption names (the insurer), not the record's driver.
    assert parties.other_values(cap, {"client_names": ["Gamma Example"]}) == [INSURER]
    assert "ARB-0042-EX" in caption.block(f, cap["source"])


def test_a_complaint_in_the_file_still_wins_over_a_served_set(tmp_path):
    data = _arbitration(tmp_path, with_complaint=True)
    cap = _stage(tmp_path, data)
    assert cap["source"] == "Complaint 2-1-26.pdf" and cap["kind"] == "pleading"
    assert cap["fields"]["case_number"]["value"] == "CV-0001"


def _hand_plan(data: Path) -> None:
    """A plan frozen from SMD's hand file: no set names its paper (the real job, 2026-11-30)."""
    from jobs.drafting import served

    sets = [
        {"set_type": "requests_for_production", "set_number": 1, "source": "", "request_count": 3},
        {"set_type": "special_interrogatories", "set_number": 2, "source": "", "request_count": 5},
    ]
    (data / served.PLAN).write_text(json.dumps({"sets": sets}), encoding="utf-8")


def test_a_hand_plan_with_no_source_finds_the_one_served_paper_of_that_kind_and_number(tmp_path):
    data = _arbitration(tmp_path)
    _hand_plan(data)
    # The RFP, Set One, is read off its own page by the finder's code; no paper is a SROG, Set Two.
    assert [d["id"] for d in caption.served_documents(data)] == ["rfp1"]
    cap = _stage(tmp_path, data)
    assert cap["source"] == RFP_NAME and cap["kind"] == caption.SERVED
    assert cap["fields"]["case_number"]["value"] == "ARB-0042-EX"


def test_two_papers_that_could_be_the_set_give_no_fallback_for_it(tmp_path):
    data = _arbitration(tmp_path)
    _hand_plan(data)
    rows = [json.loads(ln) for ln in (data / "extracted.jsonl").read_text().splitlines()]
    copy, txt = data / "rfp2.pdf", data / "rfp2.txt"
    copy.write_bytes(b"%PDF")
    txt.write_text(RFP_PAGE + "\nServed by email.", encoding="utf-8")  # other bytes: not folded as a copy
    rows.append({"id": "rfp2", "name": "Emailed copy.pdf", "text_path": str(txt), "source_path": str(copy)})
    (data / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert caption.served_documents(data) == []
    assert _stage(tmp_path, data)["source"] is None


def test_no_served_plan_and_no_court_paper_reads_nothing(tmp_path):
    from jobs.drafting import served

    data = _arbitration(tmp_path)
    (data / served.PLAN).unlink()
    assert caption.served_documents(data) == []
    cap = _stage(tmp_path, data)
    assert cap["source"] is None and cap["none_because"] == "no court document in the file carries a caption"
