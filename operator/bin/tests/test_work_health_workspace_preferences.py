"""Signers' preferences not kept, in the hourly triage (bin/lib/work_health_workspace_preferences.py, read in
work_health_workspace_tasks.py's listing). `fly` is replaced by a fake runner; every row id and time is invented. The
lines themselves come from result_preferences.listed, tested in document_deliverables/support/tests/test_result_preferences.py."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bin.lib import work_health_owed as owed
from bin.lib import work_health_workspace_preferences as prefs
from bin.lib import work_health_workspace_tasks as tasks
from bin.lib.seat_names import known_row

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)
BEFORE = json.loads((Path(__file__).parent / "fixtures" / "hourly_codes_listed_before.json").read_text())
ROW = "01PPPPPPPPPPPPPPPPPPPPPPPP"
AT = int((NOW - timedelta(hours=1)).timestamp())
OLD = int((NOW - prefs.WITHIN - timedelta(hours=1)).timestamp())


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


def _listing(lines: str, listed: bool = True) -> str:
    return (
        f"{lines}VOICELISTED\nSTRUCTURELISTED\n{'PREFERENCESLISTED' + chr(10) if listed else ''}EIGHTLISTED\nLISTED\n"
    )


def test_each_preference_not_kept_is_an_item_per_row_and_code(tmp_path: Path) -> None:
    """FALSIFIER: a rule the seat never took left nothing anywhere, or the same row was raised twice."""
    lines = (
        f"PREFERENCE {AT} {ROW} not_kept\nPREFERENCE {AT} {ROW} not_kept\nPREFERENCE {AT} {ROW} unreadable\n"
        f"PREFERENCE {OLD} 01OLDOLDOLDOLDOLDOLDOLDOLD not_kept\nPREFERENCE {AT} {ROW} a_code_nobody_prints\n"
        "PREFERENCE bad row words\n"
    )
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(_listing(lines)))
    got = sorted(i.key for i in items if i.kind == prefs.KIND)
    assert [k.rsplit(":", 1)[1] for k in got] == ["not_kept", "unreadable"]
    assert all(ROW in k for k in got)
    assert gaps == {}


def test_every_code_the_hourly_check_listed_before_is_listed_still(tmp_path: Path) -> None:
    """``BEFORE`` was read by program from the release before, whose words are heard as today's. FALSIFIER: take a code out, and its rows go quiet."""
    codes = BEFORE["preferences"]
    lines = "".join(f"PREFERENCE {AT} {ROW} {code}\n" for code in codes)
    items, _gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(_listing(lines)))
    assert len(codes) == 7 and {i.key.rsplit(":", 1)[1] for i in items if i.kind == prefs.KIND} == set(codes)
    what, todo = ({known_row({"kind": kind})["kind"] for kind in BEFORE[of]} for of in ("owed_what", "owed_todo"))
    assert what <= set(owed._WHAT) and todo <= set(owed._TODO)


def test_a_listing_whose_preferences_did_not_run_is_a_gap_never_clean(tmp_path: Path) -> None:
    for listed in (False, True):
        _, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / f"c{listed}.json", _runner(_listing("", listed)))
        said = [g for lines in gaps.values() for g in lines if g == prefs.GAP]
        assert bool(said) is not listed


def test_the_shell_half_with_no_checkout_prints_no_sentinel_and_never_fails(tmp_path: Path) -> None:
    done = subprocess.run(  # noqa: S603 - runs our own listing in tmp_path
        ["bash", "-c", prefs.COMMAND + "echo END"],
        capture_output=True,
        text=True,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        check=False,
    )
    assert done.returncode == 0 and "PREFERENCESLISTED" not in done.stdout and done.stdout.strip() == "END"
