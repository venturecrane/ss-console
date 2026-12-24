"""The Hand-off Coordinator: one record per request, who holds it, a receipt for every pass, one filing door, one
reply door, one close and one clock (docs/plans/job-runner/control/: hand-off-coordinator.md, its amendment and its
critique, and decisions.md, which governs).

- ``limits``: every limit and every way a request may end, as data.
- ``schema``: the one SQLite file. ``machine``: the only writer of a record's state.
- ``attach``: which record an email is on. ``elsewhere``: the other records that may be the same ask.
- ``corrections``: SMD's word that delivered work is wrong.
- ``facts``: what Intake is told, and the seat's own checks (``Checks``), which are handed in. ``listing``: what its verdict does.
- ``coordinator``: the calls the mailbox, the Operator, the workspace and SMD make, and ``advance``.
- ``doors``: file, reply, close. ``clock``: what a limit running out does. ``read``: everything a reader may ask.
"""
