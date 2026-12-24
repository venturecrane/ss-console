"""What a seat is built and booted with, for the control: the files it needs and no more, a store of root's own, and
no firm switched on."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from control import live
from control.live import ready_seat, switch
from control.tests.live_world import OVERLAY
from shared import seat_layout

OPERATOR = OVERLAY.parent
#: The one thing of the workspace's that the seat's half loads: what a question put to a model may say.
ONLY = "['workrunner_adapters', 'workrunner_adapters.check_questions']"


def _sources() -> dict[str, str]:
    """What the image copies to the control's own root: each source, and where it lands."""
    out = {}
    for line in (OPERATOR / "templates/Dockerfile").read_text().splitlines():
        if line.startswith("COPY") and line.split()[-1].startswith(seat_layout.CONTROL_ROOT):
            *sources, to = line.split()[1:]
            out.update({s: to for s in sources})
    return out


def test_what_the_image_carries_is_all_the_seat_needs(tmp_path: Path) -> None:
    """Loaded from those files alone, beside the broker's and the overlay's, with none of the workspace's or a law
    pack's: a module that these come to import, and the image does not carry, fails here before it fails the build."""
    root = tmp_path / "image"
    assert _sources()
    for source, to in _sources().items():
        at, into = OPERATOR.parent / source, root / Path(to).relative_to("/")
        into.mkdir(parents=True, exist_ok=True)
        if at.is_dir():
            shutil.copytree(at, into, dirs_exist_ok=True)
        else:
            shutil.copy(at, into)
    broker = tmp_path / "broker"
    shutil.copytree(OPERATOR / "workspace_broker", broker / "workspace_broker")
    loads = (
        "import control.live.driver_loop, control.live.listed, control.live.purge, control.live.reasoner, "
        "control.live.ready_seat, control.live.seat_cmd, control.reasoners.asks, shared.request_control, sys; "
        "print(sorted(m for m in sys.modules if m.startswith("
        "('packs', 'jobs', 'plugins', 'hermes', 'workrunner', 'control.workspace', 'control.live.workspace'))))"
    )
    path = os.pathsep.join(str(p) for p in (root / seat_layout.CONTROL_ROOT.strip("/"), broker, OVERLAY))
    done = subprocess.run(  # noqa: S603 - this Python and the line above, no shell
        [sys.executable, "-c", loads],
        cwd=tmp_path,
        env={"PYTHONPATH": path, "PATH": os.defpath},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stdout.strip()) == (0, ONLY), done.stderr[-2000:]


def test_the_store_is_roots_and_outside_the_boots_ownership_sweep() -> None:
    sweep = (OPERATOR / "templates/entrypoint.sh").read_text()
    made = (OPERATOR / "templates/entrypoint-lane-proofs.sh").read_text()
    assert f"-o -path {live.HOME} -o" in sweep
    assert f"install -d -o root -g root -m 0700 {live.HOME}" in made


def test_no_firm_is_let_past_shadow_that_does_not_read_its_mail_by_the_path_the_control_stands_on() -> None:
    """Every seat's file here is off today, which is what a seat with no word of it is too."""
    import yaml

    seats = list((OPERATOR / "customers").glob("*/lane-proofs.yaml"))
    assert seats
    for at in seats:
        if switch.ceiling(yaml.safe_load(at.read_text())) != switch.OFF:
            customer = yaml.safe_load((at.parent / "customer.yaml").read_text())
            assert ready_seat.by_graph(customer), f"{at}: request_control needs the msgraph Email connector"


def test_the_mail_path_is_the_enabled_msgraph_connector() -> None:
    def seat(**email: object) -> dict[str, object]:
        return {"connectors": {"Email": email}}

    assert ready_seat.by_graph(seat(adapter="msgraph", enabled=True))
    for other in (seat(adapter="msgraph"), seat(adapter="another", enabled=True), {"connectors": {}}, {}):
        assert not ready_seat.by_graph(other)
