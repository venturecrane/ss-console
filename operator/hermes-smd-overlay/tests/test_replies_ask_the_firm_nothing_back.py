"""No reply asks the firm to resend, split or confirm an email (2026-12-03).

THE FAILURE (values invented). One attorney email asked for discovery responses
in matters 900201 and 900202. The Operator started drafting on 900201 only and
told the attorney "Please send the request for matter 900202 in its own
email". Other code-written replies asked the firm to "send the request again"
(too many Word documents) or to "reply again in this thread" (an addition not
carried).

THE RULE (the Captain's): the reply never hands work back to the firm. What
the Operator cannot do now it answers "Let me look into that. I'll reply in
this thread.", whose ``looking_into`` stamp records it as work SMD owes.

Each test names its falsifier.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.conftest import load_plugin
from tests.test_code_sentences_pass_tiers import _fixed_sentences

#: A sentence asking the firm to send again, split, or confirm.
ASKS = re.compile(
    r"in (?:its|their|a) own (?:email|message)|separate (?:email|message|request)|one matter at a time"
    r"|\bsend (?:it|them|this|each|the (?:full )?request|your request)\b[^.]{0,60}\b(?:again|separately)\b"
    r"|\bresend\b|\breply again\b|\bsplit\b|\bplease confirm\b|\bconfirm (?:that|which|whether)\b",
    re.IGNORECASE,
)
_SKILLS = Path(__file__).resolve().parents[2] / "skills"
#: The reply templates of the drafting and demand lanes.
TEMPLATES = (
    _SKILLS / "document-drafter" / "references" / "reply-shapes.md",
    _SKILLS / "demand-letter-drafter" / "SKILL.md",
)


def _work_kind_says() -> list[str]:
    drafting = load_plugin("hermes-smd-tasks").drafting
    says = _fixed_sentences()
    for klass in drafting.DOCUMENT_CLASSES:
        for code in drafting.LOOK_INTO_CODES:
            says.append(drafting.refusal_say(code, klass, "4417"))
    return says


@pytest.mark.parametrize(
    "sentence",
    [
        "Please send the request for matter 5520 in its own email.",
        "Please send the request again with at most 6 Word documents attached.",
        "Please reply again in this thread and we will look at it.",
        "A demand is prepared on one matter at a time.",
    ],
)
def test_the_scan_catches_each_sentence_the_firm_was_sent(sentence: str) -> None:
    """The instrument can fail: every sentence the firm was actually sent is caught."""
    assert ASKS.search(sentence)


def test_no_code_composed_reply_asks_the_firm_to_resend_split_or_confirm() -> None:
    """FALSIFIER: restore "Please send the request again with at most 6 Word
    documents attached." and this fails."""
    says = _work_kind_says()
    assert len(says) > 30
    assert [s for s in says if ASKS.search(s)] == []


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.parent.name)
def test_no_reply_template_asks_the_firm_to_resend_split_or_confirm(path: Path) -> None:
    """Every quoted reply sentence in the lanes' templates."""
    # A span holding markdown bold is guidance between two quotes, not a reply.
    found = re.findall(r'"([^"]{8,600})"', path.read_text(encoding="utf-8"))
    quoted = [q for q in found if "**" not in q]
    assert quoted, path
    assert [q for q in quoted if ASKS.search(q)] == []
