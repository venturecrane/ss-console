"""Request cards: one email to SMD per request a person sends a seat.

When a firm person emails an Operator seat, SMD (team@smd.services) gets:

* a ``replied`` card once the Operator has answered and gone quiet: who (and
  the firm's authored name for them), the subject, the request's own words,
  the first reply in full, the matter, the tools that ran with each one's
  action class and call count, how many calls were refused or failed, the
  minutes to first reply, and ``could_not`` (a closed code, or None) when a
  reply told the person the Operator could not do what they asked, which the
  email reads as NOT FULFILLED (2026-11-01; ``shared.reply_could_not``);
* a ``no_reply`` alarm when nothing has answered the request within
  :data:`NO_REPLY_AFTER` and nothing else is already handling it, sent only
  when the request could not be handed to the firm's workspace instead (the
  hand-over's ``no_reply`` reason, ``workspace_broker/handover.py``; 2026-12-12,
  "a hold to SMD by hand is a miss"): a request handed over is the workspace's
  to answer, and SMD hears of it only if the workspace cannot;
* a ``job_done`` card when a demand, drafting, litigation status or chronology job the request started
  reaches ``delivered``, ``failed`` or ``held``;
* a ``lane_unproven`` card the moment a request asks for a kind of job not
  proven on this seat (the lane-proof gate, ss-console
  ``docs/runbooks/operator/lane-proof.md``): once per held job, from the hold
  note the root daemon writes on its ledger row (a scheduled run with no
  request is carded on its own), and once per seat for an in-turn skill the
  replying session read that is not proven (answered, never held);
* a ``held_reply`` card the moment a person writes again in the thread of a
  request whose job is HELD (2026-10-22: an attorney answered the Operator's
  one hold question in the thread, "just leave it out", and SMD learned it an
  hour later from his forward to the Captain). The card carries the person's
  own opening words and the held job's id; the Operator cannot record a
  decision on a held job, so the reader of this card does;
* a ``followup`` card for every reply SENT that no ``replied`` card counted:
  a later reply in the same request, or a reply to a message the index never
  held (2026-10-26: an Operator corrected itself in a second reply 50 minutes
  after its first answer, and the only record SMD read showed the first). It quotes that reply's own opening.

The seat decides; ss-console sends. This module is the seat half, hosted by the
gate's heartbeat ticker (``shared.heartbeat``): :func:`decide` is the pure
decision over three reads, and :func:`send_due_cards` is the leg that POSTs each
due card to ``/api/internal/operator-request-card`` with the heartbeat's own
bearer + tenant headers. The wire contract is fixed in the ss-console plan; the
console dedupes on ``card_key`` and answers 200 for both a fresh send and a
duplicate, so the seat treats ANY 200 as done.

The three reads, all read-only:

* ``shared.request_index`` (agent-written): the requests, with the only text a
  card carries (sender, subject, the request and reply openings and whole
  texts). The sender's NAME is not text from the index: it is the firm's
  authored ``users[].full_name``, looked up per tick. Only requests indexed there are
  carded; nothing is backfilled from the ledger.
* ``audit_log``: ``REPLY_SENT`` / ``REPLY_HELD`` / ``REPLY_FAILED`` rows joined
  on the inbound's vendor message id, and the per-call rows of the replying
  session, classified with the SAME ``_classify_call`` the shortfall alert uses.
* ``demand_jobs`` / ``drafting_jobs`` / ``litigation_jobs`` / ``medchron_jobs`` in the same audit db file, joined on
  ``request_ref`` (the request's internetMessageId). A seat without one of those
  tables simply has no jobs in that lane.

Card-sent state lives in its own gate-owned file (:class:`CardStore`), never in
the agent's index, so each file has exactly one writer process. A card is
retried every tick until a 200 or until :data:`RETRY_FOR` after its first
attempt, when it is marked done and reported once (``logger.error`` reaches
Sentry through the logging integration).

Never raises into the ticker: :func:`send_due_cards` catches everything and
logs.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared import lane_proofs, request_card_kind, request_index
from shared.action_classes import TOOL_ACTION_CLASS_MAP

logger = logging.getLogger(__name__)

DEFAULT_CARDS_DB_PATH = "/opt/data/smd-gate/request_cards.db"
CARD_PATH = "/api/internal/operator-request-card"

#: A replied card waits until the first reply AND the session's last call are
#: this old, so an "on it" acknowledgement followed by real work is carded once,
#: after the work, with the work's tools.
QUIET = timedelta(minutes=5)
#: Nothing answered and nothing is handling it after this: the alarm.
NO_REPLY_AFTER = timedelta(minutes=30)
#: How far back a request is still considered. Matches the index's text window.
LOOKBACK = timedelta(days=request_index.TEXT_RETENTION_DAYS)
#: A card that has not landed by this long after its first attempt is given up.
RETRY_FOR = timedelta(hours=24)

#: Leg bounds, per tick. The heartbeat POST has already gone by the time this
#: runs; these keep the leg from holding the ticker past its period.
POST_TIMEOUT_SECONDS = 5.0
TICK_BUDGET_SECONDS = 20.0
MAX_CARDS_PER_TICK = 10

JOB_LANES = ("demand", "drafting", "litigation", "medchron", "records")
JOB_TERMINAL = ("delivered", "failed", "held")

_TOOL_TOKEN_RE = re.compile(r"^[a-z0-9_:.-]{1,64}$")
_TOOL_BAD_RE = re.compile(r"[^a-z0-9_:.-]")
_REASON_HEAD_RE = re.compile(r"^[a-z0-9_.-]+")
_MAX_TOOLS = 40
#: The whole request and reply a card carries (request_index.TEXT_CHARS plus the
#: ellipsis). ss-console caps at the same number.
_TEXT_MAX = request_index.TEXT_CHARS + 3

_CARDS_SQL = """
CREATE TABLE IF NOT EXISTS cards (
  card_key         TEXT PRIMARY KEY,
  first_attempt_at REAL NOT NULL,
  attempts         INTEGER NOT NULL DEFAULT 0,
  done_at          REAL
)
"""


def cards_db_path() -> str:
    """The card-state path: ``SMD_REQUEST_CARDS_DB_PATH`` (tests/dev) or the default."""
    return os.environ.get("SMD_REQUEST_CARDS_DB_PATH") or DEFAULT_CARDS_DB_PATH


def card_url(ingest_url: str) -> str:
    """The card endpoint on the same console the heartbeat reports to."""
    match = re.match(r"^(https?://[^/]+)", ingest_url or "")
    base = match.group(1) if match else "https://smd.services"
    return base + CARD_PATH


def card_key(vendor_message_id: str, kind: str) -> str:
    return hashlib.sha256(vendor_message_id.encode("utf-8")).hexdigest() + ":" + kind


def followup_key(in_reply_to: str, sent_message_id: str) -> str:
    """One ``followup`` card per reply SENT that no ``replied`` card counted.
    Keyed on the request hash (so the console groups it under its request)
    plus a short hash of the sent message, so each later reply is its own card."""
    sent = hashlib.sha256(sent_message_id.encode("utf-8")).hexdigest()[:16]
    return card_key(in_reply_to, "followup") + f"-{sent}"


def job_done_key(vendor_message_id: str, state: str, attempt: int) -> str:
    """One ``job_done`` card per job ENDING. A resumed job ends again (a new
    attempt, or a new state), and that ending is its own card; keyed on the
    request hash so the console still groups it under its request. Not keyed on
    ``updated_at``: a same-state note rewrites it and would card one ending twice."""
    return card_key(vendor_message_id, "job_done") + f":{state}-{int(attempt)}"


# ---------------------------------------------------------------------------
# Card state (gate-owned)
# ---------------------------------------------------------------------------


class CardStore:
    """Which cards have been attempted and which are done. Holds no text: the
    key is a hash of the vendor message id plus the kind."""

    def __init__(self, path: str | None = None) -> None:
        self._path = Path(path or cards_db_path())
        self._conn: sqlite3.Connection | None = None

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self._path), check_same_thread=False, timeout=5.0)
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute(_CARDS_SQL)
            conn.commit()
            self._conn = conn
        return self._conn

    def load(self) -> dict[str, tuple[float, int, float | None]]:
        rows = self._connection().execute(
            "SELECT card_key, first_attempt_at, attempts, done_at FROM cards"
        )
        return {str(r[0]): (float(r[1]), int(r[2]), r[3]) for r in rows}

    def note_attempt(self, key: str, now: float) -> None:
        conn = self._connection()
        conn.execute(
            "INSERT INTO cards (card_key, first_attempt_at, attempts) VALUES (?,?,1) "
            "ON CONFLICT(card_key) DO UPDATE SET attempts = attempts + 1",
            (key, now),
        )
        conn.commit()

    def mark_done(self, key: str, now: float) -> None:
        conn = self._connection()
        conn.execute(
            "INSERT INTO cards (card_key, first_attempt_at, attempts, done_at) VALUES (?,?,0,?) "
            "ON CONFLICT(card_key) DO UPDATE SET done_at = excluded.done_at",
            (key, now, now),
        )
        conn.commit()

    def prune(self, now: float) -> None:
        """Forget cards older than the index keeps rows: their requests are gone."""
        conn = self._connection()
        conn.execute(
            "DELETE FROM cards WHERE first_attempt_at < ?",
            (now - request_index.ROW_RETENTION_DAYS * 86400.0,),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Ledger reads
# ---------------------------------------------------------------------------


def _parse_ts(value: object) -> datetime | None:
    """An audit or job ``ts`` as an aware UTC datetime; None when unparseable."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _minutes(start: datetime, end: datetime) -> int:
    return max(0, int((end - start).total_seconds() // 60))


def _reply_rows(conn: sqlite3.Connection, horizon: str) -> list[dict]:
    rows = conn.execute(
        "SELECT ts, action_type, matter_ref,"
        " json_extract(metadata,'$.in_reply_to') AS in_reply_to,"
        " json_extract(metadata,'$.message_id') AS message_id,"
        " json_extract(metadata,'$.session_id') AS session_id,"
        " json_extract(metadata,'$.held_for_release') AS held_for_release,"
        " json_extract(metadata,'$.sent_message_id') AS sent_message_id,"
        " json_extract(metadata,'$.recipient') AS recipient,"
        " json_extract(metadata,'$.could_not') AS could_not"
        " FROM audit_log"
        " WHERE action_type IN ('REPLY_SENT', 'REPLY_HELD', 'REPLY_FAILED')"
        " AND substr(ts,1,19) >= ?"
        " ORDER BY ts, id",
        (horizon,),
    ).fetchall()
    keys = (
        "ts",
        "action_type",
        "matter_ref",
        "in_reply_to",
        "message_id",
        "session_id",
        "hfr",
        "sent_message_id",
        "recipient",
        "could_not",
    )
    return [dict(zip(keys, row, strict=True)) for row in rows]


def _could_not(rows: list[dict]) -> str | None:
    """The first decline code among these sent replies, from the closed
    ``reply_could_not.CODES`` (an unknown one is ``other``), or None when every
    reply gave the person an answer. What makes a card read NOT FULFILLED
    (2026-11-01: "replied in 1m, refused 0 failed 0" read as a success for a
    reply that told an attorney it could not find any of five records)."""
    from shared import reply_could_not

    for row in rows:
        code = row.get("could_not")
        if isinstance(code, str) and code.strip():
            code = code.strip()
            return code if code in reply_could_not.CODES else "other"
    return None


def _session_calls(conn: sqlite3.Connection, sessions: list[str], horizon: str) -> dict:
    """Per session, its per-call rows as ``heartbeat._CallRow`` in ledger order.

    One fixed query over the window, filtered here: the window is days of one
    seat's calls, and a fixed statement is one no placeholder list can bend."""
    from shared import heartbeat

    wanted = set(sessions)
    out: dict[str, list] = {s: [] for s in sessions}
    if not wanted:
        return out
    rows = conn.execute(
        heartbeat.CALL_ROW_SELECT
        + " WHERE action_type IN ('TOOL_CALL_COMPLETED', 'INVARIANT_VIOLATION')"
        " AND substr(ts,1,19) >= ?"
        " ORDER BY ts, id",
        (horizon,),
    ).fetchall()
    for row in rows:
        call = heartbeat._CallRow(*row)
        if call.session_id in wanted:
            out[call.session_id].append(call)
    return out


#: One fixed statement per lane (no table name is ever composed into SQL).
_JOB_SQL = {
    "demand": (
        "SELECT request_ref, state, reason, matter_number, updated_at, attempt, id FROM demand_jobs"
        " WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    "drafting": (
        "SELECT request_ref, state, reason, matter_number, updated_at, attempt, id FROM drafting_jobs"
        " WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    "medchron": (
        "SELECT request_ref, state, reason, matter_number, updated_at, attempt, id FROM medchron_jobs"
        " WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    # A litigation status job spans the firm's matters and files to the firm's
    # library matter, so it names no matter on its card.
    "litigation": (
        "SELECT request_ref, state, reason, NULL AS matter_number, updated_at, attempt, id"
        " FROM litigation_jobs WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    # A records job (ADR 0102 amendment 4) is one matter's records for one
    # colleague; the ledger keys its id as job_id and its matter as matter_id.
    # A job whose reply waits for SMD's review (state ``review``) is carded as
    # held, with its reason, the moment it gets there: that card is SMD's
    # prompt to review, and the delivered or failed card that follows closes it
    # (the console's card kinds and job states, unchanged).
    "records": (
        "SELECT request_ref, CASE state WHEN 'review' THEN 'held' ELSE state END AS state,"
        " reason, matter_id AS matter_number, updated_at, attempt, job_id AS id"
        " FROM records_jobs WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
}
#: The same reads for a ledger older than the ``attempt`` column: attempt 1.
_JOB_SQL_NO_ATTEMPT = {
    lane: sql.replace(", attempt, ", ", 1 AS attempt, ", 1) for lane, sql in _JOB_SQL.items()
}


def _job_rows(conn: sqlite3.Connection, refs: list[str], horizon: str) -> dict[str, dict]:
    """``request_ref`` -> its job (lane, state, reason, matter, updated_at). A
    missing table is a lane this seat does not run, not an error."""
    wanted = set(refs)
    out: dict[str, dict] = {}
    if not wanted:
        return out
    for lane in JOB_LANES:
        try:
            rows = _lane_rows(conn, lane, horizon)
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                continue
            raise
        for ref, state, reason, matter, updated_at, attempt, job_class, job_id in rows:
            if ref not in wanted:
                continue
            out[str(ref)] = {
                "lane": lane,
                "state": state,
                "reason": reason,
                "matter": matter,
                "updated_at": updated_at,
                "attempt": attempt if isinstance(attempt, int) and attempt > 0 else 1,
                "id": job_id if isinstance(job_id, str) and _JOB_ID_RE.match(job_id) else None,
                "kind": request_card_kind.kind_of(lane, job_class),
            }
    return out


def _lane_rows(conn: sqlite3.Connection, lane: str, horizon: str) -> list:
    """One lane's job rows with their ``attempt`` and class, the id last. A
    ledger older than the class column has no class; one older than the
    attempt column (or a lane that never resumes) reads as attempt 1."""
    fallbacks = (_JOB_SQL[lane], _JOB_SQL_NO_ATTEMPT[lane])
    return request_card_kind.lane_rows(conn, lane, horizon, fallbacks)


#: The rows a lane-proof hold notes, one fixed statement per lane. A held job
#: is not claimed, so it is still submitted/queued (or failed, when the thing
#: held was the resume of a failed job).
_HOLD_SQL = {
    "demand": (
        "SELECT id, request_ref, reason, created_at, updated_at, matter_number FROM demand_jobs"
        " WHERE reason LIKE 'lane_unproven:%' AND state IN ('submitted', 'failed')"
    ),
    "drafting": (
        "SELECT id, request_ref, reason, created_at, updated_at, matter_number FROM drafting_jobs"
        " WHERE reason LIKE 'lane_unproven:%' AND state IN ('submitted', 'failed')"
    ),
    "medchron": (
        "SELECT id, request_ref, reason, created_at, updated_at, matter_number FROM medchron_jobs"
        " WHERE reason LIKE 'lane_unproven:%' AND state IN ('submitted', 'failed')"
    ),
    "litigation": (
        "SELECT id, request_ref, reason, created_at, updated_at, NULL AS matter_number FROM litigation_jobs"
        " WHERE reason LIKE 'lane_unproven:%' AND state IN ('queued', 'failed')"
    ),
    "negotiation": (
        "SELECT id, request_ref, reason, created_at, updated_at, NULL AS matter_number FROM negotiation_jobs"
        " WHERE reason LIKE 'lane_unproven:%' AND state IN ('queued', 'failed')"
    ),
    # workspace_broker/records_store.py HOLD_SQL, the same statement.
    "records": (
        "SELECT job_id, request_ref, reason, created_at, updated_at, matter_id FROM records_jobs"
        " WHERE reason LIKE 'lane_unproven:%' AND state IN ('queued', 'failed')"
    ),
}
_JOB_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


def _held_rows(conn: sqlite3.Connection) -> list[dict]:
    """Every job waiting on its lane's proof. A lane this seat does not run
    (no table, or a ledger older than the reason column) has none."""
    out: list[dict] = []
    for lane, sql in _HOLD_SQL.items():
        try:
            rows = conn.execute(sql).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc) or "no such column" in str(exc):
                continue
            raise
        for job_id, ref, reason, created, updated, matter in rows:
            key = lane_proofs.held_key(reason)
            if key and isinstance(job_id, str) and _JOB_ID_RE.match(job_id):
                out.append(
                    {
                        "lane": lane,
                        "id": job_id,
                        "ref": ref,
                        "key": key,
                        "created": created,
                        "updated": updated,
                        "matter": matter,
                    }
                )
    return out


def _base(req: dict) -> dict:
    """The fields every card about an indexed request carries: when, who, the
    subject, and (2026-10-27) the person's own words, so the card says what was
    asked rather than only its subject line."""
    received = datetime.fromtimestamp(float(req["received_at"]), tz=timezone.utc)
    return {
        "received_at": _iso(received),
        "who": _clip(req.get("sender"), 160) or "(unknown sender)",
        "subject": _clip(req.get("subject"), 200) or "(no subject)",
        "request_text": _clip(req.get("request_text"), _TEXT_MAX),
    }


def _lane_card(prefix: str, base: dict, lane: dict, event_at: datetime, matter: object) -> dict:
    received = _parse_ts(base["received_at"]) or event_at
    return {
        "card_key": f"{prefix}:lane_unproven:{lane['key']}",
        "kind": "lane_unproven",
        **base,
        "event_at": _iso(event_at),
        "minutes": _minutes(received, event_at),
        "reply_opening": None,
        "matter": _clip(matter, 60),
        "tools": [],
        "replies": 0,
        "refused": 0,
        "failed": 0,
        "job": None,
        "lane": lane,
    }


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hold_cards(
    requests: list[dict], conn: sqlite3.Connection, proofs, done: set[str], now: datetime
) -> list[dict]:
    """One card per held job: under its request when the request is indexed,
    else on its own (a scheduled run, or a request the index never saw)."""
    by_ref: dict[str, dict] = {}
    for req in requests:
        by_ref[str(req["vendor_message_id"])] = req
        if req.get("internet_message_id"):
            by_ref[str(req["internet_message_id"])] = req
    cards = []
    for h in _held_rows(conn):
        if proofs.is_proven(h["key"]):
            continue  # proven since; the daemon releases it on its next tick
        lane = {
            "key": h["key"],
            "job_lane": h["lane"],
            "held_job": h["id"],
            # why, and for a route SMD closed on purpose its why and when, so the card
            # says the work runner takes it (ss-console request-card-email ``forWorkRunner``).
            **proofs.card_why(h["key"]),
        }
        req = by_ref.get(str(h["ref"] or ""))
        if req is not None:
            prefix, base = _sha(str(req["vendor_message_id"])), _base(req)
        else:
            prefix = _sha(f"job:{h['id']}")
            base = {
                "received_at": _iso(_parse_ts(h["created"]) or now),
                "who": "(no indexed request: a scheduled run or an unindexed sender)",
                "subject": f"{h['key']} job {h['id']}",
            }
        card = _lane_card(prefix, base, lane, _parse_ts(h["updated"]) or now, h["matter"])
        if card["card_key"] not in done:
            cards.append(card)
    return cards


def _ended_before(skill: str, req: dict, sent: list, jobs: dict[str, dict], proofs) -> bool:
    """Whether this request's use of ``skill`` was over before the skill stopped
    being proven: its job ended (delivered, failed, held; a job SMD stopped and
    filed by hand ends failed), or its reply went out before the revocation's
    recorded time. The proof state is read NOW, so without this a revocation
    made every old request in the index whose session read the skill look like
    its first use (ashton-price 2026-12-07 and 2026-12-11: a delivered job's
    request paged "NEW KIND OF ASK, first use" days later)."""
    job = _job_of(req, jobs)
    if job is not None and job["state"] in JOB_TERMINAL:
        return True
    revoked_at = _parse_ts(proofs.closed.get(skill, {}).get("at"))
    replied_at = _parse_ts(sent[0]["ts"]) if sent else None
    return revoked_at is not None and replied_at is not None and replied_at < revoked_at


def _in_turn_cards(
    requests,
    sent_by_vid: dict,
    calls_by_session: dict,
    proofs,
    done: set[str],
    now,
    jobs: dict[str, dict] | None = None,
) -> list[dict]:
    """Once per seat per in-turn skill: the first request whose replying
    session read a skill procedure that is not proven, and whose use of it was
    not already over before it stopped being proven (:func:`_ended_before`).
    Skipped when the proven record could not be read (a page on every skill
    would be noise, not news)."""
    if proofs.problems:
        return []
    cards: dict[str, dict] = {}
    for req in requests:
        sent = sent_by_vid.get(str(req["vendor_message_id"]), [])
        session = sent[0]["session_id"] if sent and isinstance(sent[0]["session_id"], str) else ""
        for skill in sorted(
            {c.procedure for c in calls_by_session.get(session, []) if c.procedure}
        ):
            if not lane_proofs.KEY_RE.match(skill) or proofs.skill_proven(skill):
                continue
            if _ended_before(skill, req, sent, jobs or {}, proofs):
                continue
            lane = {"key": skill, "job_lane": None, "held_job": None, "why": proofs.why(skill)}
            card = _lane_card(
                _sha(f"lane:{skill}"), _base(req), lane, _parse_ts(sent[0]["ts"]) or now, None
            )
            if card["card_key"] not in done:
                cards.setdefault(card["card_key"], card)
    return list(cards.values())


def _tool_token(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    token = _TOOL_BAD_RE.sub("_", value.strip().lower())[:64]
    return token if _TOOL_TOKEN_RE.match(token) else None


def _action_class(tool: str) -> str:
    """The trust gate's action class for ``tool`` (``read``, ``internal_write``,
    ``external_send``...), or ``unmapped``: what the card groups the work by,
    so SMD reads what the Operator looked up apart from what it changed or
    sent. The static map only; a send's recipient axis is resolved per call at
    the gate and is not reconstructed here."""
    mapped = TOOL_ACTION_CLASS_MAP.get(tool)
    return mapped.value if mapped is not None else "unmapped"


def _reason_token(value: object) -> str | None:
    """The leading word of a job's reason, as a closed token. The free text after
    it (which can name a document) never leaves the seat."""
    if not isinstance(value, str):
        return None
    match = _REASON_HEAD_RE.match(value.strip().lower())
    return match.group(0)[:64] if match else None


def _clip(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()[:limit]
    return text or None


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------


def decide(
    requests: list[dict],
    audit_conn: sqlite3.Connection,
    done: set[str],
    now: datetime,
    done_at: dict[str, float] | None = None,
    proofs: lane_proofs.Proofs | None = None,
    openings: dict[str, str | None] | None = None,
    texts: dict[str, str | None] | None = None,
    name_of: Callable[[str], str | None] | None = None,
    indexed: frozenset[str] = frozenset(),
) -> list[dict]:
    """The cards due now, oldest event first, as wire-shaped dicts.

    ``indexed`` (:func:`shared.request_index.read_request_ids`) is every
    request id the index holds a row for, past the text window too; a reply
    to one of them is never carded as answering no request.

    ``texts`` (sent message id -> that reply's whole text,
    :func:`shared.request_index.read_reply_texts`) is what a ``followup`` card
    quotes in full. ``name_of`` maps an address to the firm's AUTHORED name for
    that person (``CustomerConfig.authored_person_name``, never the email's
    display name); every card's ``who_name`` comes from it, and None (or no
    authored user) sends no name rather than a guess.

    ``openings`` (sent message id -> that reply's opening,
    :func:`shared.request_index.read_reply_openings`) is both what a
    ``followup`` card quotes and which replies may be carded at all; None
    decides no ``followup`` cards.

    ``proofs`` (the seat's proven lanes, :func:`shared.lane_proofs.load`)
    turns on the lane_unproven cards; None decides the other kinds only.

    ``requests`` are :func:`shared.request_index.read_requests` rows; ``done``
    the card keys already landed; ``done_at`` (key -> when it landed) lets a
    legacy per-request ``job_done`` key cover the ending it was sent for, so a
    rollout re-sends nothing. Pure apart from the read-only queries on
    ``audit_conn``. Raises on a ledger it cannot read; the leg then sends
    nothing this tick rather than deciding "no reply" from a failed read.
    """
    from shared import heartbeat

    now = now.astimezone(timezone.utc)
    held = _hold_cards(requests, audit_conn, proofs, done, now) if proofs is not None else []
    horizon = _iso(now - LOOKBACK - timedelta(days=1))[:19]
    replies = _reply_rows(audit_conn, horizon)
    sent_by_vid: dict[str, list[dict]] = {}
    held_vids: set[str] = set()
    for row in replies:
        if row["action_type"] == "REPLY_SENT":
            if isinstance(row["in_reply_to"], str) and row["in_reply_to"]:
                sent_by_vid.setdefault(row["in_reply_to"], []).append(row)
        elif isinstance(row["message_id"], str) and row["message_id"]:
            # A hold queued for automatic release is still on its way; anything
            # else already reached SMD through the shortfall alert.
            if row["action_type"] == "REPLY_HELD" and row["hfr"] in (1, True):
                continue
            held_vids.add(row["message_id"])

    sessions = sorted(
        {
            str(sent[0]["session_id"])
            for sent in sent_by_vid.values()
            if isinstance(sent[0]["session_id"], str) and sent[0]["session_id"]
        }
    )
    calls_by_session = _session_calls(audit_conn, sessions, horizon)
    refs = sorted(
        {r["internet_message_id"] for r in requests if r.get("internet_message_id")}
        | {r["vendor_message_id"] for r in requests}
    )
    jobs = _job_rows(audit_conn, refs, horizon)

    cards: list[dict] = []
    for req in requests:
        vid = str(req["vendor_message_id"])
        received = datetime.fromtimestamp(float(req["received_at"]), tz=timezone.utc)
        base = _base(req)
        job = jobs.get(str(req.get("internet_message_id") or "")) or jobs.get(vid)
        sent = sent_by_vid.get(vid, [])

        if sent and card_key(vid, "replied") not in done:
            card = _replied_card(req, vid, base, sent, calls_by_session, now, heartbeat)
            if card is not None:
                cards.append(card)

        if (
            not sent
            and job is None
            and vid not in held_vids
            and now - received >= NO_REPLY_AFTER
            and card_key(vid, "no_reply") not in done
        ):
            cards.append(
                {
                    "card_key": card_key(vid, "no_reply"),
                    "kind": "no_reply",
                    **base,
                    "event_at": _iso(now),
                    "minutes": _minutes(received, now),
                    "reply_opening": None,
                    "matter": None,
                    "tools": [],
                    "replies": 0,
                    "refused": 0,
                    "failed": 0,
                    "job": None,
                }
            )

        if job is not None and job["state"] in JOB_TERMINAL:
            ended = _parse_ts(job["updated_at"]) or now
            key = job_done_key(vid, job["state"], job["attempt"])
            if key in done or _legacy_covers(vid, ended, done, done_at):
                continue
            cards.append(
                {
                    "card_key": key,
                    "kind": "job_done",
                    **base,
                    "event_at": _iso(ended),
                    "minutes": _minutes(received, ended),
                    "reply_opening": None,
                    "matter": _clip(job["matter"], 60),
                    "tools": [],
                    "replies": len(sent),
                    "refused": 0,
                    "failed": 0,
                    "job": _job_done_body(job),
                }
            )
    cards.extend(_held_reply_cards(requests, jobs, done))
    cards.extend(_followup_cards(requests, replies, done, done_at or {}, openings, texts, indexed))
    if proofs is not None:
        in_turn = _in_turn_cards(requests, sent_by_vid, calls_by_session, proofs, done, now, jobs)
        cards.extend(held + in_turn)
    cards.sort(key=lambda c: (c["event_at"], c["card_key"]))
    return _named(cards, name_of)


def _job_done_body(job: dict) -> dict:
    """A ``job_done`` card's ``job``: its lane, ending, reason token, and kind
    (its lane-proof key, ``shared.request_card_kind``; None when unknown)."""
    return {
        "lane": job["lane"],
        "state": job["state"],
        "reason": _reason_token(job["reason"]),
        "kind": job["kind"],
    }


def _named(cards: list[dict], name_of: Callable[[str], str | None] | None) -> list[dict]:
    """Each card's ``who_name``: the firm's authored name for ``who``, or None.

    One place, after every kind is decided, so no card kind can be built
    without it. A lookup that raises costs the name, never the card."""
    for card in cards:
        name = None
        if name_of is not None:
            try:
                name = name_of(card["who"])
            except Exception:  # noqa: BLE001 — a name is never worth a card
                logger.warning("request_cards: authored-name lookup failed", exc_info=True)
        card["who_name"] = _clip(name, 120)
    return cards


#: A replied card is decided only once its latest reply is :data:`QUIET` old,
#: so every reply it counted was sent at least that long before it landed. A
#: reply sent after (landing - this) was not counted. Half of QUIET leaves room
#: for a slow POST without ever reaching back to a counted reply.
_COUNTED_BEFORE = QUIET / 2


def _followup_cards(
    requests: list[dict],
    replies: list[dict],
    done: set[str],
    done_at: dict[str, float],
    openings: dict[str, str | None] | None,
    texts: dict[str, str | None] | None = None,
    indexed: frozenset[str] = frozenset(),
) -> list[dict]:
    """One card per reply SENT that no ``replied`` card counted (2026-10-26).

    A ``replied`` card counts the replies sent before it lands and is never
    sent again, so a reply the Operator sends LATER in the same request (a
    correction, a result, a second answer) reached the client and nobody at
    SMD. That is how a session told the Captain a requester had not been told
    something the Operator had told them in a second reply 50 minutes after
    its first. Two cases, both carded at once (the reply has already gone):

    * the reply answers an indexed request whose ``replied`` card has landed,
      and was sent after that card was decided;
    * the reply answers a message the index does not hold (a scheduled send, a
      reply to an older thread): no ``replied`` card will ever count it.

    A reply to an indexed request whose replied card has not landed is that
    card's to count, and so is one whose card landed before landing times were
    kept (no ``done_at``): never carded twice.

    ``indexed`` holds every request id the index still has a ROW for, text
    or not. A reply to one of those whose request is older than
    :data:`LOOKBACK` is not "no request on record": the request aged out of
    the text window before its reply did (2026-11-19: smd-guide mailed SMD
    "later reply, no request on record" for a reply sent two minutes after a
    request that had left the window two minutes earlier, seven days on).
    """
    if openings is None:
        return []
    by_vid = {str(r["vendor_message_id"]): r for r in requests}
    cards: list[dict] = []
    for row in replies:
        if row["action_type"] != "REPLY_SENT":
            continue
        sent_id = row.get("sent_message_id")
        if not isinstance(sent_id, str) or sent_id not in openings:
            # Only a reply the index recorded (every send since the replies
            # table shipped). Nothing is backfilled from the ledger, so the
            # rollout does not mail SMD a week of old replies at once.
            continue
        in_reply_to = row.get("in_reply_to")
        if not isinstance(in_reply_to, str) or not in_reply_to:
            in_reply_to = sent_id
        sent_at = _parse_ts(row["ts"])
        if sent_at is None:
            continue
        key = followup_key(in_reply_to, sent_id)
        if key in done:
            continue
        req = by_vid.get(in_reply_to)
        if req is not None:
            landed = done_at.get(card_key(in_reply_to, "replied"))
            if landed is None:
                continue
            if sent_at.timestamp() <= landed - _COUNTED_BEFORE.total_seconds():
                continue
            received = datetime.fromtimestamp(float(req["received_at"]), tz=timezone.utc)
            base = _base(req)
        else:
            if in_reply_to in indexed:
                # The request is still on record past the text window
                # (ROW_RETENTION_DAYS): its own cards went out when it was
                # live, and this reply is not a stray.
                continue
            received = sent_at
            base = {
                "received_at": _iso(sent_at),
                "who": _clip(row.get("recipient"), 160) or "(unknown recipient)",
                "subject": "(no request on record)",
                "request_text": None,
            }
        cards.append(
            {
                "card_key": key,
                "kind": "followup",
                **base,
                "event_at": _iso(sent_at),
                "minutes": _minutes(received, sent_at),
                "reply_opening": _clip((openings or {}).get(sent_id), 300),
                "reply_text": _clip((texts or {}).get(sent_id), _TEXT_MAX),
                "matter": _clip(row.get("matter_ref"), 60),
                "tools": [],
                "replies": 1,
                "refused": 0,
                "failed": 0,
                "could_not": _could_not([row]),
                "job": None,
            }
        )
    return cards


def _job_of(req: dict, jobs: dict[str, dict]) -> dict | None:
    return jobs.get(str(req.get("internet_message_id") or "")) or jobs.get(
        str(req["vendor_message_id"])
    )


def _held_reply_cards(requests: list[dict], jobs: dict[str, dict], done: set[str]) -> list[dict]:
    """One card per message a person wrote in the thread of a request whose job
    is HELD, at once (no quiet wait: SMD is the one who has to act). The
    thread is the provider's conversation id, recorded at intake; the request
    whose job it is about is the earliest message in that thread with a job.
    The message that queued the job is not a follow-up to itself."""
    by_thread: dict[str, list[dict]] = {}
    for req in requests:
        thread = req.get("thread_ref")
        if isinstance(thread, str) and thread:
            by_thread.setdefault(thread, []).append(req)
    cards: list[dict] = []
    for members in by_thread.values():
        members.sort(key=lambda r: float(r["received_at"]))
        origin = next((r for r in members if _job_of(r, jobs) is not None), None)
        if origin is None:
            continue
        job = _job_of(origin, jobs)
        if job is None or job["state"] != "held":
            continue
        asked = datetime.fromtimestamp(float(origin["received_at"]), tz=timezone.utc)
        for req in members:
            if req is origin or float(req["received_at"]) <= float(origin["received_at"]):
                continue
            vid = str(req["vendor_message_id"])
            key = card_key(vid, "held_reply")
            if key in done:
                continue
            wrote = datetime.fromtimestamp(float(req["received_at"]), tz=timezone.utc)
            cards.append(
                {
                    "card_key": key,
                    "kind": "held_reply",
                    **_base(req),
                    "event_at": _iso(wrote),
                    "minutes": _minutes(asked, wrote),
                    "reply_opening": None,
                    "request_opening": _clip(req.get("request_opening"), 300),
                    "matter": _clip(job["matter"], 60),
                    "tools": [],
                    "replies": 0,
                    "refused": 0,
                    "failed": 0,
                    "job": {
                        "lane": job["lane"],
                        "state": "held",
                        "reason": _reason_token(job["reason"]),
                        "id": job.get("id"),
                    },
                }
            )
    return cards


def _legacy_covers(
    vid: str, ended: datetime, done: set[str], done_at: dict[str, float] | None
) -> bool:
    """A card sent under the old per-request key covers the ending that
    happened before it landed; a later ending (a resume) is not covered.
    Without a landing time, the legacy key covers everything (never re-send)."""
    legacy = card_key(vid, "job_done")
    if legacy not in done:
        return False
    landed = (done_at or {}).get(legacy)
    if landed is None:
        return True
    return ended.timestamp() <= float(landed)


def _replied_card(req, vid, base, sent, calls_by_session, now, heartbeat) -> dict | None:
    """The replied card, or None while the reply or its session is not yet quiet."""
    first = sent[0]
    first_at = _parse_ts(first["ts"])
    if first_at is None or now - first_at < QUIET:
        return None
    session = first["session_id"] if isinstance(first["session_id"], str) else ""
    calls = calls_by_session.get(session, []) if session else []
    latest = max(
        [t for t in (_parse_ts(c.ts) for c in calls) if t is not None]
        + [t for t in (_parse_ts(s["ts"]) for s in sent) if t is not None]
    )
    if now - latest < QUIET:
        return None
    tools: list[str] = []
    counts: dict[str, int] = {}
    refused = failed = 0
    for index, call in enumerate(calls):
        token = _tool_token(call.tool)
        if token and token not in tools and len(tools) < _MAX_TOOLS:
            tools.append(token)
        if token in tools:
            counts[token] = counts.get(token, 0) + 1
        verdict = heartbeat._classify_call(call, calls, index)
        if verdict is None:
            continue
        if verdict[0] == "not_allowed":
            refused += 1
        else:
            failed += 1
    received = datetime.fromtimestamp(float(req["received_at"]), tz=timezone.utc)
    matter = next((s["matter_ref"] for s in sent if s["matter_ref"]), None)
    return {
        "card_key": card_key(vid, "replied"),
        "kind": "replied",
        **base,
        "event_at": _iso(first_at),
        "minutes": _minutes(received, first_at),
        "reply_opening": _clip(req.get("reply_opening"), 300),
        "reply_text": _clip(req.get("reply_text"), _TEXT_MAX),
        "matter": _clip(matter, 60),
        "tools": tools,
        "actions": [
            {"tool": t, "class": _action_class(t), "count": counts.get(t, 1)} for t in tools
        ],
        "replies": len(sent),
        "refused": refused,
        "failed": failed,
        "could_not": _could_not(sent),
        "job": None,
    }


# ---------------------------------------------------------------------------
# The leg
# ---------------------------------------------------------------------------


def _authored_names() -> Callable[[str], str | None] | None:
    """The seat's ``users[].full_name`` lookup, read fresh each tick (ADR 0044),
    or None when the config cannot be read: the cards then carry no names,
    never a guessed one. Logged as a warning, because an unreadable config is
    already paged by everything else that reads it."""
    try:
        from shared.customer_config import CustomerConfig

        return CustomerConfig.from_volume().authored_person_name
    except Exception:  # noqa: BLE001 — a name is never worth the leg
        logger.warning("request_cards: cannot read the seat's authored names", exc_info=True)
        return None


#: The card fields that carry a person's or the Operator's words, or a matter.
#: A seat that authors ``escalation.request_card_text: false`` posts none of
#: them: the card says who and what happened, never what was said.
TEXT_FIELDS: tuple[str, ...] = (
    "request_text",
    "request_opening",
    "reply_opening",
    "reply_text",
    "matter",
)
#: The subject a text-withheld card carries instead of the request's own.
WITHHELD_SUBJECT = "(words not sent by this seat)"
#: Subjects the seat writes itself, which carry no one's words and are kept.
_SEAT_SUBJECTS = frozenset({"(no request on record)", "(no subject)"})


def cards_carry_text(raw_config: object) -> bool:
    """False only when the seat authors ``escalation.request_card_text: false``.
    Anything else, an unreadable config included, is today's behaviour."""
    if not isinstance(raw_config, dict):
        return True
    block = raw_config.get("escalation")
    return not (isinstance(block, dict) and block.get("request_card_text") is False)


def withhold_text(card: dict) -> dict:
    """``card`` with every word field emptied and ``text_withheld`` set. The
    sender, the outcome, the counts and the keys stay."""
    out = dict(card)
    for key in TEXT_FIELDS:
        if key in out:
            out[key] = None
    if out.get("subject") not in _SEAT_SUBJECTS:
        out["subject"] = WITHHELD_SUBJECT
    out["text_withheld"] = True
    return out


def _seat_carries_text() -> bool:
    try:
        from shared.customer_config import CustomerConfig

        return cards_carry_text(CustomerConfig.from_volume().raw)
    except Exception:  # noqa: BLE001 - unreadable keeps today's cards
        return True


def send_due_cards(
    *,
    slug: str,
    key: str,
    url: str,
    audit_db_path: str | None,
    post_fn: Callable[..., int],
    store: CardStore | None = None,
    requests_db_path: str | None = None,
    now_fn: Callable[[], float] = time.time,
    monotonic_fn: Callable[[], float] = time.monotonic,
    proofs_dir: str | None = None,
    name_of: Callable[[str], str | None] | None = None,
    hand_over: Callable[[str], bool] | None = None,
) -> int:
    """POST every due card, within the per-tick bounds. Returns how many landed.
    A due ``no_reply`` card is first offered to ``hand_over`` (:func:`_hand_over_no_replies`).

    ``post_fn(url, headers, body, timeout)`` returns the HTTP status. A card is
    done on any 200; anything else (or a raise) leaves it for the next tick
    until :data:`RETRY_FOR` after its first attempt. Never raises.
    """
    landed = 0
    try:
        now_s = now_fn()
        now = datetime.fromtimestamp(now_s, tz=timezone.utc)
        since = now_s - LOOKBACK.total_seconds()
        requests = request_index.read_requests(since, path=requests_db_path)
        # No early return on an empty index: a held scheduled run still pages.
        try:
            openings: dict[str, str | None] | None = request_index.read_reply_openings(
                since, path=requests_db_path
            )
        except Exception:  # noqa: BLE001 — "could not look" decides no follow-ups, never "none"
            logger.error("request_cards: cannot read the reply openings", exc_info=True)
            openings = None
        try:
            texts: dict[str, str | None] | None = request_index.read_reply_texts(
                since, path=requests_db_path
            )
        except Exception:  # noqa: BLE001 — a follow-up card without its text is still a card
            logger.warning("request_cards: cannot read the reply texts", exc_info=True)
            texts = None
        proofs = lane_proofs.load(proofs_dir)
        if not audit_db_path or not os.path.exists(audit_db_path):
            # Without the ledger "no reply" cannot be told from "could not look".
            return 0
        store = store or CardStore()
        state = store.load()
        landed_at = {
            k: done_at for k, (_first, _n, done_at) in state.items() if done_at is not None
        }
        done = set(landed_at)
        conn = sqlite3.connect(f"file:{audit_db_path}?mode=ro", uri=True, timeout=5)
        try:
            conn.execute("PRAGMA busy_timeout=2000")
            cards = decide(
                requests,
                conn,
                done,
                now,
                done_at=landed_at,
                proofs=proofs,
                openings=openings,
                texts=texts,
                name_of=name_of if name_of is not None else _authored_names(),
                indexed=request_index.read_request_ids(path=requests_db_path),
            )
        finally:
            conn.close()
        if not _seat_carries_text():
            cards = [withhold_text(card) for card in cards]
        cards = _hand_over_no_replies(cards, requests, hand_over, store, (now_s, monotonic_fn))
        started = monotonic_fn()
        sent_this_tick = 0
        for card in cards:
            if sent_this_tick >= MAX_CARDS_PER_TICK:
                break
            if monotonic_fn() - started >= TICK_BUDGET_SECONDS:
                break
            first = state.get(card["card_key"], (None, 0, None))[0]
            if first is not None and now_s - first >= RETRY_FOR.total_seconds():
                store.mark_done(card["card_key"], now_s)
                logger.error(
                    "request_cards: a %s card did not reach the console in %d hours; "
                    "giving up on it (key %s)",
                    card["kind"],
                    int(RETRY_FOR.total_seconds() // 3600),
                    card["card_key"][:16],
                )
                continue
            store.note_attempt(card["card_key"], now_s)
            sent_this_tick += 1
            body = json.dumps(card).encode("utf-8")
            try:
                status = post_fn(url, _headers(key, slug, body), body, POST_TIMEOUT_SECONDS)
            except Exception as exc:  # noqa: BLE001 — one bad POST never stops the leg
                logger.warning("request_cards: card POST failed: %s", exc)
                continue
            if status == 200:
                store.mark_done(card["card_key"], now_s)
                landed += 1
            else:
                logger.warning(
                    "request_cards: console returned %d for a %s card", status, card["kind"]
                )
        store.prune(now_s)
    except Exception:  # noqa: BLE001 — the leg must never take the ticker down
        logger.error("request_cards: leg failed", exc_info=True)
    return landed


def _headers(key: str, slug: str, body: bytes) -> dict[str, str]:
    """The card POST's headers: the heartbeat's own bearer and tenant."""
    return {
        "Authorization": f"Bearer {key}",
        "X-Tenant-Slug": slug,
        "Content-Type": "application/json",
        "Content-Length": str(len(body)),
    }


def _hand_over_no_replies(
    cards: list[dict],
    requests: list[dict],
    hand_over: Callable[[str], bool] | None,
    store: CardStore,
    clock: tuple[float, Callable[[], float]],
) -> list[dict]:
    """``cards`` less each ``no_reply`` card whose request is now the firm's workspace's.

    Each due ``no_reply`` card's request (by its internet message id) is offered
    to ``hand_over`` (default :func:`shared.smd_owed.hand_over_no_reply`, the
    broker's ``no_reply`` hand-over). Handed over, the card is marked done and
    not POSTed: the workspace answers it, and SMD hears only if it cannot. Not
    handed over (the reason off, no broker, no message id, a refusal or a
    raise), the alarm goes to SMD as before. Offers stop at half the tick's
    budget (a slow broker): the cards left go to SMD as alarms."""
    now_s, monotonic_fn = clock
    started = monotonic_fn()
    if hand_over is None:
        from shared import smd_owed

        hand_over = smd_owed.hand_over_no_reply
    ref_of = {
        card_key(str(r["vendor_message_id"]), "no_reply"): str(r.get("internet_message_id") or "")
        for r in requests
    }
    out = []
    for card in cards:
        in_time = monotonic_fn() - started < TICK_BUDGET_SECONDS / 2
        ref = ref_of.get(card["card_key"], "") if card["kind"] == "no_reply" and in_time else ""
        try:
            handed = bool(ref) and hand_over(ref) is True
        except Exception:  # noqa: BLE001 - a failed hand-over sends SMD the alarm instead
            logger.warning("request_cards: the no-reply hand-over failed", exc_info=True)
            handed = False
        if handed:
            store.mark_done(card["card_key"], now_s)
        else:
            out.append(card)
    return out


__all__ = [
    "CARD_PATH",
    "TEXT_FIELDS",
    "WITHHELD_SUBJECT",
    "cards_carry_text",
    "withhold_text",
    "CardStore",
    "MAX_CARDS_PER_TICK",
    "NO_REPLY_AFTER",
    "QUIET",
    "RETRY_FOR",
    "card_key",
    "card_url",
    "cards_db_path",
    "decide",
    "job_done_key",
    "send_due_cards",
]
