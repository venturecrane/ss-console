"""What the workspace may look at on the seat: the mail of a conversation, a matter's files, and the User Profile.

One call, ``{"what": <name>, ...arguments}``; the reader is control/live/workspace.py. Mail and files are only read. Every
answer names the protocol, an error too: without it the workspace takes the answer for a seat that was not reached.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from control.coordinator.coordinator import PROTOCOL
from control.corrections import Entry, Scope, Source
from control.ports import PortFailed
from control.supervisor_memory import ProposedLine

if TYPE_CHECKING:
    from control.live.seat import Seat
    from control.workspace.wiring import Profile

NO_PROFILE = "profile_not_set_up"


def _profile(seat: Seat) -> Profile:
    if seat.profile is None:
        raise PortFailed(NO_PROFILE)
    return seat.profile


def _incoming(seat: Seat, conversation_id: str | None = None) -> Any:
    return [asdict(m) for m in seat.mail.incoming(conversation_id)]


def _headers(seat: Seat, message_id: str) -> Any:
    return seat.mail.headers(message_id)


def _folders(seat: Seat, matter: str) -> Any:
    return [asdict(f) for f in seat.practice.folders(matter)]


def _files(seat: Seat, matter: str) -> Any:
    return [asdict(f) for f in seat.practice.files(matter)]


def _read_back(seat: Seat, file_id: str, matter: str = "") -> Any:
    """``matter``: where the file is, for one that no open request is about (``seat_cmd`` looks there first)."""
    return seat.practice.read_back(file_id)._asdict()


def _entry(said: dict[str, Any]) -> Entry:
    source = {**said["source"], "stated_on": datetime.fromisoformat(said["source"]["stated_on"])}
    lists = {key: tuple(said[key]) for key in ("served_in", "answered_in") if key in said}
    return Entry(**{**said, **lists, "scope": Scope(**said["scope"]), "source": Source(**source)})


def _add(seat: Seat, entry: dict[str, Any]) -> Any:
    profile = _profile(seat)
    try:
        made = _entry(entry)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise PortFailed("malformed_call") from None
    return asdict(profile.add(made))


def _withdraw(seat: Seat, entry_id: str, by: str, quote: str) -> Any:
    return asdict(_profile(seat).withdraw(entry_id, by, quote))


def _served(seat: Seat, person: str, kind: str | None, matter: str | None = None) -> Any:
    lines = _profile(seat).served(person, kind, matter)
    return [{**asdict(ln), "stated_on": ln.stated_on.isoformat()} for ln in lines]


def _propose(seat: Seat, line: dict[str, Any]) -> Any:
    profile = _profile(seat)
    try:
        made = ProposedLine(**line)
    except TypeError:
        raise PortFailed("malformed_call") from None
    profile.propose(made)
    return None


LOOKS: dict[str, Callable[..., Any]] = {
    "incoming": _incoming,
    "headers": _headers,
    "folders": _folders,
    "files": _files,
    "read_back": _read_back,
    "profile_add": _add,
    "profile_withdraw": _withdraw,
    "profile_served": _served,
    "profile_propose": _propose,
}


def look(seat: Seat, args: dict[str, Any]) -> dict[str, Any]:
    more = {key: value for key, value in args.items() if key != "what"}
    call = LOOKS.get(str(args.get("what")))
    if call is None:
        return {"ok": False, "error": "unknown_look"}
    try:
        inspect.signature(call).bind(seat, **more)
    except TypeError:
        return {"ok": False, "error": "malformed_call"}
    try:
        return {"ok": True, "value": call(seat, **more)}
    except PortFailed as exc:
        return {"ok": False, "error": exc.code}


def said(answer: dict[str, Any]) -> dict[str, Any]:
    return {**answer, "protocol": PROTOCOL}


__all__ = ["LOOKS", "NO_PROFILE", "look", "said"]
