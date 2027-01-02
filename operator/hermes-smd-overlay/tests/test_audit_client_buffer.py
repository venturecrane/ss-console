"""The gateway's audit gap buffer: rows survive a broker that is not listening.

SMD-OPERATOR-9 / SS-WEB-6..9: every audit row the gateway wrote while the broker
was down (a respawn, a starved boot) was dropped and tallied, about 3 minutes
after every release on every seat. These tests run a REAL Unix-socket broker
that can be stopped (socket file left behind, so connect() gets ECONNREFUSED,
the exact production error), started again, or made to accept and never answer.

Falsifier: forcing the unbuffered path in ``BrokerAuditClient.execute`` fails
``test_gap_then_recovery_loses_nothing`` at the tally assertion, because the gap
write raised and counted.
"""

import json
import math
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
from core.recorder import client as audit_client
from core.recorder import lost_rows as counter
from core.recorder.client import (
    AuditWriteError,
    BrokerAuditClient,
    _GapBuffer,
    count_rows_held_by_a_dead_gateway,
)
from core.recorder.table import COLUMNS


class FakeBroker:
    """A line-JSON broker on a Unix socket that can go away and come back."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.rows: list[dict] = []
        self.reply = True
        self.hang_seconds = 0.0
        self.answer = b'{"ok":true}\n'
        #: Send this many bytes of the answer, pause, then the rest.
        self.split_at: int | None = None
        self.split_pause = 0.0
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if os.path.exists(self.path):
            os.unlink(self.path)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(self.path)
        s.listen(16)
        self._sock = s
        self._thread = threading.Thread(target=self._serve, args=(s,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Close the listener but LEAVE the socket file: connect() now refuses."""
        assert self._sock is not None
        # Linux does not wake a thread blocked in accept() on close() alone, and
        # the still-blocked accept keeps the listener answering. shutdown() does.
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # macOS: ENOTCONN on a listener; close() alone suffices there
        self._sock.close()
        self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _serve(self, s: socket.socket) -> None:
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            buf = bytearray()
            while not buf.endswith(b"\n"):
                chunk = conn.recv(65_536)
                if not chunk:
                    break
                buf.extend(chunk)
            self.rows.append(json.loads(buf)["row"])
            if self.hang_seconds:
                time.sleep(self.hang_seconds)
            if self.reply:
                try:
                    if self.split_at is None:
                        conn.sendall(self.answer)
                    else:
                        conn.sendall(self.answer[: self.split_at])
                        time.sleep(self.split_pause)
                        conn.sendall(self.answer[self.split_at :])
                except OSError:
                    pass


@pytest.fixture
def machine_home(tmp_path, monkeypatch):
    (tmp_path / ".smd").mkdir(mode=0o700)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def broker():
    # AF_UNIX paths are short (104 bytes on macOS); pytest's tmp_path is not.
    d = tempfile.mkdtemp(prefix="smdab", dir="/tmp")
    b = FakeBroker(os.path.join(d, "b.sock"))
    b.start()
    yield b
    try:
        b.stop()
    except AssertionError:
        pass
    if os.path.exists(b.path):
        os.unlink(b.path)
    os.rmdir(d)


@pytest.fixture
def as_gateway(monkeypatch):
    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid()))


def _params(n: int, metadata: str | None = '{"k":"v"}') -> tuple:
    vals = {c: None for c in COLUMNS}
    vals.update(
        id="ignored",
        ts="ignored",
        action_type="TOOL_CALL_COMPLETED",
        actor="agent",
        skill_name=f"row-{n}",
        metadata=metadata,
    )
    return tuple(vals[c] for c in COLUMNS)


#: Set when the current test ends. Replaced per test by the fixture below.
_test_over = threading.Event()


