"""The workspace's side of the hand-off: takes a request the seat offers, has the Lead do it, has the Checklist and the
Supervisor pass it, and gives it back (docs/plans/job-runner/control/hand-off-coordinator.md).

    tick.py     one pass over every request in hand, and one new one taken; run every minute by ops-control
    seat.py     the seat's answers, over whatever transport is handed in
    home.py     one request's folder: ``pass.json``, the thread, the Library and the profile lines
    lead.py     what the Lead is told, the forms it answers in, and the files made of its answer
    runs.py     a program started and left: the Lead's runs and the check's
    check.py    the check's program: ``flow.run`` until it has ended
    correct.py  SMD's word on delivered work, to the seat (ops-correct)
    wiring.py   everything handed in, and the parts of the flow made of it
    limits.py   every bound of this side
"""
