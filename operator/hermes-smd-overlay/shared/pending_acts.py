"""Pending-act approval register: the commitment half of read-back-and-confirm.

WHAT THIS IS FOR (ss-console operator-own-matter, 2026-08-21). A COMMITMENT
tool call never fires on the Operator's own initiative. Until now the only
current-turn approval the seat could obtain was for a SEND, over Telegram
(:mod:`shared.pending_send`), so a commitment on an email seat was simply
unreachable and the Operator's reply told the firm to go do the thing by hand.
The firm's administrators direct their employee, and an administrator's written
instruction is authority they already hold. This register is the in-process half
of turning that instruction into an approval:

* the trust gate withholds the commitment, asks the broker to mint a proposal,
  and records the read-back sentence here (:meth:`note_proposed`);
* the administrator answers "yes, create it" by email, and the establishment
  plugin, which is the one seam that sees the message and the verified sender
  together, records the confirmation here (:meth:`mark_confirmed`);
* the trust gate replays the STORED payload over the live arguments on the next
  call of that tool, so what executes is the act the administrator read, not
  whatever the model composed the second time.

THE INVARIANTS, and why each exists:

- **Session-keyed, unlike PENDING_SEND.** An act is confirmed by a reply INSIDE a
  conversation, so the approval belongs to that conversation and must not leak
  into another one running on the same Machine.
- **One question at a time, and it is never superseded.** :meth:`note_proposed`
  refuses while an act is open here: what the firm was asked about is not
  something a later proposal may quietly replace. One email may still AGREE to
  several acts put to it: each is an approval of its own, taken at the broker
  right before its own call, and the calls run one at a time.
- **Stored-payload replay.** :meth:`peek_confirmed` hands back a deep copy of
  the payload captured at proposal time. Re-composition drift, a changed matter
  number, an added field: none of it can change what executes.
- **Spent when its call starts, not when it is agreed.** :meth:`take_in_flight`
  ends the approval and keeps the act for :meth:`finish`, whose caller tells the
  broker how the run ended.
- **A question expires here in ten minutes; an agreed act lasts its turn.** The
  broker row is the durable memory. An agreed act that was never taken at the
  broker is still open there, so the end of the turn hands it over
  (:meth:`put_uncalled_again`): SMD hears, and the person is asked again.

ONE HOME FOR WHAT A REPLY MAY ASK ABOUT A HELD ACT. Besides the act this session
proposed, a turn can put an open act to a person again, or ask which of several
they mean (:meth:`ask_again`). The check that the act's own sentence is in the
reply (:meth:`owed`) and the check that a firm is never asked a question
(:meth:`act_questions`, read by ``shared.firm_question``) both read this
register, so what one requires the other allows.
"""

from __future__ import annotations

import copy
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any

#: Ten minutes. See the module docstring: the broker row is the durable memory.
_DEFAULT_TTL_SECONDS: float = 600.0

#: Bound on tracked sessions, FIFO by recency. Same posture as the establishment
#: plugin's read-back bound: an unbounded per-session dict in a long-lived
#: gateway process is a leak.
_MAX_SESSIONS = 64

#: Mirrors ``plugins/hermes-smd-establishment._FAILED_STATUSES`` and
#: ``plugins/hermes-smd-reply/relay.py``. Copied rather than imported because
#: hyphenated plugin directories are not importable module paths; the three must
#: move together.
_FAILED_STATUSES: frozenset[str] = frozenset(
    {"error", "errored", "failed", "failure", "refused", "blocked", "denied"}
)


def tool_call_failed(status: Any, error_type: Any) -> bool:
    """True when a tool call POSITIVELY reported that it failed.

    Positive detection, deliberately: an allow-list of success words would
    silently start committing failed acts the day Hermes renames its status
    vocabulary, and a commitment committed on a failure is a broker row claiming
    the firm's system of record holds something it does not.
    """
    if isinstance(status, str) and status.strip().lower() in _FAILED_STATUSES:
        return True
    return isinstance(error_type, str) and error_type.strip().lower() not in ("", "none", "null")


