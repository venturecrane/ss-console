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
