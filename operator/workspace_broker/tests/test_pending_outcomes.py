"""How a held act and an operations request end, and who is told, once.

Two kinds of pending row end in a letter to the person who asked: an ACT nobody
said yes to in its day, and an OPERATIONS REQUEST SMD answered. A RULE is the
third kind of row and ends in no letter: it is recorded as stated.

* the window is read from the row's own kind, so no caller can widen it;
* an expiry MARKS the row rather than removing it, because a deleted row is a
  person who never hears back;
* the person who asked is told exactly once, and the mark that says so is
  written AFTER the send, so a failed send retries and a successful one cannot
  repeat;
* the same sentence stated twice is one row.

Every assertion here has its falsifier beside it.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.establishment import (
    MAX_OUTCOME_REASON,
    NOTIFY_CLAIM_STALE_SECONDS,
    OPS_REQUEST_LAPSED_ACTION_TYPE,
    OPS_REQUEST_RECORDED_ACTION_TYPE,
    OPS_REQUEST_RESOLVED_ACTION_TYPE,
    PROPOSAL_TTL_SECONDS,
    RULE_LAPSED_ACTION_TYPE,
    RULE_PROPOSED_ACTION_TYPE,
    RULE_TTL_SECONDS,
    TERMINAL_RETENTION_SECONDS,
    EstablishmentValidationError,
    PendingRuleStore,
    ttl_for_kind,
)
from workspace_broker.server import Broker
from workspace_broker.tests.broker_kit import _act, _broker, _call, _rows, _set

ADMIN = "christa@firm.com"
OTHER_ADMIN = "chris@firm.com"
PARALEGAL = "sarah@firm.com"
RULE = "In client letters, no pleasantries; keep that."

ACT = "Create a matter for Dana Reyes."
ORIGIN = json.dumps({"kind": "graph_message", "graph_message_id": "AAMkStatedIn0001="})


def _held(broker: Broker, text: str = ACT, instructed_by: str = PARALEGAL) -> dict:
    """An act held for a yes."""
    return broker.establishment.pending.get(_act(broker, text, by=instructed_by))


def _stated(broker: Broker, text: str = RULE, instructed_by: str = PARALEGAL) -> dict:
    """A rule the rule record step proposes; it commits in the same step."""
    return broker.establishment.propose(
        {
            "subject": {"output_class": "outbound", "property": "voice"},
            "text": text,
            "instructed_by": instructed_by,
            "source_ref": "msg-41",
        }
    )


def _refused(broker: Broker) -> dict:
    """An operations request SMD said no to."""
    asked = _ops_propose(broker)
    _ops_resolve(broker, asked["proposal_id"], "declined", reason="not in this package")
    return asked


def _age_out(broker: Broker, proposal_id: str) -> None:
    now = time.time()
    _set(broker, proposal_id, created_at=now - RULE_TTL_SECONDS - 60, expires_at=now - 60)


def _backdate_claim(broker: Broker, proposal_id: str, age_seconds: float) -> None:
    """Age an existing claim, the way a claimant that died would leave it."""
    _set(broker, proposal_id, notify_claimed_at=time.time() - age_seconds)


# ---------------------------------------------------------------------------
# TTL: a rule gets a week, an act keeps its day
# ---------------------------------------------------------------------------


def test_an_act_still_expires_in_a_day(tmp_path):
    """The falsifier for the widening. The Captain authorized the confirm ceiling
    for acts under a 24 h bound; a change that quietly moved acts onto the rule's
    week would widen a commitment nobody widened, and it would pass every other
    test in this file."""
    assert PROPOSAL_TTL_SECONDS == 86_400
    assert ttl_for_kind("tool_call") == 86_400
    assert ttl_for_kind("rule") == 7 * 86_400

    broker = _broker(tmp_path)
    store = broker.establishment.pending
    act = store.create(
        scope="act",
        subject={"tool": "mcp_smokeball_create_matter"},
        text="Create Smokeball matter",
        instructed_by=ADMIN,
        kind="tool_call",
        payload={"number": "OPS-1"},
    )
    assert act["expires_at"] - act["created_at"] == PROPOSAL_TTL_SECONDS

    rule = store.create(
        scope="firm_adjust",
        subject={"output_class": "outbound", "property": "voice"},
        text=RULE,
        instructed_by=PARALEGAL,
    )
    assert rule["expires_at"] - rule["created_at"] == RULE_TTL_SECONDS


def test_the_ttl_is_read_from_the_stored_kind_not_from_the_caller(tmp_path):
    """A row's window cannot be widened by asking. ``kind`` is the only input,
    and it is also what the readback and the commit path branch on."""
    broker = _broker(tmp_path)
    store = broker.establishment.pending
    row = store.create(
        scope="act",
        subject={"tool": "t"},
        text="x",
        instructed_by=ADMIN,
        kind="tool_call",
    )
    stored = store.get(row["proposal_id"])
    assert stored["kind"] == "tool_call"
    assert stored["expires_at"] - stored["created_at"] == PROPOSAL_TTL_SECONDS


# ---------------------------------------------------------------------------
# the sweep: expiry MARKS, it does not delete
# ---------------------------------------------------------------------------


def test_an_unanswered_act_lapses_and_the_row_survives_to_be_reported(tmp_path):
    broker = _broker(tmp_path)
    proposed = _held(broker)
    _age_out(broker, proposed["proposal_id"])

    broker.establishment.sweep()

    row = broker.establishment.pending.get(proposed["proposal_id"])
    assert row is not None, "a deleted row is a person who never hears back"
    assert row["lapsed_at"] is not None
    assert row["consumed_at"] is None and row["declined_at"] is None


def test_a_lapsed_row_is_deleted_once_it_is_older_than_the_retention(tmp_path):
    """The table still stays bounded. The tombstone outlives the window in which
    somebody could still be quoting the tag, and then goes."""
    broker = _broker(tmp_path)
    proposed = _held(broker)
    _age_out(broker, proposed["proposal_id"])
    broker.establishment.sweep()

    old = time.time() - TERMINAL_RETENTION_SECONDS - 60
    conn = sqlite3.connect(broker.db_path)
    try:
        conn.execute(
            "UPDATE pending_rules SET lapsed_at=? WHERE proposal_id=?",
            (old, proposed["proposal_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    assert broker.establishment.pending.sweep() == 1
    assert broker.establishment.pending.get(proposed["proposal_id"]) is None


def test_the_sweep_does_not_touch_a_row_that_already_ended(tmp_path):
    """Falsifier for the marking pass: a committed or declined row must not be
    re-marked as lapsed, or its state would depend on when a sweep happened to
    run rather than on what a person did."""
    broker = _broker(tmp_path)
    declined = _refused(broker)
    _age_out(broker, declined["proposal_id"])

    broker.establishment.sweep()

    row = broker.establishment.pending.get(declined["proposal_id"])
    assert row["declined_at"] is not None
    assert row["lapsed_at"] is None


# ---------------------------------------------------------------------------
# establish_decline
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# establish_pending: state, and the requester's unreported outcomes
# ---------------------------------------------------------------------------


def test_an_open_row_reads_as_open_and_unreported(tmp_path):
    broker = _broker(tmp_path)
    _held(broker)
    view = _call(broker, action="establish_pending", sender=PARALEGAL)["pending"][0]
    assert view["state"] == "open"
    assert view["lapse_notified"] is False
    assert view["declined_by"] is None


def test_outcomes_are_opt_in_so_an_older_seat_sees_only_confirmable_rows(tmp_path):
    """THE VERSION-SKEW FALSIFIER. This module ships in the seat image and the
    plugin that reads it ships at the pinned OVERLAY_REF; the two move in
    separate PRs. A seat running this broker under the older plugin must see
    exactly what it saw before, or it will offer the firm a rule that has
    already been refused."""
    broker = _broker(tmp_path)
    declined = _refused(broker)

    default_view = _call(broker, action="establish_pending", sender=PARALEGAL)
    assert default_view["pending"] == []

    asked = _call(broker, action="establish_pending", sender=PARALEGAL, include_outcomes=True)
    assert [p["proposal_id"] for p in asked["pending"]] == [declined["proposal_id"]]


def test_an_outcome_belongs_to_the_person_who_asked_not_to_the_administrator(tmp_path):
    """An administrator who is shown every lapse in the firm is being shown
    other people's business; the decline is news for the person who asked."""
    broker = _broker(tmp_path)
    proposed = _refused(broker)

    admin_view = _call(
        broker,
        action="establish_pending",
        sender=ADMIN,
        for_administrator=True,
        include_outcomes=True,
    )
    assert admin_view["pending"] == []


