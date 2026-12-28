"""``act_claim``: an act is taken before its tool runs, once, so it cannot be done twice or called off half way.

The three ways it went wrong: a second yes while the first ran, a no while it ran, and a run whose outcome was
never recorded, after which the next yes ran it again.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin" / "lib"))

import send_invariants
import test_act_event_set as acts
from workspace_broker.establishment import (
    ACT_COMMITTED_ACTION_TYPE,
    ACT_DECLINED_ACTION_TYPE,
    ACT_NOT_DONE_ACTION_TYPE,
    EstablishmentValidationError,
)
from workspace_broker.request_errors import error_response_for

SECOND = "second@firm.example"


@pytest.fixture
def broker(tmp_path: Path):
    return acts._broker(tmp_path)


@pytest.fixture
def act(broker) -> str:
    return acts._propose(broker)["proposal_id"]


def _refused(call, *args, **kw) -> dict:
    """The refusal as the caller receives it."""
    with pytest.raises(EstablishmentValidationError) as raised:
        call(*args, **kw)
    return error_response_for(raised.value)


def _no(broker, act: str, by: str = SECOND) -> dict:
    return acts._call(broker, action="act_decline", proposal_id=act, declined_by=by, source_ref="AAMk-no")


def _open(broker) -> list[str]:
    listed = acts._call(broker, action="establish_pending", sender=acts.ADMIN, for_administrator=True)
    return [row["proposal_id"] for row in listed["pending"]]


def _told_to_smd(broker) -> list:
    """What the send reconciler finds in this ledger an hour from now."""
    with sqlite3.connect(broker.db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY rowid")]
    return send_invariants.intent_invariant(rows, datetime.now(timezone.utc) + timedelta(hours=1))


def test_a_claim_hands_back_the_stored_act_and_takes_it_off_the_open_list(broker, act: str) -> None:
    claim = acts._claim(broker, act)
    assert claim["ok"] is True and claim["run_id"]
    assert claim["tool"] == acts.TOOL and claim["payload"] == acts.PAYLOAD
    assert _open(broker) == []


@pytest.mark.parametrize("by", [acts.ADMIN, SECOND])
def test_a_second_yes_while_it_runs_is_told_it_is_being_done(broker, act: str, by: str) -> None:
    acts._claim(broker, act)
    reply = _refused(acts._claim, broker, act, confirmed_by=by, confirmed_message_id="AAMk-second")
    assert reply["state"] == "running" and "already being done" in reply["message"]


def test_a_no_while_it_runs_is_told_it_is_being_done_and_changes_nothing(broker, act: str) -> None:
    run_id = acts._claim(broker, act)["run_id"]
    reply = _refused(_no, broker, act)
    assert reply["state"] == "running" and "already being done" in reply["message"]
    assert acts._rows(broker, ACT_DECLINED_ACTION_TYPE) == []
    assert acts._outcome(broker, act, run_id, "done")["ok"] is True


def test_every_other_end_is_named(broker) -> None:
    done, unknown, declined, lapsed = (acts._propose(broker)["proposal_id"] for _ in range(4))
    acts._commit(broker, done)
    acts._commit(broker, unknown, "unknown")
    _no(broker, declined)
    with sqlite3.connect(broker.db_path) as conn:
        conn.execute("UPDATE pending_rules SET expires_at=1 WHERE proposal_id=?", (lapsed,))
    ends = {done: "done", unknown: "unknown", declined: "declined", lapsed: "lapsed"}
    said = {act: _refused(acts._claim, broker, act) for act in ends}
    assert {act: reply["state"] for act, reply in said.items()} == ends
    assert len({reply["message"].replace(act, "") for act, reply in said.items()}) == 4
    assert {act: _refused(_no, broker, act)["state"] for act in ends} == ends


@pytest.mark.parametrize("result", [None, "unknown"])
def test_a_run_with_no_known_outcome_is_told_to_smd_and_never_run_again(broker, act: str, result: str | None) -> None:
    """None: the process stopped, or the outcome could not be recorded, after the tool ran."""
    run_id = acts._claim(broker, act)["run_id"]
    if result:
        acts._outcome(broker, act, run_id, result)
    (finding,) = _told_to_smd(broker)
    assert finding.rule == "send_unconfirmed" and finding.skill_name == "act_claim"
    assert _refused(acts._claim, broker, act)["state"] in ("running", "unknown")
    assert acts._rows(broker, ACT_COMMITTED_ACTION_TYPE) == []


def test_a_run_known_not_to_have_happened_opens_the_act_for_another_yes(broker, act: str) -> None:
    first = acts._claim(broker, act)["run_id"]
    acts._outcome(broker, act, first, "not_done")
    assert _open(broker) == [act] and _told_to_smd(broker) == []
    assert len(acts._rows(broker, ACT_NOT_DONE_ACTION_TYPE)) == 1
    second = acts._claim(broker, act)["run_id"]
    with pytest.raises(EstablishmentValidationError, match="waiting for its outcome"):
        acts._outcome(broker, act, first, "done")
    acts._outcome(broker, act, second, "done")
    assert _told_to_smd(broker) == []


@pytest.mark.parametrize("first", ["done", "unknown"])
def test_an_outcome_is_recorded_once(broker, act: str, first: str) -> None:
    run_id = acts._claim(broker, act)["run_id"]
    acts._outcome(broker, act, run_id, first)
    for again in ("done", "not_done", "unknown"):
        with pytest.raises(EstablishmentValidationError, match="waiting for its outcome"):
            acts._outcome(broker, act, run_id, again)
    assert _open(broker) == []


def test_an_outcome_needs_a_claim(broker, act: str) -> None:
    with pytest.raises(EstablishmentValidationError, match="waiting for its outcome"):
        acts._outcome(broker, act, "0" * 32, "done")
    assert _open(broker) == [act] and acts._rows(broker, ACT_COMMITTED_ACTION_TYPE) == []


@pytest.mark.parametrize("asker", ["paralegal@firm.example", acts.ADMIN])
def test_only_an_administrator_says_yes(broker, asker: str) -> None:
    """Having asked for it ends an act on a no; it never starts one."""
    act = acts._propose(broker, instructed_by=asker)["proposal_id"]
    with pytest.raises(EstablishmentValidationError, match="Named Administrator"):
        acts._claim(broker, act, confirmed_by="paralegal@firm.example")
    assert acts._claim(broker, act, confirmed_by=SECOND)["ok"] is True


def test_an_act_that_cannot_be_recorded_first_is_not_taken(broker, act: str, monkeypatch) -> None:
    def down(_row):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(broker.ledger, "append", down)
    with pytest.raises(EstablishmentValidationError, match="was not done"):
        acts._claim(broker, act)
    monkeypatch.undo()
    assert _open(broker) == [act]


def test_an_act_open_from_before_the_release_is_claimed_and_a_done_one_stays_done(tmp_path: Path) -> None:
    broker = acts._broker(tmp_path)
    waiting, done = (acts._propose(broker)["proposal_id"] for _ in range(2))
    with sqlite3.connect(broker.db_path) as conn:
        conn.execute("ALTER TABLE pending_rules DROP COLUMN act_state")
        conn.execute("ALTER TABLE pending_rules DROP COLUMN act_claim")
        # As the older image recorded it, after the tool had run.
        conn.execute(
            "UPDATE pending_rules SET consumed_at=created_at, consumed_run_id='r' WHERE proposal_id=?", (done,)
        )
    broker.establishment.pending.ensure_schema()
    assert _refused(acts._claim, broker, done)["state"] == "done"
    assert acts._commit(broker, waiting)["result"] == "done"


_ONE_YES = """
import json, sys
from pathlib import Path
sys.path[:0] = json.loads(sys.argv[1])
import test_act_event_set as acts
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.establishment import EstablishmentStore
from workspace_broker.request_errors import error_response_for
home, act, by = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
db = str(home / "audit.db")
store = EstablishmentStore(home / "establish-spool", LedgerWriter(db), pending_db_path=db)
store.customer_path = home / "customer.yaml"
request = {"proposal_id": act, "tool": acts.TOOL, "payload": acts.PAYLOAD, "confirmed_by": by,
           "confirmed_message_id": "AAMk-" + by}
