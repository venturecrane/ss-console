"""The seat's own ends of the control: the practice program, the mailbox, the reader, the command the workspace calls,
readiness and the purge. Every name and value is made up."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from control import live
from control.coordinator import schema
from control.corrections import Added, Entry, Line, Scope, Source
from control.live import practice, purge, ready_seat, reasoner, seat, seat_cmd, switch, workspace
from control.live.listed import listed
from control.live.mail import LiveMail
from control.ports import PortFailed, Reply
from control.supervisor_memory import ProposedLine
from control.tests.live_world import ADMIN, GRAPH_ID, LiveWorld, author, go
from control.tests.world import MATTER, Killed
from control.workspace.seat import Seat as FromWorkspace
from control.workspace.seat import over_ssh

RATES = {"a-model": {"input_per_million_cents": 100, "output_per_million_cents": 500}}


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LiveWorld:
    return LiveWorld(tmp_path, monkeypatch)


# -- the practice system ----------------------------------------------------------------------------------------

#: A stand-in for the connector's package: a matter kept in one JSON file, so a program started again finds it.
CONNECTOR = """
import json
from pathlib import Path
from types import SimpleNamespace as N

AT = Path(__file__).parents[2] / "matter.json"


class Refused(Exception):
    def __init__(self, status, path):
        super().__init__("words that say too much")
        self.status, self.path = status, path


class Answer:
    status_code = 200

    def __init__(self, text):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_bytes(self, n):
        yield self.text


class Client:
    def __init__(self):
        self._http = self

    def load(self):
        return json.loads(AT.read_text())

    def save(self, d):
        AT.write_text(json.dumps(d))

    def request(self, method, path, params=None):
        d, parts = self.load(), path.strip("/").split("/")
        if parts[1] != "matter-1":
            raise Refused(404, path)
        if parts[3] == "folders":
            above = parts[4] if len(parts) > 4 else ""
            return {"value": [{"folders": [f for f in d["folders"] if f["on"] == above]}]}
        if len(parts) == 4:
            return {"value": list(d["files"].values())[params["Offset"]:][: params["Limit"]]}
        if parts[4] not in d["files"]:
            raise Refused(404, path)
        return {"downloadUrl": parts[4]} if len(parts) > 5 else d["files"][parts[4]]

    def begin_add_file(self, matter, name, sha, folder_id=None):
        d = self.load()
        new = f"file-{len(d['files']) + 1}"
        d["files"][new] = {"id": new, "name": name, "folder": {"id": folder_id}, "versionId": "v1", "sizeBytes": 0}
        self.save(d)
        return N(file_id=new, url=new, write="w")

    def begin_add_file_version(self, matter, file_id, sha, expected_version):
        if self.load()["files"][file_id]["versionId"] != expected_version:
            raise ValueError("refused: its version changed")
        return N(file_id=file_id, url=file_id, write="w")

    def move_file(self, matter, file_id, folder_id, file_name=""):
        d = self.load()
        d["files"][file_id] |= {"name": file_name, "folder": {"id": folder_id}}
        self.save(d)

    def end_upload(self, write, error=None):
        d = self.load()
        d["ended"].append(error)
        self.save(d)

    def put(self, url, content, headers):
        d = self.load()
        text = b"".join(content).decode()
        if text == "refuse me":
            return N(status_code=403)
        d["files"][url] |= {"sizeBytes": len(text), "text": text, "versionId": d["files"][url]["versionId"] + "+"}
        self.save(d)
        return N(status_code=200)

    def stream(self, method, url):
        return Answer(self.load()["files"][url]["text"].encode())


def build_client_from_env():
    return Client()
