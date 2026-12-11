"""A pleadings and parties chart: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). Every title, date and name the chart states is listed with the page it
is printed on, and code finds each there (documents/cited.py) before the chart is filed. The firm asked for
this kind on 2026-12-03; it was made by hand that day.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import briefs, cited, job

KIND = briefs.Kind(
    words="pleadings and parties chart",
    needs=(
        "every pleading in the matter's file (each complaint, cross-complaint and amended pleading, and each "
        "amendment that names a Doe defendant's true name): its title as captioned, its filed date from the "
        "clerk's stamp, who filed it and whom it names, each name exactly as its caption prints it, and each "
        "party's counsel now, from the newest paper in the file that names them. An amended pleading takes the "
        "place of the one it amends: a party it no longer names is shown as no longer named by it, never as "
        "still a party to it. " + cited.LIST_VALUES
    ),
    questions={},
    check_also=(
        "Confirm every pleading in the file is on the chart, that the parties shown as current are the ones the "
        "newest amended pleading names, and that each party's counsel is the newest the file shows."
    ),
)
JOB = job.Job(cited.spec(KIND), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
