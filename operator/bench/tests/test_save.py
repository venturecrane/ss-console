"""Saving a past request on its workspace: what a case keeps, what is refused, and that no word of it is printed."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from bench import save
from bench.case import load_case
from bench.ports import CasePractice, NotSaved
from bench.slots import load
from bench.tests import rows
from workrunner.standins.clock import ManualClock

SLOTS = {s.slot: s for s in load()}
GOOD, BAD = rows.slot("draft").slot, rows.slot("read").slot
CONTROL = next(s.slot for s in load() if s.klass == "control")


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "bench"


def _save(home: Path, out: Path, *more: str, slot: str | None = GOOD) -> int:
    settings = rows.lay(out.parent / "settings.json", rows.SETTINGS)
    given = ["--slot", slot] if slot else []
    return save.main(["save", str(home), *given, "--out", str(out), "--settings", str(settings), *more])


def _handed(out: Path, home: Path) -> list[str]:
    lines = json.loads((home.parents[1] / "made" / "homes" / rows.ROW / "inputs" / "profile.json").read_text())
    mail, profile = rows.lay(out.parent / "mail.json", rows.MAIL), rows.lay(out.parent / "profile.json", lines)
    return ["--mail", str(mail), "--profile", str(profile)]


def _case(out: Path) -> dict[str, Any]:
    return json.loads((out / rows.ROW.lower() / "case.json").read_text())


def test_a_control_row_is_saved_whole_and_outlives_its_row(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = rows.control_row(tmp_path)
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    assert _save(home, out) == 0, capsys.readouterr().out
    assert {p: p.read_bytes() for p in home.rglob("*") if p.is_file()} == before
    raw, folder = _case(out), out / rows.ROW.lower()
    assert (raw["class"], raw["route"], raw["gaps"], raw["known_bad"]) == ("control", "control", [], None)
    assert raw["delivered_at"].startswith("2030-") and raw["row"] == rows.ROW
    case = load_case(folder, SLOTS)
    assert case.answers and case.key and case.key["filing_recorded"] is True
    assert (folder / "key" / "reply.txt").read_text() == rows.REPLY
    assert (folder / "home" / "library" / "letters" / "examples" / "one.docx").is_file()
    assert case.mail["request"]["sender"] == "bell@yard.example"
    assert not list(folder.rglob(".DELIVERED"))  # the workspace's sweep removes any folder that has one
    assert {p.stat().st_mode & 0o077 for p in folder.rglob("*")} == {0}
    assert [p.name for p in out.iterdir()] == [folder.name]


def test_an_old_row_is_put_in_the_controls_words(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    assert _save(home, out, *_handed(out, home)) == 0
    raw, folder = _case(out), out / rows.ROW.lower()
    assert (raw["class"], raw["route"], raw["gaps"]) == ("read", "old", [])
    result = json.loads((folder / "home" / "result.json").read_text())
    data = next((home / "checked").glob("*/a.docx"))
    kept = {"path": str(data.relative_to(home)), "name": "a.docx", "folder": {"path": "Sent/letters"}}
    assert (result["files"], result["form"], result["matter_id"]) == ([kept], "new_document", "m1")
    assert result["message"] == (folder / "key" / "reply.txt").read_text() == rows.REPLY
    assert raw["key"]["filing_recorded"] and [f["sha256"] for f in raw["key"]["files"]] == [data.parent.name]
    for name in ("finish-filed.json", "record-sent.json"):
        assert (folder / "key" / name).read_bytes() == (home / "finish" / name).read_bytes()
    assert raw["shelf_kinds"] == ["letters"]
    build = json.loads((folder / "home" / "build.json").read_text())
    assert build["files"][0]["examples"] == ["library/letters/examples/one.docx"]
    matter = json.loads((folder / "matter.json").read_text())["matters"][0]
    assert [(f["id"], f["name"], f["parent_id"]) for f in matter["folders"]] == [
        ("folder-1", "Sent", ""),
        ("d1", "letters", "folder-1"),
    ]
    assert "caretaker" in (folder / "home" / "inputs" / "request" / "request.txt").read_text()


def test_what_delivery_removed_is_a_gap_and_never_filled(tmp_path: Path, out: Path) -> None:
    assert _save(rows.old_row(tmp_path), out) == 0
    raw = _case(out)
    assert (raw["gaps"], raw["sources"]["request_text"]) == (["request_text"], "not_kept")
    assert not (out / rows.ROW.lower() / "home" / "inputs" / "request").exists()


def test_what_a_document_began_as_is_said_by_hand_when_the_shelf_does_not_settle_it(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    shelf = home / "library" / "letters" / "examples"
    (shelf / "two.docx").write_bytes((shelf / "one.docx").read_bytes())
    assert _save(home, out, *_handed(out, home)) == 0
    assert _case(out)["gaps"] == ["starting_example"]
    again = out.parent / "again"
    assert _save(home, again, *_handed(again, home), "--starting", "matter") == 1
    assert _save(home, again, *_handed(again, home), "--starting", str(shelf / "two.docx")) == 0
    build = json.loads((again / rows.ROW.lower() / "home" / "build.json").read_text())
    assert (_case(again)["gaps"], build["files"][0]["starting"]) == ([], "library/letters/examples/two.docx")


def test_a_revision_is_saved_against_the_file_it_replaced(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    data = next((home / "checked").glob("*/a.docx")).read_bytes()
    rows.finished(home, ("a.docx", data, {"revises": "f1"}))
    assert _save(home, out, *_handed(out, home)) == 0 and _case(out)["gaps"] == ["revised_file"]
    rows.lay(home / "case-files" / "files" / "f1 log.pdf", "before")
    again = out.parent / "again"
    assert _save(home, again, *_handed(again, home)) == 0 and _case(again)["gaps"] == []
    result = json.loads((again / rows.ROW.lower() / "home" / "result.json").read_text())
    assert (result["form"], result["files"][0]["revises"]) == ("revision", "f1")
    practice = CasePractice(again / rows.ROW.lower(), ManualClock(tmp_path / "c.db"), tmp_path)
    assert practice.read_back("f1").sha256 == rows.joined.sha(b"before")


def test_a_listed_file_never_fetched_has_no_bytes_to_give(tmp_path: Path, out: Path) -> None:
    _save(rows.control_row(tmp_path), out)
    practice = CasePractice(out / rows.ROW.lower(), ManualClock(tmp_path / "c.db"), tmp_path)
    assert [f.name for f in practice.files("m1")] == ["log.pdf"]
    with pytest.raises(NotSaved):
        practice.read_back("f1")
    assert practice.missing == ["read_back"]


def _undelivered(home: Path) -> None:
    (home / "delivered.json").unlink()
    (home / ".DELIVERED").unlink()


def _other_bytes(home: Path) -> None:
    next((home / "checked").glob("*/a.docx")).write_bytes(b"other")


def _no_bytes(home: Path) -> None:
    next((home / "checked").glob("*/a.docx")).unlink()


def _no_result(home: Path) -> None:
    (home / "finish" / "record-sent.json").unlink()


def _a_jobs(home: Path) -> None:
    rows.lay(home / "delivered.json", {"job": "job-1", "at": rows.AT})


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (_undelivered, "not_delivered"),
        (_other_bytes, "result_is_not_what_was_filed"),
        (_no_bytes, "result_file_missing"),
        (_no_result, "no_result"),
        (_a_jobs, "a_job_row_is_not_a_document_request"),
    ],
)
def test_a_row_that_cannot_be_a_case_is_refused(tmp_path: Path, out: Path, capsys: Any, change: Any, code: str) -> None:
    home = rows.old_row(tmp_path)
    change(home)
    assert _save(home, out) == 1
    assert capsys.readouterr().out == f"REFUSED save {code}\n"
    assert not out.exists() or not list(out.iterdir())


def test_an_undelivered_row_is_saved_only_as_a_known_bad(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = rows.undelivered_row(tmp_path)
    assert _save(home, out, "--known-bad", "wrong_day") == 1
    assert "slot_is_not_for_a_known_bad" in capsys.readouterr().out
    assert _save(home, out, "--known-bad", "wrong_day", slot=BAD) == 0
    raw = _case(out)
    assert (raw["known_bad"], raw["key"], raw["delivered_at"]) == ("wrong_day", None, None)


def test_the_list_counts_what_was_filed_by_each_kind_of_row(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = rows.old_row(tmp_path)
    data = next((home / "checked").glob("*/a.docx")).read_bytes()
    rows.finished(home, ("a.docx", data, {}), ("Exhibit 1.pdf", b"%PDF-1", {}), ("Exhibit 2.pdf", b"%PDF-2", {}))
    (home / "library" / "memos" / "examples").mkdir(parents=True)
    (home / "library" / "Bell v. Yard").mkdir()
    job = rows.job_row(tmp_path)
    assert save.main(["list", str(home.parent), "--out", str(out)]) == 0
    said = capsys.readouterr().out
    hidden = save.kinds(["Bell v. Yard"])
    assert hidden.startswith("sha-") and "Bell" not in said
    assert f"ROW {home.name} old delivered 2030-03-17 files=3 types=docx:1,pdf:2 kinds={hidden},letters,memos " in said
    assert f"ROW {job.name} job delivered 2030-03-17 files=1 types=pdf:1 kinds=none case=no slot=-\nROWS 2\n" in said


def test_an_exhibit_is_known_by_its_bytes_and_named_by_its_folder(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    data = next((home / "checked").glob("*/a.docx")).read_bytes()
    rows.put(home / "exhibits" / "B" / "Exhibit B.pdf", b"%PDF-1")
    rows.finished(home, ("a.docx", data, {}), ("Exhibit B.pdf", b"%PDF-1", {}))
    assert _save(home, out, *_handed(out, home)) == 0
    made = json.loads((out / rows.ROW.lower() / "home" / "build.json").read_text())["files"]
    assert [(f["exhibit"], f.get("mark")) for f in made] == [(False, None), (True, "B")]


def test_whose_papers_were_laid_last_is_still_so_in_the_case(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    first = rows.lay(home / "library" / "a-later-shelf" / "examples" / "choice.json", {})
    last = home / "library" / "letters" / "examples" / "choice.json"
    os.utime(first, (2_000, 2_000))
    os.utime(last, (1_000, 1_000))
    assert _save(home, out) == 0
    into = out / rows.ROW.lower() / "home"
    assert (into / first.relative_to(home)).stat().st_mtime > (into / last.relative_to(home)).stat().st_mtime


def test_a_file_the_reply_names_and_this_finish_did_not_file_is_a_gap(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    sent = home / "finish" / "record-sent.json"
    said = json.loads(sent.read_text())
    rows.lay(sent, said | {"files": [*said["files"], {"file_id": "x9", "name": "old.docx", "sha256": "0" * 64}]})
    assert _save(home, out, *_handed(out, home)) == 0
    assert _case(out)["gaps"] == ["reply_names_a_file_filed_before"]


def test_a_folder_the_matters_list_does_not_have_is_known_by_its_id(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    filed = home / "finish" / "finish-filed.json"
    said = json.loads(filed.read_text())
    said["0"]["folder_id"] = "made-by-the-filing"
    rows.lay(filed, said)
    assert _save(home, out, *_handed(out, home)) == 0
    assert _case(out)["gaps"] == []
    matter = json.loads((out / rows.ROW.lower() / "matter.json").read_text())["matters"][0]
    made = "made-by-the-filing"
    assert {"id": made, "name": made, "parent_id": ""} in matter["folders"]


@pytest.mark.parametrize("more", [["--slot", "no-such"], ["--slot", CONTROL]])
def test_only_a_documents_slot_is_filled(tmp_path: Path, out: Path, capsys: Any, more: list[str]) -> None:
    assert _save(rows.old_row(tmp_path), out, *more) == 1
    assert "slot" in capsys.readouterr().out


def test_a_case_is_never_put_where_it_would_be_swept_or_pushed(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = rows.old_row(tmp_path)
    assert _save(home, home / "bench") == 1
    (tmp_path / ".git").mkdir()
    assert _save(home, out) == 1
    assert capsys.readouterr().out.split("\n")[:2] == [
        "REFUSED save out_is_inside_the_row",
        "REFUSED save out_is_in_a_checkout",
    ]


def test_a_link_in_a_row_is_not_followed(tmp_path: Path, out: Path) -> None:
    home = rows.old_row(tmp_path)
    elsewhere = rows.lay(tmp_path / "elsewhere.txt", "not this row's")
    (home / "prepared" / "linked.txt").symlink_to(elsewhere)
    assert _save(home, out) == 0
    assert not (out / rows.ROW.lower() / "home" / "prepared" / "linked.txt").exists()


def test_a_row_is_paired_by_a_person_and_saved_under_it_once(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = rows.old_row(tmp_path)
    assert _save(home, out, slot=None) == 1  # nobody has said what it is
    assert save.main(["classify", rows.ROW, GOOD, "--out", str(out)]) == 0
    capsys.readouterr()
    assert save.main(["list", str(home.parent), "--out", str(out)]) == 0
    line = f"ROW {rows.ROW} old delivered 2030-03-17 files=1 types=docx:1 kinds=letters case="
    assert capsys.readouterr().out == f"{line}no slot={GOOD}\nROWS 1\n"
    assert _save(home, out, slot=None) == 0 and _case(out)["slot"] == GOOD
    assert _save(home, out, slot=None) == 1  # there is one already
    capsys.readouterr()
    save.main(["list", str(home.parent), "--out", str(out)])
    assert f"{line}yes" in capsys.readouterr().out


MARK = "zqplanted"


def _planted(home: Path) -> None:
    """The mark in every file there is, by its words or its bytes, and in names of files, folders and rows."""

    def mark(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: mark(v) if k not in ("path", "sha256", "kept") else v for k, v in value.items()} | {
                MARK: {MARK: MARK}
            }
        if isinstance(value, list):
            return [mark(v) for v in value]
        return f"{value} {MARK}" if isinstance(value, str) else value

    for path in [p for p in home.rglob("*") if p.is_file() and p.suffix in (".json", ".txt")]:
        data = path.read_text()
        path.write_text(json.dumps(mark(json.loads(data))) if path.suffix == ".json" else f"{data}\n{MARK}\n")
    for name in ("requester", "matter"):
        rows.lay(home / name, MARK)
    filed = json.loads((home / "finish" / "finish-filed.json").read_text())
    filed["0"]["name"] = f"{MARK} v. somebody.{MARK}"
    rows.lay(home / "finish" / "finish-filed.json", filed)
    (home / "library" / f"{MARK} v. somebody").mkdir()
    rows.lay(home / "library" / "letters" / "examples" / f"{MARK}.txt", MARK)
    rows.lay(home.parent / f"{MARK}-matter-7" / "result.json", {"files": [{"name": f"{MARK}.{MARK}"}]})


def test_no_word_of_a_client_is_printed(tmp_path: Path, out: Path, capfd: Any, monkeypatch: Any) -> None:
    from bench import run

    home = rows.old_row(tmp_path)
    handed = _handed(out, home)
    _planted(home)
    assert MARK in (home / "finish" / "record-sent.json").read_text()
    save.main(["list", str(home.parent), "--out", str(out)])
    save.main(["classify", f"{MARK}-matter-7", GOOD, "--out", str(out)])
    assert _save(home, out, *handed) == 0
    assert _save(home.parent / f"{MARK}-matter-7", out) == 1
    assert _save(tmp_path / MARK, out) == 1
    assert _save(home, out, "--mail", str(rows.lay(tmp_path / f"{MARK}.json", f"{{{MARK}"))) == 1
    with pytest.raises(SystemExit):
        save.main(["save", str(home), f"--{MARK}"])
    for name in ("finish/finish-filed.json", "finish/record-sent.json", "delivered.json"):
        rows.lay(home / name, f"[{{{MARK}")
        _save(home, tmp_path / "again")
        save.main(["list", str(home.parent), "--out", str(out)])
    rows.use_invented_models(monkeypatch)
    lines, _total = run.bench(list(SLOTS.values()), out, rows.HOW, "control")
    print(*lines, sep="\n")
    assert any(line.case == rows.ROW.lower() and line.verdict != "unfilled" for line in lines)
    said = capfd.readouterr()
    assert "SAVED" in said.out and "ROW sha-" in said.out
    assert MARK not in (said.out + said.err).lower() and "somebody" not in said.out + said.err
