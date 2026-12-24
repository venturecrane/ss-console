"""The whole control in one process, for the Proof Bench: ``handle(ports, store)`` is one pass over whatever has
arrived. The Coordinator is the real one. Its two callers, the Operator and the workspace's Lead, are played here by
the Reasoner: live, each is a program of its own that makes the same calls.

ITS TWO ASKS, both of form ``worker/1``, one item per email the record holds, and one for SMD's correction:

- step ``lead``: ``{"reply": text, "matter_id"?, "verdicts"?: {graph_id: ...}, "already_answered"?, "asks_firm"?,
  "refutes"?, "files"?: [{"name", "folder"} or {"name", "revises", "base_sha256"}, each with "staged"?: the file's
  name in ``staged/`` where it is another]}``, as a result's manifest has them (coordinator/result.py). A file is
  read from ``staged/`` beside the store. With no ``verdicts`` every email is answered.
- step ``operator``: ``{"reply": text}``, or ``{"to_workspace": code}``.

An ask's id is a hash of the emails' own words, so an email that arrives during the work makes another ask, and an
answer given before it came is never taken for one that read it.

SMD'S CORRECTIONS are ``staged/corrections.json``: ``[{"id", "corrects": n, "text"}]``, each made as soon as the nth
request the control opened is closed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from control.coordinator import limits, read
from control.coordinator.coordinator import Coordinator
from control.coordinator.doors import sha_of
from control.coordinator.facts import Reading, Work
from control.intake.facts import Firm
from control.ports import Ask, Item, Limit, Message, Ports

FORM = "worker/1"
_LIMITS = {"lead": limits.LIMITS["WORK_S"].seconds, "operator": limits.LIMITS["OPERATOR_ANSWER_S"].seconds}
_CORRECTIONS = "corrections.json"
#: Refusals of a result that say only that there is mail to be read first: the same worker carries on.
_MAIL_FIRST = ("new_mail", "mail_being_sorted")
_QUOTED = ("-----original message-----", "________________________________", "from:", ">")


def _split(text: str) -> tuple[str | None, str]:
    """The sender's own words, and what stands under the first line that begins a quoted message."""
    lines = text.splitlines(keepends=True)
    for n, line in enumerate(lines):
        said = line.strip().casefold()
        if said.startswith(_QUOTED) or (said.startswith("on ") and said.endswith("wrote:")):
            return "".join(lines[:n]), "".join(lines[n:])
    return text, ""


def _automatic(_email: Message, headers: Mapping[str, str] | None) -> bool:
    """RFC 3834: marked as sent by a program."""
    return (headers or {}).get("auto-submitted", "no").split(";")[0].strip().casefold() != "no"


class _NothingStops:
    """No case has a hard stop, a cap or an allowance; the seat's own are handed in where the control is live."""

    def listing(self, message_id: str, sender: str) -> str:
        return ""

    def offering(self, work: Work) -> str:
        return ""


def reading(ports: Ports) -> Reading:
    """A case names no firm, so everyone who wrote in it is the firm's, and each message is who it says it is."""
    roster = tuple(sorted({m.sender for m in ports.mail.incoming() if not m.ours}))
    return Reading(
        firm=Firm(roster=roster, admins=(), smd_domains=(), acts=(), kept=(), read_usd=0.05, model_key="first"),
        checks=_NothingStops(),
        is_automatic=_automatic,
        authenticated=lambda _email, _headers: True,
        split=_split,
        is_forward=lambda email: email.subject.strip().casefold().startswith(("fw:", "fwd:")),
        answers_operator=lambda _email: False,
    )