def test_the_sweeper_can_ask_what_ended_unreported_across_the_seat(tmp_path):
    """The one query with no sender, and the reason it has to exist: a lapse has
    nobody in front of it. Waiting for the requester's next message would make
    the report depend on them continuing to talk to an Operator that has just
    gone silent on them."""
    broker = _broker(tmp_path)
    mine = _held(broker)
    theirs = _held(broker, instructed_by="dana@firm.com")
    _age_out(broker, mine["proposal_id"])
    _age_out(broker, theirs["proposal_id"])
    broker.establishment.sweep()

    result = _call(broker, action="establish_pending", include_outcomes=True)
    by_id = {p["proposal_id"]: p for p in result["pending"]}
    assert set(by_id) == {mine["proposal_id"], theirs["proposal_id"]}
    # Each row still names its own author, which is what keeps the sweeper's
    # note going to the person who asked and to nobody else.
    assert by_id[mine["proposal_id"]]["instructed_by"] == PARALEGAL
    assert by_id[theirs["proposal_id"]]["instructed_by"] == "dana@firm.com"


def test_the_seat_wide_query_returns_nothing_confirmable(tmp_path):
    """FALSIFIER for the widening this could have been. A senderless listing
    that included OPEN rows would be a second way to reach somebody else's
    pending rule; it returns terminal rows only."""
    broker = _broker(tmp_path)
    open_row = _held(broker)
    declined = _refused(broker)

    result = _call(broker, action="establish_pending", include_outcomes=True)
    ids = [p["proposal_id"] for p in result["pending"]]
    assert ids == [declined["proposal_id"]]
    assert open_row["proposal_id"] not in ids


def test_a_senderless_listing_without_the_flag_is_still_refused(tmp_path):
    """The old shape is unchanged: no sender and no flag is a malformed call,
    not an invitation to list the seat."""
    broker = _broker(tmp_path)
    _held(broker)
    with pytest.raises(EstablishmentValidationError, match="sender"):
        _call(broker, action="establish_pending")


def test_include_outcomes_must_be_a_boolean(tmp_path):
    broker = _broker(tmp_path)
    with pytest.raises(EstablishmentValidationError, match="include_outcomes"):
        _call(broker, action="establish_pending", sender=PARALEGAL, include_outcomes="yes")


# ---------------------------------------------------------------------------
# establish_lapse_notified
# ---------------------------------------------------------------------------


def test_reporting_a_lapse_marks_it_and_writes_one_row(tmp_path):
    broker = _broker(tmp_path)
    proposed = _held(broker)
    _age_out(broker, proposed["proposal_id"])
    broker.establishment.sweep()

    result = _call(broker, action="establish_lapse_notified", proposal_id=proposed["proposal_id"])
    assert result["state"] == "lapsed"

    rows = _rows(broker, RULE_LAPSED_ACTION_TYPE)
    assert len(rows) == 1
    metadata = json.loads(rows[0]["metadata"])
    assert metadata["proposal_id"] == proposed["proposal_id"]
    assert metadata["instructed_by"] == PARALEGAL
    assert RULE not in rows[0]["metadata"]


def test_a_reported_outcome_leaves_the_requesters_list(tmp_path):
    broker = _broker(tmp_path)
    proposed = _held(broker)
    _age_out(broker, proposed["proposal_id"])
    broker.establishment.sweep()
    _call(broker, action="establish_lapse_notified", proposal_id=proposed["proposal_id"])

    result = _call(broker, action="establish_pending", sender=PARALEGAL, include_outcomes=True)
    assert result["pending"] == []


def test_an_outcome_is_reported_exactly_once(tmp_path):
    """THE FALSIFIER for the second note. A seat that retries must lose the race
    and send nothing, or the person who asked hears the same bad news twice."""
    broker = _broker(tmp_path)
    proposed = _held(broker)
    _age_out(broker, proposed["proposal_id"])
    broker.establishment.sweep()
    _call(broker, action="establish_lapse_notified", proposal_id=proposed["proposal_id"])

    with pytest.raises(EstablishmentValidationError, match="already reported"):
        _call(broker, action="establish_lapse_notified", proposal_id=proposed["proposal_id"])
    assert len(_rows(broker, RULE_LAPSED_ACTION_TYPE)) == 1


def test_an_open_act_has_no_outcome_to_report(tmp_path):
    broker = _broker(tmp_path)
    proposed = _held(broker)
    with pytest.raises(EstablishmentValidationError, match="still open"):
        _call(broker, action="establish_lapse_notified", proposal_id=proposed["proposal_id"])
    assert _rows(broker, RULE_LAPSED_ACTION_TYPE) == []


def test_an_unknown_proposal_has_no_outcome_to_report(tmp_path):
    broker = _broker(tmp_path)
    with pytest.raises(EstablishmentValidationError, match="nothing to report"):
        _call(broker, action="establish_lapse_notified", proposal_id="deadbeef")


# ---------------------------------------------------------------------------
# duplicate propose
# ---------------------------------------------------------------------------


def test_the_same_sentence_twice_returns_the_rule_already_committed(tmp_path):
    broker = _broker(tmp_path)
    first = _stated(broker)
    _commit(broker, first["proposal_id"])
    second = _stated(broker)

    assert second["duplicate_of"] == first["proposal_id"]
    assert second["already_recorded"] is True
    # Nothing was created and nothing was recorded: one rule, one row.
    assert len(_rows(broker, RULE_PROPOSED_ACTION_TYPE)) == 1


def test_a_first_proposal_says_plainly_that_it_is_not_a_duplicate(tmp_path):
    broker = _broker(tmp_path)
    assert _stated(broker)["duplicate_of"] is None


def test_a_different_sentence_is_a_different_request(tmp_path):
    """FALSIFIER. Deduplication that swallowed a genuinely new rule would be far
    worse than the double page it prevents."""
    broker = _broker(tmp_path)
    first = _stated(broker)
    _commit(broker, first["proposal_id"])
    second = _stated(broker, text="Name the deadline in the first paragraph.")

    assert second["duplicate_of"] is None
    assert second["proposal_id"] != first["proposal_id"]
    assert len(_rows(broker, RULE_PROPOSED_ACTION_TYPE)) == 2


def test_two_people_asking_for_the_same_thing_are_two_requests(tmp_path):
    """Same sentence, different author. Collapsing them would attribute one
    person's rule to another and leave the second person with nothing pending."""
    broker = _broker(tmp_path)
    first = _stated(broker)
    _commit(broker, first["proposal_id"])
    second = _stated(broker, instructed_by="dana@firm.com")

    assert second["duplicate_of"] is None
    assert second["proposal_id"] != first["proposal_id"]


def test_a_rule_can_be_stated_again_after_it_lapsed(tmp_path):
    """Deduplication is against COMMITTED rules only. A refused or lapsed request must
    be re-raisable, or a "no" today would silently be a "no" forever."""
    broker = _broker(tmp_path)
    declined = _refused(broker)

    again = _stated(broker)
    assert again["duplicate_of"] is None
    assert again["proposal_id"] != declined["proposal_id"]

    _age_out(broker, again["proposal_id"])
    broker.establishment.sweep()
    third = _stated(broker)
    assert third["duplicate_of"] is None
    assert third["proposal_id"] != again["proposal_id"]


