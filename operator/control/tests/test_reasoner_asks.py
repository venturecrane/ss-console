"""The live reader of asks that carry their material. The HTTP request is a stand-in: no model is called."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from control import asking
from control.asking import HOW
from control.intake import read as intake
from control.ports import Answered, Ask, Item, Limit
from control.pricing import Price
from control.reasoners import asks
from control.state import State
from workrunner_adapters.check_questions import Material
from workspace_broker import model_call

MODELS = {"first": "model-one", "second": "model-two"}
PRICES = {"first": Price(1e-6, 1e-5), "second": Price(2e-6, 2e-5)}
SAID = "The blue kite flew on Monday."
MET = {"property": "p", "item": "i", "answer": "met", "file": "", "place": "", "quote": "", "why": "It does."}
BROKEN = {**MET, "answer": "broken", "file": "a.docx", "place": "P1", "quote": "blue kite"}


def ask(name: str = "one", **changes: Any) -> Ask:
    material = [Material("text", HOW, "Answer in JSON."), Material("text", "a.docx | P1", SAID)]
    made = Ask(
        "checker", name, [Item("p", "i", "a.docx | P1\nIs it so?")], material, "items/1", Limit(1, 60, 1), "first"
    )
    return replace(made, **changes)


def reply(answers: Any) -> dict[str, Any]:
    text = answers if isinstance(answers, str) else json.dumps(answers)
    return {"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 1000, "output_tokens": 100}}


class Http:
    """What ``model_call`` posts through. ``then`` is the answer, an error to raise, or what makes one."""

    def __init__(self, then: Any = None) -> None:
        self.then = reply([MET]) if then is None else then
        self.sent: list[dict[str, Any]] = []

    def __call__(self, _host: str, _method: str, _path: str, _headers: dict, body: bytes, _deadline: float) -> Any:
        self.sent.append(json.loads(body))
        got = self.then() if callable(self.then) else self.then
        if isinstance(got, Exception):
            raise got
        return got


Make = Callable[..., asks.Asks]


@pytest.fixture
def make(tmp_path: Path) -> Make:
    def made(http: Http, **more: Any) -> asks.Asks:
        given = {"prices": PRICES, "render": lambda _token: None, **more}
        return asks.Asks(tmp_path / "reads", MODELS, asks.keyed("test-key", http), **given)

    return made


def wait(reader: asks.Asks, handle: str) -> Answered:
    until = time.monotonic() + 10
    while time.monotonic() < until:
        if (got := reader.result(handle)) is not None:
            return got
        time.sleep(0.005)
    raise AssertionError("it never ended")


def test_an_ask_is_one_request_and_its_answer_comes_back(make: Make) -> None:
    http = Http(reply([BROKEN]))
    reader = make(http)
    got = wait(reader, reader.start(ask()))
    assert (got.ask_id, got.status, got.answers) == ("one", "answered", [BROKEN])
    assert got.spent_usd == pytest.approx(1000 * 1e-6 + 100 * 1e-5)
    (sent,) = http.sent
    assert sent["model"] == "model-one" and "tools" not in sent
    assert [b["text"] for b in sent["system"]] == ["Answer in JSON."]
    said = "\n".join(b["text"] for b in sent["messages"][0]["content"])
    assert SAID in said and "property: p\nitem: i\n" in said and "Answer in JSON." not in said


def test_start_does_not_wait_for_the_answer(make: Make) -> None:
    go = threading.Event()
    reader = make(Http(lambda: go.wait(10) and reply([MET])))
    handle = reader.start(ask())
    assert reader.result(handle) is None
    go.set()
    assert wait(reader, handle).status == "answered"


@pytest.mark.parametrize(
    ("then", "status", "paid"),
    [
        (model_call.ModelCallError("model call failed: HTTP 529"), "unreached", False),
        (model_call.ModelCallError("model call failed: TimeoutError"), "unreached", True),
        ({"type": "error"}, "unreached", True),
        (RuntimeError("a fault of our own"), "unreached", True),
        (reply("It all looks right to me."), "malformed", True),
        (reply('Here: [{"answer": "met"}]'), "malformed", True),
        (reply([]), "malformed", True),
        (reply("[1]"), "malformed", True),
        (reply([MET, MET]), "malformed", True),
        (reply([{**MET, "answer": "probably"}]), "malformed", True),
        (reply([{**BROKEN, "quote": "red kite"}]), "malformed", True),
        ({"content": []}, "malformed", True),
        (reply(f"```json\n{json.dumps([MET])}\n```"), "answered", True),
    ],
)
def test_nothing_but_an_answer_in_form_is_an_answer(make: Make, then: Any, status: str, paid: bool) -> None:
    reader = make(Http(then))
    got = wait(reader, reader.start(ask()))
    assert (got.status, got.spent_usd > 0) == (status, paid)
    assert bool(got.answers) == (status == "answered")


def test_the_same_ask_is_paid_for_once_and_another_model_reads_for_itself(make: Make) -> None:
    http = Http()
    first = make(http)
    wait(first, first.start(ask()))
    later = make(http)  # another process, the same folder
    again = later.result(later.start(ask()))
    assert again is not None and (again.status, again.answers, again.spent_usd) == ("answered", [MET], 0.0)
    assert len(http.sent) == 1
    for confirm in (ask(model_key="second"), asking.put_again(ask(), "second", ask().items)):
        assert wait(later, later.start(confirm)).status == "answered"
    assert [s["model"] for s in http.sent] == ["model-one", "model-two", "model-two"]


def test_an_ask_put_twice_while_it_runs_is_one_request(make: Make) -> None:
    go = threading.Event()
    http = Http(lambda: go.wait(10) and reply([MET]))
    one, two = make(http), make(http)
    handle = one.start(ask())
    assert two.start(ask()) == handle and two.result(handle) is None
    go.set()
    assert wait(two, handle).status == "answered" and len(http.sent) == 1


def test_an_answer_out_of_form_is_not_kept(make: Make) -> None:
    answers = iter([reply("no"), reply([MET])])
    reader = make(Http(lambda: next(answers)))
    one = reader.start(ask())
    assert wait(reader, one).status == "malformed"
    two = reader.start(ask())
    assert wait(reader, two).status == "answered" and two != one


def test_no_more_run_at_once_than_the_control_asks_at_once(make: Make) -> None:
    go, lock, now, most = threading.Event(), threading.Lock(), [0], [0]

    def then() -> Any:
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        go.wait(10)
        with lock:
            now[0] -= 1
        return reply([MET])

    http = Http(then)
    reader = make(http, at_once=50)
    handles = [reader.start(ask(f"n{n}")) for n in range(asking.AT_ONCE + 3)]
    until = time.monotonic() + 10
    while len(http.sent) < asking.AT_ONCE and time.monotonic() < until:
        time.sleep(0.005)
    time.sleep(0.05)
    assert len(http.sent) == asking.AT_ONCE
    go.set()
    assert {wait(reader, h).status for h in handles} == {"answered"} and most[0] == asking.AT_ONCE


@pytest.mark.parametrize("limit", [Limit(0.001, 60, 1), Limit(1, 60, 0)])
def test_an_ask_over_its_limit_is_never_sent(make: Make, limit: Limit) -> None:
    http = Http()
    reader = make(http)
    got = reader.result(reader.start(ask(limit=limit)))
    assert got is not None and (got.status, got.answers, got.spent_usd) == ("over_limit", [], 0.0)
    assert http.sent == []


def test_the_room_to_answer_is_what_the_money_buys(make: Make) -> None:
    http = Http()
    reader = make(http)
    for name, usd in (("little", 0.03), ("plenty", 5.0)):
        wait(reader, reader.start(ask(name, limit=Limit(usd, 60, 1))))
    little, plenty = (s["max_tokens"] for s in http.sent)
    assert little * PRICES["first"].tokens_out <= 0.03 and plenty == asks.ROOM + asks.ROOM_EACH


def test_past_its_wall_an_ask_is_unreached_though_the_call_hangs(make: Make) -> None:
    go, clock = threading.Event(), [100.0]
    reader = make(Http(lambda: go.wait(10) and reply([MET])), at_once=1, now=lambda: clock[0])
    hung, queued = reader.start(ask()), reader.start(ask("two"))
    assert reader.result(hung) is None and reader.result(queued) is None
    clock[0] += 61
    for handle in (hung, queued):
        got = reader.result(handle)
        assert got is not None and got.status == "unreached"
    go.set()
    until = time.monotonic() + 10
    while not Path(queued).with_suffix(".said").is_file() and time.monotonic() < until:
        time.sleep(0.005)
    got = reader.result(queued)
    assert got is not None and (got.status, got.spent_usd) == ("unreached", 0.0)  # its turn came too late: never sent


_DIES = """
import os, sys, time
from pathlib import Path
from control.reasoners import asks
from control.tests import test_reasoner_asks as t
answers = sys.argv[2] == "after"
def then():
    return t.reply([t.MET]) if answers else time.sleep(60)
