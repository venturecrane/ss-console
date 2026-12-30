"""The limit read outside the gateway is the limit the gateway enforces.

``operator_connector_sdk.seat_limit`` answers for a save made around the gateway; the trust plugin answers for the
gateway's own. One table of seats, each run through both: the plugin's real persona and exposure resolution
(``shared.exposure_override.effective_exposure`` under it) and its real ``enforce``. The reader is asked twice: with the
gateway's environment, as the connector on the seat has it, and with an empty one, as root's commands have it.

``differs`` names each row where the two are meant to part, and why. A row that parts without one fails, and so does a
``differs`` on a row that does not.

Every value is invented."""

from __future__ import annotations

import itertools
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # operator/

from operator_connector_sdk import seat_limit
from safety_substrate.invariants import trust_plugin
from shared import action_classes, exposure_override, seat_config, seat_layout

OK, NO, UNREAD = "", "seat_not_permitted", "seat_limit_unread"
SEAT, KIND = "example-seat", "internal_write"
GATEWAY = {"HERMES_ACTIVE_PROFILE": "operator", "SMD_CUSTOMER_SLUG": SEAT}
NAMES = ("HERMES_ACTIVE_PROFILE", "SMD_ACTIVE_PERSONA", "SMD_CUSTOMER_SLUG", "CUSTOMER_SLUG", "SMD_VERTICAL")


def persona(level: Any = None, ceiling: Any = None, slug: str = "operator", status: str = "active") -> dict[str, Any]:
    entitlements: dict[str, Any] = {"exposure": {"external_send_internal": "autonomous"}}
    if level is not None:
        entitlements["exposure"][KIND] = level
    if ceiling is not None:
        entitlements["exposure_ceiling"] = {KIND: ceiling}
    return {"slug": slug, "status": status, "entitlements": entitlements}


def row(level: str, who: str = "operator", seat: str = SEAT, kind: str = KIND) -> tuple[str, str, str, str]:
    return seat, who, kind, level


@dataclass
class Case:
    name: str
    want: str  # the reader's answer in the gateway's environment, and in root's empty one unless ``root`` says
    personas: Any = field(default_factory=lambda: [persona("autonomous")])
    rows: tuple[tuple[str, str, str, str], ...] | None = None  # None: no store
    gateway: dict[str, str] = field(default_factory=lambda: dict(GATEWAY))
    root: str | None = None
    text: str | None = None  # the settings file whole; "" is an empty file
    settings: bool = True
    store: bytes | None = None  # the store's own bytes
    kind: str = KIND
    differs: str = ""


TWO = [persona("refused", slug="first"), persona("autonomous", slug="second")]
D, A = "draft_for_review", "autonomous"

