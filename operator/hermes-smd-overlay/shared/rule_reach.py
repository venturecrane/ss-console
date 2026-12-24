"""How far a proposed firm rule reaches, decided in code from the requester's own words.

WHY (2026-11-05, the drafting answer key rows 60 and 131). An attorney gave a tone
rule for persuasive briefs; the Operator stored it for every document the firm
drafts and read it back that way, and his "yes" answered the wider sentence. On
another thread his "every mediation brief" became a rule for every document. The
model chose the reach both times, and nothing checked it against what he said.

THE RULE, IN CODE. A firm rule about the firm's documents (``work_product``)
names the kinds of document it covers, and optionally the attorney whose
documents it covers. The model proposes both; they stand only when:

* every proposed kind is NAMED in the requester's own message
  (:func:`kinds_named`: each kind's said words from the one list of kinds,
  singular and plural, and its ``also_said``, whole phrases, longest first), or
  the message says the rule is for all of the firm's documents; and
* a proposed attorney is the requester, or is named in the requester's own
  message.

The kinds of a request are the kinds the requester's own words name. Code has no
other record of what a chat turn's request was about, so a rule whose words name
no kind is recorded as stated with its reach UNRESOLVED
(:data:`shared.wording_rules.UNRESOLVED_KIND`, 2026-12-23): it applies to no
document, the install letter says it is recorded and not yet in effect, and SMD
is paged to place it (``rule_dispatch._page_unread_rule``). Nobody asks the
person which documents it is for: until then the model was told to ask, and an
attorney who had said what he wanted was asked a question about it.

THE SWITCH. With the seat's ``logic_in_code.wording_rules`` on, a proposal that
reaches further is refused with the reach the words allow, so the model proposes
again, and the read-back states the reach (:func:`reach_sentence`). Off, nothing
is refused and the read-back is as it was; the reach recorded is cut to what the
words allow (:func:`narrowed`), never widened, so a seat switched on later finds
only reaches the firm said.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from shared import kinds_list, layout_rules, wording_rules, wording_rules_store

logger = logging.getLogger(__name__)

#: The class whose rules carry a document reach.
RULE_CLASS = wording_rules_store.RULE_CLASS

#: What a discovery RESPONSE is called: the response named directly, or a
#: response, answer or "responding" to a kind of discovery request.
_SERVED = (
    r"(?:discovery|interrogatory|interrogatories|rogs?|rfps?|rfas?|requests?(?: for (?:production|admissions?))?"
    r"|(?:form |special )interrogatories|document requests?)"
)
_RESPONSE_WORDS = (
    r"\bdiscovery responses?\b"
    r"|\b(?:rfp|rfa|rog|interrogatory|production|admissions?) (?:responses?|answers?)\b"
    r"|\b(?:responses?|answers?|respond(?:ing)?) to (?:the |our |their |his |her |any |all |each |every |"
    rf"these |those |opposing counsel s |defense |defendant s |plaintiff s )*{_SERVED}\b"
    # 2026-11-23 (the A&P seat, 11:58): changes to a delivered discovery
    # response, with standing rules, named it only in the words of the work
    # ("Response #3", "anytime a request asks for"), and the reach read
    # "letter" from elsewhere in the email and refused the rules for discovery
    # responses. Bare "objection" and "produce" stay out: letters and outlines
    # use them too.
    r"|\b(?:responses?|requests?|rfps?|rfas?|rogs?) (?:no\.? ?|number |# ?)\d+\b"
    r"|\b(?:a|an|any|each|every) (?:special |form )?"
    r"(?:requests?|interrogatory|interrogatories|rogs?|rfps?|rfas?) (?:asks?|seeks?|calls?|demands?)\b"
)

#: A discovery RESPONSE named in the work's own words ("Response #3", "any
#: request asks for", "responses to the requests for production"): a pattern, not
#: a phrase, so it is not in the list's words. Searched beside the phrases, never
#: consuming them, as before. (2026-11-21: "responses to the requests for
#: production" and "RFP responses" named only a discovery set, so a confirmed rule
#: went where no drafting lane reads it.)
_RESPONSE_KIND = "discovery_response"
_RESPONSE_RE = re.compile(_RESPONSE_WORDS)


def _phrases() -> tuple[tuple[re.Pattern[str], frozenset[str]], ...]:
    """Each phrase a kind is said in (the list's ``said``, singular and plural, and its ``also_said``),
    normalized as the requester's words are, longest first, with the kinds it names."""
    by_phrase: dict[str, set[str]] = {}
    for kind in wording_rules_store.KINDS:
        for words in (*wording_rules_store.KIND_WORDS[kind], *kinds_list.ALSO_SAID.get(kind, ())):
            by_phrase.setdefault(layout_rules.normalize(words), set()).add(kind)
    ordered = sorted(by_phrase, key=lambda p: (-len(p), p))
    return tuple(
        (re.compile(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])"), frozenset(by_phrase[p]))
        for p in ordered
    )


_PHRASES = _phrases()


def _phrase_kinds(words: str) -> set[str]:
    """The kinds the words name by phrase. A longer phrase is matched first and its words are then taken, so
    "demand letters" names a demand letter and not a letter too."""
    named: set[str] = set()
    for pattern, kinds in _PHRASES:
        words, hits = pattern.subn(lambda m: "\x00" * len(m.group()), words)
        if hits:
            named |= kinds
    return named


#: Each reader's names, matched the same way. A reader is recorded only when the
#: requester's words name one; absent, a rule covers every reader.
_READER_NAMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("client", re.compile(r"\b(?:our |the )?clients?\b")),
    ("adjuster", re.compile(r"\badjusters?\b")),
    ("opposing_counsel", re.compile(r"\b(?:opposing|defense|other side s) counsel\b")),
    ("mediator", re.compile(r"\bmediators?\b")),
    ("vendor", re.compile(r"\bvendors?\b")),
    ("internal", re.compile(r"\binternal\b|\bin[- ]house\b|\bour (?:own )?staff\b")),
    ("court", re.compile(r"\b(?:the )?court\b|\bjudges?\b")),
)

