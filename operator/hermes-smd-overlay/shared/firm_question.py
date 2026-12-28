"""Does a reply to firm staff ask them something?

WHY (A&P, 2026-11-23). An attorney wrote "Reduce special rogs to the most
important 120125", a typo for 120 to 125. The in-turn reply asked him how many
each set should be cut to, "Reply with the number". Six minutes later, after
SMD had done the trim and told him so in the same thread, his "120-125" got a
second reply that said nothing had changed and offered him two options. The
standing rule (the Captain, 2026-11-23): any message we cause in an attorney's
thread asks nothing. The next thing he gets is the work, or a statement of what
will be done.

The rule was skill prose until now, and prose did not hold. This reads the
reply's own words, once, before it goes: :func:`question_in` returns the first
sentence that asks the reader something, or ``""``. The relay
(``plugins/hermes-smd-reply/relay_checks.question_held``) holds such a reply and
tells the model to redraft it as statements, or as :data:`LOOK_INTO` alone,
which pages SMD when it goes (``shared.reply_could_not``).

A FALSE HOLD IS WORSE THAN A MISSED QUESTION: a held delivery to an attorney is
silence where the work should be. So every ask pattern is narrow, and each has a
test showing a statement with the same words that still passes.

ONLY THE CLOSING IS READ (fourth review). Law-firm replies quote the other
side's questions all the time (interrogatory lists, deposition outlines,
meet-and-confer letters), so no sentence in the body is scanned. A reply asks
its reader something when its CLOSING does:

* its last sentence ends in "?"; or
* its last paragraph (at most three sentences) carries one of the asks in
  :data:`_ASK_RES`: "Reply with the number" (no subject before it),
  "Reply "yes" to proceed", "let me know which / whether / what / how",
  "tell me if / whether / which / what / how / the / your", "please / can
  you confirm whether", "Confirm that" (a request that the reader confirm,
  with or without "?"), "can / could / would you confirm", "which would you
  prefer", "would you like me to", and a choice put to the reader with or
  without "?" ("Would / do you prefer / want / like ...", "Should I ... or
  ...").

One class is read in the whole reply, not only the closing (2026-12-02, an
in-turn reply that began "I need one confirmation before I redraft"): a
sentence saying the work waits on the reader's confirmation, answer,
decision or direction (:data:`_NEED_RE`). Quoted discovery never says that.

The closing is the reply's own text (quoted history, ``<blockquote>`` and
``gmail_quote`` dropped, web addresses removed), less the sign-off: trailing
lines with no closing punctuation (a name, a firm, "Thanks,") and short
closings ("Thanks.", "Thank you!"). It does not count when it is a list item,
a discovery label ("SROG 14: ...?"), a Q:/A: line, a short label ("FAQ: ...?"),
under a heading or a line ending in a colon, quoted, or reported ("The letter
says: ...?"). The turn's required blocks and an owed act's ask are set aside
first. A missed ask is cheaper than a held delivery; the turn's
[thread-so-far] context and the router skill cover the rest.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from shared.reply_could_not import LOOK_INTO

_QUOTE_START_RE = re.compile(
    r"^\s*(?:on\b.{0,200}\bwrote:\s*$|-{2,}\s*original message\s*-{2,}|from:\s)",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
#: Quoted words: double quotes (straight or curly, across lines) and single
#: quotes that are not an apostrophe inside a word.
_DOUBLE_QUOTED_RE = re.compile(r"\"[^\"]*\"|“[^”]*”")
_SINGLE_QUOTED_RE = re.compile(r"(?<![\w'])'[^'\n]+'(?![\w'])|‘[^’\n]+’")
_REPORTED_RE = re.compile(
    r"\b(?:asked|asks|wondered|wonders|says|said|reads|states|writes|wrote|wants\s+to\s+know)\b",
    re.IGNORECASE,
)
#: A discovery label and its number: "Request No. 4:", "SROG 14:", "Special
#: Interrogatory No. 7:", "Discovery Request 4:", "RFP Set Two, No. 8:",
#: "Form Interrogatory 2.5:", "- No. 2:", "No. 14.".
_DISCOVERY_RE = re.compile(
    r"^\s*(?:[-*\u2022]\s*)?(?:discovery\s+)?(?:(?:special|form)\s+)?"
    r"(?:request(?:s)?(?:\s+for\s+(?:admission|production)s?)?|interrogator(?:y|ies)|s?rogs?|frogs?|rfas?|rfps?"
    r"|no\.?|number)"
    r"\s*(?:set\s+\w+,\s*)?(?:no\.?\s*|number\s*)?#?\s*\d+(?:\.\d+)?\s*[:\-\u2013(.]",
    re.IGNORECASE,
)
_QA_RE = re.compile(r"^\s*[QA]\s*:\s", re.IGNORECASE)
#: A one-line label: one to three words and a colon opening the line.
_LABEL_RE = re.compile(r"^\s*[A-Za-z][\w&/-]*(?:\s+[A-Za-z][\w&/-]*){0,2}\s*:\s")
#: Sentence ends: punctuation then whitespace, never inside "No. 4" or "2.5".
_SPLIT_RE = re.compile(r"(?<=[.?!])\s+")
_ABBREV_RE = re.compile(
    r"\b(?:no|nos|mr|mrs|ms|dr|vs|v|st|inc|e\.g|i\.e|etc|jr|sr|p|pp)\.$", re.IGNORECASE
)

_ASK_RES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        # "Reply with the number, for example 35": a choice is asked for.
        # "Reply with any edits and I'll revise" and "We'll reply with the
        # final draft" are not.
        r"^(?:please\s+)?(?:reply|respond)\s+(?:back\s+)?with\s+(?:the|a|your|one)\s+"
        r"(?:number|count|choice|option|answer|one|matter|figure|date)\b",
        # Sentence-initial "Reply yes to proceed" (checked before quotes are stripped).
        r"^(?:please\s+)?(?:reply|respond)\s+[\"\u201c']?(?:yes|no|ok|approve|confirm)\b",
        r"\blet\s+(?:me|us)\s+know\s+(?:which|whether|what|how)\b",
        # A request for the reader's choice, with or without "?" (2026-12-02:
        # "tell me the shape you want"). "We will tell the court which set"
        # tells someone else.
        r"\btell\s+(?:me|us)\s+(?:if|whether|which|what|how|the|your)\b",
        r"\b(?:please|can\s+you|could\s+you)\s+confirm\s+whether\b",
        # A request that the reader confirm our reading is a question whether
        # or not it ends in "?" (2026-12-02: "Confirm that, or tell me ...").
        # A task ("Confirm the hearing date with the clerk", "Please confirm
        # receipt was requested by ...") names what to confirm and is not.
        r"^(?:please\s+|kindly\s+|just\s+)?confirm(?:\s+(?:that|this|it|whether|if|which|for\s+(?:me|us))\b|\s*[,.!;:]|$)",
        r"\b(?:can|could|would|will)\s+you\s+(?:please\s+)?confirm\b",
        r"\bwhich\s+would\s+you\s+prefer\b",
        r"\bwould\s+you\s+like\s+(?:me|us)\s+to\b",
        # A choice put to the reader is a question, with or without "?"
        # (2026-12-02: "Would you prefer 120 or 125 in each set."). "We would
        # prefer" and "if you would like" state; only the asking order holds.
        r"^(?:and\s+|so\s+)?(?:would|do|did|will)\s+you\s+(?:prefer|want|like)\b",
        # Two options offered for the reader to pick: "Should I send it to both
        # or only the first?". The conditional inversion "Should we receive
        # the records or the bills, we'll file them" has a clause after a
        # comma, so the options must run to the sentence's end.
        r"^(?:should|shall)\s+(?:i|we)\s+[^.?!,]{1,80}\bor\b[^,]*$",
    )
)

#: A statement that the work waits on the reader (2026-12-02: "I need one
#: confirmation before I redraft"). It asks wherever it stands, so the whole
#: reply's own text is read for it, not only the closing; a quoted, listed,
#: labelled or reported line is still set aside.
_NEED_RE = re.compile(
    r"\b(?:i|we)\s+(?:need|require|will\s+need|'ll\s+need|would\s+need|'d\s+need)\s+"
    r"(?:(?:one|a|an|your|the|some|just\s+one|just\s+a)\s+)?(?:quick\s+|final\s+|short\s+)?"
    r"(?:confirmation|answer|decision|direction|approval|go-ahead|sign-off|input|clarification"
    r"|instructions?|guidance|choice|response|reply)\b"
    r"|\b(?:wait(?:ing)?|await(?:ing)?)\s+(?:for\s+|on\s+)?your\s+"
    r"(?:confirmation|answer|decision|direction|approval|go-ahead|sign-off|input|reply|response"
    r"|instructions?|choice)\b"
    r"|\bbefore\s+(?:i|we)\s+(?:can\s+)?\w+[^.?!\n]{0,60}?,\s*(?:please\s+)?(?:confirm|tell\s+(?:me|us))\b",
    re.IGNORECASE,
)


def _norm(line: str) -> str:
    text = line.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return " ".join(text.split()).lower()


def _own_text(text: str) -> str:
    out: list[str] = []
    for line in (text or "").splitlines():
        if _QUOTE_START_RE.match(line):
            break
        if line.lstrip().startswith(">"):
            continue
        out.append(line)
    return "\n".join(out)


def _sentences(line: str) -> list[str]:
    out: list[str] = []
    for piece in _SPLIT_RE.split(line):
        if out and _ABBREV_RE.search(out[-1]):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return [s.strip() for s in out if s.strip()]


def _asks(sentence: str) -> bool:
    return any(p.search(sentence) for p in _ASK_RES)


_REPLY_FIRST_RE = re.compile(r"^(?:please\s+)?(?:reply|respond)\b", re.IGNORECASE)


_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*\u2022]|\(?\d+(?:\.\d+)*[.)]?|\(?[A-Za-z][.)])\s")
_SHORT_CLOSING_RE = re.compile(
    r"^(?:thanks|thank\s+you|best|regards|best\s+regards|kind\s+regards|cheers|hi|hello|dear)\b[^.!?]{0,30}[.!]$",
    re.IGNORECASE,
)


def _sign_off(line: str) -> bool:
    """A trailing line that is a sign-off, a name or a signature, never an ask."""
    stripped = line.strip()
    if not stripped or any(p.search(stripped) for p in _ASK_RES):
        return not stripped
    return stripped[-1] not in ".!?" or bool(_SHORT_CLOSING_RE.match(stripped))


def _closing(text: str) -> list[str]:
    """The lines of the reply's last paragraph, sign-off set aside."""
    lines = text.splitlines()
    while lines and _sign_off(lines[-1]):
        lines.pop()
    para: list[str] = []
    while lines and lines[-1].strip():
        para.insert(0, lines.pop())
    return para


