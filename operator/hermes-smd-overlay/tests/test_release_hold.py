"""Mail waits in the mailbox while a release or a Machine stop takes the gateway down."""

from __future__ import annotations

import json
import subprocess
import time
from datetime import timedelta
from pathlib import Path

import pytest

from shared import release_hold
from tests.test_held_mail import NOW, _Client, _mail, _Seat, seat  # noqa: F401 - the fixture

SUPERVISOR = Path(__file__).resolve().parents[2] / "runners/supervisor/entrypoint-supervisor.sh"


def _marker(run: Path, name: str = release_hold.QUIESCE, *, seconds: float = 60, **more) -> None:
    body = {"until": time.time() + seconds, "by": "fleet-x", "reason": "release", **more}
    (run / name).write_text(json.dumps(body))


def _active(run: Path) -> bool:
    return release_hold.active(run_dir=str(run))


def test_only_a_live_marker_with_the_flag_holds_mail(tmp_path) -> None:
    assert not _active(tmp_path) and not _active(tmp_path / "no-lanes-on-this-seat")
    _marker(tmp_path)  # a release waiting on a busy seat, for up to an hour
    assert not _active(tmp_path)
    _marker(tmp_path, workspace=True)
    assert _active(tmp_path)
    _marker(tmp_path, workspace=True, restarted=True)  # checking the seat it has restarted
    assert not _active(tmp_path)
    _marker(tmp_path, workspace=True, seconds=-1)
    assert not _active(tmp_path)
    for junk in ("", "{", "[]", '{"workspace": true}', '{"until": null, "workspace": true}'):
        (tmp_path / release_hold.QUIESCE).write_text(junk)
        assert not _active(tmp_path)


def _shell(run: Path, script: str) -> None:
    subprocess.run(
        ["bash", "-c", f'log() {{ :; }}; . "{SUPERVISOR}"; {script}'],
        check=True,
        env={"PATH": "/usr/bin:/bin", "TASKS_RUN_DIR": str(run)},
        capture_output=True,
    )


@pytest.mark.parametrize("other_writer", [False, True])
def test_a_machine_stop_holds_mail_whoever_holds_the_quiesce(tmp_path, other_writer) -> None:
    """The supervisor's own shell. A waiting release's marker is left standing,
    without the flag, and mail must still wait: the gateway is going down."""
    if other_writer:
        body = {"until": int(time.time()) + 600, "by": "fleet-x", "reason": "waiting"}
        (tmp_path / "quiesce").write_text(json.dumps(body))
    stop = "smd_gateway_stopping_write 60; smd_quiesce_write machine-stop x 60"
    _shell(tmp_path, stop)
    assert _active(tmp_path)
    kept = json.loads((tmp_path / "quiesce").read_text())["by"]
    assert kept == ("fleet-x" if other_writer else "machine-stop")
    _shell(tmp_path, "smd_quiesce_clear_stale")  # the next boot
    assert not _active(tmp_path)


def test_the_stop_says_so_before_it_waits_for_anything(tmp_path) -> None:
    """The supervisor's real stop, with the signals and waits stubbed: by its
    first wait (up to 240 s for the tasks daemon) mail must already be waiting."""
    stubs = (
        "kill() { :; }; pkill() { :; }; wait() { :; }; "
        '_smd_wait_for() { cp "$TASKS_RUN_DIR"/gateway-stopping "$TASKS_RUN_DIR"/at-first-wait; }; '
        "SMD_TASKS_LOOP_PID=x; SMD_GATEWAY_PID=y; "
    )
    _shell(tmp_path, stubs + "_smd_supervisor_stop TERM")
    assert json.loads((tmp_path / "at-first-wait").read_text())["until"] > time.time()


