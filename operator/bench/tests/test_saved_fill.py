"""What delivery took out of an old row, read again from what its workspace kept of it, on invented rows."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from bench import save
from bench import saved_fill as fill
from bench import saved_row as sr
from bench.tests import rows
from workrunner_adapters.firm_rules import for_lead

SID = "0a1b2c3d-0000-4000-8000-000000000001"
KEY = "abc:7"
SAID = "From: bell@yard.example\nReceived: 2030-01-02T09:00:00Z\nSubject: Gate\n\nPlease draft the letter.\n"


# -- the profile lines -----------------------------------------------------------------------------------------


def _rule(i: str, text: str, kinds: list[str], **more: str) -> dict[str, Any]:
    return {"rule_id": i, "text": text, "wording": text, "doc_kinds": kinds, **more}


WORDING = [
    _rule("r1", "Name the gate in full.", ["letters"]),
    _rule("r2", "Sign as Pat.", ["letters"], attorney="Pat Bell", stated_on="2030-01-01"),
    _rule("r3", "Number every line.", ["memos"]),
]
LAYOUT = [
    {"rule_id": "r4", "doc_classes": ["letters"], "compiled": [{"text": "Wide margins."}, {"text": "One space."}]}
]


def _rules(home: Path, kind: str, wording: Any = WORDING, layout: Any = LAYOUT) -> None:
    stores = {n: json.dumps({"rules": r}).encode() for n, r in (("wording", wording), ("layout", layout))}
    rows.lay(home / "library" / kind / "rules.txt", for_lead(kind, stores, "Pat Bell", None)[0])


def _lines(home: Path) -> Any:
    return fill.profile(sr.take(home, None))


def test_a_kinds_own_rules_are_its_profile_lines_and_no_others(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    _rules(home, "letters")
    lines = _lines(home)
    assert [(ln["number"], ln["text"], ln["person"], ln["stated_on"]) for ln in lines] == [
        (1, "Name the gate in full.", None, ""),
        (2, "Sign as Pat. (stated 2030-01-01)", "Pat Bell", "2030-01-01"),
        (3, "Wide margins. One space.", None, ""),
    ]
    assert len({ln["entry_id"] for ln in lines}) == 3


def test_a_rule_laid_with_two_kinds_is_one_line(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    both = [_rule("r1", "Name the gate in full.", ["letters", "memos"]), WORDING[2]]
    _rules(home, "letters", both, [])
    _rules(home, "memos", both, [])
    assert [(ln["number"], ln["text"]) for ln in _lines(home)] == [
        (1, "Name the gate in full."),
        (2, "Number every line."),
    ]


def test_a_rule_nobody_can_say_whose_it_is_leaves_the_lines_unknown(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    stores = {"wording": b"{", "layout": json.dumps({"rules": LAYOUT}).encode()}
    rows.lay(home / "library" / "letters" / "rules.txt", for_lead("letters", stores, "Pat Bell", None)[0])
    assert _lines(home) is None


@pytest.mark.parametrize("laid", [True, False])
def test_no_rule_laid_is_a_fact_and_not_a_gap(tmp_path: Path, laid: bool) -> None:
    home = rows.old_row(tmp_path)
    if laid:
        _rules(home, "letters", [WORDING[2]], [])
    else:
        (home / "library" / "letters" / "rules.txt").unlink()
    assert _lines(home) == []


# -- the request -----------------------------------------------------------------------------------------------


def _read(path: Path, text: str, first: int = 1, there: int | None = None) -> str:
    n = len(text.split("\n"))
    file = {"filePath": str(path), "content": text, "startLine": first, "numLines": n, "totalLines": there or n}
    return json.dumps({"type": "user", "toolUseResult": {"type": "text", "file": file}})


def _session(root: Path, *lines: str, sub: str = "", zipped: bool = False) -> list[str]:
    """What ``save`` is told, once the lead's folder and its session are laid."""
    rows.lay(root / "monitor" / f"lead-{KEY}" / "sid", f"{SID}\n")
    at = root / "sessions" / "a-project" / f"{SID}{sub}.jsonl"
    text = "\n".join(["not json", '{"filePath": 1}', *lines])
    if zipped:
        rows.put(at.with_name(f"{at.name}.gz"), gzip.compress(text.encode()))
    else:
        rows.lay(at, text)
    return ["--monitor", str(root / "monitor"), "--sessions", str(root / "sessions")]


