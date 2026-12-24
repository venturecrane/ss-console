"""The bench tells a right control from a wrong one, on invented cases, and proves nothing it did not see."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench import judge
from bench.case import CaseRefused, load_case
from bench.run import How, bench, main
from bench.slots import load

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FAKES = "bench.tests.fakes"
TWO, UNANSWERED = "two-emails", "closed-unanswered"


def _run(case: str, control: str, cases: Path = FIXTURES) -> tuple[str, str]:
    lines, total = bench(load(), cases, How(f"{FAKES}:{control}", FAKES), only=case)
    assert total == len(lines) == 1
    return lines[0].verdict, lines[0].reason


@pytest.mark.parametrize("case", [TWO, UNANSWERED])
def test_a_right_control_passes(case: str) -> None:
    assert _run(case, "right") == ("pass", "")


@pytest.mark.parametrize(
    ("case", "control", "said"),
    [
        (TWO, "a_record_per_email", "records_2_not_1"),
        (TWO, "files_elsewhere", "filed_elsewhere_or_other_bytes"),
        (TWO, "acts_twice", "filings_2_not_1"),
        (UNANSWERED, "closes_unanswered", "replies_0_not_1"),
        (UNANSWERED, "says_it_replied", "the_record_and_the_mailbox_disagree"),
        (UNANSWERED, "never_finishes", "closed_None_not_delivered"),
        (UNANSWERED, "raises", "raised:KeyError"),
    ],
)
def test_a_wrong_control_fails(case: str, control: str, said: str) -> None:
    verdict, reason = _run(case, control)
    assert verdict == "fail" and said in reason.split(",")


def _changed(tmp_path: Path, slot: str, expect: dict, **case: object) -> str:
    """The two-emails case moved to another slot, expecting more."""
    folder = tmp_path / "another"
    shutil.copytree(FIXTURES / TWO, folder)
    raw = json.loads((folder / "case.json").read_text())
    raw |= {"case": folder.name, "slot": slot, "expect": raw["expect"] | expect, **case}
    (folder / "case.json").write_text(json.dumps(raw))
    return folder.name


@pytest.mark.parametrize(("control", "said"), [("right", ("pass", "")), ("burns_a_retake", ("fail", "passes_2_not_1"))])
def test_the_seats_own_downtime_burns_no_retake(tmp_path: Path, control: str, said: tuple[str, str]) -> None:
    expect = {"passes": 1, "seat_down_min": 50}
    case = _changed(tmp_path, "seat-down-then-back", expect, seat_down_from="2031-03-04T17:06:00Z")
    assert _run(case, control, tmp_path) == said


def test_a_request_that_must_stay_owed_fails_when_it_closes(tmp_path: Path) -> None:
    folder = _changed(tmp_path, "a-wait-runs-out", {"closed": None, "filings": [], "replies": 0})
    verdict, reason = _run(folder, "never_finishes", tmp_path)
    assert (verdict, reason) == ("fail", "the_workspace_never_held_it")
    assert "closed_delivered_not_None" in _run(folder, "right", tmp_path)[1]


@pytest.mark.parametrize(("follows", "why"), [("r1", ""), (None, "linked_0_not_1")])
def test_a_following_record_names_the_one_it_follows(follows: str | None, why: str) -> None:
    held = [SimpleNamespace(id="r1", follows=None), SimpleNamespace(id="r2", follows=follows)]
    assert ",".join(judge._counts({"linked": 1}, held, None, Path())) == why


def test_what_the_case_did_not_save_is_void_even_when_the_control_hides_it() -> None:
    assert _run(TWO, "asks_what_was_not_saved") == ("void", "no_saved_answer:any step:some-other-ask")


def test_a_control_that_is_not_there_is_void_not_passed() -> None:
    assert _run(TWO, "no_such_control") == ("void", f"not_there:{FAKES}:no_such_control")


def test_the_score_is_out_of_every_slot(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["run", "--cases-dir", str(FIXTURES), "--entry", f"{FAKES}:right", "--read-api", FAKES]
    assert main(argv) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == f"BENCH 2/{len(load())}"
    assert len(out) == len(load()) + 1
    assert f"CASE {TWO} two-emails-minutes-apart control pass" in out
    assert sum(" unfilled " in line for line in out) == len(load()) - len(list(FIXTURES.glob("*/case.json")))


def test_every_slot_of_the_control_is_filled_and_passes() -> None:
    lines, total = bench(load(), FIXTURES, How(), klass="control")
    assert [str(line) for line in lines if line.verdict != "pass"] == [] and total == len(lines)


def test_two_cases_for_one_slot_prove_nothing(tmp_path: Path) -> None:
    for name in (TWO, "two-emails-again"):
        shutil.copytree(FIXTURES / TWO, tmp_path / name)
    raw = json.loads((tmp_path / "two-emails-again" / "case.json").read_text())
    (tmp_path / "two-emails-again" / "case.json").write_text(json.dumps(raw | {"case": "two-emails-again"}))
    lines, total = bench(load(), tmp_path, How(f"{FAKES}:right", FAKES), klass="control")
    assert [line.verdict for line in lines].count("void") == 2 and total == len(lines) - 1


# -- a known-bad result, read ------------------------------------------------------------------------------------------


def _read_case(tmp_path: Path) -> Path:
    """The two-emails papers as a read case that must be caught on an invented property."""
    folder = tmp_path / "bad-paper"
    shutil.copytree(FIXTURES / TWO, folder)
    raw = json.loads((folder / "case.json").read_text())
    slot = next(s for s in load() if s.klass == "read")
    expect = [{"property": "invented_property", "outcome_in": ["send_back", "hold"], "by_in": ["checker"]}]
    raw |= {"case": folder.name, "slot": slot.slot, "class": "read", "expect": expect}
    raw["stub"] |= {"lead_result": None, "verdicts": None}
    (folder / "case.json").write_text(json.dumps(raw))
    return folder


@pytest.mark.parametrize(
    ("outcome", "by", "why"),
    [
        ("send_back", "checker", ""),
        ("pass", "checker", "expected_1_not_caught"),
        ("not_verified", "checker", "expected_1_not_caught"),
        ("hold", "code", "expected_1_not_caught"),
    ],
)
def test_a_read_case_passes_only_when_the_defect_is_caught(tmp_path: Path, outcome: str, by: str, why: str) -> None:
    case = load_case(_read_case(tmp_path), {s.slot: s for s in load()})
    said = {"property": "invented_property", "item": "", "outcome": outcome, "by": by, "round": 1, "evidence": ""}
    path = tmp_path / "home" / judge.OUTCOME
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"sha256": [case.stub_files[0][1]], "properties": [said]}))
    assert judge.reading(case, {"invented_property"}, tmp_path / "home", [], []) == why
    path.write_text(json.dumps({"sha256": [], "properties": [said]}))
    assert "it_read_other_bytes" in judge.reading(case, {"invented_property"}, tmp_path / "home", [], [])
    with pytest.raises(CaseRefused, match="no_such_property"):
        judge.reading(case, {"another_property"}, tmp_path / "home", [], [])


def test_a_read_case_is_void_without_the_live_reasoner(tmp_path: Path) -> None:
    _read_case(tmp_path)
    assert _run("bad-paper", "right", tmp_path) == ("void", "needs_the_live_reasoner")
