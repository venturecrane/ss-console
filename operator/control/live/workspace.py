"""A firm's ops workspace, as the control is given it: ``workspaces.json``'s ``control`` object for this workspace.

With no such object there is no control here and :func:`setup` answers None. With one, every key below must be there
and be what it should: the first that is not is a :class:`NotAuthored` naming it, and nothing is taken. No value is
filled in here.

What only the seat holds (the mail of a request, the matter's files, the User Profile) is asked of it by one call,
``look``, through the same command every other call of the control uses: ``{"what": <name>, ...}`` answered with
``{"ok": true, "value": ...}``. A seat that does not know the call answers with a code, and the request waits.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, cast

from control import flow, pricing
from control import pack as packs
from control import supervisor_inputs as si
from control.corrections import Added, Entry, Line, decide
from control.ports import Attachment, FileRow, Folder, Limit, Message, PortFailed, Ports, ReadBack, Reasoner
from control.reasoners import asks
from control.reasoners import live as live_reader
from control.supervisor_memory import ProposedLine
from control.workspace import acts, wiring
from control.workspace import seat as seats
from control.workspace.older import Older
from control.workspace.runs import LiveChecks, LiveLeads
from control.workspace.tools import Desk
from workrunner_adapters import still_ours

OPERATOR = Path(__file__).resolve().parents[2]
WORKSPACES = OPERATOR / "ops-machine" / "workspaces.json"
CONTROL = "control"
LOOK = "look"
#: What the image holds, at the places its Dockerfile puts it.
CLAUDE, LEAD_SETTINGS = "/opt/ops/bin/claude", Path("/opt/ops/finisher/lead-settings.json")
#: Never in the Lead's own hands (bin/ops-monitor starts its lead without them too).
NOT_THE_LEADS = ("FLY_API_TOKEN", "OPS_HAND_WORK")

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]


class NotAuthored(ValueError):
    """``code`` names the key; never its value."""

    def __init__(self, key: str) -> None:
        super().__init__(f"{CONTROL}.{key}")
        self.code = f"not_authored:{key}"


# -- what is authored ------------------------------------------------------------------------------------------


def _need(at: Mapping[str, Any], key: str, kind: type | tuple[type, ...], where: str = "") -> Any:
    value = at.get(key)
    name = f"{where}{key}"
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool) or value in ("", [], {}):
        raise NotAuthored(name)
    return value


def _above(at: Mapping[str, Any], key: str, where: str = "") -> float:
    value = float(_need(at, key, (int, float), where))
    if value <= 0:
        raise NotAuthored(f"{where}{key}")
    return value


def _whole(at: Mapping[str, Any], key: str, where: str = "") -> int:
    value = _need(at, key, int, where)
    if value <= 0:
        raise NotAuthored(f"{where}{key}")
    return value


def _texts(at: Mapping[str, Any], key: str, where: str = "") -> tuple[str, ...]:
    value = at.get(key)
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise NotAuthored(f"{where}{key}")
    return tuple(value)


#: Every key of the object, and of the objects in it.
KEYS: dict[str, tuple[str, ...]] = {
    "": ("pack", "lead", "prepare_usd", "checker", "supervisor", "limits", "reads_at_once", "people"),
    "lead": ("model", "usd"),
    "checker": ("model_key", "read_usd", "wall_s"),
    "supervisor": ("model_key", "usd", "wall_s", "rounds"),
    "limits": ("checklist_usd", "supervisor_usd", "second_model"),
    "people": ("roster", "administrators", "ours"),
}
#: Those that let the firm's money be spent.
SPEND = ("lead.usd", "prepare_usd", "checker.read_usd", "supervisor.usd", "limits.checklist_usd", "limits.supervisor_usd")  # fmt: skip


@dataclass(frozen=True)
class Authored:
    """One workspace's ``control`` object, read whole or not at all."""

    slug: str
    seat_app: str
    pack: str
    lead_model: str
    lead_usd: float
    prepare_usd: float
    checker: Mapping[str, Any]
    supervisor: Limit
    supervisor_model: str
    limits: flow.Limits
    reads_at_once: int
    people: decide.People


