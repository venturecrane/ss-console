"""The workspace's readiness at no cost: every gate said, and the last line only when all are open. All invented."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from control import ready


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """A workspace with everything it needs."""
    settings = tmp_path / "reader-settings.json"
    settings.write_text("{}")
    seat: dict[str, Any] = {"ok": True, "offers": []}
    runs = {"release": ready.commit(), "ok": False}
    setup = SimpleNamespace(
        memory=tmp_path / "memory",
        seat=SimpleNamespace(offers=lambda: seat, ready=lambda at: runs | {"told": at}),
        pack="lamps",
        parts_for=lambda row: row["pack"],
    )
    monkeypatch.setattr(ready, "pins", lambda: None)
    monkeypatch.setattr(ready, "signed_in", lambda: None)
    monkeypatch.setattr(ready, "READER_SETTINGS", settings)
    monkeypatch.setattr(ready, "_authored", lambda: setup)
    monkeypatch.setattr(ready, "_setup", lambda: setup)
    return SimpleNamespace(runs=runs, seat=seat, setup=setup, settings=settings)


def said() -> tuple[int, list[str]]:
    lines: list[str] = []
    return ready.main(lines.append), lines


def test_the_last_line_names_the_commit_when_every_gate_is_open(opened: SimpleNamespace) -> None:
    code, lines = said()
    assert code == 0, lines
    assert lines[-1] == f"{ready.SENTINEL} {ready.commit()}"
    assert "ok every_state" in lines and "ok seat" in lines


def test_a_gate_that_is_shut_is_named_and_the_last_line_is_not_there(
    opened: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ready, "every_state", lambda: None)
    opened.seat.update(ok=False, error="control_off")
    opened.settings.unlink()
    code, lines = said()
    assert code == 1
    assert "GAP seat control_off" in lines and "GAP reader_settings FileNotFoundError" in lines
    assert not any(ln.startswith(ready.SENTINEL) for ln in lines)


@pytest.mark.parametrize(
    ("answer", "gap"),
    [({"release": "0" * 40}, "the_seat_runs_another_commit"), ({"error": "not_reached"}, "not_reached")],
)
def test_a_seat_that_was_not_told_or_runs_another_commit_is_a_gap(
    opened: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, answer: dict[str, str], gap: str
) -> None:
    monkeypatch.setattr(ready, "every_state", lambda: None)
    opened.runs.clear()
    opened.runs.update(answer)
    code, lines = said()
    assert code == 1 and lines[-1] == f"GAP told_the_seat {gap}"


def test_a_workspace_with_no_control_is_a_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    from control.live import workspace

    monkeypatch.setattr(workspace, "of_this_workspace", lambda: None)
    monkeypatch.setattr(ready, "every_state", lambda: None)
    monkeypatch.setattr(ready, "signed_in", lambda: None)
    code, lines = said()
    assert code == 1 and "GAP authored no_control_set_up" in lines


def test_a_package_missing_or_at_another_version_is_a_gap(tmp_path: Path) -> None:
    listed = tmp_path / "pins.txt"
    listed.write_text(f"pytest=={pytest.__version__} \\\n    --hash=sha256:aa\n")
    ready.pins(listed)
    for text, code in (
        ("pytest==0.0.1\n", "another_version:pytest"),
        ("no-such-lamp==1\n", "not_installed:no-such-lamp"),
    ):
        listed.write_text(text)
        with pytest.raises(ready.Gap, match=code):
            ready.pins(listed)


def test_no_key_is_a_gap() -> None:
    ready.signed_in(("true",))
    with pytest.raises(ready.Gap, match="no_key"):
        ready.signed_in(("false",))