"""


def _program(does: str) -> Callable[[], subprocess.Popen[bytes]]:
    return lambda: subprocess.Popen(  # noqa: S603 - this Python and a program written in this file, no shell
        [sys.executable, "-c", does], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )


class Smokeball:
    def __init__(self, at: Path) -> None:
        package = at / "lib/smokeball_connector"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("")
        (package / "client.py").write_text(CONNECTOR)
        self.at = at / "matter.json"
        folders = [{"id": "f-1", "name": "Outgoing", "on": ""}, {"id": "f-2", "name": "Notes", "on": "f-1"}]
        self.at.write_text(json.dumps({"folders": folders, "files": {}, "ended": []}))
        self._start = _program(
            f"import sys, runpy; sys.path.insert(0, {str(package.parent)!r}); "
            f"runpy.run_path({str(practice.WORKER)!r}, run_name='__main__')"
        )
        self.made: list[practice.Practice] = []

    def __call__(self, *matters: str) -> practice.Practice:
        self.made.append(practice.Practice(self._start, lambda _f: matters, call_s=30.0))
        return self.made[-1]

    def held(self) -> dict[str, Any]:
        return json.loads(self.at.read_text())


@pytest.fixture
def smokeball(tmp_path: Path) -> Iterator[Smokeball]:
    firm = Smokeball(tmp_path)
    yield firm
    for p in firm.made:
        p.close()


@pytest.fixture
def letter(tmp_path: Path) -> Path:
    at = tmp_path / "letter"
    at.write_bytes(b"a letter")
    return at


def test_a_file_is_known_by_its_id_before_its_bytes_go_and_reads_back_the_same(
    smokeball: Smokeball, letter: Path
) -> None:
    p, seen = smokeball(), []
    assert [f.path for f in p.folders(MATTER)] == ["Outgoing", "Outgoing/Notes"]

    def begun(file_id: str) -> None:
        seen.append((file_id, smokeball.held()["files"][file_id]["sizeBytes"]))

    file_id = p.add_file(MATTER, "f-2", "letter.txt", letter, begun)
    assert seen == [(file_id, 0)]
    back = p.read_back(file_id)
    assert (back.sha256, back.bytes, back.folder_id) == (hashlib.sha256(b"a letter").hexdigest(), 8, "f-2")
    [row] = p.files(MATTER)
    letter.write_bytes(b"a second letter")
    p.add_version(file_id, row.version, letter)
    assert p.read_back(file_id).bytes == 15
    with pytest.raises(PortFailed, match="changed"):
        p.add_version(file_id, row.version, letter)


def test_a_file_is_moved_with_its_name_and_its_bytes_and_can_be_fetched(
    smokeball: Smokeball, letter: Path, tmp_path: Path
) -> None:
    p, got = smokeball(), tmp_path / "got"
    file_id = p.add_file(MATTER, "f-1", "letter.txt", letter, lambda _i: None)
    p.move_file(MATTER, file_id, "f-2")
    back = p.read_back(file_id)
    assert (back.folder_id, back.bytes) == ("f-2", 8) and p.files(MATTER)[0].name == "letter.txt"
    p.fetch(MATTER, file_id, got)
    assert got.read_bytes() == b"a letter"


def test_the_seat_down_before_the_id_is_kept_sends_no_bytes(smokeball: Smokeball, letter: Path) -> None:
    def down(_id: str) -> None:
        raise Killed

    with pytest.raises(Killed):
        smokeball().add_file(MATTER, "f-2", "letter.txt", letter, down)
    [held] = smokeball.held()["files"].values()
    assert held["sizeBytes"] == 0


def test_after_a_restart_a_file_is_found_on_the_matters_it_may_be_on(smokeball: Smokeball, letter: Path) -> None:
    file_id = smokeball().add_file(MATTER, "f-2", "letter.txt", letter, lambda _i: None)
    assert smokeball(MATTER).read_back(file_id).bytes == 8
    with pytest.raises(PortFailed, match="no_such_file"):
        smokeball().read_back(file_id)


def test_a_failure_says_a_code_and_never_what_the_system_said(smokeball: Smokeball, letter: Path) -> None:
    letter.write_bytes(b"refuse me")
    with pytest.raises(PortFailed) as one:
        smokeball().add_file(MATTER, "f-2", "x.txt", letter, lambda _i: None)
    with pytest.raises(PortFailed) as two:
        smokeball().folders("matter-9")
    assert (one.value.code, two.value.code) == ("upload_403", "no_such_matter")
    assert smokeball.held()["ended"] == ["upload_403"]


@pytest.mark.parametrize("does", ["import time; time.sleep(60)", "pass", "print('not json', flush=True); input()"])
def test_a_program_that_hangs_or_dies_costs_one_try(does: str) -> None:
    p = practice.Practice(_program(does), lambda _f: (), call_s=1.0)
    with pytest.raises(PortFailed, match="practice_unreached"):
        p.folders(MATTER)
    p.close()


def test_the_program_is_given_the_practice_systems_settings_and_no_other_secret() -> None:
    given = practice.worker_env({"SMOKEBALL_X": "1", "ANTHROPIC_API_KEY": "no", "PATH": "/bin"})
    assert given["SMOKEBALL_X"] == "1" and "ANTHROPIC_API_KEY" not in given


# -- the poller's question ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "code", "does"),
    [
        ("on", "broker_unreached", "hold"),
        ("on", "broker_ValueError", "forward"),
        ("shadow", "broker_unreached", "forward"),
    ],
)
def test_a_broker_that_does_not_answer(w: LiveWorld, value: str, code: str, does: str) -> None:
    author(w.jobs, "on")
    go(w.jobs, value)

    def fails(_verb: str, **_said: Any) -> dict[str, Any]:
        raise PortFailed(code)

    assert listed({"message_id": "m"}, fails) == does


# -- the mailbox --------------------------------------------------------------------------------------------------


def test_a_conversation_is_read_once_until_told_afresh_and_the_whole_mailbox_never(w: LiveWorld) -> None:
    box = LiveMail(w.ask)
    [email] = box.incoming("CONV-1")
    assert (email.sender, email.text, email.ours) == (ADMIN, "Please draft it.", False)
    box.incoming("CONV-1")
    assert w.calls["mail"] == 1
    box.fresh()
    box.incoming("CONV-1")
    assert w.calls["mail"] == 2
    with pytest.raises(PortFailed):
        box.incoming()


def test_the_operators_own_reply_is_entered_and_never_sent_again(w: LiveWorld) -> None:
    box = LiveMail(w.ask)
    box.adopt["r"] = "OWN"
    reply = Reply(request_id="r", in_reply_to=GRAPH_ID, to=(ADMIN,), text="text")
    assert box.send(reply) == box.sent_lookup("r") == "OWN"
    assert w.calls == {}


def test_a_seat_is_opened_from_its_own_file_and_asks_the_brokers_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    customer, asked = tmp_path / "customer.json", []
    customer.write_text(json.dumps({"customer_id": "firm"}))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(customer))
    monkeypatch.setenv(live.HOME_ENV, str(tmp_path / "control"))
    monkeypatch.setenv("SMD_WORKSPACE_BROKER_SOCKET", "a-socket")
    from workspace_broker import broker_socket

    def request(path: str, said: dict[str, Any], **_how: Any) -> bytes:
        asked.append((path, said))
        return b'{"ok": true, "sent_id": "S"}'

    monkeypatch.setattr(broker_socket, "request", request)
    opened = seat.open_seat()
    assert opened.mail.sent_lookup("r") == "S"
    assert [(p, s["action"]) for p, s in asked] == [("a-socket", "control_sent")]
    assert opened.reading.firm.roster == () and not (tmp_path / "control").exists()
    opened.practice.close()


@pytest.mark.parametrize("on_main", [True, False])
def test_automatic_mail_is_told_by_the_seats_one_test(on_main: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared one once it is in the tree, and nothing of this package's own either way."""
    import types
    from importlib.machinery import ModuleSpec

    name, asked = "shared.automatic_mail" if on_main else "shared.inbound_message", []
    monkeypatch.setattr(seat, "_SENT_BY_A_PROGRAM", tuple(p for p in seat._SENT_BY_A_PROGRAM if p[0] == name))
    if on_main:
        shared = types.ModuleType(name)
        shared.__spec__ = ModuleSpec(name, None)
        shared.is_automatic = lambda headers: asked.append(headers) or "x" in headers  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, name, shared)
    email: Any = None
    assert seat.automatic(email, {"x" if on_main else "auto-submitted": "auto-replied"})
    assert not seat.automatic(email, None)
    assert len(asked) == (2 if on_main else 0)


