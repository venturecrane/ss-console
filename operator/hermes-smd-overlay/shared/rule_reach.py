"""Which kinds of document a person's words name, decided in code (2026-11-05).

An attorney gave a tone rule for persuasive briefs and the Operator stored it for
every document the firm drafts. The model chose the reach and nothing checked it
against what they said. So a kind is NAMED or it is not (:func:`kinds_named`,
matched against a fixed list of kind names, with "all our documents" naming every
one). The broker holds the rule on how far a stated rule reaches; what the seat
sends it with a rule is this list (:mod:`shared.stated_rules`), and
:mod:`shared.layout_reach` reads the same names.
"""

from __future__ import annotations

import re
from typing import Any

from shared import layout_rules, wording_rules_store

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

#: Each kind's names, matched against the requester's words lowered with quotes
#: and apostrophes dropped (:func:`shared.layout_rules.normalize`).
_KIND_NAMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mediation_brief", re.compile(r"\b(?:mediation |persuasive )?briefs?\b")),
    # 2026-11-21 (the A&P seat): "responses to the requests for production" and
    # "RFP responses" named only discovery_set, the reach was cut to nothing, and
    # the confirmed rule went where no drafting lane reads it.
    ("discovery_response", re.compile(_RESPONSE_WORDS)),
    (
        "discovery_set",
        re.compile(
            r"\bdiscovery (?:sets?|requests?)\b|\binterrogatories\b|\bsets? of discovery\b"
            r"|\brequests? for (?:production|admissions?)\b"
        ),
    ),
    ("memo", re.compile(r"\bmemos?\b|\bmemoranda\b|\bmemorandums?\b")),
    ("depo_outline", re.compile(r"\bdepo(?:sition)? outlines?\b")),
    ("demand_letter", re.compile(r"\bdemand letters?\b|\bdemands\b")),
    ("letter", re.compile(r"(?<!demand )\bletters?\b")),
    ("settlement_statement", re.compile(r"\bsettlement statements?\b")),
)

#: The requester saying a rule is for every document the firm drafts.
_ALL_KINDS = re.compile(
    r"\b(?:all|every|each|any)(?: of)?(?: (?:our|the|your|my|firm s|the firm s))?"
    r" (?:documents?|drafts?|work product)\b"
)


def kinds_named(text: Any) -> tuple[str, ...]:
    """The kinds the words name, in the registry's order; every kind for "all"."""
    words = layout_rules.normalize(str(text or ""))
    if _ALL_KINDS.search(words):
        return wording_rules_store.KINDS
    named = {kind for kind, pattern in _KIND_NAMES if pattern.search(words)}
    return tuple(k for k in wording_rules_store.KINDS if k in named)


__all__ = ["kinds_named"]
