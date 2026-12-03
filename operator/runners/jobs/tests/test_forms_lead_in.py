"""The line that opens a form interrogatory answer is the firm's, and code picks it.

A firm may state ``lead_in`` (no objection before the answer) and
``lead_in_after_objection`` (an objection before it). Neither stated, the body
is what it always was. Every value here is invented.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import docx
import pytest

from jobs.drafting.forms import answer_render, answer_stage, catalog, checks, policy, revise_stage
from jobs.drafting.forms.answers import Answer, Cite, Item, Value
from jobs.drafting.forms.render_body import FormPolicy, PolicyError, policy_from_mapping, render, to_markdown

from test_forms_answer_stage import POLICY, Door
from test_forms_revise import CHECKED, INCOME, _delivered, _filed, _inp, _reply

AFTER = "Without waiving said objection, responding party responds as follows:"
PLAIN_LEAD = "Responding party states:"
OBJECTION = "Responding party objects that this interrogatory is vague as to an invented term."
BARE = "Responding party responds as follows."


def _form(**lead: str) -> FormPolicy:
    raw = {k: POLICY[k] for k in ("sentences", "per_number", "label", "response_label")}
    return policy_from_mapping({**raw, **lead})


def _answers() -> tuple[Answer, ...]:
    v = Value("June 1, 1980", (Cite("records-a.pdf", 4, "born on June 1, 1980"),))
    return (Answer("2.2", "answered", (Item(None, {"": v}),)), Answer("8.1", "none"))


# ---- the default: nothing stated, nothing written ----------------------------------------------------------
def test_a_firm_with_no_lead_in_rule_gets_the_body_it_always_got() -> None:
    cat = catalog.load()
    md = to_markdown(render(("2.2", "8.1"), _answers(), _form(), cat))
    assert "**RESPONSE TO FORM INTERROGATORY NO. 2.2:**\n\nJune 1, 1980\n\n" in md
    assert md.endswith("**RESPONSE TO FORM INTERROGATORY NO. 8.1:**\n\nNo.\n")
    assert md == to_markdown(render(("2.2", "8.1"), _answers(), _form(), cat, objected=("2.2", "8.1")))
    assert FormPolicy({"none": "No."}).lead(True) == FormPolicy({"none": "No."}).lead(False) == ""


def test_the_policy_reads_the_two_optional_keys_and_refuses_a_bad_one() -> None:
    pol = policy.load_policy({policy.KEY: {**copy.deepcopy(POLICY), "lead_in_after_objection": AFTER}})
    assert (pol.form.lead_in, pol.form.lead_in_after_objection) == ("", AFTER)
    assert policy.validate({**copy.deepcopy(POLICY), "lead_in": "one\ntwo"})
    assert policy.validate({**copy.deepcopy(POLICY), "lead_ins": AFTER})  # closed key set
    with pytest.raises(PolicyError):
        _form(lead_in="")


# ---- code picks the line ----------------------------------------------------------------------------------
def test_code_opens_an_objected_answer_with_the_firms_after_objection_line() -> None:
    cat = catalog.load()
    form = _form(lead_in=PLAIN_LEAD, lead_in_after_objection=AFTER)
    blocks = render(("2.2", "8.1"), _answers(), form, cat, objected=("8.1",))
    leads = {b.number: b.text for b in blocks if b.role == "lead_in"}
    assert leads == {"2.2": PLAIN_LEAD, "8.1": AFTER}
    md = to_markdown(blocks)
    assert checks.check(md, ("2.2", "8.1"), _answers(), form, cat, ("8.1",)) == []
    wrong = checks.check(md, ("2.2", "8.1"), _answers(), form, cat)  # 8.1 carries no objection after all
    assert [(f.number, f.code) for f in wrong] == [("8.1", "lead_in")]


def test_a_first_draft_carries_no_objection_so_a_firm_with_only_the_after_line_gets_none() -> None:
    cat = catalog.load()
    form = _form(lead_in_after_objection=AFTER)
    assert not [b for b in render(("2.2", "8.1"), _answers(), form, cat) if b.role == "lead_in"]
    pol = policy.load_policy({policy.KEY: {**copy.deepcopy(POLICY), "lead_in": PLAIN_LEAD}})
    body = answer_render.body(_answers(), ("2.2", "8.1"), pol, answer_stage.effective_form(pol, _inp()), cat)
    assert body.count(PLAIN_LEAD) == 2 and BARE not in body


def test_the_review_reads_a_lead_in_as_no_item() -> None:
    cat = catalog.load()
    v = Value("Example Clinic, 100 Sample Way", (Cite("records-a.pdf", 1, "Example Clinic, 100 Sample Way"),))
    a = (Answer("6.4", "answered", (Item("Example Clinic", {"a": v}),)),)
    md = to_markdown(render(("6.4",), a, _form(lead_in_after_objection=AFTER), cat, objected=("6.4",)))
    assert AFTER in md and checks.structure(md, ("6.4",), cat) == []
    assert checks.is_lead_in(BARE) and checks.is_lead_in(AFTER) and not checks.is_lead_in(OBJECTION)


# ---- a changed response in the filed file -----------------------------------------------------------------
def _objected_filed(path: Path) -> Path:
    """The delivered file, then the office objected to 8.4 and typed the bare lead-in."""
    _filed(path)
    doc = docx.Document(str(path))
    paras = doc.paragraphs
    at = next(k for k, p in enumerate(paras) if p.text == "RESPONSE TO FORM INTERROGATORY NO. 8.4:")
    paras[at + 1].insert_paragraph_before(OBJECTION)
    paras[at + 1].insert_paragraph_before(BARE)
    doc.save(str(path))
    return path


def _pol(**lead: str) -> Any:
    return policy.load_policy({policy.KEY: {**copy.deepcopy(POLICY), **lead}})


def _change(src: Path, pol: Any, door: Door) -> tuple[revise_stage.Filed, revise_stage.Revised]:
    cat = catalog.load()
    filed = revise_stage.read_filed(src)
    change = "In 8.4, she earned $4,000 a month."
    found = revise_stage.targets(
        change, filed.responses.keys, cat, lambda _s, _u: {"targets": [{"number": "8.4", "quote": "In 8.4"}]}
    )
    write = lambda s, u, n, st: answer_stage.write_once(door, "m", s, u, n, cat, st)  # noqa: E731
    return filed, revise_stage.revise(filed, _delivered(), change, _inp(), pol, write, cat, found.keys, found=found)


def test_a_changed_objected_answer_opens_with_the_firms_line_and_keeps_the_objection(tmp_path: Path) -> None:
    src = _objected_filed(tmp_path / "filed.docx")
    filed, got = _change(src, _pol(lead_in_after_objection=AFTER), Door(_reply(INCOME)))
    assert filed.objected("8.4") and filed.lines("8.4") == [BARE, "No."]
    assert got.changed == {"8.4": [AFTER, "$4,000 per month"]}  # the bare lead-in is the firm's line now
    out = tmp_path / "out.docx"
    revise_stage.place(filed, src, got.changed).save(out)
    texts = [p.text for p in docx.Document(str(out)).paragraphs]
    at = texts.index("RESPONSE TO FORM INTERROGATORY NO. 8.4:")
    assert texts[at + 1 : at + 4] == [OBJECTION, AFTER, "$4,000 per month"]
    back = revise_stage.read_filed(out)
    assert back.responses.by_key()["8.4"].objections == (OBJECTION,)
    assert [n for n in CHECKED if n != "8.4" and back.lines(n) != filed.lines(n)] == []


def test_with_no_lead_in_rule_a_changed_answer_keeps_the_offices_own_lead_in(tmp_path: Path) -> None:
    src = _objected_filed(tmp_path / "filed.docx")
    door = Door(_reply(INCOME))
    filed, got = _change(src, _pol(), door)
    assert len(door.calls) == 1 and got.changed == {"8.4": [BARE, "$4,000 per month"]}
    out = tmp_path / "out.docx"
    revise_stage.place(filed, src, got.changed).save(out)
    assert revise_stage.read_filed(out).responses.by_key()["8.4"].objections == (OBJECTION,)
