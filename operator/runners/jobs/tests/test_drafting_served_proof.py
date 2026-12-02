"""SMD's own unfilled proof of service is not service (``served_papers.our_blank_proof``).

D8 (2026-11-26, a $0 census replay of real response jobs): a response paper
made on SMD's own frame carries the firm's proof of service form with its
at-service slots still open, and the finder read that heading as service made,
dropping a set still owed. Two fixes that tried to PROVE a proof was executed
from its text read 17 really served papers as unserved (2026-12-01 replay), so
the rule is narrow: only our own unfilled template reads as unserved, and every
other paper reads exactly as before. Before the fix, any proof of service
heading read as served; the "hard forms" below pin that, asserted True.
Every name, number and date here is invented.
"""

from __future__ import annotations

import json

import pytest
from test_drafting_served_find import CAPTION, CLIENT, DEF, THREE, Fake, matter, run, three_docs

from jobs.drafting import render, served, served_find, served_papers

BODY = (
    CAPTION + "PLAINTIFF GAMMA EXAMPLE'S RESPONSES TO SPECIAL INTERROGATORIES, SET ONE\n"
    f"PROPOUNDING PARTY: Defendant {DEF}\nRESPONDING PARTY: Plaintiff GAMMA EXAMPLE\nSET NO.: ONE\n"
    "RESPONSE TO SPECIAL INTERROGATORY NO. 1: Gamma Example.\n"
    "Dated: November 17, 2026\nKAPPA EXAMPLE LAW\nBy: ______________\nAttorneys for Plaintiff GAMMA EXAMPLE\n"
)
#: The shape of a firm's authored proof of service form (``attachments.pos``), invented wording.
POS = (
    "PROOF OF SERVICE\n"
    "I am employed in the County of `{{FILL: county where the server is employed | at service}}`. My business "
    "address is `{{FILL: firm business address | at service}}`.\n"
    "On `{{FILL: date of service | at service}}`, I served `{{FILL: the exact title of the document served | at "
    "service}}` on `{{FILL: party, as captioned | at service}}`.\n"
    "`{{FILL: method of service, by mail or by electronic transmission | at service}}`\n"
    "Executed on `{{FILL: date the server signs | at service}}`.\n"
    "`{{FILL: printed name of the person who served | at service}}`\n"
)
DOC = "**PLAINTIFF'S RESPONSES TO SPECIAL INTERROGATORIES, SET ONE**\nRESPONDING PARTY: Plaintiff GAMMA EXAMPLE\n"


def ours() -> str:
    """Our proof as the job attaches it: the record's slots filled by ``render.fill_pos``, the server's open."""
    pos, _ = render.fill_pos(POS, DOC, {}, ["1 Example Way, Exampletown"])
    return pos


def filled() -> str:
    """The same proof once the person serving completes every slot."""
    pos = ours()
    for slot, value in [
        ("county where the server is employed", "Example"),
        ("date of service", "November 18, 2026"),
        ("method of service", "BY ELECTRONIC MAIL"),
        ("date the server signs", "November 18, 2026"),
        ("printed name of the person who served", "Jane Example"),
    ]:
        start = pos.index("`{{FILL: " + slot)
        pos = pos[:start] + value + pos[pos.index("}}`", start) + 3 :]
    return pos


def test_our_proof_as_attached_is_not_service():
    pos = ours()
    assert "Example Way" in pos and "{{FILL: date of service" in pos  # fill_pos filled the record's slots only
    assert served_papers.our_blank_proof(BODY + pos)
    assert not served_papers.was_served("Resp SROGs.docx", BODY + pos)
    assert not served_papers.has_proof(BODY + pos)


@pytest.mark.parametrize(
    "slot",
    [
        "Date: {{FILL: date | at service}}",
        "{{FILL}}",
        "{{ATTORNEY: confirm the method}}",
        "Date: ____________ [ATTORNEY TO CONFIRM]",
        "Method: ____ (attorney to confirm)",
        "Signature: ____________ (left blank for staff)",
    ],
)
def test_each_form_of_our_open_slot_is_not_service(slot):
    text = BODY + "PROOF OF SERVICE\nI served the foregoing document on the parties.\n" + slot + "\n"
    assert not served_papers.was_served("Resp SROGs.docx", text)


