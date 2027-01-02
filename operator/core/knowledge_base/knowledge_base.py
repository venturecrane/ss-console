"""The Knowledge Base's one answer to "what applies to this piece of work, for this person?".

Any system of the Operator asks it, whatever it makes. Inside the Broker that is :func:`for_task`; everyone else asks the
Broker's verb ``knowledge_for``. Which rules reach a piece of work is decided in :func:`select` and nowhere else.

THE QUESTION: ``work``, the kind of work (``operator_emails`` for an email the Operator writes); ``person``, whom it is
for or written to, by address or by name; ``reader``, whom a document is written to; ``subject``, the one piece of work
it is on (a matter's number at a law firm). In place of ``person``, ``scheduled``: the one a scheduled run of ``work``
writes to, from the seat's own settings. When it writes to more than one, it is nobody's own: the whole client's
Standards alone are given, and ``several`` says how many it is for.

THE ANSWER: ``name`` and ``addresses``, the person as the roster has them; ``standards``, the client's rules and the
person's own (:func:`select`); ``unread``, which of the two rule files could not be read; ``relationships``, how the
person likes to be worked with; ``notes_unread``, why those could not be read. Each item has its ``id``, its ``words``,
``how`` it is known (``stated`` or ``learned``) and whether it ``binds``. What could not be read is said, never empty.

TWO HALVES, JOINED IN :func:`main`. The broker's verb reads the Standards, from the root-written store its manifest
vouches for. The notes are in a database of the agent user's that neither root nor the broker opens. The agent user may
ask the broker and may read its own database, so the whole answer is one command, run as that user from
the broker's folder (``seat_layout.BROKER_ROOT``)::

    .venv/bin/python -m workspace_broker.knowledge_for '{"work": "memo", "person": "..."}'

The workspace asks :func:`select` itself for a seat from before the verb (``document_deliverables/seat/reads.py``), so
this module loads with the standard library alone. A seat is asked by the old module name, whichever release it runs.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from workspace_broker import seat_layout

from core.knowledge_base import rule_store_read
from core.knowledge_base import wording_rules_store as store

if TYPE_CHECKING:
    from workspace_broker.broker_context import BrokerContext

VERB, MARK = "knowledge_for", "@@SEAT@@"
#: Each rule file: its name here, the manifest's section for it, where it lies in the store, and its own word for kinds.
WORDING = ("wording", "wordings", store.WORDING_REL, "doc_kinds")
LAYOUT = ("layout", "layouts", f"classes/{store.RULE_CLASS}/layout.json", "doc_classes")
#: Why an item is here, in the order they are given: everybody's for this work, the person's own, what they or everybody
#: said for other kinds of work, and what was learned from the person's past work of this kind.
GROUPS = ("all", "person", "other_work", "learned")
ASKS = {"work": str, "person": str, "reader": str, "subject": str, "scheduled": bool}
PARTS = (WORDING, LAYOUT)
MOST, NOTES_S = 400, 60
People = Mapping[str, "list[str] | tuple[str, ...]"]


def people_of(text: str | None) -> dict[str, list[str]] | None:
    """The roster's names, each with its addresses in order. {}: none installed. None: one is and cannot be read."""
    try:
        listed = json.loads(text)["attorneys"] if text and text.strip() else []
        out = {" ".join(p["name"].split()): [e.strip().casefold() for e in p.get("emails") or []] for p in listed}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return out if all(out) and (out or not (text or "").strip()) else None


def rules_of(text: str | None) -> list[Any] | None:
    """A rule file's rules; [] when there is no file, None when it cannot be read."""
    try:
        rules = json.loads(text)["rules"] if text is not None else []
    except (ValueError, KeyError, TypeError):
        return None
    return rules if isinstance(rules, list) else None


def who_is(person: str, people: People) -> tuple[str, list[str]]:
    """(the name, the addresses) of a person given by either. One the roster does not have is what was given."""
    key = store.name_key(person)
    for name, addresses in people.items():
        if key and (key == store.name_key(name) or key in addresses):
            return name, list(addresses)
    return " ".join(person.split()), [key] if "@" in key else []


def _clauses(rule: Any, reach: str) -> list[str]:
    """A rule's own words, one clause an item; [] for a record that cannot be followed."""
    if not isinstance(rule, dict) or not isinstance(rule.get(reach), list):
        return []
    parts = [c for k in ("compiled", "prose") if type(rule.get(k)) is list for c in rule[k] if type(c) is dict]
    said = [" ".join(str(c.get("text") or "").split()) for c in (parts if reach == LAYOUT[3] else [])]
    return [s for s in said if s] or [s for s in [" ".join(str(rule.get("text") or "").split())] if s]


