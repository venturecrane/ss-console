"""The rows code settles alone, first match wins. None: the words must be read."""

from __future__ import annotations

from collections.abc import Iterable

from control.intake import facts as f


def _joined(email: f.EmailFacts, candidates: tuple[f.Candidate, ...]) -> tuple[str, str]:
    """The open record of another conversation that this email plainly belongs to, and why; else two empties."""
    if not email.is_forward:  # a forward carries the ids of the thread it was taken from, and may ask anything
        for c in sorted(candidates, key=lambda c: c.order, reverse=True):
            if c.order < email.order and set(c.message_ids) & set(email.references):
                return c.record_id, "reply_to_its_email"
    title, files, words = f.title(email.subject), f.sent_files(email.files), f.plain(email.own_words or "")
    for c in f.near(email, candidates):
        if f.addr(c.sender) != f.addr(email.sender) or f.title(c.subject) != title:
            continue
        if f.sent_files(c.files) != files:
            continue
        # The same words under another subject or with another file can be another matter's: that is read, not joined.
        if files:
            return c.record_id, "same_files"
        if words and f.plain(c.own_words) == words:
            return c.record_id, "same_words"
    return "", ""


def sort(email: f.EmailFacts, candidates: Iterable[f.Candidate], firm: f.Firm) -> f.Verdict | None:
    if email.ours:
        return f.Verdict(f.NONE, f.ECHO, "own_mailbox")
    if email.is_automatic:
        said = {"bounce_of": email.bounce_of} if email.bounce_of else {}
        return f.Verdict(f.NONE, f.AUTOMATED, "automatic", facts=said)
    if not email.authenticated:
        return f.Verdict(f.NONE, f.OUTSIDE, "unauthenticated")
    if firm.is_smd(email.sender):
        return f.Verdict(f.NONE, f.SMD, "smd_address")
    if not firm.on_roster(email.sender):
        return f.Verdict(f.NONE, f.OUTSIDE, "not_on_roster")
    if email.open_record:
        return f.Verdict(f.NONE, f.ATTACH, "same_conversation", joins=email.open_record)
    held = tuple(candidates)
    record, why = _joined(email, held)
    if record:
        return f.Verdict(f.NONE, f.ATTACH, why, joins=record)
    if email.answers_operator:
        return f.Verdict(f.NONE, f.ANSWER_TO_OPERATOR, "answers_operator")
    if email.own_words is not None and not email.own_words.strip() and f.sent_files(email.files):
        related = tuple(c.record_id for c in f.near(email, held))
        return f.Verdict(f.OPERATOR, f.SEAT_ACT, "file_without_words", related=related)
    return None
