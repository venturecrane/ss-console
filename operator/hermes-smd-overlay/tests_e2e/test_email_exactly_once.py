"""Every firm email reaches the Operator exactly once, whatever the gateway does
while it is taking it in (2026-12-16: a gateway froze with mail in hand).

Real parts: the poller and its real HTTP forward, the router plugin, and the
pinned Hermes adapter, admission ledger and agent in a process of their own
(``_gateway_peer.py``) that is frozen and killed with SIGKILL. A "turn" is a
model request that names the email, counted at the model stub, which outlives
every gateway.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from shared import msgraph_poller, request_cards, request_index, smd_owed
from shared.audit_contract import CREATE_TABLE_SQL
from tests_e2e._model_stub import AnthropicMessagesStub, ModelScript

OVERLAY = Path(__file__).resolve().parents[1]
SECRET = "route-secret-e2e"
ADMIN, STAFF = "partner@firm.example", "clerk@firm.example"
SEAT = {
    "customer_id": "acme",
    "scope": {"admins": [ADMIN], "inbound_allow_from": [ADMIN, STAFF]},
    "connectors": {"Email": {"adapter": "msgraph", "enabled": True}},
}


def _until(check: Callable[[], Any], what: str, seconds: float = 60) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value := check():
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class _Mailbox:
    """The Graph client's poll: every message, each cycle, as a held cursor does."""

    mailbox = "operator@firm.example"

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def add(self, name: str, sender: str, subject: str = "") -> None:
        self.messages.append(
            {
                "id": f"AAMk-{name}",
                "conversationId": f"conv-{name}",
                "internetMessageId": f"<{name}@firm.example>",
                "from": {"emailAddress": {"address": sender}},
                "subject": subject or f"Request {name}",
                "body": {"contentType": "Text", "content": f"Please handle {name}."},
                "receivedDateTime": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )

    def poll_delta(self, _link: str | None) -> tuple[list[dict], str, bool]:
        return [dict(m) for m in self.messages], "delta", False


class _Rig:
    PEER = "_gateway_peer.py"
    extra: dict[str, Any] = {}

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from bootstrap.translate import _INBOUND_EMAIL_PROMPT_MSGRAPH

        self.root, self.home = root, root / "hermes"
        self.home.mkdir()
        self.prompt = _INBOUND_EMAIL_PROMPT_MSGRAPH
        self.entered = 0
        self.answer = threading.Event()
        self.answer.set()
        self.script = ModelScript()
        take = self.script.take

        def gated(record: Any, messages: Any) -> Any:
            self.entered += 1
            self.answer.wait(60)
            return take(record, messages)

        monkeypatch.setattr(self.script, "take", gated)
        self.stub = AnthropicMessagesStub(self.script)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        (self.home / "config.yaml").write_text(
            json.dumps(
                {
                    "model": {
                        "default": "claude-sonnet-4-6",
                        "provider": "anthropic",
                        "base_url": self.stub.base_url,
                    },
                    "auxiliary": {"title_generation": {"enabled": False}},
                }
            )
        )
        seat = root / "customer.yaml"
        seat.write_text(json.dumps(SEAT))
        self.env = {
            "HERMES_HOME": str(self.home),
            "SMD_CUSTOMER_YAML_PATH": str(seat),
            "SMD_REQUEST_INDEX_DB_PATH": str(root / "requests.db"),
            "SMD_REQUEST_CARDS_DB_PATH": str(root / "cards.db"),
            "SMD_MSGRAPH_STATE_PATH": str(root / "msgraph" / "delta-state.json"),
        }
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(msgraph_poller, "_GATEWAY_PORT", self.port)
        monkeypatch.setattr(msgraph_poller, "_FORWARD_TIMEOUT_S", 2.0)
        self.ledger = root / "audit.db"
        conn = sqlite3.connect(self.ledger)
        conn.execute(CREATE_TABLE_SQL)
        conn.commit()
        conn.close()
        self.mail = _Mailbox()
        self.poller = msgraph_poller.MsGraphPoller(
            signing_secret=SECRET,
            yaml_path=str(seat),
            client_factory=lambda: self.mail,  # type: ignore[arg-type,return-value]
            audit_db_path_fn=lambda: str(self.ledger),
        )
        assert self.poller._ready()
        self.peer: subprocess.Popen | None = None

    def start(self, freeze: str = "none") -> None:
        (self.home / "ready").unlink(missing_ok=True)
        cfg = {
            "home": str(self.home),
            "seat": str(self.root / "customer.yaml"),
            "port": self.port,
            "secret": SECRET,
            "prompt": self.prompt,
            "freeze": freeze,
            "overlay": str(OVERLAY),
            **self.extra,
        }
        env = {
            **os.environ,
            **self.env,
            "PYTHONPATH": str(OVERLAY),
            "ANTHROPIC_API_KEY": "sk-ant-e2e-harness-not-a-key",
            "SMD_WEBHOOK_SIGNING_SECRET": SECRET,
            "SMD_REWAKE_OUTCOME_DIR": str(self.root / "rewake"),
            "HERMES_DISABLE_LAZY_INSTALLS": "1",
        }
        log = (self.root / "gateway.log").open("ab")
        peer = Path(__file__).with_name(self.PEER)
        self.peer = subprocess.Popen(
            [sys.executable, str(peer), json.dumps(cfg)], env=env, stdout=log, stderr=log
        )
        log.close()

        def ready() -> bool:
            assert self.peer is not None
            if self.peer.poll() is not None:
                raise AssertionError((self.root / "gateway.log").read_text()[-4000:])
            return (self.home / "ready").exists()

        _until(ready, "the gateway to start", 120)

    def kill(self) -> None:
        if self.peer is not None:
            self.peer.send_signal(signal.SIGKILL)
            self.peer.wait()

    def stop(self) -> None:
        self.answer.set()
        self.kill()
        self.stub.stop()

    def turns(self, name: str) -> int:
        """Model requests whose own prompt is this email's."""
        marker = f"message_id: AAMk-{name}\\n"
        return sum(marker in json.dumps(r.body.get("messages")) for r in self.script.requests)

    def admissions(self) -> list[tuple[str, str | None]]:
        conn = sqlite3.connect(f"file:{self.home / 'state.db'}?mode=ro", uri=True)
        try:
            return conn.execute("SELECT status, outcome FROM session_admissions").fetchall()
        finally:
            conn.close()

    def settled(self, count: int) -> None:
        _until(
            lambda: [s for s, _ in self.admissions()] == ["terminal"] * count,
            f"{count} admission(s) to finish",
        )

    def held(self) -> dict[str, Any]:
        state = self.poller._state
        assert state is not None
        return {k: v for k, v in state.held.entries.items() if not v["reason"]}


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Rig]:
    made = _Rig(tmp_path, monkeypatch)
    yield made
    made.stop()