class _Workers:
    """The asks that are running, kept beside the store from one pass to the next."""

    def __init__(self, ports: Ports, control: Coordinator, store: Path) -> None:
        self._ports, self._control, self._home = ports, control, store.parent
        self._file = store.with_name("workers.json")
        self._kept: dict[str, Any] = json.loads(self._file.read_text()) if self._file.is_file() else {}

    def save(self) -> None:
        self._file.write_text(json.dumps(self._kept))

    def unanswered(self, email: Message, here: list[Message]) -> bool:
        """Whether an email that was here before the control was is still owed an answer: nothing of ours follows it."""
        past = self._kept.get("past")
        if past is None:
            past = [m.message_id for n, m in enumerate(here) if _answered_since(m, here[n + 1 :])]
            self._kept["past"] = past
        return email.message_id not in past

    def _ask(self, step: str, key: str, emails: list[str], correction: str = "") -> dict[str, Any] | None:
        """The worker's answer over these emails, or None: still at it, or it never answered."""
        run = self._kept.setdefault("runs", {}).get(key)
        if run is None or (run["emails"], run["correction"]) != (emails, correction):
            by_id = {m.message_id: m for m in self._ports.mail.incoming()}
            items = [Item(step, i, f"{by_id[i].subject}\n{by_id[i].text}") for i in emails]
            items += [Item(step, "correction", correction)] if correction else []
            said = "\0".join([step, FORM, *(f"{x.item}\0{x.text}" for x in items)])
            ask_id = hashlib.sha256(said.encode()).hexdigest()
            limit = Limit(usd=0.0, wall_s=_LIMITS[step], rounds=1)
            handle = self._ports.reasoner.start(Ask(step, ask_id, items, [], FORM, limit, "first"))
            run = self._kept["runs"][key] = {
                "emails": emails,
                "correction": correction,
                "handle": handle,
                "over": False,
            }
        got = None if run["over"] else self._ports.reasoner.result(run["handle"])
        if got is None:
            return None
        run["over"] = True
        return got.answers[0] if got.answers else None

    def _gone(self, key: str) -> bool:
        return bool(self._kept.get("runs", {}).get(key, {}).get("over"))

    def operator(self, store: Path) -> None:
        for r in read.requests(store):
            if r.state != limits.WITH_OPERATOR:
                continue
            first = read.emails(store, r.id)[0].graph_id
            got = self._ask("operator", f"operator:{r.id}", [first])
            if got and got.get("to_workspace"):
                self._control.to_workspace(r.id, got["to_workspace"])
            elif got:
                self._control.operator_reply(r.id, first, got["reply"])

    def lead(self) -> None:
        for offer in self._control.offers()["offers"]:
            taken = self._control.take(offer["request_id"], offer["pass_n"], f"lead-{offer['pass_n']}")
            if taken["ok"]:
                self._kept.setdefault("held", {})[offer["request_id"]] = taken
        for request_id, taken in list(self._kept.get("held", {}).items()):
            key = f"lead:{request_id}:{taken['pass_n']}"
            now_there = None if self._gone(key) else self._control.sync(request_id, taken["token"])
            if now_there is None:  # its worker ended without an answer, and is silent from then on
                continue
            if not now_there["ok"] or now_there["state"] != limits.WITH_WORKSPACE:
                del self._kept["held"][request_id]
                continue
            got = self._ask("lead", key, [e["graph_id"] for e in now_there["emails"]], now_there["correction"])
            if got and not self._bring_back(request_id, taken["token"], now_there, got):
                self._kept["runs"][key]["over"] = False

    def _bring_back(self, request_id: str, token: str, held: dict[str, Any], got: dict[str, Any]) -> bool:
        """Whether the work was taken; False when there is mail to be read first."""
        items = []
        for wanted in got.get("files") or []:
            path = self._home / "staged" / wanted.get("staged", wanted["name"])
            sha = sha_of(path)
            with path.open("rb") as source:
                self._control.blob(request_id, token, sha, source)
            items.append({**wanted, "sha256": sha, "bytes": path.stat().st_size})
        done = self._control.result(
            request_id,
            token,
            {
                "mail_seq_seen": held["mail_seq"],
                "verdicts": got.get("verdicts") or {e["graph_id"]: "answered" for e in held["emails"]},
                "reply_text": got.get("reply", ""),
                "matter_id": got.get("matter_id", ""),
                "already_answered": got.get("already_answered", ""),
                "asks_firm": got.get("asks_firm", False),
                "refutes": got.get("refutes", ""),
                "items": items,
            },
        )
        if not done["ok"] and done["error"] not in _MAIL_FIRST:
            raise RuntimeError(f"result_refused:{done['error']}")  # a saved answer the control will not take
        return done["ok"]

    def correct(self, store: Path) -> None:
        said = self._home / "staged" / _CORRECTIONS
        if not said.is_file():
            return
        opened = read.requests(store)
        for c in json.loads(said.read_text(encoding="utf-8")):
            r = opened[c["corrects"] - 1] if c["corrects"] <= len(opened) else None
            if r and r.state == limits.CLOSED:
                done = self._control.correct(r.id, c["text"], c["id"])
                if not done["ok"]:
                    raise RuntimeError(f"correction_refused:{done['error']}")


def _answered_since(email: Message, later: list[Message]) -> bool:
    return any(m.ours and m.conversation_id == email.conversation_id for m in later)


def handle(ports: Ports, record_store_path: Path) -> None:
    store = Path(record_store_path)
    control = Coordinator(store, store.with_name("spool"), ports, reading(ports))
    try:
        workers = _Workers(ports, control, store)
        here = ports.mail.incoming()
        for email in here:
            if not email.ours and workers.unanswered(email, here):
                control.listed(email)
        control.advance()
        workers.operator(store)
        workers.lead()
        control.advance()
        workers.correct(store)
        workers.save()
    finally:
        control.close()


__all__ = ["handle", "reading"]