# ---------------------------------------------------------------------------
# migration
# ---------------------------------------------------------------------------


def test_a_table_written_before_this_change_gains_the_columns_and_reads_as_open(tmp_path):
    """The additive-ALTER idiom, exercised rather than asserted. A seat that
    proposed a rule last week keeps that row, and it reads as what it is: still
    waiting on somebody."""
    db_path = tmp_path / "pending.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE pending_rules ("
            "proposal_id TEXT PRIMARY KEY, scope TEXT NOT NULL, subject_json TEXT NOT NULL, "
            "text TEXT NOT NULL, text_sha256 TEXT NOT NULL, instructed_by TEXT NOT NULL, "
            "for_admin INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, "
            "expires_at REAL NOT NULL, consumed_at REAL, consumed_run_id TEXT)"
        )
        conn.execute(
            "INSERT INTO pending_rules (proposal_id, scope, subject_json, text, "
            "text_sha256, instructed_by, for_admin, created_at, expires_at) "
            "VALUES ('aaaaaaaa', 'firm_adjust', '{}', ?, 'sha', ?, 1, ?, ?)",
            (RULE, PARALEGAL, time.time(), time.time() + 3600),
        )
        conn.commit()
    finally:
        conn.close()

    store = PendingRuleStore(db_path)
    row = store.get("aaaaaaaa")
    assert row["declined_at"] is None
    assert row["lapsed_at"] is None
    assert row["lapse_notified_at"] is None
    assert row["kind"] == "rule"
    assert store.open_for(PARALEGAL, True) == []  # a rule: nobody confirms one, and the sweep ends it
    store.sweep()
    assert store.get("aaaaaaaa")["lapsed_at"] is None  # no ledger to tell SMD through: it waits for a sweep that can
    store.sweep(ledger=_broker(tmp_path).ledger)
    assert store.get("aaaaaaaa")["lapse_notified_at"] is not None


# ---------------------------------------------------------------------------
# The fourth outcome: a rule that was APPLIED (ss-console#2546 follow-up)
#
# LIVE DEFECT (pilot, 2026-08-22T20:31Z, overlay 119f6bf). A non-admin stated a
# firm rule, an administrator replied "apply that", the submit was accepted at
# 20:31:32Z and the intake installed it at 20:31:52Z. The person who asked was
# never told. Two reasons, and both are broker-side:
#
# * the seat looked the row up by id straight after committing it, to learn
#   whether it was for_admin and who had asked -- and the by-id lookup returned
#   open rows only, so committing the rule is exactly what made it invisible;
# * the install result is a ONE-SHOT read, so whether a rule went into force
#   survived for a single call and then existed nowhere queryable. No later path
#   could recover it, which is why there was no fallback to catch the miss.
#
# So: the lookup answers "what became of this" when asked to, an observed
# install is stamped on the proposal, and an installed rule joins declined and
# lapsed as an outcome its author is owed a note about. The line these tests
# hold is that INSTALLED is not COMMITTED -- between them sit a converge window
# and a failure mode, and only the first entitles anyone to say "in effect".
# ---------------------------------------------------------------------------


def _commit(broker: Broker, proposal_id: str, run_id: str = "run-install-1") -> str:
    """Take a proposal the way a confirmed submit does: consume it, naming the run."""
    assert broker.establishment.pending.consume(proposal_id, run_id)
    return run_id


def _write_result(broker: Broker, run_id: str, status: str = "installed") -> None:
    (broker.establishment.results_dir / f"{run_id}.json").write_text(
        json.dumps({"status": status, "phase": "install", "scope": "firm_adjust"})
    )


def _status(broker: Broker, run_id: str):
    return _call(broker, action="establish_status", run_id=run_id)


def test_a_committed_act_is_visible_to_a_lookup_that_asks_for_outcomes(tmp_path):
    """THE LIVE DEFECT, in one assertion. The seat asks the broker about the rule
    it has just committed, and gets the row."""
    broker = _broker(tmp_path)
    proposal_id = _held(broker)["proposal_id"]
    _commit(broker, proposal_id)

    found = _call(
        broker,
        action="establish_pending",
        proposal_id=proposal_id,
        include_outcomes=True,
    )["pending"]
    assert [r["proposal_id"] for r in found] == [proposal_id]
    assert found[0]["state"] == "committed"
    assert found[0]["instructed_by"] == PARALEGAL


def test_the_old_lookup_still_answers_the_old_question(tmp_path):
    """The falsifier for the change above, and the compatibility guarantee: a
    caller that does not ask for outcomes still sees confirmable rows only, so a
    seat running the old plugin is handed exactly what it was handed before."""
    broker = _broker(tmp_path)
    proposal_id = _held(broker)["proposal_id"]
    assert _call(broker, action="establish_pending", proposal_id=proposal_id)["pending"]

    _commit(broker, proposal_id)
    assert _call(broker, action="establish_pending", proposal_id=proposal_id)["pending"] == []


def test_reading_an_installed_result_stamps_the_proposal(tmp_path):
    """The one-shot read leaves something behind. Without this the fact that a
    rule went into force lives for exactly one call."""
    broker = _broker(tmp_path)
    proposal_id = _stated(broker)["proposal_id"]
    run_id = _commit(broker, proposal_id)
    _write_result(broker, run_id)

    assert _status(broker, run_id)["result"]["status"] == "installed"
    assert broker.establishment.pending.get(proposal_id)["installed_at"] is not None


def test_a_result_that_is_not_installed_stamps_nothing(tmp_path):
    """The falsifier. A run that failed its write gates must not leave the
    proposal looking like a rule in force."""
    broker = _broker(tmp_path)
    proposal_id = _stated(broker)["proposal_id"]
    run_id = _commit(broker, proposal_id)
    _write_result(broker, run_id, status="refused")

    assert _status(broker, run_id)["result"]["status"] == "refused"
    assert broker.establishment.pending.get(proposal_id)["installed_at"] is None


def test_the_stamp_follows_the_run_the_broker_itself_recorded(tmp_path):
    """A result for a run no proposal was committed under stamps nothing. The
    link is consumed_run_id, written by the broker at commit, so no request field
    can point an install at somebody else's rule."""
    broker = _broker(tmp_path)
    proposal_id = _stated(broker)["proposal_id"]
    _commit(broker, proposal_id, run_id="run-mine")
    _write_result(broker, "run-someone-elses")

    assert _status(broker, "run-someone-elses")["result"]["status"] == "installed"
    assert broker.establishment.pending.get(proposal_id)["installed_at"] is None


def test_two_reads_of_one_result_stamp_once(tmp_path):
    """mark_installed is conditional, like every other mark here."""
    broker = _broker(tmp_path)
    proposal_id = _stated(broker)["proposal_id"]
    run_id = _commit(broker, proposal_id)
    store = broker.establishment.pending

    assert store.mark_installed(run_id) == proposal_id
    stamped = store.get(proposal_id)["installed_at"]
    assert store.mark_installed(run_id) == ""
    assert store.get(proposal_id)["installed_at"] == stamped


def test_an_uncommitted_proposal_cannot_be_stamped_installed(tmp_path):
    """Nothing installs a rule an administrator never applied."""
    broker = _broker(tmp_path)
    _stated(broker)
    assert broker.establishment.pending.mark_installed("run-nothing-committed") == ""


