"""The seat sends a drafting task's completion reply in the broker's words.

THE LIVE FAILURE (A&P, 2026-11-05, a discovery_set). The task filed its
documents in the matter. The completion turn did not send the delivery wording
the broker renders from the task's record; the model wrote its own text, which
the identifier check refused twice (an unverified date), then saved three
drafts the content check held as content_sensitive. None was threaded to the
attorney's email, and no alert reached SMD. The attorney heard nothing until
SMD sent a reply by hand. An earlier task that day had gone out in the broker's
words: whether the attorney heard depended on what the model chose to write.

WHAT THIS IS. For a task kind in :data:`CODE_SENT_KINDS` the broker words the
reply (ss-console ``workspace_broker/reply_text.CODE_SENT_KINDS``: the bind
carries it as ``fixed_wording`` on every seat, and the send refuses any other
words). This module sends exactly those words, and nothing the model wrote:

* when the model drafts in its bound turn, the relay hands the draft here and
  the broker's words go instead of the draft's;
* when the turn ends with the reply unsent (every draft refused upstream, or no
  draft at all), the end-of-turn worker sends them.

Either way the seat binds the task itself (``reply_bind``'s broker verb), so a
model that never bound still has its reply sent.

WHY THE TEXT IS NOT RE-GATED. As for ``act_delivery``: every floor the relay
applies (identifier, fabrication, content, checklist, matter) exists to catch
what the MODEL composed. These words are rendered by the broker from the task's
own ledger row, the recipient is the broker's, and the broker checks the words
again at the send.

ANY OTHER ENDING IS AN ALERT. A bind the broker refused (other than "already
answered", which is the success, and "failed" or "held" on SMD's side, which
already page SMD through the runner's ``job_stopped`` alert and send the firm
nothing), no single wording, a broker that could
not be reached, or a send that failed: each writes one ``REPLY_FAILED`` row
(``job_reply_undelivered: ...``) naming the task, which the heartbeat pages as
a shortfall (``reply_failed:job_reply_undelivered``), and an error-level
Sentry event tagged with the task.
"""

from __future__ import annotations

import html as html_lib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shared import turn_sources

#: The task kinds whose reply the seat sends in code (the broker's set).
CODE_SENT_KINDS = frozenset({"drafting_task"})
#: Kinds code-sent for some rows only: a chronology redo's one fixed sentence
#: (ss-console ``workspace_broker/medchron_redo``, 2026-12-02).
ROW_CHECKED_KINDS = frozenset({"medchron_task"})
#: The REPLY_FAILED reason prefix the heartbeat pages on.
UNDELIVERED = "job_reply_undelivered"
#: Broker refusal codes that are not an alert (reply_binding.BindingRefused).
_DONE_CODES = frozenset({"already_replied"})
#: A failed or held task: SMD is paged and the requester is told nothing
#: (ss-console ``workspace_broker/stop_note``, 2026-11-06), so no alert here.
_SMDS_ALREADY = frozenset({"job_failed", "job_held"})


@dataclass(frozen=True)
class Outcome:
    """What one delivery did: ``sent``, ``done`` (already answered),
    ``not_owed`` (failed task, or not a code-sent wake) or ``failed``."""

    word: str
    task_id: str = ""
    graph_message_id: str = ""
    why: str = ""