#: The requester saying a rule is for every document the firm drafts.
_ALL_KINDS = re.compile(
    r"\b(?:all|every|each|any)(?: of)?(?: (?:our|the|your|my|firm s|the firm s))?"
    r" (?:documents?|drafts?|work product)\b"
)


@dataclass(frozen=True)
class Reach:
    """The verdict on one proposal. ``refusal`` is ``""`` when it stands."""

    kinds: tuple[str, ...]
    attorney: str | None
    refusal: str = ""
    reader: str | None = None


def kinds_named(text: Any) -> tuple[str, ...]:
    """The kinds the words name, in the registry's order; every kind for "all"."""
    words = layout_rules.normalize(str(text or ""))
    if _ALL_KINDS.search(words):
        return wording_rules_store.KINDS
    named = _phrase_kinds(words)
    if _RESPONSE_RE.search(words):
        named.add(_RESPONSE_KIND)
    return tuple(k for k in wording_rules_store.KINDS if k in named)


def _said_by(name: str, own_text: str, requester_name: str | None) -> bool:
    """True iff the requester is ``name`` or wrote ``name`` (or one of its words)."""
    key = wording_rules_store.name_key(name)
    if requester_name and key == wording_rules_store.name_key(requester_name):
        return True
    words = layout_rules.normalize(own_text)
    parts = [p for p in layout_rules.normalize(name).split() if len(p) > 1]
    return bool(parts) and any(re.search(rf"\b{re.escape(p)}\b", words) for p in parts)


def readers_named(text: Any) -> tuple[str, ...]:
    """The readers the words name, in the registry's order."""
    words = layout_rules.normalize(str(text or ""))
    named = {reader for reader, pattern in _READER_NAMES if pattern.search(words)}
    return tuple(r for r in wording_rules_store.READERS if r in named)


