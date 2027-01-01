"""What a task is handed is laid out by one call (handed.py): the library, its rules and the signer's voice together,
and the check refuses a new document drafted with no voice laid out for it. Every name and value here is invented."""

from __future__ import annotations

import ast
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs import api
from document_deliverables.support import handed, result_format, voice_inputs
from document_deliverables.support.tests import voice_fake

HERE = Path(handed.__file__).parent
SIGNER = {"key": "rae invented", "name": "Rae Invented", "source": "matter"}


class _Seat:
    """A seat that answers the library and the voice, the voice failing with ``voice_error`` where it is given."""

    def __init__(self, voice_error: str = "", whose: dict[str, Any] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.voice_error, self.whose = voice_error, whose

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        if op == "matter_attorney":
            return {"ok": True, "whose": self.whose or {}}
        if op == "library":
            (Path(args["examples_dir"]) / "example.docx").write_bytes(b"PK invented")
            return {"ok": True, "base": 0, "examples": 1}
        if op == "voice" and self.voice_error:
            return {"ok": False, "error": self.voice_error}
        if op == "voice":
            return voice_fake.answer(args)
        return {"ok": False, "error": "no_such_op"}


def _dirs(tmp: Path) -> tuple[Path, Path]:
    base, examples = tmp / "base", tmp / "examples"
    base.mkdir(parents=True)
    examples.mkdir()
    return base, examples


OPERATOR = HERE.parents[1]
PLUMBING = OPERATOR / "document_deliverables" / "plumbing"
#: Methods that take a name and read no seat: a dict's, and a recipe step's context (document_deliverables/runs/api.py ``Ctx``),
#: whose ``read("library", ...)`` is served from the folders this module laid out (seat_doorway.py ``read``).
NOT_SEAT = {"get", "pop", "setdefault"} | {n for n in dir(api.Ctx) if not n.startswith("_")}
OPS = ("library", "voice")


def _read_at(node: ast.Call, within: str) -> bool:
    f = node.func
    if isinstance(f, ast.Attribute) and f.attr in {f"op_{o}" for o in OPS}:
        own = isinstance(f.value, ast.Call) and getattr(f.value.func, "id", "") == "super" and within == f.attr
        return not own
    if isinstance(f, ast.Attribute) and f.attr in NOT_SEAT:
        return False
    ops = [k.value for k in node.keywords if k.arg == "op"] + (node.args[:1] if len(node.args) >= 2 else [])
    return any(isinstance(v, ast.Constant) and v.value in OPS for v in ops)


def _seat_reads(tree: ast.AST, within: str = "") -> list[int]:
    """The lines of every seat read of the library or the voice: ``seat("library", args)`` (an op and its arguments),
    ``seat(op="voice", ...)``, and ``x.op_library(...)`` / ``x.op_voice(...)``, but for an override's own
    ``super().op_<name>`` in its ``op_<name>`` (rehearse_seat.py's reads as of a past day)."""
    found = []
    for node in ast.iter_child_nodes(tree):
        inner = node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else within
        found += [node.lineno] if isinstance(node, ast.Call) and _read_at(node, within) else []
        found += _seat_reads(node, inner)
    return sorted(set(found))


def _code() -> list[Path]:
    """Every Python file under operator/ that is no test and no installed package."""
    out = []
    for top, dirs, files in os.walk(OPERATOR):
        dirs[:] = [d for d in dirs if d not in ("tests", "node_modules", "site-packages") and not d.startswith(".")]
        out += [Path(top) / f for f in files if f.endswith(".py") and not f.startswith("test_") and f != "conftest.py"]
    return sorted(out)


def test_no_module_reads_the_library_or_the_voice_but_handed() -> None:
    """FALSIFIER: a route that calls ``seat("library", ...)`` itself lays out a library with no voice beside it, as the
    lead's route did from 12-16. Any seat read of either, in any form, anywhere under operator/ but handed.py fails."""
    found = []
    for path in _code():
        if path in (HERE / "handed.py", PLUMBING / "reads.py"):  # the second: see the next test
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        found += [f"{path.relative_to(OPERATOR)}:{n}" for n in _seat_reads(tree)]
    assert found == []


def _called(tree: ast.AST) -> set[str]:
    return {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}


def test_the_eight_components_library_is_read_in_one_place_which_lays_the_voice_out_too() -> None:
    """FALSIFIER: call ``ops.library`` from another file of theirs, or drop ``_voice`` from plumbing/library.py's
    ``_lay``. Their own seat read is reads.py's, so what the scan above guards is held here instead."""
    theirs = [p for p in _code() if OPERATOR / "document_deliverables" in p.parents]
    assert [p for p in theirs if "ops.library" in _called(ast.parse(p.read_text(encoding="utf-8")))] == [
        PLUMBING / "library.py"
    ]
    tree = ast.parse((PLUMBING / "library.py").read_text(encoding="utf-8"))
    calls = {n.name: _called(n) for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert {"ops.library", "_lay"} <= calls["lay"] and "_voice" in calls["_lay"]


@pytest.mark.parametrize(
    "planted",
    [
        'seat("library", {"kind": "memo"})',
        'self.seat("voice", {"kind": "memo"})',
        'seat(op="library", args={})',
        "real.op_voice(kind, whose, dest)",
        "self.inner.op_library({})",
    ],
)
def test_the_scan_finds_each_form_of_a_seat_read(planted: str) -> None:
    """The scan's own falsifier: each form it is meant to catch is caught; a dict read and a step's read are not."""
    assert _seat_reads(ast.parse(f"def f(seat, self, real, kind, whose, dest):\n    {planted}\n")) == [2]
    quiet = (
        'def op_voice(self, kind):\n    got.get("voice", {})\n    ctx.read("library", {})\n    super().op_voice(kind)\n'
    )
    assert _seat_reads(ast.parse(quiet)) == []


def test_a_drafting_kind_is_laid_out_with_its_signers_voice_beside_the_examples(tmp_path: Path) -> None:
    base, examples = _dirs(tmp_path)
    seat = _Seat()
    got = handed.lay(seat, "memo", base, examples, handed.chosen(SIGNER))
    assert got["ok"] is True and [op for op, _a in seat.calls] == ["library", "voice"]
    assert seat.calls[1][1] == {"kind": "memo", "whose": SIGNER, "dest": str(examples)}
    assert handed.record(examples) == {"": "no_attorney"}
    assert (
        handed.told(examples)[0] == f"VOICE {examples / voice_inputs.TEXT}: write in it, and check the draft against it"
    )


@pytest.mark.parametrize("error", ["seat_unreachable", "connection_refused_error"])
def test_a_drafting_kinds_voice_that_did_not_reach_the_seat_is_a_wait(tmp_path: Path, error: str) -> None:
    """FALSIFIER: treat the unread voice as laid out and the task drafts with none, as before this change."""
    base, examples = _dirs(tmp_path)
    got = handed.lay(_Seat(voice_error=error), "discovery_response", base, examples, handed.chosen(SIGNER))
    assert got["ok"] is False and got["error"] and handed.record(examples) is None


@pytest.mark.parametrize("kind", ["medical_chronology", "memo"])
def test_a_voice_the_seat_answered_but_could_not_give_never_stops_a_task_and_says_so(tmp_path: Path, kind: str) -> None:
    """FALSIFIER: wait on it, and a row whose voice the seat can never give waits for ever (review, 2026-12-21)."""
    base, examples = _dirs(tmp_path)
    got = handed.lay(_Seat(voice_error="voice_not_read"), kind, base, examples, handed.chosen(SIGNER))
    assert got["ok"] is True and (examples / "example.docx").is_file()
    assert handed.record(examples) == {"": "voice_not_read"} and handed.unread(handed.record(examples))
    assert handed.told(examples) == [
        "THE VOICE COULD NOT BE READ IN PART (voice_not_read): write in the voice of the examples"
    ]


def test_an_example_awaited_reads_no_voice_on_any_empty_poll(tmp_path: Path) -> None:
    """FALSIFIER: read the voice on each poll and a week of hourly polls for a missing example is 168 voice reads."""
    seat = _Seat()
    signers: list[int] = []

    def signer() -> handed.Signer:
        signers.append(1)
        return handed.Signer()

    for _ in range(5):
        base, examples = _dirs(tmp_path / str(len(seat.calls)))
        got = handed.lay(seat, "memo", base, examples, signer, arrived=lambda got: False)
        assert got["ok"] is False
    assert [op for op, _a in seat.calls] == ["library"] * 5 and signers == []
    base, examples = _dirs(tmp_path / "came")
    assert handed.lay(seat, "memo", base, examples, signer, arrived=lambda got: True)["ok"] is True
    assert [op for op, _a in seat.calls][-2:] == ["library", "voice"] and signers == [1]


def test_a_matter_with_no_attorney_gets_the_firms_voice_and_every_attorneys_files(tmp_path: Path) -> None:
    """A demand slot (a variant name): the voice read is asked for the slot, the firm's own, the library unchosen."""
    seat = _Seat(whose={})
    signer = handed.of_matter(seat, "m-invented", "please draft the letter")
    assert signer == handed.Signer()
    base, examples = _dirs(tmp_path)
    assert handed.lay(seat, "demand_letter.pre_suit", base, examples, signer)["ok"] is True
    library, voice = (a for op, a in seat.calls if op in ("library", "voice"))
    assert "whose" not in library and voice["whose"] == {} and voice["kind"] == "demand_letter.pre_suit"


def test_a_named_matter_attorney_is_the_voices_and_the_rules_not_the_librarys() -> None:
    signer = handed.of_matter(_Seat(whose=SIGNER), "m-invented", "")
    assert signer.library is None and signer.voice == SIGNER and signer.rules == {"whose": SIGNER}
    assert handed.of_matter(_Seat(), "", "").rules == {}  # no matter: nothing read
    held = {**SIGNER, "hold": True}
    assert handed.of_matter(_Seat(whose=held), "m-invented", "") == handed.Signer()


def test_held_counts_the_library_and_leaves_nothing_to_draft_from(tmp_path: Path) -> None:
    seat = _Seat()
    assert handed.held(seat, "memo", tmp_path) == {"ok": True, "base": 0, "examples": 1}
    assert list(tmp_path.iterdir()) == [] and [op for op, _a in seat.calls] == ["library"]


# The check (result_format.voice_findings): a NEW Word document of a drafting kind's row.

ROW = {"id": "row-invented", "document_class": "memo"}


def _claimed(home: Path, key: str | None = None) -> None:
    """The voice laid out with the row when it was claimed (inputs/examples), as every route now lays it."""
    folder = home / "inputs" / "examples"
    folder.mkdir(parents=True, exist_ok=True)
    voice_fake.laid(folder, key)


def _lead_library(home: Path, kind: str = "memo", key: str | None = None, *, ago_s: float = 3600.0) -> Path:
    return voice_fake.lead(home, kind, key, ago_s=ago_s)


def _drafted(home: Path, name: str = "Memo.docx", *, ago_s: float = 60.0) -> list[tuple[str, Path]]:
    made = home / "out" / name
    made.parent.mkdir(parents=True, exist_ok=True)
    made.write_bytes(b"PK draft")
    then = time.time() - ago_s
    os.utime(made, (then, then))
    return [(name, made)]


def test_a_draft_written_after_the_leads_library_laid_its_voice_passes(tmp_path: Path) -> None:
    _claimed(tmp_path)
    _lead_library(tmp_path)
    assert result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path)) == []