# -- the reader ---------------------------------------------------------------------------------------------------


@pytest.fixture
def key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A seat whose broker keeps no copy of the key: it is in root's environment."""
    from shared import model_call

    monkeypatch.setenv(reasoner.KEPT_ENV, str(tmp_path / "none.json"))
    monkeypatch.setattr(model_call, "pricing_table", lambda: RATES)
    monkeypatch.setenv(model_call.KEY_ENV, "invented")
    return model_call.KEY_ENV


def test_the_key_is_roots_where_the_broker_keeps_none(
    key: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert reasoner.credential() == ("invented", RATES)
    assert reasoner.reasoner(tmp_path / "asks", switch.Reader("a-model", 0.03))
    with pytest.raises(reasoner.NoKey):
        reasoner.reasoner(tmp_path / "asks", switch.Reader("another", 0.03))
    monkeypatch.delenv(key)
    with pytest.raises(reasoner.NoKey):
        reasoner.credential()


# -- the workspace's command ----------------------------------------------------------------------------------------


@pytest.fixture
def wire(w: LiveWorld, monkeypatch: pytest.MonkeyPatch) -> FromWorkspace:
    """The workspace's own transport, its bytes given to the seat's command."""
    from workrunner_adapters.seat_calls import RealSeat

    monkeypatch.setattr(seat, "open_seat", lambda near=(): w._open(None, None))

    def root(argv: list[str], given: bytes) -> subprocess.CompletedProcess[bytes]:
        assert argv[:-1] == ["seat-python", "-m", "control.live.seat_cmd"]
        out = io.StringIO()
        with pytest.MonkeyPatch.context() as m:
            m.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO(given)}))
            m.setattr(sys, "stdout", out)
            code = seat_cmd.main(argv[-1:])
        return subprocess.CompletedProcess(argv, code, b"noise from the seat\n" + out.getvalue().encode(), b"")

    return FromWorkspace(over_ssh(root, RealSeat._payload, ["seat-python"]))


