"""The switch: a merge never turns the control on, and a go that was taken back stays taken back."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from control.live import switch
from control.tests.live_world import author, go

sys.path.append(str(Path(__file__).resolve().parents[2] / "runners/jobs"))


def test_a_seat_that_says_nothing_is_off(tmp_path: Path) -> None:
    assert switch.read(tmp_path) == switch.Reading("off", why="not_authored")
    author(tmp_path, None)
    assert switch.read(tmp_path).value == "off"
    go(tmp_path, "on")
    assert switch.read(tmp_path).value == "off"


def test_a_published_on_with_no_go_on_the_seat_is_shadow(tmp_path: Path) -> None:
    author(tmp_path, "on")
    assert switch.read(tmp_path).value == "shadow"
    go(tmp_path, "on")
    assert switch.read(tmp_path).value == "on"
    go(tmp_path, "shadow", "2026-01-03T00:00:00Z")
    assert switch.read(tmp_path).value == "shadow"


def test_a_go_never_passes_the_ceiling(tmp_path: Path) -> None:
    author(tmp_path, "shadow")
    go(tmp_path, "on")
    assert switch.read(tmp_path).value == "shadow"


@pytest.mark.parametrize("lower", ["shadow", "off", None])
def test_a_ceiling_lowered_and_raised_again_needs_a_new_go(tmp_path: Path, lower: str | None) -> None:
    author(tmp_path, "on")
    go(tmp_path, "on")
    assert not switch.note_lowered(tmp_path)
    author(tmp_path, lower)
    assert switch.note_lowered(tmp_path)
    assert not switch.note_lowered(tmp_path)
    author(tmp_path, "on")
    assert switch.read(tmp_path).value == "shadow"
    go(tmp_path, "on", "2099-01-01T00:00:00Z")
    assert switch.read(tmp_path).value == "on"


@pytest.mark.parametrize("name", [switch.AUTHORED, switch.RUNTIME, switch.LOWERED])
def test_a_file_that_cannot_be_read_takes_nothing_new_and_is_not_sure(tmp_path: Path, name: str) -> None:
    author(tmp_path, "on")
    go(tmp_path, "on")
    (tmp_path / name).write_text("{ not this")
    said = switch.read(tmp_path)
    assert (said.value, said.sure) == ("off", False)
    assert not switch.note_lowered(tmp_path)


@pytest.mark.parametrize(("bare", "means"), [("on", "on"), ("off", "off"), ("'on'", "on"), ("shadow", "shadow")])
def test_the_validator_and_the_reader_read_the_same_words(bare: str, means: str) -> None:
    import yaml
    from jobs import lane_proof

    said = yaml.safe_load(f"request_control: {bare}")
    assert switch.ceiling(said) == lane_proof.control_ceiling(said) == means
    assert (switch.KEY, switch.READER_KEY, switch.EVENT, switch.VALUES) == (
        lane_proof.CONTROL_KEY,
        lane_proof.CONTROL_READER_KEY,
        lane_proof.CONTROL_EVENT,
        lane_proof.CONTROL_VALUES,
    )
    assert (switch.AUTHORED, switch.RUNTIME) == (lane_proof.AUTHORED_NAME, lane_proof.RUNTIME_NAME)


def test_what_one_request_may_cost_is_authored_or_the_control_is_off(tmp_path: Path) -> None:
    author(tmp_path, "shadow")
    assert switch.read(tmp_path).request_usd == 5.0
    for wrong in (None, 0, -1, True, "5"):
        with pytest.raises(ValueError, match=switch.REQUEST_KEY):
            switch.request_usd({switch.REQUEST_KEY: wrong})


def test_the_gate_and_the_command_that_turns_it_on_read_one_file() -> None:
    from jobs import lane_proof_cli

    assert switch.WORKSPACE_READY == lane_proof_cli.CONTROL_WORKSPACE_READY


def test_a_files_name_is_made_one_the_broker_takes() -> None:
    from control.live import reply_files

    assert reply_files.plain("Lamp count: 9/2030 [final].PDF") == "Lamp count 9 2030 final.pdf"
    assert reply_files.plain("///.pdf") == "document.pdf"
    assert len(reply_files.plain("a" * 400)) == reply_files.NAME_MAX + len(".pdf")
