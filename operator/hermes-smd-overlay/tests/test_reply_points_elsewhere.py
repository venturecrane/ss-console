"""The words the code gives the Operator never point the firm at SMD (2026-12-12).

An attorney asked to go past a page allowance. The Operator's reply said, in
substance, that the change was SMD's to make, that an answer had to come from
SMD, and that he could also write to an SMD address. Each phrase came from text
the code told the model to say. The owner's rule (2026-11-20): the Operator never
says it passed something to SMD or to people, never points the firm elsewhere,
and owns the follow-up with ``reply_could_not.LOOK_INTO``.

These tests read the sentences the code itself sends or tells the model to send
to a firm person about an operations request, the firm's outcome letters and
the broker's held wordings, and refuse any that names SMD or gives one of SMD's
addresses (by SMD's mail domains, ``customer_config.OPS_REPLY_DOMAINS``). They
run over every entry of each table, so a sentence added later is checked too.
The texts in the parameter lists are invented (ADR 0081).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest

from shared import operations_request as ops_request
from shared import reply_could_not, rule_dispatch
from shared.customer_config import OPS_REPLY_DOMAINS

BROKER = Path(__file__).resolve().parents[2] / "workspace_broker"
JOBS = Path(__file__).resolve().parents[2] / "runners" / "jobs" / "jobs"

_NAME = re.compile(r"(?<![a-z0-9_-])smd(?![a-z0-9_-])", re.IGNORECASE)
_ADDRESS = re.compile(r"[a-z0-9._%+-]+@([a-z0-9.-]+\.[a-z]{2,})", re.IGNORECASE)


def names_smd(text: str) -> bool:
    """SMD by name, or an address on one of SMD's mail domains."""
    return bool(_NAME.search(text)) or any(
        m.group(1).lower().rstrip(".") in OPS_REPLY_DOMAINS for m in _ADDRESS.finditer(text)
    )


@pytest.mark.parametrize(
    "text",
    [
        "Going past the allowance is SMD's to make, not mine.",
        "An answer to that has to come from SMD.",
        "You can also write to team@smd.services directly.",
        "The desk at ops@smdurgan.com handles that.",
        "smd decides budget changes like this one.",
    ],
)
def test_the_instrument_finds_each_pointer(text: str) -> None:
    """FALSIFIER: an instrument that cannot fail checks nothing."""
    assert names_smd(text)


@pytest.mark.parametrize(
    "text",
    [
        reply_could_not.LOOK_INTO,
        "The task [SMD-PROBE 2026-08-18T17:00Z] is closed.",
        "The SMDA form is attached.",
    ],
)
def test_the_instrument_passes_the_owners_sentence_and_lookalikes(text: str) -> None:
    assert not names_smd(text)


@pytest.mark.parametrize(
    "text",
    [
        ops_request.FIXED_REPLY,
        ops_request.REFUSED_REPLY.format(reason="the send was refused"),
        ops_request.UNKNOWN_REPLY,
    ],
)
def test_every_operations_answer_says_the_owners_sentence(text: str) -> None:
    """The model is told to send the owner's sentence and nothing that names who
    decides, says it was passed on, gives an address or asks the person to send
    it themselves."""
    quoted = text.split('"')[1]
    assert quoted == reply_could_not.LOOK_INTO and not names_smd(quoted)
    assert "do not give an address" in text and "themselves" not in text


@pytest.mark.parametrize("kind", ["done", "declined"])
def test_the_firms_outcome_letters_name_no_one_else(kind: str) -> None:
    sent: list[dict[str, Any]] = []

    def send(**k: Any) -> Any:
        sent.append(k)
        return type("R", (), {"sent": True, "reason": ""})()

    for reason in ("", "not in this package"):
        rule_dispatch.notify_ops_outcome(
            kind=kind,
            proposal_id="0a1b2c3d",
            text="a weekly summary",
            requester="a@firm.example",
            reason=reason,
            send=send,
        )
    assert sent and not [s for s in sent if names_smd(s["subject"] + "\n" + s["text"])]


def _table_strings(path: Path, name: str) -> list[str]:
    """Every string in the module-level table ``name``, read from source."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign | ast.Assign):
            targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
            if (
                any(isinstance(t, ast.Name) and t.id == name for t in targets)
                and node.value is not None
            ):
                values = ast.walk(node.value)
                return [
                    n.value
                    for n in values
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)
                ]
    raise AssertionError(f"no {name} in {path}")


def test_every_held_wording_the_broker_requires_names_no_one_else() -> None:
    """The broker's fixed wordings are sent word for word; one of them told the
    firm "SMD is finishing it" (the litigation lane's own-side hold)."""
    texts = [t for t in _table_strings(BROKER / "fixed_wording.py", "WORDING") if len(t) > 30]
    assert texts, "the table was not read"
    assert [t for t in texts if names_smd(t)] == []


def test_the_records_lanes_held_line_names_no_one_else() -> None:
    (line,) = _table_strings(JOBS / "records" / "assemble.py", "HELD_LINE")
    assert not names_smd(line)
