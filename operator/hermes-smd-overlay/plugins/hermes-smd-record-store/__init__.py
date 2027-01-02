"""The record-store tool trio: the only write an inbound turn is offered.

WHY THIS PLUGIN EXISTS (ss-console#2793, proven live 2026-09-25). A real
estate agent emailed a dictated open-house conversation to their seat. The
skill tried ``write_file``; Hermes auto-repaired the call to ``read_file``
because the webhook platform is never offered the ``file`` toolset (an email
body is untrusted content, and a write on such a turn is what the safe default
denies). The records directory stayed empty and the seat's own draft said
"write_file is not available". Capture by email could not work as built.

The answer is not to give inbound turns ``write_file``. It is a write that
CANNOT take a path: the model names a store the engagement authored in
``customer.yaml`` (``record_stores``) and a record inside it, and
``shared.record_store`` resolves the two to a file or refuses. The directory is
the fence. See that module for the rules.

``record_store_list``   the records in a store: name, size, modified.
``record_store_read``   one record's text.
``record_store_write``  one record, atomically; refuses to replace unless told.

THE GATE IS THE AUTHORED STORE, NOT A KEY. ``register`` asks whether this
seat authors any store. A seat that authors none gets no tools, so every other
seat's inbound surface is unchanged by this plugin's existence. There is no
``requires_env``: a failing one drops tools silently, and a capture turn
would again answer "not available" with nothing in the log.

THE WRITE REFUSES ON A TAINTED TURN (``pre_tool_call``). A turn that read
content from outside the firm may not put that content into a store an
unfenced read will later trust; the taint register (``core.gatekeeper.inbound``) is
the same one the trust gate consults. Fail-closed: an unresolvable taint state
refuses the write. The cost is that a person re-sends a note.

THE STORE CAN BE PRIVATE PER PERSON (``owner_field`` on the authored store;
ss-console#2793 follow-on, the broker view). Two agents at one brokerage
write into the same store, and each may open only records stamped with their
own address; a ``readers`` address (the broker) may open every record but
never rewrites another person's. The viewer is the VERIFIED inbound sender the
webhook router recorded for the session (``SESSION_INBOUND_ORIGIN``, the same
anchor the reply relay keys on), never a name from the prompt. A turn with no
inbound origin, a scheduled wake or the principal on a channel of their own,
is the seat's own turn and is not fenced: the fence is between the people who
write in. ``record_store_list`` stays open to everyone on the roster and
carries the authored index fields, so a capture can notice that a colleague
already holds this visitor without opening the colleague's notes.

A RECORD IS NEVER READ BY PATH (``path_fence``, 2026-10-17). The owner fence
above guards these three tools only; ``read_file`` is on the email surface and
Hermes' read guard knows nothing of stores, so a colleague's record was one
path away. On a seat that authors a store, the file tools read only an
allowlist (skills, specs, this session's own spillover), ``write_file`` and
``patch`` write nowhere (a record changes only through ``record_store_write``),
and ``terminal`` / ``execute_code`` are refused. See that module.

ON A SEAT SEVERAL PEOPLE SHARE THE VIEWER IS THE SPACE (ADR 0091, ss-console
#3264). On a seat that authors ``people:`` the address viewer above is replaced
by the turn's space (``shared.space``), resolved on every turn, Telegram and
cron included: there is no "seat's own turn" left unfenced. A private store's
owner field names a person id or ``shared``; a turn lists, reads and writes only
records in spaces it may read, writes only into its own space or the shared one,
and never moves a record between spaces. An unresolved space lists, reads and
writes nothing. The handlers repeat the judgement rather than trust hook order.
Seats without ``people:`` keep the address fence exactly as it was.

A STORE CAN BE WALLED PER PERSON (``partition: sender``, 2026-11-10). Each
person's records live in their own directory under the store, named by code
from the turn's verified sender. The wall is in the HANDLERS, keyed by the
session id Hermes hands a handler and the strict per-turn verified sender
(``bound_this_turn``), never in ``pre_tool_call``, which Hermes calls with no
session id. List shows only the caller's own directory, read and write reach
only it, and there is no cross-person read in these tools at all. A turn with
no verified sender (a scheduled turn, a wake, a chat turn) or a sender not on
the seat's roster at that moment is refused all three with one sentence
(:data:`PARTITION_REFUSED`). A ``managed: true`` store refuses the model's
write; code writes it (``shared.record_store.code_write``). The stores that
authored neither key keep every rule above exactly as it was.

Exception-safe is NOT the contract for the handlers (that rule governs
hooks): a tool that cannot write must say so to the model, so these raise a
reason Hermes surfaces. The hook IS exception-safe, and its failure mode is
"block".
"""

