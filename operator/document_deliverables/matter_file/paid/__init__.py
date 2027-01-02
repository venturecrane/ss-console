"""One paid-model session per task: the kit every paid kind of work opens.

Until wave 2 each paid kind of work (chronology, demand, drafting, litigation, case
file, negotiation, records) built the same five things by hand in its own
constructor: the rate card (an explicit path, else ``$TASKS_PRICING_JSON``, else
the seat's card), the task's usage ledger, the spend :class:`~tasks.budget.Budget`
over that ledger, the four :class:`~tasks.limits.Limits` and the
:class:`~tasks.llm.Doorway` every model request goes through. Seven copies of
one setup meant a change to how a task is priced or limited had to land seven
times. They now come from here, built exactly as each kind of work built them: the
kind of work still computes its own figures (its cap, its month, its rates) and its own
per-call and per-batch checks, and hands them in; this module only puts them
together.

``open_session`` is the whole setup for a kind of work whose doorway writes one ledger
in the task's data folder. The chronology prices several ledgers and builds a
doorway per stage from the firm's levers (``stages/base.py``), so it uses the
parts: :func:`load_pricing`, :func:`budget` and :meth:`Caps.limits`.
"""

from __future__ import annotations

from document_deliverables.matter_file.paid.session import (
    LEDGER_NAME,
    Caps,
    PaidSession,
    budget,
    load_pricing,
    open_session,
    pricing_path,
)

__all__ = ["LEDGER_NAME", "Caps", "PaidSession", "budget", "load_pricing", "open_session", "pricing_path"]