print("ready", flush=True)
sys.stdin.readline()
try:
    print(json.dumps(store.act_claim(request)))
except ValueError as exc:
    print(json.dumps(error_response_for(exc)))
"""


def test_two_yeses_at_once_from_two_processes_run_it_once(broker, tmp_path: Path) -> None:
    for _ in range(5):
        act = acts._propose(broker)["proposal_id"]
        both = [
            subprocess.Popen(  # noqa: S603 - this test's own interpreter and script
                [sys.executable, "-c", _ONE_YES, json.dumps(sys.path), str(tmp_path), act, by],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            for by in (acts.ADMIN, SECOND)
        ]
        for each in both:
            assert each.stdout.readline().strip() == "ready"
        for each in both:
            each.stdin.write("go\n")
            each.stdin.flush()
        answers = [json.loads(each.communicate(timeout=60)[0]) for each in both]
        assert sorted(a["ok"] for a in answers) == [False, True]
        (loser,) = [a for a in answers if not a["ok"]]
        assert loser["state"] == "running"
        (winner,) = [a for a in answers if a["ok"]]
        acts._outcome(broker, act, winner["run_id"], "done")
    assert len(acts._rows(broker, ACT_COMMITTED_ACTION_TYPE)) == 5
    assert _told_to_smd(broker) == []