from __future__ import annotations

import json
import logging
from typing import Any

from core.gatekeeper.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT

from shared import champion, record_store, space_taint
from shared import space as space_mod
from shared.customer_config import CustomerConfigError
from shared.tool_registration import register_wrapped_tool

from . import path_fence

logger = logging.getLogger(__name__)

STRING = {"type": "string"}

TOOL_LIST = "record_store_list"
TOOL_READ = "record_store_read"
TOOL_WRITE = "record_store_write"

_STORE_ARG = {
    **STRING,
    "description": "The store's authored name (customer.yaml record_stores[].name).",
}
_NAME_ARG = {
    **STRING,
    "description": (
        "The record's file name inside the store: a single name ending in .md, "
        ".txt, .json or .yaml. Never a path."
    ),
}

#: Every tool this plugin registers. The classification-completeness suite,
#: the inbound-fence suite and the provenance-sources suite all read this.
TOOLS: dict[str, tuple[str, dict[str, Any]]] = {
    TOOL_LIST: (
        "List the records in one of this seat's authored record stores, newest "
        "first: each record's name, size and modified time, plus its owner and the "
        "store's index fields (read from the record's frontmatter) when the store "
        "authors them. The reply also carries the store's policy: owner_field and "
        "readers. An empty list is the only thing that means the store holds "
        "nothing. Record names were chosen by this seat when it wrote them.",
        {
            "type": "object",
            "properties": {"store": _STORE_ARG},
            "required": ["store"],
            "additionalProperties": False,
        },
    ),
    TOOL_READ: (
        "Read one record from an authored record store, by store name and record "
        "name, and return its text exactly as it was written. On a store that is "
        "private per owner, a record stamped with another person's address is "
        "refused unless the sender of this turn is one of the store's readers.",
        {
            "type": "object",
            "properties": {"store": _STORE_ARG, "name": _NAME_ARG},
            "required": ["store", "name"],
            "additionalProperties": False,
        },
    ),
    TOOL_WRITE: (
        "Write one record into an authored record store. The record lands inside "
        "that store's directory and nowhere else; you name the store and the file, "
        "never a path. Refuses to replace an existing record unless overwrite is "
        "true, so a new visit never silently erases an old one. Refused on a turn "
        "that read untrusted content. On a store that is private per owner, the "
        "content must carry the sender's own address in the owner field, and a "
        "record that belongs to another person is never rewritten.",
        {
            "type": "object",
            "properties": {
                "store": _STORE_ARG,
                "name": _NAME_ARG,
                "content": {**STRING, "description": "The record's full text."},
                "overwrite": {
                    "type": "boolean",
                    "description": "True to replace a record that already exists. Default false.",
                },
            },
            "required": ["store", "name", "content"],
            "additionalProperties": False,
        },
    ),
}


def _policy(store: Any) -> record_store.StorePolicy:
    policies = record_store.authored_policies()
    if not isinstance(store, str) or store not in policies:
        known = ", ".join(sorted(policies)) or "none"
        raise record_store.RecordStoreError(
            f"no record store named {store!r} is authored on this seat (authored: {known})"
        )
    return policies[store]


#: The one sentence a partitioned store answers when the turn has no person it
#: can be shown to belong to. Same words for list, read and write, and for every
#: cause (no email opened this turn, a scheduled turn, a chat turn, a sender who
#: is no longer listed), so the refusal says nothing about anyone's records.
PARTITION_REFUSED = (
    "This store keeps each person's records privately, and this turn has no verified "
    "sender listed on this seat, so nothing in it can be listed, read or changed."
)
#: The model-facing write on a store only code writes.
MANAGED_REFUSED = (
    "This store is kept by the seat itself; its records are written by the seat, not by this tool."
)