def _exempt(line: str, sentence: str) -> bool:
    return bool(
        _LIST_ITEM_RE.match(line)
        or _DISCOVERY_RE.match(line)
        or _QA_RE.match(line)
        or _LABEL_RE.match(line)
        or _REPORTED_RE.search(sentence)
    )


def _waits_on_reader(own: str) -> str:
    """The first sentence anywhere in the reply's own lines that says the work
    waits on the reader (:data:`_NEED_RE`), or ``""``."""
    for line in own.splitlines():
        if not line.strip():
            continue
        bare = _SINGLE_QUOTED_RE.sub("''", _DOUBLE_QUOTED_RE.sub('""', line))
        for sentence in _sentences(bare.strip()):
            if _exempt(line, sentence):
                continue
            if _NEED_RE.search(sentence):
                return sentence[:200]
    return ""


def question_in(text: str, blocks: Iterable[str] = ()) -> str:
    """The reply's closing sentence that asks its reader something, or ``""``.

    ``blocks`` are the turn's required blocks (code's words); their lines are
    never read. Never raises on text."""
    if not isinstance(text, str) or not text.strip():
        return ""
    fixed = {
        _norm(line)
        for block in blocks
        if isinstance(block, str)
        for line in block.splitlines()
        if line.strip()
    }
    own = "\n".join(
        ln for ln in _URL_RE.sub("", _own_text(text)).splitlines() if _norm(ln) not in fixed
    )
    needed = _waits_on_reader(own)
    if needed:
        return needed
    para = _closing(own)
    if not para:
        return ""
    # Under a heading or a line ending in a colon: a list, never the closing.
    if len(para) > 1 and (para[0].rstrip().endswith(":") or para[0].strip()[-1] not in ".!?"):
        return ""
    last_line = para[-1]
    # "Reply "yes" to proceed" is read before quoted words are stripped.
    raw = _sentences(" ".join(ln.strip() for ln in para))[-3:]
    for sentence in raw:
        if _REPLY_FIRST_RE.match(sentence) and any(p.search(sentence) for p in _ASK_RES):
            return sentence[:200]
    bare = _SINGLE_QUOTED_RE.sub("''", _DOUBLE_QUOTED_RE.sub('""', "\n".join(para)))
    sentences = _sentences(" ".join(ln.strip() for ln in bare.splitlines()))[-3:]
    if not sentences or _exempt(last_line, sentences[-1]):
        return ""
    if sentences[-1].endswith("?"):
        return sentences[-1][:200]
    for sentence in sentences:
        if not _REPORTED_RE.search(sentence) and _asks(sentence):
            return sentence[:200]
    return ""


