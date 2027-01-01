"""Our own papers are never served sets, and a real served set is never dropped (``provenance.whose``).

The replay (2026-11-24): a response task failed ``served_other_set`` naming a
served "DIS RFP1", an Operator response draft ("Responses to <party> RFP Set One
DRAFT <date> by A&P Operator Agent") and a corrected response
("<name>_Resp_RFP_CORRECTED_<date>"). The #4226 review: a paper is ours only on
STRONG evidence (our filing records, the Operator's stamp, a response title with
our client responding); name words and attorney names are supporting only, so
a renamed or quoted served set stays served. Every name, party, number and date
here is invented.
"""

from __future__ import annotations

import pytest
from tasks.drafting import provenance, served_page, served_papers
from tasks.drafting.served_docs import Doc
from test_drafting_served_find import (
    CAPTION,
    CLIENT,
    DEF,
    END,
)


@pytest.fixture(autouse=True)
def _firm_told(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests read the lines a held set gives the firm: the switch on
    (``served_holds.TELL_FIRM``; off is ``test_drafting_hold_firm_switch.py``)."""
    from tasks.drafting import served_holds

    monkeypatch.setattr(served_holds, "TELL_FIRM", True)


PARTY_LINES = f"PROPOUNDING PARTY: Defendant {DEF}\nRESPONDING PARTY: Plaintiff GAMMA EXAMPLE\nSET NO.: ONE\n"
SERVED_TITLE = "Defendant Delta Example Corporation's Request for Production of Documents, Set One\n"
DRAFT = "Responses to Delta RFP Set One DRAFT 2026-09-23 by A&P Operator Agent.docx"
CORRECTED = "Gamma_Resp_RFP_CORRECTED_9-24.docx"
OUR_TITLE = "Plaintiff Gamma Example's Responses to Request for Production, Set One"
EV = provenance.Evidence((CLIENT,))
HEAD = CAPTION + SERVED_TITLE + PARTY_LINES


def _labelled(n: int) -> str:
    """Requests labelled in mixed case: nothing on the first pages in the capitals a title list reads."""
    return "\n".join(f"Request for Production No. {i}:\nAll example writings {i}.\n" for i in range(1, n + 1))


def _doc(name: str, text: str, folder: str = "/Discovery", ext: str = ".pdf") -> Doc:
    return Doc(id="x", name=name, folder=folder, pages={1: text}, listed=None, sha=None, ext=ext)


# ---- the replay -------------------------------------------------------------------------------


def test_whose_reads_each_replayed_file():
    w = provenance.whose("DIS RFP1.pdf", "/Discovery", CAPTION + PARTY_LINES, ev=EV)
    assert (w.side, w.what, w.kind) == (provenance.THEIRS, "served", "requests_for_production")
    draft = provenance.whose(DRAFT, "/Discovery", PARTY_LINES, ev=EV)
    assert (draft.side, draft.what, draft.kind) == (provenance.OURS, "stamped", "requests_for_production")
    titled = provenance.whose(CORRECTED, "/Discovery", PARTY_LINES + OUR_TITLE + "\n", ev=EV)
    assert (titled.side, titled.what) == (provenance.OURS, "response")
    bare = provenance.whose(CORRECTED, "/Discovery", PARTY_LINES, ev=EV)
    assert (bare.side, bare.clues) == (provenance.THEIRS, ("a response by its name",))


def test_a_response_title_with_the_other_side_responding_is_not_ours():
    theirs = f"PROPOUNDING PARTY: Plaintiff GAMMA EXAMPLE\nRESPONDING PARTY: Defendant {DEF}\n"
    assert provenance.whose("x.docx", "", theirs + OUR_TITLE + "\n", ev=EV).side == provenance.THEIRS
    assert provenance.whose("x.docx", "", PARTY_LINES + OUR_TITLE + "\n").side == provenance.THEIRS  # no clients


def test_our_filing_records_make_a_paper_ours():
    assert provenance.whose("Def SROGs.pdf", "/Discovery/Smith (Operator A1B2C3)").what == "filed"
    assert provenance.whose("x.docx", "", "", ev=provenance.Evidence(delivered=("X.docx",))).what == "filed"
    proven = provenance.Evidence(proven=(("f-9", "aa"),))
    assert provenance.whose("y.pdf", "", PARTY_LINES, ev=proven, doc_id="f-9", sha="aa").what == "filed"
    assert provenance.whose("y.pdf", "", PARTY_LINES, ev=proven, doc_id="f-8", sha="aa").side == provenance.THEIRS
    # B7: the id alone is not ours; a paper that later took that id has other bytes.
    assert provenance.whose("y.pdf", "", PARTY_LINES, ev=proven, doc_id="f-9", sha="bb").side == provenance.THEIRS


# ---- B1, B2: weak names and instruction prose never drop a real served set ---------------------


@pytest.mark.parametrize(
    "name",
    [
        "Resp due 12-1 RFP1.pdf",
        "RFP1 - response due 12-1.pdf",
        "Answers to RFP1 due.pdf",
        "RFP re Draft Lease.pdf",
        "Def RFP1 (Operator Agent copy).pdf",
        "RFP1 resp.pdf",
        "Responsive docs RFP1.pdf",
        "RFP Set One - Responses Due 10.1.pdf",
    ],
)
def test_response_words_in_a_name_never_make_a_served_set_ours(name):
    assert served_page.classify(_doc(name, HEAD + _labelled(3)), EV) == ("served", "requests_for_production")


@pytest.mark.parametrize(
    "prose",
    [
        "Plaintiff is required to serve written responses to Request for Production, Set One, within 30 days.\n",
        "You must serve your responses to these Requests for Production, Set One within thirty days.\n",
        "Responses to these Requests for Production are due within thirty days.\n",
    ],
)
@pytest.mark.parametrize("ext", [".pdf", ".docx"])
def test_instruction_prose_is_never_a_response_title(prose, ext):
    d = _doc("DIS RFP1" + ext, HEAD + prose + _labelled(3), ext=ext)
    assert served_page.classify(d, EV) == ("served", "requests_for_production")


def test_a_served_paper_with_the_other_sides_proof_of_service_is_never_dropped_on_weak_evidence():
    """The structural guard: a response name, a draft name and our attorney quoted on it are not enough."""
    firm = provenance.OurFirm(("Kappa Example",), ("777001",))
    text = "Kappa Example (SBN 777001)\nAttorneys for Plaintiff GAMMA EXAMPLE\n" + HEAD + _labelled(3) + END
    d = _doc("Resp to Def RFP1 DRAFT.pdf", text)
    ev = provenance.Evidence((CLIENT,), firm)
    assert served_papers.was_served("Def RFP1.pdf", d.text)
    assert served_page.classify(d, ev) == ("served", "requests_for_production")
    w = provenance.whose(d.name, d.folder, d.first, ev=ev)
    assert w.side == provenance.THEIRS and len(w.clues) == 3


# ---- B3: our firm's attorney block is supporting evidence only ----------------------------------


#: Our firm, as its authored caption block and its roster print it (invented).
OUR_BLOCK = [{"email": "kappa@ourfirm.example", "block": ["Kappa Example, Esq. (SBN 777001)", "OUR EXAMPLE LAW"]}]
ATTY = "\nAttorneys for Plaintiff GAMMA EXAMPLE\nSUPERIOR COURT\n"


class _Roster:
    status = "ok"
    attorneys = (type("P", (), {"name": "Lambda Example", "bar_number": "777002"})(),)


def test_our_firm_reads_the_authored_blocks_and_the_roster():
    firm = provenance.our_firm(OUR_BLOCK, _Roster())
    assert firm.names == ("Lambda Example", "Kappa Example") and firm.bars == ("777002", "777001")
    assert provenance.our_firm(OUR_BLOCK, type("R", (), {"status": "unusable"})()).bars == ("777001",)
    assert provenance.our_firm([], None) == provenance.our_firm(None) == provenance.our_firm([{"block": []}])


@pytest.mark.parametrize(
    "text, ext, found",
    [
        ("KAPPA EXAMPLE (SBN 777001)" + ATTY, ".pdf", "777001"),
        ("Mu Example (SBN 777002)" + ATTY, ".pdf", "777002"),
        ("LAMBDA EXAMPLE" + ATTY, ".pdf", "Lambda Example"),
        ("KAPPA EXAMPLE (SBN 777001)" + ATTY, ".docx", ""),  # a Word file's text order is not a block
        ("TO PLAINTIFF AND HER ATTORNEYS OF RECORD, Kappa Example:" + ATTY, ".pdf", ""),
        ("Case No. CV2026-777001" + ATTY, ".pdf", ""),
        ("NU EXAMPLE (SBN 7770019)" + ATTY, ".pdf", ""),
        ("KAPPA EXAMPLES LLP" + ATTY, ".pdf", ""),
        ("Kappa Example (SBN 777001)\nSUPERIOR COURT\n", ".pdf", ""),  # no "Attorneys for": no block read
    ],
)
def test_the_attorney_check_reads_only_a_pdfs_attorney_block(text, ext, found):
    assert provenance.our_attorney(text, ext, provenance.our_firm(OUR_BLOCK, _Roster())) == found


def test_our_attorney_alone_never_makes_a_paper_ours():
    d = _doc("Gamma RFP set.pdf", "KAPPA EXAMPLE (SBN 777001)" + ATTY + PARTY_LINES)
    ev = provenance.Evidence((CLIENT,), provenance.our_firm(OUR_BLOCK))
    w = provenance.whose(d.name, d.folder, d.first, ev=ev)
    assert w.side == provenance.THEIRS and w.clues == ("its attorney block names our firm's 777001",)
    assert served_page.classify(d, ev) == ("served", "requests_for_production")


# ---- B4, B5: draft names, scans --------------------------------------------------------------


@pytest.mark.parametrize(
    "name, draft",
    [
        ("DRAFT - Responses to SROGs.docx", True),
        ("Responses to SROGs DRAFT.docx", True),
        ("Responses to RFP Set One DRAFT 2026-09-23.docx", True),
        ("Responses to RFP DRAFT v2.docx", True),
        ("Responses to RFP Set One by A&P Operator Agent.docx", True),
        ("RFP re Draft Lease.pdf", False),
        ("Draftsman notes RFP1.pdf", False),
    ],
)
def test_a_draft_name_is_draft_as_its_own_token_first_last_or_before_a_date(name, draft):
    assert served_papers.draft_name(name) is draft


def test_ours_written_is_no_wider_than_before():
    assert not served_papers.ours_written("Responses to SROGs DRAFT.docx", "/Discovery")
    assert served_papers.ours_written("DRAFT Responses.docx", "/Discovery")


def test_a_no_text_scan_named_as_a_response_stays_a_scan():
    assert served_page.classify(_doc("Resp due RFP1 scan.pdf", ""), EV) == ("scan", None)


# ---- the other papers beside the served sets ---------------------------------------------------


def test_name_kind_reads_abbreviations_through_underscores_and_digits():
    assert provenance.name_kind("DIS RFP1.pdf") == "requests_for_production"
    assert provenance.name_kind("Gamma_Resp_RFP_CORRECTED_9-24.docx") == "requests_for_production"
    assert provenance.name_kind("Def SROGs Set 2.pdf") == "special_interrogatories"
    assert provenance.name_kind("Def RFA2.pdf") == "requests_for_admission"
    assert provenance.name_kind("Def FROGs.pdf") == "form_interrogatories"
    assert provenance.name_kind("Letter to counsel.pdf") is None


# ---- the final review (5ea80cd1c): narrowing, near names, and the deliberate costs ------------------


@pytest.mark.parametrize(
    "asking, ours",
    [
        ("Plaintiff GAMMA EXAMPLE", True),
        ("Plaintiff and Cross-Complainant Gamma Example", True),
        ("Defendant GAMMA EXAMPLE TRUST", False),
        ("GAMMA EXAMPLE JR.", False),
        ("GAMMA EXAMPLE, INC.", False),
    ],
)
def test_one_client_is_an_exact_name_once_normalised(asking, ours):
    assert provenance.one_client(asking, [CLIENT]) is ours
    assert provenance.one_client("Gamma Example", [CLIENT, "GAMMA EXAMPLE"]) is False  # twice: not one client
