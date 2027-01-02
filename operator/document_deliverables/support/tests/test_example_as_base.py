"""A kind whose library holds finished examples and no base takes its own newest example as the base: it is still
the firm's own document (seat_calls.py ``op_library``). Every file is invented."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from document_deliverables.seat.calls.seat_calls import RealSeat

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


def test_a_memo_kind_with_one_example_and_no_base_takes_the_example_as_its_base(tmp_path: Path) -> None:
    got, base = _lay(tmp_path, {"ok": True, "base": [], "examples": [_entry(b"PK the firm's memo", "2026-11-01")]})
    assert got == {"ok": True, "base": 1, "examples": 1} and base == [b"PK the firm's memo"]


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


def test_no_base_and_no_example_is_none_of_either(tmp_path: Path) -> None:
    """FALSIFIER: take a base from nothing and a task runs with no firm document at all."""
    got, base = _lay(tmp_path, {"ok": True, "base": [], "examples": []})
    assert got == {"ok": True, "base": 0, "examples": 0, "kinds": []} and base == []


def test_a_real_base_wins_over_any_example(tmp_path: Path) -> None:
    library = {"ok": True, "base": [_entry(b"PK the base", "2026-01-01")], "examples": [_entry(b"PK ex", "2026-12-01")]}
    got, base = _lay(tmp_path, library)
    assert got == {"ok": True, "base": 1, "examples": 1} and base == [b"PK the base"]
