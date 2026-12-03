"""Which form responses a change asks to change: the model's answer, held to code's checks.

Every request is a case: with the right scripted answer it names exactly
its responses (or holds, where a form number in it is left unclear); every
wrong answer (a number left out, words that are not the attorney's, a number
not on the form or not in the file, words that do not point to the number)
holds. The requests are the review's (rounds 2 to 4); every value is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from jobs.demand import deliver
from jobs.drafting.forms import catalog, revise_hook, revise_stage, revise_targets
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.revise import set_units

from test_forms_answer_stage import Door
from test_forms_revise import INCOME, _record, _reply, _run

KEYS = [
    "2.2",
    "2.5",
    "4.1",
    "6.4",
    "6.5",
    "8.1",
    "8.2",
    "8.3",
    "8.4",
    "8.5",
    "8.6",
    "8.7",
    "8.8",
    "9.1",
    "12.5",
    "17.1",
]
SIX = ("6.4", "6.5")
EIGHTS = tuple(f"8.{k}" for k in range(1, 9))
HOLD = None

#: (the request, the right answer as (number, his words) pairs, the responses it names; HOLD where code holds)
CASES: list[tuple[str, list[tuple[str, str]], tuple[str, ...] | None]] = [
    # round 4
    ("In 8.4 her rating is: 6.5", [("8.4", "8.4")], HOLD),  # 6.5 is a form number: unclear, never a guess
    ("8.4 should read: hourly rate 12.5", [("8.4", "8.4")], HOLD),
    ("In 8.4, hourly rate: 12.5", [("8.4", "8.4")], HOLD),
    ("In 6.4 add Sample Imaging; 2.5 miles from home.", [("6.4", "6.4")], ("6.4",)),
    ("In 6.4 add Sample Imaging. 6.5 of her visits were there.", [("6.4", "6.4")], HOLD),
    ("In 8.4 the rate went up to 12.5.", [("8.4", "8.4")], HOLD),
    ("Fix 8.4 for 2.2.", [("8.4", "8.4")], HOLD),
    ("In 6.4 add the clinic for 2.5 weeks of care.", [("6.4", "6.4")], ("6.4",)),
    ("In 6.4 add the clinic, seen in 2.5 weeks.", [("6.4", "6.4")], ("6.4",)),
    ("In 8.4 she earned $4,000 in 12.5 months.", [("8.4", "8.4")], ("8.4",)),
    ("Change 8.4 to 12.5", [("8.4", "8.4")], HOLD),
    ("Revise 8.4 to say 6.5 percent", [("8.4", "8.4")], ("8.4",)),
    ("In 8.4 use the figures from section 8 of her paystub.", [("8.4", "8.4")], ("8.4",)),
    ("Update 8.4 per series 2 of the bonds.", [("8.4", "8.4")], ("8.4",)),
    # round 3
    ("8.4 and 8.6 are wrong", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("Please correct the answers to 8.4 and 8.6.", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("The answers to 8.4 and 8.6 are wrong.", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("Please add Dr. Lee at Sample Imaging to the providers.", [("6.4", "the providers")], HOLD),  # every item has them
    ("Add the March ER visit.", [("6.4", "the March ER visit")], HOLD),  # no word of 6.4's own
    ("The dates are wrong throughout.", [], HOLD),
    ("Please update the wage loss answer, she earned $4,000 a month.", [("8.4", "the wage loss answer")], ("8.4",)),
    ("Delete the 9.1 answer.", [("9.1", "the 9.1 answer")], ("9.1",)),
    ("Her loss of earnings (8.4) is $4,000.", [("8.4", "(8.4)")], ("8.4",)),
    ("Can you change 8.4 to $4,000 a month and 8.6 to $12,000?", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("Can you change 8.4 to $4,000 a month and also 8.6 to $12,000?", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("In 8.4 put $4,000. In 8.6 put $12,000.", [("8.4", "In 8.4"), ("8.6", "In 8.6")], ("8.4", "8.6")),
    ("8.4: $4,000 a month", [("8.4", "8.4")], ("8.4",)),
    ("8.4 - she earned $4,000 a month", [("8.4", "8.4")], ("8.4",)),
    ("For 6.4, add Sample Imaging. Also add it to 6.5.", [("6.4", "For 6.4"), ("6.5", "to 6.5")], SIX),
    ("Please fix 6.4 and 6.5 and 8.4.", [("6.4", "6.4"), ("6.5", "6.5"), ("8.4", "8.4")], (*SIX, "8.4")),
    ("6.4, 6.5 and 8.4 need the new provider.", [("6.4", "6.4"), ("6.5", "6.5"), ("8.4", "8.4")], (*SIX, "8.4")),
    ("Please revise our responses to Form Interrogatories 6.4 and 6.5.", [("6.4", "6.4"), ("6.5", "6.5")], SIX),
    ("Please revise our responses to form rogs 6.4 and 6.5.", [("6.4", "6.4"), ("6.5", "6.5")], SIX),
    ("Revise 6.4 and 6.5 to include Sample Imaging.", [("6.4", "6.4"), ("6.5", "6.5")], SIX),
    ("Add Sample Imaging in 6.4 as well as 6.5.", [("6.4", "6.4"), ("6.5", "6.5")], SIX),
    ("In 6.4 and in 6.5, add Sample Imaging.", [("6.4", "6.4"), ("6.5", "6.5")], SIX),
    ("Please add Sample Imaging to the 6 series.", [("6.4", "the 6 series"), ("6.5", "the 6 series")], SIX),
    ("Please add Sample Imaging to all of the 6 series responses.", [(n, "all of the 6 series") for n in SIX], SIX),
    ("Update 2.5 (her address) and 8.4.", [("2.5", "2.5 (her address)"), ("8.4", "8.4")], ("2.5", "8.4")),
    ("Update 8.4, she earned 4,000 a month, worked 40 hours a week at 25.00 an hour.", [("8.4", "8.4")], ("8.4",)),
    ("In 8.4 she earned 25.50 per hour.", [("8.4", "8.4")], ("8.4",)),
    ("In 8.4 she earned 25.50/hr.", [("8.4", "8.4")], ("8.4",)),
    ("In 8.4 her hourly rate was 22.50.", [("8.4", "8.4")], ("8.4",)),
    ("In 8.3 her last day of work was 3.15.", [("8.3", "8.3")], ("8.3",)),
    ("Fix 8.7: she returned to work on 6.4.25", [("8.7", "8.7")], ("8.7",)),
    ("Fix 8.7: she returned to work on 6.4.", [("8.7", "8.7")], HOLD),  # 6.4 is a form number left unclear
    ("In 6.4 use the records Bates 2.1 to 2.5.", [("6.4", "6.4")], ("6.4",)),
    ("Per the doctor's note at page 4, in 6.5 add PT.", [("6.5", "in 6.5")], ("6.5",)),
    ("In 8.4 she earned $4,000 a month per RFA No. 3.", [("8.4", "8.4")], ("8.4",)),
    ("Update 17.1 for RFA 2 and 9.", [("17.1", "17.1")], ("17.1",)),
    ("In 2.2 her DOB is 6.1.1980", [("2.2", "2.2")], ("2.2",)),
    ("Answer 8.8 with none and 8.5 with none.", [("8.8", "8.8"), ("8.5", "8.5")], ("8.5", "8.8")),
    ("Make 8.5 none. Same for 8.6.", [("8.5", "8.5"), ("8.6", "8.6")], ("8.5", "8.6")),
    ("Change 8.4. Use $4,000.", [("8.4", "8.4")], ("8.4",)),
    ("See my notes on 8.4 and 8.6.", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("Form interrogatories 8.4 and 8.6 need updating", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("Nos. 8.4 and 8.6 need updating", [("8.4", "Nos. 8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("For 8.4 and 8.6, use $4,000", [("8.4", "8.4"), ("8.6", "8.6")], ("8.4", "8.6")),
    ("Please change the response to 6.4 subpart (a) to Sample Imaging.", [("6.4", "6.4 subpart (a)")], ("6.4",)),
    # round 2
    ("No.8.4, she earned $4,000 a month.", [("8.4", "No.8.4")], ("8.4",)),
    ("In 17.1, she now denies RFA No. 3.", [("17.1", "In 17.1")], ("17.1",)),
    ("In 8.4, see Exhibit No. 4.", [("8.4", "8.4")], ("8.4",)),
    ("In 6.4, add the records from Special Interrogatory No. 12.", [("6.4", "6.4")], ("6.4",)),
    ("In 8.4 she worked 8.5.", [("8.4", "8.4")], HOLD),
    ("In 8.4 she worked 8.5 hrs/day.", [("8.4", "8.4")], ("8.4",)),
    ("In 6.4 she rated the pain 6.5 to 8.5 out of 10.", [("6.4", "6.4")], HOLD),  # 6.5 is a form number
    ("Change 8.4's rate to 22.50.", [("8.4", "8.4")], ("8.4",)),
    ("Add the clinic in response to form interrogatory 6.4.", [("6.4", "form interrogatory 6.4")], ("6.4",)),
    ("Please revise FROG 6.4.", [("6.4", "FROG 6.4")], ("6.4",)),
    ("She returned to work on 6.4.25; fix 8.7.", [("8.7", "fix 8.7")], ("8.7",)),
    ("Remove the answer to 9.1", [("9.1", "9.1")], ("9.1",)),
    ("8.10 should say no", [("8.10", "8.10")], HOLD),
    ("The address in 2.5 is wrong", [("2.5", "2.5")], ("2.5",)),
    ("Q 8.4 should be $4,000", [("8.4", "Q 8.4")], ("8.4",)),
    ("Re 8.4: wage is $4,000", [("8.4", "Re 8.4")], ("8.4",)),
    ("Interrogatories 8.1 through 8.8 need work", [(n, "8.1 through 8.8") for n in EIGHTS], EIGHTS),
    ("She took 2.5 days off. Fix 8.4.", [("8.4", "8.4")], ("8.4",)),
    ("In 8.4 use version 2.2 of the paystub", [("8.4", "8.4")], ("8.4",)),
    ("Please fix the 8-series.", [(n, "the 8-series") for n in EIGHTS], EIGHTS),
    ("Nos. 8.4 – 8.6 need the new figures.", [(n, "Nos. 8.4 – 8.6") for n in ("8.4", "8.5", "8.6")], EIGHTS[3:6]),
]


def _aim(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    return {"targets": [{"number": n, "quote": q} for n, q in pairs]}


def _find(change: str, reply: Any) -> revise_targets.Found:
    return revise_stage.targets(change, KEYS, catalog.load(), lambda _s, _u: reply)


@pytest.mark.parametrize("change,right,want", CASES)
def test_the_right_answer_names_exactly_these_responses_or_holds(
    change: str, right: list[tuple[str, str]], want: tuple[str, ...] | None
) -> None:
    if want is HOLD:
        with pytest.raises(revise_stage.Held, match="^held_for_smd: structure_change"):
            _find(change, _aim(right))
    else:
        assert _find(change, _aim(right)).keys == want


_TOKEN = re.compile(r"(?<![\w$])(?<!\d\.)(\d{1,3}\.\d{1,2})(?!\.?\d)")
_NAMED = [(c, r) for c, r, w in CASES if w is not HOLD]


def _wrong(change: str, right: list[tuple[str, str]]) -> list[tuple[str, list[tuple[str, str]]]]:
    """Every wrong answer to a request: each the guard or a check must hold."""
    q = right[0][1]
    out = [
        ("a number not on the form", [*right, ("8.10", q)]),
        ("a number not in the file", [*right, ("4.2", q)]),
        ("words he never wrote", [(right[0][0], "words he never wrote"), *right[1:]]),
        ("words that point elsewhere", [*right, ("9.1", q)] if right[0][0] != "9.1" else [*right, ("8.1", q)]),
    ]
    left = [n for n, _q in right if n in _TOKEN.findall(change) and n != "8.4" or n in _TOKEN.findall(change)]
    out += [(f"No. {n} left out", [p for p in right if p[0] != n]) for n in left[:1]]
    out += [
        (f"No. {n} named twice over, one left out", [p for p in right if p[0] != n] or [("9.1", q)]) for n in left[1:2]
    ]
    return out


@pytest.mark.parametrize(
    "change,why,reply", [(c, why, r) for c, right in _NAMED for why, r in _wrong(c, right)], ids=lambda x: str(x)[:40]
)
def test_every_wrong_answer_holds(change: str, why: str, reply: list[tuple[str, str]]) -> None:
    with pytest.raises(revise_stage.Held, match="^held_for_smd: structure_change"):
        _find(change, _aim(reply))


#: The review of round 3 (2026-12-02): partial or wrong answers that passed every check. Each must hold.
PARTIAL = [
    # a range's inside: 8.5 is asked though he never writes it
    ("Nos. 8.4 to 8.6 need the new figures.", [("8.4", "Nos. 8.4 to 8.6"), ("8.6", "Nos. 8.4 to 8.6")]),
    ("8.4 to 8.6 need the new figures.", [("8.4", "8.4 to 8.6"), ("8.6", "8.4 to 8.6")]),
    ("Interrogatories 8.1 through 8.8 need work", [(n, "8.1 through 8.8") for n in ("8.1", "8.8")]),
    ("Redo 6.4-6.5.", [("6.4", "6.4-6.5")]),
    # a series' members: every filed 6 response is asked
    ("Please add Sample Imaging to the 6 series.", [("6.4", "the 6 series")]),
    ("Please fix the 8-series.", [(n, "the 8-series") for n in EIGHTS[:-1]]),
    ("Please add Sample Imaging to all of the 6 series responses.", [("6.5", "all of the 6 series")]),
    # another document's word near, not directly before, a response number
    ("Update the RFA answers and 8.4.", [("17.1", "RFA")]),
    ("Per RFA No. 3, fix 8.4.", []),
    ("Exhibits A and B go with 6.4.", []),
    # a value listed as a response
    ("In 8.4 she missed 6.5 weeks of work.", [("8.4", "8.4"), ("6.5", "6.5")]),
    ("In 8.4 use version 2.2 of the paystub", [("8.4", "8.4"), ("2.2", "2.2")]),
    ("In 8.4, she now denies RFA No. 2.5.", [("8.4", "8.4"), ("2.5", "2.5")]),
    ("In 6.4 use the records Bates 2.1 to 2.5.", [("6.4", "6.4"), ("2.5", "2.5")]),
    # a right number with words he never wrote, and a form number the filed file does not answer
    ("In 8.4, she earned $4,000 a month.", [("8.4", "In 8.4 she earns")]),
    ("Fix 4.2 and 8.4.", [("4.2", "4.2"), ("8.4", "8.4")]),
]


@pytest.mark.parametrize("change,reply", PARTIAL, ids=lambda x: str(x)[:40])
def test_a_partial_or_value_answer_holds(change: str, reply: list[tuple[str, str]]) -> None:
    with pytest.raises(revise_stage.Held, match="^held_for_smd: structure_change"):
        _find(change, _aim(reply))


def test_the_guard_sees_range_insides_and_series_members_in_the_file_only() -> None:
    cat = catalog.load()
    assert revise_targets.asked("8.4 to 8.6 need work", KEYS, cat) == ["8.4", "8.5", "8.6"]
    assert revise_targets.asked("Add Sample Imaging to the 6 series.", KEYS, cat) == list(SIX)
    assert revise_targets.asked("In 6.4 use the records Bates 2.1 to 2.5.", KEYS, cat) == ["6.4"]
    assert revise_targets.asked("Update the RFA answers and 8.4.", KEYS, cat) == ["8.4"]
    assert revise_targets.asked("Please update the wage loss answer.", KEYS, cat) == []  # words: the model's


@pytest.mark.parametrize("reply", [None, "8.4", {"targets": "8.4"}, {"targets": [["8.4", "8.4"]]}, {}])
def test_a_reply_not_in_the_shape_holds(reply: Any) -> None:
    with pytest.raises(revise_stage.Held, match="structure_change"):
        _find("In 8.4, she earned $4,000 a month.", reply)


def test_the_call_is_told_only_the_files_numbers_and_the_attorneys_words() -> None:
    seen: list[str] = []
    revise_stage.targets("In 8.4, she earned $4,000 a month.", KEYS, catalog.load(),
                         lambda _s, u: seen.append(u) or _aim([("8.4", "8.4")]))  # fmt: skip
    listed = re.findall(r"(?m)^(\d{1,3}\.\d{1,2}) \(", seen[0])
    assert listed == KEYS and seen[0].endswith("In 8.4, she earned $4,000 a month.")


# ---- the call in the job: priced, recorded, replayed at $0; a wrong answer files nothing ----------------------
def _job(tmp_path: Path, change: str, reply: dict[str, Any] | None, monkeypatch: Any, *writes: Any) -> Any:
    monkeypatch.setattr(set_units, "new_findings", lambda *_a: [])
    run = _run(tmp_path, change, Door(*writes), reply=reply)
    run._write = lambda n, d: (run.data / n).write_text(json.dumps(d))
    return run


def test_the_target_call_is_priced_recorded_and_replayed_at_no_cost(tmp_path: Path, monkeypatch: Any) -> None:
    run = _job(tmp_path, "In 8.4, she earned $4,000 a month.", None, monkeypatch, _reply(INCOME))
    revise_hook._revise(run, _record())
    assert len(run.doorway.aims) == 1 and run.doorway.aims[0]["system"] == revise_targets.SYSTEM
    assert json.loads((run.data / "revise-estimate.json").read_text())["characters"] > 0  # priced before the call
    saved = json.loads((run.data / revise_hook.TARGETS).read_text())
    assert saved["reply"] == {"targets": [{"number": "8.4", "quote": "8.4"}]}
    first = run.doorway
    run.doorway = Door()  # the rerun (a resume, the rehearsal) makes no call at all
    revise_hook._revise(run, _record())
    assert run.doorway.calls == [] and len(first.aims) == 1


def test_a_target_call_over_the_cap_holds_before_it_is_made(tmp_path: Path, monkeypatch: Any) -> None:
    run = _job(tmp_path, "In 8.4, she earned $4,000 a month.", None, monkeypatch)
    run.limits.cap_usd = 0.0
    with pytest.raises(DraftingFailed, match=r"^held_for_smd: over_cap: "):
        revise_hook._revise(run, _record())
    assert run.doorway.aims == []


@pytest.mark.parametrize(
    "change,reply",
    [
        ("In 8.4 the rate went up to 12.5.", _aim([("8.4", "8.4")])),  # the guard: 12.5 left unclear
        ("In 8.4, she earned $4,000 a month.", _aim([("8.4", "8.4"), ("8.6", "8.4")])),  # words point elsewhere
        ("In 8.4, she earned $4,000 a month.", _aim([("8.4", "In 8.4, she earns")])),  # not his words
        ("In 8.4, she earned $4,000 a month.", _aim([("4.2", "8.4")])),  # not in the file
        ("In 8.4, she earned $4,000 a month.", _aim([])),  # 8.4 left out
    ],
)
def test_the_job_files_nothing_on_a_wrong_answer(tmp_path: Path, monkeypatch: Any, change: str, reply: Any) -> None:
    run = _job(tmp_path, change, reply, monkeypatch)
    with pytest.raises(DraftingFailed, match=r"^held_for_smd: structure_change: "):
        revise_hook._revise(run, _record())
    assert run.doorway.calls == [] and not any(deliver.out_dir(run.data).iterdir())
