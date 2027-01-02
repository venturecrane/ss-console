"""Root's half of a hand-over on the seat, called by the firm's workspace over the seat's own ssh.

    python -m tasks.handed_seat row <owed id>
    python -m tasks.handed_seat mail <owed id>
    python -m tasks.handed_seat attach <request.json>
    python -m tasks.handed_seat deliver <request.json>
    python -m tasks.handed_seat matter <request.json>
    python -m tasks.handed_seat end <owed id> <could-not code>
    python -m tasks.handed_seat answered <owed id> [reclaim]
    python -m tasks.handed_seat stage <owed id> [<task id> ...]
    python -m tasks.handed_seat stop-open <request.json>
    python -m tasks.handed_seat answers <request email's Message-ID> <ISO time asked>
    python -m tasks.handed_seat answer-file <Graph message id> <attachment id>
    python -m tasks.handed_seat rule <request.json>
    python -m tasks.handed_seat prefer <request.json>
    python -m tasks.handed_seat correct <request.json>
    python -m tasks.handed_seat usage-report <request.json>

Root only, with the broker's socket in the daemon's own variable (``daemon.SOCKET_ENV``; the workspace's ``seat_calls`` names it from the seat's
layout). Each subcommand is one broker verb of
``workspace_broker/handed_return.py``:

* ``row``: the open hand-over row the workspace works from (``handed_row``);
* ``mail``: the request email and its thread up to the claim, read by id from the Operator's mailbox
  (``handed_mail``); text, for the workspace's job home only;
* ``attach``: ``{"owed_id", "attach": [{"file_id", "pages"?, "sha256"}]}``, whether the one reply can carry these
  papers of the matter's file (``handover_attach.prepare``): nothing is spooled or sent; what cannot go is answered as
  one plain sentence each, for the workspace to act on before it keeps its reply;
* ``deliver``: ``{"owed_id", "form", "files", "answer", "chronology"?, "message"?, "attach"?}`` (``attach``: the same
  papers, checked again and carried by the reply, or the row is left open and nothing is sent; a chronology's covered set
  and pages read, which debit the page allowance; ``message``, the workspace's own reply text, sent as given with
  the sign-off; the form ``already_answered``, the quiet ending, names in ``answered_by`` the Operator's message
  that answered, and files and sends nothing, as does ``nothing_asked``, for an email that asked for nothing): first every named file read back by id on its
  task's matter and its sha256 confirmed (:func:`unproven`: a file not there at that sha ends the row could-not,
  paged, and nothing is recorded or replied), then the delivery recorded and the row closed
  (``handed_deliver``), then the Operator's one reply sent in code by the broker itself
  (``task_note_send``, kind ``handover_job``): no model, no gateway turn, once per hand-over. A row
  already delivered still asks for its reply, which answers ``already_sent`` when it went;
* ``matter``: ``{"owed_id", "number", "id"}``, the workspace's matter for a row with none: the number is looked
  up through the seat's own connector (:func:`matter_lookup`) and an id that is not that number's is refused
  (``matter_mismatch``) before the broker is asked (``handed_matter``);
* ``end``: the row ended could-not with one code of the closed list, back to SMD, paged (``handed_end``);
* ``answered``: whether a reply went out in the row's thread after its claim, read before the finish files or
  sends anything; ``answered <row> reclaim`` moves the claim to now (``handed_answered``);
* ``stage``: the row staged for SMD's check, its deadline moved to the staged one (``handed_stage``), only while it
  holds no task but those named;
* ``stop-open``: row g, ``{"job_id", "kind", "stop_code", "request_ref", "matter_number", "handover"}``
  (``handed_stop_open``).
* ``answers``: every message received in a job's request thread after its one fixed question was asked,
  for the firm's workspace to read the firm's answer from (``firm_answer_thread``,
  ``workspace_broker/firm_answer.py``); text, for the workspace's job home only;
* ``answer-file``: one file attached to such a message, base64 (``firm_answer_file``); with a byte offset, the
  piece of a larger file from there.
* ``rule``: what a person at the firm stated, or what a correction of a document we delivered taught, kept by the
  broker's one route (``rule_record_stated``, ``core/knowledge_base/rule_record_stated.py``): :data:`RULE_KEYS`, and
  nothing else of what is given. The answer says ``accepted`` with the id it is ``held`` under, or why not.
* ``prefer``: the same route for a workspace one release behind, ``{"owed_id", "quote", "kind", "signer", "about"}``
  (:func:`_as_a_rule`): a sentence the requester wrote in the request's thread, as a rule they stated.
* ``correct``: ``{"owed_id", "files": [{"file_id", "bytes", "sha256"}]}``, files SMD corrected on the matter after the
  request delivered them: each is read back by id on its task's matter at its new sha256 first (:func:`_correct`; one
  not there refuses, and the row is as it was), then recorded on the delivery (``handed_correct``). Sends and files
  nothing.
* ``usage-report``: ``{"requests": [...]}``, what each request's runs cost (``usage_report``,
  ``workspace_broker/drafting_usage_verbs.py``).

WHILE THE SEAT HOLDS (:func:`_held`: the client has the Operator paused, ``seat_paused``, or its limit does not allow a
save, ``seat_not_permitted``; ``seat_stop_unread`` and ``seat_limit_unread`` when either cannot be read) ``row`` says so
in the row it answers (``row["seat_paused"]``, the word), so the workspace holds before it does anything; ``stage`` and
a ``deliver`` that has a reply are refused with that word before anything is asked of the broker. What only reads, and
an ending that sends nothing, go on.

Prints one line, ``@@SEAT@@<json>``, and exits 0 when the broker answered: ids and codes only, but for ``answers``
and ``answer-file``, whose text and bytes go to the workspace job home that asked for them.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

from operator_connector_sdk import seat_limit, seat_stop

from records_contract import both_names

from . import handed_attach
from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError
from .daemon import CHILD_ENV_PASS, SOCKET_ENV
from .wording_rules_store import ABOUT_EMAILS

SENTINEL = "@@SEAT@@"

#: The quiet endings' forms (``workspace_broker/handover_settle.QUIETS``): nothing filed, nothing sent.
QUIETS = ("already_answered", "nothing_asked")


def _held() -> str:
    """Why nothing new may be saved or sent from this seat now, or "": the client's pause, then the seat's limit. A
    reply passes the limit for saves, as the Operator's own reply in a thread does (its draft)."""
    return seat_stop.held() or seat_limit.refused("internal_write")


