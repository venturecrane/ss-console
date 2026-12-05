"""Does a reply to firm staff contradict them, or deny filed work, without proof?

WHY (A&P, 2026-12-03; invented values in the tests). An attorney quoted a joint
demand letter SMD had filed by hand into two matters the day before. The reply
told him "the demand job did not complete and no document was filed" on one of
them, and that his quote "did not come from my reply in this thread". Both were
false: the model had read its job rows, and the job had stopped before SMD
finished the work by hand.

The rules:

1. Documents SMD files by hand, and the replies sent for them, are the
   Operator's own work. Whether a job's work is filed is read by code from
   the record the filing wrote (broker ``filed_record.thread_jobs``: the job's
   row, its delivery proof, and the case system's own write record of a file
   landing on its matter), never from a job row's state, and never from notes
   or a list anyone keeps.
2. A reply never contradicts or corrects the person about what was said or
   filed, and never says a job failed or did not complete.
3. A reply asks nothing and argues nothing (``firm_question`` holds the asks).

So two classes of sentence are read in the reply's own words (quoted history
and quoted words set aside, as ``firm_question`` sets them aside):

* :data:`_CONTRADICTION_RES`, never sent: telling the person their words did not
  come from us or that they are mistaken, saying a job did not complete or
  failed, or that no document was (or was never) filed or sent.
* :data:`_NEGATIVE_RES`, sent only when the record backs it: a sentence saying
  that something is not filed yet, in either voice ("is not filed yet", "we
  have not filed it yet", "is still being drafted"), stands only when the
  thread holds a job whose work the filed record does not show filed (the
  broker's ``unfiled``), on a matter the sentence names when it names one. A
  thread whose every job is filed, or that holds none, does not back it, and
  a read that cannot answer never backs it: "could not look" is never "not
  filed".

WHY THE RECORD AND NOT EVIDENCE OF ANY WORK (2026-12-04, review of the first
version). The first version let "not filed" go only when it found no work at
all on the matter in a year, or no attachment sent in the thread: so a true
"the revision is not filed yet" was held because the first version had been
filed, and "we have not filed it yet" went out because only the passive voice
was read. The question a negative asks is whether the job in flight is filed,
and that is what is read now.

A sentence that is a condition ("if", "unless", "whether") is not read.
The relay (``plugins/hermes-smd-reply/negation_check.py``) holds such a reply
and tells the model to redraft from the thread so far, or to send
:data:`LOOK_INTO` alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from shared.firm_question import FIRM_VERTICALS, _own_html, _own_text, _sentences
from shared.reply_could_not import LOOK_INTO

#: Our deliverables, as a reply names them. A court paper the other side files
#: ("the opposition was never filed", "no answer was filed") is a fact about
#: the docket, never read here.
_THING = (
    r"(?:document|documents|demand|demands|letter|letters|draft|drafts|chronology|chronologies|brief|briefs|"
    r"copy|copies|version|versions|file|files|work|it|anything|list)"
)
_SUBJECT = r"(?:job|request|demand|draft|chronology|work|filing|task|it|letter|document|brief|run)"

_CONTRADICTION_RES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        # About the person's own words or what we sent them.
        r"\b(?:did|does|do)\s*(?:not|n't)\s+come\s+from\b",
        r"\bnot\s+(?:come\s+)?from\s+(?:my|our|this|the)\s+(?:reply|replies|message|messages|email|emails|note|thread)\b",
        r"\byou(?:'re|\s+are|\s+were)\s+(?:mistaken|incorrect|wrong|confused)\b",
        r"\b(?:that|this|it)(?:'s|\s+is|\s+was)\s+not\s+what\s+(?:i|we|was|you)\b",
        r"\b(?:i|we)\s+(?:never|did\s*(?:not|n't))\s+(?:say|said|send|sent|write|wrote|file|filed|attach|attached)\b",
        # About our work: it did not complete, failed, or nothing was filed.
        rf"\b{_SUBJECT}\s+(?:did|has|have|was|were)\s*(?:not|n't)\s+(?:been\s+)?complet(?:e|ed)\b",
        rf"\b{_SUBJECT}\s+(?:has\s+|had\s+)?failed\b",
        rf"\bno\s+(?:\w+\s+){{0,2}}{_THING}\s+(?:was|were|has\s+been|have\s+been|had\s+been)\s+(?:filed|sent|delivered|attached)\b",
        r"\bnothing\s+(?:was|has\s+been|had\s+been)\s+(?:filed|sent|delivered|attached)\b",
        rf"\b{_THING}\s+(?:was|were|has\s+been|have\s+been|had\s+been)\s+(?:never|not)\s+(?:filed|sent|delivered)\b",
        rf"\b{_THING}\s+(?:wasn't|weren't)\s+(?:filed|sent|delivered)\b",
    )
)
_NEGATIVE_RES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        # Filed, sent or delivered: our acts. A record that "is not in the
        # file" is an answer about the firm's file, never read here.
        r"\b(?:is|are)\s+not\s+(?:yet\s+)?filed\b",
        r"\b(?:isn't|aren't)\s+(?:yet\s+)?filed\b",
        r"\b(?:has|have)\s+not\s+(?:yet\s+)?been\s+(?:filed|sent|delivered|uploaded)\b",
        r"\b(?:hasn't|haven't)\s+(?:yet\s+)?been\s+(?:filed|sent|delivered|uploaded)\b",
        r"\bnot\s+yet\s+(?:been\s+)?(?:filed|sent|delivered|uploaded)\b",
        r"\bnothing\s+(?:is|has\s+yet\s+been)\s+filed\b",
        # The same, said of ourselves: "we have not filed it yet".
        r"\b(?:we|i)\s+(?:have|has)\s+not\s+(?:yet\s+)?(?:filed|sent|delivered|uploaded|finished|completed)\b",
        r"\b(?:we|i)\s+(?:haven't|hasn't)\s+(?:yet\s+)?(?:filed|sent|delivered|uploaded|finished|completed)\b",
        r"\b(?:we|i)\s+(?:are|am)\s+not\s+(?:yet\s+)?(?:done|finished)\b",
        # Work said to be still under way is work said to be not yet filed.
        r"\b(?:is|are)\s+still\s+(?:being\s+)?(?:drafted|prepared|written|revised|worked\s+on|in\s+progress|"
        r"under\s+way|underway|running)\b",
        r"\b(?:we|i)(?:'re|\s+are|'m|\s+am)\s+still\s+(?:drafting|preparing|working|writing|revising)\b",
    )
)
_CONDITION_RE = re.compile(r"\b(?:if|unless|whether|in\s+case|in\s+the\s+event)\b", re.IGNORECASE)
_DOUBLE_QUOTED_RE = re.compile(r"\"[^\"]*\"|“[^”]*”")
_MATTER_RE = re.compile(r"\bmatters?\s*(?:no\.?|number|#)?\s*([0-9]{3,12})\b", re.IGNORECASE)
_MATTER_LIST_RE = re.compile(r"\b(?:and|,)\s*([0-9]{5,12})\b")

#: Reads the broker's ``thread_recent`` answer for the email this reply
#: answers (its ``filed`` and ``unfiled`` jobs). Raises when it cannot answer.
Read = Callable[[], dict[str, Any]]

REDRAFT = (
    'filed_negation: nothing was sent and the one reply is still yours. The reply says "{s}". A reply never '
    "contradicts or corrects the person about what they or we said, sent or filed, and never says a job failed or "
    "did not complete: documents SMD filed by hand, and the replies sent for them, are our own work. Read "
    "[thread-so-far] again and draft the reply as what is filed or done, in plain statements. If what was filed is "
    "not plain from it, the whole reply is exactly: " + LOOK_INTO
)
AT_CAP = (
    "filed_negation: nothing was sent. This reply has been held too many times for contradicting the person or "
    "denying filed work. Draft it once more with exactly this line as the whole body, nothing else: "
    + LOOK_INTO
)
MAX_REDRAFTS = 2

#: What a status tool adds beside a job it reports as failed: a job row's state
#: is not whether its work was filed.
STATE_IS_NOT_FILING = (
    "A failed job's work may since have been filed by SMD by hand, and that is our own work. Never tell anyone "
    "a job failed or did not complete, or that nothing was filed: what is filed is in [thread-so-far], and when "
    "it is not plain there, the whole reply is exactly: " + LOOK_INTO
)


def with_state_note(out: dict[str, Any], jobs: Any) -> dict[str, Any]:
    """``out`` with :data:`STATE_IS_NOT_FILING` when any listed job failed."""
    rows = jobs if isinstance(jobs, list) else [jobs]
    if any(isinstance(j, dict) and j.get("state") == "failed" for j in rows):
        out["filed_note"] = STATE_IS_NOT_FILING
    return out


def _bare(line: str) -> str:
    return _DOUBLE_QUOTED_RE.sub('""', line).replace("’", "'")


def _own_sentences(text: str, html: str) -> list[str]:
    from shared.turn_says import html_lines

    out: list[str] = []
    for body in (_own_text(text or ""), _own_text(html_lines(_own_html(html or "")))):
        for line in body.splitlines():
            if line.strip():
                out += _sentences(_bare(line.strip()))
    return out


def _hit(patterns: tuple[re.Pattern[str], ...], sentence: str) -> bool:
    for p in patterns:
        m = p.search(sentence)
        if m and not _CONDITION_RE.search(sentence[: m.start()]):
            return True
    return False


def contradiction_in(text: str, html: str = "") -> str:
    """The first sentence that contradicts the person or denies our work, or ``""``."""
    for s in _own_sentences(text, html):
        if _hit(_CONTRADICTION_RES, s):
            return s[:200]
    return ""


def negatives_in(text: str, html: str = "") -> list[str]:
    """Every sentence that states, neutrally, that something is not filed."""
    return [s[:200] for s in _own_sentences(text, html) if _hit(_NEGATIVE_RES, s)]


def matters_named(sentences: list[str]) -> list[str]:
    out: list[str] = []
    for s in sentences:
        for m in _MATTER_RE.finditer(s):
            out.append(m.group(1))
            out += _MATTER_LIST_RE.findall(s[m.end() : m.end() + 60])
    return list(dict.fromkeys(out))[:5]


def in_flight(answer: Any, matters: list[str]) -> list[dict[str, Any]]:
    """The jobs of this thread whose work the filed record does not show
    filed (the broker's ``unfiled``), on the named matters when any is named.
    Raises on an answer that cannot vouch for an absence (refused, or its
    jobs section failed)."""
    if not isinstance(answer, dict) or answer.get("accepted") is not True:
        raise LookupError("the thread could not be read")
    if answer.get("filed_error") or answer.get("unfiled") is None or answer.get("filed") is None:
        raise LookupError("the thread's jobs could not be read")
    out = [j for j in answer.get("unfiled") or [] if isinstance(j, dict)]
    if matters:
        out = [j for j in out if str(j.get("matter") or "") in matters]
    return out


def unproven_negative(text: str, html: str, read: Read) -> str:
    """The first not-filed sentence the filed record does not back, or ``""``.
    ``read`` is called only when there is one, so an ordinary reply costs
    nothing."""
    negatives = negatives_in(text, html)
    if not negatives:
        return ""
    matters = matters_named(negatives)
    try:
        backed = in_flight(read(), matters)
    except Exception:  # noqa: BLE001 - "could not look" never backs "not filed"
        return negatives[0]
    return "" if backed else negatives[0]


def hold(
    vertical: object,
    bound: bool,
    reply_to: object,
    text: str,
    html: str,
    read: Read,
    count: Callable[[], int],
) -> tuple[str, str] | None:
    """The relay's step-5c decision: ``(rule, detail)`` to hold, or None. Only
    an in-turn reply (not ``bound``) on a firm seat, to anyone but SMD, is read."""
    from shared.heartbeat import _is_smd_address

    if bound or vertical not in FIRM_VERTICALS or _is_smd_address(reply_to):
        return None
    said = contradiction_in(text, html) or unproven_negative(text, html, read)
    if not said:
        return None
    if count() > MAX_REDRAFTS:
        return "filed_negation_cap", AT_CAP
    return "filed_negation", REDRAFT.format(s=said.replace('"', "'"))


__all__ = [
    "AT_CAP",
    "LOOK_INTO",
    "MAX_REDRAFTS",
    "REDRAFT",
    "STATE_IS_NOT_FILING",
    "contradiction_in",
    "in_flight",
    "hold",
    "matters_named",
    "negatives_in",
    "unproven_negative",
    "with_state_note",
]
