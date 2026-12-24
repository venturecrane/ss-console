"""The live Reasoner for an ask that carries its material with it: one model call with no tools, made on a small pool.

``start`` queues the call and comes back; ``result`` says None until it is over. An answer in form is kept by
``ask_id`` and model key, so the same ask is not paid for twice; one that came back out of form is not, so asking
again asks the model again. What is kept is the model's own words, a client's among them: ``home`` is a folder of the
request's own.

    <ask>/<n>.run    the ask's id, when its wall is and its usual price; locked by the process that is asking
    <ask>/<n>.said   how it ended, what it cost and the words it answered with, written whole; absent until then

The lock goes with its process, so a call whose process died reads "unreached" and never runs for good. A process that
ends in the ordinary way first finishes what it began, and a later one reads the answer.

One ask is one request, never retried here. It is refused when its usual price is over its limit, and is given no
more room to answer than the rest of the money buys.

:func:`walled` asks on a workspace's own key, which stays behind the root wrapper; :func:`keyed` with a key handed in.
"""

from __future__ import annotations

import fcntl
import hashlib
import importlib
import json
import os
import re
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from control import pricing
from control.asking import AT_ONCE, HOW, NOT_SHOWN, Valid, in_form
from control.intake import read as intake
from control.ports import Answered, Ask
from control.reasoners import refuse_in_rehearsal
from control.reasoners.live import AGENT
from workspace_broker import model_call

#: Room to think and answer in, in tokens, where the money allows it; and more for every item.
ROOM, ROOM_EACH = 16_000, 300
EFFORT = "high"
#: Ends the handle of an answer that was already here: it costs nothing more.
KEPT = "#kept"
#: How the wrapper ends when the API may have answered all the same: an answer it would not print, and a network
#: that failed on the way. Any other failure of its own is before the model or an error the API did not charge for.
_MAY_HAVE_ANSWERED = (4, 7)
_PAGE = "#page="
#: The longest the wrapper lets one call take (ops-machine/bin/workrunner-agent ``API_TIMEOUT_S``; a test holds them
#: the same).
WRAPPER_MOST_S = 1800

#: The forms this reader can judge. An answer in any other needs only to be JSON objects; its caller judges it.
FORMS: Mapping[str, Valid] = {
    "items/1": in_form,
    intake.FORM: lambda _ask, got: intake.taken(got) is not None,
}


class NoAnswer(Exception):
    """The model gave none. ``billed``: the request may have been paid for all the same."""

    def __init__(self, billed: bool) -> None:
        super().__init__("no_answer")
        self.billed = billed


class NotShown(Exception):
    """Pages that cannot be drawn, by their materials' labels: nobody is asked about what they cannot see."""

    def __init__(self, labels: list[str]) -> None:
        super().__init__(NOT_SHOWN)
        self.labels = labels


#: One Messages request, and the seconds it may take, to the API's answer; :class:`NoAnswer` when there is none.
Send = Callable[[dict[str, Any], float], dict[str, Any]]
#: ``<path>#page=<n>`` to the page's picture, a PNG in base64; None when that page cannot be drawn, now or later.
Render = Callable[[str], str | None]


# -- the two ways to ask ---------------------------------------------------------------------------------------


