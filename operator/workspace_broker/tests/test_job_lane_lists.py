"""Every kind of work list the broker holds equals operator/contracts/work-kinds.yaml.

The declaration is generated into ``workspace_broker/work_kinds.py``. Each list
below was a hand copy; this compares it with the generated constant (by the
column that says how it differs), so a kind of work added to the yaml and missed here,
or a hand list edited alone, fails.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import delivery_proof, fixed_wording, help_signals, reply_binding
from workspace_broker import work_kinds as jl

#: The kinds of work whose completion wakes a turn (the kinds a wake word names).
_WAKE_WORK_KINDS = {kind.removesuffix("_job") for kind in jl.WAKE_WORD_TASK_KIND.values()}


def test_every_work_kind_writes_a_delivery_proof_row() -> None:
    assert delivery_proof.WORK_KINDS == frozenset(jl.WORK_KINDS)


def test_the_reply_wording_work_kinds_are_the_work_kinds_that_wake_a_turn() -> None:
    woken = {
        kind: work_kind
        for kind, work_kind in fixed_wording.KIND_WORK_KIND.items()
        if kind not in reply_binding.CODE_ONLY_KINDS
    }
    assert woken == {jl.KIND_TASK_KIND[work_kind]: work_kind for work_kind in _WAKE_WORK_KINDS}
    assert fixed_wording.KIND_WORK_KIND["handover_job"] == "handover"


def test_reply_binding_names_every_waking_kind() -> None:
    # A code-only kind binds with no wake (its reply is the broker's task_note_send, handover_return.py).
    assert set(reply_binding._NOUN) == set(jl.WAKE_WORD_TASK_KIND.values()) | reply_binding.CODE_ONLY_KINDS
    # Every waking kind's ledger carries the reply mark (the chronology's since
    # 2026-11-13: records and medchron had no reply-once mark; a reply could go
    # out twice).
    assert (
        reply_binding._LEDGER_MARKED_KINDS == frozenset(jl.WAKE_WORD_TASK_KIND.values()) | reply_binding.CODE_ONLY_KINDS
    )


def test_the_help_review_reads_every_queued_work_kind_and_library_setup() -> None:
    assert set(help_signals.WORK_KINDS) == set(jl.QUEUED_KINDS) | {"library_setup"}
