"""A kept case's document class, kept in one place whatever made the case (case_class.py). Every value here is
invented or read from the seat job's own table; no class is typed in as the rule."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from document_deliverables.support import case_class
from document_deliverables.coordinator import seat_task
from document_deliverables.support import row_home


def _folder(root: Path) -> Path:
    case = root / "drafting" / "INVENTED1"
    case.mkdir(parents=True)
    return case


def test_every_class_the_seat_task_does_can_be_stamped_bare_or_as_a_revision(tmp_path) -> None:
    """FALSIFIER: validate against a list typed here and a class the seat job's table gains is refused."""
    case = _folder(tmp_path)
    held = {p.name for p in seat_task.PACK_KINDS.iterdir() if p.is_dir()}
    classes = [c for c, k in row_home.KIND_OF.items() if k in held]
    assert classes
    for klass in classes:
        for form in (klass, f"{klass}.revise", f"revise_{klass}"):
            case_class.stamp(case, form)
            assert (
                json.loads((case / case_class.MISS).read_text())["kind"] == form
                and case_class.pack_kind(form) == row_home.KIND_OF[klass]
            )


def test_a_kind_folder_the_pack_gains_is_a_class_with_no_change_here(tmp_path, monkeypatch) -> None:
    """FALSIFIER: keep a list of classes and a kind the pack adds tomorrow cannot be stamped."""
    kinds = tmp_path / "kinds"
    (kinds / "invented_kind").mkdir(parents=True)
    monkeypatch.setattr(case_class, "PACK_KINDS", kinds)
    case = _folder(tmp_path / "cases")
    case_class.stamp(case, "invented_kind.revise")
    assert case_class.pack_kind(json.loads((case / case_class.MISS).read_text())["kind"]) == "invented_kind"


@pytest.mark.parametrize("bad", ["", "drafting", "no_such_class", ".", "..", "./discovery_set", "revise_", ".revise"])
def test_a_class_no_pack_kind_does_is_refused_and_nothing_is_written(tmp_path, bad) -> None:
    case = _folder(tmp_path)
    with pytest.raises(ValueError, match="not_a_document_class"):
        case_class.stamp(case, bad)
    assert not (case / case_class.MISS).exists()
    assert case_class.main(["stamp", str(case), bad]) == 2


def test_a_stamp_keeps_a_failed_tasks_codes_and_a_hand_laid_case_says_it_was_laid(tmp_path) -> None:
    """FALSIFIER: rewrite miss.json whole and a failed job's codes (what stopped it) are lost to the class."""
    case = _folder(tmp_path)
    (case / "miss.json").write_text(
        json.dumps({"lane": "drafting", "job": "INVENTED1", "kind": "drafting", "code": "x"})
    )
    case_class.stamp(case, "memo")
    assert json.loads((case / "miss.json").read_text()) == {
        "lane": "drafting", "job": "INVENTED1", "kind": "memo", "code": "x"
    }  # fmt: skip
    other = tmp_path / "drafting" / "INVENTED2"
    other.mkdir()
    assert case_class.main(["stamp", str(other), "memo"]) == 0
    miss = json.loads((other / "miss.json").read_text())
    assert miss["kind"] == "memo" and miss["event"] == "hand_laid" and miss["job"] == "INVENTED2"


def test_a_folder_that_is_not_there_is_never_made(tmp_path) -> None:
    with pytest.raises(ValueError, match="no_case"):
        case_class.stamp(tmp_path / "drafting" / "NONE", "memo")
    assert not (tmp_path / "drafting").exists()