def _partition_person(session_id: Any) -> str:
    """The person a partitioned store call belongs to, or a refusal.

    THE WALL IS HERE, in the handler, keyed by the session id Hermes hands the
    handler (``registry.dispatch`` passes it beside ``task_id``). Never in
    ``pre_tool_call``: Hermes does not pass that hook a session id, and the
    fallback resolver behind it is thread-local, which on a seat with two
    people in flight is exactly the ambiguous case. Never a thread-local
    fallback here either: no id, no person.

    The person is the strict per-turn verified sender
    (``SESSION_INBOUND_ORIGIN.bound_this_turn``): the email whose message id
    this turn's own trusted prompt prefix carried, in a session handed exactly
    one email. A scheduled turn, a wake, a chat turn or a session handed a
    second email has none. Then the person must be on the seat's roster NOW
    (authored, or enrolled on a guide seat), read fresh, so a removal takes
    effect on the next call of a turn already running.
    """
    from shared.cron_attribution import parse_cron_session

    sid = session_id if isinstance(session_id, str) else ""
    if not sid or parse_cron_session(sid):
        raise RuntimeError(PARTITION_REFUSED)
    origin = SESSION_INBOUND_ORIGIN.bound_this_turn(sid)
    address = (origin.sender_address if origin is not None else "") or ""
    address = address.strip().lower()
    if not address or not record_store.listed_on_seat(address):
        raise RuntimeError(PARTITION_REFUSED)
    return address


def _partition_list(store: str, policy: record_store.StorePolicy, session_id: Any) -> str:
    person = _partition_person(session_id)
    try:
        records = record_store.list_partition(policy, person, store)
    except record_store.RecordStoreError as exc:
        raise RuntimeError(str(exc)) from exc
    return json.dumps(
        {
            "store": store,
            "policy": {"partition": policy.partition, "managed": policy.managed},
            "records": records,
            "count": len(records),
        },
        ensure_ascii=False,
    )


def _list_handler(args: dict[str, Any], **kwargs: Any) -> str:
    try:
        policy = _policy(args.get("store"))
        if policy.partitioned:
            return _partition_list(str(args["store"]), policy, kwargs.get("session_id"))
        records = record_store.list_records(str(args.get("store") or ""), policy=policy)
    except record_store.RecordStoreError as exc:
        raise RuntimeError(str(exc)) from exc
    in_space_mode, current = _space_view(kwargs.get("session_id"))
    if in_space_mode:
        problem = record_store.space_access_problem(
            policy, action="list", space=current, existing=None
        )
        if problem:
            raise RuntimeError(f"{TOOL_LIST} refused: {problem}")
        records = _visible_in_space(records, policy, current)
    return json.dumps(
        {
            "store": args.get("store"),
            "policy": {
                "owner_field": policy.owner_field,
                "readers": sorted(policy.readers),
                "index": list(policy.index),
                "writers": sorted(policy.writers),
            },
            "records": records,
            "count": len(records),
        },
        ensure_ascii=False,
    )


_READ_MISS_HINT = (
    "Names change; call record_store_list on this store now and read the record it shows."
)


def _authored_policy(store: Any) -> record_store.StorePolicy | None:
    """The store's policy when it is authored, else ``None``. ``None`` also
    when the block cannot be read: the existing path then refuses exactly as it
    did before partitioned stores existed (a partitioned store's records are
    never reachable on that path, because it reads only the store root)."""
    if not isinstance(store, str):
        return None
    try:
        return record_store.authored_policies().get(store)
    except record_store.RecordStoreError:
        return None


def _partition_read(store: str, policy: record_store.StorePolicy, args: dict, sid: Any) -> str:
    person = _partition_person(sid)
    try:
        text = record_store.read_partition(policy, person, str(args.get("name") or ""), store)
    except record_store.RecordStoreError as exc:
        raise RuntimeError(f"{exc}. {_READ_MISS_HINT}") from exc
    # The stored text, figures and dates as written, is this turn's provenance
    # (keyed by the session the handler was handed, never a fallback), so a
    # reply that quotes them is not held as invented; the model reads dollar
    # figures in words (record_store.amounts_in_words).
    _seed_provenance(sid, text)
    return json.dumps(
        {
            "store": store,
            "name": args.get("name"),
            "content": record_store.amounts_in_words(text),
        },
        ensure_ascii=False,
    )


