"""Mail the poller is holding: who is told, and what is never run (shared/msgraph_held.py)."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared import msgraph_held, msgraph_poller, msgraph_replay, no_reply_handover
from shared import request_cards as rc
from shared import request_index as ri
from shared.audit_contract import CREATE_TABLE_SQL
from tests.test_msgraph_poller import _Forwarder, _write_yaml

SECRET = "whook-secret"
NOW = datetime(2027, 1, 12, 18, 0, tzinfo=timezone.utc)
#: The card the console half posts too (tests/operator-request-card.test.ts).
CARD_FIXTURE = Path(__file__).parent / "fixtures" / "held_mail_card.json"


def _mail(mid: str, received: datetime) -> dict:
    return {
        "id": mid,
        "conversationId": f"conv-{mid}",
        "internetMessageId": f"<{mid}@firm.example>",
        "from": {"emailAddress": {"address": "pat@firm.example"}},
        "subject": "Please pull the records",
        "body": {"contentType": "Text", "content": "thanks"},
        "receivedDateTime": received.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


class _Client:
    mailbox = "op@client.example"

    def __init__(self, *messages: dict) -> None:
        self.messages = list(messages)

    def poll_delta(self, _link):
        return list(self.messages), "delta", False


class _Seat:
    """A poller with a clock of its own, its state file, and an audit ledger."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = NOW
        self.tmp_path = tmp_path
        self.state_path = tmp_path / "state.json"
        self.ledger = tmp_path / "audit.db"
        conn = sqlite3.connect(self.ledger)
        conn.execute(CREATE_TABLE_SQL)
        conn.commit()
        conn.close()
        monkeypatch.setattr(msgraph_poller, "_baseline_now", lambda: "2026-01-01T00:00:00Z")
        monkeypatch.setattr(msgraph_poller.time, "time", lambda: self.now.timestamp())
        self.real_time = time.time
        self.forward = _Forwarder()

    def poller(self, client: _Client, forward=None) -> msgraph_poller.MsGraphPoller:
        made = msgraph_poller.MsGraphPoller(
            signing_secret=SECRET,
            yaml_path=_write_yaml(self.tmp_path),
            state_path=str(self.state_path),
            client_factory=lambda: client,
            forward_fn=forward or self.forward,
            audit_db_path_fn=lambda: str(self.ledger),
        )
        assert made._ready()
        return made

    def audit(self, action: str, **metadata) -> None:
        conn = sqlite3.connect(self.ledger)
        conn.execute(
            "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?,?,?,?,?)",
            (f"r{action}", self.now.isoformat(), action, "agent", json.dumps(metadata)),
        )
        conn.commit()
        conn.close()

    def cards(self, done: set[str] | None = None) -> list[dict]:
        return msgraph_held.due_cards(done or set(), self.now, str(self.state_path))

    def seen(self) -> list[str]:
        return json.loads(self.state_path.read_text())["seen_ids"]


@pytest.fixture
def seat(tmp_path, monkeypatch) -> _Seat:
    return _Seat(tmp_path, monkeypatch)


def _no_answer(**_kw):
    raise TimeoutError("timed out")


def _old_image_was_holding(seat: _Seat, *ids: str) -> None:
    """The state file as the version before this one wrote it."""
    seat.state_path.write_text(
        json.dumps(
            {
                "delta_link": "old",
                "seen_ids": [],
                "failures": dict.fromkeys(ids, 7),
                "poison_counts": dict.fromkeys(ids, 2),
                "watermark": "2027-01-12T00:00:00Z",
                "delta_select": msgraph_poller.msgraph_client.DELTA_SELECT,
            }
        )
    )


def test_three_emails_an_older_version_was_holding_are_alerted_and_never_run(seat) -> None:
    """The three refused on 2026-12-16 were answered by hand. When this version
    starts they are set aside and emailed to SMD with their ids, in one cycle."""
    ids = ["m-a", "m-b", "m-c"]
    _old_image_was_holding(seat, *ids)
    client = _Client(*[_mail(i, NOW - timedelta(hours=3)) for i in ids])
    poller = seat.poller(client)
    assert poller.poll_once() == 0
    assert seat.forward.posts == []
    assert sorted(seat.seen()) == ids
    cards = seat.cards()
    assert len(cards) == 3 and {c["kind"] for c in cards} == {"no_reply"}
    for mid in ids:
        wanted = msgraph_held.file_id(mid)
        assert sum(wanted in c["request_text"] for c in cards) == 1
        assert (seat.tmp_path / "dead-letter" / f"{wanted}.json").exists()
    assert all(
        "set aside and will not be tried again: held by an earlier version" in c["request_text"]
        for c in cards
    )
    # Later cycles, and a restart, run nothing and say nothing new.
    assert seat.poller(client).poll_once() == 0
    assert seat.forward.posts == []
    assert seat.cards({c["card_key"] for c in cards}) == []


