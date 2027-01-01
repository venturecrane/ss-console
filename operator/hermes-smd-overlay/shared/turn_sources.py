"""Which task's completion wake opened a turn, recorded from the gateway's own facts.

Moved here from ``plugins/hermes-smd-reply/binding.py`` (ss-console participant
fence, 2026-10-07) so every plugin can ask it: the reply binding uses it to pin a
wake to its own task, and the trust plugin's send paths use it as the wake's
participant-fence ANCHOR (``shared.send_anchor``). Plugin directories are not
importable, ``shared`` is; nothing about the record changed in the move.

A runner's wake names its task in its first line: "... for demand task
<ULID>." (demand-letter-drafter), "... for drafting task <ULID>." (document-
drafter), "... for chronology task <ULID>." (medical-chronology-maintainer) or
"... for litigation task <ULID>." (the litigation-status skill) or "... for
negotiation task <ULID>." (the negotiation-watch skill; the id is a notice's,
one wake per new offer, or a failed task's) or "... for note task <ULID>." (the
smd-note skill, removed 2026-12-12: a note is now sent by the broker itself, ss-console note_send.py, sent
as a reply in the requesting colleague's own thread, or, when its wake carries
"Trigger: scheduled.", as ONE new message the broker addresses). The earliest
mention decides the kind. It is recorded at ``pre_llm_call`` from the gateway's
sender id (``webhook:handoff``), never from anything the model writes.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from typing import Any

from shared import work_kinds
from shared.cron_attribution import parse_cron_session

#: The sender id the gateway gives a ``/webhooks/handoff`` turn (the route, as
#: ``webhook:agentmail`` is for mail): a task's completion wake.
HANDOFF_SENDER = "webhook:handoff"
#: The wake word -> the broker's task kind (ss-console reply_binding.KINDS, and
#: the participant fence's task anchor kinds), from operator/contracts/work-kinds.yaml.
TASK_KIND = dict(work_kinds.WAKE_WORD_TASK_KIND)
#: A wake kept by a release that says "task" may be sent again by this one.
WAKE_TASK = re.compile(rf"\b({'|'.join(TASK_KIND)}) (?:job|task) ([0-9A-HJKMNP-TV-Z]{{26}})\b")
TASK_KINDS = frozenset(TASK_KIND.values())
#: The kinds whose wake may be a SCHEDULED run's (no request email): a
#: litigation list the calendar ran, a negotiation notice, a NEW-MESSAGE
#: SMD note (no colleague's email to answer; the broker binds it
#: ``mode: new_message`` and sets its recipient and subject), and the Case
#: File Manager's weekday re-check and monthly full read.
SCHEDULED_KINDS = frozenset(work_kinds.SCHEDULED_TASK_KINDS)
#: A litigation, negotiation or note wake's trigger line (ss-console
#: litigation_work_kind.py / negotiation_work_kind.py, code-authored; the note kind is removed):
#: "Trigger: scheduled." Read only from a wake the gateway delivered on the
#: handoff route, like the task id itself. A negotiation wake is always
#: scheduled; a reply-mode note's wake carries no trigger line and so is not.
WAKE_TRIGGER = re.compile(r"^Trigger: (request|scheduled)\.?\s*$", re.MULTILINE)
#: A chronology wake's redo line (ss-console ``tasks/medchron/work_kind.py``
#: ``_compose_wake``, code-authored): the task is SMD's redo of a delivered
#: chronology, whose reply the seat sends in code (hermes-smd-reply
#: ``task_reply.owed``, used when the broker's row cannot be read).
WAKE_REDO = re.compile(r"^Redo: yes\.?\s*$", re.MULTILINE)


class TurnSources:
    """session id -> the handoff wake that opened it, with the task it names: the
    kind (``demand_job`` / ``drafting_job`` / ``medchron_job`` /
    ``litigation_job`` / ``negotiation_job`` / ``note_job``) and id, or ("", ""). Cron turns need no record: the
    scheduler stamps them in the session id itself."""

    def __init__(self, max_sessions: int = 256) -> None:
        self._max = max_sessions
        self._handoff: OrderedDict[str, tuple[str, str]] = OrderedDict()
        #: Sessions opened by a SCHEDULED wake (litigation, negotiation, or a
        #: new-message note).
        self._scheduled: set[str] = set()
        #: Chronology sessions whose wake said "Redo: yes."
        self._redo: set[str] = set()
        self._lock = threading.Lock()

    def note(self, session_id: str, sender_id: Any, user_message: Any) -> None:
        if not session_id or sender_id != HANDOFF_SENDER:
            return
        text = user_message if isinstance(user_message, str) else ""
        found = WAKE_TASK.search(text)
        kind = TASK_KIND[found.group(1)] if found else ""
        trigger = WAKE_TRIGGER.search(text) if kind in SCHEDULED_KINDS else None
        scheduled = bool(trigger and trigger.group(1) == "scheduled")
        redo = kind == "medchron_task" and bool(WAKE_REDO.search(text))
        with self._lock:
            if session_id in self._handoff:
                return
            self._handoff[session_id] = (kind, found.group(2)) if found else ("", "")
            if scheduled:
                self._scheduled.add(session_id)
            if redo:
                self._redo.add(session_id)
            while len(self._handoff) > self._max:
                gone, _ = self._handoff.popitem(last=False)
                self._scheduled.discard(gone)
                self._redo.discard(gone)

    def scheduled(self, session_id: str) -> bool:
        """True in a scheduled wake: a litigation run the calendar fired, a
        negotiation notice, or a new-message note ("Trigger: scheduled.")."""
        with self._lock:
            return session_id in self._scheduled

    def redo(self, session_id: str) -> bool:
        """True in a chronology wake that said "Redo: yes." (SMD's redo)."""
        with self._lock:
            return session_id in self._redo

    def source(self, session_id: str) -> tuple[str, str] | None:
        """("handoff", pinned job id or ""), ("cron", ""), or None."""
        with self._lock:
            if session_id in self._handoff:
                return ("handoff", self._handoff[session_id][1])
        if parse_cron_session(session_id):
            return ("cron", "")
        return None

    def kind_of_task(self, task_id: str) -> str:
        """The kind a noted wake gave ``job_id``, or ""."""
        with self._lock:
            for kind, jid in self._handoff.values():
                if jid and jid == task_id:
                    return kind
        return ""

    def task_kind(self, session_id: str) -> str:
        """The pinned task's kind in a task's wake, or ""."""
        with self._lock:
            have = self._handoff.get(session_id)
        return have[0] if have else ""

    def wake_task(self, session_id: str) -> tuple[str, str] | None:
        """(kind, task id) when a task's wake opened this session, else None."""
        with self._lock:
            have = self._handoff.get(session_id)
        return have if have and have[0] and have[1] else None

    def _reset_for_tests(self) -> None:
        with self._lock:
            self._handoff.clear()
            self._scheduled.clear()
            self._redo.clear()


TURN_SOURCES = TurnSources()

__all__ = [
    "HANDOFF_SENDER",
    "TASK_KIND",
    "TASK_KINDS",
    "SCHEDULED_KINDS",
    "TURN_SOURCES",
    "WAKE_TASK",
    "WAKE_REDO",
    "WAKE_TRIGGER",
    "TurnSources",
]