#: The seat verticals whose staff are never asked a question.
FIRM_VERTICALS = frozenset({"law-firm"})
#: Redrafts a hold quotes the question for; after them the model is told to send
#: :data:`LOOK_INTO` and nothing else.
MAX_REDRAFTS = 2
#: What the model reads on a hold under the cap.
REDRAFT = (
    'firm_question: nothing was sent and the one reply is still yours. The reply asks the firm a question ("{q}"). '
    "A reply to the firm never asks them anything and never offers them choices. Draft it again as statements: "
    "say plainly what you did or will do. Read the earlier messages in this thread first and never contradict "
    "them; if what they asked is already done, say so in one line. When the thread so far shows a deliverable "
    "sent or filed for a request in it, an email asking for a change to the delivered document, or a narrower "
    "or wider version of it, is about that document, for the same people and matters unless it names others; "
    "never ask whose or which. A request for a different document or another matter is a new request, routed "
    "on its own. "
    "Never guess which matter is meant: if the "
    "matter is unclear, or no reading of the request is plain, the whole reply is exactly: "
    + LOOK_INTO
)
#: Added when the turn has required sentences.
KEEP_BLOCKS = (
    " Keep every required sentence of this turn exactly as written, each as its own paragraph."
)
#: What the model reads past the cap: one line, and nothing else, so the person
#: is never left with silence.
AT_CAP = (
    "firm_question: nothing was sent. This reply has been held too many times for asking the firm a question. "
    "Draft it once more with exactly this line as the whole body, nothing else: " + LOOK_INTO
)


