"""A response to an Order to Show Cause: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). The court's values (the case number, the hearing's date, time and
department, each deadline the order sets) are listed with the page each is printed on, and code finds each
there (documents/cited.py) before the response is filed. The firm asked for this kind on 2026-12-03; it was
made by hand that day.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import briefs, cited, job

KIND = briefs.Kind(
    words="response to an Order to Show Cause",
    needs=(
        "the Order to Show Cause itself: its case number, the hearing's date, time and department, what the "
        "court orders a party to show cause about, and every deadline it sets. Answer each ground and each "
        "deadline the order names, each under its own heading where the firm's example has one. The reasons the "
        "response gives are the attorney's, from the request, in the attorney's words; where the request gives "
        "none, state only what the file shows (what was filed or served, and when) and highlight in yellow what "
        "the attorney must supply. When the file holds no such order, or more than one and the request does not "
        'say which, do not choose: stop with "order_needed". ' + cited.LIST_VALUES
    ),
    questions={
        "order_needed": (
            "the matter's file holds no Order to Show Cause, or more than one and the request does not say which"
        ),
    },
    check_also=(
        "Confirm the response answers every ground and every deadline the order names, and that its hearing "
        "date, time, department and case number are the order's."
    ),
)
JOB = job.Job(cited.spec(KIND), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
