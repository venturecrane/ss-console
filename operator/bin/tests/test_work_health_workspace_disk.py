"""The ops workspace disk check in the hourly triage
(bin/lib/work_health_workspace_disk.py, work-health.py --machines).

Each case has its falsifier beside it: 85% used is an item, 84% is silence.
`fly` is replaced by a fake runner that answers `machine list` and `ssh ... df`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from bin.lib import work_health_mail as mail
from bin.lib import work_health_workspace_disk as disk

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 17, 0, tzinfo=UTC)
SIZE_KB = 154_000_000  # about 147 GB


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "operator" / "ops-machine"
    d.mkdir(parents=True)
    (d / "workspaces.json").write_text(
        json.dumps({"workspaces": {"example-firm": {"app": "ops-example-firm", "seat_app": "hermes-example-firm"}}})
    )
    return tmp_path


def _df(pct: int) -> str:
    used = SIZE_KB * pct // 100
    return (
        "Filesystem     1024-blocks      Used Available Capacity Mounted on\n"
        f"/dev/vdc        {SIZE_KB} {used} {SIZE_KB - used}      {pct}% /home/ops\n"
    )


def _runner(state: str = "started", pct: int = 50, ssh_rc: int = 0, calls: list | None = None):
    def run(argv, env):
        if calls is not None:
            calls.append(argv)
        if argv[1:3] == ["machine", "list"]:
            return 0, json.dumps([{"id": "m1", "state": state}])
        if argv[1:3] == ["ssh", "console"]:
            return ssh_rc, _df(pct) if ssh_rc == 0 else ""
        return 1, ""

    return run


def test_parse_df_reads_the_capacity_column() -> None:
    assert disk.parse_df(_df(85)) == {"used_pct": 85, "avail_kb": SIZE_KB - SIZE_KB * 85 // 100, "size_kb": SIZE_KB}
    assert disk.parse_df("") is None
    assert disk.parse_df("Error: no such app\n") is None


def test_the_flag_fires_at_85_percent(tmp_path: Path) -> None:
    items, gaps = disk.items(_repo(tmp_path), NOW, tmp_path / "cache.json", _runner(pct=85))
    assert [(i.seat, i.kind) for i in items] == [("example-firm", "workspace_disk")]
    assert "85% full" in items[0].what and "ops-example-firm" in items[0].what
    assert gaps == {}


def test_the_flag_is_silent_at_84_percent(tmp_path: Path) -> None:
    items, gaps = disk.items(_repo(tmp_path), NOW, tmp_path / "cache.json", _runner(pct=84))
    assert items == [] and gaps == {}


def test_a_stopped_workspace_is_never_woken_and_its_last_reading_stands(tmp_path: Path) -> None:
    repo, cache = _repo(tmp_path), tmp_path / "cache.json"
    disk.items(repo, NOW, cache, _runner(pct=91))
    calls: list = []
    items, gaps = disk.items(repo, NOW, cache, _runner(state="stopped", calls=calls))
    assert [c[1:3] for c in calls] == [["machine", "list"]]  # no ssh, no start
    assert [i.kind for i in items] == ["workspace_disk"] and gaps == {}


def test_a_stopped_workspace_never_read_says_nothing(tmp_path: Path) -> None:
    items, gaps = disk.items(_repo(tmp_path), NOW, tmp_path / "cache.json", _runner(state="stopped"))
    assert items == [] and gaps == {}


def test_an_unreadable_running_workspace_is_a_gap_never_an_all_clear(tmp_path: Path) -> None:
    items, gaps = disk.items(_repo(tmp_path), NOW, tmp_path / "cache.json", _runner(ssh_rc=1))
    assert items == []
    assert gaps == {"example-firm": ["workspace disk not checked: df on ops-example-firm gave no reading."]}


def test_a_full_workspace_is_new_once_then_still_open(tmp_path: Path) -> None:
    """Deduped like a stuck or failed task: one stable key per workspace."""
    repo, cache = _repo(tmp_path), tmp_path / "cache.json"
    first, _ = disk.items(repo, NOW, cache, _runner(pct=90))
    new, _still, state = mail.split_new(first, None, None, NOW)
    assert len(new) == 1
    later = NOW.replace(hour=18)
    second, _ = disk.items(repo, later, cache, _runner(pct=92))
    new, still, _ = mail.split_new(second, mail.dump_state(state), NOW, later)
    assert new == [] and len(still) == 1


def test_the_workspace_token_is_used_when_held(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OPS_FLY_TOKEN__EXAMPLE_FIRM", "scoped")
    seen: list = []

    def run(argv, env):
        seen.append(env.get("FLY_API_TOKEN"))
        return _runner(pct=10)(argv, env)

    disk.items(_repo(tmp_path), NOW, tmp_path / "cache.json", run)
    assert seen and all(t == "scoped" for t in seen)
