"""SMD's working notes (working_notes.py): the seat's own script and shell lines run here against a folder that stands
for the seat's, so what is laid, left out, written and removed is the real thing. Every word is invented."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import row_library, working_notes
from document_deliverables.seat.calls.seat_errors import SeatUnreachable
from document_deliverables.support.tests.test_library_lead import ROW, _e, _Firm, _run

WORDS = "Quillfeather headings go in small capitals."
Root = Callable[..., Any]


def _root(argv: list[str], stdin: bytes = b"") -> Any:
    argv = [sys.executable if argv[0] == "python3" else argv[0], *argv[1:]]
    return subprocess.run(argv, input=stdin, capture_output=True, check=False)  # noqa: S603 - the module's own fixed command lines, on a test folder


def _dead(argv: list[str]) -> Any:
    return subprocess.CompletedProcess(argv, 255, b"", b"")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "seat" / "working-notes"
    folder.parent.mkdir(mode=0o755)
    monkeypatch.setattr(working_notes, "ROOT", str(folder))
    return folder


def _put(store: Path, name: str, words: str) -> Path:
    store.mkdir(mode=0o700, exist_ok=True)
    (store / f"{name}.txt").write_text(words)
    (store / f"{name}.txt").chmod(0o600)
    return store / f"{name}.txt"


class _Seat(_Firm):
    """The live library, rules and notes reads, over a library that holds one memo."""

    def __init__(self) -> None:
        super().__init__("Lee Park", [_e(b"memo", None, "lee park")], kind="memo")

    def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
        return _root(argv) if working_notes.SEAT in argv else super()._root(argv, stdin)

    def _read_file(self, path: str) -> bytes | None:
        rule = {"rule_id": "w1", "text": "The firm's own rule.", "wording": ["x"], "doc_kinds": ["memo"]}
        return json.dumps({"rules": [rule]}).encode() if "wording" in path else super()._read_file(path)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return self.op_rules(**args) if op == "rules" else super().__call__(op, args)


def test_library_lays_the_notes_and_says_whose_they_are_and_a_removed_one_is_gone_at_the_next_read(
    tmp_path: Path, store: Path, capsys: Any
) -> None:
    notes = [_put(store, "all", "Everywhere."), _put(store, "memo", WORDS), _put(store, "other_invented", "Not this.")]
    _end, out, folder, *_ = _run(tmp_path, _Seat(), capsys)
    laid = folder / "smd-notes.txt"
    assert laid.read_text() == f"{working_notes.SMD_NOTES}\n\nEverywhere.\n\n{WORDS}\n"
    assert out[out.index(str(laid)) + 1] == working_notes.SMD_NOTES and out.index(str(folder / "rules.txt")) < out.index(str(laid))  # fmt: skip
    for note in notes:
        note.unlink()
    out = _run(tmp_path, _Seat(), capsys)[1]  # the stale copy goes, and nothing is said of notes
    assert not laid.exists() and "smd-notes" not in "\n".join(out) and "SMD" not in "\n".join(out)


def test_with_no_folder_on_the_seat_nothing_is_laid_and_the_rules_still_come(
    tmp_path: Path, store: Path, capsys: Any
) -> None:
    _end, out, folder, *_ = _run(tmp_path, _Seat(), capsys)
    assert (folder / "rules.txt").is_file() and not (folder / "smd-notes.txt").exists()
    assert "SMD" not in "\n".join(out)


def test_a_note_too_long_or_that_others_can_write_is_left_out_and_the_library_says_so(
    tmp_path: Path, store: Path, capsys: Any
) -> None:
    _put(store, "all", "x" * (working_notes.MAX_BYTES + 1))
    _put(store, "memo", WORDS).chmod(0o666)
    _end, out, folder, *_ = _run(tmp_path, _Seat(), capsys)
    assert f"SMD NOTES LEFT OUT: all.txt is over {working_notes.MAX_BYTES} bytes; memo.txt is not root's own" in out
    assert not (folder / "smd-notes.txt").exists() and (folder / "rules.txt").is_file()


@pytest.mark.parametrize("plant", ["another uid", "a link for the folder", "a link for the note"])
def test_what_the_agent_could_have_put_there_is_never_read(
    tmp_path: Path, store: Path, monkeypatch: pytest.MonkeyPatch, plant: str
) -> None:
    note = _put(store, "all", WORDS)
    if plant == "another uid":
        monkeypatch.setattr(working_notes, "SEAT", "import os; os.geteuid = lambda: -5\n" + working_notes.SEAT)
    else:
        real = store if "folder" in plant else note
        real.rename(tmp_path / "aside")
        real.symlink_to(tmp_path / "aside")
    assert working_notes.lay(_root, "", tmp_path) == "all.txt is not root's own"
    assert not (tmp_path / "smd-notes.txt").exists()


def test_no_answer_from_the_seat_is_never_no_notes_and_leaves_no_stale_copy(tmp_path: Path) -> None:
    (tmp_path / "smd-notes.txt").write_text("stale")
    with pytest.raises(SeatUnreachable):
        working_notes.lay(_dead, "memo", tmp_path)
    assert not (tmp_path / "smd-notes.txt").exists()


def test_every_name_for_a_kind_finds_its_note_and_a_name_that_is_none_finds_only_the_shared_one() -> None:
    from document_deliverables.support.seat_task import KIND_OF

    for klass, kind in KIND_OF.items():
        assert working_notes.names(kind) == working_notes.names(klass) == ["all", klass]
    assert working_notes.names("invented_kind.short") == ["all", "invented_kind", "invented_kind.short"]
    assert working_notes.names("../x") == working_notes.names("x/../../y") == working_notes.names("") == ["all"]


def test_a_recipes_inputs_never_take_a_note(tmp_path: Path, store: Path) -> None:
    _put(store, "all", WORDS)
    for args in ({"kind": "memo"}, {"kind": "", "every": True}):  # a recipe's own read; a claim that names no kind
        assert _Seat()("rules", {**args, "dest": str(tmp_path / "rules.txt")})["ok"]
    assert not (tmp_path / "smd-notes.txt").exists()


def test_an_exhibits_rules_come_whole_beside_a_note(tmp_path: Path, store: Path) -> None:
    _put(store, "all", WORDS)
    row = {"id": ROW, "matter_id": "m-1", "document_class": "memo"}
    said = row_library.exhibit_rules(_Seat(), tmp_path, row)
    assert said and "The firm's own rule." in said and WORDS not in said


def _cli(root: Root, *argv: str) -> int:
    return working_notes.main(["--seat-app", "hermes-example", *argv], root=root)


def _digest(capsys: Any) -> str:
    return capsys.readouterr().out.split("digest: ")[1].split()[0]


def test_a_note_is_put_changed_and_removed_by_its_digest_and_its_words_are_never_printed(
    tmp_path: Path, store: Path, capsys: Any
) -> None:
    text = tmp_path / "note.txt"
    text.write_text(WORDS + "\n")
    put = ["--kind", "memo", "--text-file", str(text)]
    assert _cli(_root, *put, "--dry-run") == 0 and not store.exists() and text.exists()
    said = capsys.readouterr()
    assert "Quillfeather" not in said.out + said.err and "1 lines" in said.out
    digest = said.out.split("digest: ")[1].split()[0]
    assert _cli(_root, *put, "--confirm", digest) == 0
    assert (store / "memo.txt").read_text() == WORDS + "\n" and not text.exists()
    assert (store / "memo.txt").stat().st_mode & 0o777 == 0o600 and store.stat().st_mode & 0o777 == 0o700
    text.write_text("Another.\n")
    assert _cli(_root, *put, "--confirm", digest) == 2  # the dry run was of other text, over no note
    assert (store / "memo.txt").read_text() == WORDS + "\n" and text.exists()
    said = capsys.readouterr()
    assert "REFUSED" in said.out and "Quillfeather" not in said.out + said.err
    assert _cli(_root, "--kind", "memo", "--remove", "--dry-run") == 0
    digest = _digest(capsys)
    assert _cli(_root, "--kind", "memo", "--remove", "--confirm", digest) == 0
    assert _cli(_root, "--kind", "memo", "--remove", "--confirm", digest) == 0  # its answer lost, asked again
    assert working_notes.lay(_root, "memo", tmp_path) == "" and not (tmp_path / "smd-notes.txt").exists()


@pytest.mark.parametrize("planted", ["the parent", "the folder"])
@pytest.mark.parametrize("remove", [True, False])
def test_a_folder_planted_after_the_dry_run_is_never_written_or_removed_through(
    tmp_path: Path, store: Path, capsys: Any, remove: bool, planted: str
) -> None:
    """FALSIFIER: write or remove by path, and root follows the agent's own folder to a file of root's."""
    _put(store, "memo", WORDS)
    text, victim = tmp_path / "note.txt", tmp_path / "victim"
    text.write_text("Another.\n")
    victim.mkdir()
    what = ["--kind", "memo", *(["--remove"] if remove else ["--text-file", str(text)])]
    assert _cli(_root, *what, "--dry-run") == 0
    digest = _digest(capsys)
    moved = store.parent if planted == "the parent" else store
    moved.rename(tmp_path / "aside")
    if planted == "the parent":  # a real folder others can write, as the agent's own is to root
        store.mkdir(parents=True)
        store.parent.chmod(0o777)
    else:
        moved.symlink_to(victim)
    (victim / "root.conf").write_text("root's")
    (store / ".new").symlink_to(victim / "root.conf")
    (store / "memo.txt").write_text(WORDS)
    assert _cli(_root, *what, "--confirm", digest) == 2 and _cli(_root, *what, "--dry-run") == 2
    assert "digest" not in capsys.readouterr().out and text.exists()
    assert (victim / "root.conf").read_text() == "root's" and (store / "memo.txt").read_text() == WORDS


@pytest.mark.parametrize("verb", ["put", "remove"])
def test_a_folder_swapped_between_the_look_and_the_write_is_refused(
    tmp_path: Path, store: Path, capsys: Any, verb: str
) -> None:
    _put(store, "memo", WORDS)
    text = tmp_path / "note.txt"
    text.write_text("Another.\n")
    what = ["--kind", "memo", *(["--remove"] if verb == "remove" else ["--text-file", str(text)])]
    assert _cli(_root, *what, "--dry-run") == 0
    digest = _digest(capsys)

    def swapped(argv: list[str], stdin: bytes = b"") -> Any:
        if verb in argv:
            store.rename(tmp_path / "aside")
            store.symlink_to(tmp_path / "aside")
        return _root(argv, stdin)

    assert _cli(swapped, *what, "--confirm", digest) == 2 and text.exists()
    assert [(p.name, p.read_text()) for p in (tmp_path / "aside").iterdir()] == [("memo.txt", WORDS)]


def test_a_stale_temp_that_is_a_link_is_dropped_never_written_through(tmp_path: Path, store: Path, capsys: Any) -> None:
    text, other = tmp_path / "note.txt", tmp_path / "other"
    text.write_text(WORDS)
    other.write_text("root's")
    store.mkdir(mode=0o700)
    (store / ".new").symlink_to(other)
    assert _cli(_root, "--all", "--text-file", str(text), "--dry-run") == 0
    assert _cli(_root, "--all", "--text-file", str(text), "--confirm", _digest(capsys)) == 0
    assert other.read_text() == "root's" and (store / "all.txt").read_text() == WORDS
    assert [p.name for p in store.iterdir()] == ["all.txt"]


def test_one_seats_digest_confirms_nothing_on_another(tmp_path: Path, store: Path, capsys: Any) -> None:
    _put(store, "all", WORDS)
    assert _cli(_root, "--all", "--remove", "--dry-run") == 0
    other = ["--seat-app", "hermes-other", "--all", "--remove", "--confirm", _digest(capsys)]
    assert working_notes.main(other, root=_root) == 2 and (store / "all.txt").exists()


@pytest.mark.parametrize("how", ["no answer", "a timeout", "half an answer"])
def test_notes_that_cannot_be_read_never_hold_the_rules_back(tmp_path: Path, capsys: Any, how: str) -> None:
    """FALSIFIER: let the notes' error out of ``op_rules`` and the lead is told the firm's rules could not be read."""
    asked: list[int] = []

    class Seat(_Seat):
        def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
            if working_notes.SEAT not in argv:
                return super()._root(argv, stdin)
            asked.append(1)
            if how == "a timeout":
                raise subprocess.TimeoutExpired(argv, 1)
            return subprocess.CompletedProcess(argv, 0, b"@@SEAT@@{" if "half" in how else b"", b"")

    stale = tmp_path / "workrunner" / ROW / "library" / "memo" / "smd-notes.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale")
    out = _run(tmp_path, Seat(), capsys)[1]
    assert "The firm's own rule." in (stale.parent / "rules.txt").read_text() and not stale.exists()
    assert "SMD NOTES LEFT OUT: the notes could not be read" in out and len(asked) == 1


@pytest.mark.parametrize(
    "kind", ["memo.BAD", "memo.invented", "Memo", "demand_letter.Pre_Suit", "demand_letter.invented"]
)
def test_a_name_that_is_no_kinds_or_a_variant_it_has_not_is_refused(store: Path, capsys: Any, kind: str) -> None:
    assert _cli(_root, "--kind", kind, "--remove", "--dry-run") == 2
    assert "digest" not in capsys.readouterr().out
    assert working_notes.is_kind("demand_letter.pre_suit") and working_notes.is_kind("invented_kind")


def test_a_bad_kind_a_long_note_and_a_seat_that_does_not_answer_write_nothing(
    tmp_path: Path, store: Path, capsys: Any
) -> None:
    text = tmp_path / "note.txt"
    text.write_text("x" * (working_notes.MAX_BYTES + 1))
    assert _cli(_root, "--kind", "../x", "--remove", "--dry-run") == 2
    assert _cli(_root, "--all", "--text-file", str(text), "--dry-run") == 2
    assert _cli(_dead, "--all", "--remove", "--confirm", "d") == 1
    assert "DONE," not in capsys.readouterr().out and not store.exists()
