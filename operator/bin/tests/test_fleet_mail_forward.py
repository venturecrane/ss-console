"""An email on its way into the gateway holds a release, so no stop cuts off the turn it starts.

The poller half (the order it writes and looks in) is
``hermes-smd-overlay/tests/test_release_hold.py``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bin.lib.fleet import busy
from bin.lib.fleet.runner import Result
from bin.lib.fleet.smoke import Check
from bin.tests.test_fleet_release import World
from bin.tests.test_fleet_workspace_calls import HERE, _at, _facts


def _probe(tmp_path: Path) -> dict:
    run = tmp_path / "run" / "jobs"
    run.mkdir(parents=True, exist_ok=True)
    src = _at((HERE / "remote_busy_probe.py").read_text(encoding="utf-8"), run)
    src = src.replace('"/opt/data/', f'"{tmp_path}/data/').replace('PROC = "/proc"', f'PROC = "{tmp_path}/proc"')
    out = subprocess.run([sys.executable, "-I", "-"], input=src, capture_output=True, text=True, timeout=30, check=True)
    return busy.parse_probe(out.stdout)


@pytest.mark.parametrize("home", ["data", "data/profiles/operator"])
def test_a_forward_under_way_holds_the_release_until_it_settles(tmp_path: Path, home: str) -> None:
    state = tmp_path / home / "msgraph"
    state.mkdir(parents=True)
    (state / "forwarding.json").write_text(json.dumps({"until": time.time() + 40}))
    left = _probe(tmp_path)["forwarding_s"]
    assert 30 < left <= 40
    verdict = busy.decide(_facts(forwarding_s=left))
    assert verdict.busy and "email" in " ".join(verdict.reasons)
    # Never a rollback: a gateway that is down or frozen is what it repairs, and mail is still tried.
    assert not busy.decide_rollback(_facts(forwarding_s=left)).busy


@pytest.mark.parametrize("text", [None, "{", '{"until": 5}', '{"until": null}'])
def test_a_finished_dead_or_unreadable_one_holds_nothing(tmp_path: Path, text: str | None) -> None:
    (tmp_path / "data" / "msgraph").mkdir(parents=True)
    if text is not None:
        (tmp_path / "data" / "msgraph" / "forwarding.json").write_text(text)
    assert _probe(tmp_path)["forwarding_s"] == 0
    assert not busy.decide(_facts(forwarding_s=0)).busy
    assert not busy.decide(_facts()).busy  # a seat whose image says nothing about mail


def _mail_waits(w: World) -> list[str]:
    """In order: each deploy, and "waits" or "goes" for each marker write of the release."""
    events: list[str] = []
    run, deploy = w.fly.run_python, w.fly.deploy

    def run_python(app: str, source: str, timeout: float = 90) -> Result:
        if "SMD_QUIESCE" in source and '\\"action\\": \\"set\\"' in source:
            held = '\\"workspace\\": true' in source and '\\"restarted\\": true' not in source
            events.append("waits" if held else "goes")
        return run(app, source, timeout)

    def deploying(app: str, image: str, config_path: str) -> Result:
        events.append("deploy")
        return deploy(app, image, config_path)

    w.fly.run_python, w.fly.deploy = run_python, deploying  # type: ignore[method-assign]
    return events


def test_mail_waits_for_the_restart_and_not_for_the_checks_after_it() -> None:
    w = World()
    events = _mail_waits(w)
    w.release_all(only="ap-staging")
    at = events.index("deploy")
    assert events[at - 1] == "waits" and events[at + 1 :] and set(events[at + 1 :]) == {"goes"}, events


def test_a_rollback_makes_mail_wait_again_and_lets_it_through_after() -> None:
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "re-smoke green"))
    events = _mail_waits(w)
    w.release_all(only="ap-staging")
    second = events.index("deploy", events.index("deploy") + 1)
    assert events[second - 1] == "waits" and set(events[second + 1 :]) == {"goes"}, events