def test_a_worker_that_runs_library_again_never_unmakes_a_finished_draft(tmp_path: Path) -> None:
    """FALSIFIER: judge by the voice file's own time, and a second worker's ``library`` call refuses the first
    worker's finished draft for good (review, 2026-12-21). A draft from before the voice was ever laid stays refused."""
    _claimed(tmp_path)
    folder = _lead_library(tmp_path, ago_s=3600.0)
    draft = _drafted(tmp_path, ago_s=60.0)
    voice_fake.laid(folder / "examples", ago_s=0.0)  # the second worker lays it out again, after the draft
    handed.stamp(folder)
    assert result_format.voice_findings(tmp_path, ROW, draft) == []
    (found,) = result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path, "Early.docx", ago_s=7200.0))
    assert found["code"] == result_format.VOICE_NOT_HELD and found["file"] == "Early.docx"


def test_stamp_keeps_the_first_time_for_each_attorney(tmp_path: Path) -> None:
    folder = tmp_path / "library" / "memo"
    voice_fake.laid(folder / "examples", "rae invented")
    handed.stamp(folder)
    first = handed.laid_at(folder)["rae invented"]
    handed.stamp(folder)
    voice_fake.laid(folder / "examples", "sam invented")
    handed.stamp(folder)
    kept = handed.laid_at(folder)
    assert kept["rae invented"] == first and kept["sam invented"] >= first