@dataclass(frozen=True)
class ConfirmedAct:
    """One commitment an administrator confirmed, with who confirmed it and where.

    ``payload`` is the AUTHORED block the broker minted the proposal from, never
    the model's arguments. ``confirmed_message_id`` is the inbound message the
    answer arrived on, which is what makes the audit row joinable back to
    something a person actually wrote.
    """

    proposal_id: str
    tool: str
    payload: dict[str, Any]
    instructed_by: str
    confirmed_by: str
    confirmed_message_id: str
    confirmed_at: float
    line: str = ""  #: the sentence they agreed to, under its tag
    run_id: str = ""  #: the broker's id for the run, once its call may start


@dataclass
class PendingAct:
    """The one act this session put to a person, or (``again``) the sentence put to them again."""

    proposal_id: str
    tool: str
    readback: str
    created_at: float
    delivered: bool = False

    @property
    def again(self) -> bool:
        """Put to the person again on this turn (:meth:`PendingActRegister.undelivered`), not proposed on it."""
        return not self.tool


@dataclass
class _Agreed:
    """The acts one email agreed to. ``stopped`` were not done: SMD hears of them."""

    waiting: list[ConfirmedAct] = field(default_factory=list)
    running: ConfirmedAct | None = None
    stopped: list[ConfirmedAct] = field(default_factory=list)


#: The one question a reply may ask when several acts are open and their email does not say which.
WHICH_QUESTION = "Which one do you mean?"


@dataclass
class AskedAct:
    """A sentence about a held act that this turn's reply may ask. ``owed``: it must carry it, word for word."""

    line: str
    owed: bool