r = asks.Asks(Path(sys.argv[1]), t.MODELS, asks.keyed("test-key", t.Http(then)), prices=t.PRICES)
h = r.start(t.ask())
print(h, flush=True)
if answers:
    t.wait(r, h)
os._exit(9)
"""


@pytest.mark.parametrize(("died", "status"), [("after", "answered"), ("during", "unreached")])
def test_a_handle_from_a_dead_process_is_never_left_running(make: Make, tmp_path: Path, died: str, status: str) -> None:
    root = Path(asks.__file__).resolve().parents[2]
    ran = subprocess.run(  # noqa: S603 - this interpreter and the program above, no shell
        [sys.executable, "-c", _DIES, str(tmp_path / "reads"), died],
        cwd=root, capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert ran.returncode == 9, ran.stderr
    http = Http()
    reader = make(http)
    got = reader.result(ran.stdout.strip())
    assert got is not None and got.status == status and got.spent_usd > 0
    assert wait(reader, reader.start(ask())).status == "answered"
    assert len(http.sent) == (0 if status == "answered" else 1)


def test_a_picture_is_shown_and_one_that_cannot_be_is_not_asked_about(make: Make) -> None:
    http, seen = Http(), []
    page = Material("picture", "scan.pdf | page 2", "/somewhere/scan.pdf#page=2")
    shown = ask(material=[*ask().material, page])  # type: ignore[misc]
    assert make(http).start(shown) and not seen
    reader = make(http, render=lambda token: seen.append(token) or "UE5H")
    assert wait(reader, reader.start(replace(shown, ask_id="two"))).status == "answered"
    assert seen == [page.text]
    (image,) = [b for b in http.sent[-1]["messages"][0]["content"] if b["type"] == "image"]
    assert image["source"] == {"type": "base64", "media_type": "image/png", "data": "UE5H"}
    blind = make(http)
    sent = len(http.sent)
    got = wait(blind, blind.start(replace(shown, ask_id="three")))
    assert (got.status, got.spent_usd, len(http.sent)) == ("not_shown", 0.0, sent)
    assert got.answers == [{"label": page.label}] and got.status == asking.NOT_SHOWN


def test_what_draws_a_page_not_being_installed_is_a_fault_and_no_page(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    shown = ask(material=[Material("picture", "scan.pdf | page 2", "/somewhere/scan.pdf#page=2")])
    http = Http()
    with pytest.raises(ImportError):
        make(http, render=asks.drawn).start(shown)
    assert http.sent == []


def test_a_page_is_drawn_from_its_token(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    pytest.importorskip("jobs.stages.vision")
    path = tmp_path / "a#page=9 scan.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(path))
    assert asks.drawn(f"{path}#page=1") and asks.drawn(f"{path}#page=2") is None


def test_the_intake_form_is_one_object(make: Make) -> None:
    given = ask(material=[Material("text", "this email | subject", "Hello")], form=intake.FORM)
    good = {"asks": "work", "act": "", "joins": 0, "relation": "different"}
    answers = iter([reply(good), reply({**good, "asks": "maybe"})])
    http = Http(lambda: next(answers))
    reader = make(http)
    got = wait(reader, reader.start(given))
    assert (got.status, got.answers) == ("answered", [good]) and "system" not in http.sent[0]
    assert wait(reader, reader.start(replace(given, ask_id="two"))).status == "malformed"


def test_a_form_it_does_not_know_is_its_callers_to_judge(make: Make) -> None:
    reader = make(Http(reply({"anything": 1})))
    assert wait(reader, reader.start(ask(form="route/1"))).answers == [{"anything": 1}]


def test_the_controls_own_asking_reads_through_it_across_ticks(make: Make, tmp_path: Path) -> None:
    class Clock:
        def now(self) -> float:
            return time.time()

        def advance(self, seconds: float) -> None:
            time.sleep(seconds)

    http, state = Http(reply([BROKEN])), State(tmp_path)
    until = time.monotonic() + 10
    while time.monotonic() < until:  # each tick a new reader, as a new process has
        try:
            got = asking.Asking(make(http), Clock(), state, "checker", lambda _ask: 0.1).read([ask()])
            break
        except asking.NotYet as wait_:
            assert not wait_.failed
            time.sleep(0.01)
    assert got == {"one": [BROKEN]} and len(http.sent) == 1 and state.spent("checker") > 0


def test_what_it_cannot_read_and_a_handle_never_given_are_refused(make: Make, tmp_path: Path) -> None:
    reader = make(Http())
    with pytest.raises(ValueError):
        reader.start(ask(material=tmp_path))
    with pytest.raises(ValueError):
        reader.start(ask(material=[Material("unshown", "a.pdf | page 1", "")]))
    with pytest.raises(KeyError):
        reader.start(ask(model_key="nobody"))
    for handle in ("", str(tmp_path), str(tmp_path / "1.run")):
        with pytest.raises(ValueError):
            reader.result(handle)


# -- through the root wrapper, a program standing in for it --


def _wrapper(code: str) -> asks.Send:
    return asks.walled([sys.executable, "-c", code])


def test_the_wrapper_is_handed_the_request_and_no_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(model_call.KEY_ENV, "not-a-key")
    code = (
        "import json, os, sys; got = json.load(sys.stdin); "
        f"print(json.dumps([sys.argv[1:], got, {model_call.KEY_ENV!r} in os.environ]))"
    )
    assert _wrapper(code)({"model": "m"}, 30) == [["--api", "messages", "--timeout", "30"], {"model": "m"}, False]


@pytest.mark.parametrize(
    ("code", "billed"),
    [
        ("raise SystemExit(6)", False),
        ("raise SystemExit(2)", False),
        ("raise SystemExit(7)", True),
        ("print('no')", True),
        ("import time; time.sleep(30)", True),
    ],
)
def test_a_wrapper_that_gives_no_answer(code: str, billed: bool) -> None:
    with pytest.raises(asks.NoAnswer) as none:
        _wrapper(code)({}, 2)
    assert none.value.billed is billed


def test_no_wrapper_on_this_machine() -> None:
    with pytest.raises(asks.NoAnswer) as none:
        asks.walled(["/no/such/program"])({}, 2)
    assert none.value.billed is False


def test_the_wrapper_is_given_a_time_it_takes() -> None:
    said = "import json, sys; print(json.dumps(sys.argv[-1]))"
    assert [_wrapper(said)({}, s) for s in (45.9, 9000)] == ["45", "1800"]
    path = Path(asks.__file__).resolve().parents[2] / "ops-machine" / "bin" / "workrunner-agent"
    loader = importlib.machinery.SourceFileLoader("wrapper_of_asks", str(path))
    spec = importlib.util.spec_from_loader("wrapper_of_asks", loader)
    assert spec is not None
    wrapper = importlib.util.module_from_spec(spec)
    loader.exec_module(wrapper)
    call, most = ["messages", "--timeout"], asks.WRAPPER_MOST_S
    assert wrapper._wall([*call, str(most)]) == (["messages"], most)
    assert wrapper._wall([*call, str(most + 1)]) is None


# -- a rehearsal --


def test_in_a_rehearsal_no_way_to_ask_pays_for_a_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from control.reasoners import REHEARSAL_ENV, InRehearsal
    from workrunner_adapters import rehearse_seat

    assert REHEARSAL_ENV == rehearse_seat.ENV
    monkeypatch.setenv(REHEARSAL_ENV, str(tmp_path))
    ran = tmp_path / "ran"
    with pytest.raises(InRehearsal):
        _wrapper(f"open({str(ran)!r}, 'w')")({}, 30)

    def post(*_a: Any, **_k: Any) -> Any:
        ran.touch()

    with pytest.raises(InRehearsal):
        asks.keyed("test-key", post)({}, 30)
    assert not ran.exists()