def test_a_table_written_before_the_column_reads_as_not_installed(tmp_path):
    """The additive-ALTER idiom again, exercised rather than asserted."""
    db_path = tmp_path / "pending-old.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE pending_rules ("
            "proposal_id TEXT PRIMARY KEY, scope TEXT NOT NULL, subject_json TEXT NOT NULL, "
            "text TEXT NOT NULL, text_sha256 TEXT NOT NULL, instructed_by TEXT NOT NULL, "
            "for_admin INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, "
            "expires_at REAL NOT NULL, consumed_at REAL, consumed_run_id TEXT)"
        )
        conn.execute(
            "INSERT INTO pending_rules (proposal_id, scope, subject_json, text, "
            "text_sha256, instructed_by, for_admin, created_at, expires_at, "
            "consumed_at, consumed_run_id) "
            "VALUES ('bbbbbbbb', 'firm_adjust', '{}', ?, 'sha', ?, 1, ?, ?, ?, 'run-old')",
            (RULE, PARALEGAL, time.time(), time.time() + 3600, time.time()),
        )
        conn.commit()
    finally:
        conn.close()

    store = PendingRuleStore(db_path)
    assert store.get("bbbbbbbb")["installed_at"] is None
    assert store.unreported_outcomes_for(None) == []
    assert store.mark_installed("run-old") == "bbbbbbbb"
    assert [r["proposal_id"] for r in store.unreported_outcomes_for(None)] == []  # a rule: nobody is written to


# ---------------------------------------------------------------------------
# operations requests (ss-console#2546, the second half)
#
# A routine, a schedule, a channel, a memory setting, an autonomy level, an
# on/off. ADR 0085's 2026-08-22 amendment puts every one of those with SMD, so
# the firm cannot confirm one and there is nothing here to commit. What the row
# is for is the other half: somebody asked, SMD was emailed, and the person who
# asked has to hear the answer.
#
# The tests split three ways, and the middle group is the one that matters most.
# First, that a request is recorded and tagged as its own thing. Second, that it
# is NOT a rule -- three independent refusals, each exercised, because "the firm
# accidentally installed a routine change by saying yes" is the failure this
# feature could plausibly produce. Third, that each of the three answers writes
# the columns the seat's existing sweeper reads, so the requester is told through
# the path that already works rather than through a second one.
# ---------------------------------------------------------------------------

OPS_TEXT = "Send me a digest of open matters every Monday morning."
SMD = "scott@smd.services"
SMD_DESK = "team@smd.services"


def _ops_propose(broker: Broker, **over):
    request = {
        "action": "ops_propose",
        "text": OPS_TEXT,
        "instructed_by": PARALEGAL,
        "source_ref": "msg-70",
    }
    request.update(over)
    return _call(broker, **request)


def _ops_resolve(broker: Broker, proposal_id: str, outcome: str, **over):
    request = {
        "action": "ops_resolve",
        "proposal_id": proposal_id,
        "outcome": outcome,
        "resolved_by": SMD,
        "source_ref": "msg-71",
    }
    request.update(over)
    return _call(broker, **request)


def test_an_operations_request_is_recorded_under_its_own_tag(tmp_path):
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    assert recorded["ok"] is True
    assert recorded["kind"] == "ops_request"
    assert recorded["duplicate_of"] is None
    # The tag word is the whole point of the readback: a person answering
    # "[ops 1a2b3c4d]" is answering a request SMD makes, and a person answering
    # "[rule ...]" is applying the firm's own standard. Binding an answer to the
    # wrong one of those is the failure the distinct words exist to prevent.
    assert recorded["readback"] == f"[ops {recorded['proposal_id']}] {OPS_TEXT}"
    assert "[rule" not in recorded["readback"]

    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row["kind"] == "ops_request"
    assert row["scope"] == "ops"
    assert row["instructed_by"] == PARALEGAL


def test_an_operations_request_gets_a_week_not_the_acts_day(tmp_path):
    """It is emailed to a person at SMD who may be with a client all day. The
    falsifier beside it is the act, which must NOT have moved."""
    assert ttl_for_kind("ops_request") == RULE_TTL_SECONDS
    assert ttl_for_kind("tool_call") == PROPOSAL_TTL_SECONDS

    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    assert recorded["expires_at"] == pytest.approx(time.time() + RULE_TTL_SECONDS, abs=30)


def test_the_recorded_row_carries_ids_and_never_the_request(tmp_path):
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    rows = _rows(broker, OPS_REQUEST_RECORDED_ACTION_TYPE)
    assert len(rows) == 1
    metadata = json.loads(rows[0]["metadata"])
    assert metadata["proposal_id"] == recorded["proposal_id"]
    assert metadata["instructed_by"] == PARALEGAL
    assert metadata["source_ref"] == "msg-70"
    assert metadata["text_sha256"]
    assert OPS_TEXT not in rows[0]["metadata"]
    # And it is not filed as a rule: an audit reader asking "who decided this"
    # must not find a routine change under the type the firm's own rules use.
    assert _rows(broker, RULE_PROPOSED_ACTION_TYPE) == []


def test_the_same_request_twice_records_one_row_and_pages_smd_once(tmp_path):
    """A retried mail client must not put two tags in front of SMD, only one of
    which answering would close."""
    broker = _broker(tmp_path)
    first = _ops_propose(broker)
    second = _ops_propose(broker)

    assert second["duplicate_of"] == first["proposal_id"]
    assert second["proposal_id"] == first["proposal_id"]
    assert len(_rows(broker, OPS_REQUEST_RECORDED_ACTION_TYPE)) == 1

    # The falsifier: a genuinely different request still gets its own row.
    third = _ops_propose(broker, text="Turn the Friday reminder off.")
    assert third["duplicate_of"] is None
    assert third["proposal_id"] != first["proposal_id"]
    assert len(_rows(broker, OPS_REQUEST_RECORDED_ACTION_TYPE)) == 2


# --- an operations request is not a rule, in three independent ways --------


def test_a_yes_cannot_commit_an_operations_request(tmp_path):
    """The first of the three refusals, and the one a person could actually
    trip: an open ops row plus a submit naming it. The message says the true
    thing rather than complaining about a scope mismatch."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    with pytest.raises(EstablishmentValidationError, match="operations request"):
        _call(
            broker,
            action="act_claim",
            proposal_id=recorded["proposal_id"],
            instructed_by=ADMIN,
            source_ref="msg-99",
        )

    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row["consumed_at"] is None


def test_consume_cannot_end_an_operations_request(tmp_path):
    """The third refusal, and the structural one: straight at the store, past
    every named check above it. ``consume`` is what turns a row into something
    the firm committed, and no route may reach it with this kind."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    store = broker.establishment.pending

    assert store.consume(recorded["proposal_id"], "run-forged") is False
    assert store.get(recorded["proposal_id"])["consumed_at"] is None

    # The falsifier: the same call on a rule row does consume it, so the guard
    # is refusing the kind rather than refusing everything.
    rule = _stated(broker)
    assert store.consume(rule["proposal_id"], "run-real") is True


@pytest.mark.parametrize("for_admin", [0, 1])
def test_a_request_smd_did_is_reported_once_whatever_the_old_column_says(tmp_path, for_admin):
    broker = _broker(tmp_path)
    asked = _ops_propose(broker)["proposal_id"]
    _ops_resolve(broker, asked, "done")
    _set(broker, asked, for_admin=for_admin)

    def unreported():
        return [r["proposal_id"] for r in _call(broker, action="establish_pending", include_outcomes=True)["pending"]]

    assert unreported() == [asked]
    _call(broker, action="establish_lapse_notified", proposal_id=asked)
    assert unreported() == []


