"""One email that names several matters (2026-12-03).

THE FAILURE (values invented). One attorney email asked for discovery responses
in matters 900201 and 900202 (one court case) and a joint demand across both.
The Operator started drafting on 900201 only, told the attorney "Please send
the request for matter 900202 in its own email", and that "a demand is
prepared on one matter at a time".

THE RULES (the Captain's): the reply asks nothing, and never asks the firm to
resend or split an email; a demand across several matters is a joint demand,
routed to its own kind's door (``demand_joint``), never a demand on the first
matter. A second matter of the same drafting kind is not refused back to the
firm: it is "Let me look into that. I'll reply in this thread." and recorded as
work SMD owes (``test_drafting_tools``) until the drafting ledger keys a job on
its matter.

Each test names its falsifier.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from shared import matters_named
from tests import test_demand_tools as demand_kit
from tests.conftest import load_plugin
from tests.test_code_sentences_pass_tiers import _fixed_sentences

A, B = "900201", "900202"
ID_A, ID_B = "b041dd06-30a4-4c1f-912b-27724bd77a64", "c152ee17-41b5-4d2f-a23c-38835cb88b75"
IDS = {A: ID_A, B: ID_B}
THE_EMAIL = (
    f"Please prepare discovery responses in matters {A} and {B}; it is one court case. "
    "Then a joint demand covering both."
)


@pytest.fixture
def demand(monkeypatch):
    mod = load_plugin("hermes-smd-lanes").demand
    client = demand_kit._Client()
    recorded: list[tuple[str, str, str]] = []

    def record(kind, ref, detail="", send=None):
        recorded.append((kind, ref, detail))
        return True

    monkeypatch.setattr(mod.smd_owed, "record", record)
    monkeypatch.setattr(mod, "JobsBrokerClient", lambda: client)
    demand_kit._clear()
    yield mod, client, recorded
    demand_kit._clear()


# -- which matters an email names: code, never the model's pick ---------------


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (THE_EMAIL, (A, B)),
        (f"matter #{A}, {B} & matter 900203.", (A, B, "900203")),
        ("Matter No. PI-2026-0001 and PI-2026-0002", ("PI-2026-0001", "PI-2026-0002")),
        (f"matters {A}/{B}", (A, B)),
        (f"Matter {A}'s responses, please.", (A,)),
        # A bare number is never read: dates, amounts, pages and court case
        # numbers share its shape. FALSIFIER: drop the "matter" anchor.
        (f"On matter {A}: 1,200 pages dated 12/03/2026, Case No. 23CV01234.", (A,)),
        ("the matter. 123 pages", ()),
        (None, ()),
    ],
)
def test_every_matter_the_email_names_is_listed(text, want) -> None:
    assert matters_named.numbers(text) == want


# -- demand: several matters are one joint demand ------------------------------


def _demand(mod, number: str = A, **extra) -> dict:
    return json.loads(
        mod.demand_job_submit({"matter_id": IDS[number], "matter_number": number, **extra})
    )


def test_a_demand_across_two_matters_goes_to_the_joint_door(demand) -> None:
    """No per-matter demand starts; SMD owes the joint one; the reply says only
    that it is underway. FALSIFIER: drop the joint route and the broker gets a
    demand on 900201 alone."""
    mod, client, recorded = demand
    demand_kit._email(text=THE_EMAIL)
    out = _demand(mod)
    assert client.envelopes == []
    assert out == {
        "accepted": True,
        "kind": "demand_joint",
        "say": f"Received. The demand across matters {A} and {B} is underway.",
    }
    assert recorded == [("demand_joint", demand_kit.IMID, recorded[0][2])]
    assert A in recorded[0][2] and B in recorded[0][2]


def test_the_models_list_alone_also_routes_to_the_joint_door(demand) -> None:
    """Matters named by client name carry no number in the words: the model's
    ``claimants`` routes it."""
    mod, client, _ = demand
    demand_kit._email(text="A joint demand for the Doe and Roe matters, please.")
    claimants = [{"matter_id": IDS[n], "matter_number": n} for n in (A, B)]
    out = _demand(mod, claimants=claimants)
    assert out["kind"] == "demand_joint" and client.envelopes == []


def test_an_unrecorded_joint_demand_is_not_mentioned(demand, monkeypatch) -> None:
    """Underway is said only when SMD is certain to learn of it."""
    mod, client, _ = demand
    monkeypatch.setattr(mod.smd_owed, "record", lambda *a, **k: False)
    demand_kit._email(text=THE_EMAIL)
    out = _demand(mod)
    assert out["say"] == "none" and out["forbid"] == {"matter": A, "words": ["demand"]}
    assert client.envelopes == []


def test_a_demand_on_one_matter_starts_as_before(demand) -> None:
    """FALSIFIER: route every demand to the joint door and nothing is queued."""
    mod, client, recorded = demand
    demand_kit._email(text=f"Gap audit and draft demand on matter {A}, please.")
    out = _demand(mod)
    assert out["accepted"] is True and out["job_id"] and "say" not in out
    assert len(client.envelopes) == 1 and recorded == []


def test_the_joint_say_is_a_required_block_of_the_reply() -> None:
    """The relay holds the reply to the joint sentence, as to every lane's say."""
    from shared import turn_says

    relay = load_plugin("hermes-smd-reply").relay_checks
    assert "demand_job_submit" in relay.SAY_TOOLS
    say = load_plugin("hermes-smd-lanes").demand.JOINT_SAY.format(matters=f"{A} and {B}")
    assert turn_says.tier1_phrase(say, "") == "" and turn_says.block_problem((say,), say) == ""


# -- no reply asks the firm to resend, split or confirm ------------------------

#: A sentence asking the firm to send again, split, or confirm.
ASKS = re.compile(
    r"in (?:its|their|a) own (?:email|message)|separate (?:email|message|request)|one matter at a time"
    r"|\bsend (?:it|them|this|each|the (?:full )?request|your request)\b[^.]{0,60}\b(?:again|separately)\b"
    r"|\bresend\b|\breply again\b|\bsplit\b|\bplease confirm\b|\bconfirm (?:that|which|whether)\b",
    re.IGNORECASE,
)
_SKILLS = Path(__file__).resolve().parents[2] / "skills"
#: The reply templates of the lanes one email's matters fan out to.
TEMPLATES = (
    _SKILLS / "document-drafter" / "references" / "reply-shapes.md",
    _SKILLS / "demand-letter-drafter" / "SKILL.md",
)


def _lane_says() -> list[str]:
    drafting = load_plugin("hermes-smd-lanes").drafting
    demand = load_plugin("hermes-smd-lanes").demand
    says = _fixed_sentences()
    for klass in drafting.DOCUMENT_CLASSES:
        for code in drafting.LOOK_INTO_CODES:
            says.append(drafting.refusal_say(code, klass, "4417"))
    says.append(demand.JOINT_SAY.format(matters="4417 and 5520"))
    return says


def test_no_code_composed_reply_asks_the_firm_to_resend_split_or_confirm() -> None:
    """FALSIFIER: restore "Please send the request again with at most 6 Word
    documents attached." and this fails."""
    says = _lane_says()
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