#: One file's sha256 on a matter as Smokeball serves it now, by id (None: it could not be read).
ShaOf = Callable[[str, str], "str | None"]


#: The connector's own settings (``smokeball_connector.client.build_client_from_env``): the names a matter read
#: needs (the daemon's own list for its lanes), and nothing else, taken from the gateway when this root command has none (:func:`connector_env`).
CONNECTOR_NAMES = tuple(n for n in CHILD_ENV_PASS if n.startswith("SMOKEBALL_"))
#: The agent's user, whose gateway holds the connector's settings (``bin/seat-probe.sh`` reads the same process).
GATEWAY_USER = "hermes"


def _gateway_environ(proc: Path, uid: int) -> dict[str, str]:
    """The environment of the agent user's running gateway (``hermes ... gateway run``), {} when none runs."""
    for pid in sorted(p for p in proc.iterdir() if p.name.isdigit()):
        try:
            if pid.stat().st_uid != uid:
                continue
            args = (pid / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            if "hermes" not in args or "gateway run" not in args:
                continue
            raw = (pid / "environ").read_bytes()
        except OSError:  # a process that ended while it was read
            continue
        pairs = (item.split("=", 1) for item in raw.decode(errors="replace").split("\0") if "=" in item)
        return {k: v for k, v in pairs}
    return {}


def connector_env(environ: Any = os.environ, proc: Path = Path("/proc"), uid: int | None = None) -> None:
    """THE SEAT'S CONNECTOR SETTINGS for this command. The workspace runs root's commands from an empty
    environment (``seat_bound.seat_command``), so a matter read here had no Smokeball settings and every
    delivery naming files was refused as unread. The names the connector reads (:data:`CONNECTOR_NAMES`) are
    taken from the gateway the connector itself runs under, only where this command has none: one already set
    is kept, and no other variable of the gateway's is copied."""
    if all(environ.get(name) for name in CONNECTOR_NAMES):
        return
    if uid is None:
        import pwd

        uid = pwd.getpwnam(GATEWAY_USER).pw_uid
    gateway = _gateway_environ(proc, uid)
    for name in CONNECTOR_NAMES:
        if name in gateway and not environ.get(name):
            environ[name] = gateway[name]


def matter_sha() -> ShaOf:
    """The seat's own read-back of a file by id (``proof.readback.remote_sha_settled``), as every filing's is."""
    import tempfile

    from .proof.readback import remote_sha_settled
    from document_deliverables.seat.wire.seat import ClientSeat

    connector_env()
    seat = ClientSeat()
    scratch = Path(tempfile.mkdtemp(prefix="handed-readback-"))
    return lambda matter_id, file_id: remote_sha_settled(seat, matter_id, file_id, scratch)


def unproven(
    request: Callable[[dict[str, Any]], dict[str, Any]], args: dict[str, Any], sha_of: Callable[[], ShaOf]
) -> str:
    """Why this delivery names a file not on its task's matter at its sha256 now ("" when every one is). The matter is
    the seat's row's own (``handover_attach.matter_of``), never the delivery's. THE CORE RULE,
    held here on the seat for every route, whatever the caller says it filed: a named file not there at that sha
    ends the row could-not (paged) and nothing is recorded or replied. A row already delivered was proven when it
    was recorded: only its reply is asked for again. A matter that could not be read refuses, and ends nothing."""
    files = [f for f in args.get("files") or [] if isinstance(f, dict)]
    owed = str(args.get("owed_id") or "")
    if not files:
        return ""
    row = request({"action": "handed_row", "owed_id": owed})
    if not row.get("ok"):
        return "" if row.get("error") == "already_delivered" else f"row_{row.get('error') or 'unread'}"
    try:
        read = sha_of()
    except Exception:  # noqa: BLE001 - could not look is never "not there": refused, and nothing is ended
        return "no_matter_read"
    if not _all_there(row["row"], files, read):
        request({"action": "handed_end", "owed_id": owed, "code": "work_not_finished"})
        return "unproven_on_matter"
    return ""


def _all_there(row: dict[str, Any], files: list[dict[str, Any]], read: ShaOf) -> bool:
    """Whether every file is on its task's matter at its sha256 now."""
    on = ((f, handed_attach.matter_of(row, f)) for f in files)
    return all(matter and read(matter, str(f.get("file_id") or "")) == f.get("sha256") for f, matter in on)


def _correct(
    request: Callable[[dict[str, Any]], dict[str, Any]], args: dict[str, Any], sha_of: Callable[[], ShaOf]
) -> dict[str, Any]:
    """Corrected files of a delivered request recorded on its delivery, once each is proven on the matter at its new
    sha256. The matter is the one the delivery's own entry was filed on, as the broker answers it, never the caller's."""
    ask = {"action": "handed_correct", "owed_id": args.get("owed_id"), "files": args.get("files")}
    held = request({**ask, "look": True})
    if not held.get("ok"):
        return held
    new = {f["file_id"]: f["sha256"] for f in args["files"]}
    try:
        there = _all_there(held["row"], [{**f, "sha256": new[f["file_id"]]} for f in held["files"]], sha_of())
    except Exception:  # noqa: BLE001 - could not look is never "there": refused, nothing recorded
        return {"ok": False, "error": "no_matter_read"}
    return request(ask) if there else {"ok": False, "error": "unproven_on_matter"}


#: A matter number's id on the seat's connector (None: no such matter). Raises when it could not look.
MatterOf = Callable[[str], "str | None"]


def matter_lookup() -> MatterOf:
    """The seat's own lookup of a matter number (``smokeball_connector.library.lookup_matter``)."""
    from smokeball_connector.library import lookup_matter

    from document_deliverables.seat.wire.seat import ClientSeat

    connector_env()
    client = ClientSeat().client

    def find(number: str) -> str | None:
        found = lookup_matter(client, number=number)
        if found.failed:
            raise LookupError("the matter lookup failed")
        return str(found.matter_id) if found.found and found.matter_id else None

    return find


def _matter(
    request: Callable[[dict[str, Any]], dict[str, Any]], args: dict[str, Any], matter_of: Callable[[], MatterOf]
) -> dict[str, Any]:
    """The workspace's matter on its row, only as the connector's own pair: THE NUMBER-TO-ID CHECK is here, on
    the seat, whatever the caller says the id is."""
    number, claimed = " ".join(str(args.get("number") or "").split()), str(args.get("id") or "").strip()
    if not number or not claimed:
        return {"ok": False, "error": "bad_matter"}
    try:
        found = matter_of()(number)
    except Exception:  # noqa: BLE001 - could not look is never "that matter": refused, nothing set
        return {"ok": False, "error": "no_matter_read"}
    if found is None:
        return {"ok": False, "error": "matter_not_found"}
    if found != claimed:
        return {"ok": False, "error": "matter_mismatch"}
    return request({"action": "handed_matter", "owed_id": args.get("owed_id"), "id": found, "number": number})


#: What every delivery names to the broker (a ``chronology``: its debit, handover_return).
DELIVERS = ("owed_id", "form", "files", "answer", "chronology")


def _deliver(
    request: Callable[[dict[str, Any]], dict[str, Any]],
    args: dict[str, Any],
    sha_of: Callable[[], ShaOf] = matter_sha,
    client_of: Callable[[], Any] = handed_attach.seat_client,
) -> dict[str, Any]:
    """The row recorded delivered and closed, then its one reply sent. Whether THE SEAT HOLDS (:func:`_held`) is asked
    three times of a delivery that has a reply: first of all; again before the row closes, since reading its files back
    takes minutes and a row left open is delivered whole once it may be, its papers spooled afresh (a closed row's are
    kept a day, ``attachment_intake.TTL_SECONDS``); and on the line before the send. A hold between the last two leaves
    the row closed with its reply ``failed``, as one the mail system did not take: asked for again, the reply goes once."""
    replies = args.get("form") not in QUIETS
    if replies and (held := _held()):
        return {"ok": False, "error": held}
    why = unproven(request, args, sha_of)
    if why:
        return {"ok": False, "error": why}
    papers: list[dict[str, Any]] = []
    if args.get("attach"):
        ready = handed_attach.prepare(request, args, handed_attach.spool(request), client_of)
        if ready.get("error") == handed_attach.NOT_SPOOLED:
            # The broker refuses a set with a paper it does not hold, and drops the others' copies in that same call.
            request({"action": "handed_deliver", **{k: args.get(k) for k in DELIVERS}, "attach": ready["files"]})
            return {"ok": False, "error": ready["error"]}
        # A row already delivered took its papers then: only its reply is asked for again.
        if not ready["ok"] and ready["error"] != "already_delivered":
            return ready
        papers = ready.get("files") or []
    # ``message`` and ``answered_by`` only when the caller gave them, so an older caller's request is today's.
    given = {k: args[k] for k in ("message", "answered_by", "left") if k in args} | (
        {"attach": papers} if papers else {}
    )
    if replies and (held := _held()):
        return {"ok": False, "error": held}
    got = request({"action": "handed_deliver", **{k: args.get(k) for k in DELIVERS}, **given})
    if not got.get("ok"):
        return {"ok": False, "error": str(got.get("error") or "refused")}
    # A quiet ending says nothing of the work; the broker may still owe one sentence about a standing rule.
    if not replies and got.get("reply_owed") is not True:
        return {"ok": True, "delivered": got.get("delivered") is True, "already": False, "reply": "none"}
    send = {"action": "task_note_send", "kind": "handed_task", "task_id": str(args.get("owed_id") or "")}
    sent = {"outcome": "failed"} if _held() else request(send)
    return {
        "ok": True,
        "delivered": got.get("delivered") is True,
        "already": got.get("code") == "already_delivered",
        "reply": str(sent.get("outcome") or "unknown"),
    }


def _reply_ask(
    verb: str,
    request: Callable[[dict[str, Any]], dict[str, Any]],
    args: dict[str, Any],
    sha_of: Callable[[], ShaOf],
    client_of: Callable[[], Any],
) -> dict[str, Any]:
    """The row's one reply: given (``deliver``), or only its papers looked at first (``attach``)."""
    if verb == "attach":
        return handed_attach.prepare(request, args, client_of=client_of)
    return _deliver(request, args, sha_of, client_of)


def _row(request: Callable[[dict[str, Any]], dict[str, Any]], owed: str) -> dict[str, Any]:
    """The broker's own answer, and in an open row why the seat holds now (``seat_paused``), when it does. Said inside
    the row, never as a refusal: the workspace ends a request whose row it is refused."""
    got = request({"action": "handed_row", "owed_id": owed})
    held = _held() if got.get("ok") else ""
    return {**got, "row": {**got["row"], "seat_paused": held}} if held else got


def _stage(request: Callable[[dict[str, Any]], dict[str, Any]], owed: str, tasks: list[str]) -> dict[str, Any]:
    """The request's drafts put in place, unless the seat holds now: then the broker is not asked."""
    if held := _held():
        return {"ok": False, "error": held}
    return request({"action": "handed_stage", "owed_id": owed, "tasks": tasks})


#: What a rule is handed with; code reads who wrote the email, and whose a lesson is, on the seat.
RULE_KEYS = (
    "message_id",
    "rule",
    "proof",
    "about",
    "kinds",
    "whose",
    "reader",
    "matter",
    "how",
    "evidence",
    "after_reply",
)
#: The subcommands whose one argument is a file holding a JSON object (:func:`_of_file`).
OF_FILE = ("deliver", "attach", "stop-open", "matter", "rule", "prefer", "correct", "usage-report")


def _as_a_rule(args: dict[str, Any]) -> dict[str, Any]:
    """The older ask as a stated rule. It names the handed row, never an email, so the broker reads the requester's
    messages there; ``signer`` is not passed on, since the seat says whose the rule is."""
    quote = args.get("quote")
    proof = [str(q) for q in quote] if isinstance(quote, list) else [str(quote or "")]
    emails = args.get("about") == "emails"  # how the Operator writes is one way for everybody, and for no document
    return {
        "owed_id": str(args.get("owed_id") or ""),
        "rule": " ".join(" ".join(proof).split()),
        "proof": proof,
        "about": ABOUT_EMAILS if emails else args.get("about") or "wording",
        "kinds": [] if emails else [args.get("kind")],
        "whose": "everyone" if emails else "sender",
        "how": "stated",
    }


def _of_file(
    argv: list[str],
    request: Callable[[dict[str, Any]], dict[str, Any]],
    sha_of: Callable[[], ShaOf],
    matter_of: Callable[[], MatterOf],
    client_of: Callable[[], Any],
) -> dict[str, Any]:
    """A subcommand whose arguments are one JSON object in a file."""
    args = both_names.read_json(Path(argv[1]))
    if not isinstance(args, dict):
        return {"ok": False, "error": "not_an_object"}
    if argv[0] in ("deliver", "attach"):
        return _reply_ask(argv[0], request, args, sha_of, client_of)
    if argv[0] == "matter":
        return _matter(request, args, matter_of)
    if argv[0] == "correct":
        return _correct(request, args, sha_of)
    if argv[0] in ("rule", "prefer"):
        rule = _as_a_rule(args) if argv[0] == "prefer" else {k: args[k] for k in RULE_KEYS if k in args}
        return request({"action": "rule_record_stated", **rule})
    if argv[0] == "usage-report":
        return request({"action": "usage_report", "requests": args.get("requests")})
    return request({"action": "handed_stop_open", **args})


def run(
    argv: list[str],
    request: Callable[[dict[str, Any]], dict[str, Any]],
    sha_of: Callable[[], ShaOf] = matter_sha,
    matter_of: Callable[[], MatterOf] = matter_lookup,
    client_of: Callable[[], Any] = handed_attach.seat_client,
) -> dict[str, Any]:
    """One subcommand against the broker's ``request``; the answer printed."""
    if len(argv) == 2 and argv[0] == "row":
        return _row(request, argv[1])
    if len(argv) in (2, 3) and argv[0] == "answered" and argv[2:] in ([], ["reclaim"]):
        return request({"action": "handed_answered", "owed_id": argv[1], "reclaim": argv[2:] == ["reclaim"]})
    if len(argv) >= 2 and argv[0] == "stage":
        return _stage(request, argv[1], argv[2:])
    if len(argv) == 2 and argv[0] == "mail":
        return request({"action": "handed_mail", "owed_id": argv[1]})
    if len(argv) == 3 and argv[0] == "answers":
        return request({"action": "firm_answer_thread", "request_ref": argv[1], "since": argv[2]})
    if len(argv) == 3 and argv[0] == "answer-file":
        return request({"action": "firm_answer_file", "graph_message_id": argv[1], "attachment_id": argv[2]})
    if len(argv) == 4 and argv[0] == "answer-file" and argv[3].isdigit():
        # One piece of a file larger than one answer, from this byte on (firm_answer ``file_in_pieces``).
        ask = {"graph_message_id": argv[1], "attachment_id": argv[2], "offset": int(argv[3])}
        return request({"action": "firm_answer_file", **ask})
    if len(argv) == 3 and argv[0] == "end":
        return request({"action": "handed_end", "owed_id": argv[1], "code": argv[2]})
    if len(argv) == 2 and argv[0] in OF_FILE:
        return _of_file(argv, request, sha_of, matter_of, client_of)
    return {"ok": False, "error": "usage"}


#: How long one broker answer may take. A file piece reads the whole attachment from the mailbox before it answers,
#: so a slow mailbox needs longer than any other verb, and so do a delivery, whose reply may carry papers, and a report
#: of costs, which may send an email; all stay inside the workspace's own bound on one seat call
#: (document_deliverables/seat/calls/seat_calls.py ``TIMEOUT_S``, 900 s).
BROKER_TIMEOUT_S = 120.0
FILE_TIMEOUT_S = 600.0


def client_timeout(argv: list[str]) -> float:
    return FILE_TIMEOUT_S if argv[:1] in (["answer-file"], ["deliver"], ["usage-report"]) else BROKER_TIMEOUT_S


def main(argv: list[str] | None = None, *, euid: Callable[[], int] = os.geteuid) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if euid() != 0:
        print(SENTINEL + json.dumps({"ok": False, "error": "not_root"}))
        return 2
    socket_path = os.environ.get(SOCKET_ENV, "").strip()
    if not socket_path:
        print(SENTINEL + json.dumps({"ok": False, "error": "no_broker_socket"}))
        return 2
    client = BrokerClient(socket_path, timeout=client_timeout(argv))

    def request(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return client._request(payload)
        except BrokerError as exc:
            said = str(exc)
            if not said.startswith("broker refused: "):
                return {"ok": False, "error": "broker_unreachable"}
            code = said[len("broker refused: ") :].split(":", 1)[0].strip()
            return {"ok": False, "error": code if code.replace("_", "").isalnum() else "broker_refused"}

    try:
        out = run(argv, request)
    except (OSError, ValueError) as exc:
        out = {"ok": False, "error": type(exc).__name__}
    print(SENTINEL + json.dumps(out, sort_keys=True))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