def test_an_operations_request_is_never_offered_as_something_to_confirm(tmp_path):
    """``open_for`` answers "what may this sender confirm". An ops row is
    for_admin, so without the kind clause every administrator on the seat would
    be handed a routine change in the list a "yes" applies to."""
    broker = _broker(tmp_path)
    ops = _ops_propose(broker)
    rule = _held(broker)

    for sender, include in ((ADMIN, True), (PARALEGAL, False)):
        listed = _call(
            broker,
            action="establish_pending",
            sender=sender,
            for_administrator=include,
        )["pending"]
        ids = [row["proposal_id"] for row in listed]
        assert ops["proposal_id"] not in ids
        # The falsifier beside it: the rule proposed in the same breath IS
        # listed, so the empty answer above is the kind being excluded rather
        # than the query returning nothing.
        assert rule["proposal_id"] in ids

    # It is still readable by id, which is how the seat fetches it to answer.
    looked_up = _call(
        broker,
        action="establish_pending",
        proposal_id=ops["proposal_id"],
        include_outcomes=True,
    )["pending"]
    assert [row["proposal_id"] for row in looked_up] == [ops["proposal_id"]]
    assert looked_up[0]["kind"] == "ops_request"
    assert looked_up[0]["state"] == "open"
    assert looked_up[0]["ask_sent"] is False


# --- the three answers ------------------------------------------------------


def test_smd_saying_done_ends_it_and_leaves_the_requester_owed_a_note(tmp_path):
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    answered = _ops_resolve(broker, recorded["proposal_id"], "done")

    assert answered["outcome"] == "done"
    assert answered["state"] == "committed"
    # Who to tell, and what they asked for. The seat composes the notice from
    # these, never from anything on the wire.
    assert answered["instructed_by"] == PARALEGAL
    assert answered["resolved_by"] == SMD
    assert answered["text"] == OPS_TEXT
    assert answered["reason"] is None

    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row["consumed_at"] is not None
    assert row["installed_at"] is not None
    assert row["consumed_run_id"] is None
    assert row["resolved_by"] == SMD

    # THE ASSERTION THAT MATTERS: the seat's existing sweeper query picks it up.
    # Without installed_at this row would end in the same silence the whole
    # issue exists to end.
    owed = broker.establishment.pending.unreported_outcomes_for(None)
    assert [r["proposal_id"] for r in owed] == [recorded["proposal_id"]]


def test_smd_saying_no_carries_the_reason_they_wrote(tmp_path):
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    answered = _ops_resolve(
        broker,
        recorded["proposal_id"],
        "declined",
        reason="not in this package",
    )

    assert answered["state"] == "declined"
    assert answered["reason"] == "not in this package"
    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row["declined_at"] is not None
    assert row["declined_by"] == SMD
    assert row["outcome_reason"] == "not in this package"
    owed = broker.establishment.pending.unreported_outcomes_for(None)
    assert [r["proposal_id"] for r in owed] == [recorded["proposal_id"]]


def test_a_withdrawn_request_tells_the_requester_nothing(tmp_path):
    """The seat could not get the request out of the building. Nothing is sent,
    because nothing was ever asked -- and the requester already heard that, in
    the refusal they got in the same turn."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    answered = _ops_resolve(broker, recorded["proposal_id"], "withdrawn")

    assert answered["state"] == "lapsed"
    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row["lapsed_at"] is not None
    assert row["lapse_notified_at"] is not None, "an unmarked row would mail a lapse notice"
    assert broker.establishment.pending.unreported_outcomes_for(None) == []


def test_a_request_is_answered_once(tmp_path):
    """Enforced by the database, not by a read-then-write two SMD replies could
    interleave. The person who asked is told once, and told one thing."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    _ops_resolve(broker, recorded["proposal_id"], "done")

    with pytest.raises(EstablishmentValidationError, match="already answered"):
        _ops_resolve(broker, recorded["proposal_id"], "declined", reason="changed my mind")

    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row["declined_at"] is None
    assert len(_rows(broker, OPS_REQUEST_RESOLVED_ACTION_TYPE)) == 1


def test_ops_resolve_refuses_a_rule(tmp_path):
    """The mirror of the decline refusal. A firm rule is answered by an
    administrator of the firm; SMD answering one through this verb would put an
    SMD address in ``declined_by`` on a decision SMD never made."""
    broker = _broker(tmp_path)
    proposed = _stated(broker)

    with pytest.raises(EstablishmentValidationError, match="not an operations request"):
        _ops_resolve(broker, proposed["proposal_id"], "declined", reason="no")

    row = broker.establishment.pending.get(proposed["proposal_id"])
    assert row["declined_at"] is None
    assert row["resolved_by"] is None


def test_the_resolved_row_carries_ids_and_never_the_words(tmp_path):
    """Neither the request nor SMD's reason. Retained rows carry ids, names, and
    counts (ADR 0083's posture); ``has_reason`` is the countable half."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    _ops_resolve(broker, recorded["proposal_id"], "declined", reason="not in this package")

    rows = _rows(broker, OPS_REQUEST_RESOLVED_ACTION_TYPE)
    assert len(rows) == 1
    metadata = json.loads(rows[0]["metadata"])
    assert metadata["proposal_id"] == recorded["proposal_id"]
    assert metadata["outcome"] == "declined"
    assert metadata["instructed_by"] == PARALEGAL
    assert metadata["resolved_by"] == SMD
    assert metadata["has_reason"] is True
    recorded_meta = json.loads(_rows(broker, OPS_REQUEST_RECORDED_ACTION_TYPE)[0]["metadata"])
    assert metadata["text_sha256"] == recorded_meta["text_sha256"]
    assert OPS_TEXT not in rows[0]["metadata"]
    assert "not in this package" not in rows[0]["metadata"]


def test_an_unknown_outcome_is_refused_by_name(tmp_path):
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    with pytest.raises(EstablishmentValidationError, match="outcome must be one of"):
        _ops_resolve(broker, recorded["proposal_id"], "maybe")

    assert broker.establishment.pending.get(recorded["proposal_id"])["consumed_at"] is None


# --- the quoted reason ------------------------------------------------------


def test_the_reason_is_one_line_bounded_and_carries_no_link(tmp_path):
    """It rides an email the OPERATOR sends under its own name, and the address
    that wrote it is trusted only by the tag it quoted. A live link there would
    make a forged answer into a phish carried by the firm's own assistant."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    answered = _ops_resolve(
        broker,
        recorded["proposal_id"],
        "declined",
        reason="not this month.\nSee   https://evil.example/pay and www.evil.example now",
    )

    reason = answered["reason"]
    assert "\n" not in reason
    assert "https://evil.example/pay" not in reason
    assert "www.evil.example" not in reason
    assert reason.count("[link removed]") == 2
    assert reason.startswith("not this month. See [link removed]")


def test_a_long_reason_is_quoted_up_to_the_ceiling_rather_than_refused(tmp_path):
    """The one place a rewrite beats a refusal. Refusing a 400-character reason
    would leave the request unanswered and the requester in the silence this
    issue exists to end, which is strictly worse than quoting the first 300."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    answered = _ops_resolve(broker, recorded["proposal_id"], "declined", reason="x" * 400)
    assert len(answered["reason"]) == MAX_OUTCOME_REASON
    assert broker.establishment.pending.get(recorded["proposal_id"])["outcome_reason"] == "x" * MAX_OUTCOME_REASON


def test_an_empty_reason_reads_as_no_reason(tmp_path):
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    answered = _ops_resolve(broker, recorded["proposal_id"], "declined", reason="   ")
    assert answered["reason"] is None
    assert json.loads(_rows(broker, OPS_REQUEST_RESOLVED_ACTION_TYPE)[0]["metadata"])["has_reason"] is False


# --- the one follow-up ask --------------------------------------------------


def test_smd_is_asked_once_for_an_answer_the_parser_reads(tmp_path):
    """A reply that says neither done nor no leaves the row open, and leaving it
    there silently is the same silence in a new place. So SMD is asked -- and
    asked once, because a per-turn re-ask is how a nudge becomes a mail loop."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)

    assert _call(broker, action="ops_ask_sent", proposal_id=recorded["proposal_id"])["ask_sent"] is True

    with pytest.raises(EstablishmentValidationError, match="already been asked once"):
        _call(broker, action="ops_ask_sent", proposal_id=recorded["proposal_id"])

    view = _call(
        broker,
        action="establish_pending",
        proposal_id=recorded["proposal_id"],
        include_outcomes=True,
    )["pending"][0]
    assert view["ask_sent"] is True
    # Being asked again is not a decision, so it writes no ledger row.
    assert _rows(broker, OPS_REQUEST_RESOLVED_ACTION_TYPE) == []