def select(files: Mapping[str, list[Any] | None], people: People, question: Mapping[str, Any]) -> dict[str, Any]:
    """The Standards that apply. ``files``: the rules of ``wording`` and of ``layout``, None for one not read.

    A rule of one person, one subject or one reader reaches nothing else, and a value nobody knows matches nobody: that
    rule is left out and the rest stand. With no ``reader`` in the question a rule for one is given with its condition,
    for whoever knows the reader to apply. A rule for other kinds of work is given as such, unless it was only learned:
    learned on one kind of paper, it says nothing of another. A layout rule's owner, reach and date are its wording
    rule's, and one that only says the same words again is given once."""
    work, reader = str(question["work"]).partition(".")[0], question.get("reader") or None
    name, addresses = who_is(str(question.get("person") or ""), people)
    kept: list[tuple[int, str, dict[str, Any]]] = []
    unread: dict[str, bool] = {}
    owner: dict[str, dict[str, Any]] = {}

    def reaches(of: dict[str, Any]) -> bool:
        asked = {**of, "doc_kinds": [work], "wording": ["-"]} | ({} if reader else {"reader": None})
        about = {"person": addresses, "reader": reader, "matter": question.get("subject")}
        return bool(store.applicable([asked], work, name, **about))

    for part, _section, _rel, reach in PARTS[:1] if work == store.OPERATOR_EMAILS else PARTS:
        rules = files.get(part)
        for rule in rules if rules is not None else [{}]:
            if not (said := _clauses(rule, reach)):
                unread[part] = True
                continue
            rid = str(rule.get("rule_id") or "")
            owner |= {rid: rule} if rid and part == WORDING[0] else {}
            of = rule if part == WORDING[0] else owner.get(rid, {})
            if rule is not of and (said == _clauses(of, WORDING[3]) or (not of and WORDING[0] in unread)):
                continue  # the same words in both files; or perhaps another person's: left out, the reading said
            kinds = of.get("doc_kinds") or rule[reach] or list(store.KINDS)  # none said: every document
            emails = work == store.OPERATOR_EMAILS  # no document, and a rule for those alone is for no document
            here = store.covers_kind(kinds, work) or (not emails and store.NAMED_IN_RULE in kinds)
            learned = store.learned(of)
            if not here and (emails or learned or kinds == [store.OPERATOR_EMAILS]) or not reaches(of):
                continue
            own = store.owners(of)
            rank = 3 if learned else int(bool(own)) if here else 2
            item = {"id": rid, "from": "standards", "part": part, "group": GROUPS[rank], "words": said}
            item |= {"how": store.LEARNED if learned else store.STATED, "binds": rank < 2, "own": bool(own)}
            item |= {"stated_on": of.get("stated_on") or "", "kinds": [str(k) for k in kinds]}
            item |= {"reader": of.get("reader") or "", "subject": store.subject_of(of)}
            kept.append((rank, str(of.get("at") or ""), item))
    given = [item for _rank, _at, item in sorted(kept, key=lambda k: k[:2])]  # as stated
    return {"ok": True, "name": name, "addresses": addresses, "standards": given, "unread": list(unread)}


def notes(address: str, ways: list[list[Any]]) -> list[dict[str, Any]]:
    """One person's notes as ``shared.person_notes`` gives them, each as an item. A line kept in the person's own words
    (``quote``) is their own instruction and binds what is written to them. Its id is its own, the same at every read."""
    out = []
    for source, at, line, apply, *own in ways:
        ref = hashlib.sha256(json.dumps([address, source, at, line]).encode()).hexdigest()[:12]
        how, quote = store.STATED if source == store.STATED else store.LEARNED, own[0] if own else None
        out.append({"id": f"note-{ref}", "from": "relationships", "words": [line], "how": how, "binds": bool(quote),
                    "source": source, "at": at, "apply": apply, "quote": quote})  # fmt: skip
    return out


# -- the broker's half ------------------------------------------------------------------------------------------------


def _store(root: Path) -> dict[str, list[Any] | None]:
    """Both rule files as the manifest vouches for them. One that is there and is not vouched for is not read."""
    out: dict[str, list[Any] | None] = {}
    try:
        manifest: Any = json.loads((root / store.MANIFEST).read_text("utf-8"))
    except FileNotFoundError:
        manifest = {}
    except (OSError, ValueError):
        manifest = None
    for part, section, rel, _reach in PARTS:
        if not isinstance(manifest, dict):
            out[part] = None
        elif rel not in (manifest.get(section) or {}) and not (root / rel).exists():
            out[part] = []
        else:
            held = rule_store_read.vouched(root, manifest, section, rel)
            out[part] = None if held is None else rules_of(held.decode("utf-8", "replace"))
    return out


