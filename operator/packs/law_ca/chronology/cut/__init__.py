"""The visit cut: one client's pages cut into visits by code before any fact is read.

Ported from the old route (``tasks.medchron.visits``), whose visit-first method scored 1 missing key fact
of 816 (docs/plans/chron-visit-first): its rules, thresholds and joins are copied, not imported, because
the pack imports only the standard library, ``document_deliverables.runs.api`` and itself. Until the old route is removed,
``runners/tasks/tests/test_chronology_cut_parity.py`` runs the same pages through both copies.

``signals`` (dates, openings, facility, encounter ids) -> ``labels`` (code's acceptance of a reader's
per-page date) -> ``sections`` (one file's lines by dated heading) -> ``held`` and ``carry`` (pages a kept
visit takes) -> ``cut`` (visits by date and facility, the partition invariant) -> ``prints`` (repeat
prints set aside inside a visit). The kind calls ``api.visits``.
"""

from packs.law_ca.chronology.cut.api import Part, Records, Span, Visit, cut_records, visits
from packs.law_ca.chronology.cut.cut import PartitionError

__all__ = ["Part", "PartitionError", "Records", "Span", "Visit", "cut_records", "visits"]