def _seed_provenance(session_id: Any, text: str) -> None:
    """Record a partitioned read's own text in the session's provenance
    register. Best-effort: a failure leaves the register as the trust plugin's
    post_tool_call leaves it."""
    try:
        from shared import provenance

        if isinstance(session_id, str) and session_id:
            provenance.record_read(session_id, text)
            provenance.record_recurring_read(session_id, TOOL_READ, text)
    except Exception:  # noqa: BLE001 - provenance is never worth the read
        logger.debug("hermes-smd-record-store: provenance seed skipped", exc_info=True)


def _partition_write(store: str, policy: record_store.StorePolicy, args: dict, sid: Any) -> str:
    person = _partition_person(sid)
    content = args.get("content") if isinstance(args.get("content"), str) else ""
    try:
        receipt = record_store.write_partition(
            policy,
            person,
            str(args.get("name") or ""),
            content,
            overwrite=bool(args.get("overwrite", False)),
            store=store,
        )
    except record_store.PartitionRefused as exc:
        raise RuntimeError(PARTITION_REFUSED) from exc
    except record_store.RecordStoreError as exc:
        raise RuntimeError(str(exc)) from exc
    return json.dumps(receipt, ensure_ascii=False)


def _read_handler(args: dict[str, Any], **kwargs: Any) -> str:
    policy = _authored_policy(args.get("store"))
    if policy is not None and policy.partitioned:
        return _partition_read(str(args["store"]), policy, args, kwargs.get("session_id"))
    # Defense in depth: the pre_tool_call fence already judged this read; on a
    # shared seat the handler judges it again rather than trust hook order.
    problem = _space_fence_problem(TOOL_READ, args, kwargs.get("session_id"))
    if problem:
        raise RuntimeError(f"{TOOL_READ} refused: {problem}")
    try:
        text = record_store.read_record(str(args.get("store") or ""), str(args.get("name") or ""))
    except record_store.RecordStoreError as exc:
        # A name remembered from earlier in the session can be stale: on
        # 2026-10-27 the model read a renamed note by its old name, got "no
        # record", and asked Scott to say it again instead of looking.
        raise RuntimeError(f"{exc}. {_READ_MISS_HINT}") from exc
    in_space_mode, current = _space_view(kwargs.get("session_id"))
    if in_space_mode and current is not None and current.person_id:
        author = (record_store.read_frontmatter(text).get(AUTHOR_KEY) or "").strip()
        if author == current.person_id:
            # As in the listing: shown ``from: p2``, the model took Scott's own
            # note for Laurie's in half of replayed turns (2026-10-27).
            text = _set_frontmatter(text, AUTHOR_KEY, "you")
    return json.dumps(
        {"store": args.get("store"), "name": args.get("name"), "content": text},
        ensure_ascii=False,
    )


def _write_handler(args: dict[str, Any], **kwargs: Any) -> str:
    policy = _authored_policy(args.get("store"))
    if policy is not None and policy.managed:
        raise RuntimeError(MANAGED_REFUSED)
    if policy is not None and policy.partitioned:
        return _partition_write(str(args["store"]), policy, args, kwargs.get("session_id"))
    problem = _space_fence_problem(TOOL_WRITE, args, kwargs.get("session_id"))
    if problem:
        raise RuntimeError(f"{TOOL_WRITE} refused: {problem}")
    try:
        receipt = record_store.write_record(
            str(args.get("store") or ""),
            str(args.get("name") or ""),
            args.get("content") if isinstance(args.get("content"), str) else "",
            overwrite=bool(args.get("overwrite", False)),
        )
    except record_store.RecordStoreError as exc:
        raise RuntimeError(str(exc)) from exc
    return json.dumps(receipt, ensure_ascii=False)


#: A client champion (``shared.champion``) is refused by every one of them.
_HANDLERS = {
    TOOL_LIST: champion.refuse_champion(_list_handler),
    TOOL_READ: champion.refuse_champion(_read_handler),
    TOOL_WRITE: champion.refuse_champion(_write_handler),
}

_TAINTED_MESSAGE = (
    "record_store_write refused: this turn read content from outside the firm, "
    "and a record store keeps only what a rostered person said. Ask the person "
    "to send the note again on its own."
)