@pytest.fixture(autouse=True)
def no_retrier_outlives_its_test(machine_home):
    """End every retry thread a test started before that test's env is undone.

    The retrier is a daemon thread that lives until its queue drains or its
    deadline (120s) passes, and the tally it writes on giving up (and the one
    ``AuditWriteError`` writes on an ambiguous send) goes to ``$HERMES_HOME``
    as it is AT THAT MOMENT. A thread left running by one test therefore
    counted its loss into whichever later test was running: the silent-broker
    test's retrier timed out ~0.5s after that test ended and landed a second
    count in ``test_ambiguous_send_is_counted_not_resent`` (1 expected, 2 seen)
    whenever the suite ran slowly enough. Here the test's own clock jumps past
    every deadline and its sleeps wake, so each retrier gives up now, into this
    test's home, and is joined; one still alive fails the test that leaked it.
    """
    global _test_over
    over = _test_over = threading.Event()
    before = set(threading.enumerate())
    yield
    over.set()
    # Asked again until none is left: a retrier that ends can hand its row to a late-reply
    # thread of its own, which a list taken once before the join never held.
    while started := [
        t
        for t in threading.enumerate()
        if t.name in ("smd-audit-gap-retry", "smd-audit-late-reply") and t not in before
    ]:
        for t in started:
            t.join(timeout=5)
        assert not [t for t in started if t.is_alive()], "a gap retrier outlived its test"


def _gap(home: Path, *, pause: float = 0.02, **kw) -> _GapBuffer:
    """A buffer whose retry sleeps last ``pause`` seconds, cut short (and its
    deadline reached) when the test ends."""
    over = _test_over
    kw.setdefault("sleep", lambda s: over.wait(pause))
    kw.setdefault("clock", lambda: math.inf if over.is_set() else time.monotonic())
    return _GapBuffer(hermes_home=str(home), **kw)


def _client(broker: FakeBroker, gap: _GapBuffer, **kw) -> BrokerAuditClient:
    return BrokerAuditClient(
        socket_path=broker.path, buffer_on_unreachable=True, gap_buffer=gap, **kw
    )


def _tally(home: Path) -> int:
    return counter.read_audit_write_failures(str(home)) or 0


def _held_file(home: Path) -> Path:
    return home / ".smd" / "audit_gap_held"


def _wait_until(pred, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def test_gap_then_recovery_loses_nothing(machine_home, broker, as_gateway):
    gap = _gap(machine_home)
    c = _client(broker, gap)
    c.execute("INSERT", *_params(1))
    broker.stop()
    assert c.execute("INSERT", *_params(2)) == 1
    assert c.execute("INSERT", *_params(3)) == 1
    broker.start()
    c.execute("INSERT", *_params(4))
    assert _wait_until(lambda: len(broker.rows) == 4)
    assert [r["skill_name"] for r in broker.rows] == ["row-1", "row-2", "row-3", "row-4"]
    assert _tally(machine_home) == 0
    held = json.loads(broker.rows[1]["metadata"])
    assert held["k"] == "v" and held["buffered_at"].endswith("Z")
    assert "buffered_at" not in json.loads(broker.rows[0]["metadata"])
    assert _wait_until(lambda: not _held_file(machine_home).exists())


def test_retrier_flushes_a_quiet_seat(machine_home, broker, as_gateway):
    gap = _gap(machine_home)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    broker.start()
    assert _wait_until(lambda: len(broker.rows) == 1)
    assert _wait_until(lambda: len(gap) == 0)
    assert _tally(machine_home) == 0


def test_a_silent_broker_never_stalls_a_hook(machine_home, broker, as_gateway):
    """Accepts, never answers: the retry thread waits out its timeouts, the
    tool call does not."""
    gap = _gap(machine_home)
    c = _client(broker, gap, timeout=0.5)
    broker.stop()
    c.execute("INSERT", *_params(1))
    broker.reply = False
    broker.hang_seconds = 2.0
    broker.start()
    assert _wait_until(lambda: len(broker.rows) == 1)  # retrier is now inside recv
    started = time.monotonic()
    c.execute("INSERT", *_params(2))
    assert time.monotonic() - started < 0.1


def test_an_earlier_tests_retrier_counts_nothing_here(machine_home, broker, as_gateway):
    """Runs right after the silent-broker test on purpose (file order). That
    test leaves its retrier inside a 0.5s recv; unjoined, its ambiguous send is
    tallied into THIS test's home. This is the order that flaked
    ``test_ambiguous_send_is_counted_not_resent``; here it fails every time."""
    time.sleep(0.8)
    assert _tally(machine_home) == 0


def test_not_the_gateway_still_fails_and_counts(machine_home, broker, monkeypatch):
    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid() + 1))
    gap = _gap(machine_home)
    c = _client(broker, gap)
    broker.stop()
    with pytest.raises(AuditWriteError, match="Connection refused"):
        c.execute("INSERT", *_params(1))
    assert len(gap) == 0
    assert _tally(machine_home) == 1


