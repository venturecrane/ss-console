"""The kind proof gate's page (shared/work_kind_proofs.py, the task_for_workspace cards in
shared/request_cards.py).

The seat half of "SMD hears about a new kind of ask immediately": a task the
root daemon holds because its kind is not proven on the seat (the hold note on
its ledger row) is carded at once, under its request or on its own when it has
none; an in-turn skill read by a replying session that is not proven is carded
once per seat; a proven kind of work is never carded."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from shared import request_cards as rc
from shared import work_kind_proofs
from tests.test_request_cards import IMID, NOW, VID, _Ledger, _request

HELD = "01M4RW99P9XHWPJ228MSSWEXGG"
# The console's key pattern (ss-console src/lib/operator/request-card.ts).
CONSOLE_KEY_RE = re.compile(
    r"^[0-9a-f]{64}:(?:(replied|no_reply)|(task_done)(?::(?:delivered|failed|held)-[1-9]\d{0,3})?"
    r"|(task_for_workspace):([a-z0-9][a-z0-9-]{0,63}(?:\.[a-z0-9_]{1,40})?))$"
)


def _proofs(
    tmp_path: Path, work_kinds: dict | None = None, events: list | None = None
) -> work_kind_proofs.Proofs:
    d = tmp_path / "proofs"
    d.mkdir(exist_ok=True)
    (d / "kind-proofs.yaml").write_text(
        yaml.safe_dump({"schema": 1, "lanes": work_kinds or {}, "revoked": []})
    )
    if events is not None:
        (d / "kind-proofs.runtime.json").write_text(json.dumps({"events": events}))
    return work_kind_proofs.load(d)


@pytest.fixture
def ledger(tmp_path) -> _Ledger:
    led = _Ledger(tmp_path / "audit.db")
    for table in ("litigation_tasks", "negotiation_tasks"):
        led.conn.execute(
            f"CREATE TABLE {table} (id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT, state TEXT, "
            "request_ref TEXT, reason TEXT)"
        )
    led.conn.commit()
    return led


def _hold(led: _Ledger, table: str, key: str, *, ref=IMID, state="submitted", task_id=HELD) -> None:
    led.conn.execute(
        f"INSERT INTO {table} (id, created_at, updated_at, state, request_ref, reason) VALUES (?,?,?,?,?,?)",
        (
            task_id,
            "2026-10-07T11:58:00Z",
            "2026-10-07T11:58:30Z",
            state,
            ref,
            f"task_for_workspace: {key}",
        ),
    )
    if table in ("demand_tasks", "drafting_tasks", "medchron_tasks"):
        led.conn.execute(f"UPDATE {table} SET matter_number = '2024-0042' WHERE id = ?", (task_id,))
    led.conn.commit()


def _decide(led, requests, proofs, done=()):
    conn = led.ro()
    try:
        return rc.decide(requests, conn, set(done), NOW, proofs=proofs)
    finally:
        conn.close()


def _work_kind_cards(cards):
    return [c for c in cards if c["kind"] == "task_for_workspace"]


def test_a_held_task_is_carded_under_its_request_at_once(ledger, tmp_path):
    _hold(ledger, "drafting_tasks", "document-drafter.discovery_set")
    cards = _work_kind_cards(_decide(ledger, [_request(minutes_ago=2)], _proofs(tmp_path)))
    assert len(cards) == 1
    c = cards[0]
    assert c["work_kind"] == {
        "key": "document-drafter.discovery_set",
        "task_work_kind": "drafting",
        "held_task": HELD,
        "why": "never_proven",
    }
    assert c["card_key"].startswith(
        hashlib.sha256(VID.encode()).hexdigest() + ":task_for_workspace:"
    )
    assert CONSOLE_KEY_RE.match(c["card_key"]) and c["task"] is None
    assert c["who"] == "paralegal@firm.example" and c["matter"] == "2024-0042"
    # done: never again; proven since: never at all
    assert (
        _work_kind_cards(
            _decide(ledger, [_request(minutes_ago=2)], _proofs(tmp_path), done={c["card_key"]})
        )
        == []
    )
    proven = _proofs(
        tmp_path, events=[{"event": "proven", "key": "document-drafter.discovery_set"}]
    )
    assert _work_kind_cards(_decide(ledger, [_request(minutes_ago=2)], proven)) == []


def test_a_scheduled_hold_with_no_request_is_carded_on_its_own(ledger, tmp_path):
    _hold(ledger, "negotiation_tasks", "negotiation-watch", ref=None, state="queued")
    cards = _work_kind_cards(_decide(ledger, [], _proofs(tmp_path)))
    assert len(cards) == 1
    assert (
        cards[0]["card_key"]
        == hashlib.sha256(f"job:{HELD}".encode()).hexdigest()
        + ":task_for_workspace:negotiation-watch"
    )
    assert cards[0]["work_kind"]["task_work_kind"] == "negotiation" and CONSOLE_KEY_RE.match(
        cards[0]["card_key"]
    )


def test_an_unreadable_record_still_pages_a_hold_and_says_so(ledger, tmp_path):
    _hold(ledger, "demand_tasks", "demand-letter-drafter")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "kind-proofs.yaml").write_text("lanes: [x]")
    cards = _work_kind_cards(_decide(ledger, [_request()], work_kind_proofs.load(broken)))
    assert cards and cards[0]["work_kind"]["why"] == "unreadable"


def test_a_note_that_is_not_a_hold_is_not_a_card(ledger, tmp_path):
    ledger.task("demand_tasks", "submitted", 1, reason="refused: something else")
    assert _work_kind_cards(_decide(ledger, [_request()], _proofs(tmp_path))) == []


def _in_turn(ledger: _Ledger, skill: str, *, session="s1", vid=VID) -> None:
    ledger.reply(3, session=session, vid=vid)
    ledger.call(4, "skill_view", session=session, skill_procedure=skill)


def test_an_unproven_in_turn_skill_is_carded_once_per_seat(ledger, tmp_path):
    _in_turn(ledger, "rep-letter-request")
    _in_turn(ledger, "rep-letter-request", session="s2", vid="graph-msg-2")
    reqs = [_request(minutes_ago=10), _request(minutes_ago=8, vendor_message_id="graph-msg-2")]
    cards = _work_kind_cards(_decide(ledger, reqs, _proofs(tmp_path)))
    assert len(cards) == 1
    assert cards[0]["work_kind"] == {
        "key": "rep-letter-request",
        "task_work_kind": None,
        "held_task": None,
        "why": "never_proven",
    }
    assert (
        cards[0]["card_key"]
        == hashlib.sha256(b"lane:rep-letter-request").hexdigest()
        + ":task_for_workspace:rep-letter-request"
    )


def test_a_proven_skill_or_a_proven_kind_of_it_is_not_carded(ledger, tmp_path):
    _in_turn(ledger, "document-drafter")
    proofs = _proofs(tmp_path, work_kinds={"document-drafter.mediation_brief": {"evidence": "x"}})
    assert _work_kind_cards(_decide(ledger, [_request(minutes_ago=10)], proofs)) == []


def test_in_turn_cards_wait_for_a_readable_record(ledger, tmp_path):
    _in_turn(ledger, "rep-letter-request")
    assert (
        _work_kind_cards(
            _decide(ledger, [_request(minutes_ago=10)], work_kind_proofs.load(tmp_path / "absent"))
        )
        == []
    )


def test_without_proofs_the_decider_cards_no_work_kinds(ledger, tmp_path):
    _hold(ledger, "drafting_tasks", "document-drafter.discovery_set")
    conn = ledger.ro()
    try:
        assert _work_kind_cards(rc.decide([_request()], conn, set(), NOW)) == []
    finally:
        conn.close()


def test_the_leg_pages_a_scheduled_hold_with_an_empty_index(ledger, tmp_path, monkeypatch):
    """The leg used to return before reading anything when no request was
    indexed; a held scheduled run would never have paged."""
    _hold(ledger, "negotiation_tasks", "negotiation-watch", ref=None, state="queued")
    _proofs(tmp_path)
    monkeypatch.setattr(rc.request_index, "read_requests", lambda *a, **k: [])
    posted = []

    def post(url, headers, body, timeout):
        posted.append(json.loads(body))
        return 200

    landed = rc.send_due_cards(
        slug="example",
        key="k",
        url="https://smd.services/api/internal/operator-request-card",
        audit_db_path=str(ledger.path),
        post_fn=post,
        store=rc.CardStore(str(tmp_path / "cards.db")),
        now_fn=lambda: NOW.timestamp(),
        proofs_dir=str(tmp_path / "proofs"),
    )
    assert landed == 1 and posted[0]["kind"] == "task_for_workspace"


def test_the_rule_matches_the_contract_cases_ss_console_also_reads(tmp_path):
    cases = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "operator"
            / "contracts"
            / "work-kind-proofs-cases.json"
        ).read_text()
    )
    for i, case in enumerate(cases["cases"]):
        d = tmp_path / f"c{i}"
        d.mkdir()
        if case["authored"] is not None:
            (d / "kind-proofs.yaml").write_text(yaml.safe_dump(case["authored"]))
        (d / "kind-proofs.runtime.json").write_text(json.dumps({"events": case["events"]}))
        p = work_kind_proofs.load(d)
        assert {k: p.is_proven(k) for k in case["expect"]} == case["expect"], case["name"]


# -- a kind of work SMD closed on purpose: the workspace takes it (2026-12-07) -------------------

CLOSED_WHY = "Closed on the Captain's yes: the work runner in the firm's workspace takes this kind."


def test_a_runtime_revocation_reads_revoked_with_its_why_and_when(ledger, tmp_path):
    """The firm's seat, 12:23 MST: a chronology waited on a kind of work revoked at runtime,
    and the card said it had never been proven. FALSIFIER: read only the authored
    file's revoked list and this card says never_proven, with no why."""
    _hold(ledger, "medchron_tasks", "medical-chronology-maintainer")
    events = [
        {"event": "proven", "key": "medical-chronology-maintainer", "at": "2026-09-24T17:00:00Z"},
        {
            "event": "revoked",
            "key": "medical-chronology-maintainer",
            "why": CLOSED_WHY,
            "at": "2026-12-07T15:02:11Z",
            "taken_by": "workrunner",
        },
    ]
    cards = _work_kind_cards(
        _decide(ledger, [_request(minutes_ago=2)], _proofs(tmp_path, events=events))
    )
    assert len(cards) == 1
    assert cards[0]["work_kind"] == {
        "key": "medical-chronology-maintainer",
        "task_work_kind": "medchron",
        "held_task": HELD,
        "why": "revoked",
        "revoked_why": CLOSED_WHY,
        "revoked_at": "2026-12-07T15:02:11Z",
        "revoked_taken_by": "workrunner",
    }