class TaskReplies:
    """In-process once-only per turn: the relay's inline send and both
    end-of-turn hooks may all arrive for one task's wake. The caller keys it on
    the turn (session and task), so a task's later wake still sends. The broker's
    durable claim is the once-only rule across turns and restarts; this only
    stops a second bind round trip within one turn."""

    def __init__(self, max_tasks: int = 512) -> None:
        self._max = max_tasks
        self._settled: dict[str, str] = {}
        self._lock = threading.Lock()

    def settled(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._settled

    def settle(self, task_id: str, word: str) -> None:
        with self._lock:
            self._settled[task_id] = word
            while len(self._settled) > self._max:
                self._settled.pop(next(iter(self._settled)))

    def _reset_for_tests(self) -> None:
        with self._lock:
            self._settled.clear()


def turn_key(session_id: str, wake: tuple[str, str] | None) -> str:
    """The :class:`TaskReplies` key for one turn's wake: session and task.

    Never the task alone: a task's later wake (its delivery after a failed run,
    A&P 299003, 2026-11-30) is a new session and owes its own reply. Keyed on
    the task, the failure wake's settle made the delivery wake skip its send
    until a gateway restart."""
    return f"{session_id}:{wake[1]}" if wake is not None else ""


#: The Sentry reason a failed row read pages under (:func:`owed`).
ROW_UNREAD = "job_reply_row_unread"


def owed(
    wake: tuple[str, str] | None,
    scheduled: bool,
    row_code_sent: Callable[[tuple[str, str]], bool] | None = None,
    known_redo: bool = False,
) -> tuple[str, str] | None:
    """(kind, task id) when this turn is a code-sent task's request wake.

    A kind in :data:`ROW_CHECKED_KINDS` is code-sent for some rows only (a
    chronology REDO, ss-console ``reply_text.code_sent``): ``row_code_sent``
    asks the broker. A read that fails is paged (:data:`ROW_UNREAD`) and
    counts as owed only when the wake itself said the task is a redo
    (``known_redo``, its "Redo: yes." line): an ordinary chronology's reply
    stays the model's, and a redo's is still sent, the broker's once-only
    claim stopping a second send."""
    if not wake or scheduled:
        return None
    if wake[0] in CODE_SENT_KINDS:
        return wake
    if wake[0] not in ROW_CHECKED_KINDS or row_code_sent is None:
        return None
    try:
        return wake if row_code_sent(wake) else None
    except Exception as exc:  # noqa: BLE001 - a read that failed is paged, never silent
        _page_unread(wake, exc)
        return wake if known_redo else None


def owed_for(sources: Any, session_id: str) -> tuple[str, str] | None:
    """:func:`owed` for one session's turn, read from its turn sources
    (``shared/turn_sources.TurnSources``): its wake, whether it is scheduled,
    and whether the wake said the task is a redo."""
    return owed(
        sources.wake_task(session_id),
        sources.scheduled(session_id),
        redo_row,
        sources.redo(session_id),
    )


def code_sent(session_id: str, request: dict[str, str]) -> bool:
    """The bound task's reply is sent in code (the relay's step 0c): decided by
    :func:`owed` with the same row read as the end-of-turn send, so a redo's
    wake never drafts its own words."""
    wake = (str(request.get("kind") or ""), str(request.get("task_id") or ""))
    redo = turn_sources.TURN_SOURCES.redo(session_id)
    return all(wake) and owed(wake, False, redo_row, redo) is not None


def _page_unread(wake: tuple[str, str], exc: BaseException) -> None:
    """One error-level Sentry event naming the task whose row could not be read.
    Never raises."""
    try:
        import sentry_sdk

        with sentry_sdk.new_scope() as scope:
            scope.set_tag("reason", ROW_UNREAD)
            scope.set_tag("task_id", wake[1])
            scope.set_extra("error", type(exc).__name__)
            sentry_sdk.capture_message(ROW_UNREAD, level="error")
    except Exception:  # noqa: BLE001 - monitoring must never break the turn
        return


def redo_row(wake: tuple[str, str]) -> bool:
    """A chronology task whose reply is code-sent: a redo (ss-console
    ``medchron_verbs`` puts ``redo_of`` on the status read only for one), or,
    since 2026-12-07, a chronology the workspace delivered from the firm's
    workspace (``reply_in_code``, ``medchron_take.reply_in_code``).
    Raises when the broker cannot be read (:func:`owed` counts that owed)."""
    from shared.workspace_broker import request

    task = request({"action": "medchron_task_status", "task_id": wake[1]}).get("job")
    return isinstance(task, dict) and bool(task.get("redo_of") or task.get("reply_in_code") is True)


def plain_html(text: str) -> str:
    """The words as HTML that reads back as exactly the words: each paragraph
    escaped, line breaks kept. The Markdown renderer the relay uses could turn
    a file name's underscores into emphasis, and the broker would then refuse
    the HTML part as other words."""
    paragraphs = [p for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    return "".join(f"<p>{html_lib.escape(p).replace(chr(10), '<br>')}</p>" for p in paragraphs)


def _single_text(verdict: dict[str, Any]) -> str:
    texts = verdict.get("fixed_wording")
    if (
        isinstance(texts, list)
        and len(texts) == 1
        and isinstance(texts[0], str)
        and texts[0].strip()
    ):
        return texts[0]
    return ""


def deliver(
    wake: tuple[str, str],
    *,
    bind: Callable[[dict[str, str]], dict[str, Any]],
    send: Callable[[dict[str, str], str, str, str], str],
    on_sent: Callable[[Outcome, str, str], None],
    on_failed: Callable[[Outcome], None],
) -> Outcome:
    """Bind ``wake``'s task, send the broker's one text, report the ending.

    ``send(request, sender, graph_message_id, text)`` returns the sent id or
    raises. ``on_sent(outcome, text, sent_id)`` and ``on_failed(outcome)``
    write the rows. Never raises."""
    kind, task_id = wake
    request = {"kind": kind, "task_id": task_id}
    try:
        verdict = bind(request)
    except Exception as exc:  # noqa: BLE001 - could not ask is never "nothing owed"
        out = Outcome("failed", task_id, why=f"the binding could not be checked: {exc}")
        on_failed(out)
        return out
    verdict = verdict if isinstance(verdict, dict) else {}
    if verdict.get("bound") is not True:
        code = str(verdict.get("code") or "")
        if code in _DONE_CODES:
            return Outcome("done", task_id)
        if code in _SMDS_ALREADY:
            return Outcome("not_owed", task_id)
        out = Outcome(
            "failed",
            task_id,
            why=f"the broker refused the binding: {verdict.get('reason') or 'refused'}",
        )
        on_failed(out)
        return out
    graph_id = str(verdict.get("graph_message_id") or "")
    sender = str(verdict.get("sender") or "")
    text = _single_text(verdict)
    if not text:
        out = Outcome(
            "failed", task_id, graph_id, "the broker gave no single wording for this reply"
        )
        on_failed(out)
        return out
    try:
        sent_id = send(request, sender, graph_id, text)
    except Exception as exc:  # noqa: BLE001 - every send failure is reported
        out = Outcome("failed", task_id, graph_id, f"the send failed: {type(exc).__name__}")
        on_failed(out)
        return out
    out = Outcome("sent", task_id, graph_id)
    on_sent(out, text, sent_id)
    return out


__all__ = [
    "CODE_SENT_KINDS",
    "ROW_CHECKED_KINDS",
    "ROW_UNREAD",
    "UNDELIVERED",
    "TaskReplies",
    "Outcome",
    "code_sent",
    "deliver",
    "owed",
    "owed_for",
    "plain_html",
    "redo_row",
    "turn_key",
]