TABLE = [
    # what was written, alone
    Case("every live seat's own shape: autonomous", OK),
    Case("the shape with a ceiling written too", OK, [persona(A, A)]),
    Case("the older draft_for_review", OK, [persona(D)]),
    Case("the older one as the limit too", OK, [persona(D, D)]),
    Case("the older one as the limit of a refused save", NO, [persona("refused", D)]),
    Case("confirm", NO, [persona("confirm")]),
    Case("refused", NO, [persona("refused")]),
    Case("nothing written for saves", NO, [persona()]),
    Case("a ceiling and nothing written", NO, [persona(None, A)]),
    Case("no entitlements", NO, [{"slug": "operator", "status": "active"}]),
    Case("entitlements that are a list", NO, [{"slug": "operator", "status": "active", "entitlements": ["x"]}]),
    Case("a garbled level", NO, [persona("Autonomous")]),
    Case("a level that is no word", NO, [persona(True)]),
    # the client's change
    Case("a change below what was written", NO, [persona(A)], (row("refused"),)),
    Case("a change stored at draft_for_review saved, and still does", OK, [persona(A)], (row(D),)),
    Case("one stored there under a refused ceiling is held at it", NO, [persona("refused")], (row(D),)),
    Case("a change at the bound", OK, rows=(row(A),)),
    Case("a change above the bound is held at it", NO, [persona("refused")], (row(A),)),
    Case("a change above it up to the agreed ceiling", OK, [persona("refused", A)], (row(A),)),
    Case("a change where nothing was written", NO, [persona()], (row(A),)),
    Case("a change where only a ceiling was written", OK, [persona(None, A)], (row(D),)),
    Case("a ceiling stricter than what was written, no change", OK, [persona(A, "refused")]),
    Case("a ceiling stricter than what was written, and a change", NO, [persona(A, "refused")], (row(A),)),
    Case("a garbled ceiling is none", OK, [persona(A, "loose")], (row(A),)),
    Case("a garbled change is none", OK, rows=(row("off"),)),
    Case("a change of another kind of action", OK, rows=(row("refused", kind="external_send_internal"),)),
    Case("another persona's change", OK, rows=(row("refused", "someone"),)),
    Case("a change filed under another seat's name", OK, rows=(row("refused", seat="other-seat"),)),
    Case("one under this seat's name and one under another's", NO, rows=(row(A, seat="other"), row("refused"))),
    # the store
    Case("a store with its table and no row", OK, rows=()),
    Case("a store with no table yet", OK, store=b""),
    Case("a store that is no database", UNREAD, store=b"not a database" * 100),
    # the settings
    Case("settings that do not parse", UNREAD, text="personas: ["),
    Case("an empty settings file", UNREAD, text=""),
    Case("settings that are a list", UNREAD, text="[a, b]"),
    Case("settings whose personas are a word", UNREAD, text="customer_id: example-seat\npersonas: operator"),
    Case("no settings file", UNREAD, settings=False),
    Case("no persona at all", UNREAD, []),
    # kinds of action
    Case("a kind of action nobody knows", NO, kind="made_up"),
    # which persona
    Case("two active, the gateway running as the first", NO, TWO, gateway=GATEWAY | {"HERMES_ACTIVE_PROFILE": "first"}),
    Case(
        "the first is not active",
        OK,
        [persona("refused", slug="old", status="archived"), persona(A)],
    ),
    Case(
        "the persona under its other variable",
        OK,
        gateway={"SMD_ACTIVE_PERSONA": "operator", "SMD_CUSTOMER_SLUG": SEAT},
    ),
    Case(
        "the seat under its other variable",
        NO,
        [persona(A)],
        (row("refused"),),
        GATEWAY | {"SMD_CUSTOMER_SLUG": "", "CUSTOMER_SLUG": SEAT},
    ),
    # where they are meant to part
    Case(
        "two active, the gateway running as the second",
        OK,
        TWO,
        gateway=GATEWAY | {"HERMES_ACTIVE_PROFILE": "second"},
        root=NO,
        differs="root is not told who the gateway runs as and takes the first active, as a boot does; only a persona "
        "list changed since the boot gives this",
    ),
    Case(
        "the gateway runs as a persona the settings no longer name",
        UNREAD,
        gateway=GATEWAY | {"HERMES_ACTIVE_PROFILE": "gone"},
        root=OK,
        differs="as above; the save itself is asked for with the gateway's environment and is held",
    ),
    Case(
        "no persona named anywhere",
        OK,
        gateway={"SMD_CUSTOMER_SLUG": SEAT},
        differs="the gate refuses everything; the reader takes a boot's own pick. A boot always names one",
    ),
    Case(
        "a seat whose name in the environment is not the one in its settings",
        NO,
        [persona(A)],
        (row("refused", seat="env-name"),),
        GATEWAY | {"SMD_CUSTOMER_SLUG": "env-name"},
        root=OK,
        differs="root has only the settings' name. Every seat's customer_id is its slug",
    ),
    Case(
        "a gate with no name for its seat",
        OK,
        [persona(A)],
        (row("refused", seat="_machine"),),
        {"HERMES_ACTIVE_PROFILE": "operator"},
        differs="the gate files under _machine, which the reader never looks for. A seat does not boot without its name",
    ),
    Case(
        "a send, which this reader is not asked",
        NO,
        kind="external_send_internal",
        differs="the reader answers for saves only, and refuses what it does not know",
    ),
]