def test_unset_gateway_pid_is_closed(machine_home, broker, monkeypatch):
    monkeypatch.delenv("SMD_GATEWAY_PID", raising=False)
    c = _client(broker, _gap(machine_home))
    broker.stop()
    with pytest.raises(AuditWriteError):
        c.execute("INSERT", *_params(1))
    assert _tally(machine_home) == 1


def test_default_client_is_unchanged_fail_closed(machine_home, broker, as_gateway):
    """The cost breaker and the gates must still see the failure on the spot."""
    gap = _gap(machine_home)
    c = BrokerAuditClient(socket_path=broker.path, gap_buffer=gap)
    broker.stop()
    with pytest.raises(AuditWriteError, match="audit broker socket error"):
        c.execute("INSERT", *_params(1))
    assert len(gap) == 0
    assert _tally(machine_home) == 1


def test_missing_socket_file_is_also_held(machine_home, broker, as_gateway):
    gap = _gap(machine_home, pause=10)
    c = _client(broker, gap)
    broker.stop()
    os.unlink(broker.path)
    c.execute("INSERT", *_params(1))
    assert len(gap) == 1
    assert _tally(machine_home) == 0


def test_socket_creation_failure_is_counted(machine_home, broker, as_gateway, monkeypatch):
    def no_fds(*a, **k):
        raise OSError(24, "Too many open files")

    c = _client(broker, _gap(machine_home))
    from shared import broker_socket

    monkeypatch.setattr(broker_socket.socket, "socket", no_fds)
    with pytest.raises(AuditWriteError, match="Too many open files"):
        c.execute("INSERT", *_params(1))
    assert _tally(machine_home) == 1


def test_full_buffer_drops_the_new_row_and_counts_once(machine_home, broker, as_gateway):
    gap = _gap(machine_home, max_rows=2, pause=10)
    c = _client(broker, gap)
    broker.stop()
    for n in (1, 2, 3):
        c.execute("INSERT", *_params(n))
    assert len(gap) == 2
    assert _tally(machine_home) == 1


def test_gap_past_deadline_counts_what_was_held(machine_home, broker, as_gateway):
    gap = _gap(machine_home, deadline_seconds=0.05)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    c.execute("INSERT", *_params(2))
    assert _wait_until(lambda: len(gap) == 0)
    assert _tally(machine_home) == 2
    assert not _held_file(machine_home).exists()


def test_exit_with_rows_pending_counts_them(machine_home, broker, as_gateway):
    gap = _gap(machine_home, pause=10)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    gap.drain_at_exit()
    assert len(gap) == 0
    assert _tally(machine_home) == 1
    assert not _held_file(machine_home).exists()


def test_rows_held_by_a_killed_gateway_are_counted_at_the_next_boot(
    machine_home, broker, as_gateway
):
    gap = _gap(machine_home, pause=10)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    c.execute("INSERT", *_params(2))
    assert _held_file(machine_home).read_text() == "2"
    # SIGKILL: no atexit ran. The next gateway's registration does this:
    assert count_rows_held_by_a_dead_gateway(str(machine_home)) == 2
    assert _tally(machine_home) == 2
    assert not _held_file(machine_home).exists()
    assert count_rows_held_by_a_dead_gateway(str(machine_home)) == 0


def test_ambiguous_send_is_counted_not_resent(machine_home, broker, as_gateway):
    """Sent but no reply: it may have landed, so it is never sent twice."""
    gap = _gap(machine_home)
    c = _client(broker, gap, timeout=0.2)
    broker.stop()
    c.execute("INSERT", *_params(1))
    broker.reply = False
    broker.start()
    assert _wait_until(lambda: len(gap) == 0)
    time.sleep(0.2)
    assert [r["skill_name"] for r in broker.rows] == ["row-1"]
    assert _tally(machine_home) == 1


