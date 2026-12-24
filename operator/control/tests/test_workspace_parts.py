"""The pieces of the workspace's side apart: programs left running, the Lead's words and files, the seat's transport,
the two launchers."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from control import pack, pricing
from control import supervisor_inputs as si
from control.checklist_run import Fault, load_work
from control.items import code_inputs, reasoning_inputs
from control.ports import Ask, Item, Limit
from control.reasoners import asks
from control.tests.test_supervisor import docx
from control.tests.workspace_world import KIND, Workspace, lay, ready
from control.workspace import correct, home, lead, runs, seat, wiring
from workrunner_adapters import seat_calls

OPERATOR = Path(__file__).resolve().parents[2]


def _over(run: Path) -> int:
    until = time.monotonic() + 20
    while (code := runs.ended(run)) is None and time.monotonic() < until:
        time.sleep(0.05)
    assert code is not None
    return code


def _env(tmp: Path) -> dict[str, str]:
    return {"HOME": str(tmp), "PATH": os.environ["PATH"], "PYTHONPATH": os.pathsep.join(filter(None, sys.path))}


def test_a_program_is_left_running_and_says_how_it_ended(tmp_path: Path) -> None:
    echo = [sys.executable, "-c", "import sys; print(sys.stdin.read()); sys.exit(3)"]
    runs.start(tmp_path / "a", echo, "blue", tmp_path, 20, _env(tmp_path))
    assert _over(tmp_path / "a") == 3
    assert (tmp_path / "a" / "said.json").read_text(encoding="utf-8").strip() == "blue"


def test_a_program_that_takes_too_long_is_ended_and_one_that_is_gone_is_lost(tmp_path: Path) -> None:
    nap = [sys.executable, "-c", "import time; time.sleep(60)"]
    runs.start(tmp_path / "a", nap, "", tmp_path, 0.2, _env(tmp_path))
    assert _over(tmp_path / "a") == runs.OUT_OF_TIME
    runs.start(tmp_path / "b", ["/no/such/program"], "", tmp_path, 5, _env(tmp_path))
    assert _over(tmp_path / "b") == runs.NOT_STARTED
    assert runs.ended(tmp_path / "never") == -1
    (tmp_path / "gone").mkdir()
    (tmp_path / "gone" / "pid.json").write_text(json.dumps({"pid": os.getpid(), "born": "another day"}))
    assert runs.ended(tmp_path / "gone") == -1


def test_the_lead_is_given_its_words_its_money_and_one_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    claude = tmp_path / "claude-stand-in"
    claude.write_text(
        f"#!{sys.executable}\nimport json, sys\n"
        "print(json.dumps({'type': 'result', 'total_cost_usd': 0.25, 'argv': sys.argv[1:]}))\n",
        encoding="utf-8",
    )
    claude.chmod(0o755)
    leads = runs.LiveLeads(str(claude), "a-model", tmp_path / "settings.json", tmp_path, _env(tmp_path))
    leads.start(tmp_path / "one", "the words", "session-1", 4.5, 20)
    assert _over(tmp_path / "one") == 0
    assert leads.ended(tmp_path / "one") == runs.Ended(0.25)
    argv = json.loads((tmp_path / "one" / "said.json").read_text(encoding="utf-8"))["argv"]
    assert argv[argv.index("--session-id") + 1] == "session-1" and argv[argv.index("--max-budget-usd") + 1] == "4.50"
    known = tmp_path / "claude" / "projects" / "here"
    known.mkdir(parents=True)
    (known / "session-1.jsonl").write_text("", encoding="utf-8")
    leads.start(tmp_path / "two", "more words", "session-1", 4.25, 20)
    assert _over(tmp_path / "two") == 0
    argv = json.loads((tmp_path / "two" / "said.json").read_text(encoding="utf-8"))["argv"]
    assert argv[argv.index("--resume") + 1] == "session-1" and "--session-id" not in argv


def test_the_brief_is_short_and_of_the_work_only() -> None:
    brief = lead.BRIEF.read_text(encoding="utf-8")
    assert len(brief.split()) < 600
    assert not re.search(r"attorney|law|legal|court|checklist|supervisor|budget|token", brief, re.IGNORECASE)


@pytest.fixture
def laid(tmp_path: Path) -> tuple[Workspace, home.Pass]:
    """A request whose Lead has its shelf."""
    w = Workspace(tmp_path, lay())
    one = w.firm.email("m-1")
    w.tick()
    w.lead.slow = False
    p = w.at(one)
    with home.locked(p.lock):
        got = lead.read(w.setup, p)
    assert got is not None and got.say == lead.LAY and not got.faults
    w.lead.does = [ready()]
    w.tick()
    return w, w.at(one)


def test_the_build_record_and_the_result_are_what_the_checks_read(laid: tuple[Workspace, home.Pass]) -> None:
    w, p = laid
    (p.home / "photo.pdf").write_bytes(b"an exhibit")
    sha = lead.hashlib.sha256(b"an exhibit").hexdigest()
    made = {"sha256": sha, "mark": "1", "pages": 1}
    (p.home / lead.EXHIBITS).write_text(json.dumps({"files": [made]}), encoding="utf-8")
    raw = lead.Answer(raw=dict(ready()(p.home, "") or {})).raw
    raw["files"].append({"path": "photo.pdf", "name": "Exhibit 1.pdf", "folder": {"id": "f-1", "asked": "in Outgoing"}})
    assert not list(lead._ready_faults(w.setup, p, raw))
    lead.write_result(p, raw)
    ctx = load_work(p.home, w.setup.ports, home.read_json(p.home / "row.json"))
    letter, photo = reasoning_inputs.papers(ctx)
    assert [x.name for x in letter.examples] == ["one.docx"] and photo.exhibit and photo.mark == "1"
    assert [x.name for x in code_inputs.drafted(ctx)] == ["letter.txt"]
    assert wiring._starting(ctx) == (p.home / "library" / KIND / "examples" / "one.docx").resolve()
    assert ctx.result["form"] == "new_document" and all(f.path.is_absolute() for f in ctx.files)
    items = lead.manifest(p, raw)["items"]
    assert items[1]["folder"] == {"id": "f-1"} and items[1]["sha256"] == sha
    (p.home / "photo.pdf").write_bytes(b"changed since")
    assert lead._exhibit(p.home, raw["files"][1]) is None


@pytest.mark.parametrize(
    ("over", "told"),
    [
        ({"emails": {}}, "one verdict for each"),
        ({"emails": {"m-1": "maybe"}}, "A verdict is"),
        ({"emails": {"m-1": "nothing_asked"}}, "no email it answers"),
        ({"reply": ""}, "there is no `reply`"),
        ({"files": "letter.txt"}, "list of objects"),
        ({"kept": ["f-1"]}, "list of objects"),
        ({"files": [{"name": "letter.txt"}]}, "a `path` and a `name`"),
        ({"files": [{"name": "letter.txt", "path": "letter.txt"}]}, "`started_from` names"),
    ],
)
def test_an_answer_out_of_form_is_said_in_words(
    laid: tuple[Workspace, home.Pass], over: dict[str, Any], told: str
) -> None:
    w, p = laid
    raw = (ready()(p.home, "") or {}) | over
    assert any(told in f for f in lead._ready_faults(w.setup, p, raw))


def test_the_one_reasoner_and_the_parts_are_made_of_the_pack_the_row_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = next(iter(pricing.table()))
    models, sent = {"first": name, "second": name, "third": name}, []
    known = {"lamps": SimpleNamespace(models=lambda: models)}
    monkeypatch.setattr(pack, "load", lambda name: known[name])
    home.write_json(tmp_path / "home" / "row.json", {"pack": "lamps"})

    def send(params: dict[str, Any], _seconds: float) -> dict[str, Any]:
        sent.append(params)
        raise RuntimeError("no call is made in a test")

    launched: list[Path] = []
    of = wiring.readers(send, lambda _argv, run: launched.append(run), 2)
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "brief.md").write_text("Read it.", encoding="utf-8")
    ask = Ask("supervisor", "read-1", [Item("p", "", "?")], folder, "verdict/1", Limit(1.0, 60, 1), "third")
    handle = of(tmp_path / "home").start(ask)
    assert handle.startswith("folder:") and launched and not sent
    assert of(tmp_path / "home").result(handle) is None  # another process finds it by its handle
    w = Workspace(tmp_path)
    drawn_by: list[str] = []
    setup = replace(w.setup, given=None, eyes=lambda name: (drawn_by.append(name), w.setup.eyes(name))[1])
    own = setup.parts_for({"pack": "lamps"})
    assert drawn_by == ["lamps"]
    assert own.supervisor is not None and own.plants is not None and own.rebuttals is not None


def test_the_live_eyes_print_a_word_file_as_the_pack_they_are_named_for_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = tmp_path / "count.docx"
    paper.write_bytes(docx("Two lamps are lit."))
    prints: list[bytes | None] = [b"%PDF one", None]
    asked: list[str] = []

    def load(name: str) -> SimpleNamespace:
        asked.append(name)
        return SimpleNamespace(pdf=lambda _data: prints.pop(0))

    def render(path: Path, n: int) -> str:
        return base64.b64encode(path.read_bytes() + f" page {n}".encode()).decode()

    monkeypatch.setattr(pack, "load", load)
    monkeypatch.setattr(asks, "renderer", lambda: SimpleNamespace(render=render, close=lambda: None))
    draw = si.live_eyes("lamps").draw
    assert asked == ["lamps"]
    assert draw(paper, [1, 2]) == {1: b"%PDF one page 1", 2: b"%PDF one page 2"}
    assert draw(paper, [1]) == {}  # this machine could not print it


def test_the_live_eyes_of_a_pack_that_is_not_there_are_refused() -> None:
    with pytest.raises(Fault, match="unknown_pack"):
        si.live_eyes("no_such_trade")


def test_the_transport_carries_arguments_and_bytes_and_tells_silence(tmp_path: Path) -> None:
    seen: list[tuple[list[str], bytes]] = []

    def root(argv: list[str], stdin: bytes) -> subprocess.CompletedProcess[bytes]:
        seen.append((argv, stdin))
        return subprocess.CompletedProcess(argv, 0, b'{"ok": true, "protocol": 1}', b"")

    (tmp_path / "f").write_bytes(b"\x00bytes")
    call = seat.over_ssh(root, json.loads, ["python"])
    assert seat.Seat(call).blob("r", "t", "sha", tmp_path / "f")["ok"]
    argv, stdin = seen[0]
    head, _, body = stdin.partition(b"\n")
    assert argv == ["python", "-m", seat.SEAT_COMMAND, "blob"] and body == b"\x00bytes"
    assert json.loads(head) == {"request_id": "r", "token": "t", "sha": "sha"}
    assert not any("letter" in a for a in argv)
    for said in (b"", b'{"ok": true}'):
        call = seat.over_ssh(lambda a, _i, s=said: subprocess.CompletedProcess(a, 0, s, b""), json.loads, [])
        assert seat.Seat(call).offers() == {"ok": False, "error": seat.NOT_REACHED}


def test_every_call_puts_the_controls_own_folder_on_the_seats_import_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without it the seat answers "No module named control" to every call."""
    seen: list[list[str]] = []

    class Seat(seat_calls.RealSeat):
        def _root(self, argv: list[str], *_a: Any, **_k: Any) -> Any:
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(seat_calls, "RealSeat", Seat)
    assert seat.Seat(seat.real("hermes-a-seat", OPERATOR.parent, print)).offers()["error"] == seat.NOT_REACHED
    layout = seat_calls.layout(OPERATOR.parent)
    assert f"PYTHONPATH={layout['CONTROL_ROOT']}" in seen[0][: seen[0].index(layout["JOBS_PYTHON"])]