def _roster() -> dict[str, list[str]] | None:
    from operator_connector_sdk.library import roster

    found = roster.load()
    if found.status == roster.OK:
        return {p.name: list(p.emails) for p in found.people}
    return {} if found.status == roster.ABSENT else None


def _written_to(customer_path: Path, work: str) -> list[str]:
    """Whom a scheduled run of ``work`` writes to: its skill's authored recipients, each once."""
    from workspace_broker.litigation_intake import _load, scheduled_recipients, settings_of
    from workspace_broker.work_kinds import KIND_SKILL

    try:
        skills = [
            s for p in _load(customer_path).get("personas") or [] for s in p.get("skills") or [] if isinstance(s, dict)
        ]
    except Exception:  # noqa: BLE001 - settings that cannot be read name nobody: only the whole client's rules are given
        return []
    mine = [s for s in skills if s.get("name") == KIND_SKILL.get(work) and s.get("enabled") is not False]
    return list(dict.fromkeys(who.strip().casefold() for s in mine for who in scheduled_recipients(settings_of(s))))


def for_task(person: str, kind: str, *, reader: str | None = None, subject: str | None = None) -> dict[str, Any]:
    """The client's Standards for one piece of work of ``kind`` for ``person`` ("" for nobody's own), as this seat holds
    them. A roster that cannot be read is said when a person was asked about: a rule may be kept under the other of
    their name and address."""
    people = _roster()
    asked = {"work": kind, "person": person, "reader": reader, "subject": subject}
    got = select(_store(rule_store_read.spec_dir()), people or {}, asked)
    if people is None and person:
        got["unread"].append("people")
    return got


def verb(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """The Standards half. ``relationships`` is None here: see :func:`main`."""
    asked = {k: v for k, v in request.items() if k != "action"}
    wrong = [k for k, v in asked.items() if type(v) is not ASKS.get(k) or (isinstance(v, str) and len(v) > MOST)]
    if wrong or not str(asked.get("work") or "").strip() or (asked.get("scheduled") and asked.get("person")):
        return {"ok": False, "error": "bad_question"}
    person, several = str(asked.get("person") or ""), 0
    if asked.get("scheduled"):
        people = _roster() or {}
        # two addresses of one person are one
        whom = {who_is(who, people)[0]: who for who in _written_to(broker.customer_path, asked["work"])}
        person, several = ("", len(whom)) if len(whom) > 1 else ("".join(whom.values()), 0)
    got = for_task(person, asked["work"], reader=asked.get("reader"), subject=asked.get("subject"))
    got |= {"several": several} if several else {}
    return got | {"relationships": None, "notes_unread": "read_by_the_agent_user"}


# -- the whole answer, as the agent user ------------------------------------------------------------------------------


def _broker(question: dict[str, Any]) -> dict[str, Any]:
    from workspace_broker import broker_socket

    frame = broker_socket.encode({**question, "action": VERB})
    return json.loads(bytes(broker_socket.send_frame(seat_layout.BROKER_SOCKET, frame, timeout=30.0)).decode())


def _ways(address: str) -> list[list[Any]]:
    """The agent user's own reading of its database, by the Hermes Python that has it."""
    argv = [seat_layout.HERMES_PYTHON, "-I", "-m", "shared.person_notes", address]
    ran = subprocess.run(argv, capture_output=True, text=True, timeout=NOTES_S, check=False)  # noqa: S603 - a fixed program, the address its one word
    return list(json.loads(ran.stdout.split(MARK, 1)[1])["ways"])


def whole(
    question: dict[str, Any],
    broker: Callable[[dict[str, Any]], dict[str, Any]] = _broker,
    ways: Callable[[str], list[list[Any]]] = _ways,
) -> dict[str, Any]:
    """Both halves. Notes that cannot be read never hide the rules."""
    try:
        got = broker(question)
    except (OSError, ValueError):
        return {"ok": False, "error": "broker_unreachable"}
    if not got.get("ok"):
        return {"ok": False, "error": str(got.get("error") or "no_answer")}
    got |= {"relationships": [], "notes_unread": ""}
    try:
        for address in sorted(got["addresses"]):
            got["relationships"] += notes(address, ways(address))
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError):
        got["notes_unread"] = "ways_unread"
    return got


def main(argv: list[str]) -> int:
    print(MARK + json.dumps(whole(json.loads(argv[0]))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
