"""Every hold class resolves to the broker's words, and every DELIVER section
works with the switch on or off.

No skill carries held wording since 2026-12-27: the broker refuses every held
reply of the kinds that had any (``work_kinds.SILENT_STOP_TASK_KINDS``).
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import fixed_wording, hold_class

SKILLS = Path(__file__).resolve().parents[2] / "skills"


def test_every_class_resolves_to_wording_on_every_report() -> None:
    """A class with no entry falls back to smd_finishing; nothing raises."""
    reports = {"litigation": ("status", "deadlines", "reassign")}
    for work_kind, names in reports.items():
        for cls in hold_class.CLASSES:
            for report in names:
                assert fixed_wording._wordings(work_kind, cls, report)


# -- every DELIVER section works in both modes (ADR 0104) --------------------------
#
# The skills artifact and a seat's switch move apart, so a section must read right
# with the switch either way. When the broker words the reply, the model sends those
# words (the first branch). When it does not, the model composes by the rules it has
# always had (the second), so a seat in observe behaves as it does today. The block
# names no rendered sentence, on purpose: the model reads the skill, and a sentence
# printed here could change what it writes on a seat that was handed none.

BROKER_WORDED_BLOCK = (
    "**When the broker words this reply.** If `reply_bind` returned `fixed_wording`, or the status read "
    "returned `reply_text` or `reply_texts`, the reply's whole body is that text, word for word (one of "
    "them, when there are several): no greeting, no sign-off, no sentence of your own, no changed word. "
    "The broker enforces this: the send refuses any other words, sends nothing, keeps the one reply "
    "unspent and quotes the text to send. Who hears, when to send nothing and when to stop stay as this "
    "section says; only its composing rules give way. If none of those keys came back, the broker has not "
    "worded this reply: compose it exactly as the rest of this section says."
    "\n\n"
)
DELIVER_SKILLS = {
    "litigation": SKILLS / "litigation-status",
    "medchron": SKILLS / "medical-chronology-maintainer",
    "negotiation": SKILLS / "negotiation-watch",
}
#: Kinds of work whose DELIVER section does not carry the block yet. The drafting and demand
#: skills belong to the document-library work and join when it finishes; until then
#: no seat may run fixed_wording enforce for these kinds of work. Each must still have a
#: DELIVER section, and must not carry the block half-added.
PENDING_SKILLS = {
    "demand": SKILLS / "demand-letter-drafter",
    "drafting": SKILLS / "document-drafter",
}
#: Kinds of work no skill sends: the broker sends their one reply in code (task_note_send), so no DELIVER section
#: carries their words. The handed request (handed_return.py, reply_binding CODE_ONLY_KINDS).
CODE_ONLY_WORK_KINDS = {"handover", "note"}  # the note: note_send sends its recorded words (2026-12-12)
#: sha256 of each DELIVER section with the block taken out: main's composing rules
#: as they stood when the block went in. A failure here means a composing rule
#: changed. That is a deliberate edit to main's rules: if it is one, re-pin the hash
#: in the same PR and say so; if it is not, put the words back.
COMPOSE_BRANCH_SHA256 = {
    # 2026-12-27: re-pinned, both: words for a hold or an ending no seat can reach are gone, and the
    # Product Definition's words are used. What is sent on a delivery, and to whom, did not change.
    # 2026-12-28, litigation: re-pinned for a move of cases, whose list the broker now writes and sends itself.
    # 2026-12-30, all three: re-pinned for the tools' names alone (``medchron_task_status``, its old name before).
    "litigation": "1bff3d164547ceccde72af8260ae224c64f7c884e6a1db5ce83a43c769ab6484",
    "medchron": "4395fe1b9f7264aecaaa2567bcb9cfec8bb37fc632ff600011c453a910840832",
    "negotiation": "f5d082411be2c89e65b50585c8c8f0107deba818781af0e84bac45f36c8f1379",
}


def _deliver_raw(work_kind: str) -> str:
    skill = DELIVER_SKILLS.get(work_kind) or PENDING_SKILLS[work_kind]
    body = (skill / "SKILL.md").read_text(encoding="utf-8")
    start = body.index("## DELIVER")
    end = body.find("\n## ", start + 1)
    return body[start : end if end != -1 else len(body)]


def test_every_rendered_work_kind_has_a_skill() -> None:
    assert (
        set(fixed_wording.KIND_WORK_KIND.values()) == set(DELIVER_SKILLS) | set(PENDING_SKILLS) | CODE_ONLY_WORK_KINDS
    )
    assert set(DELIVER_SKILLS) == set(COMPOSE_BRANCH_SHA256)
    assert not set(DELIVER_SKILLS) & set(PENDING_SKILLS)


@pytest.mark.parametrize("work_kind", sorted(PENDING_SKILLS))
def test_a_pending_work_kind_has_a_deliver_section_and_no_block_yet(work_kind: str) -> None:
    section = _deliver_raw(work_kind)
    assert section.startswith("## DELIVER")
    assert "When the broker words this reply" not in section


@pytest.mark.parametrize("work_kind", sorted(DELIVER_SKILLS))
def test_the_worded_branch_comes_first_in_every_deliver_section(work_kind: str) -> None:
    """Before any composing rule, once, and naming every key the broker sends."""
    section = _deliver_raw(work_kind)
    heading, _, rest = section.partition("\n\n")
    assert heading.startswith("## DELIVER")
    assert rest.startswith(BROKER_WORDED_BLOCK) and section.count(BROKER_WORDED_BLOCK) == 1
    for key in ("`fixed_wording`", "`reply_text`", "`reply_texts`"):
        assert key in BROKER_WORDED_BLOCK


@pytest.mark.parametrize("work_kind", sorted(DELIVER_SKILLS))
def test_the_compose_branch_is_mains_text_unchanged(work_kind: str) -> None:
    compose = _deliver_raw(work_kind).replace(BROKER_WORDED_BLOCK, "", 1)
    assert hashlib.sha256(compose.encode()).hexdigest() == COMPOSE_BRANCH_SHA256[work_kind], work_kind


def test_no_delivered_sentence_carries_a_slot_the_model_could_fill() -> None:
    """A delivered sentence has fields code fills, never a ``<slot>``."""
    for work_kind, key, sentence in fixed_wording.delivered_templates():
        assert "<" not in sentence and "\u2014" not in sentence, f"{work_kind}/{key}"
