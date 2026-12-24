"""A workspace's own settings: read whole or refused by the name of the key, and what the seat is asked. Invented."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from control import pricing
from control.checklist_run import Fault
from control.corrections import Entry, Scope, Source
from control.live import workspace as lw
from control.pack import load
from control.ports import PortFailed

PACK = "law_ca"
KEY = next(k for k, m in load(PACK).models().items() if m in pricing.table())

CONTROL: dict[str, Any] = {
    "pack": PACK,
    "lead": {"model": "a-model", "usd": 7},
    "prepare_usd": 3,
    "checker": {"model_key": KEY, "read_usd": 0.5, "wall_s": 60},
    "supervisor": {"model_key": KEY, "usd": 1.5, "wall_s": 90, "rounds": 2},
    "limits": {"checklist_usd": 4, "supervisor_usd": 2, "second_model": KEY},
    "reads_at_once": 2,
    "people": {
        "roster": [{"id": "pat", "emails": ["pat@lamps.example"], "attorney": True}],
        "administrators": ["ren@lamps.example"],
        "ours": [],
    },
}
WORKSPACE = {"seat_app": "hermes-lamps", "control": CONTROL}


def _paths(at: dict[str, Any], before: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    found: list[tuple[str, ...]] = []
    for key, value in at.items():
        found.append((*before, key))
        if isinstance(value, dict):
            found += _paths(value, (*before, key))
    return found


def _with(path: tuple[str, ...], change: Any) -> dict[str, Any]:
    made = copy.deepcopy(WORKSPACE)
    at = made["control"]
    for key in path[:-1]:
        at = at[key]
    change(at, path[-1])
    return made


def test_no_workspace_has_a_control_and_one_with_none_has_no_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    every = json.loads(lw.WORKSPACES.read_text())["workspaces"]
    assert not [slug for slug, w in every.items() if lw.CONTROL in w]
    assert lw.authored({"seat_app": "hermes-lamps"}, "lamps") is None
    listed = tmp_path / "workspaces.json"
    listed.write_text(json.dumps({"workspaces": {"lamps": WORKSPACE}}))
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "lamps")
    got = lw.of_this_workspace(listed)
    assert got is not None and got.slug == "lamps"
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "another")
    assert lw.of_this_workspace(listed) is None


@pytest.mark.parametrize("path", _paths(CONTROL), ids=".".join)
def test_a_key_that_is_not_there_is_refused_by_its_name(path: tuple[str, ...]) -> None:
    with pytest.raises(lw.NotAuthored) as why:
        lw.authored(_with(path, lambda at, key: at.pop(key)), "lamps")
    assert why.value.code.startswith("not_authored:" + ".".join(path))


@pytest.mark.parametrize("bad", [0, -1, "3", True, None])
@pytest.mark.parametrize("key", lw.SPEND)
def test_money_is_a_figure_above_nothing(key: str, bad: Any) -> None:
    with pytest.raises(lw.NotAuthored, match=key):
        lw.authored(_with(tuple(key.split(".")), lambda at, k: at.update({k: bad})), "lamps")


def test_a_key_nobody_reads_and_a_model_with_no_price_are_refused() -> None:
    with pytest.raises(lw.NotAuthored, match="lead.usd_most:unknown"):
        lw.authored(_with(("lead", "usd_most"), lambda at, k: at.update({k: 1})), "lamps")
    with pytest.raises(lw.NotAuthored, match="checker.model_key"):
        lw.authored(_with(("checker", "model_key"), lambda at, k: at.update({k: "nobody"})), "lamps")


class Seat:
    """Answers ``look`` by what was asked, over JSON, and the older reads by name."""

    def __init__(self, **says: Any) -> None:
        self.says, self.asked = says, list[tuple[str, dict[str, Any]]]()

    def call(self, verb: str, args: dict[str, Any], body: Path | None = None) -> dict[str, Any]:
        args = json.loads(json.dumps(args))
        self.asked.append((verb, args))
        what = args.get("what")
        return {"ok": True, "value": self.says[what]} if what in self.says else {"ok": False, "error": "unknown_verb"}

    def reads(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append((op, args))
        return {"ok": True}


def _made(seat: Seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    pytest.importorskip("smokeball_connector", reason="the Library's list of kinds is read in the jobs venv")
    pytest.importorskip("lxml", reason="the Library's list of kinds is read in the jobs venv")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("FLY_API_TOKEN", "x")
    a = lw.authored(WORKSPACE, "lamps")
    assert a is not None
    return lw.made(a, seat.call, seat.reads)


def test_the_setup_is_made_of_what_is_authored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    got = _made(Seat(), tmp_path, monkeypatch)
    assert (got.machine, got.lead_usd, got.pack) == ("lamps", 7, PACK)
    assert (got.supervisor.usd, got.supervisor.rounds, got.limits.checklist_usd) == (1.5, 2, 4)
    assert got.checker == {"model_key": KEY, "read_usd": 0.5, "wall_s": 60}
    assert got.root == tmp_path / "workrunner" / "control" and got.kinds
    assert "FLY_API_TOKEN" not in got.leads.env and got.leads.env["OPS_LEAD"] == "1"
    assert got.checks.env["FLY_API_TOKEN"] == "x"
    assert got.parts_for({"pack": PACK}).listed
    with pytest.raises(Fault, match="no_pack"):
        got.parts_for({})


def test_the_mail_the_files_and_the_profile_are_asked_of_the_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail = {
        "message_id": "m-1", "internet_message_id": "<m-1>", "conversation_id": "c-1", "sender": "pat@lamps.example",
        "received_at": "2031-01-05T00:00:00Z", "subject": "Fw: lamps", "text": "Two.", "ours": False,
        "recipients": ["desk@seat.example"],
        "attachments": [{"attachment_id": "a", "name": "a.pdf", "content_type": "x", "size": 1, "inline": False}],
    }  # fmt: skip
    file = {"file_id": "f", "folder_id": "", "name": "a.pdf", "size": 1, "version": "1", "created": "", "updated": ""}
    line = {"number": 1, "entry_id": "e", "text": "Grey.", "person": None, "stated_on": "2031-01-05T00:00:00+00:00"}
    seat = Seat(
        incoming=[mail], files=[file], folders=[], read_back={"sha256": "s", "bytes": 1, "folder_id": ""},
        profile_served=[line], profile_add={"state": "accepted", "entry_id": "e", "reason": ""},
    )  # fmt: skip
    got = _made(seat, tmp_path, monkeypatch)
    (m,) = got.ports.mail.incoming("c-1")
    assert m.attachments[0].name == "a.pdf" and got.is_forward(m)
    assert got.ports.practice.files("mx")[0].file_id == "f" and got.ports.practice.read_back("f").sha256 == "s"
    assert ("look", {"what": "read_back", "file_id": "f", "matter": "mx"}) in seat.asked
    now = datetime(2031, 1, 5, tzinfo=timezone.utc)
    assert got.profile.served("pat", None)[0].stated_on == now
    source = Source("email", "m-1", "Grey.", "pat", now, "R-1")
    assert got.profile.add(Entry("e", Scope("pat", None), "Grey.", "ink", source)).entry_id == "e"
    assert seat.asked[-1][1]["entry"]["source"]["stated_on"] == now.isoformat()


def test_what_the_seat_does_not_know_and_what_is_the_seats_own_are_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _made(Seat(), tmp_path, monkeypatch)
    with pytest.raises(PortFailed, match="unknown_verb"):
        got.ports.mail.incoming("c-1")
    for port, verb in ((got.ports.mail, "send"), (got.ports.practice, "add_file"), (got.ports.practice, "make_folder")):
        with pytest.raises(PortFailed, match="not_on_the_workspace"):
            getattr(port, verb)("x")
