"""New skills never reach an image that lacks a ``shared`` module they import (lib/skill_needs.py).

Found in review, 2027-01-01: two skills came to start through a new file of the image's, and a skills release sent by
hand to a held seat asked only about what a skill NAMES. It would have passed, and the seat's watch would have stopped
at its import with no Record entry. Each test reads the needs from skill code, as the publisher does. FALSIFIER: drop
``shared_modules_needed`` from ``paths_needed`` and each refusal below becomes a pointer written.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bin.lib import skill_needs
from bin.lib.fleet import cli
from bin.lib.fleet.r2 import image_key
from bin.lib.fleet.tick import TICK_HALT
from bin.tests.fleet_fakes import DIGEST
from bin.tests.test_fleet_pointed_skills import _world
from bin.tests.test_fleet_skills_tick import OLD, OLD_SKILLS_SHA, World, _cli_world

OPERATOR = Path(__file__).resolve().parents[2]
SHARED = OPERATOR / "hermes-smd-overlay" / "shared"
STARTERS = ("litigation-status", "negotiation-watch")
STARTER = f"{skill_needs.OVERLAY_PACK}/shared/task_starter.py"
BY_HAND = ["release", "--skills", OLD, "--only", "scott", "--past-hold"]


def _image(*without: str) -> list[str]:
    """The image's ``shared`` files as its capabilities file lists them, less ``without``."""
    return [f"{skill_needs.OVERLAY_PACK}/shared/{p.name}" for p in SHARED.glob("*.py") if p.name not in without]


def _publish(w: World, skill_dir: Path, image: list[str]) -> None:
    shared = [p for p in skill_needs.paths_needed(skill_dir) if p.startswith(skill_needs.OVERLAY_PACK)]
    w.needs = {skill_dir.name: {"paths": shared}}
    w.publish(OLD, OLD_SKILLS_SHA)
    w.r2.put_json(image_key(DIGEST, "image-capabilities.json"), {"paths": image})


def _by_hand(skill_dir: Path, image: list[str]) -> tuple[World, int]:
    """The command the release page gives for a held seat."""
    w, ctx = _cli_world()
    _publish(w, skill_dir, image)
    w.store.hold("scott", "drill", "test")
    return w, cli.main(BY_HAND, ctx=ctx)


@pytest.mark.parametrize("skill", STARTERS)
def test_by_hand_a_starter_is_refused_on_an_image_without_its_module(skill: str) -> None:
    w, code = _by_hand(OPERATOR / "skills" / skill, _image("task_starter.py"))
    assert code != 0 and w.pointer("scott") is None
    assert f"{skill}: path {STARTER}" in "\n".join(w.logs)
    w, code = _by_hand(OPERATOR / "skills" / skill, _image())
    assert code == 0 and w.pointer("scott") == OLD


@pytest.mark.parametrize("skill", STARTERS)
def test_the_controller_refuses_it_too(skill: str) -> None:
    w, ctx = _cli_world()
    _publish(w, OPERATOR / "skills" / skill, _image("task_starter.py"))
    w.store.releases["img-202610190000-11111111"]["completed_last_ring_at"] = "2026-10-27T00:00:00Z"
    assert cli.main(["release", "latest", "--tick"], ctx=ctx) == TICK_HALT
    assert w.pointer("ap-staging") is None


@pytest.mark.parametrize("skill", STARTERS)
def test_an_image_going_back_under_a_starter_is_refused(skill: str) -> None:
    assert STARTER in skill_needs.paths_needed(OPERATOR / "skills" / skill)
    w = _world(skill, "paths", STARTER, target=_image("task_starter.py"), running=_image())
    out = w.run()
    assert out.state == "failed" and w.ev.log == [] and STARTER in out.detail


def test_every_other_skill_is_still_allowed_on_the_image_before_the_starter() -> None:
    older = _image("task_starter.py")
    for d in sorted(p for p in (OPERATOR / "skills").iterdir() if p.is_dir() and p.name not in STARTERS):
        assert skill_needs.shared_modules_needed(d) <= set(older), d.name
    asks = OPERATOR / "skills" / "operator-help"
    assert skill_needs.shared_modules_needed(asks), "operator-help imports nothing shared now; pick another"
    w, code = _by_hand(asks, older)
    assert code == 0 and w.pointer("scott") == OLD


def test_a_made_up_module_imported_inside_a_function_is_refused(tmp_path: Path) -> None:
    d = tmp_path / "invented-skill"
    d.mkdir()
    (d / "helper.py").write_text("def go():\n    from shared.tide_table import high\n    return high\n")
    w, code = _by_hand(d, _image())
    assert code != 0 and w.pointer("scott") is None
    assert "invented-skill: path /app/overlay-pack/shared/tide_table.py" in "\n".join(w.logs)