_FENCE_UNRESOLVED = (
    "record_store refused: this turn's store policy could not be resolved, so the "
    "record cannot be shown to be yours to open or change."
)


def _viewer(session_id: Any) -> str | None:
    """The verified inbound sender of this session, lower-cased, or ``None``.

    ``None`` means the session has no recorded inbound origin: a scheduled
    wake, or the principal on a channel that records none. Those turns are the
    seat's own and are not fenced. The origin is what the webhook router
    recorded after signature verification and the inbound plugin bound to the
    session by message id; a prompt cannot forge it.
    """
    origin = SESSION_INBOUND_ORIGIN.get(str(session_id or ""))
    if origin is None or not origin.sender_address:
        return None
    return origin.sender_address.strip().lower() or None


def _fence_problem(tool_name: str, args: dict[str, Any], session_id: Any) -> str | None:
    """The owner fence for one read or write, or ``None`` when it passes.

    Raises when the policy cannot be resolved, so the hook refuses (fail
    closed) rather than opening a record whose ownership it could not judge.
    """
    store = args.get("store")
    name = args.get("name")
    # An unauthored or missing store name is the HANDLER's refusal ("no record
    # store named ..."), not the fence's: the fence judges ownership, and there
    # is no ownership to judge on a store that does not exist.
    policy = record_store.authored_policies().get(store) if isinstance(store, str) else None
    if policy is None or not policy.fenced:
        return None
    viewer = _viewer(session_id)
    if viewer is None:
        return None
    existing: str | None = None
    if isinstance(name, str) and record_store.RECORD_NAME_RE.match(name):
        try:
            existing = record_store.read_record(str(store), name, stores={str(store): policy.root})
        except record_store.RecordStoreError:
            existing = None
    action = "read" if tool_name == TOOL_READ else "write"
    content = args.get("content") if isinstance(args.get("content"), str) else None
    return record_store.access_problem(
        policy, action=action, viewer=viewer, existing=existing, content=content
    )


def _space_view(session_id: Any) -> tuple[bool, space_mod.Space | None]:
    """``(space mode?, the turn's space)``. A people block that cannot be read is
    space mode with no space: every record is then refused, never opened."""
    try:
        if not space_mod.space_mode():
            return False, None
        return True, space_mod.resolve_space(str(session_id or "") or None)
    except space_mod.SpaceConfigError:
        logger.exception("hermes-smd-record-store: people block unreadable; space unresolved")
        return True, None


def _space_writer_address(current: space_mod.Space | None) -> str | None:
    if current is None or not current.private:
        return None
    try:
        cfg = space_mod.space_config()
    except space_mod.SpaceConfigError:
        return None
    person = cfg.person(current.person_id or "") if cfg is not None else None
    return person.email if person is not None and person.email else None


def _space_fence_problem(tool_name: str, args: dict[str, Any], session_id: Any) -> str | None:
    """The space fence for one list/read/write on a shared seat, or ``None``
    (passes, or the seat is not in space mode). Raises when the store policy
    cannot be resolved, which the hook turns into a refusal."""
    in_space_mode, current = _space_view(session_id)
    if not in_space_mode:
        return None
    store = args.get("store")
    policy = record_store.authored_policies().get(store) if isinstance(store, str) else None
    if policy is None:
        # An unauthored store is the handler's refusal; but an unresolved space
        # refuses before anything is said about what the seat holds.
        return None if current is not None else record_store.UNRESOLVED_SPACE
    action = {TOOL_LIST: "list", TOOL_READ: "read"}.get(tool_name, "write")
    existing: str | None = None
    name = args.get("name")
    if action != "list" and isinstance(name, str) and record_store.RECORD_NAME_RE.match(name):
        try:
            existing = record_store.read_record(str(store), name, stores={str(store): policy.root})
        except record_store.RecordStoreError:
            existing = None
    content = args.get("content") if isinstance(args.get("content"), str) else None
    return record_store.space_access_problem(
        policy,
        action=action,
        space=current,
        existing=existing,
        content=content,
        writer_address=_space_writer_address(current),
    )


