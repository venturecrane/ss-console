"""Every limit on a request, what happens when it passes, and every way a request may end. Data only, and the only
home of these. No limit ever ends a request: a wait that runs out offers the work again, says so once, or leaves the
request ``stuck``, which is still owed.
"""

from __future__ import annotations

from dataclasses import dataclass

from control.intake.facts import KEPT_JOB

MIN, HOUR = 60.0, 3600.0

# -- the states a record may be in -----------------------------------------------------------------------------

LISTED = "listed"
WITH_OPERATOR = "with_operator"
OFFERED = "offered"
WITH_WORKSPACE = "with_workspace"
RETURNED = "returned"
FILED = "filed"
REPLIED = "replied"
STUCK = "stuck"
CLOSED = "closed"
OPEN = (LISTED, WITH_OPERATOR, OFFERED, WITH_WORKSPACE, STUCK, RETURNED, FILED, REPLIED)
#: While a record is here a later email may still join it; after, its result is already made.
JOINABLE = (LISTED, WITH_OPERATOR, OFFERED, WITH_WORKSPACE, STUCK)
#: While a record is here a correction joins it: it is the workspace's, and its result is not made yet.
CORRECTABLE = (OFFERED, WITH_WORKSPACE, STUCK)
#: While a record is here, no other record that may be the same ask is given to the workspace.
UNDER_WAY = (WITH_WORKSPACE, RETURNED, FILED, REPLIED)

# -- what opened it --------------------------------------------------------------------------------------------

EMAIL, CORRECTION = "email", "correction"

# -- the clock -------------------------------------------------------------------------------------------------

#: How often the driver ticks.
TICK_S = 15.0
#: Longer than this between ticks and the seat itself was down: no wait counts that time.
GAP_S = 8 * TICK_S

# -- how a wait ends -------------------------------------------------------------------------------------------

#: Steps that change no state: give it the same time again, or only say so.
EXTEND, FLAG = "extend", "flag"


@dataclass(frozen=True)
class Step:
    do: str  # a state to go to, or EXTEND or FLAG
    times: int | None = None  # how often this step may be taken for one request; None: every time
    alive: bool | None = None  # only while the workspace's heartbeat is fresh, or only while it is not
    flag: bool = False  # the Hourly Watch raises it


@dataclass(frozen=True)
class Limit:
    """Runs while the record is in ``states``: ``seconds`` from when it entered the first of them, or at once when its
    ``counts`` column reaches ``most``. When it passes, the first of ``then`` that may still be taken is."""

    states: tuple[str, ...]
    then: tuple[Step, ...]
    seconds: float = 0.0
    counts: str = ""
    most: int = 0
    unless: tuple[str, ...] = ()  # Intake classes it does not run for


_ONCE_MORE_THEN_STUCK = (Step(OFFERED, times=1), Step(STUCK, flag=True))
_SAY_SO = (Step(FLAG, times=1, flag=True),)

_WORK_OVER = (
    Step(EXTEND, times=1, alive=True),
    # Its worker is gone and no other took it up: nothing failed but the taking, so it stays on offer.
    Step(OFFERED, alive=False, flag=True),
    *_ONCE_MORE_THEN_STUCK,
)

# Nothing runs in ``stuck``: each offer after failed work is one more paid pass, so only a new email or a correction,
# which bring something new to look at, offer it again.
LIMITS: dict[str, Limit] = {
    "LISTED_S": Limit((LISTED,), _SAY_SO, seconds=45 * MIN),
    # A kind whose job runs on the seat is never the workspace's to do.
    "OPERATOR_ANSWER_S": Limit((WITH_OPERATOR,), (Step(OFFERED),), seconds=30 * MIN, unless=(KEPT_JOB,)),
    "OFFER_TAKE_S": Limit((OFFERED,), _SAY_SO, seconds=45 * MIN),
    "WORK_S": Limit((WITH_WORKSPACE,), _WORK_OVER, seconds=12 * HOUR),
    "RESULT_REFUSALS_MAX": Limit((WITH_WORKSPACE,), _ONCE_MORE_THEN_STUCK, counts="refusals", most=3),
    "FILE_S": Limit((RETURNED,), _SAY_SO, seconds=1 * HOUR),
    "REPLY_S": Limit((FILED,), _SAY_SO, seconds=1 * HOUR),
    "REQUEST_MAX_S": Limit(OPEN, _SAY_SO, seconds=24 * HOUR),
}