def test_forked_child_drops_the_parents_rows_uncounted(machine_home, broker, as_gateway):
    gap = _gap(machine_home, pause=10)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    gap.reset_in_forked_child()
    assert len(gap) == 0
    assert _tally(machine_home) == 0


def test_non_json_metadata_is_kept_verbatim(machine_home, broker, as_gateway):
    gap = _gap(machine_home)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1, metadata="not json"))
    c.execute("INSERT", *_params(2, metadata=None))
    broker.start()
    assert _wait_until(lambda: len(broker.rows) == 2)
    m1 = json.loads(broker.rows[0]["metadata"])
    m2 = json.loads(broker.rows[1]["metadata"])
    assert m1["original"] == "not json" and "buffered_at" in m1
    assert set(m2) == {"buffered_at"}


def test_factory_passes_the_flag_through(monkeypatch, broker):
    monkeypatch.setenv(audit_client.SOCKET_ENV, broker.path)
    assert audit_client.audit_client_from_env("x")._buffer_on_unreachable is False
    assert (
        audit_client.audit_client_from_env("x", buffer_on_unreachable=True)._buffer_on_unreachable
        is True
    )


# ---------------------------------------------------------------------------
# Late replies and what pages (SMD-OPERATOR-9, 2026-12-12). The gateway's
# LLM_TURN_COMPLETED row, eight seconds into a release boot, waited past the 5s
# hook timeout for the broker's answer, was counted as lost (broker_io) and
# paged, though the broker goes on to write a row it has read. A late reply is
# now waited on in the background and only a real loss counts and pages.
# Falsifier: passing ``late=None`` in ``BrokerAuditClient._send_deferring``
# fails ``test_late_reply_that_lands_is_not_counted_or_paged`` (tally 1 and an
# ERROR line), the shape of the 2026-12-12 event.
# ---------------------------------------------------------------------------


def _reasons(home: Path) -> dict[str, int]:
    return counter.read_audit_write_failure_reasons(str(home)) or {}


def _errors(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]


def _late_threads_done() -> bool:
    return not [t for t in threading.enumerate() if t.name == "smd-audit-late-reply"]


def test_late_reply_that_lands_is_not_counted_or_paged(machine_home, broker, as_gateway, caplog):
    broker.hang_seconds = 0.4
    c = _client(broker, _gap(machine_home), timeout=0.1)
    started = time.monotonic()
    assert c.execute("INSERT", *_params(1)) == 1
    assert time.monotonic() - started < 0.35  # the hook waited its timeout, not the broker
    assert _held_file(machine_home).read_text() == "1"  # a kill now would count it
    assert _wait_until(_late_threads_done)
    assert [r["skill_name"] for r in broker.rows] == ["row-1"]  # sent once, never resent
    assert _tally(machine_home) == 0
    assert _errors(caplog) == []
    assert not _held_file(machine_home).exists()


def test_a_reply_split_across_the_timeout_is_read_whole(machine_home, broker, as_gateway, caplog):
    """Variation the fix was not built from: part of the answer arrives before
    the hook gives up, the rest after. The waiter must keep the part it has."""
    broker.split_at = 5
    broker.split_pause = 0.4
    c = _client(broker, _gap(machine_home), timeout=0.1)
    c.execute("INSERT", *_params(1))
    assert _wait_until(_late_threads_done)
    assert _tally(machine_home) == 0
    assert _errors(caplog) == []


def test_late_refusal_is_counted_and_pages(machine_home, broker, as_gateway, caplog):
    broker.hang_seconds = 0.3
    broker.answer = b'{"ok":false,"error":"internal_error"}\n'
    c = _client(broker, _gap(machine_home), timeout=0.1)
    c.execute("INSERT", *_params(1))
    assert _wait_until(_late_threads_done)
    assert _tally(machine_home) == 1
    assert _reasons(machine_home) == {"broker_refused:TOOL_CALL_COMPLETED": 1}
    assert any("reason=broker_refused" in m for m in _errors(caplog))