def test_a_rule_cannot_be_marked_asked(tmp_path):
    broker = _broker(tmp_path)
    proposed = _stated(broker)
    with pytest.raises(EstablishmentValidationError, match="not an operations request"):
        _call(broker, action="ops_ask_sent", proposal_id=proposed["proposal_id"])


def test_an_answered_request_is_not_asked_again(tmp_path):
    """The ask is about an open row. Nudging SMD about a request they already
    answered is noise to the person who answered it."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    _ops_resolve(broker, recorded["proposal_id"], "done")

    with pytest.raises(EstablishmentValidationError, match="no longer open"):
        _call(broker, action="ops_ask_sent", proposal_id=recorded["proposal_id"])


# --- nobody answered --------------------------------------------------------


def test_an_unanswered_request_never_lapses_and_stays_answerable(tmp_path):
    """2026-12-12 (ops_owed.py): an operations request is SMD's decision, so the
    clock never ends it. Past the old week it is still open, no lapse is
    recorded or offered to the seat's letter sweeper, and SMD's late answer lands.
    The falsifier: an ACT past its day still lapses and writes RULE_LAPSED."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    _age_out(broker, recorded["proposal_id"])
    broker.establishment.sweep()

    row = broker.establishment.pending.get(recorded["proposal_id"])
    assert row is not None and row["lapsed_at"] is None
    assert broker.establishment.pending.unreported_outcomes_for(None) == []
    assert _rows(broker, OPS_REQUEST_LAPSED_ACTION_TYPE) == []

    answered = _ops_resolve(broker, recorded["proposal_id"], "done")
    assert answered["state"] == "committed"

    rule = _held(broker)
    _age_out(broker, rule["proposal_id"])
    broker.establishment.sweep()
    _call(broker, action="establish_lapse_notified", proposal_id=rule["proposal_id"])
    assert len(_rows(broker, RULE_LAPSED_ACTION_TYPE)) == 1
    assert _rows(broker, OPS_REQUEST_LAPSED_ACTION_TYPE) == []


def test_the_pending_view_carries_who_answered_and_what_they_wrote(tmp_path):
    """The seat composes the requester's notice off this view, so every field it
    needs has to survive the round trip."""
    broker = _broker(tmp_path)
    recorded = _ops_propose(broker)
    _ops_resolve(broker, recorded["proposal_id"], "declined", reason="not in this package")

    view = _call(
        broker,
        action="establish_pending",
        proposal_id=recorded["proposal_id"],
        include_outcomes=True,
    )["pending"][0]
    assert view["kind"] == "ops_request"
    assert view["state"] == "declined"
    assert view["instructed_by"] == PARALEGAL
    assert view["resolved_by"] == SMD
    assert view["outcome_reason"] == "not in this package"
    assert view["readback"] == f"[ops {recorded['proposal_id']}] {OPS_TEXT}"
    assert view["lapse_notified"] is False


def test_an_act_reads_back_with_none_of_the_operations_fields(tmp_path):
    """The additive columns mean nothing on an act, and the view must say so
    rather than leaving the seat to guess from a missing key."""
    broker = _broker(tmp_path)
    view = _call(broker, action="establish_pending", proposal_id=_held(broker)["proposal_id"])["pending"][0]
    assert view["resolved_by"] is None
    assert view["outcome_reason"] is None
    assert view["ask_sent"] is False


def test_a_table_written_before_the_operations_columns_still_reads(tmp_path):
    """The additive-ALTER idiom once more, exercised rather than asserted: a seat
    holding rules proposed last week keeps every one of them."""
    db_path = tmp_path / "pending-preops.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE pending_rules ("
            "proposal_id TEXT PRIMARY KEY, scope TEXT NOT NULL, subject_json TEXT NOT NULL, "
            "text TEXT NOT NULL, text_sha256 TEXT NOT NULL, instructed_by TEXT NOT NULL, "
            "for_admin INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, "
            "expires_at REAL NOT NULL, consumed_at REAL, consumed_run_id TEXT)"
        )
        conn.execute(
            "INSERT INTO pending_rules (proposal_id, scope, subject_json, text, "
            "text_sha256, instructed_by, for_admin, created_at, expires_at) "
            "VALUES ('cccccccc', 'firm_adjust', '{}', ?, 'sha', ?, 1, ?, ?)",
            (RULE, PARALEGAL, time.time(), time.time() + 3600),
        )
        conn.commit()
    finally:
        conn.close()

    store = PendingRuleStore(db_path)
    row = store.get("cccccccc")
    assert row["resolved_by"] is None
    assert row["outcome_reason"] is None
    assert row["ask_sent_at"] is None
    assert row["kind"] == "rule"
    # And the row takes a commit, which is what "the migration worked" means here.
    assert store.consume("cccccccc", "run-1") is True


# ---------------------------------------------------------------------------
# establish_notify_claim / establish_notify_release (ss-console#2546)
#
# LIVE DEFECT (pilot-smokeball, 2026-08-23, overlay fc8f88c1). The requester's
# outcome letter went TWICE, 12 s apart (vfy_01M0QK1927KP54R7J13J2TH3WZ). The
# seat runs the establishment plugin in two processes -- `hermes -p operator
# gateway run` (pid 658) and its child `hermes-smd-webhook-gate` (pid 1115) --
# each with its own sweeper thread. Both read the row as unreported, both sent,
# and only then did one of them mark it. overlay#315 had already added an
# in-process claim; on this seat that is two claims, one per process, and it
# held nothing.
#
# The mark is written after the send on purpose (a mark-first design trades a
# duplicate for a silence, and silence is the failure this issue exists to end),
# so the window between "decided to send" and "recorded as sent" is real and
# cannot be closed by reordering. What these tests hold is that the window has a
# HOLDER, that the holder lives in the one process both observers share, and
# that a holder which dies cannot freeze the letter forever.
# ---------------------------------------------------------------------------


def _claim(broker: Broker, proposal_id: str, claimed_by: str = "gateway"):
    return _call(
        broker,
        action="establish_notify_claim",
        proposal_id=proposal_id,
        claimed_by=claimed_by,
    )


def _release(broker: Broker, proposal_id: str):
    return _call(broker, action="establish_notify_release", proposal_id=proposal_id)


def _lapsed_row(broker: Broker) -> str:
    """An act nobody answered, swept, and therefore owed its author a letter."""
    proposed = _held(broker)
    _age_out(broker, proposed["proposal_id"])
    broker.establishment.sweep()
    return proposed["proposal_id"]


def _sweep_list(broker: Broker) -> list[str]:
    """What the seat's senderless sweeper is offered."""
    result = _call(broker, action="establish_pending", include_outcomes=True)
    return [row["proposal_id"] for row in result["pending"]]


