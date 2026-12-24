"""The way into Intake, in two calls, because a reader is never waited for: :func:`begin`, and :func:`finish` once the
read has answered or its time has passed. Whatever goes wrong with the read, the email is work.

``finish`` takes the facts and candidates ``begin`` took: the answer names a candidate by its number in that ask, so an
answer to any other ask is not used. Whether the record joined still takes an email is the caller's to check when it
writes the join.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from control.intake import facts as f
from control.intake import read
from control.intake.facts import Candidate, EmailFacts, Firm, Verdict
from control.intake.sort import sort
from control.ports import Answered, Ask

#: An email read as asking nothing is believed only when shorter than this.
NOTHING_UNDER = 200


@dataclass(frozen=True)
class Pending:
    ask: Ask


def _work(why: str, near: tuple[Candidate, ...], said: dict[str, Any] | None = None) -> Verdict:
    return Verdict(f.WORKSPACE, f.WORK, why, related=tuple(c.record_id for c in near), facts=said or {})


def begin(email: EmailFacts, candidates: Iterable[Candidate], firm: Firm) -> Verdict | Pending:
    held = tuple(candidates)
    if found := sort(email, held, firm):
        return found
    near = f.near(email, held)
    if email.own_words is None:
        return _work("words_unread", near)
    return Pending(read.ask(email, near, firm))


def finish(email: EmailFacts, candidates: Iterable[Candidate], firm: Firm, answered: Answered | None) -> Verdict:
    """``answered`` is None when the time for an answer has passed."""
    held = tuple(candidates)
    first = begin(email, held, firm)
    if isinstance(first, Verdict):
        return first
    near = f.near(email, held)
    if answered is None:
        return _work("no_answer_in_time", near)
    if answered.ask_id != first.ask.ask_id:
        return _work("answers_another_ask", near)
    if answered.status != "answered":
        return _work(answered.status, near)
    got = read.taken(answered)
    if got is None:
        return _work("malformed", near)
    said = {"asks": got.asks, "joins": got.joins, "relation": got.relation}
    if 1 <= got.joins <= len(near) and got.relation in (read.SAME, read.ADDS):
        return Verdict(f.NONE, f.ATTACH, f"read_{got.relation}", joins=near[got.joins - 1].record_id, facts=said)
    return _settled(email, firm, got, near, said)


def _settled(
    email: EmailFacts, firm: Firm, got: read.Read, near: tuple[Candidate, ...], said: dict[str, Any]
) -> Verdict:
    """The email's own class, where code has the last word over the read."""
    related = tuple(c.record_id for c in near)
    if got.asks == read.NOTHING:
        if why := _asks_something(email):
            return _work(why, near, said)
        return Verdict(f.NONE, f.NOTHING_ASKED, "read_nothing", related=related, facts=said)
    if len(email.own_words or "") > read.SHOWN and got.asks != read.SOME_WORK:
        return _work("words_cut_short", near, said)
    if got.asks == read.A_QUESTION:
        if email.is_forward or f.sent_files(email.files):
            return _work("question_with_material", near, said)
        return Verdict(f.OPERATOR, f.QUESTION, "read_question", related=related, facts=said)
    if got.act and got.act in {k.slug for k in firm.kept}:
        return Verdict(f.OPERATOR_JOB, f.KEPT_JOB, "read_kept_kind", act=got.act, related=related, facts=said)
    if got.asks == read.AN_ACT and got.act in {k.slug for k in firm.acts}:
        return Verdict(f.OPERATOR, f.SEAT_ACT, "read_act", act=got.act, related=related, facts=said)
    return _work("unknown_act" if got.act or got.asks == read.AN_ACT else "read_work", near, said)


def _asks_something(email: EmailFacts) -> str:
    """Why an email read as asking nothing may be asking something all the same; "" when every fact agrees."""
    words = (email.own_words or "").strip()
    if not email.operator_wrote:
        return "no_earlier_message"
    if email.is_forward or f.sent_files(email.files):
        return "carries_a_file"
    if not words:
        return "words_unread"
    if len(words) >= NOTHING_UNDER:
        return "too_long_for_nothing"
    own_subject = f.title(email.subject) not in {f.title(s.subject) for s in email.operator_wrote}
    if f.holds_question(words) or (own_subject and f.holds_question(email.subject)):
        return "asks_a_question"
    last = email.operator_wrote[-1].words
    if last is None or not last.strip():
        return "words_unread"
    return "answers_our_question" if f.holds_question(last) else ""


__all__ = ["Candidate", "EmailFacts", "Firm", "Pending", "Verdict", "begin", "finish"]
