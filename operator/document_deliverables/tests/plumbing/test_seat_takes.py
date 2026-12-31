"""Every call this side makes to the seat's own command, taken by that command itself.

``RealSeat`` builds the line; what follows ``tasks.handover_seat`` in it goes to the real ``handover_seat.run``, and that
one's own answer comes back over the wire. Only the broker behind it and the client's system are invented. A verb, a
word more or less, or a name in a record that the two sides do not share is red here. Every value is made up.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shlex
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tasks import handover_attach, handover_seat

from document_deliverables.plumbing import OPS
from document_deliverables.plumbing import seat as real
from document_deliverables.plumbing.scripts import PROGRAMS
from document_deliverables.tests.plumbing.fake_seat import ALLOWS, RECORD, ROW, SETTINGS, _block_name

REPO = Path(__file__).resolve().parents[4]
FROZEN = json.loads((REPO / "operator/runners/tasks/tests/goldens/wire.json").read_text(encoding="utf-8"))["verbs"]
MATTER, SHA = "id-given", "a" * 64  # the matter's id is what ``handover_matter`` gives as ``id``
PAPER = {"file_id": "paper-given", "pages": "3-11", "sha256": SHA, "task": "task-given"}
PIECE = 4  # the largest file this broker answers whole
#: The ways that end in the seat's command. The others run a program this side carries whole (``PROGRAMS``).
THERE = sorted(op for op, o in OPS.items() if o.way in ("broker", "record"))


class NotFound(Exception):
    status = 404


class Seat:
    """The far end of the wire: files placed for one command, that command run, and what its broker was asked."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.placed = tmp, dict[str, Path]()
        self.words: list[list[str]] = []
        self.asked: list[dict[str, Any]] = []
        self.looked: list[str] = []  # what the client's system was asked for
        self.file = b"abc"

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        line = shlex.split(argv[-1])
        if put := re.search(r"cat > (\S+?)[; ]", argv[-1]):
            self.placed[put[1]] = self.tmp / Path(put[1]).name
            self.placed[put[1]].write_bytes(kw["input"])
        elif "rm" in line:
            self.placed.pop(line[-1]).unlink()
        else:
            words = line[line.index("tasks.handover_seat") + 1 :]
            self.words.append(words)
            here = [str(self.placed.get(w, w)) for w in words]
            said = handover_seat.run(here, self.broker, lambda: self.sha, lambda: self.matter, lambda: self)
            return subprocess.CompletedProcess(argv, 0, (handover_seat.SENTINEL + json.dumps(said)).encode(), b"")
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    def broker(self, ask: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(ask)
        if ask["action"] == "firm_answer_file":
            at = ask.get("offset")
            if at is None and len(self.file) > PIECE:
                return {"ok": False, "error": "file_in_pieces"}
            piece = self.file if at is None else self.file[at : at + PIECE]
            told = {"size": len(self.file), "sha256": hashlib.sha256(self.file).hexdigest(), "offset": at or 0}
            return {"ok": True, "name": "note.pdf", "b64": base64.b64encode(piece).decode(), **told}
        row = {"matter_id": MATTER, "envelope": {}}
        return {"ok": True, "row": row, "supports": [handover_attach.ATTACH], "outcome": "sent"}

    def sha(self, matter: str, file_id: str) -> str:
        self.looked += [matter, file_id]
        return SHA

    def matter(self, number: str) -> str:
        self.looked.append(number)
        return MATTER

    def get(self, path: str) -> Any:
        """The client's system, asked for a paper: it is not there, which ends the look."""
        self.looked += path.split("/")
        raise NotFound


@pytest.fixture
def far(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Seat:
    made = Seat(tmp_path)
    monkeypatch.setattr(subprocess, "run", made.run)
    monkeypatch.setattr(real.time, "sleep", lambda _s: None)
    monkeypatch.setattr(handover_seat.seat_stop, "held", lambda: "")
    (tmp_path / "customer.yaml").write_text(SETTINGS.format(exposure=ALLOWS))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "customer.yaml"))
    return made


@pytest.fixture
def seat(far: Seat) -> real.RealSeat:
    return real.RealSeat("hermes-example", REPO, log=lambda _line: None)


def leaves(value: Any) -> Iterator[Any]:
    if isinstance(value, dict | list):
        for v in value.values() if isinstance(value, dict) else value:
            yield from leaves(v)
    else:
        yield value


def record() -> dict[str, Any]:
    """A delivery with every name a record may have, but its papers, which are asked for apart."""
    full = {name: f"{name}-given" for name in (*RECORD, _block_name()) if name != "attach"}
    return full | {"owed_id": ROW, "files": [{"file_id": "file-given", "name": "a.docx", "bytes": 3, "sha256": SHA}]}


def given(op: str, every: bool) -> dict[str, Any]:
    """The call's arguments as the contract names them: the ones it must have, or every one."""
    whole = {"owed_id": ROW, "tasks": ["task-a", "task-b"], "reclaim": True, "attach": [PAPER], "record": record()}
    names = [n for n in OPS[op].args.split() if every or not n.endswith("?")]
    return {n: whole.get(n, f"{n}-given") for n in (name.rstrip("?") for name in names)}


