"""A kind whose library holds finished examples and no base takes its own newest example as the base, and asks
no one: it is still the firm's own document. Only no base and no example asks (documents/job.py
``asks_for_library``; seat_calls.py ``op_library``; rehearse_job.py ``base_from_examples``). Every file is
invented."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from packs.law_ca.documents import job
from workrunner.api import Ask, Done, NeedHelp
from workrunner_adapters.rehearse_job import base_from_examples
from workrunner_adapters.seat_calls import RealSeat

KIND = "legal_memo"  # a kind that is not the demand


def _entry(data: bytes, at: str, set_type: str | None = None) -> dict[str, Any]:
    return {"data": base64.b64encode(data).decode(), "attorney": None, "set_type": set_type, "accepted_at": at}


class _Seat(RealSeat):
    """RealSeat with the library read from memory, never over ssh."""

    def __init__(self, library: dict[str, Any]) -> None:
        self.library = library

    def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
        return type("Done", (), {"stdout": ("@@SEAT@@" + json.dumps(self.library)).encode(), "returncode": 0})()


def _lay(tmp: Path, library: dict[str, Any]) -> tuple[dict[str, Any], list[bytes]]:
    (tmp / "b").mkdir()
    (tmp / "e").mkdir()
    got = _Seat(library).op_library(KIND, str(tmp / "b"), str(tmp / "e"))
    return got, [p.read_bytes() for p in sorted((tmp / "b").glob("*.docx"))]


class _Ctx:
    """The library step's reads: the counts the seat laid out, and no examples folder."""

    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts

    def inputs(self) -> dict[str, Any]:
        return {"matter": "100001", "ask": "Please draft a memo."}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library":
            return dict(self.counts)
        return {"path": "/nonexistent/examples"}  # no reference laid out: the format step has nothing to read


def test_a_memo_kind_with_one_example_and_no_base_takes_the_example_as_its_base_and_asks_no_one(
    tmp_path: Path,
) -> None:
    got, base = _lay(tmp_path, {"ok": True, "base": [], "examples": [_entry(b"PK the firm's memo", "2026-11-01")]})
    assert got == {"ok": True, "base": 1, "examples": 1} and base == [b"PK the firm's memo"]
    assert not job.library_empty(0, 1)
    out = _memo_job()._library(_Ctx({"base": 0, "examples": 1}))
    assert not isinstance(out, Ask)


def test_the_newest_example_is_the_base(tmp_path: Path) -> None:
    library = {
        "ok": True,
        "base": [],
        "examples": [
            _entry(b"PK older", "2026-10-01"),
            _entry(b"PK newest", "2026-12-01"),
            _entry(b"PK mid", "2026-11-01"),
        ],
    }
    _got, base = _lay(tmp_path, library)
    assert base == [b"PK newest"]


def test_no_base_and_no_example_is_held_for_smd_and_asks_no_one(tmp_path: Path) -> None:
    """FALSIFIER: take a base from nothing and a job runs with no firm document at all. And no client loops
    (2026-12-11): the hold is SMD's, never a question to the firm."""
    got, base = _lay(tmp_path, {"ok": True, "base": [], "examples": []})
    assert got == {"ok": True, "base": 0, "examples": 0} and base == []
    assert job.library_empty(0, 0)
    out = _memo_job()._library(_Ctx({"base": 0, "examples": 0}))
    assert isinstance(out, NeedHelp) and out.stop_code == job.LIBRARY_EMPTY and not isinstance(out, Ask)


def test_a_real_base_wins_over_any_example(tmp_path: Path) -> None:
    library = {"ok": True, "base": [_entry(b"PK the base", "2026-01-01")], "examples": [_entry(b"PK ex", "2026-12-01")]}
    got, base = _lay(tmp_path, library)
    assert got == {"ok": True, "base": 1, "examples": 1} and base == [b"PK the base"]


def test_a_rehearsal_with_no_base_takes_its_newest_example_and_a_given_base_wins(tmp_path: Path) -> None:
    base, examples = tmp_path / "base", tmp_path / "examples"
    base.mkdir()
    examples.mkdir()
    (examples / "a.docx").write_bytes(b"PK old")
    (examples / "b.docx").write_bytes(b"PK new")
    os.utime(examples / "a.docx", (1, 1))
    base_from_examples(base, examples)
    assert [p.read_bytes() for p in base.glob("*.docx")] == [b"PK new"]
    given = tmp_path / "given"
    given.mkdir()
    (given / "base.docx").write_bytes(b"PK given")
    base_from_examples(given, examples)
    assert [p.read_bytes() for p in given.glob("*.docx")] == [b"PK given"]


def _memo_job() -> job.Job:
    from workrunner.core.registry import load_plugin

    kind = Path(job.__file__).resolve().parents[1] / "kinds" / KIND / "plugin.py"
    return load_plugin(kind, "_example_as_base_memo").JOB


def test_the_library_step_proceeds_on_an_example_alone() -> None:
    out = _memo_job()._library(_Ctx({"base": 0, "examples": 1}))
    assert isinstance(out, Done), out
