"""The chronology ledger's ONE debit rule: which rows of ``medchron_tasks`` use the firm's cycle allowance
(pages, documents) and its month budget (cents). ``medchron_ledger`` runs these; they live here so the rule
and its history read as one piece. Read by ``medchron_ledger.debits`` as ``_DEBITS_SQL`` and
``_DEBITS_SQL_EXCLUDING`` (both names kept there for every reference that names them)."""

from __future__ import annotations

# ONE debit rule for pages, documents and cents: a task DEBITS THE MONTH IT WAS
# CREATED IN whenever it recorded cents, in whatever state it ended, or its
# delivery was recorded with `pages_debit`. Two halves:
#
# * `cents > 0`, any state, or `pages_debit = 1`. Counting delivered tasks only
#   (the rule before 2026-09-09) let a run that read thousands of pages and
#   spent real money leave no mark, because it held or failed after the money
#   had moved. A hold or failure at zero cents is not a debit: nothing was read
#   and nothing was spent. `pages_debit` (2026-12-07) is set by the delivery
#   record step (`tasks.medchron.deliver_by_smd`) on each delivery it records from
#   then on, and on a delivered row only: the firm's workspace reads a
#   chronology on SMD's Claude subscription, so its delivery carries no metered
#   cost, and its pages are the firm's all the same. A row recorded before the
#   flag existed has it 0 and counts exactly as it did; whether such a row's
#   pages count is the Captain's call about past work, never this rule's.
# * Keyed on `created_at`, NOT on the period the cents landed in. A period-of-
#   charge key was tried first and reverted the same day: `month_charged` is not
#   in PROJECTION, and PROJECTION's shape is pinned by the overlay's
#   `_MEDCHRON_TASKS_COLUMNS` this release, so the console could never see it.
#   A task created on the last day of a period whose cents land on the first day
#   of the next would then be debited to the new period on the seat and shown in
#   the old one on the console -- the two surfaces disagreeing about the same
#   period, which is the one thing this rule exists to prevent. Created-time
#   keying is a figure every surface can compute from a column every surface
#   already has. Period-of-charge keying was queued for "the next OVERLAY_REF
#   bump" on 2026-09-11 and has not been built through five bumps since; it
#   stays on ADR 0087's open list, and no bump is promised for it here.
#
# Since 2026-09-11 the period is the firm's BILLING CYCLE when one is authored
# (`cycle_window.py`), and the calendar month when none is. The predicate is a
# half-open range rather than a `substr(...)` prefix, which also lets it use
# `idx_medchron_tasks_created` -- the prefix form could not.
#
# Since 2026-09-16 a piece of WORK is debited once per window, however many
# launches it took (ADR 0087 amendment 2026-09-16). One chronology on the first
# client seat sat in the ledger as three `cents > 0` rows (a launch that died
# on a lost vendor document, then two relaunches while the runner's gates were
# fixed), so the month read 10,704 pages used for one 3,568-page package. The
# firm buys the chronology, not our launches. Rows group by `work_digest` (the
# matter, units, incident, injuries and selection of the envelope), with a row
# that predates the digest column standing as its own group -- never guessed
# into someone else's. Pages and documents take the group's MAX: the work read
# the file once, and the largest attempt is the one that read it. Cents SUM:
# every launch moved real money and SMD's cost telemetry must see all of it.
# An UPDATE (a different `selection`) is a different digest, so it debits its
# own pages and no more, which is what Exhibit A promises.
#
# The excluding form drops the whole work group of the named task, not one id:
# a resume of attempt two must not be metered against attempt one's pages any
# more than against its own.
#
# Both forms are written out in full rather than composed: a query built by
# concatenation reads as an injection risk to every scanner and every reviewer,
# even when every part is a literal.
#
# A redo's pages are never the firm's (2026-12-02, ``medchron_redo``): a row
# with ``redo_of`` set counts 0 pages and 0 documents in the allowance's debit
# from its submit on, whatever its ending; its cents stay in SMD's spend.
_DEBITS_SQL = (
    "SELECT COALESCE(SUM(p), 0) AS pages, COALESCE(SUM(d), 0) AS documents, "
    "COALESCE(SUM(c), 0) AS cents FROM ("
    "SELECT MAX(CASE WHEN redo_of IS NULL THEN pages ELSE 0 END) AS p, "
    "MAX(CASE WHEN redo_of IS NULL THEN documents ELSE 0 END) AS d, "
    "SUM(cents) AS c FROM medchron_tasks "
    "WHERE (cents > 0 OR pages_debit = 1) AND created_at >= ? AND created_at < ? "
    "GROUP BY COALESCE(work_digest, id))"
)
_DEBITS_SQL_EXCLUDING = (
    "SELECT COALESCE(SUM(p), 0) AS pages, COALESCE(SUM(d), 0) AS documents, "
    "COALESCE(SUM(c), 0) AS cents FROM ("
    "SELECT MAX(CASE WHEN redo_of IS NULL THEN pages ELSE 0 END) AS p, "
    "MAX(CASE WHEN redo_of IS NULL THEN documents ELSE 0 END) AS d, "
    "SUM(cents) AS c FROM medchron_tasks "
    "WHERE (cents > 0 OR pages_debit = 1) AND created_at >= ? AND created_at < ? "
    "AND COALESCE(work_digest, id) NOT IN "
    "(SELECT COALESCE(work_digest, id) FROM medchron_tasks WHERE id = ?) "
    "GROUP BY COALESCE(work_digest, id))"
)