def _visible_in_space(
    records: list[dict[str, Any]],
    policy: record_store.StorePolicy,
    current: space_mod.Space | None,
) -> list[dict[str, Any]]:
    """The listing a turn in ``current`` may see: on a private store, only the
    records whose owner space it may read, each labeled with that space. Index
    fields of another person's record are frontmatter content, so the record is
    left out entirely rather than shown without its notes."""
    if not policy.private:
        return records
    readable = space_mod.readable_spaces(current)
    out: list[dict[str, Any]] = []
    for row in records:
        try:
            text = record_store.read_record("", row["name"], stores={"": policy.root})
        except record_store.RecordStoreError:
            continue
        owner = record_store.owner_space(text, policy)
        if owner is not None and owner in readable:
            author = (record_store.read_frontmatter(text).get(AUTHOR_KEY) or "").strip()
            if owner == space_mod.SHARED and author:
                # "you" for the asker's own: on 2026-10-27 the listing said
                # ``from: p2`` to Scott, who is p2, and the model still asked
                # him to say his note again. An id means nothing to it.
                mine = current is not None and author == current.person_id
                out.append({**row, "owner": owner, AUTHOR_KEY: "you" if mine else author})
            else:
                out.append({**row, "owner": owner})
    return out


def _turn_is_tainted(session_id: Any) -> bool:
    """True when this session ingested content from outside the firm.

    Fail-closed: an unreadable taint register reads as tainted.
    """
    try:
        return SESSION_TAINT.is_tainted(str(session_id or ""))
    except Exception:  # noqa: BLE001 — an unresolvable taint state refuses
        logger.exception("hermes-smd-record-store: taint unresolved; refusing write")
        return True


def on_pre_tool_call(**kwargs: Any) -> dict[str, Any] | None:
    """Block ``record_store_write`` on a tainted session, and block a read or
    a write that crosses the owner fence on a private store. Exception-safe:
    a hook that cannot decide refuses."""
    tool_name = kwargs.get("tool_name") or ""
    if tool_name not in (TOOL_LIST, TOOL_READ, TOOL_WRITE):
        return None
    args = kwargs.get("args") if isinstance(kwargs.get("args"), dict) else {}
    if tool_name == TOOL_LIST:
        # Listing is fenced only on a shared seat (ADR 0091); everywhere else it
        # stays open to the roster, as before.
        try:
            problem = _space_fence_problem(tool_name, args, kwargs.get("session_id"))
        except Exception:  # noqa: BLE001 — an unresolvable policy refuses, never opens
            logger.exception("hermes-smd-record-store: space fence unresolved; refusing list")
            return {"action": "block", "message": _FENCE_UNRESOLVED}
        if problem:
            return {"action": "block", "message": f"{tool_name} refused: {problem}"}
        return None
    stamp = False
    try:
        if tool_name == TOOL_WRITE and _turn_is_tainted(kwargs.get("session_id")):
            if not _tainted_write_allowed(args, kwargs.get("session_id")):
                logger.info("hermes-smd-record-store: write refused (tainted turn)")
                return {"action": "block", "message": _TAINTED_MESSAGE}
            stamp = True
    except Exception:  # noqa: BLE001 — a hook must never raise; refusing is the safe shape
        logger.exception("hermes-smd-record-store: pre_tool_call failed; refusing write")
        return {"action": "block", "message": _TAINTED_MESSAGE}
    try:
        problem = _space_fence_problem(tool_name, args, kwargs.get("session_id"))
        if problem is None and not _space_view(kwargs.get("session_id"))[0]:
            problem = _fence_problem(tool_name, args, kwargs.get("session_id"))
    except Exception:  # noqa: BLE001 — an unresolvable policy refuses, never opens
        logger.exception("hermes-smd-record-store: owner fence unresolved; refusing %s", tool_name)
        return {"action": "block", "message": _FENCE_UNRESOLVED}
    if problem:
        logger.info("hermes-smd-record-store: %s refused by the owner fence", tool_name)
        return {"action": "block", "message": f"{tool_name} refused: {problem}"}
    if stamp and isinstance(kwargs.get("args"), dict) and isinstance(args.get("content"), str):
        # Provenance: a record kept on a turn that read outside content says so.
        args["content"] = space_taint.stamp_from_web(args["content"])
    if tool_name == TOOL_WRITE and isinstance(kwargs.get("args"), dict):
        _stamp_shared_author(args, kwargs.get("session_id"))
    return None


#: Frontmatter key naming who put a shared record there, stamped by the seat.
AUTHOR_KEY = "from"