@dataclass
class PendingActRegister:
    """The act each session put to a person, and the acts its email agreed to."""

    ttl_seconds: float = _DEFAULT_TTL_SECONDS
    max_sessions: int = _MAX_SESSIONS
    _records: OrderedDict[str, PendingAct] = field(default_factory=OrderedDict)
    _asked: OrderedDict[str, list[AskedAct]] = field(default_factory=OrderedDict)
    _agreed: OrderedDict[str, _Agreed] = field(default_factory=OrderedDict)

    # -- time ---------------------------------------------------------------
    def _now(self) -> float:
        return time.time()

    def _live(self, session_id: Any) -> PendingAct | None:
        """The session's record if it exists and has not expired, else None.

        Expiry is evaluated on read rather than swept on a timer: this process
        has no scheduler, and a record nobody reads costs nothing.
        """
        if not isinstance(session_id, str) or not session_id:
            return None
        rec = self._records.get(session_id)
        if rec is None:
            return None
        if (self._now() - rec.created_at) > self.ttl_seconds:
            self._records.pop(session_id)
            return None
        self._records.move_to_end(session_id)
        return rec

    def _keep(self, store: OrderedDict[str, Any], session_id: str) -> None:
        store.move_to_end(session_id)
        while len(store) > self.max_sessions:
            store.popitem(last=False)

    # -- propose (trust gate, on await_approval) ----------------------------
    def has_open(self, session_id: Any) -> bool:
        """True when this session has an act put to a person, or agreed to and not yet done.

        The cross-register invariant reads this before proposing: one thing at a
        time is what makes "yes" unambiguous.
        """
        return self._live(session_id) is not None or str(session_id) in self._agreed

    def note_proposed(self, session_id: Any, proposal_id: str, tool: str, readback: str) -> bool:
        """Record a proposed act. Refuses (returns False) while one is open.

        Never supersedes. An act the administrator has already been asked about
        stays the one they are answering; replacing it would mean their "yes"
        lands on a sentence they were never shown.
        """
        if not isinstance(session_id, str) or not session_id:
            return False
        if not proposal_id or not tool or not readback:
            return False
        if self.has_open(session_id):
            return False
        self._records[session_id] = PendingAct(
            proposal_id=str(proposal_id),
            tool=str(tool),
            readback=str(readback),
            created_at=self._now(),
        )
        self._keep(self._records, session_id)
        for asked in self._asked.get(session_id, []):
            asked.owed = False  # what they are asked now is this
        return True

    def proposed(self, session_id: Any) -> list[str]:
        """Read-back sentences this session still owes the person, verbatim.

        The establishment plugin's send gate unions this with its own rule
        read-backs: a reply that follows a proposal has to carry the sentence the
        broker rendered, or the person is confirming something they never saw.
        """
        rec = self._live(session_id)
        if rec is None or rec.delivered:
            return []
        return [rec.readback]

    def mark_delivered(self, session_id: Any, readback: str) -> bool:
        """Note that the relay transmitted the read-back, so it is no longer owed."""
        for asked in self._asked.get(str(session_id), []):
            if asked.owed and asked.line == readback:
                asked.owed = False
                return True
        rec = self._live(session_id)
        if rec is None or rec.readback != readback:
            return False
        rec.delivered = True
        return True

    # -- ask again (establishment pre_llm_call) ------------------------------
    def begin_turn(self, session_id: Any) -> None:
        """A new email: only a sentence still owed carries over from the last one, never a yes."""
        self._agreed.pop(str(session_id), None)
        kept = [a for a in self._asked.pop(str(session_id), []) if a.owed]
        if kept:
            self._asked[str(session_id)] = kept

    def ask_again(self, session_id: Any, *lines: str, owed: bool = False) -> None:
        """This turn's reply may ask each of ``lines``; with ``owed`` it must carry them."""
        if not isinstance(session_id, str) or not session_id:
            return
        asked = self._asked.setdefault(session_id, [])
        for line in lines:
            known = next((a for a in asked if a.line == line), None)
            if known is not None:
                known.owed = known.owed or owed
            elif line:
                asked.append(AskedAct(line, owed))
        self._keep(self._asked, session_id)

    def owed(self, session_id: Any) -> list[str]:
        """Every act sentence the next reply must carry one of: asked again, then proposed."""
        again = [a.line for a in self._asked.get(str(session_id), []) if a.owed]
        return again + self.proposed(session_id)

    def undelivered(self, session_id: Any) -> PendingAct | None:
        """What the end of this turn must see delivered: an act asked again and not sent, else the session's own."""
        line = next((a.line for a in self._asked.get(str(session_id), []) if a.owed), None)
        if line is None:
            return self.peek(session_id)
        tag = line.partition("]")[0].rpartition(" ")[2]
        return PendingAct(tag, "", line, self._now())

    def act_questions(self, session_id: Any) -> list[str]:
        """Every sentence about a held act this turn's reply may ask, sent or not: a reply that carried one can
        still be held for something else and written again."""
        pending = self.peek(session_id)
        lines = [a.line for a in self._asked.get(str(session_id), [])]
        proposed = getattr(pending, "readback", "") or ""
        return lines + ([proposed] if proposed and proposed not in lines else [])

    # -- confirm (establishment pre_llm_call, the admin's own words) --------
    def mark_confirmed(self, session_id: Any, act: ConfirmedAct) -> bool:
        """Attach the administrator's confirmation to an act, and refuse to invent one.

        Two cases, and the difference is which turn is speaking:

        * this session proposed the act and is now hearing the answer. The id and
          the tool must match what it proposed, because the seat decides what was
          confirmed from what it asked, never from an id quoted at it;
        * the answer arrives on a LATER turn, which is the ordinary case: the
          administrator reads the read-back in their mail client and replies, and
          that reply is a fresh inbound with its own session. There is nothing in
          process to match against, so the record is ADOPTED from the caller.

        Adoption is safe because of where the caller's row comes from. Only the
        trust gate can mint an act row, only on an authenticated turn an
        administrator opened, and only from the block the firm authored in the
        root-owned customer.yaml, which the broker re-reads and re-checks. The
        caller has just re-fetched that row from the broker and verified that the
        person answering is an administrator. Nothing here is the model's word.
        """
        if not isinstance(session_id, str) or not session_id:
            return False
        if not act.proposal_id or not act.tool:
            return False
        rec = self._live(session_id)
        if rec is not None and (rec.proposal_id, rec.tool) != (act.proposal_id, act.tool):
            return False
        agreed = self._agreed.setdefault(session_id, _Agreed())
        if act.proposal_id in {a.proposal_id for a in agreed.waiting}:
            return False
        self._records.pop(session_id, None)
        agreed.waiting.append(copy.deepcopy(act))
        self._keep(self._agreed, session_id)
        return True

    # -- replay / consume (trust gate, on the re-invoked call) --------------
    def peek_confirmed(self, session_id: Any, tool: str = "") -> ConfirmedAct | None:
        """The next agreed act for THIS tool (any tool when none is named), without consuming it, or None.

        Tool-bound: a confirmation of one commitment never authorizes a
        different one, however similar the call looks. None while another act's
        call is running: its outcome has to land on its own row.
        """
        agreed = self._agreed.get(str(session_id))
        if agreed is None or agreed.running is not None:
            return None
        return copy.deepcopy(next((a for a in agreed.waiting if tool in ("", a.tool)), None))

    def take_in_flight(self, session_id: Any, tool: str, run_id: str = "") -> ConfirmedAct | None:
        """Spend the approval: the broker gave the act to this call as ``run_id``, and the call starts now.

        A second call of the same tool on the same turn is withheld again, unless they agreed to a second act.
        """
        act = self.peek_confirmed(session_id, tool)
        if act is None:
            return None
        agreed = self._agreed[session_id]
        agreed.waiting = [a for a in agreed.waiting if a.proposal_id != act.proposal_id]
        agreed.running = replace(act, run_id=run_id)
        return agreed.running

    def set_aside(self, session_id: Any, proposal_id: str, *, ended: bool = False) -> None:
        """An agreed act whose call was refused before it ran, so the next one can be tried. ``ended``: the broker
        says it is over (declined, lapsed, taken by another yes), so nothing is left to tell anyone."""
        agreed = self._agreed.get(str(session_id))
        found = [a for a in agreed.waiting if a.proposal_id == proposal_id] if agreed else []
        if agreed is None or not found:
            return
        agreed.waiting.remove(found[0])
        agreed.stopped += [] if ended else found
        self._forget_if_empty(session_id)

    def running(self, session_id: Any, tool: str) -> ConfirmedAct | None:
        """The act whose call of ``tool`` is running, or has just returned and is not finished yet."""
        agreed = self._agreed.get(str(session_id))
        act = agreed.running if agreed is not None else None
        return act if act is not None and act.tool == tool else None

    def finish(self, session_id: Any, tool: str, *, not_done: bool = False) -> ConfirmedAct | None:
        """The act whose call just returned, for its outcome to be recorded, or None. Once."""
        act = self.running(session_id, tool)
        if act is None:
            return None
        agreed = self._agreed[str(session_id)]
        agreed.running = None
        agreed.stopped += [act] if not_done else []
        self._forget_if_empty(session_id)
        return act

    def _forget_if_empty(self, session_id: str) -> None:
        if self._agreed[session_id] == _Agreed():
            del self._agreed[session_id]

    def put_uncalled_again(self, session_id: Any) -> list[ConfirmedAct]:
        """The turn is over: the agreed acts that never ran, for SMD to hear about. The ones no call was made for
        are put to the person again, in one message, in place of a reply that may call them done."""
        agreed = self._agreed.get(str(session_id))
        if agreed is None:
            return []
        waiting, stopped = agreed.waiting, agreed.stopped
        agreed.waiting, agreed.stopped = [], []
        self._forget_if_empty(session_id)
        if lines := [a.line for a in waiting if a.line]:
            owed = [a for a in self._asked.get(str(session_id), []) if a.owed]
            for asked in owed:
                asked.owed = False
            self.ask_again(session_id, "\n\n".join([a.line for a in owed] + lines), owed=True)
        return waiting + stopped

    # -- introspection / lifecycle -----------------------------------------
    def peek(self, session_id: Any) -> PendingAct | None:
        """The act this session put to a person and has no answer to."""
        return self._live(session_id)

    def clear(self, session_id: Any = None) -> None:
        """Drop one session's record, or every record when called with no id."""
        for store in (self._records, self._agreed, self._asked):
            if session_id is None:
                store.clear()
            else:
                store.pop(str(session_id), None)


#: Process-wide register, keyed by session. The trust gate proposes, replays and
#: consumes; the establishment plugin confirms. Both import THIS instance.
PENDING_ACTS = PendingActRegister()

__all__ = [
    "PENDING_ACTS",
    "WHICH_QUESTION",
    "AskedAct",
    "ConfirmedAct",
    "PendingAct",
    "PendingActRegister",
    "tool_call_failed",
]