def test_silence_past_the_late_bound_is_counted_and_pages(machine_home, broker, as_gateway, caplog):
    broker.reply = False
    broker.hang_seconds = 3.0
    c = _client(broker, _gap(machine_home, late_reply_seconds=0.3), timeout=0.1)
    c.execute("INSERT", *_params(1))
    assert _wait_until(_late_threads_done)
    assert _tally(machine_home) == 1
    assert _reasons(machine_home) == {"broker_io:TOOL_CALL_COMPLETED": 1}
    assert any("reason=broker_io" in m for m in _errors(caplog))
    assert not _held_file(machine_home).exists()


def test_exit_while_awaiting_counts_once(machine_home, broker, as_gateway, caplog):
    broker.hang_seconds = 0.5
    gap = _gap(machine_home)
    c = _client(broker, gap, timeout=0.1)
    c.execute("INSERT", *_params(1))
    gap.drain_at_exit()
    assert _tally(machine_home) == 1
    assert any("reason=gap_exit" in m for m in _errors(caplog))
    assert _wait_until(_late_threads_done)  # the reply lands later; not counted again
    assert _tally(machine_home) == 1


def test_a_fail_closed_writer_still_fails_on_a_slow_reply(machine_home, broker, as_gateway):
    """The cost breaker and the gates hold no row: a slow reply is still a
    loss on the spot, raised to them, exactly as before."""
    broker.hang_seconds = 0.4
    c = BrokerAuditClient(socket_path=broker.path, gap_buffer=_gap(machine_home), timeout=0.1)
    with pytest.raises(AuditWriteError, match="timed out"):
        c.execute("INSERT", *_params(1))
    assert _tally(machine_home) == 1
    assert _late_threads_done()


def test_a_row_held_through_broker_startup_pages_nothing_and_lands(
    machine_home, broker, as_gateway, caplog
):
    gap = _gap(machine_home)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    broker.start()
    assert _wait_until(lambda: len(broker.rows) == 1 and len(gap) == 0)
    assert _tally(machine_home) == 0
    assert _errors(caplog) == []


def test_every_gap_loss_pages(machine_home, broker, as_gateway, caplog):
    # First, before any buffer here has a thread that could rewrite the record.
    _held_file(machine_home).write_text("2")
    assert count_rows_held_by_a_dead_gateway(str(machine_home)) == 2
    assert any("count=2 reason=gap_dead_gateway" in m for m in _errors(caplog))

    caplog.clear()
    gap = _gap(machine_home, deadline_seconds=0.05)
    c = _client(broker, gap)
    broker.stop()
    c.execute("INSERT", *_params(1))
    assert _wait_until(lambda: len(gap) == 0)
    assert any("reason=gap_deadline" in m for m in _errors(caplog))

    caplog.clear()
    full = _gap(machine_home, max_rows=1, pause=10)
    c = _client(broker, full)
    for n in (1, 2, 3):
        c.execute("INSERT", *_params(n))
    assert sum("reason=gap_full" in m for m in _errors(caplog)) == 1  # once per gap

    caplog.clear()
    full.drain_at_exit()
    assert any("reason=gap_exit" in m for m in _errors(caplog))


def test_a_non_gateway_writers_unreachable_still_pages(machine_home, broker, monkeypatch, caplog):
    """Through the real AuditLogWriter, as the hooks call it: a process that
    is not the gateway has no gap buffer, so the loss raises and pages."""
    from tests.test_audit_emit import load_plugin

    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid() + 1))
    plugin = load_plugin("hermes-smd-audit")
    writer = plugin.emit.AuditLogWriter(_client(broker, _gap(machine_home)))
    broker.stop()
    with pytest.raises(AuditWriteError):
        writer.write(plugin.schemas.AuditEvent(action_type="TOOL_CALL_COMPLETED", actor="agent"))
    assert _tally(machine_home) == 1
    assert any("audit_log INSERT failed" in m for m in _errors(caplog))