def test_an_authored_revocation_carries_its_why(ledger, tmp_path):
    _hold(ledger, "drafting_tasks", "document-drafter.memo")
    d = tmp_path / "proofs"
    d.mkdir(exist_ok=True)
    (d / "kind-proofs.yaml").write_text(
        yaml.safe_dump(
            {
                "schema": 1,
                "lanes": {},
                "revoked": [{"key": "document-drafter.memo", "why": CLOSED_WHY}],
            }
        )
    )
    cards = _work_kind_cards(_decide(ledger, [_request(minutes_ago=2)], work_kind_proofs.load(d)))
    assert (
        cards[0]["work_kind"]["why"] == "revoked"
        and cards[0]["work_kind"]["revoked_why"] == CLOSED_WHY
    )
    assert cards[0]["work_kind"]["revoked_at"] == ""
    # No taker named: the console's closed-kind card, never the workspace's.
    assert "revoked_taken_by" not in cards[0]["work_kind"]


@pytest.mark.parametrize(
    ("taken", "carried"), [("workrunner", "workrunner"), ("someone", None), (None, None)]
)
def test_only_a_revocation_naming_the_work_runner_carries_its_taker(
    ledger, tmp_path, taken, carried
):
    """Who takes a closed kind is explicit data on the revocation, never read from its why."""
    _hold(ledger, "drafting_tasks", "document-drafter.memo")
    d = tmp_path / "proofs"
    d.mkdir(exist_ok=True)
    entry = {
        "key": "document-drafter.memo",
        "why": CLOSED_WHY,
        **({"taken_by": taken} if taken else {}),
    }
    (d / "kind-proofs.yaml").write_text(
        yaml.safe_dump({"schema": 1, "lanes": {}, "revoked": [entry]})
    )
    work_kind = _work_kind_cards(
        _decide(ledger, [_request(minutes_ago=2)], work_kind_proofs.load(d))
    )[0]["work_kind"]
    assert work_kind.get("revoked_taken_by") == carried


