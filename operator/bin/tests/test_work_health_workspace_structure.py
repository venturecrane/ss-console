"""Rows held by the check on the firm's own sections and tables, in the hourly triage
(bin/lib/work_health_workspace_structure.py, read in work_health_workspace_tasks.py's listing). `fly` is replaced by
a fake runner; every row id, name and time is invented. The judging itself is result_structure.held, tested in
document_deliverables/support/tests/test_result_structure.py."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bin.lib import work_health_workspace_structure as structure
from bin.lib import work_health_workspace_tasks as tasks

UTC = timezone.utc
NOW = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
ROW = "01SSSSSSSSSSSSSSSSSSSSSSSS"
OTHER = "01TTTTTTTTTTTTTTTTTTTTTTTT"


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "operator" / "ops-machine"
    d.mkdir(parents=True, exist_ok=True)
    (d / "workspaces.json").write_text(
        json.dumps({"workspaces": {"example-firm": {"app": "ops-example-firm", "seat_app": "hermes-example-firm"}}})
    )
    return tmp_path


def _runner(listing: str):
    def run(argv, env):
        if argv[1:3] == ["machine", "list"]:
            return 0, json.dumps([{"id": "m1", "state": "started"}])
        if argv[1:3] == ["ssh", "console"]:
            return 0, listing
        return 1, ""

    return run


HELD = f"STRUCTURE {ROW} section_added\nSTRUCTURE {ROW} table_rows_keyed_differently\nVOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"


def test_parse_groups_codes_by_row_and_keeps_only_the_shape() -> None:
    text = f"STRUCTURE {ROW} section_added\nSTRUCTURE {ROW} section_added\nSTRUCTURE bad row words\nSTRUCTURELISTED\n"
    assert structure.parse(text) == {ROW: ["section_added"]}
    assert structure.parse(f"STRUCTURE {ROW} section_added\n") is None


def test_a_row_held_past_the_bound_is_a_miss_once_it_has_waited(tmp_path: Path) -> None:
    """FALSIFIER: without these lines a draft held on the firm's structure sits unfiled with nothing hourly saying so.
    Inside the bound (a lead fixing its paper) it is no item; seen again past it, the first sighting stands."""
    repo, cache = _repo(tmp_path), tmp_path / "c.json"
    items, gaps = tasks.items(repo, NOW, cache, _runner(HELD))
    assert [i for i in items if i.kind == structure.KIND] == [] and gaps == {}
    later = NOW + structure.HELD_AFTER + timedelta(hours=1)
    items, gaps = tasks.items(repo, later, cache, _runner(HELD))
    (it,) = [i for i in items if i.kind == structure.KIND]
    assert ROW in it.key and gaps == {}
    assert it.what.startswith("MISS: row") and "(section_added, table_rows_keyed_differently)" in it.what
    assert "held 3 hours" in it.what and "ops example-firm" in it.todo


def test_a_row_whose_check_passes_is_no_longer_listed(tmp_path: Path) -> None:
    repo, cache = _repo(tmp_path), tmp_path / "c.json"
    tasks.items(repo, NOW, cache, _runner(HELD))
    later = NOW + timedelta(hours=5)
    cleared = (
        f"STRUCTURE {OTHER} section_missing\nVOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"
    )
    items, _ = tasks.items(repo, later, cache, _runner(cleared))
    assert [i for i in items if i.kind == structure.KIND] == []  # OTHER is seen for the first time now


def test_a_listing_whose_structure_check_did_not_run_is_a_gap_never_clean(tmp_path: Path) -> None:
    for listing, gap in (
        ("VOICELISTED\nLISTED\n", True),
        ("VOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n", False),
    ):
        _, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / f"c{gap}.json", _runner(listing))
        said = [g for lines in gaps.values() for g in lines if g == structure.GAP]
        assert bool(said) is gap, (listing, gaps)


def test_the_command_prints_nothing_on_a_workspace_with_no_checkout(tmp_path: Path) -> None:
    """The shell half run for real: with no checkout or venv it prints no STRUCTURELISTED (a gap) and never fails."""
    home = tmp_path / "home"
    (home / "workrunner").mkdir(parents=True)
    argv = ["bash", "-c", structure.COMMAND + "echo LISTED"]
    out = subprocess.run(argv, env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)  # noqa: S603 - runs our own listing in tmp_path
    assert (out.returncode, out.stdout) == (0, "LISTED\n")
    assert "result_structure held" in tasks.LIST


def test_a_row_filed_past_a_structure_refusal_is_an_item_at_once_never_said_to_be_held(tmp_path: Path) -> None:
    """FALSIFIER: read as a held row, it would wait two hours and then say nothing was filed, which is false."""
    repo, cache = _repo(tmp_path), tmp_path / "c.json"
    listing = (
        f"STRUCTURE {OTHER} {structure.PASSED}\nVOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"
    )
    items, gaps = tasks.items(repo, NOW, cache, _runner(listing))
    (it,) = [i for i in items if i.kind in (structure.KIND, structure.PASSED_KIND)]
    assert it.kind == structure.PASSED_KIND and OTHER in it.key and gaps == {}
    assert "was filed" in it.what and "nothing is filed" not in it.what and "ops example-firm" in it.todo


def test_a_stock_gap_is_an_item_at_once_naming_the_row_and_the_kind(tmp_path: Path) -> None:
    """FALSIFIER: read STRUCTURE lines only and a paper compared with nothing, its kind missing from the firm's
    library, is a line nobody at SMD sees."""
    listing = f"STOCKGAP {ROW} harbor_petition\nSTOCKGAP bad row words\nVOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"
    assert structure.stock_gaps(listing) == {ROW: ["harbor_petition"]}
    assert structure.stock_gaps(f"STOCKGAP {ROW} harbor_petition\n") == {}  # the listing did not run
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))
    (it,) = [i for i in items if i.kind == structure.GAP_KIND]
    assert ROW in it.key and "harbor_petition" in it.key and "harbor_petition" in it.what and gaps == {}