def _saved(home: Path, root: Path, *more: str) -> tuple[dict[str, Any], Path]:
    out, settings = root / "bench", rows.lay(root / "settings.json", rows.SETTINGS)
    rows.lay(home / "conversation", "ABC:7\n".lower())
    slot = rows.slot("draft").slot
    assert save.main(["save", str(home), "--slot", slot, "--out", str(out), "--settings", str(settings), *more]) == 0
    folder = out / rows.ROW.lower()
    return json.loads((folder / "case.json").read_text()), folder


@pytest.mark.parametrize("where", [{}, {"zipped": True}, {"sub": "/subagents/agent-1"}])
def test_the_request_is_read_from_its_leads_own_session(tmp_path: Path, capsys: Any, where: dict[str, Any]) -> None:
    home = rows.old_row(tmp_path)
    shown = [_read(home / sr.REQUEST, SAID), _read(home / sr.THREAD, "\n")]
    raw, folder = _saved(home, tmp_path, *_session(tmp_path, *shown, **where))
    assert (raw["gaps"], raw["sources"]["request_text"]) == ([], "lead_session")
    assert (folder / "home" / sr.REQUEST).read_text() == SAID
    assert json.loads((folder / "mail.json").read_text())["request"]["sender"] == "bell@yard.example"
    said = capsys.readouterr().out
    assert "request=lead_session" in said and "bell" not in said