def test_frozen_after_admission_then_killed_runs_once(rig: _Rig) -> None:
    """One email is admitted and frozen before its turn, a second gets no answer
    at all. After the restart each runs once, and the first's retry is taken as
    the duplicate it is: an administrator's was refused forever."""
    rig.mail.add("one", ADMIN)
    rig.mail.add("two", STAFF)
    rig.start("committed")
    assert rig.poller.poll_once() == 0
    assert rig.admissions() == [("queued", None)]
    rig.kill()

    rig.start()
    assert rig.poller.poll_once() == 2
    rig.settled(2)
    assert (rig.turns("one"), rig.turns("two")) == (1, 1)
    assert rig.held() == {}
    assert rig.poller.poll_once() == 0
    assert (rig.turns("one"), rig.turns("two")) == (1, 1)


def test_frozen_before_anything_was_admitted_runs_once(rig: _Rig) -> None:
    rig.mail.add("one", ADMIN)
    rig.start("arrival")
    assert rig.poller.poll_once() == 0
    rig.kill()
    rig.start()
    assert rig.poller.poll_once() == 1
    rig.settled(1)
    assert rig.turns("one") == 1


def test_a_gateway_that_answers_after_the_poller_gave_up_runs_once(rig: _Rig) -> None:
    """No restart: the loop thaws and finishes the first copy. The email was
    opened in the mailbox meanwhile, which changes nothing the gateway reads."""
    rig.mail.add("one", ADMIN)
    rig.start("hook")
    assert rig.poller.poll_once() == 0
    (rig.home / "thaw").touch()
    rig.settled(1)
    rig.mail.messages[0].update(isRead=True, changeKey="CQAAA2")
    assert rig.poller.poll_once() == 1
    assert rig.turns("one") == 1 and rig.held() == {}


