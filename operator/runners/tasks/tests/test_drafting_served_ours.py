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

from tasks.drafting import provenance, served_papers


DRAFT = "Responses to Delta RFP Set One DRAFT 2026-09-23 by A&P Operator Agent.docx"


# ---- B4, B5: draft names, scans --------------------------------------------------------------


def test_ours_written_is_no_wider_than_before():
    assert not served_papers.ours_written("Responses to SROGs DRAFT.docx", "/Discovery")
    assert served_papers.ours_written("DRAFT Responses.docx", "/Discovery")


# ---- the other papers beside the served sets ---------------------------------------------------


def test_name_kind_reads_abbreviations_through_underscores_and_digits():
    assert provenance.name_kind("DIS RFP1.pdf") == "requests_for_production"
    assert provenance.name_kind("Gamma_Resp_RFP_CORRECTED_9-24.docx") == "requests_for_production"
    assert provenance.name_kind("Def SROGs Set 2.pdf") == "special_interrogatories"
    assert provenance.name_kind("Def RFA2.pdf") == "requests_for_admission"
    assert provenance.name_kind("Def FROGs.pdf") == "form_interrogatories"
    assert provenance.name_kind("Letter to counsel.pdf") is None