def test_the_workspace_does_a_whole_request_over_its_own_transport(
    w: LiveWorld, wire: FromWorkspace, letter: Path
) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    [offer] = wire.offers()["offers"]
    taken = wire.take(offer["request_id"], offer["pass_n"], "worker-1")
    request, token = taken["request_id"], taken["token"]
    assert wire.sync(request, token)["ok"] and wire.matter(request, token, MATTER)["ok"]
    letter.write_bytes(b"bytes\nwith a line\x00")
    sha = hashlib.sha256(letter.read_bytes()).hexdigest()
    assert wire.blob(request, token, sha, letter)["ok"]
    item = {"name": "l.bin", "sha256": sha, "bytes": letter.stat().st_size, "folder": {"path": "Outgoing"}}
    manifest = {
        "mail_seq_seen": taken["mail_seq"],
        "verdicts": {GRAPH_ID: "answered"},
        "reply_text": "Done.",
        "matter_id": MATTER,
        "items": [item],
    }
    assert wire.result(request, token, manifest)["ok"]
    w.rounds()
    assert w.why() == "delivered" and w.practice.where() == [(MATTER, "Outgoing", "l.bin")]
    corrected = wire.correct(request, "The date is wrong.")
    assert corrected["ok"], corrected


def test_a_seat_never_switched_on_has_no_control_to_reach_and_makes_none(w: LiveWorld, wire: FromWorkspace) -> None:
    assert wire.offers() == {"ok": False, "error": "not_reached"}
    assert seat_cmd.answer("offers", io.BytesIO(b"{}\n")) == {"ok": False, "error": "control_off"}
    assert not w.home.exists()


@pytest.mark.parametrize(
    ("verb", "given", "error"),
    [
        ("advance", b"{}\n", "unknown_verb"),
        ("take", b"[]\n", "malformed_call"),
        ("take", b'{"x":1}\n', "malformed_call"),
    ],
)
def test_a_call_that_is_none_of_the_workspaces(
    w: LiveWorld, wire: FromWorkspace, verb: str, given: bytes, error: str
) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    assert seat_cmd.answer(verb, io.BytesIO(given))["error"] == error


