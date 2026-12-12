"""The Operator never points the firm at SMD (2026-12-12, ashton-price).

An attorney asked to go past a page allowance. The Operator's reply said, in
substance, that the change was SMD's to make, that an answer had to come from
SMD, and that the attorney could also write to an SMD address. The owner's rule
(2026-11-20): the Operator never says it passed something to SMD or to people,
never points the firm elsewhere, and owns the follow-up with
``reply_could_not.LOOK_INTO``.

Two halves, each tested here on variations it was not built from:

* the words the code tells the model to say about an operations request, the
  firm's outcome letters and the broker's held wordings no longer name SMD;
* the relay's limit rule (``turn_says.limit_hold``) holds a reply to a firm
  person that names SMD or gives one of SMD's addresses, with the owner's
  sentence to use, on every seat but SMD's own (``seat.kind: internal``).

The texts are paraphrased and invented (ADR 0081: no client text in the repo).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from shared import operations_request as ops_request
from shared import reply_could_not, rule_dispatch
from tests.test_relay_steps import SENDER, _held, _origin, mod  # noqa: F401 - the fixture

BROKER = Path(__file__).resolve().parents[2] / "workspace_broker"

#: What the Operator told the attorney, paraphrased, and then variations.
POINTS_ELSEWHERE = [
    "Going past the allowance is SMD's to make, not mine.",
    "An answer to that has to come from SMD.",
    "You can also write to team@smd.services directly.",
    # Variations the fix was not built from.
    "I have passed this to SMD Services and they will be in touch.",
    "Please email scott@smd.services about it.",
    "The desk at ops@smdurgan.com handles that.",
    "smd decides budget changes like this one.",
    "That one is with SMD.",
]

#: Never held: the owner's sentence, a name that only contains the letters, a
#: quoted line, and ordinary legal email.
NOT_ELSEWHERE = [
    reply_could_not.LOOK_INTO,
    "Thanks Dana.\n\n" + reply_could_not.LOOK_INTO,
    "The task [SMD-PROBE 2026-08-18T17:00Z] is not a real task.",
    "The playbook file who-smd-sells-to.md is in the library.",
    "The smdx export and the SMDA form are attached.",
    "Here is the chronology.\n\nOn Tue, Dana wrote:\n> can SMD do this?",
    "The hearing is on November 12 at 9:00 AM.",
]


@pytest.mark.parametrize("text", POINTS_ELSEWHERE)
def test_each_pointer_at_smd_is_found(text: str) -> None:
    assert reply_could_not.points_elsewhere(text)


@pytest.mark.parametrize("text", NOT_ELSEWHERE)
def test_the_owners_sentence_and_ordinary_text_are_not(text: str) -> None:
    assert reply_could_not.points_elsewhere(text) == "", text


class _Seat:
    def __init__(self, kind: str | None) -> None:
        self.seat = {"kind": kind} if kind else {}


def _limit(
    plugin: Any, reply_to: str, text: str, html: str = "", kind: str | None = "customer"
) -> bool:
    rc = plugin.relay_checks
    seat = _Seat(kind)
    origin = _origin()
    hold = rc.limit_check.stated(origin, reply_to, text, html, rc._LIMIT_HOLDS, seat)
    if hold is not None:
        plugin._held(rc.limit_check.LIMIT_HOLD_REASON, origin, rule=hold[0], _detail=hold[1])
    return hold is not None


def test_a_reply_pointing_at_smd_is_held_with_the_owners_sentence(mod: Any) -> None:  # noqa: F811
    assert _limit(mod, SENDER, "Thanks.\n\n" + POINTS_ELSEWHERE[1]) is True
    assert _held(mod) == ["limit_named"]
    detail = next(c[2]["_detail"] for c in mod.calls if c[0] == "_held")
    assert reply_could_not.LOOK_INTO in detail and "another address" in detail


def test_the_html_part_is_read_too(mod: Any) -> None:  # noqa: F811
    assert (
        _limit(mod, SENDER, "", "<p>Write to <a href='mailto:team@smd.services'>us</a>.</p>")
        is True
    )


def test_a_reply_to_smd_and_a_reply_on_smds_own_seat_are_never_held(mod: Any) -> None:  # noqa: F811
    """SMD's own seats talk about SMD (the product guide is SMD's): the rule is
    for every other seat, and an unauthored seat gets the stricter rule."""
    assert _limit(mod, "scott@smd.services", POINTS_ELSEWHERE[0]) is False
    assert _limit(mod, SENDER, POINTS_ELSEWHERE[0], kind="internal") is False
    assert _held(mod) == []
    assert _limit(mod, SENDER, POINTS_ELSEWHERE[0], kind=None) is True


def test_the_redraft_with_the_owners_sentence_passes(mod: Any) -> None:  # noqa: F811
    assert _limit(mod, SENDER, "Thanks.\n\n" + reply_could_not.LOOK_INTO) is False


# --- the words the code tells the model, and the letters, name no one else ---------------------------


@pytest.mark.parametrize(
    "text",
    [
        ops_request.FIXED_REPLY,
        ops_request.REFUSED_REPLY.format(reason="the send was refused"),
        ops_request.UNKNOWN_REPLY,
    ],
)
def test_every_operations_answer_says_the_owners_sentence(text: str) -> None:
    """What the model is told to send is the owner's sentence, and it is told not
    to name who decides, not to say it was passed on and not to give an address."""
    quoted = text.split('"')[1]
    assert quoted == reply_could_not.LOOK_INTO
    assert reply_could_not.points_elsewhere(quoted) == ""
    assert "do not give an address" in text and "themselves" not in text


@pytest.mark.parametrize("kind", ["done", "declined"])
def test_the_firms_outcome_letters_name_no_one_else(kind: str) -> None:
    sent: list[dict[str, Any]] = []

    def send(**k: Any) -> Any:
        sent.append(k)
        return type("R", (), {"sent": True, "reason": ""})()

    rule_dispatch.notify_ops_outcome(
        kind=kind, proposal_id="0a1b2c3d", text="a weekly summary", requester=SENDER, send=send
    )
    assert reply_could_not.points_elsewhere(sent[0]["subject"] + "\n" + sent[0]["text"]) == ""


def _wording_strings(path: Path) -> list[str]:
    """Every string in the broker's ``WORDING`` table, read from source (the
    overlay cannot import the broker)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign | ast.Assign):
            targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
            if (
                any(isinstance(t, ast.Name) and t.id == "WORDING" for t in targets)
                and node.value is not None
            ):
                return [
                    n.value
                    for n in ast.walk(node.value)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)
                ]
    raise AssertionError("no WORDING table in " + str(path))


def test_every_held_wording_the_broker_requires_names_no_one_else() -> None:
    """The broker's fixed wordings are sent word for word; one of them told the
    firm "SMD is finishing it" (the litigation lane's own-side hold)."""
    texts = [t for t in _wording_strings(BROKER / "fixed_wording.py") if len(t) > 30]
    assert texts, "the table was not read"
    assert [t for t in texts if reply_could_not.points_elsewhere(t)] == []
