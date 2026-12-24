"""Everything a reader may ask of the record. Every function takes the store's path, opens it read-only and writes
nothing; what comes back holds no client's words.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from control.coordinator import attach, machine, schema
from control.coordinator.limits import CLOSED, OFFERED, WITH_OPERATOR, WITH_WORKSPACE

#: Who owes the next act on an open request; in every other state it is the control's own code.
_HOLDERS = {WITH_OPERATOR: "operator", OFFERED: "workspace", WITH_WORKSPACE: "workspace", CLOSED: ""}


@dataclass(frozen=True)
class RequestView:
    id: str
    state: str
    holder: str  # "operator", "workspace", "code"; empty once closed
    origin: str  # "email" or "correction"
    control: str
    pass_n: int
    mail_seq: int
    matter_id: str
    intake_class: str
    act: str
    follows: str | None
    related: tuple[str, ...]
    flags: tuple[
        str, ...
    ]  # the limits raised on it, why a correction stopped or the workspace holds it, while it is open
    opened_at: float


@dataclass(frozen=True)
class EmailView:
    graph_id: str
    conversation_id: str | None
    seq: int
    sender: str
    received_at: str
    intake_class: str


@dataclass(frozen=True)
class PassView:
    pass_n: int
    taker: str
    taken_at: float


@dataclass(frozen=True)
class FilingView:
    file_id: str
    name: str
    sha256: str
    folder_id: str
    folder_path: str


@dataclass(frozen=True)
class ReplyView:
    sent_id: str
    to_graph_id: str
    recipient: str
    by: str
    sent_at: float


@dataclass(frozen=True)
class CorrectionView:
    id: str
    corrects: str
    request_id: str | None  # None while it waits for the request to close
    at: float


@dataclass(frozen=True)
class Closed:
    why: str
    at: float
    firm: str
    flag: bool
    because: str  # of a request given back: the code of the seat's check that stopped it


@contextmanager
def _open(store: Path) -> Iterator[sqlite3.Connection]:
    conn = schema.connect_read_only(store)
    try:
        yield conn
    finally:
        conn.close()


def _flags(conn: sqlite3.Connection, r: sqlite3.Row) -> tuple[str, ...]:
    if r["state"] == CLOSED or r["control"] != attach.LIVE:
        return ()
    raised = [
        e.facts.get("limit") or e.facts["code"] for e in machine.receipts(conn, r["id"], "") if e.facts.get("flag")
    ]
    return tuple(dict.fromkeys(raised))


def _request(conn: sqlite3.Connection, r: sqlite3.Row) -> RequestView:
    return RequestView(
        id=r["id"],
        state=r["state"],
        holder=_HOLDERS.get(r["state"], "code"),
        origin=r["origin"],
        control=r["control"],
        pass_n=r["pass_n"],
        mail_seq=r["mail_seq"],
        matter_id=r["matter_id"],
        intake_class=r["intake_class"],
        act=r["act"],
        follows=r["follows"],
        related=tuple(attach.related(conn, r["id"])),
        flags=_flags(conn, r),
        opened_at=r["opened_at"],
    )


def requests(store: Path) -> list[RequestView]:
    """Every record, in the order they were opened."""
    with _open(store) as conn:
        return [_request(conn, r) for r in conn.execute("SELECT * FROM requests ORDER BY n").fetchall()]


def raised(store: Path) -> list[dict[str, Any]]:
    """The live requests SMD is to look at: those with a limit raised on them, or held by the workspace, in the state
    they are in now, and those that ended with a flag. ``codes`` says why, and ``since`` when it was first said."""
    out = []
    with _open(store) as conn:
        for r in conn.execute("SELECT * FROM requests WHERE control = ? ORDER BY n", (attach.LIVE,)).fetchall():
            every = machine.receipts(conn, r["id"], "")
            moved = max((i for i, e in enumerate(every) if e.from_state != e.to_state), default=0)
            found = [e for e in every[moved:] if e.facts.get("flag")]
            if r["state"] == CLOSED:
                found = [e for e in found if e.key == "close"]
            if not found:
                continue
            codes = [str(e.facts.get("limit") or e.facts.get("code") or e.facts.get("why")) for e in found]
            since = min(e.at for e in found)
            out.append({"id": r["id"], "state": r["state"], "codes": list(dict.fromkeys(codes)), "since": since})
    return out


def history(store: Path, request_id: str) -> list[str]:
    """The states it has been in, in order."""
    with _open(store) as conn:
        found = conn.execute(
            "SELECT to_state FROM request_events WHERE request_id = ? AND from_state <> to_state ORDER BY n",
            (request_id,),
        )
        return [e["to_state"] for e in found]


def emails(store: Path, request_id: str) -> list[EmailView]:
    sql = (
        "SELECT graph_id, conversation_id, seq, sender, received_at, intake_class FROM request_emails "
        "WHERE request_id = ? ORDER BY seq"
    )
    with _open(store) as conn:
        return [EmailView(*e) for e in conn.execute(sql, (request_id,))]


def passes(store: Path, request_id: str) -> list[PassView]:
    """Each time the work was handed to a worker, a retake after silence included."""
    with _open(store) as conn:
        found = [e for e in machine.receipts(conn, request_id, "pass:") if ":take:" in e.key]
        return [PassView(e.pass_n, e.facts["taker"], e.at) for e in found]


def filings(store: Path, request_id: str) -> list[FilingView]:
    """The files filed and read back."""
    sql = (
        "SELECT file_id, name, item_sha256, folder_id, folder_path FROM request_filings "
        "WHERE request_id = ? AND state = 'done' ORDER BY rowid"
    )
    with _open(store) as conn:
        return [FilingView(*f) for f in conn.execute(sql, (request_id,))]


def replies(store: Path, request_id: str) -> list[ReplyView]:
    """The reply sent, when one was."""
    sql = (
        "SELECT sent_id, to_graph_id, recipient, by, sent_at FROM request_replies "
        "WHERE request_id = ? AND state = 'sent'"
    )
    with _open(store) as conn:
        return [ReplyView(*p) for p in conn.execute(sql, (request_id,))]


def corrections(store: Path) -> list[CorrectionView]:
    """Every correction taken, in order."""
    sql = "SELECT id, corrects, request_id, at FROM request_corrections ORDER BY n"
    with _open(store) as conn:
        return [CorrectionView(*c) for c in conn.execute(sql)]


def closed(store: Path, request_id: str) -> Closed | None:
    with _open(store) as conn:
        r, end = machine.row(conn, request_id), machine.receipt(conn, request_id, "close")
        if end is None:
            return None
        return Closed(r["why"], r["closed_at"], end.facts["firm"], end.facts["flag"], end.facts["because"])


def snapshot(store: Path) -> dict[str, Any]:
    """All of it, records named r1, r2 in the order they opened and no times: two runs of one case compare equal."""
    held = requests(store)
    names = {r.id: f"r{n}" for n, r in enumerate(held, 1)}
    out: dict[str, Any] = {}
    for r in held:
        view = {k: v for k, v in asdict(r).items() if k not in ("id", "opened_at")}
        view["follows"] = names.get(r.follows or "")
        view["related"] = [names[i] for i in r.related]
        end = closed(store, r.id)
        out[names[r.id]] = view | {
            "history": history(store, r.id),
            "emails": [e.graph_id for e in emails(store, r.id)],
            "passes": len(passes(store, r.id)),
            "filings": [(f.folder_path, f.name, f.sha256) for f in filings(store, r.id)],
            "replies": [(p.to_graph_id, p.recipient, p.by) for p in replies(store, r.id)],
            "closed": end.why if end else None,
        }
    return out
