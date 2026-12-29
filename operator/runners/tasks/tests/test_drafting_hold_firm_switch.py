"""Whether a held set is told to the firm (``served_holds.TELL_FIRM``, 2026-12-02).

Off (the default until the owner decides): the other sets deliver with the
delivery lines only; a held set says nothing in the reply or the attorney
notes, and stays on SMD's owed list (``task_notes.owed_sets``) and in the
finder's report. On: today's lines. Every name and number here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path


from test_drafting_served_find import CLIENT

from tasks.drafting import served, served_holds as holds


def test_off_by_default_until_the_owner_decides() -> None:
    assert holds.TELL_FIRM is False


def test_off_a_form_set_held_at_the_read_stage_says_nothing_to_the_firm(tmp_path: Path) -> None:
    """2026-12-02 review: a form set whose box read could not be confirmed is held
    at the read stage (``read_stage._hold``). It names why like every other hold,
    so with the switch off the firm reads no line for it; SMD's list still has it.
    FALSIFIER: ``_hold`` writes no ``held`` key and the reply still says
    "being prepared by us" for the form set."""
    from tasks.drafting.forms import read_stage
    from tasks.drafting.outcome import DraftingFailed

    jd = tmp_path / "job"
    jd.mkdir()
    party = "Delta Example Corporation"
    form = {"set_type": "form_interrogatories", "set_number": 1, "propounding_party": party,
            "responding_party": CLIENT, "request_count": 3, "drafted_by": "operator",
            "source": "form.pdf"}  # fmt: skip
    rfp_set = {"set_type": "requests_for_production", "set_number": 1, "propounding_party": party,
               "responding_party": CLIENT, "request_count": 1, "request_text": "REQUEST NO. 1: Example request 1.",
               "drafted_by": "operator"}  # fmt: skip
    (jd / served.FILE).write_text(json.dumps({"sets": [form, rfp_set]}))
    failed = DraftingFailed("form_unconfirmed: no read could confirm the boxes")
    read_stage._settle(jd, [(0, failed)], lambda _m: None)
    got = served.read(jd, [CLIENT])
    assert got[0].held and got[0].drafted_by == "smd"
    plan = served.plan_units(got)
    rows = served.outcomes(got, plan, {p["key"]: "Responses.docx" for p in plan})
    assert served.reply_lines(rows) == ['Responses to Requests for Production, Set One: filed as "Responses.docx".']
    assert [r["set"] for r in rows if r.get(served.FIRM) is False] == ["Responses to Form Interrogatories, Set One"]
