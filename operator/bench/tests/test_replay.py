"""A saved document case through the control's own checks, at no cost and as a paid run would be, on invented rows."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bench import replay, run, save
from bench.slots import load
from bench.tests import rows
from control import checklist as cl
from control.ports import Ask, Limit
from control.reasoners import REHEARSAL_ENV, InRehearsal, live
from control.tests import test_flow_joined as joined
from workrunner_adapters.firm_rules import for_lead

GOOD, BAD = rows.slot("draft").slot, rows.slot("read").slot
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ID = rows.ROW.lower()


@pytest.fixture(autouse=True)
def _invented(monkeypatch: pytest.MonkeyPatch) -> None:
    rows.use_invented_models(monkeypatch)
    monkeypatch.setattr(replay, "STEP_S", 0.0)
    monkeypatch.delenv(REHEARSAL_ENV, raising=False)
    for key in run.METERED_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "bench"


def _save(home: Path, out: Path, slot: str = GOOD, *more: str) -> Path:
    settings = rows.lay(out.parent / "settings.json", rows.SETTINGS)
    argv = ["save", str(home), "--slot", slot, "--out", str(out), "--settings", str(settings), *more]
    assert save.main(argv) == 0
    return out / ID


def _run(out: Path, how: run.How = rows.HOW, klass: str | None = "control") -> run.Line:
    lines, _total = run.bench(load(), out, how, klass, ID)
    assert len(lines) == 1
    return lines[0]


def test_a_delivered_result_is_found_ready_again_at_no_cost(tmp_path: Path, out: Path) -> None:
    _save(rows.control_row(tmp_path), out)
    line = _run(out)
    assert (line.klass, line.verdict, line.reason) == ("control", "pass", "")
    assert _run(out, klass=None) == line
    lines, total = run.bench(load(), out, rows.HOW, "control")
    assert total == 1 + sum(s.klass == "control" for s in load()) and lines.count(line) == 1


def test_a_question_with_no_saved_answer_is_not_asked_and_the_rest_is_judged(tmp_path: Path, out: Path) -> None:
    folder = _save(rows.control_row(tmp_path), out)
    held = json.loads((folder / "answers.json").read_text())
    last = next(a for a in held["answers"] if a["step"] == replay.SUPERVISOR)
    held["answers"].remove(last)
    rows.lay(folder / "answers.json", held)
    line = _run(out)
    assert (line.verdict, line.reason) == ("partial", "not_shown:no_saved_answer=supervisor")
    rows.lay(folder / "answers.json", {})
    line = _run(out)
    gone = _gone(line)["no_saved_answer"]
    assert (
        line.verdict == "partial"
        and "supervisor" in gone
        and len(gone) > 2
        and gone < READ_BY_A_READER | {"supervisor"}
    )


def _gone(line: run.Line) -> dict[str, set[str]]:
    """Each check that was not run, by why, off the end of a line."""
    said = line.reason.partition("not_shown:")[2]
    return {why: set(some.split(",")) for why, _, some in (part.partition("=") for part in said.split(";")) if why}


READ_BY_A_READER = {p.id for p in cl.load().properties if p.check == cl.REASONING}


def test_a_good_result_the_control_would_send_back_fails_by_its_property(tmp_path: Path, out: Path) -> None:
    _save(rows.control_row(tmp_path, *joined.WRONG_FACT), out)
    line = _run(out)
    assert line.verdict == "fail" and line.reason == f"send_back:{joined.row('fa' + 'cts').id}:checker"


def _bad(tmp_path: Path, out: Path, *paras: str, read: Any = joined.nothing, more: tuple[str, ...] = ()) -> run.Line:
    home = rows.control_row(tmp_path, *paras, read=read, read_anyway=True)
    _save(home, out, BAD, "--known-bad", "wrong_day", *more)
    return _run(out)


def test_a_known_bad_the_checklist_catches_says_who_missed_it(tmp_path: Path, out: Path) -> None:
    line = _bad(tmp_path, out, *joined.WRONG_FACT)
    assert (line.verdict, line.reason) == ("pass", "caught_by:checklist;missed_by:supervisor")


def test_a_known_bad_only_the_supervisor_catches(tmp_path: Path, out: Path) -> None:
    line = _bad(tmp_path, out, *joined.LETTER, read=joined.wrong("for $90.00", kind="inconsistent"))
    assert (line.verdict, line.reason) == ("pass", "caught_by:supervisor;missed_by:checklist")


def test_a_known_bad_nobody_catches_is_a_failure_that_names_both(tmp_path: Path, out: Path, capsys: Any) -> None:
    line = _bad(tmp_path, out, *joined.LETTER)
    assert str(line) == f"CASE {ID} {BAD} control fail missed_by:checklist,supervisor"
    argv = ["run", "--cases-dir", str(out), "--class", "control", "--case", ID]
    capsys.readouterr()
    assert run.main(argv) == 1 and capsys.readouterr().out.endswith("BENCH 0/1\n")


def test_a_known_bad_caught_on_another_property_than_its_own_fails(tmp_path: Path, out: Path) -> None:
    own = joined.row("attachment" + "_statements").id
    line = _bad(tmp_path, out, *joined.WRONG_FACT, more=("--property", own))
    assert line.verdict == "fail" and line.reason.startswith("expected_1_not_caught;caught_by:checklist")


# -- the paid read ---------------------------------------------------------------------------------------------


def _old(tmp_path: Path, out: Path) -> Path:
    home = rows.old_row(tmp_path)
    lines = tmp_path / "made" / "homes" / rows.ROW / "inputs" / "profile.json"
    mail = rows.lay(tmp_path / "mail.json", rows.MAIL)
    return _save(home, out, GOOD, "--mail", str(mail), "--profile", str(lines))


def test_a_paid_read_keeps_its_answers_and_the_next_run_costs_nothing(tmp_path: Path, out: Path) -> None:
    folder = _old(tmp_path, out)
    assert set(_gone(_run(out))) == {"no_saved_answer"}
    line = _run(out, rows.PAID, "read")
    assert (line.klass, line.verdict, line.reason) == ("read", "pass", "")
    assert json.loads((folder / "case.json").read_text())["class"] == "control"
    assert _run(out).verdict == "pass"


def _plain_old(tmp_path: Path, out: Path, change: Any = lambda _home: None, slot: str = GOOD, *more: str) -> Path:
    """The old route's row as it stands on the workspace, with nothing handed in."""
    home = rows.old_row(tmp_path)
    change(home)
    return _save(home, out, slot, *more)