def _known_keys(at: Mapping[str, Any]) -> None:
    for where, keys in KEYS.items():
        held = at if not where else _need(at, where, dict)
        for key in held:
            if key not in keys:
                raise NotAuthored(f"{where}.{key}:unknown" if where else f"{key}:unknown")


def _people(at: Mapping[str, Any]) -> decide.People:
    roster = []
    for n, one in enumerate(_need(at, "roster", list, "people.")):
        where = f"people.roster.{n}."
        if not isinstance(one, dict) or set(one) != {"id", "emails", "attorney"}:
            raise NotAuthored(where.rstrip("."))
        emails = _texts(one, "emails", where)
        roster.append(decide.Person(_need(one, "id", str, where), emails, _flag(one, "attorney", where)))
    return decide.People(tuple(roster), _texts(at, "administrators", "people."), _texts(at, "ours", "people."))


def _flag(at: Mapping[str, Any], key: str, where: str) -> bool:
    if not isinstance(at.get(key), bool):
        raise NotAuthored(f"{where}{key}")
    return at[key]


def authored(workspace: Mapping[str, Any], slug: str) -> Authored | None:
    """None when the workspace has no ``control`` object."""
    if CONTROL not in workspace:
        return None
    at = _need(workspace, CONTROL, dict)
    _known_keys(at)
    name = _need(at, "pack", str)
    models = dict(packs.load(name).models())
    prices = pricing.table()

    def model_key(within: Mapping[str, Any], key: str, where: str) -> str:
        got = _need(within, key, str, where)
        if models.get(got) not in prices:
            raise NotAuthored(f"{where}{key}")
        return got

    lead, checker, supervisor, most = at["lead"], at["checker"], at["supervisor"], at["limits"]
    return Authored(
        slug=slug,
        seat_app=_need(workspace, "seat_app", str),
        pack=name,
        lead_model=_need(lead, "model", str, "lead."),
        lead_usd=_above(lead, "usd", "lead."),
        prepare_usd=_above(at, "prepare_usd"),
        checker={
            "model_key": model_key(checker, "model_key", "checker."),
            "read_usd": _above(checker, "read_usd", "checker."),
            "wall_s": _above(checker, "wall_s", "checker."),
        },
        supervisor=Limit(
            _above(supervisor, "usd", "supervisor."),
            _above(supervisor, "wall_s", "supervisor."),
            _whole(supervisor, "rounds", "supervisor."),
        ),
        supervisor_model=model_key(supervisor, "model_key", "supervisor."),
        limits=flow.Limits(
            _above(most, "checklist_usd", "limits."),
            _above(most, "supervisor_usd", "limits."),
            model_key(most, "second_model", "limits."),
        ),
        reads_at_once=_whole(at, "reads_at_once"),
        people=_people(at["people"]),
    )


def of_this_workspace(path: Path = WORKSPACES) -> Authored | None:
    slug = still_ours.slug()
    here = json.loads(path.read_text(encoding="utf-8"))["workspaces"].get(slug) if slug else None
    return authored(here, slug) if here else None


# -- what the seat is asked ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Look:
    call: seats.Call

    def __call__(self, what: str, **more: Any) -> Any:
        got = self.call(LOOK, {"what": what, **more})
        if got.get("ok") is not True or "value" not in got:
            raise PortFailed(str(got.get("error") or "not_answered"))
        return got["value"]


