"""The broker starts on a seat's audit.db whether or not it holds the removed
background-task tables (``jobs``, ``idempotency_keys``; ADR 0051, retired
2026-12-28), never creates them, and never drops them."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from workspace_broker import verbs
from workspace_broker.server import Broker

OLD_TABLES = ("jobs", "idempotency_keys")


def _tables(db: Path) -> set[str]:
    conn = sqlite3.connect(db)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()


def _start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, db: Path) -> Broker:
    customer = tmp_path / "customer.yaml"
    customer.write_text("customer_id: seat\n", encoding="utf-8")
    for name, value in {
        "SMD_WORKSPACE_BROKER_SOCKET": str(tmp_path / "b.sock"),
        "SMD_CUSTOMER_YAML": str(customer),
        "SMD_WORKSPACE_CREDENTIAL_PATH": str(tmp_path / "credential.json"),
        "CUSTOMER_SLUG": "seat",
        "SMD_GATEWAY_PID": "4242",
        "SMD_AUDIT_DB_PATH": str(db),
    }.items():
        monkeypatch.setenv(name, value)
    return Broker()


@pytest.mark.parametrize("present", [False, True])
def test_the_broker_starts_and_leaves_the_old_tables_as_it_found_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, present: bool
) -> None:
    db = tmp_path / "audit.db"
    if present:
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, status TEXT)")
        conn.execute("CREATE TABLE idempotency_keys (key TEXT PRIMARY KEY, job_id TEXT)")
        conn.commit()
        conn.close()

    broker = _start(monkeypatch, tmp_path, db)

    health = verbs.dispatch(broker, {"action": "health"}, 4242, None)
    assert health["ok"] is True and health["audit_ready"] is True
    tables = _tables(db)
    assert "audit_log" in tables
    assert {t for t in OLD_TABLES if t in tables} == (set(OLD_TABLES) if present else set())


REMOVED_VERBS = (
    "cancel",
    "claim",
    "create",
    "heartbeat",
    "idem_begin",
    "idem_complete",
    "list",
    "list_claimable",
    "read",
    "record",
)


@pytest.mark.parametrize("name", REMOVED_VERBS)
def test_a_removed_verb_is_unknown(name: str) -> None:
    assert f"job_{name}" not in verbs.TABLE