def walled(agent: Sequence[str] = AGENT) -> Send:
    from workrunner_adapters.accounts import KEEP

    def send(params: dict[str, Any], seconds: float) -> dict[str, Any]:
        refuse_in_rehearsal()
        env = {k: v for k, v in os.environ.items() if k in KEEP}
        wall = max(1, min(int(seconds), WRAPPER_MOST_S))
        try:
            ran = subprocess.Popen(  # noqa: S603 - the root wrapper's fixed argv, no shell
                [*agent, "--api", "messages", "--timeout", str(wall)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
            )  # fmt: skip
        except OSError:
            raise NoAnswer(billed=False) from None
        try:
            out, _ = ran.communicate(json.dumps(params).encode(), timeout=seconds)
        except subprocess.TimeoutExpired:
            with suppress(PermissionError):  # it runs as root, and ends itself at its wall
                ran.kill()
            raise NoAnswer(billed=True) from None
        if ran.returncode:
            raise NoAnswer(billed=ran.returncode in _MAY_HAVE_ANSWERED)
        try:
            return json.loads(out)
        except ValueError:
            raise NoAnswer(billed=True) from None

    return send


def keyed(key: str, post: model_call.Post | None = None) -> Send:
    def send(params: dict[str, Any], seconds: float) -> dict[str, Any]:
        refuse_in_rehearsal()
        try:
            return model_call.call(params, key=key, deadline=time.monotonic() + seconds, post=post)
        except model_call.ModelCallError as err:
            raise NoAnswer(billed="HTTP" not in str(err)) from None

    return send


def renderer() -> Any:
    """What draws pages (verify_pictures ``Renderer``). Raises ImportError where what it draws with is not installed:
    it would itself say that no page can be drawn, and a broken install is a fault, never a page nobody can see."""
    for name in ("pymupdf", "jobs.stages.page_images", "jobs.stages.vision"):
        importlib.import_module(name)
    from workrunner_adapters.verify_pictures import Renderer

    return Renderer()


def drawn(token: str) -> str | None:
    """The live :data:`Render`."""
    path, _, page = token.rpartition(_PAGE)
    docs = renderer()
    try:
        return docs.render(Path(path), int(page))
    finally:
        docs.close()


# -- the ask as a request, and its answer ----------------------------------------------------------------------


def _block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def request(ask: Ask, model: str, room: int, render: Render, effort: str = EFFORT) -> dict[str, Any]:
    """The Messages request; :class:`NotShown` when a page of it cannot be drawn."""
    system: list[dict[str, Any]] = []
    content: list[dict[str, Any]] = []
    unseen: list[str] = []
    for m in ask.material if isinstance(ask.material, list) else []:
        if m.kind == "picture":
            png = render(m.text)
            if png is None:
                unseen.append(m.label)
                continue
            content.append(_block(f"MATERIAL {m.label} (a picture):"))
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": png}})
            if m.layer:
                content.append(_block(f"THE FILE'S OWN TEXT LAYER OF {m.label}:\n<<<\n{m.layer}\n>>>"))
        elif m.label == HOW:
            system.append(_block(m.text))
        else:
            content.append(_block(f"MATERIAL {m.label}:\n<<<\n{m.text}\n>>>"))
    if unseen:
        raise NotShown(unseen)
    content += [_block(f"ITEM\nproperty: {i.property}\nitem: {i.item}\n{i.text}") for i in ask.items]
    said: dict[str, Any] = {"model": model, "max_tokens": room, "messages": [{"role": "user", "content": content}]}
    return said | {"output_config": {"effort": effort}} | ({"system": system} if system else {})


def objects(text: str) -> list[dict[str, Any]]:
    """The answer's objects, a code fence round it allowed; none when it is anything but one object or a list."""
    fenced = re.fullmatch(r"\s*```(?:json)?\s*\n(.*)\n```\s*", text, re.S)
    try:
        got = json.loads(fenced[1] if fenced else text)
    except ValueError:
        return []
    listed = got if isinstance(got, list) else [got]
    return listed if all(isinstance(a, dict) for a in listed) else []


def cost(answer: Mapping[str, Any], price: pricing.Price, usual: float) -> float:
    """Nothing is cached, so every token in is at the plain rate. An answer that does not say costs the usual."""
    used = answer.get("usage")
    try:
        return used["input_tokens"] * price.tokens_in + used["output_tokens"] * price.tokens_out  # type: ignore[index]
    except (KeyError, TypeError):
        return usual


# -- the files -------------------------------------------------------------------------------------------------


@contextmanager
def _alone(path: Path) -> Iterator[None]:
    with path.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def _asking(run: Path) -> bool:
    """Whether a process is at it still."""
    with run.open("rb") as seen:
        try:
            fcntl.flock(seen, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def _json(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _said(run: Path) -> Path:
    return run.with_suffix(".said")


def _end(run: Path, status: str, usd: float, text: str = "") -> None:
    part = run.with_suffix(".part")
    part.write_text(json.dumps({"status": status, "spent_usd": usd, "text": text}), encoding="utf-8")
    part.replace(_said(run))


def _answered(ask_id: str, said: Mapping[str, Any]) -> Answered:
    answers = objects(said["text"]) if said["status"] in ("answered", NOT_SHOWN) else []
    return Answered(ask_id, said["status"], answers, said["spent_usd"])


class Asks:
    """``models`` names the model behind each key, a second reader's among them; ``prices`` are by the same keys."""

    def __init__(
        self,
        home: Path,
        models: Mapping[str, str],
        send: Send,
        *,
        render: Render = drawn,
        prices: Mapping[str, pricing.Price] | None = None,
        effort: str = EFFORT,
        at_once: int = AT_ONCE,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._home, self._models, self._send, self._render = Path(home), models, send, render
        self._prices = pricing.by_key(models, pricing.table()) if prices is None else prices
        self._effort, self._now = effort, now
        self._pool = ThreadPoolExecutor(max_workers=min(at_once, AT_ONCE))

    def start(self, ask: Ask) -> str:
        if isinstance(ask.material, Path):
            raise ValueError("this reader reads no folder")
        if any(m.kind not in ("text", "picture") for m in ask.material):
            raise ValueError("material that is neither text nor a picture")
        if self._render is drawn and any(m.kind == "picture" for m in ask.material):
            renderer().close()  # here and not in the pool, where what is raised is heard by nobody
        usual = pricing.typical(ask, self._prices)
        model = self._models[ask.model_key]
        folder = self._home / hashlib.sha256(f"{ask.ask_id}\0{ask.model_key}".encode()).hexdigest()
        folder.mkdir(parents=True, exist_ok=True)
        with _alone(folder / "lock"):
            runs = sorted(folder.glob("*.run"), key=lambda p: int(p.stem), reverse=True)
            for run in runs:
                if self._good(ask, run):
                    return f"{run}{KEPT}"
                if self._under_way(run):
                    return str(run)
            run = folder / f"{int(runs[0].stem) + 1 if runs else 1}.run"
            held = run.open("w", encoding="utf-8")
            fcntl.flock(held, fcntl.LOCK_EX)
            until = self._now() + ask.limit.wall_s
            json.dump({"ask_id": ask.ask_id, "until": until, "usual": usual}, held)
            held.flush()
        if usual > ask.limit.usd or ask.limit.rounds < 1:
            with held:
                _end(run, "over_limit", 0.0)
            return str(run)

        def work() -> None:
            with held:  # the lock goes when this is over, however it ends
                _end(run, *self._read(ask, model, usual, until))

        self._pool.submit(work)
        return str(run)

    def result(self, handle: str) -> Answered | None:
        run = Path(handle.removesuffix(KEPT))
        of = _json(run) if run.suffix == ".run" else None
        if of is None:
            raise ValueError("no such handle")
        said = _json(_said(run))
        if said is None and self._under_way(run):
            return None
        said = said or _json(_said(run))  # it may have ended between the two looks
        if said is None:
            return Answered(of["ask_id"], "unreached", [], of["usual"])  # whether it was paid for is not known
        return _answered(of["ask_id"], {**said, "spent_usd": 0.0} if handle.endswith(KEPT) else said)

    def _under_way(self, run: Path) -> bool:
        of = _json(run)
        return of is not None and not _said(run).is_file() and self._now() <= of["until"] and _asking(run)

    def _good(self, ask: Ask, run: Path) -> bool:
        said = _json(_said(run))
        return said is not None and said["status"] == "answered" and self._valid(ask, said["text"])

    def _valid(self, ask: Ask, text: str) -> bool:
        answers = objects(text)
        judge = FORMS.get(ask.form, lambda _ask, _got: True)
        return bool(answers) and judge(ask, Answered(ask.ask_id, "answered", answers, 0.0))

    def _read(self, ask: Ask, model: str, usual: float, until: float) -> tuple[str, float, str]:
        """(status, cost, the model's words)."""
        if self._now() >= until:
            return "unreached", 0.0, ""  # it waited its whole time for a turn
        price, items = self._prices[ask.model_key], len(ask.items)
        spare = (ask.limit.usd - usual) / price.tokens_out if price.tokens_out else ROOM
        room = min(ROOM + ROOM_EACH * items, int(spare) + pricing.THINKS + pricing.ANSWER * items)
        try:
            params = request(ask, model, room, self._render, self._effort)
        except NotShown as none:
            return NOT_SHOWN, 0.0, json.dumps([{"label": at} for at in none.labels])
        left = until - self._now()
        if left <= 0:
            return "unreached", 0.0, ""
        try:
            answer = self._send(params, left)
        except NoAnswer as none:
            return "unreached", usual if none.billed else 0.0, ""
        if not isinstance(answer, dict) or not isinstance(answer.get("content"), list):
            return "unreached", usual, ""
        text = model_call.response_text(answer)
        return "answered" if self._valid(ask, text) else "malformed", cost(answer, price, usual), text


__all__ = [
    "FORMS",
    "KEPT",
    "Asks",
    "NoAnswer",
    "NotShown",
    "Render",
    "Send",
    "cost",
    "drawn",
    "keyed",
    "objects",
    "renderer",
    "request",
    "walled",
]