def test_an_email_the_release_itself_caught_is_still_delivered(seat) -> None:
    _old_image_was_holding(seat, "m-new")
    poller = seat.poller(_Client(_mail("m-new", NOW - timedelta(minutes=12))))
    assert poller.poll_once() == 1
    assert len(seat.forward.posts) == 1 and seat.cards() == []


def test_mail_this_version_held_through_a_long_outage_is_delivered(seat) -> None:
    """The half-hour rule is for what an OLDER image left behind, and nothing
    else: 45 minutes with no gateway, and the poller restarted in the middle,
    then every email goes through."""
    client = _Client(_mail("m1", NOW), _mail("m2", NOW))
    seat.poller(client, _no_answer).poll_once()
    seat.now += timedelta(minutes=20)
    seat.poller(client, _no_answer).poll_once()
    seat.now += timedelta(minutes=25)
    assert seat.poller(client).poll_once() == 2
    assert len(seat.forward.posts) == 2
    assert not (seat.tmp_path / "dead-letter").exists() and seat.cards() == []


def test_no_answer_holds_and_never_dead_letters_whoever_else_gets_through(seat) -> None:
    """Ten cycles in which another email forwards and this one times out. Two
    more than enough for the poison bound, which used to set it aside unread."""
    client = _Client(_mail("slow", NOW))

    def forward(*, body, **kw):
        if json.loads(body)["event_id"] == "slow":
            _no_answer()
        return seat.forward(body=body, **kw)

    poller = seat.poller(client, forward)
    for n in range(10):
        client.messages.append(_mail(f"peer-{n}", seat.now))
        assert poller.poll_once() == 1
        seat.now += timedelta(seconds=45)
    assert not (seat.tmp_path / "dead-letter").exists()
    poller._forward_fn = seat.forward
    assert poller.poll_once() == 1
    assert "slow" in seat.seen() and seat.cards() == []


def test_held_over_five_minutes_is_one_alarm_and_a_dead_letter_is_another(seat) -> None:
    client = _Client(_mail("m1", NOW))
    answers = {"m1": None}

    def forward(*, body, **kw):
        if json.loads(body)["event_id"] != "m1":
            return 202
        return _no_answer() if answers["m1"] is None else answers["m1"]

    poller = seat.poller(client, forward)
    client.messages.insert(0, _mail("up", NOW))  # the gateway is up and answering
    poller.poll_once()
    seat.now += timedelta(minutes=4)
    poller.poll_once()
    assert seat.cards() == []
    seat.now += timedelta(minutes=2)
    poller.poll_once()
    (held,) = seat.cards()
    fixture = json.loads(CARD_FIXTURE.read_text())
    assert held == {**fixture, "card_key": held["card_key"]}
    assert seat.cards({held["card_key"]}) == []

    answers["m1"] = 400  # the gateway now answers, and refuses this one for good
    for n in range(5):
        client.messages.append(_mail(f"peer-{n}", seat.now))
        poller.poll_once()
    (dead,) = seat.cards({held["card_key"]})
    assert dead["card_key"] != held["card_key"] and dead["kind"] == held["kind"]
    assert "will not be tried again: forward returned HTTP 400" in dead["request_text"]


def test_one_outage_is_one_alarm_an_hour_however_many_emails_it_holds(seat) -> None:
    client = _Client(*[_mail(f"m{n}", NOW) for n in range(50)])
    poller = seat.poller(client, _no_answer)
    sent: list[dict] = []
    for _ in range(int(3.5 * 60 / 5)):  # three and a half hours
        poller.poll_once()
        sent += seat.cards({c["card_key"] for c in sent})
        seat.now += timedelta(minutes=5)
    assert len(sent) == 4  # at 20 minutes (no answer since the boot), then hourly
    text = sent[0]["request_text"]
    assert sent[0]["who"] == "50 emails" and "and 30 more" in text
    assert msgraph_held.file_id("m0") in text
    # The next outage is its own alarm.
    poller._forward_fn = seat.forward
    assert poller.poll_once() == 50 and seat.cards({c["card_key"] for c in sent}) == []
    client.messages[:] = [_mail("later", seat.now)]
    poller._forward_fn = _no_answer
    poller.poll_once()
    seat.now += timedelta(minutes=6)
    assert len(seat.cards({c["card_key"] for c in sent})) == 1