_BLOCKQUOTE_RE = re.compile(r"<blockquote\b.*?</blockquote\s*>", re.IGNORECASE | re.DOTALL)
_GMAIL_QUOTE_RE = re.compile(r"<div\b[^>]*\bclass=[\"'][^\"']*\bgmail_quote\b", re.IGNORECASE)


def _own_html(markup: str) -> str:
    """An HTML part without its quoted history: every ``<blockquote>``, and
    everything from a ``gmail_quote`` block on."""
    cut = _GMAIL_QUOTE_RE.search(markup)
    return _BLOCKQUOTE_RE.sub("", markup[: cut.start()] if cut else markup)


def _drop_sentence(text: str, sentence: str) -> str:
    """``text`` without ``sentence`` where it stands as its own sentence or line."""
    pattern = rf"(^|(?<=[.!?])[ \t]+){re.escape(sentence)}(?=\s|$)"
    return re.sub(pattern, r"\1", text, flags=re.MULTILINE)


#: Added when the reply may ask about an act held for a go-ahead.
KEEP_ACT = " The one question it may ask is about the action waiting for a go-ahead, in these words and no others: {act}"
#: Past the cap on a turn that must put a held act to the person: that sentence is the whole reply, never
#: :data:`LOOK_INTO`, or the administrator never hears that something waits on them.
AT_CAP_ACT = (
    "firm_question: nothing was sent. This reply has been held too many times for asking the firm something else. "
    "Draft it once more with exactly this as the whole body, nothing else: {act}"
)