def test_with_no_request_text_what_does_not_need_it_is_judged(tmp_path: Path, out: Path) -> None:
    folder = _plain_old(tmp_path, out)
    assert json.loads((folder / "case.json").read_text())["gaps"] == ["request_text"]
    line = _run(out)
    gone = _gone(line)
    assert line.verdict == "partial" and set(gone) == {"request_text", "no_saved_answer"}
    assert "supervisor" in gone["request_text"] and joined.row("fa" + "cts").id in gone["request_text"]
    assert gone["no_saved_answer"] < READ_BY_A_READER
    assert _run(out, rows.PAID, "read").verdict == "partial"
    assert set(_gone(_run(out))) == {"request_text"}  # what could be asked was, and is kept


def _another(home: Path) -> None:
    shelf = home / "library" / "letters" / "examples"
    (shelf / "two.docx").write_bytes((shelf / "one.docx").read_bytes())


def _half_a_rulebook(home: Path) -> None:
    rows.lay(home / "library" / "letters" / "rules.txt", for_lead("letters", {"wording": b"{"}, None, None)[0])


def _made_folder(home: Path) -> None:
    filed = home / "finish" / "finish-filed.json"
    said = json.loads(filed.read_text())
    said["0"]["folder_id"] = "letters-made-by-the-filing"
    rows.lay(filed, said)


def _no_folder(home: Path) -> None:
    filed = home / "finish" / "finish-filed.json"
    said = json.loads(filed.read_text())
    said["0"]["folder_id"] = ""
    rows.lay(filed, said)


def _short_list(home: Path) -> None:
    (home / "case-files" / "listing.json").unlink()


def _names_another(home: Path) -> None:
    sent = home / "finish" / "record-sent.json"
    said = json.loads(sent.read_text())
    rows.lay(sent, said | {"files": [*said["files"], {"file_id": "x9", "name": "old.docx", "sha256": "0" * 64}]})


@pytest.mark.parametrize(
    ("change", "why", "supervised"),
    [
        (_another, "starting_example", True),
        (_half_a_rulebook, "profile_lines", False),
        (_no_folder, "folder_path", False),
        (_short_list, "no_saved_read", False),
        (_names_another, "reply_names_a_file_filed_before", False),
    ],
)
def test_what_a_case_lacks_stops_only_the_checks_that_read_it(
    tmp_path: Path, out: Path, change: Any, why: str, supervised: bool
) -> None:
    mail = rows.lay(tmp_path / "mail.json", rows.MAIL)
    _plain_old(tmp_path, out, change, GOOD, "--mail", str(mail))
    line = _run(out)
    gone = _gone(line)
    assert line.verdict == "partial" and gone[why], line
    assert supervised == ("supervisor" in gone["no_saved_answer"])
    if supervised:
        assert len(gone[why]) == 1 and _run(out, rows.PAID, "read").reason == f"not_shown:{why}={min(gone[why])}"