#: From an email's listing: with no verdict by then it is work.
INTAKE_S = 2 * MIN
#: Silent this long, the work may be taken by another; until one does, the first may still bring it back.
HEARTBEAT_LOST_S = 20 * MIN
#: How long a failed filing or reply waits before each next try. The last repeats: the tries have no end.
PAUSES = (1 * MIN, 5 * MIN, 15 * MIN, 30 * MIN)
#: A reply that did not say it was sent is only looked for until this old, never sent again sooner.
RESEND_AFTER_S = 1 * MIN
#: An Operator's reply still not found this long after is taken as not sent, and stops holding the request.
REPLY_LOST_S = 10 * MIN

#: Refusals of a result that are no failing of the work, so they do not count toward RESULT_REFUSALS_MAX.
NOT_COUNTED = frozenset({"new_mail", "mail_being_sorted", "bytes_missing", "answered_elsewhere"})
#: What stops a filing that trying again cannot mend: the workspace looks again, this many times for one request.
SEND_BACK = frozenset({"bytes_missing", "base_changed", "revised_file_gone", "folder_ambiguous", "folder_not_found"})
SEND_BACKS_MAX = 1
#: Less than this left of a request's money starts no more work on it; then the firm may be asked what it cannot do without.
LEAST_USD = 0.25
#: The same of a reply: the files it was to carry may not go, or are not the ones that were looked at.
REPLY_BACK = frozenset({"files_refused", "act_file_gone", "act_file_changed"})
#: What stops a correction for good: the firm has changed, or removed, the file it corrects. It is never overwritten.
STOPS_A_CORRECTION = frozenset({"base_changed", "revised_file_gone"})


# -- how a request ends ----------------------------------------------------------------------------------------

#: What the firm may be told at an ending: nothing, or one fixed sentence by its id. There is no sentence yet.
NOTHING = "none"
SENTENCES: dict[str, str] = {}


@dataclass(frozen=True)
class Ending:
    states: tuple[str, ...]  # where a request may end so
    firm: str = NOTHING  # or a key of SENTENCES
    flag: bool = False  # whether the Hourly Watch raises it
    answers: bool = True  # the mail it covers is dealt with; mail after that goes on a record of its own
    origin: str = ""  # only a record opened so


#: The closed list of close reasons.
ENDINGS: dict[str, Ending] = {
    "delivered": Ending((REPLIED,)),
    "answered": Ending((REPLIED,)),
    # The firm was asked something the work cannot go on without: its answer opens a record that follows this one.
    "asked_firm": Ending((REPLIED,)),
    # New versions were filed in place, and nobody was told.
    "corrected": Ending((FILED,), origin=CORRECTION),
    # Of a correction: the work showed that nothing was wrong. That is raised, to whoever thought so.
    "nothing_asked": Ending((LISTED, FILED)),
    "already_answered": Ending((FILED,)),
    "not_a_request": Ending((LISTED,)),
    # Given back to the route that was there before, which owes it from then on.
    "released": Ending(JOINABLE, answers=False),
}


def told() -> dict[str, float]:
    """The limits as ``offers`` serves them to the workspace: seconds, or the most a count may reach."""
    timed = {name: limit.most if limit.counts else limit.seconds for name, limit in LIMITS.items()}
    return {**timed, "HEARTBEAT_LOST_S": HEARTBEAT_LOST_S}