def test_a_draft_made_without_the_leads_library_is_refused_until_it_is_run_and_redrafted(tmp_path: Path) -> None:
    """FALSIFIER: accept the claim-time voice, and a draft the lead signed --for another attorney than the matter's
    is written in the matter attorney's voice (review, 2026-12-21)."""
    _claimed(tmp_path, "matter invented")
    (found,) = result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path))
    assert found["code"] == result_format.VOICE_NOT_HELD and "library" in found["say"]
    _lead_library(tmp_path, key="signer invented", ago_s=30.0)  # library --for the signer, then the redraft
    assert result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path, ago_s=5.0)) == []


def test_a_voice_laid_out_for_another_attorney_than_the_files_is_refused(tmp_path: Path) -> None:
    folder = _lead_library(tmp_path, key="rae invented")
    voice_fake.laid(folder / "examples", key="sam invented")
    (found,) = result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path))
    assert found["code"] == result_format.VOICE_NOT_HELD


def test_a_voice_the_seat_could_not_give_is_held_and_never_refuses_the_draft(tmp_path: Path) -> None:
    folder = _lead_library(tmp_path)
    handed._not_read(folder / "examples", {}, "preferences_unusable")
    assert result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path)) == []


def test_a_row_laid_out_before_the_voice_was_kept_is_not_judged(tmp_path: Path) -> None:
    """FALSIFIER: refuse a row with no voice anywhere, and every row claimed before this release is refused for ever."""
    (tmp_path / "inputs" / "examples").mkdir(parents=True)
    assert result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path)) == []