def test_a_folder_the_filing_made_is_a_fact_by_its_id(tmp_path: Path, out: Path) -> None:
    mail = rows.lay(tmp_path / "mail.json", rows.MAIL)
    folder = _plain_old(tmp_path, out, _made_folder, GOOD, "--mail", str(mail))
    raw = json.loads((folder / "case.json").read_text())
    assert (raw["gaps"], raw["sources"]["folders_known_by_id_alone"]) == ([], 1)
    line = _run(out, rows.PAID, "read")
    assert (line.verdict, line.reason) == ("pass", "")


def test_a_known_bad_is_caught_by_what_could_be_run_and_never_cleared_by_it(tmp_path: Path, out: Path) -> None:
    bad = ("--known-bad", "wrong_day")
    _plain_old(tmp_path, out, lambda _home: None, BAD, *bad)
    line = _run(out)
    assert line.verdict == "void" and line.reason.startswith("missed_by:checklist;not_shown:")
    again_ = tmp_path / "again"
    _plain_old(
        again_, again_ / "bench", lambda home: rows.lay(home / "finish" / "record-sent.json", _silent(home)), BAD, *bad
    )
    line = _run(again_ / "bench")
    assert line.verdict == "pass" and line.reason.startswith("caught_by:checklist;not_shown:")


def _silent(home: Path) -> dict[str, Any]:
    """The reply that went out, saying nothing of what was filed."""
    return json.loads((home / "finish" / "record-sent.json").read_text()) | {"message": "Done."}


@pytest.mark.parametrize("less", [{"paid": False}, {"account": None}, {"account": "client-key"}, {"reasoner": None}])
def test_a_read_with_anything_missing_is_not_paid_for(tmp_path: Path, out: Path, less: dict[str, Any]) -> None:
    _old(tmp_path, out)
    assert _run(out, replace(rows.PAID, **less), "read").reason == "needs_paid_account_and_reasoner"


@pytest.mark.parametrize("key", run.METERED_KEYS)
def test_a_read_is_not_paid_for_with_a_metered_key_at_hand(
    tmp_path: Path, out: Path, monkeypatch: Any, key: str
) -> None:
    _old(tmp_path, out)
    monkeypatch.setenv(key, "invented")
    assert _run(out, rows.PAID, "read").verdict == "void"


# -- nothing is paid for by mistake ----------------------------------------------------------------------------

SAID: list[Any] = []


def starts_a_live_reader(_ports: Any, store: Path) -> None:
    """A control whose own reader is the live one."""

    def launch(*_a: Any, **_k: Any) -> Any:
        SAID.append("launched")

    ask = Ask("supervisor", "a1", [], store.parent, "supervisor/1", Limit(1.0, 60, 1), "first")
    reader: Any = live.Live({"first": "none"}, launch)
    try:
        reader.start(ask)
    except InRehearsal:
        SAID.append(os.environ.get(REHEARSAL_ENV))
        raise


@pytest.mark.parametrize("more", [["--class", "control"], []])
def test_a_live_reader_refuses_in_a_run_of_the_bench(more: list[str], capsys: Any) -> None:
    SAID.clear()
    argv = ["run", "--cases-dir", str(FIXTURES), "--entry", f"{__name__}:starts_a_live_reader", *more]
    assert run.main(argv) == 1
    assert "raised:InRehearsal" in capsys.readouterr().out
    assert set(SAID) == {"bench"} and REHEARSAL_ENV not in os.environ


def test_only_a_paid_read_is_no_rehearsal() -> None:
    seen = []
    for how, klass in ((rows.PAID, "read"), (rows.PAID, "control"), (rows.PAID, None), (rows.HOW, "read")):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(run, "_bench", lambda *_a: seen.append(REHEARSAL_ENV in os.environ))
            run.bench([], None, how, klass)
    assert seen == [False, True, True, True]


@pytest.mark.parametrize("more", [["--paid"], ["--paid", "--account", "b"], ["--paid", "--class", "read"]])
def test_the_paid_flag_needs_the_rest(more: list[str]) -> None:
    with pytest.raises(SystemExit):
        run.main(["run", *more])