def _proposed(subject: dict[str, Any]) -> tuple[list[str], str | None, str | None]:
    kinds = subject.get("doc_kinds")
    kinds = [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else []
    attorney = subject.get("attorney")
    attorney = (
        " ".join(attorney.split()) if isinstance(attorney, str) and attorney.strip() else None
    )
    reader = subject.get("reader")
    reader = reader.strip() if isinstance(reader, str) and reader.strip() else None
    return kinds, attorney, reader


def _kinds_refusal(kinds: list[str], allowed: tuple[str, ...]) -> str:
    """Why the proposed kinds cannot stand, else ``""``. Words that name no kind are not refused: the rule is
    recorded with its reach unresolved (:func:`check`), and nothing here tells the model to ask."""
    if not allowed:
        return ""
    said = wording_rules_store.kinds_said(allowed)
    if not kinds:
        return (
            "Refused: a rule about the firm's documents names the kinds it covers. "
            f"Their own message names {said}: set subject.doc_kinds to {list(allowed)}."
        )
    unknown = [k for k in kinds if k not in wording_rules_store.KINDS]
    if unknown:
        return f"Refused: {unknown} is not a kind of document. Kinds: {list(wording_rules_store.KINDS)}."
    if [k for k in kinds if k not in allowed]:
        return (
            f"Refused: their own message names only {said}, so the rule covers only that. Propose it for "
            f"{list(allowed)}; it reaches further only if they say so in their own words."
        )
    return ""


def check(subject: dict[str, Any], own_text: str, requester_name: str | None) -> Reach:
    """Does the proposed reach stand on the requester's own words?"""
    kinds, attorney, reader = _proposed(subject)
    allowed = kinds_named(own_text)
    refusal = _kinds_refusal(kinds, allowed)
    if refusal:
        return Reach((), None, refusal)
    if not allowed:
        kinds = [
            wording_rules.UNRESOLVED_KIND
        ]  # recorded as stated, applied to no document, paged to SMD
    if attorney and not _said_by(attorney, own_text, requester_name):
        return Reach(
            (),
            None,
            f"Refused: their own message does not name {attorney}, so the rule cannot be limited to "
            "that attorney's documents. Leave subject.attorney out, or ask them.",
        )
    if reader and reader not in readers_named(own_text):
        return Reach(
            (),
            None,
            f"Refused: their own message does not say the rule is for documents written to {reader}. "
            "Leave subject.reader out: a rule with no reader covers every reader.",
        )
    return Reach(tuple(kinds), attorney, reader=reader)


def narrowed(subject: dict[str, Any], own_text: str, requester_name: str | None) -> dict[str, Any]:
    """The reach to record when the seat is not refusing: what the words allow, or none.

    Kinds are cut to the ones named. An attorney or a reader the words do not
    name drops the WHOLE reach rather than itself, because dropping only that
    field would widen the rule from one attorney's (or one reader's) documents to
    everyone's.
    """
    kinds, attorney, reader = _proposed(subject)
    kept = [k for k in kinds if k in kinds_named(own_text)]
    if not kept:
        return {}
    if attorney is not None and not _said_by(attorney, own_text, requester_name):
        return {}
    if reader is not None and reader not in readers_named(own_text):
        return {}
    out: dict[str, Any] = {"doc_kinds": kept}
    if attorney is not None:
        out["attorney"] = attorney
    if reader is not None:
        out["reader"] = reader
    return out


def reach_sentence(kinds: Any, attorney: Any, reader: Any = None) -> str:
    """The read-back's statement of reach, rendered by code: exactly what is recorded."""
    kinds = [k for k in wording_rules_store.in_order(kinds) if k != wording_rules.UNRESOLVED_KIND]
    if not kinds:
        return ""
    whose = f"in {attorney}'s name" if attorney else "for any attorney"
    words = wording_rules_store.READER_WORDS.get(str(reader or ""))
    to = f"written to {words}" if words else "for any reader"
    return (
        f"(This rule covers {wording_rules_store.kinds_said(kinds)}, {whose}, {to}, "
        "and nothing else.)"
    )


# ---- the establishment plugin's three call sites --------------------------------------
def _applies(args: dict[str, Any]) -> bool:
    subject = args.get("subject")
    return (
        args.get("scope") == "firm_adjust"
        and isinstance(subject, dict)
        and str(subject.get("output_class") or "").strip().lower() == RULE_CLASS
    )


def _requester_name(entry: dict[str, Any] | None, cfg: Any) -> str | None:
    sender = (entry or {}).get("sender")
    try:
        return cfg.authored_person_name(sender) if cfg is not None and sender else None
    except Exception:  # noqa: BLE001 - an unreadable roster names nobody; the words still can
        return None


def _own(entry: dict[str, Any] | None) -> str:
    own = (entry or {}).get("own_text")
    return own if isinstance(own, str) else ""


def gate(args: dict[str, Any], entry: dict[str, Any] | None, cfg: Any, on: bool) -> str | None:
    """The refusal for ``establish_propose`` when the seat is on and the reach
    exceeds the words, else ``None``. Off, a reach that would be refused is
    logged and the proposal goes on, cut by :func:`subject_for_broker`."""
    if not _applies(args):
        return None
    verdict = check(args["subject"], _own(entry), _requester_name(entry, cfg))
    if not verdict.refusal:
        return None
    if on:
        return verdict.refusal
    logger.info("rule_reach: observe; a proposal's reach exceeds the requester's words")
    return None


def subject_for_broker(
    args: dict[str, Any], entry: dict[str, Any] | None, cfg: Any, on: bool
) -> Any:
    """The ``subject`` the broker records. A reach only on a firm ``work_product``
    rule, and then exactly what :func:`gate` let through (on) or what the words
    allow (off); every other subject without the three fields."""
    subject = args.get("subject")
    if not isinstance(subject, dict):
        return subject
    base = {k: v for k, v in subject.items() if k not in ("doc_kinds", "attorney", "reader")}
    if not _applies(args):
        return base
    if on:
        kinds, attorney, reader = _proposed(subject)
        if not kinds_named(_own(entry)):
            kinds = [wording_rules.UNRESOLVED_KIND]  # what :func:`check` let through
        reach: dict[str, Any] = {}
        if kinds:
            reach = {"doc_kinds": kinds}
            reach.update({"attorney": attorney} if attorney else {})
            reach.update({"reader": reader} if reader else {})
    else:
        reach = narrowed(subject, _own(entry), _requester_name(entry, cfg))
    return {**base, **reach}


def readback_with_reach(readback: str, subject: Any, on: bool) -> str:
    """The broker's readback, with the recorded reach stated after it when on."""
    if not on or not readback or not isinstance(subject, dict):
        return readback
    sentence = reach_sentence(
        subject.get("doc_kinds"), subject.get("attorney"), subject.get("reader")
    )
    return f"{readback} {sentence}" if sentence else readback


#: Said after the read-back of a layout rule (one whose words compile to a
#: layout value) on a seat whose ``logic_in_code.layout_into_library`` is
#: ``enforce`` (design 2026-11-06, piece 5): what a later change of the same
#: thing in the firm's own library Word file does. The drafting job keeps it:
#: the later of the two wins (``jobs/drafting/layout_precedence``) and the record
#: beside the document names the rule as replaced, with the version and date.
LATER_EDIT_SENTENCE = (
    "If the firm later changes the same thing in the firm's own Word file for these "
    "documents, we use that change from then on and record this rule as replaced by "
    "it, with the date."
)


def precedence_on() -> bool:
    """Whether ``logic_in_code.layout_into_library`` is ``enforce``. An unreadable
    switch is not "on": the sentence is words to a firm, so the door that fails
    closed is the one that says nothing."""
    from shared import logic_in_code

    sw = logic_in_code.load_switch(logic_in_code.LAYOUT_INTO_LIBRARY)
    return sw.error is None and sw.mode == logic_in_code.ENFORCE


def readback_with_precedence(readback: str, args: dict[str, Any], on: bool) -> str:
    """The readback with :data:`LATER_EDIT_SENTENCE` after it, for a firm
    ``work_product`` rule whose words compile to a layout value, when on."""
    if not on or not readback or not _applies(args):
        return readback
    if not layout_rules.compile_rule(str(args.get("text") or "")).get("compiled"):
        return readback
    return f"{readback} {LATER_EDIT_SENTENCE}"


__all__ = [
    "LATER_EDIT_SENTENCE",
    "RULE_CLASS",
    "Reach",
    "check",
    "gate",
    "kinds_named",
    "narrowed",
    "precedence_on",
    "reach_sentence",
    "readback_with_precedence",
    "readback_with_reach",
    "readers_named",
    "subject_for_broker",
]