def taken(seat: real.RealSeat, far: Seat, op: str, args: dict[str, Any], says: dict[str, Any] | None = None) -> None:
    """The call reaches the seat's command, is one it knows, and everything given, and nothing else, goes on from it."""
    said = seat.call(op, **args)
    assert said.get("error") not in ("usage", "not_an_object"), (op, far.words)
    assert {k: said.get(k) for k in says or {"ok": True}} == (says or {"ok": True}), (op, said)
    assert far.asked and {a["action"] for a in far.asked} <= set(FROZEN), op
    # It names the file alone, since a rule rests on its email; and the seat says itself whose an older ask's is.
    named = {"handover_rule": {"owed_id"}, "handover_prefer": {"signer"}}.get(op, set())
    lost = [
        v
        for v in leaves({k: v for k, v in args.items() if k not in named})
        if v not in [*leaves(far.asked), *far.looked]
    ]
    assert not lost, f"{op}: given, and never passed on: {lost}"
    own = [a["action"] for a in far.asked] + ["handover_job", MATTER]  # what the seat's command says of itself
    own += ["sender", "stated"] if op == "handover_prefer" else []
    strays = [v for v in leaves(far.asked) if v and isinstance(v, str) and v not in [*leaves(args), *own]]
    assert not strays, f"{op}: passed on, and never given: {strays}"
    assert not far.placed, "a file placed for one command is left there"


#: The papers are looked for on the matter, where this seat has none: that answer is past every name in the record.
NO_PAPER = {"error": handover_attach.REFUSED, "refused": [{"file_id": PAPER["file_id"], "code": "not_on_matter"}]}


def asks(seat: real.RealSeat, far: Seat, op: str, every: bool) -> None:
    if op != "handover_attach":
        return taken(seat, far, op, given(op, every))
    papers(seat, far, op, given(op, every))


def papers(seat: real.RealSeat, far: Seat, op: str, args: dict[str, Any]) -> None:
    """Its pages and its sha256 are checked before the client's system is asked, so they are not passed on as such."""
    said = seat.call(op, **args)
    told = [{k: r[k] for k in ("file_id", "code")} for r in said.get("refused") or []]
    assert {"error": said.get("error"), "refused": told} == NO_PAPER, (op, said)
    assert {a["action"] for a in far.asked} <= set(FROZEN) and {MATTER, PAPER["file_id"]} <= set(far.looked)


# -- every call --------------------------------------------------------------------------------------------------------


def test_every_way_ends_in_the_seats_command_or_in_a_program_of_this_sides_own() -> None:
    begun = {"send_file", "send_version"}  # a file's send is begun there, its bytes put from here
    ours = {f"begin_{o.name}" if op in begun else o.name for op, o in OPS.items() if o.way and op not in THERE}
    assert THERE and ours <= set(PROGRAMS)


@pytest.mark.parametrize("every", [False, True], ids=["what it must have", "every argument"])
@pytest.mark.parametrize("op", THERE)
def test_the_seats_command_takes_the_call(op: str, every: bool, seat: real.RealSeat, far: Seat) -> None:
    asks(seat, far, op, every)


def test_a_delivery_that_carries_papers_names_them_as_the_seat_reads_them(seat: real.RealSeat, far: Seat) -> None:
    papers(seat, far, "handover_deliver", {"record": record() | {"attach": [PAPER]}})


@pytest.mark.parametrize(("data", "offsets"), [(b"abc", [None]), (b"abcdefghij", [None, 0, 4, 8])])
def test_the_seats_command_takes_an_answers_file_whole_and_in_pieces(
    data: bytes, offsets: list[int | None], seat: real.RealSeat, far: Seat, tmp_path: Path
) -> None:
    far.file = data
    ask = {"graph_message_id": "message-given", "attachment_id": "attachment-given"}
    said = seat.call("answer_file", **ask, dest=str(tmp_path / "got"))
    assert said["ok"] and (tmp_path / "got").read_bytes() == data, said
    assert [a.get("offset") for a in far.asked] == offsets
    assert all(a.items() >= ask.items() and a["action"] in FROZEN for a in far.asked)


# -- it can fail -------------------------------------------------------------------------------------------------------

UNSHARED = {
    "another verb": lambda verb, words: (f"{verb}-renamed", *words),
    "a word less": lambda verb, words: (verb, *words[:-1]),
    "a word more": lambda verb, words: (verb, *words, "one-more"),
}


@pytest.mark.parametrize("change", UNSHARED)
@pytest.mark.parametrize("op", [*THERE, "answer_file"])
def test_a_line_the_two_sides_do_not_share_is_red(
    op: str, change: str, seat: real.RealSeat, far: Seat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = seat.broker
    monkeypatch.setattr(seat, "broker", lambda verb, *words: whole(*UNSHARED[change](verb, words)))
    if op == "answer_file":
        said = seat.call(op, graph_message_id="m", attachment_id="a", dest=str(tmp_path / "got"))
        assert said == {"ok": False, "error": "usage"}
        return
    with pytest.raises(AssertionError):
        asks(seat, far, op, every=True)


@pytest.mark.parametrize("name", sorted({*RECORD, _block_name()} - {"owed_id", "attach"}))
def test_a_name_in_a_record_the_two_sides_do_not_share_is_red(name: str, seat: real.RealSeat, far: Seat) -> None:
    said = record()
    said[f"{name}_renamed"] = said.pop(name)
    with pytest.raises(AssertionError, match="never passed on"):
        taken(seat, far, "handover_deliver", {"record": said})