def test_ops_correct_sends_the_text_as_it_is(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one = w.firm.email("m-1")
    w.tick(8)
    words = tmp_path / "words.txt"
    words.write_text("The visit is in June, not in May.\n", encoding="utf-8")
    args = [one, "--text-file", str(words), "--seat-app", "a-seat"]
    assert correct.main(args, lambda _app: w.call) == 0
    assert "on record" in capsys.readouterr().out
    offered = w.firm.control.offers()["offers"]
    assert w.firm.control.take(offered[0]["request_id"], 1, "x")["correction"] == words.read_text(encoding="utf-8")
    words.write_text(" \n", encoding="utf-8")
    assert correct.main(args, lambda _app: w.call) == 2


def test_the_launchers_do_nothing_where_nothing_is_set_up(tmp_path: Path) -> None:
    env = _env(tmp_path) | {"OPS_REPO": str(OPERATOR.parent), "OPS_CONTROL_PY": sys.executable}
    bin_ = OPERATOR / "ops-machine" / "bin"

    def ran(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)  # noqa: S603 - our own launchers, fixed arguments

    if wiring.live() is None:
        got = ran(str(bin_ / "ops-control"))
        assert got.returncode == 0 and "no control set up" in got.stdout
    assert ran(str(bin_ / "ops-correct"), "r-1").returncode == 2
    (tmp_path / "t").write_text("words", encoding="utf-8")
    got = ran(str(bin_ / "ops-correct"), "r-1", "--text-file", str(tmp_path / "t"))
    assert got.returncode == 2 and "names no seat" in got.stdout