def test_the_five_minutes_start_at_the_gateways_first_answer_after_a_boot(seat) -> None:
    client = _Client(_mail("m1", NOW))

    def forward(*, body, **_kw):
        return 503 if json.loads(body)["event_id"] == "m1" else 202

    poller = seat.poller(client, _no_answer)
    poller.poll_once()
    seat.now += timedelta(minutes=12)  # still booting: twelve minutes is a slow start
    assert seat.cards() == []
    poller._forward_fn = forward
    poller.poll_once()
    seat.now += timedelta(minutes=4)
    assert seat.cards() == []
    seat.now += timedelta(minutes=2)
    assert len(seat.cards()) == 1
    # After another boot, one that never comes up is still said, by the ceiling.
    never = seat.poller(client, _no_answer)
    never.poll_once()
    assert seat.cards() == []
    seat.now += timedelta(minutes=3)
    assert len(seat.cards()) == 1


def test_the_alarm_is_posted_to_the_console_and_never_handed_over(seat, monkeypatch) -> None:
    """Handed over, the workspace would answer an email the poller may yet deliver."""
    handed = []
    monkeypatch.setattr(
        "shared.smd_owed.hand_over_no_reply", lambda ref, **_kw: handed.append(ref) is None
    )
    monkeypatch.setenv("SMD_MSGRAPH_STATE_PATH", str(seat.state_path))
    poller = seat.poller(_Client(_mail("m1", NOW)), _no_answer)
    poller.poll_once()
    posted = []
    landed = rc.send_due_cards(
        slug="acme",
        key="k",
        url="https://console.example/card",
        audit_db_path=str(seat.ledger),
        post_fn=lambda _u, _h, body, _t: posted.append(json.loads(body)) or 200,
        now_fn=lambda: (seat.now + timedelta(minutes=21)).timestamp(),
    )
    assert landed == 1 and handed == []
    assert [c["kind"] for c in posted] == ["no_reply"]


@pytest.mark.parametrize("how", ["reply", "msgraph_reply_bound", "msgraph_reply", "job", "listed"])
def test_a_held_email_somebody_answered_since_is_never_run_and_alarms_nobody(seat, how) -> None:
    poller = seat.poller(_Client(_mail("m1", NOW)), _no_answer)
    poller.poll_once()
    if how == "reply":
        seat.audit("REPLY_SENT", in_reply_to="m1")
    elif how.startswith("msgraph"):  # the broker's own row, of either kind of reply
        seat.audit("CONFIRM_SEND_DISPATCHED", verb=how, outcome="sent", in_reply_to="m1")
    elif how == "job":
        conn = sqlite3.connect(seat.ledger)
        conn.execute(
            "CREATE TABLE drafting_tasks (id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT, "
            "state TEXT, matter_number TEXT, request_ref TEXT, reason TEXT)"
        )
        ts = NOW.isoformat()
        conn.execute(
            "INSERT INTO drafting_tasks VALUES ('j', ?, ?, 'running', 'x', '<m1@firm.example>', '')",
            (ts, ts),
        )
        conn.commit()
        conn.close()
    else:
        listed = (NOW - timedelta(minutes=31)).timestamp()
        assert ri.record_inbound(vendor_message_id="m1", received_at=listed)
    poller._forward_fn = seat.forward
    assert poller.poll_once() == 0
    assert seat.forward.posts == [] and seat.seen() == ["m1"]
    seat.now += timedelta(hours=1)
    assert seat.cards() == [] and not (seat.tmp_path / "dead-letter").exists()


@pytest.mark.parametrize("ledger", ["corrupt", "missing"])
def test_a_ledger_that_cannot_be_read_stops_neither_the_mail_nor_the_alarm(
    seat, monkeypatch, ledger
) -> None:
    monkeypatch.setenv("SMD_MSGRAPH_STATE_PATH", str(seat.state_path))
    poller = seat.poller(_Client(_mail("m1", NOW)), _no_answer)
    poller.poll_once()
    if ledger == "corrupt":
        seat.ledger.write_bytes(b"not a database, and longer than its header" * 40)
    else:
        seat.ledger.unlink()
    seat.now += timedelta(minutes=21)
    posted: list[dict] = []
    rc.send_due_cards(
        slug="acme",
        key="k",
        url="https://console.example/card",
        audit_db_path=str(seat.ledger),
        post_fn=lambda _u, _h, body, _t: posted.append(json.loads(body)) or 200,
        now_fn=lambda: seat.now.timestamp(),
    )
    assert len(posted) == 1
    poller._forward_fn = seat.forward
    assert poller.poll_once() == 1


