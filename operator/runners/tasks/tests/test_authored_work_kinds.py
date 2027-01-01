"""The daemon starts only the kinds of work the seat authors (ADR 0100)."""

from __future__ import annotations

import types
from pathlib import Path

from tasks import demand_work_kind, drafting_work_kind, work_kind_modules, litigation_work_kind, negotiation_work_kind
from tasks.medchron import work_kind as medchron_work_kind


def _record_starts(monkeypatch) -> list[str]:
    started: list[str] = []
    for name, module in (
        ("demand", demand_work_kind),
        ("drafting", drafting_work_kind),
        ("litigation", litigation_work_kind),
        ("negotiation", negotiation_work_kind),
        ("medchron", medchron_work_kind),
    ):
        monkeypatch.setattr(module, "start_work_kind", lambda *_a, _n=name, **_k: started.append(_n))
    return started


def test_only_the_authored_work_kinds_start(monkeypatch) -> None:
    started = _record_starts(monkeypatch)
    monkeypatch.setenv(work_kind_modules.AUTHORED_ENV, "medchron,litigation")  # the entrypoint passes a comma list
    work_kind_modules.start_work_kinds(object(), stop=lambda: True, poll_seconds=1.0)
    # The chronology and demand kinds of work start whatever the seat authors, as they
    # did when main started them itself (lanes.UNGATED); demand gates on its queue env.
    assert started == ["demand", "litigation", "medchron"]


def test_a_seat_that_authors_no_work_kind_starts_none(monkeypatch) -> None:
    started = _record_starts(monkeypatch)
    monkeypatch.setenv(work_kind_modules.AUTHORED_ENV, "")
    work_kind_modules.start_work_kinds(object(), stop=lambda: True, poll_seconds=1.0)
    assert started == ["demand", "medchron"]  # lanes.UNGATED only


def test_an_entrypoint_from_before_the_list_starts_every_work_kind(monkeypatch) -> None:
    """Unset (an older image's entrypoint) keeps the old behaviour: a client kind never drops on an upgrade."""
    started = _record_starts(monkeypatch)
    monkeypatch.delenv(work_kind_modules.AUTHORED_ENV, raising=False)
    work_kind_modules.start_work_kinds(object(), stop=lambda: True, poll_seconds=1.0)
    assert started == ["demand", "drafting", "litigation", "negotiation", "medchron"]


def test_a_work_kind_not_started_leaves_no_beat_behind(monkeypatch, tmp_path: Path) -> None:
    """An earlier boot's beat would read as a live kind of work to the release busy gate.

    FALSIFIER: drop _forget and drafting-heartbeat.json is still there.
    """
    _record_starts(monkeypatch)
    for f in ("drafting-heartbeat.json", "drafting-tick", "note-heartbeat.json"):
        (tmp_path / f).write_text("{}")
    monkeypatch.setenv(work_kind_modules.AUTHORED_ENV, "note")
    work_kind_modules.start_work_kinds(types.SimpleNamespace(run_dir=tmp_path), stop=lambda: True, poll_seconds=1.0)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["note-heartbeat.json"]
