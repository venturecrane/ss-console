"""Every bound of the workspace's side, and its only home. The seat's own are served to it by ``offers``.

A wait that costs nothing and outlasts its bound lets the request go: the workspace falls silent on it, the seat offers
it again after ``HEARTBEAT_LOST_S``, and the seat's ``WORK_S`` ends that. One that costs money ends in a hold: nothing
more is spent, and the seat is told each tick that the request is still in hand.
"""

from __future__ import annotations

from control.coordinator.limits import LEAST_USD

MIN, HOUR = 60.0, 3600.0

#: Requests with a Lead or a check under way at once. One that is held counts for nothing.
AT_ONCE = 4

# -- let go --

#: How long one step may go on not being doable: the Lead not to be had, the folder not laid, the seat not taking it.
STEP_S = 2 * HOUR

# -- held --

#: One run of the Lead's, by the clock.
LEAD_S = 4 * HOUR
#: The Lead's runs for one pass, whatever for.
LEAD_RUNS = 16
#: Runs in a row that ended with no answer in form.
SILENT_RUNS = 3
#: Less than this left of the request's money starts no run.
LEAD_LEAST_USD = LEAST_USD
#: Times in a row a run was found gone with no ending.
LOST_RUNS = 3
#: The whole check of one attempt, by the clock; its own steps end far sooner (control/flow.py).
CHECK_S = 6 * HOUR

# -- the paid reading of a matter --

#: One run of it, by the clock, and what is left of that when it starts nothing more. One that did not end goes on
#: when it is asked for again; what it may cost is authored.
PREPARE_S = 6 * HOUR
PREPARE_LAST_S = 10 * MIN

# -- the pace --

#: Between two looks of a check that waits for a reader.
CHECK_EVERY_S = 20.0
#: After the work was taken back, how long its ending is asked about, and the Profile is asked to take
#: what was stated in it.
SETTLE_S = 48 * HOUR