def test_a_mark_made_from_a_root_shell_belongs_to_the_folders_owner(seat, monkeypatch) -> None:
    owner = seat.tmp_path.stat()
    given: list[tuple[int, int, int]] = []
    monkeypatch.setattr(msgraph_replay.os, "geteuid", lambda: 0)
    monkeypatch.setattr(
        msgraph_replay.os,
        "fchown",
        lambda fd, u, g: given.append((msgraph_replay.os.fstat(fd).st_ino, u, g)),
    )
    assert msgraph_replay.mark_handled("m1", state_path=str(seat.state_path)) == 0
    folder = seat.tmp_path / "dead-letter"
    mark = folder / f"{msgraph_held.file_id('m1')}.json.handled"
    assert given == [(p.stat().st_ino, owner.st_uid, owner.st_gid) for p in (folder, mark)]


@pytest.mark.parametrize("what", ["folder", "mark"])
def test_a_link_planted_where_the_mark_goes_is_refused(seat, monkeypatch, what) -> None:
    """The seat's agent can write in this folder, and the tool may run as root."""
    given: list[int] = []
    monkeypatch.setattr(msgraph_replay.os, "geteuid", lambda: 0)
    monkeypatch.setattr(msgraph_replay.os, "fchown", lambda fd, _u, _g: given.append(fd))
    elsewhere = seat.tmp_path / "elsewhere"
    elsewhere.mkdir()
    folder = seat.tmp_path / "dead-letter"
    if what == "folder":
        folder.symlink_to(elsewhere)
    else:
        folder.mkdir()
        (elsewhere / "secret").write_text("x")
        (folder / f"{msgraph_held.file_id('m1')}.json.handled").symlink_to(elsewhere / "secret")
    assert msgraph_replay.mark_handled("m1", state_path=str(seat.state_path)) == 1
    assert given == []
    assert what == "mark" or list(elsewhere.iterdir()) == []


def test_mail_marked_handled_before_this_version_starts_raises_no_alarm(seat) -> None:
    """The older image was holding it, and somebody has answered it by hand."""
    poller = seat.poller(_Client(_mail("m1", NOW - timedelta(hours=3))))
    poller._state._failures["m1"] = 4
    assert msgraph_replay.mark_handled("m1", state_path=str(seat.state_path)) == 0
    assert poller.poll_once() == 0
    assert seat.forward.posts == [] and seat.seen() == ["m1"] and seat.cards() == []


@pytest.mark.parametrize("named_by", ["graph id", "alert id"])
def test_an_email_marked_as_handled_is_never_run(seat, named_by) -> None:
    poller = seat.poller(_Client(_mail("m1", NOW)), _no_answer)
    poller.poll_once()
    name = "m1" if named_by == "graph id" else msgraph_held.file_id("m1")
    assert msgraph_replay.mark_handled(name, state_path=str(seat.state_path)) == 0
    poller._forward_fn = seat.forward
    assert poller.poll_once() == 0
    assert seat.forward.posts == [] and seat.seen() == ["m1"] and seat.cards() == []


def test_a_held_email_that_leaves_the_mailbox_is_said_not_forgotten(seat) -> None:
    client = _Client(_mail("m1", NOW))
    poller = seat.poller(client, _no_answer)
    poller.poll_once()
    client.messages.clear()  # moved or deleted: the delta never returns it again
    poller.poll_once()
    (card,) = seat.cards()
    assert msgraph_held.LEFT_MAILBOX in card["request_text"]
    seat.now += timedelta(days=3)
    poller.poll_once()
    assert json.loads(seat.state_path.read_text())["held"]["entries"] == {}


def test_the_no_reply_check_owns_a_listed_email_after_half_an_hour_or_at_once_when_lost() -> None:
    def due(minutes: float, lost: float | None = None) -> bool:
        listed = (NOW - timedelta(minutes=minutes)).timestamp()
        return no_reply_handover.due({"received_at": listed, "turn_lost_at": lost}, NOW)

    assert not due(29) and due(30) and due(1, lost=NOW.timestamp())


@pytest.mark.parametrize("owned", ["half an hour", "lost turn", "not yet"])
def test_a_listed_email_has_one_owner_even_with_no_failure_on_record(seat, owned) -> None:
    """The router listed it, then the process that failed to admit it, and the
    poller's record of that, both went. Once the NO REPLY check owns it the
    poller must not forward it too."""
    minutes = 31 if owned == "half an hour" else 5
    listed = (NOW - timedelta(minutes=minutes)).timestamp()
    assert ri.record_inbound(vendor_message_id="m1", received_at=listed)
    if owned == "lost turn":
        assert ri.mark_turns_lost(["m1"]) == 1
    poller = seat.poller(_Client(_mail("m1", NOW)))
    assert poller.poll_once() == (1 if owned == "not yet" else 0)
    assert seat.seen() == ["m1"] and seat.cards() == []