class Mail:
    """The Operator's mailbox. Sending is the seat's own."""

    def __init__(self, look: Look, reads: SeatCall) -> None:
        self._look, self._reads = look, reads

    def incoming(self, conversation_id: str | None = None) -> list[Message]:
        return [_message(m) for m in self._look("incoming", conversation_id=conversation_id)]

    def headers(self, message_id: str) -> dict[str, str]:
        return dict(self._look("headers", message_id=message_id))

    def attachment(self, message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        said = {"graph_message_id": message_id, "attachment_id": attachment_id, "dest": dest}
        return self._reads("answer_file", said)

    def _elsewhere(self, *_a: Any, **_k: Any) -> Any:
        raise PortFailed("not_on_the_workspace")

    send = sent_lookup = start_operator_turn = _elsewhere


def _message(m: Mapping[str, Any]) -> Message:
    more = {"recipients": tuple(m["recipients"]), "attachments": tuple(Attachment(**a) for a in m["attachments"])}
    return Message(**{**m, **more})


class Practice:
    """The firm's matters, Library and rules, to read. Filing is the seat's own."""

    def __init__(self, look: Look, reads: SeatCall) -> None:
        self._look, self._reads = look, reads
        self._matter: dict[str, str] = {}  # file id -> the matter it was listed on

    def folders(self, matter: str) -> list[Folder]:
        return [Folder(**f) for f in self._look("folders", matter=matter)]

    def files(self, matter: str) -> list[FileRow]:
        listed = [FileRow(**f) for f in self._look("files", matter=matter)]
        self._matter.update((f.file_id, matter) for f in listed)
        return listed

    def read_back(self, file_id: str) -> ReadBack:
        """The seat looks on the matters of its open requests; this names the file's own, for one of no open request."""
        on = self._matter.get(file_id)
        return ReadBack(**self._look("read_back", file_id=file_id, **({"matter": on} if on else {})))

    def cases(self, words: str) -> dict[str, Any]:
        return self._reads("cases", {"words": words})

    def pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> dict[str, Any]:
        said = {"matter_id": matter_id, "files": files, "dest": dest}
        return self._reads("pull_files", said | ({"partial": True} if partial else {}))

    def page_readings(self, sha256: str, pages: list[int]) -> dict[str, Any]:
        return self._reads("page_readings", {"sha256": sha256, "pages": pages})

    def client_names(self, matter_id: str) -> dict[str, Any]:
        return self._reads("client_names", {"matter_id": matter_id})

    def lead_attorney(
        self, matter_id: str, request: str, sender: str = "", signer: str = "", thread: str = ""
    ) -> dict[str, Any]:
        said = {"matter_id": matter_id, "request": request, "sender": sender, "signer": signer, "thread": thread}
        return self._reads("lead_attorney", said)

    def library(
        self, kind: str, base_dir: str, examples_dir: str, whose: dict[str, Any] | None = None,
        forms_dir: str | None = None, others_dir: str | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        said = {"kind": kind, "base_dir": base_dir, "examples_dir": examples_dir, "whose": whose}
        more = {"forms_dir": forms_dir, "others_dir": others_dir}
        return self._reads("library", said | {k: v for k, v in more.items() if v})

    def rules(
        self, kind: str, dest: str, requester: str | None = None, whose: dict[str, Any] | None = None,
        every: bool = False, unread: bool = False,
    ) -> dict[str, Any]:  # fmt: skip
        more = {"requester": requester, "whose": whose, "every": every, "unread": unread}
        return self._reads("rules", {"kind": kind, "dest": dest, **{k: v for k, v in more.items() if v}})

    def voice(self, kind: str, whose: dict[str, Any], dest: str) -> dict[str, Any]:
        return self._reads("voice", {"kind": kind, "whose": whose, "dest": dest})

    def _elsewhere(self, *_a: Any, **_k: Any) -> Any:
        raise PortFailed("not_on_the_workspace")

    make_folder = add_file = add_version = move_file = fetch = _elsewhere


class Profile:
    """The User Profile, which is the seat's."""

    def __init__(self, look: Look) -> None:
        self._look = look

    def add(self, entry: Entry) -> Added:
        return Added(**self._look("profile_add", entry=_plain(entry)))

    def withdraw(self, entry_id: str, by: str, quote: str) -> Added:
        return Added(**self._look("profile_withdraw", entry_id=entry_id, by=by, quote=quote))

    def served(self, person: str, kind: str | None, matter: str | None = None) -> Sequence[Line]:
        got = self._look("profile_served", person=person, kind=kind, matter=matter)
        return [Line(**{**ln, "stated_on": datetime.fromisoformat(ln["stated_on"])}) for ln in got]

    def propose(self, line: ProposedLine) -> None:
        self._look("profile_propose", line=asdict(line))


def _plain(entry: Entry) -> dict[str, Any]:
    def text(value: Any) -> str:
        return value.isoformat()

    return json.loads(json.dumps(asdict(entry), default=text))


class Clock:
    def now(self) -> float:
        return time.time()

    def advance(self, seconds: float) -> None:
        time.sleep(seconds)


class _Never:
    """Every request has its own reader."""

    def start(self, ask: Any) -> str:
        raise PortFailed("no_request")

    def result(self, handle: str) -> Any:
        raise PortFailed("no_request")


# -- the workspace ---------------------------------------------------------------------------------------------


def root() -> Path:
    return Path.home() / "workrunner" / CONTROL


def _quiet(_line: str) -> None:
    """The seat's transport says each call and its code; the tick says what became of the request."""


def reads(app: str) -> SeatCall:
    from workrunner_adapters.row_tools import seat_token
    from workrunner_adapters.seat_calls import RealSeat

    seat_token(Path.home() / ".ops-secrets")
    return RealSeat(app, OPERATOR.parent, _quiet)


def kinds(keeper: Path) -> tuple[str, ...]:
    """Every kind the firm's Library may be asked for now: one that was kept since the last tick is among them."""
    from workrunner_adapters.library_find import existing

    return tuple(dict.fromkeys(existing(keeper).values()))


def leads_env(env: Mapping[str, str], slug: str) -> dict[str, str]:
    kept = {k: v for k, v in env.items() if k not in NOT_THE_LEADS}
    return {**kept, "OPS_LEAD": "1", "OPS_WORKSPACE_SLUG": slug}


def forward(m: Message) -> bool:
    return m.subject.strip().casefold().startswith(("fw:", "fwd:"))


def setup() -> wiring.Setup | None:
    a = of_this_workspace()
    return None if a is None else made(a, seats.real(a.seat_app, OPERATOR.parent, _quiet), reads(a.seat_app))


def made(a: Authored, call: seats.Call, seat_reads: SeatCall) -> wiring.Setup:
    at, look, seat = root(), Look(call), seats.Seat(call)
    return wiring.Setup(
        root=at,
        machine=a.slug,
        seat=seat,
        ports=Ports(Practice(look, seat_reads), Mail(look, seat_reads), cast(Reasoner, _Never()), Clock()),
        reasoner=wiring.readers(asks.walled(), live_reader.detached, a.reads_at_once),
        leads=LiveLeads(CLAUDE, a.lead_model, LEAD_SETTINGS, OPERATOR.parent, leads_env(os.environ, a.slug)),
        checks=LiveChecks(dict(os.environ)),
        profile=Profile(look),
        people=a.people,
        kinds=kinds(at.parent / "library-keeper"),
        pack=a.pack,
        lead_usd=a.lead_usd,
        limits=a.limits,
        checker=a.checker,
        supervisor=a.supervisor,
        supervisor_model=a.supervisor_model,
        memory=at / "memory",
        eyes=si.live_eyes,
        is_forward=forward,
        act=partial(acts.do, seat),
        older=Older(Path.home() / "finisher" / "claims", seat_reads),
    )


def desk() -> Desk | None:
    """What the Lead's commands work with (control/workspace/tools.py)."""
    a = of_this_workspace()
    return None if a is None else Desk(root(), reads(a.seat_app), a.prepare_usd)


__all__ = [
    "KEYS",
    "SPEND",
    "Authored",
    "NotAuthored",
    "authored",
    "desk",
    "kinds",
    "made",
    "of_this_workspace",
    "setup",
]