class Seat:
    """One case laid down in a folder of its own, and the two questions."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch, case: Case) -> None:
        self.case, self.mp = case, monkeypatch
        self.yaml, self.store = tmp / "customer.yaml", tmp / "exposure_override.db"
        monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(self.yaml))
        monkeypatch.setenv("SMD_EXPOSURE_OVERRIDE_DB_PATH", str(self.store))
        if case.settings:
            whole = yaml.safe_dump({"customer_id": SEAT, "personas": case.personas})
            self.yaml.write_text(whole if case.text is None else case.text)
        if case.store is not None:
            self.store.write_bytes(case.store)
        if case.rows is not None:
            con = exposure_override._connect(str(self.store))  # the table as the gate makes it
            con.executemany(
                "INSERT INTO exposure_override VALUES (?, ?, ?, ?, 'a', 'r', '2031-03-04')",
                case.rows,
            )
            con.commit()
            con.close()

    def _env(self, env: dict[str, str]) -> None:
        for name in NAMES:
            self.mp.delenv(name, raising=False)
        for name, value in env.items():
            self.mp.setenv(name, value)

    def reader(self, env: dict[str, str]) -> str:
        self._env(env)
        return seat_limit.refused(self.case.kind)

    def gate_allows(self) -> bool:
        """What the gateway would do with a tool of this kind now. A read that raises is refused by its caller."""
        self._env(self.case.gateway)
        gate = trust_plugin.enforce_module()
        try:
            action = gate.ActionClass(self.case.kind)
        except ValueError:
            action = gate.classify_tool(self.case.kind).action_class
        try:
            slug = gate._resolve_active_persona()
            exposure, floors = gate._resolve_persona_exposure(slug), gate._resolve_vertical_floors()
        except Exception:  # noqa: BLE001 - evaluate_tool_call refuses on any fault
            return False
        return gate.enforce(action=action, exposure=exposure, tool_name="t", vertical_floors=floors).allowed


@pytest.mark.parametrize("case", TABLE, ids=lambda c: c.name)
def test_both_answer_the_same_about_one_seat(case: Case, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = Seat(tmp_path, monkeypatch, case)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    on_seat, by_root = seat.reader(case.gateway), seat.reader({})
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before  # asking makes no store and no table
    assert (on_seat, by_root) == (case.want, case.want if case.root is None else case.root)
    allows = seat.gate_allows()
    same = (on_seat == OK) == allows and (by_root == OK) == allows
    assert same is not bool(case.differs), (on_seat, by_root, allows)


def test_every_mix_of_what_was_written_the_ceiling_and_the_change(tmp_path, monkeypatch) -> None:
    """Every level in every place, none and a garbled one among them: the mixes the table does not name."""
    values = [*seat_config.LEVELS, None, "garbled"]
    seen = set()
    for n, (level, ceiling, change) in enumerate(itertools.product(values, repeat=3)):
        folder = tmp_path / str(n)
        folder.mkdir()
        rows = (row(change),) if change else None
        seat = Seat(folder, monkeypatch, Case("", "", [persona(level, ceiling)], rows))
        said = seat.reader(GATEWAY)
        assert said == seat.reader({}) and (said == OK) == seat.gate_allows(), (level, ceiling, change, said)
        seen.add(said)
    assert seen == {OK, NO}


def test_a_change_made_by_the_gates_own_writer_is_the_one_read(tmp_path, monkeypatch) -> None:
    seat = Seat(tmp_path, monkeypatch, Case("", "", [persona(A)]))
    for level, want in (("refused", NO), (D, OK), ("refused", NO), (A, OK)):
        seat._env(GATEWAY)
        change = [{"action_class": KIND, "ceiling": level}]
        exposure_override.set_overrides(persona="operator", changes=change, actor_id="a", reason="r")
        assert seat.reader(GATEWAY) == seat.reader({}) == want
        assert seat.gate_allows() is (want == OK)


def test_no_vertical_sets_a_floor_the_reader_does_not_know() -> None:
    """The gate narrows a level to its vertical's floor (``shared.action_classes.VERTICAL_FLOORS``) and the reader does
    not. The day one is declared, this fails until the reader reads it too."""
    assert action_classes.VERTICAL_FLOORS == {}
    assert dict(trust_plugin.enforce_module()._VERTICAL_FLOORS) == {}


def test_the_readers_own_constants_are_the_seats() -> None:
    assert seat_limit.SETTINGS == seat_layout.CUSTOMER_YAML != seat_layout.VOLUME_CUSTOMER_YAML
    assert seat_limit.STORE == exposure_override.DEFAULT_DB_PATH


def test_with_an_empty_environment_the_seats_own_files_are_read(tmp_path, monkeypatch) -> None:
    seat = Seat(tmp_path, monkeypatch, Case("", "", [persona(A)], (row("refused"),)))
    for name in ("SMD_CUSTOMER_YAML_PATH", "SMD_EXPOSURE_OVERRIDE_DB_PATH"):
        monkeypatch.delenv(name)
    monkeypatch.setattr(seat_limit, "SETTINGS", str(seat.yaml))
    assert seat.reader({}) == OK  # no store at the seat's own path here
    monkeypatch.setattr(seat_limit, "STORE", str(seat.store))
    assert seat.reader({}) == NO


@pytest.mark.parametrize("folder", ["closed to us", "a name with ? and # in it"])
def test_a_store_that_is_there_and_cannot_be_opened_is_unread(folder: str, tmp_path, monkeypatch) -> None:
    """FALSIFIER: ask ``os.path.exists``, or paste the path in the address as it is, and a client's lowered limit reads
    as never lowered."""
    inside = tmp_path / folder
    inside.mkdir()
    seat = Seat(inside, monkeypatch, Case("", "", [persona(A)], (row("refused"),)))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "customer.yaml"))
    seat.yaml.rename(tmp_path / "customer.yaml")
    assert seat.reader({}) == NO
    if folder == "closed to us":
        inside.chmod(0)
        try:
            assert not os.access(inside, os.X_OK), "run as root this test measures nothing"
            assert seat.reader({}) == UNREAD
        finally:
            inside.chmod(0o700)


def test_a_change_being_written_is_waited_out_and_past_the_wait_is_unread(tmp_path, monkeypatch) -> None:
    seat = Seat(tmp_path, monkeypatch, Case("", "", rows=(row(A),)))
    assert seat_limit.BUSY_S == 5.0
    monkeypatch.setattr(seat_limit, "BUSY_S", 0.05)
    writing = sqlite3.connect(seat.store, isolation_level=None)
    writing.execute("BEGIN EXCLUSIVE")
    assert seat.reader(GATEWAY) == UNREAD
    writing.execute("ROLLBACK")
    writing.close()
    assert seat.reader(GATEWAY) == OK


def test_a_store_that_goes_between_the_look_and_the_open_is_never_made(tmp_path, monkeypatch) -> None:
    """FALSIFIER: open it to write, and asking leaves an empty store the gate then reads."""
    seat = Seat(tmp_path, monkeypatch, Case("", "", [persona(A)], (row("refused"),)))
    look = os.stat

    def gone(path: Any, *a: Any, **k: Any) -> os.stat_result:
        found = look(path, *a, **k)
        if str(path) == str(seat.store):
            seat.store.unlink()
        return found

    monkeypatch.setattr(seat_limit.os, "stat", gone)
    assert seat.reader(GATEWAY) == UNREAD
    monkeypatch.undo()
    assert not seat.store.exists()
