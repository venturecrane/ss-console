"""A lasting rule the seat never took, listed for SMD by id and code only (result_preferences.py). Every row here is
invented."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from document_deliverables.support import result_preferences as rp

ROW = "01PPPPPPPPPPPPPPPPPPPPPPPP"


def _left(tmp_path: Path, text: str, row: str = ROW) -> None:
    (tmp_path / row).mkdir()
    (tmp_path / row / rp.DROPPED).write_text(text)


def test_each_rule_the_seat_did_not_take_is_a_line_and_the_sentinel_is_last(tmp_path: Path) -> None:
    _left(tmp_path, json.dumps([{"answer": 1, "code": rp.NOT_KEPT}, {"answer": 3, "code": rp.NOT_KEPT}]))
    (tmp_path / "01QUIETQUIETQUIETQUIETQUIE").mkdir()
    *lines, end = rp.listed(tmp_path)
    assert [ln.split()[2:] for ln in lines] == [[ROW, "not_kept"]] * 2 and end == "PREFERENCESLISTED"


@pytest.mark.parametrize("text", ['[{"answer": 1, "co', '{"answer": 1}', ""])
def test_a_record_that_cannot_be_read_is_listed_unreadable_never_clean(tmp_path: Path, text: str) -> None:
    """FALSIFIER: read a truncated record as an empty list, and the listing prints its sentinel and nothing else."""
    _left(tmp_path, text)
    assert [ln.split()[2:] for ln in rp.listed(tmp_path)[:-1]] == [[ROW, rp.UNREADABLE]]


def test_a_record_whose_time_cannot_be_read_is_listed_as_of_now(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: listed at epoch 0, the triage read it as two days old and dropped it unseen."""
    _left(tmp_path, "[]")
    real = Path.stat

    def stat(self: Path, *a: object, **k: object):
        if self.name == rp.DROPPED:
            raise PermissionError("denied")
        return real(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "stat", stat)
    (line,) = rp.listed(tmp_path)[:-1]
    assert line.split()[3] == rp.UNREADABLE and abs(int(line.split()[1]) - time.time()) < 60


def test_nothing_to_list_and_no_folder_still_say_the_listing_ran(tmp_path: Path) -> None:
    assert rp.listed(tmp_path) == rp.listed(tmp_path / "none") == ["PREFERENCESLISTED"]


def test_what_an_earlier_release_left_is_still_listed(tmp_path: Path) -> None:
    """FALSIFIER: read only the code written now, and rules a live workspace already failed to keep go quiet."""
    dropped = ["not_store_kind", "too_many", "not_checked", "not_kept", "nobody_wrote_this"]
    _left(tmp_path, json.dumps([{"answer": n, "code": code} for n, code in enumerate(dropped, 1)]))
    (tmp_path / ROW / "finish").mkdir()
    states = [("kept", 1), ("refused", 1), ("retry", 1), ("retry", 4), ("not_theirs", 1)]
    recorded = json.dumps([{"kind": "memo", "state": s, "tries": n} for s, n in states])
    (tmp_path / ROW / rp.EARLIER).write_text(recorded)
    told = [ln.split()[3] for ln in rp.listed(tmp_path)[:-1]]
    assert told == [*dropped[:4], "seat_refused", "seat_unanswered", "seat_unanswered"]
    (tmp_path / ROW / rp.EARLIER).write_text("[{")
    assert [ln.split()[3] for ln in rp.listed(tmp_path)[:-1]] == [*dropped[:4], rp.UNREADABLE]