@pytest.mark.parametrize(
    "row",
    [
        {"id": "row-invented", "document_class": "medical_chronology"},
        {"id": "row-invented", "document_class": "", "envelope": {"work_kind": "demand"}},
        {"id": "row-invented", "document_class": ""},
    ],
)
def test_a_chronology_a_demand_and_a_row_of_no_kind_are_never_held_to_a_voice(tmp_path: Path, row: dict) -> None:
    """FALSIFIER: judge every slot, and a chronology or demand with a voice record laid nowhere is refused."""
    _claimed(tmp_path)
    assert result_format.voice_findings(tmp_path, row, _drafted(tmp_path)) == []


def test_an_exhibit_copy_and_a_note_are_never_held_to_a_voice(tmp_path: Path) -> None:
    _claimed(tmp_path)
    assert result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path, "Exhibit 3.docx")) == []
    assert result_format.voice_findings(tmp_path, ROW, _drafted(tmp_path, "X - Y - Z - attorney notes.docx")) == []


# The hourly line (handed.unvoiced): a delivered row's new Word document of a drafting kind, voice none or not read.


def _delivered(root: Path, row: str, files: list[tuple[str, str]], library: list[dict], delivered: bool = True) -> None:
    d = root / row
    (d / "staged").mkdir(parents=True)
    staged = {"files": [{"name": n, "kind": k} for n, k in files], "library": library}
    (d / "staged" / "staged.json").write_text(json.dumps(staged, indent=1, sort_keys=True))
    if delivered:
        (d / ".DELIVERED").write_text("")


def test_the_hourly_line_names_a_new_document_whose_drafting_voice_was_none_or_not_read(tmp_path: Path) -> None:
    """FALSIFIER: the 16 lead-route rows filed new documents with no voice and nothing hourly said so."""
    memo = {"kind": "memo"}
    _delivered(tmp_path, "01AAAA", [("Memo.docx", "new")], [{**memo, "voice": None}])
    _delivered(tmp_path, "01BBBB", [("Memo.docx", "new")], [{**memo, "voice": {"": "voice_not_read"}}])
    _delivered(tmp_path, "01CCCC", [("Memo.docx", "version"), ("A - B - C - attorney notes.docx", "new")],
               [{**memo, "voice": None}])  # fmt: skip
    _delivered(tmp_path, "01DDDD", [("Memo.docx", "new")], [{**memo, "voice": {"": "no_attorney"}}])
    _delivered(tmp_path, "01EEEE", [("Memo.docx", "new")], [memo])  # a record from before the voice was kept
    _delivered(tmp_path, "01FFFF", [("Chron.docx", "new")], [{"kind": "medical_chronology", "voice": None}])
    _delivered(tmp_path, "01GGGG", [("Memo.docx", "new")], [{**memo, "voice": None}], delivered=False)
    _delivered(tmp_path, "01HHHH", [("Exhibit 2.docx", "new")], [{**memo, "voice": None}])
    lines = [line.split(" ", 2)[2] for line in handed.unvoiced(tmp_path)]
    assert lines == ["01AAAA none", "01BBBB voice_not_read"]
    assert handed.main(["unvoiced", str(tmp_path)]) == 0 and handed.main([]) == 2


def test_the_drafting_kinds_are_the_drafting_tasks_one_list() -> None:
    """FALSIFIER: a second hand-typed list of the drafting kinds drifts from seat_task.KIND_OF's (review, 2026-12-21)."""
    from document_deliverables.support.seat_task import KIND_OF

    assert not hasattr(voice_inputs, "KINDS")
    assert all(handed.drafting(k) for k in KIND_OF) and not handed.drafting("medical_chronology")
    assert not handed.drafting("demand_letter.pre_suit")
