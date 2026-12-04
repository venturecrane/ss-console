"""The visit-first writer's cut: every visit cut out of the pages before any
writing, each written once from every print of it (docs/plans/chron-visit-first).

``signals`` (dates, openings, facility, encounter ids) -> ``sections`` (one
file's lines by dated heading) -> ``cut`` (visits by date + facility, the
partition invariant) -> ``prints`` (repeat prints set aside inside a visit)
-> ``packets`` (the writer's requests) -> ``record`` (visits.json).
``python -m jobs.medchron.visits measure <run dir>`` prints the counts.
"""