def test_half_a_request_or_another_rows_is_not_taken(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    other = home.parent / "01J8ZQ4M7T9V2XKCB5D3GHN6PZ"
    whole, thread = _read(home / sr.REQUEST, SAID), _read(home / sr.THREAD, "\n")
    for n, shown in enumerate((
        [whole],
        [thread],
        [_read(home / sr.REQUEST, SAID, there=900), thread],
        [_read(home / sr.REQUEST, SAID, first=2), thread],
        [_read(other / sr.REQUEST, SAID), thread],
    )):  # fmt: skip
        root = tmp_path / str(n)
        raw, folder = _saved(home, root, *_session(root, *shown))
        assert raw["gaps"] == ["request_text"] and not (folder / "home" / sr.REQUEST).exists()
        assert raw["sources"]["request_recovery"] == fill.NOT_WHOLE


def _shell(command: str, out: str, n: int = 1, **more: Any) -> tuple[str, str]:
    """A command of the lead's, and what it printed."""
    use = {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": command}}
    back = {"type": "tool_result", "tool_use_id": f"t{n}", "content": out}
    result = {"stdout": out, "stderr": "", "interrupted": False, **more}
    return (
        json.dumps({"type": "assistant", "message": {"content": [use]}}),
        json.dumps({"type": "user", "message": {"content": [back]}, "toolUseResult": result}),
    )


def _recovered(home: Path, root: Path, *lines: str) -> fill.Recovery:
    _session(root, *lines)
    rows.lay(home / "conversation", KEY)
    return fill.request(home, root / "monitor", root / "sessions")


def test_a_file_printed_whole_by_a_command_of_its_own_counts_as_read(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    thread = _shell(f"cat {home / sr.THREAD}", "", 2)
    got = _recovered(home, tmp_path / "a", *_shell(f"cat '{home / sr.REQUEST}'", SAID), *thread)
    assert (got.step, got.texts, got.seen["shell"]) == (fill.FOUND, {sr.REQUEST: SAID, sr.THREAD: ""}, 2)
    for n, first in enumerate((
        _shell(f"head -5 {home / sr.REQUEST}", SAID),
        _shell(f"cat {home / sr.REQUEST} {home / sr.THREAD}", SAID),
        _shell(f"cat {home / sr.REQUEST}", SAID, persistedOutputPath="/x"),
        _shell(f"cat {home / sr.REQUEST}", SAID + "x" * 30_000),
    )):  # fmt: skip
        got = _recovered(home, tmp_path / str(n), *first, *thread)
        assert (got.step, got.texts, got.seen["shell"]) == (fill.NOT_WHOLE, {}, 2)


def test_how_far_the_way_to_the_request_went_is_said(tmp_path: Path) -> None:
    home, monitor, sessions = rows.old_row(tmp_path), tmp_path / "monitor", tmp_path / "sessions"
    rows.lay(home / "conversation", KEY)
    assert fill.request(home, monitor, sessions).step == fill.NO_SID
    rows.lay(monitor / "lead-other" / "sid", SID)
    assert fill.request(home, monitor, sessions).step == fill.NO_SID
    rows.lay(monitor / "lead-other" / "rows", f"another\n{rows.ROW}\n")  # its conversation was named again after
    assert fill.request(home, monitor, sessions).step == fill.NO_SESSION
    rows.lay(sessions / "p" / f"{SID}.jsonl", "")
    assert fill.request(home, monitor, sessions).step == fill.NOT_WHOLE


def test_the_mail_a_person_read_again_goes_before_the_session(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    where = _session(tmp_path, _read(home / sr.REQUEST, SAID), _read(home / sr.THREAD, "\n"))
    mail = rows.lay(tmp_path / "mail.json", rows.MAIL)
    raw, folder = _saved(home, tmp_path, *where, "--mail", str(mail))
    assert raw["sources"]["request_text"] == "by_hand" and "caretaker" in (folder / "home" / sr.REQUEST).read_text()


# -- the shelf -------------------------------------------------------------------------------------------------


def _shelf(home: Path, kind: str, *papers: str) -> None:
    for name in papers:
        rows.put(home / "library" / kind / "examples" / name, b"paper")


def _built(home: Path, kind: str | None, starting: str = "") -> tuple[dict[str, Any], sr.Row]:
    row = sr.take(home, kind, starting)
    return row.build["files"][0], row


def test_a_slot_with_no_folder_of_its_own_is_held_against_what_was_laid(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    _shelf(home, "memos", "m.docx")
    made, row = _built(home, "none-laid-by-this-name")
    assert made["examples"] == ["library/letters/examples/one.docx", "library/memos/examples/m.docx"]
    assert (row.gaps.count("starting_example"), "library_shelf" in row.gaps) == (1, False)
    assert row.sources["starting_example"] == "not_recorded" and "starting" not in made
    made, row = _built(home, "none-laid-by-this-name", str(home / "library" / "memos" / "examples" / "m.docx"))
    assert (made["examples"], made["starting"]) == (["library/memos/examples/m.docx"], "library/memos/examples/m.docx")
    made, row = _built(home, "memos")
    assert (made["starting"], row.sources["starting_example"]) == ("library/memos/examples/m.docx", "one_laid")


def test_no_example_laid_is_a_fact_and_not_a_gap(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    (home / "library" / "letters" / "examples" / "one.docx").unlink()
    made, row = _built(home, "letters")
    assert (made["examples"], "starting" in made, "starting_example" in row.gaps) == ([], False, False)
    assert row.sources["starting_example"] == "none_laid"


def test_another_attorneys_paper_may_be_what_it_began_as(tmp_path: Path) -> None:
    home = rows.old_row(tmp_path)
    rows.put(home / "library" / "letters" / "others" / "o.docx", b"paper")
    made, row = _built(home, "letters")
    assert "starting_example" in row.gaps and made["examples"] == ["library/letters/examples/one.docx"]
