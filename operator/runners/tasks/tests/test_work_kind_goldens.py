"""Each kind's record of an ORDINARY completed task, compared with goldens.

``goldens/lane_endings/<case>.json`` holds what each kind of work sent its broker and
wrote to its state file (the wake text included) for one ordinary task, captured
before the 2026-11-10 money fixes. A change to how a kind of work runs or records a task
must leave these equal, except the paths ``allowed-changes.json`` names for
that case. Each case runs the kind's real class through the same test kit its
own suite uses. Set ``TASKS_WRITE_ENDING_GOLDENS=1`` to rewrite them (and then
read the diff).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

import goldens_kit as gk
import pytest

GOLDENS = Path(__file__).resolve().parent / "goldens" / "lane_endings"
ALLOWED = json.loads((GOLDENS / "allowed-changes.json").read_text(encoding="utf-8"))


def _normal(tmp_path: Path, doc: Any) -> Any:
    text = json.dumps(doc, sort_keys=True, default=str)
    return json.loads(text.replace(str(tmp_path), "<TMP>"))


def _diffs(a: Any, b: Any, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for k in sorted(set(a) | set(b)):
            sub = f"{path}.{k}" if path else str(k)
            out += [sub] if (k in a) != (k in b) else _diffs(a[k], b[k], sub)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diffs(x, y, f"{path}.{i}" if path else str(i))]
    return [] if a == b else [path or "<root>"]


def _demand(tmp_path: Path, mp: Any) -> tuple[Any, Any]:
    import test_demand_work_kind as t

    work_kind, client = t._work_kind(tmp_path)
    jid = t._submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    return client.records, work_kind._daemon_state(jid)


def _drafting(tmp_path: Path, mp: Any) -> tuple[Any, Any]:
    import test_drafting_work_kind as t

    work_kind, client = t._work_kind(tmp_path)
    jid = t._submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    return client.records, work_kind._daemon_state(jid)


def _litigation(tmp_path: Path, mp: Any, held: bool = False) -> tuple[Any, Any]:
    import test_litigation_work_kind as t

    work_kind, client = t._work_kind(tmp_path, script=t.HELD) if held else t._work_kind(tmp_path)
    jid = t._submit(work_kind, client)
    assert work_kind.tick() == ("held" if held else "delivered")
    return client.records, work_kind._daemon_state(jid)


def _negotiation(tmp_path: Path, mp: Any) -> tuple[Any, Any]:
    import test_negotiation_work_kind as t

    notices = [{"matter_id": "m", "matter_number": "1", "status": "entered", "text": "x"}] * 2
    work_kind, client = t._work_kind(tmp_path, notices, [t.N1, t.N2])
    assert work_kind.tick() == "delivered"
    return client.records, work_kind._daemon_state(t.TASK)


CASES: dict[str, Callable[[Path, Any], tuple[Any, Any]]] = {
    "demand": _demand,
    "drafting": _drafting,
    "litigation": _litigation,
    "litigation_held": lambda p, mp: _litigation(p, mp, held=True),
    "negotiation": _negotiation,
}


def test_every_golden_has_a_case_and_an_allowed_list():
    files = {p.stem for p in GOLDENS.glob("*.json")} - {"allowed-changes"}
    gone = gk.removed("lane_endings")
    assert files == set(CASES) == set(ALLOWED) - {"_why"} - gone
    assert not gone & files, "a golden named removed is still on disk"


@pytest.mark.parametrize("case", sorted(CASES))
def test_an_ordinary_task_records_what_the_golden_holds(tmp_path, monkeypatch, case):
    """MUTATION: change what any kind records for an ordinary task and its case fails."""
    records, state = CASES[case](tmp_path, monkeypatch)
    got = _normal(tmp_path, {"records": records, "state": state})
    path = GOLDENS / f"{case}.json"
    if os.environ.get("TASKS_WRITE_ENDING_GOLDENS"):
        path.write_text(json.dumps(got, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    want = _normal(tmp_path, json.loads(path.read_text(encoding="utf-8")))
    # Only this change's own entries: one the merge-base carried excuses nothing.
    allowed = (
        ALLOWED[case] if os.environ.get("TASKS_WRITE_ENDING_GOLDENS") else gk.reviewed_allowed("lane_endings")[case]
    )
    assert [d for d in _diffs(want, got) if d not in allowed] == []