def test_two_processes_race_for_one_letter_and_exactly_one_may_send(tmp_path):
    """THE DEFECT, reproduced at the seam that failed. Both observers see the row
    as unreported -- which is TRUE, neither has sent yet -- and both go to send.
    Exactly one may."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)

    # Both processes list the row in the same instant, before either claims.
    # This is the real ordering: the listing is not the guard.
    assert _sweep_list(broker) == [proposal_id]
    assert _sweep_list(broker) == [proposal_id]

    gateway = _claim(broker, proposal_id, "gateway")
    webhook_gate = _claim(broker, proposal_id, "webhook-gate")

    assert gateway["claimed"] is True
    assert gateway["reason"] is None
    assert webhook_gate["claimed"] is False
    assert "gateway" in webhook_gate["reason"]


def test_the_winner_of_the_claim_can_still_mark_the_row_reported(tmp_path):
    """The claim does not replace the durable mark, it guards the window before
    it. A claimant that sends must still be able to record having sent."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id)["claimed"] is True

    result = _call(broker, action="establish_lapse_notified", proposal_id=proposal_id)
    assert result["state"] == "lapsed"
    assert len(_rows(broker, RULE_LAPSED_ACTION_TYPE)) == 1


def test_a_failed_send_hands_the_row_back_and_the_other_process_takes_it(tmp_path):
    """The reason a claim is not the mark. A send that RAISED left no letter, so
    the row must go back immediately rather than wait out the stale window."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id, "gateway")["claimed"] is True
    assert _claim(broker, proposal_id, "webhook-gate")["claimed"] is False

    assert _release(broker, proposal_id)["released"] is True
    assert _claim(broker, proposal_id, "webhook-gate")["claimed"] is True


def test_a_claimed_row_leaves_the_sweepers_list_until_the_claim_goes_stale(tmp_path):
    """The cheap half: the ordinary case does not even reach the claim. And the
    half that matters more -- a claimant that DIED gives the row back by falling
    silent, because an unsent letter is worse than a late one."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id)["claimed"] is True

    assert _sweep_list(broker) == []

    _backdate_claim(broker, proposal_id, NOTIFY_CLAIM_STALE_SECONDS + 1)
    assert _sweep_list(broker) == [proposal_id]
    # And it is takeable again, or coming back into the list would be theatre.
    assert _claim(broker, proposal_id, "webhook-gate")["claimed"] is True


def test_a_claim_just_inside_the_window_still_holds_the_row(tmp_path):
    """THE FALSIFIER for the staleness rule: if the window were ignored
    altogether, this row would be listed and claimable, and the duplicate letter
    would be back."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id)["claimed"] is True

    _backdate_claim(broker, proposal_id, NOTIFY_CLAIM_STALE_SECONDS - 5)
    assert _sweep_list(broker) == []
    assert _claim(broker, proposal_id, "webhook-gate")["claimed"] is False


def test_an_open_act_cannot_be_claimed_for_a_letter_it_has_not_earned(tmp_path):
    """A row with no outcome has no letter to send, so a claim on one is refused
    rather than parked -- a parked claim would be a hold on a row that may still
    be confirmed."""
    broker = _broker(tmp_path)
    proposed = _held(broker)

    result = _claim(broker, proposed["proposal_id"])
    assert result["claimed"] is False
    assert "no outcome" in result["reason"]


def test_a_reported_outcome_cannot_be_claimed_again(tmp_path):
    """THE FALSIFIER for the mark outranking the claim. Once a letter is recorded
    as sent, nothing may take the row for a second one -- including a process
    that has just restarted and holds no memory of the first."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id)["claimed"] is True
    _call(broker, action="establish_lapse_notified", proposal_id=proposal_id)

    result = _claim(broker, proposal_id, "webhook-gate")
    assert result["claimed"] is False
    assert "already been reported" in result["reason"]


def test_a_row_reported_without_ever_being_claimed_still_cannot_be_claimed(tmp_path):
    """THE FALSIFIER THAT MATTERS, and it is a real window rather than a
    hypothetical: this broker ships in the seat image and the plugin ships at
    the pinned OVERLAY_REF, so for as long as the two are out of step a letter
    gets sent and marked by a caller that never claimed anything. When the new
    plugin does come up it must not read an unclaimed row as an unsent one.

    The sibling test above cannot see this: there the first claim is still on
    the row, so the claim clause alone would refuse the second caller and the
    durable mark's authority would never be exercised.
    """
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    _call(broker, action="establish_lapse_notified", proposal_id=proposal_id)
    assert broker.establishment.pending.get(proposal_id)["notify_claimed_at"] is None

    result = _claim(broker, proposal_id, "gateway")
    assert result["claimed"] is False
    assert "already been reported" in result["reason"]


def test_a_release_cannot_reopen_a_row_whose_letter_already_went(tmp_path):
    """The same guard from the other side. A release after the mark would make
    the row claimable again, and the second claimant would send a second letter
    about news the requester already has."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id)["claimed"] is True
    _call(broker, action="establish_lapse_notified", proposal_id=proposal_id)

    assert _release(broker, proposal_id)["released"] is False
    assert broker.establishment.pending.get(proposal_id)["lapse_notified_at"]
    assert _claim(broker, proposal_id, "webhook-gate")["claimed"] is False


def test_releasing_a_row_nobody_claimed_changes_nothing(tmp_path):
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _release(broker, proposal_id)["released"] is False


def test_a_refused_request_is_claimable_because_its_author_is_owed_a_letter(tmp_path):
    """All three outcomes are letters, so all three are claimable. A decline is
    the one an administrator answered, and the requester still has to hear it."""
    broker = _broker(tmp_path)
    proposed = _refused(broker)

    assert _claim(broker, proposed["proposal_id"], "gateway")["claimed"] is True
    assert _claim(broker, proposed["proposal_id"], "webhook-gate")["claimed"] is False


def test_a_claim_names_which_process_holds_the_row(tmp_path):
    """Stored, not discarded. A live duplicate has to be traceable to the two
    senders rather than guessed at -- which is how this defect was found."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    _claim(broker, proposal_id, "webhook-gate-1115")

    view = _call(
        broker,
        action="establish_pending",
        proposal_id=proposal_id,
        include_outcomes=True,
    )["pending"][0]
    assert view["notify_claimed"] is True
    assert view["notify_claimed_by"] == "webhook-gate-1115"


def test_an_unclaimed_row_says_so(tmp_path):
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    view = _call(
        broker,
        action="establish_pending",
        proposal_id=proposal_id,
        include_outcomes=True,
    )["pending"][0]
    assert view["notify_claimed"] is False
    assert view["notify_claimed_by"] is None


def test_a_claim_must_name_its_claimant(tmp_path):
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    with pytest.raises(EstablishmentValidationError, match="claimed_by"):
        _call(broker, action="establish_notify_claim", proposal_id=proposal_id)


def test_an_unknown_proposal_cannot_be_claimed_or_released(tmp_path):
    """A typo is a caller bug, not a lost race, and answering it with the same
    ``claimed: False`` a loser gets would let it look like ordinary contention
    forever."""
    broker = _broker(tmp_path)
    with pytest.raises(EstablishmentValidationError, match="no outcome to claim"):
        _claim(broker, "deadbeef")
    with pytest.raises(EstablishmentValidationError, match="no claim to release"):
        _release(broker, "deadbeef")


def test_the_requesters_own_list_still_shows_a_row_another_process_is_sending(tmp_path):
    """DELIBERATE, and worth pinning. The sender-scoped list answers "what does
    this person still need to hear", which stays true mid-send; the send is
    gated by the claim, not by the listing. Narrowing this shape too would make
    an attributed turn silently skip an outcome whose claimant then died."""
    broker = _broker(tmp_path)
    proposal_id = _lapsed_row(broker)
    assert _claim(broker, proposal_id)["claimed"] is True

    result = _call(broker, action="establish_pending", sender=PARALEGAL, include_outcomes=True)
    assert [row["proposal_id"] for row in result["pending"]] == [proposal_id]
    # And that turn cannot send, which is the property that makes the above safe.
    assert _claim(broker, proposal_id, "attributed-turn")["claimed"] is False