def _act_questions(session_id: str) -> list[str]:
    """What this reply may ask about a held act (``shared.pending_acts``): code's words that an administrator must
    answer, never a question the model made up."""
    if not session_id:
        return []
    try:
        from shared.pending_acts import PENDING_ACTS

        return PENDING_ACTS.act_questions(session_id)
    except Exception:  # noqa: BLE001 - no act read is no exemption
        return []


def hold(
    vertical: object,
    bound: bool,
    reply_to: object,
    text: str,
    html: str,
    say: object,
    count: Callable[[], int],
    stop_detail: str,
    session_id: str = "",
) -> tuple[str, str] | None:
    """The relay's step-5b decision for one reply: ``(rule, detail)`` to hold
    it, or None. Only an in-turn reply (not ``bound``) on a firm seat, to anyone
    but SMD's own address, is read; ``say`` is the turn's required blocks (a
    ``turn_says.FORBID`` entry is not a block). ``count`` notes this email's hold
    and returns how many it has had; past :data:`MAX_REDRAFTS` the detail is
    ``stop_detail``, which tells the model to send :data:`LOOK_INTO` alone, or
    :data:`AT_CAP_ACT` when the reply is to ask about a held act."""
    from shared.heartbeat import _is_smd_address
    from shared.turn_says import FORBID, html_lines

    if bound or vertical not in FIRM_VERTICALS or _is_smd_address(reply_to):
        return None
    said = (
        (say,)
        if isinstance(say, str)
        else tuple(say or ())
        if isinstance(say, (tuple, list))
        else ()
    )
    blocks = tuple(b for b in said if isinstance(b, str) and not b.startswith(FORBID))
    acts = _act_questions(session_id)
    read_blocks = (*blocks, *acts)
    # An act's own ask ("Should I go ahead?") is code's, even on a line the model edited around it.
    asks = {re.split(r"(?<=[.?!])\s+", act.strip())[-1] for act in acts}
    asked = ""
    for part in (text, html_lines(_own_html(html or ""))):
        for ask in asks:
            part = _drop_sentence(part, ask)
        asked = asked or question_in(part, read_blocks)
    if not asked:
        return None
    if count() > MAX_REDRAFTS:
        return "firm_question_cap", AT_CAP_ACT.format(act=acts[0]) if acts else stop_detail
    detail = REDRAFT.format(q=asked.replace('"', "'")) + (KEEP_BLOCKS if blocks else "")
    return "firm_question", detail + (KEEP_ACT.format(act="\n".join(acts)) if acts else "")


__all__ = [
    "AT_CAP",
    "FIRM_VERTICALS",
    "LOOK_INTO",
    "MAX_REDRAFTS",
    "REDRAFT",
    "hold",
    "question_in",
]