class Kept:
    """A User Profile that keeps what it is given."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []
        self.proposed: list[ProposedLine] = []

    def add(self, entry: Entry) -> Added:
        self.entries.append(entry)
        return Added("accepted", entry.id)

    def withdraw(self, entry_id: str, by: str, quote: str) -> Added:
        self.entries = [e for e in self.entries if e.id != entry_id]
        return Added("accepted", entry_id)

    def served(self, person: str, kind: str | None, matter: str | None = None) -> list[Line]:
        return [Line(n, e.id, e.text, e.scope.person, e.source.stated_on) for n, e in enumerate(self.entries, 1)]

    def propose(self, line: ProposedLine) -> None:
        self.proposed.append(line)


STATED = datetime(2031, 1, 5, tzinfo=timezone.utc)
ENTRY = Entry(
    "e-1", Scope("pat", None), "Grey.", "ink", Source("email", "m-1", "Grey.", "pat", STATED, "R-1"), served_in=("R-1",)
)
SEEN = ProposedLine("row", "a.pdf", "page 1", "Uses grey.")


@pytest.fixture
def looks(w: LiveWorld, wire: FromWorkspace) -> workspace.Look:
    w.turn_on()
    w.poll()
    w.rounds()
    return workspace.Look(wire._call)


def test_the_workspace_reads_the_mail_and_the_files_through_its_own_ports(w: LiveWorld, looks: workspace.Look) -> None:
    calls = dict(w.calls)
    box, files = workspace.Mail(looks, lambda *_: {}), workspace.Practice(looks, lambda *_: {})
    there = w._open(None, None)
    assert box.incoming("CONV-1") == there.mail.incoming("CONV-1") != []
    assert box.headers(GRAPH_ID) == there.mail.headers(GRAPH_ID)
    made = w.practice.make_folder(MATTER, "New", "")
    assert [f.folder_id for f in files.folders(MATTER)] == ["f-1", made]
    letter = w.home / "l.bin"
    letter.write_bytes(b"four")
    file_id = w.practice.add_file(MATTER, "f-1", "l.bin", letter, lambda _id: None)
    assert files.files(MATTER) == w.practice.files(MATTER) != []
    assert files.read_back(file_id) == w.practice.read_back(file_id)
    assert seat_cmd._named({"what": "read_back", "file_id": file_id, "matter": MATTER}) == (MATTER,)
    assert {verb for verb in w.calls if w.calls[verb] != calls.get(verb)} == {"mail"}


def test_the_profile_is_the_seats_and_a_seat_with_none_says_so(
    w: LiveWorld, looks: workspace.Look, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = workspace.Profile(looks)
    for call in (
        lambda: asked.add(ENTRY),
        lambda: asked.withdraw("e-1", "pat", "No."),
        lambda: asked.served("pat", None),
        lambda: asked.propose(SEEN),
    ):
        with pytest.raises(PortFailed, match="profile_not_set_up"):
            call()
    kept = Kept()
    monkeypatch.setattr(seat, "open_seat", lambda near=(): replace(w._open(None, None), profile=kept))
    assert asked.add(ENTRY) == Added("accepted", "e-1") and kept.entries == [ENTRY]
    assert asked.served("pat", None) == [Line(1, "e-1", "Grey.", "pat", STATED)]
    asked.propose(SEEN)
    assert kept.proposed == [SEEN]
    assert asked.withdraw("e-1", "pat", "No.").state == "accepted" and not asked.served("pat", None)


def test_a_look_that_fails_says_why_and_is_not_taken_for_a_seat_out_of_reach(
    w: LiveWorld, looks: workspace.Look, monkeypatch: pytest.MonkeyPatch
) -> None:
    for what, more, code in (
        ("advance", {}, "unknown_look"),
        ("files", {}, "malformed_call"),
        ("files", {"matter": MATTER, "x": 1}, "malformed_call"),
        ("incoming", {"conversation_id": None}, "one_conversation_at_a_time"),
        ("headers", {"message_id": "nobody"}, "broker_"),
    ):
        with pytest.raises(PortFailed, match=code):
            looks(what, **more)

    def gone(near: Any = ()) -> Any:
        raise KeyError("words of a client")

    monkeypatch.setattr(seat, "open_seat", gone)
    assert looks.call("look", {"what": "files", "matter": MATTER}) == {
        "ok": False, "error": "control_failed", "what": "KeyError", "protocol": 1,
    }  # fmt: skip


def test_a_look_at_a_seat_never_switched_on_makes_nothing(w: LiveWorld, wire: FromWorkspace) -> None:
    assert wire._call("look", {"what": "files", "matter": MATTER})["error"] == "control_off"
    assert not w.home.exists()


# -- readiness ----------------------------------------------------------------------------------------------------


def test_ready_only_when_every_gate_is_open_and_the_record_is_untouched(
    w: LiveWorld, key: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    customer = tmp_path / "customer.json"
    firm = {"customer_id": "firm", "connectors": {"Email": {"adapter": "msgraph", "enabled": True}}}
    customer.write_text(json.dumps(firm))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(customer))

    def ready() -> dict[str, Any]:
        return ready_seat.ready(lambda: w._open(None, None))

    assert {"switch:not_authored", "loop_ticking"} <= set(ready()["not_ready"])
    assert not w.home.exists()
    author(w.jobs, "shadow")
    w.poll()
    w.rounds()
    release = tmp_path / "REF"
    release.write_text("a" * 40)
    monkeypatch.setattr(ready_seat, "RELEASE", release)
    assert ready()["not_ready"] == ["workspace"]
    assert ready_seat.ready(lambda: w._open(None, None), "b" * 40)["not_ready"] == ["workspace"]
    before = live.store(w.home).read_bytes()
    assert ready_seat.ready(lambda: w._open(None, None), "a" * 40)["ready"]
    said = ready()
    assert said["ready"], said["not_ready"]
    assert live.store(w.home).read_bytes() == before
    customer.write_text(json.dumps({**firm, "a": [{"lamp_allowance_per_cycle": 3}]}))
    said = ready()
    assert said["not_ready"] == ["allowances_not_applied"] and said["allowances"] == ["lamp_allowance_per_cycle"]
    customer.write_text(json.dumps({**firm, "a": [{"lamp_allowance_per_cycle": 3}], "limits": {"mode": "proceed"}}))
    said = ready()  # the seat goes on past them, on the older path too
    assert said["ready"] and said["allowances"] == ["lamp_allowance_per_cycle"]
    customer.write_text(json.dumps({"customer_id": "firm"}))
    assert ready()["not_ready"] == ["mail_path"]


# -- the purge ----------------------------------------------------------------------------------------------------


def _purge(w: LiveWorld, *how: str) -> int:
    return purge.main([*how, "--home", str(w.home), "--audit-db", str(w.broker.audit_db_path)])


def test_a_matter_is_taken_out_whole_and_proved_gone(w: LiveWorld) -> None:
    assert _purge(w, "--matter", MATTER, "--probe") == 3  # no store is never a count of nothing
    w.turn_on()
    w.poll()
    w.rounds()
    w.work()
    request = w.request().id
    assert _purge(w, "--request", request, "--confirm") == 2  # its work is under way
    w.rounds()
    both = (("--matter", MATTER), ("--request", request))
    for how in both:
        assert _purge(w, *how) == 0 and _purge(w, *how, "--probe") == 1
    assert _purge(w, "--matter", MATTER, "--confirm") == 0
    for how in both:
        assert _purge(w, *how, "--probe") == 0
    assert w.ask("sent", request_id=request)["sent_id"] == ""
    assert not (live.spool(w.home) / request).exists()
    left = b"".join(p.read_bytes() for p in w.home.rglob("*") if p.is_file())
    assert b"Please draft it." not in left and b"The letter is in Outgoing." not in left


def test_every_table_of_the_record_is_covered(w: LiveWorld) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    conn = schema.connect_read_only(live.store(w.home))
    try:
        names = {n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()
    assert {n for n in names if n.startswith("request")} == set(purge._DELETES)