def test_mail_waits_uncounted_and_is_delivered_after_the_boot(seat: _Seat) -> None:  # noqa: F811
    client = _Client(_mail("m1", NOW), _mail("m2", NOW), _mail("m3", NOW))
    poller = seat.poller(client)
    answers = iter([False, True, True])  # the flag goes up after the first email
    poller._forwarding._is_active = lambda: next(answers)
    assert poller.poll_once() == 1
    poller._forwarding._is_active = lambda: True
    assert poller.poll_once() == 0
    saved = json.loads(seat.state_path.read_text())
    assert saved["seen_ids"] == ["m1"] and saved["delta_link"] is None
    assert saved["failures"] == {} and saved["poison_counts"] == {}
    assert sorted(saved["held"]["entries"]) == ["m2", "m3"]  # so a long wait is alerted

    after = seat.poller(client)
    assert after.poll_once() == 2
    assert [json.loads(p["body"])["event_id"] for p in seat.forward.posts] == ["m1", "m2", "m3"]


def test_a_wait_that_goes_on_is_alerted_and_ends_when_the_mail_goes_in(seat: _Seat) -> None:  # noqa: F811
    poller = seat.poller(_Client(_mail("m1", NOW), _mail("m2", NOW)))
    poller._forwarding._is_active = lambda: True
    for minute, due in ((0, 0), (10, 0), (21, 1), (40, 1)):
        seat.now = NOW + timedelta(minutes=minute)
        poller.poll_once()
        assert len(seat.cards()) == due, minute
    assert "2 emails" in seat.cards()[0]["request_text"]
    poller._forwarding._is_active = lambda: False
    assert poller.poll_once() == 2
    assert seat.cards() == []


def test_an_email_already_held_is_neither_lost_nor_counted_while_mail_waits(
    seat: _Seat,  # noqa: F811
) -> None:
    client = _Client(_mail("m1", NOW))

    def refuse(**_kw):
        return 503

    poller = seat.poller(client, refuse)
    poller.poll_once()
    before = json.loads(seat.state_path.read_text())
    poller._forwarding._is_active = lambda: True
    poller.poll_once()
    after = json.loads(seat.state_path.read_text())
    assert (after["failures"], after["held"]) == (before["failures"], before["held"])


def _left(path: Path) -> float:
    return json.loads(path.read_text())["until"] - time.time()


def test_a_forward_says_it_is_under_way_before_it_looks_for_the_flag(tmp_path) -> None:
    """The order is what leaves no window: the release raises its flag and THEN
    probes, so a forward that saw no flag had already written this file."""
    path = tmp_path / "msgraph" / release_hold.FORWARDING
    seen: list[float] = []

    def look() -> bool:
        seen.append(_left(path))
        return False

    forwarding = release_hold.Forwarding(str(path), look)
    with forwarding.one(retry=False):
        assert _left(path) > 30  # longer than the poller waits for an answer
    assert seen[0] > 30
    assert 0 < _left(path) <= release_hold.SETTLE_S
    flagged = release_hold.Forwarding(str(path), lambda: True)
    for retry in (False, True):
        with pytest.raises(release_hold.Waiting), flagged.one(retry=retry):
            raise AssertionError("forwarded under the flag")
    assert _left(path) <= 0


def test_mail_a_broken_gateway_refuses_does_not_hold_the_release_that_repairs_it(
    seat: _Seat,  # noqa: F811
) -> None:
    """Forty emails tried again every 45 s at up to 30 s each would otherwise read
    as busy without a break, and a release waits 45 minutes at most."""
    path = seat.tmp_path / release_hold.FORWARDING
    client = _Client(*[_mail(f"m{n}", NOW) for n in range(40)])
    said: list[float] = []

    def frozen(**_kw):
        said.append(_left(path) if path.exists() else 0)
        raise TimeoutError("timed out")

    poller = seat.poller(client, frozen)
    poller.poll_once()
    assert min(said) > 30  # each one's first try is said
    path.write_text('{"until": 0}')
    said.clear()
    poller.poll_once()
    assert len(said) == 40 and max(said) <= 0
    poller._forward_fn = seat.forward  # it is back: their turns are starting
    assert poller.poll_once() == 40 and _left(path) > 0