def test_an_email_whose_words_changed_between_tries_still_runs_once(rig: _Rig) -> None:
    """Not what the fix was built from: the retry is a different email to the
    gateway, under an id it has. It refuses it, and the poller says so rather
    than running the new words."""
    rig.mail.add("one", STAFF)
    rig.start("hook")
    assert rig.poller.poll_once() == 0
    (rig.home / "thaw").touch()
    rig.settled(1)
    rig.mail.messages[0]["subject"] = "Request one [External]"
    assert rig.poller.poll_once() == 0
    assert rig.turns("one") == 1
    assert list(rig.held()) == ["AAMk-one"]


def test_listed_then_the_admission_write_failed_is_not_lost(rig: _Rig) -> None:
    """The router has seen and listed the email, then the ledger write fails.
    The retry used to be dropped as a replay, and answered ``accepted``."""
    rig.mail.add("one", STAFF)
    rig.start("storage")
    assert rig.poller.poll_once() == 0
    assert request_index.read_request("AAMk-one") is not None
    assert rig.admissions() == []
    assert rig.poller.poll_once() == 1
    rig.settled(1)
    assert rig.turns("one") == 1


def test_turns_killed_midway_go_to_the_no_reply_check_at_once(
    rig: _Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Four turns are running when the gateway dies. None runs again. The check
    that finds an unanswered email after half an hour takes each one now, as it
    would then: the one already answered opens no row, and nobody gets two."""
    rows: list[str] = []
    monkeypatch.setattr(smd_owed, "hand_over_no_reply", lambda ref, **_kw: rows.append(ref) is None)
    rig.mail.add("one", ADMIN)
    rig.mail.add("two", STAFF)
    rig.mail.add("answered", STAFF)
    rig.mail.add("reply", ADMIN, subject="Re: your weekly list")
    rig.answer.clear()
    rig.start()
    assert rig.poller.poll_once() == 4
    _until(lambda: rig.entered == 4, "four turns to start")
    conn = sqlite3.connect(rig.ledger)
    conn.execute(
        "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?,?,?,?,?)",
        (
            "r1",
            datetime.now(timezone.utc).isoformat(),
            "REPLY_SENT",
            "agent",
            json.dumps({"in_reply_to": "AAMk-answered", "session_id": "s"}),
        ),
    )
    conn.commit()
    conn.close()

    def check(after: timedelta = timedelta()) -> None:
        request_cards.send_due_cards(
            slug="acme",
            key="k",
            url="https://console.example/card",
            audit_db_path=str(rig.ledger),
            post_fn=lambda *_a: 200,
            now_fn=lambda: time.time() + after.total_seconds(),
        )

    check()
    assert rows == []
    rig.kill()
    rig.answer.set()
    rig.start()
    _until(
        lambda: all(r["turn_lost_at"] for r in request_index.read_requests(0)),
        "the lost turns to be found",
        20,
    )
    check()
    want = {"<one@firm.example>", "<two@firm.example>", "<reply@firm.example>"}
    assert len(rows) == 3 and set(rows) == want
    rig.poller.poll_once()
    check(timedelta(minutes=31))
    assert len(rows) == 3
    assert [o for _s, o in rig.admissions()] == ["interrupted"] * 4
    assert rig.entered == 4


def test_a_healthy_turn_that_ends_in_silence_is_handed_over_at_once(
    rig: _Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing freezes or restarts. The model answers in plain text, which a Graph
    seat sends to nobody: no reply, no task, no row."""
    rows: list[str] = []
    monkeypatch.setattr(smd_owed, "hand_over_no_reply", lambda ref, **_kw: rows.append(ref) is None)
    rig.mail.add("one", STAFF)
    rig.start()
    assert rig.poller.poll_once() == 1
    _until(lambda: request_index.read_requests(0)[0]["turn_ended_at"], "the turn's end", 30)
    request_cards.send_due_cards(
        slug="acme",
        key="k",
        url="https://console.example/card",
        audit_db_path=str(rig.ledger),
        post_fn=lambda *_a: 200,
        now_fn=lambda: time.time() + 61,
    )
    assert rows == ["<one@firm.example>"] and rig.turns("one") == 1
    assert "turn text dropped: email=AAMk-one" in (rig.home / "logs" / "errors.log").read_text()