def test_a_table_written_before_the_claim_columns_reads_as_unclaimed(tmp_path):
    """The additive-ALTER idiom once more. A seat carrying a lapsed row from
    before this change reads it as unclaimed, which is what it is."""
    db_path = tmp_path / "pending-preclaim.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE pending_rules ("
            "proposal_id TEXT PRIMARY KEY, scope TEXT NOT NULL, subject_json TEXT NOT NULL, "
            "text TEXT NOT NULL, text_sha256 TEXT NOT NULL, instructed_by TEXT NOT NULL, "
            "for_admin INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, "
            "expires_at REAL NOT NULL, consumed_at REAL, consumed_run_id TEXT)"
        )
        conn.execute(
            "INSERT INTO pending_rules (proposal_id, scope, subject_json, text, "
            "text_sha256, instructed_by, for_admin, created_at, expires_at) "
            "VALUES ('dddddddd', 'firm_adjust', '{}', ?, 'sha', ?, 1, ?, ?)",
            (RULE, PARALEGAL, time.time() - 10, time.time() - 5),
        )
        conn.commit()
    finally:
        conn.close()

    store = PendingRuleStore(db_path)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE pending_rules SET kind='tool_call', scope='act'")
        conn.commit()
    finally:
        conn.close()
    assert store.get("dddddddd")["notify_claimed_at"] is None
    store.sweep()
    # And the row the migration recovered is claimable exactly once.
    assert store.claim_notify("dddddddd", "gateway") is True
    assert store.claim_notify("dddddddd", "webhook-gate") is False


# ---------------------------------------------------------------------------
# A person's own unconfirmed rule lapses with no letter (2026-11-19)
# ---------------------------------------------------------------------------


def test_a_row_an_earlier_sweep_lapsed_is_not_rewritten(tmp_path):
    broker = _broker(tmp_path)
    store = broker.establishment.pending
    waiting = _held(broker)
    _age_out(broker, waiting["proposal_id"])
    store.sweep()
    before = store.get(waiting["proposal_id"])
    store.sweep()
    after = store.get(waiting["proposal_id"])
    assert (after["lapsed_at"], after["lapse_notified_at"]) == (before["lapsed_at"], None)


def _tasks(broker) -> list[str]:
    """The rule each of SMD's tasks names."""
    with sqlite3.connect(broker.db_path) as conn:
        rows = conn.execute("SELECT envelope_json FROM smd_owed WHERE kind='rule_stated'").fetchall()
    return sorted(json.loads(r[0])["proposal_id"] for r in rows)


def test_the_first_sweep_ends_every_open_rule_and_touches_nothing_else(tmp_path):
    """One row of each kind in each state. FALSIFIER: end only the expired, or
    only one value of ``for_admin``, and a rule waits for a yes nobody can give."""
    broker = _broker(tmp_path)
    store = broker.establishment.pending
    now = time.time()
    states = {
        "open": {},
        "for an administrator": {"for_admin": 1, "origin_json": ORIGIN},
        "claimed": {"notify_claimed_at": now, "notify_claimed_by": "gateway"},
        "expired": {"expires_at": now - 60},
        "installed": {"consumed_at": now, "consumed_run_id": "run-1", "installed_at": now},
        "committed": {"consumed_at": now, "consumed_run_id": "run-2"},
        "declined": {"declined_at": now, "declined_by": ADMIN},
        "lapsed": {"lapsed_at": now},
    }
    # The requests first: each is asked over the wire, which sweeps.
    rows = {
        ("ops", state): _ops_propose(broker, text=f"Name the {state} thing first.")["proposal_id"] for state in states
    }
    for state in states:
        rows["rule", state] = _stated(broker, f"Name the {state} thing first.")["proposal_id"]
        rows["act", state] = _held(broker, f"Name the {state} thing first.")["proposal_id"]
    for (_kind, state), proposal_id in rows.items():
        if states[state]:
            _set(broker, proposal_id, **states[state])
    before = {key: store.get(i) for key, i in rows.items()}

    broker.establishment.sweep()

    after = {key: store.get(i) for key, i in rows.items()}
    waited = {"open", "for an administrator", "claimed", "expired"}
    for state in states:
        rule = after["rule", state]
        assert rule["lapsed_at" if state in waited else "text"], state
        assert bool(rule["lapse_notified_at"]) is (state != "committed"), f"{state}: no letter is owed"
    changed = {key for key in rows if key[0] != "rule" and after[key] != before[key]}
    # The clock still ends an unanswered act, and an older sweep's lapsed request is told to nobody.
    assert changed == {("act", "expired"), ("ops", "lapsed")}
    assert not any(row["kind"] == "rule" for row in store.unreported_outcomes_for(None))

    entries = [json.loads(r["metadata"]) for r in _rows(broker, RULE_LAPSED_ACTION_TYPE)]
    assert {e["proposal_id"] for e in entries} == {rows["rule", state] for state in waited} and len(entries) == 4
    assert all(e["notified"] is False and e["text_sha256"] and "thing first" not in json.dumps(e) for e in entries)

    assert _tasks(broker) == sorted(rows["rule", state] for state in waited)

    broker.establishment.sweep()
    assert _tasks(broker) == sorted(rows["rule", state] for state in waited)
    assert {key: store.get(i) for key, i in rows.items()} == after
    assert len(_rows(broker, RULE_LAPSED_ACTION_TYPE)) == 4


def test_a_rule_that_ended_has_no_letter_to_record(tmp_path):
    broker = _broker(tmp_path)
    ended = _stated(broker)["proposal_id"]
    with pytest.raises(EstablishmentValidationError, match="is a rule"):
        _call(broker, action="establish_lapse_notified", proposal_id=ended)


@pytest.mark.parametrize(
    "ended",
    [
        {"consumed_at": 1.0, "consumed_run_id": "run-1", "installed_at": 1.0},
        {"declined_at": 1.0, "declined_by": ADMIN},
        {"lapsed_at": 1.0},
    ],
)
def test_a_rule_an_older_image_ended_with_its_letter_unsent_is_marked_told(tmp_path, ended):
    """``for_admin`` 1 and nobody told yet: the older image would send a letter
    about it after a rollback, and this one never does."""
    broker = _broker(tmp_path)
    proposal_id = _stated(broker)["proposal_id"]
    now = time.time()
    _set(broker, proposal_id, for_admin=1, **{k: now if v == 1.0 else v for k, v in ended.items()})
    broker.establishment.sweep()
    assert broker.establishment.pending.get(proposal_id)["lapse_notified_at"]
    assert _sweep_list(broker) == []


def test_every_administrator_sees_a_held_act_whatever_the_old_column_says(tmp_path):
    """The kind lists it, never ``for_admin``, and nobody but an administrator
    sees another person's. FALSIFIER: list on the column again."""
    broker = _broker(tmp_path)
    act = _held(broker, instructed_by=ADMIN)["proposal_id"]
    _set(broker, act, for_admin=0)
    _stated(broker)

    def seen(sender: str, administrator: bool) -> list[str]:
        out = _call(broker, action="establish_pending", sender=sender, for_administrator=administrator)
        assert all("for_admin" not in row for row in out["pending"])
        return [row["proposal_id"] for row in out["pending"]]

    assert seen(OTHER_ADMIN, True) == [act]
    assert seen(OTHER_ADMIN, False) == []
    assert seen(PARALEGAL, False) == []  # their own rule is nobody's to answer


def test_an_act_is_still_written_the_way_an_older_image_lists_it(tmp_path):
    """A seat rolled back shows a held act to every administrator by the column."""
    broker = _broker(tmp_path)
    ids = {_held(broker)["proposal_id"]: 1, _ops_propose(broker)["proposal_id"]: 1, _stated(broker)["proposal_id"]: 0}
    conn = sqlite3.connect(broker.db_path)
    try:
        assert dict(conn.execute("SELECT proposal_id, for_admin FROM pending_rules")) == ids
    finally:
        conn.close()