def test_our_proof_once_filled_in_is_service():
    pos = filled()
    assert "{{" not in pos
    assert served_papers.was_served("Resp SROGs.docx", BODY + pos)
    assert served_papers.has_proof(BODY + pos)


# The forms that defeated reading execution from text (2026-12-01 replay), as
# invented text of the same shape. Main read every one as served (any proof
# heading did); they still are.
HARD = {
    "one_method_line_no_mark": "PROOF OF SERVICE\nI served the foregoing on counsel listed below.\n"
    "BY ELECTRONIC SERVICE: I caused the document to be sent to the persons at the addresses listed.\n"
    "Executed on November 3, 2026.\n",
    "mark_on_its_own_line": "PROOF OF SERVICE\nOn November 3, 2026 I served the foregoing.\n[ X ]\n"
    "BY MAIL: I enclosed the document in a sealed envelope.\n[ ]\nBY FAX\n",
    "ocr_sealed_envelope": "PROOF OF SERVICE\nI placed a true copy in a sealed envel0pe addressed as foll0ws\n"
    "Executed on 11/3/2026 at Exampletown, California.\n~:;\\ /11 ,r'- .\n",
    "date_filled_boxes_unticked_no_signer": "PROOF OF SERVICE\nDate: November 3, 2026\n"
    "[ ] BY MAIL\n[ ] BY PERSONAL SERVICE\n[ ] BY ELECTRONIC MAIL\n______________________\n",
    "firm_template_blank_method_lines": "PROOF OF SERVICE\nI served the foregoing document.\n"
    "____ BY MAIL. I caused such document to be delivered.\n____ BY FAX.\n______________________\n",
}


@pytest.mark.parametrize("key", list(HARD))
def test_every_other_proof_reads_as_before_served(key):
    text = BODY + HARD[key]
    assert not served_papers.our_blank_proof(text)
    assert served_papers.was_served("Resp SROGs.docx", text)
    assert served_papers.has_proof(text)


def test_an_executed_proof_beside_our_open_one_is_service():
    assert served_papers.was_served("Resp SROGs.docx", BODY + ours() + HARD["one_method_line_no_mark"])


def test_our_open_slot_above_the_proof_is_not_read_as_a_template():
    text = BODY.replace("Gamma Example.\n", "[ATTORNEY TO CONFIRM]\n") + HARD["one_method_line_no_mark"]
    assert served_papers.was_served("Resp SROGs.docx", text)


@pytest.mark.parametrize(
    "text, served_",
    [
        ("Dated: November 3, 2026\nKAPPA EXAMPLE LLP\nBy: ____________\nAttorneys for Plaintiff\n", True),
        ("Dated: November 3, 2026\n\nJane Example, Esq.\nAttorneys for Plaintiff\n", True),
        ("RESPONSE TO SPECIAL INTERROGATORY NO. 1: Gamma Example.\n", False),
    ],
)
def test_a_paper_with_no_proof_reads_as_before(text, served_):
    """No proof heading: the dated signature block route, unchanged from main."""
    assert served_papers.was_served("Resp SROGs.docx", text) is served_


def test_a_draft_by_name_never_is_served():
    assert not served_papers.was_served("DRAFT r.docx", BODY + filled())


def test_our_response_draft_with_our_open_proof_keeps_its_served_set_to_draft(tmp_path):
    docs = [*three_docs(), {"id": "r1", "name": "Resp SROGs.docx", "ext": ".docx", "text": BODY + ours(),
                            "created": "2026-11-17T09:00:00"}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake(THREE))
    got = [s.set_type for s in served.read(jd, [CLIENT])]
    assert got == ["special_interrogatories", "requests_for_production", "form_interrogatories"]
    row = next(r for r in json.loads((jd / served_find.REPORT).read_text())["candidates"] if r["id"] == "r1")
    assert not row["kept"] and "not served" in row["why"]


def test_the_same_draft_with_its_proof_filled_in_answers_the_set(tmp_path):
    docs = [*three_docs(), {"id": "r1", "name": "Resp SROGs.docx", "ext": ".docx", "text": BODY + filled(),
                            "created": "2026-11-17T09:00:00"}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake(THREE))
    assert [s.set_type for s in served.read(jd, [CLIENT])] == ["requests_for_production", "form_interrogatories"]