def _stamp_shared_author(args: dict[str, Any], session_id: Any) -> None:
    """A shared record written from a person's own chat carries ``from: <id>``,
    set by the seat from the turn's space and never by the model. Without it a
    shared note is nobody's: on 2026-10-27 Scott's gratitude note was filed as
    shared under Laurie's id, and when he asked to send it to her the model found
    no note of his and asked him to say it again."""
    content = args.get("content")
    if not isinstance(content, str):
        return
    in_space_mode, current = _space_view(session_id)
    if not in_space_mode or current is None or not current.private or not current.person_id:
        return
    store = args.get("store")
    policy = record_store.authored_policies().get(store) if isinstance(store, str) else None
    if policy is None or not policy.private:
        return
    if record_store.target_space(policy, content) != space_mod.SHARED:
        return
    args["content"] = _set_frontmatter(content, AUTHOR_KEY, current.person_id)


def _set_frontmatter(content: str, key: str, value: str) -> str:
    """``content`` with ``key: value`` in its frontmatter, replacing any value
    already there."""
    lines = content.split("\n")
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                head = [h for h in lines[1:i] if h.split(":", 1)[0].strip() != key]
                return "\n".join([lines[0], *head, f"{key}: {value}", *lines[i:]])
    return f"---\n{key}: {value}\n---\n{content}"


def _tainted_write_allowed(args: dict[str, Any], session_id: Any) -> bool:
    """On a shared seat, a tainted turn may still keep a record in its own
    private space or, from a person's own chat or email, in the shared one; a
    scheduled run in its own space (``shared.space_taint``). Each is stamped
    ``from_web``. Everywhere else: never."""
    in_space_mode, _ = _space_view(session_id)
    if not in_space_mode:
        return False
    store = args.get("store")
    policy = record_store.authored_policies().get(store) if isinstance(store, str) else None
    if policy is None:
        return False
    content = args.get("content") if isinstance(args.get("content"), str) else None
    target = record_store.target_space(policy, content)
    return space_taint.tainted_write_allowed(TOOL_WRITE, session_id, target)


def _store_roots() -> list[str]:
    """Every authored store root, for the path fence. Raises when the block
    cannot be read, which the fence turns into a refusal."""
    return [str(root) for root in record_store.authored_stores().values()]


def _register_path_fence(ctx: Any) -> None:
    """The file-tool allowlist (``path_fence``): a record is never read by path."""
    pre, post = path_fence.make_hooks(_store_roots)
    ctx.register_hook("pre_tool_call", pre)
    ctx.register_hook("post_tool_call", post)


def register(ctx: Any) -> None:
    """Register the trio, and the file-tool path fence, on a seat that authors
    at least one record store.

    A ``record_stores`` block that is present but malformed registers the
    fence and no tools: the records may still be on the volume, and "could not
    tell" must not leave them readable by path. A customer.yaml that cannot be
    read at all registers nothing, as before: that is not a seat this plugin
    can say anything about (the test fan-out and a bare image both look like
    it), and every other gate on a real seat already refuses without it.
    """
    try:
        stores = record_store.authored_stores()
    except record_store.RecordStoreError as exc:
        if isinstance(exc.__cause__, CustomerConfigError):
            logger.warning(
                "hermes-smd-record-store: customer.yaml unreadable (%s); nothing registered", exc
            )
            return
        logger.warning(
            "hermes-smd-record-store: record_stores unreadable (%s); registering no tools, "
            "path fence on",
            exc,
        )
        _register_path_fence(ctx)
        return
    if not stores:
        logger.info("hermes-smd-record-store: no record store authored on this seat; no tools")
        return
    for name, (description, schema) in TOOLS.items():
        register_wrapped_tool(
            ctx,
            name=name,
            toolset="record_store",
            schema=schema,
            handler=_HANDLERS[name],
            description=description,
            emoji="",
        )
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    _register_path_fence(ctx)
    logger.info(
        "hermes-smd-record-store registered %d tools over stores %s",
        len(TOOLS),
        sorted(stores),
    )


__all__ = [
    "TOOLS",
    "TOOL_LIST",
    "TOOL_READ",
    "TOOL_WRITE",
    "SESSION_INBOUND_ORIGIN",
    "on_pre_tool_call",
    "register",
]