def test_a_work_kind_proven_again_after_a_runtime_revocation_is_not_revoked(tmp_path):
    p = _proofs(
        tmp_path,
        events=[
            {
                "event": "revoked",
                "key": "negotiation-watch",
                "why": "x",
                "at": "2026-12-01T00:00:00Z",
            },
            {"event": "proven", "key": "negotiation-watch", "at": "2026-12-02T00:00:00Z"},
        ],
    )
    assert p.is_proven("negotiation-watch") and p.revocation("negotiation-watch") == {}
    assert p.why("never-heard-of-it") == "never_proven" and p.revocation("never-heard-of-it") == {}


# A revocation re-paged old requests as first uses (ashton-price, 2026-12-07 and
# 2026-12-11): the in-turn card read today's proof state against every request in
# the index, so a request whose task had long been delivered paged "NEW KIND OF ASK,
# first use" the minute its skill was revoked. The skill and ids here are invented.
SKILL = "letter-drafter"


def _revoked_proofs(tmp_path: Path, *, at: str | None = None) -> work_kind_proofs.Proofs:
    """``SKILL`` proven, then revoked for the workspace: the authored shape (no
    time) when ``at`` is None, else a runtime revocation at ``at``."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    if at is None:
        d = tmp_path / "proofs"
        d.mkdir(exist_ok=True)
        entry = {"key": SKILL, "why": CLOSED_WHY, "taken_by": "workrunner"}
        work_kinds = {SKILL: {"evidence": "x"}}
        (d / "kind-proofs.yaml").write_text(
            yaml.safe_dump({"schema": 1, "lanes": work_kinds, "revoked": [entry]})
        )
        return work_kind_proofs.load(d)
    revoke = {"event": "revoked", "key": SKILL, "why": CLOSED_WHY, "at": at}
    return _proofs(tmp_path, work_kinds={SKILL: {"evidence": "x"}}, events=[revoke])


@pytest.mark.parametrize("state", ["delivered", "held", "failed"])
def test_a_revocation_never_pages_a_first_use_for_a_request_whose_task_ended(
    ledger, tmp_path, state
):
    """FALSIFIER: drop the ended-task check in ``_ended_before`` and each of these
    old requests pages a first use of the revoked skill."""
    _in_turn(ledger, SKILL)
    ledger.task("demand_tasks", state, 1)
    cards = _work_kind_cards(_decide(ledger, [_request(minutes_ago=10)], _revoked_proofs(tmp_path)))
    assert cards == []


def test_a_new_request_of_a_revoked_skill_still_pages(ledger, tmp_path):
    """A request whose task waits on the closed kind of work (the gate's hold note) is
    still news; so is one with no task at all."""
    _in_turn(ledger, SKILL)
    ledger.task("demand_tasks", "submitted", 1, reason=f"task_for_workspace: {SKILL}")
    cards = _work_kind_cards(_decide(ledger, [_request(minutes_ago=10)], _revoked_proofs(tmp_path)))
    in_turn = [c for c in cards if c["work_kind"]["held_task"] is None]
    assert [c["work_kind"]["key"] for c in in_turn] == [SKILL]
    assert in_turn[0]["work_kind"]["why"] == "revoked"
    bare = _Ledger(tmp_path / "bare.db")
    _in_turn(bare, SKILL)
    proofs = _revoked_proofs(tmp_path / "bare")
    assert len(_work_kind_cards(_decide(bare, [_request(minutes_ago=10)], proofs))) == 1


def test_a_skill_with_no_task_pages_only_when_answered_after_its_revocation(ledger, tmp_path):
    """A runtime revocation records its time: a reply sent before it was a use of a
    proven skill, one sent after it is a first use of a closed one."""
    _in_turn(ledger, SKILL)  # replied 3 minutes before NOW
    after = (NOW - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    before = (NOW + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    reqs = [_request(minutes_ago=10)]
    assert len(_work_kind_cards(_decide(ledger, reqs, _revoked_proofs(tmp_path, at=after)))) == 1
    assert _work_kind_cards(_decide(ledger, reqs, _revoked_proofs(tmp_path / "b", at=before))) == []
