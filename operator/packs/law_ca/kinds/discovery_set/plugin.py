"""A set of written discovery our client propounds: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). Before the draft, the request planner reads who the sets go to and code
decides, once, which sets each party gets (documents/planned.py, documents/sets_decided.py); the draft makes one
set per line of that order. The drafter is told the order's Word sets and why, and the count the request states
and whether it waives the limit (documents/propounded.py ``told``). The check reads the set whole and confirms
the numbering, the addressee and the admissions about fault (``check_also``); code confirms from the Word files
themselves that each holds its own line's set, their counts against the request, the declaration for additional
discovery over 35, and that each admission about fault names the tortfeasor (``code_check``). It names no
exhibits.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

from packs.law_ca.documents import briefs, job, parts_order, planned, propounded

KIND = briefs.Kind(
    words="set of written discovery requests",
    needs=(
        "who each set goes to (the party the request names, as the pleadings name them) and what the "
        "pleadings put at issue. Ask only about what is at issue, one document for each set code names below, "
        "every request numbered in order and the definitions in the firm's own form. When the request names "
        "more than one party and does not say which one the set goes to, do not choose: stop with "
        '"set_unclear". Admissions about fault, negligence or liability ask about the conduct of the '
        "tortfeasor the pleadings name (the person whose conduct caused the harm), whoever the responding "
        "party is: in a case against an insurance carrier, the carrier is asked to admit the at-fault "
        'driver\'s negligence, never its own. In result.json give each set "count_asked" (the number the '
        "request asks for, the low end of a range, null when it names none), and give a set of requests for "
        'admission "tortfeasor" (their name as the pleadings give it), "responding_party" (as the pleadings '
        'give it) and "tortfeasor_words" (every word or defined term the set uses for the tortfeasor; "YOU" '
        "only when the responding party is the tortfeasor). Lay each set out in the order the firm's example "
        "has its parts (the requests, the signature, the declaration for additional discovery and the proof of "
        "service), wherever the example puts the declaration. Never write a placeholder where a fact belongs "
        '("NOT IN RECORD", "[INSERT DATE]", "TBD"): fill it from the matter\'s file, or leave that request out '
        'and list it, with what the file lacks, in that set\'s "left_out" in result.json.'
    ),
    questions={
        "set_unclear": "the request names more than one party without saying which one the set goes to",
    },
    check_also=(
        "Confirm the requests are numbered in order from 1 with no gap or repeat, that the set goes to "
        "the party the request names, and that every admission about fault, negligence or liability asks "
        "about the conduct of the tortfeasor the pleadings name, never the responding party's own unless "
        "the responding party is the tortfeasor."
    ),
    told=propounded.told,
)
# The request is planned before it is drafted (documents/planned.py): one set per line of the order, each for its
# party, held for SMD when the plan is not followed.
JOB = job.Job(
    dataclasses.replace(
        job.general(KIND),
        code_check=propounded.findings,
        code_codes=propounded.CODES,
        planned=True,
        hold_codes=(planned.NOT_FOLLOWED, parts_order.PARTS_OUT_OF_ORDER),
        # Form interrogatories: the court's form, filled by code (documents/forms_step.py).
        forms=True,
    ),
    Path(__file__).parent,
)
run_step = JOB.run_step
check_step = JOB.check_step
