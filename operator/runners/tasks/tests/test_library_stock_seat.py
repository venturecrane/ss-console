"""Root's half of stocking one example on the seat (``tasks/library_stock_seat.py``): the pair
``library_setup/stock.write`` left, sent to the broker, its answer waited for; and the installed
ledger's examples listed without bytes. Every id and byte is invented."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from tasks import library_stock_seat as S
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.library_setup.stock import MADE, SIDECAR

DATA = b"PK\x03\x04 an invented finished paper"
SHA = hashlib.sha256(DATA).hexdigest()
APPLIER = Path(__file__).resolve().parents[3] / "hermes-smd-overlay" / "spec_applier" / "library.py"


def _pair(tmp_path: Path, **over) -> Path:
    d = tmp_path / "made"
    d.mkdir(exist_ok=True)
    (d / MADE).write_bytes(DATA)
    side = {
        "kind": "discovery_set",
        "attorney": "attorney-k",
        "source_file_id": "file-4401",
        "source_version": "ver-4401",
        "contract": "example",
        "fixed_strings": [],
        "set_type": "special_interrogatories",
        "counts": {},
        **over,
    }
    (d / SIDECAR).write_text(json.dumps({k: v for k, v in side.items() if v is not ...}))
    return d


class Broker:
    """A fake broker: the submit answer, then one status answer per poll."""

    def __init__(self, submit: dict, statuses: list[dict]) -> None:
        self.submit, self.statuses, self.calls = submit, list(statuses), []

    def __call__(self, payload: dict) -> dict:
        self.calls.append(payload)
        if payload["action"] == "library_stock_submit":
            return self.submit
        return self.statuses.pop(0) if self.statuses else {"ok": True, "state": "pending"}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s


SPOOLED = {"ok": True, "spooled": True, "run_id": "run-1"}


def _done(status: str, reasons=()) -> dict:
    return {"ok": True, "run_id": "run-1", "state": "complete", "status": status, "reasons": list(reasons)}


def _run(tmp_path, broker, matter=None, wait=240.0, **over):
    clock = Clock()
    return S.submit(broker, _pair(tmp_path, **over), SHA, matter, wait, clock, clock.sleep), clock


@pytest.mark.parametrize("status", ["installed", "accepted_pending_install"])
def test_an_accepted_example_answers_its_status_and_exits_zero(tmp_path, status, capsys) -> None:
    broker = Broker(SPOOLED, [{"ok": True, "state": "pending"}, _done(status)])
    code = S.main(["submit", "--dir", str(_pair(tmp_path)), "--sha256", SHA], euid=lambda: 0, request=broker)
    out = json.loads(capsys.readouterr().out.strip())
    assert (code, out) == (0, {"status": status, "reasons": [], "run_id": "run-1"})
    sent = broker.calls[0]
    assert base64.b64decode(sent["data_b64"]) == DATA and sent["sha256"] == hashlib.sha256(DATA).hexdigest()
    assert (sent["kind"], sent["set_type"], sent["source_file_id"], sent["source_matter_id"]) == (
        "discovery_set", "special_interrogatories", "file-4401", None)  # fmt: skip


def test_the_source_matter_comes_from_the_sidecar_or_the_flag(tmp_path) -> None:
    broker = Broker(SPOOLED, [_done("installed")])
    _run(tmp_path, broker, source_matter_id="matter-12")
    assert broker.calls[0]["source_matter_id"] == "matter-12"
    broker = Broker(SPOOLED, [_done("installed")])
    _run(tmp_path, broker, matter="matter-99", source_matter_id="matter-12")
    assert broker.calls[0]["source_matter_id"] == "matter-99"


def test_a_rejection_is_answered_with_its_reasons_and_exits_one(tmp_path, capsys) -> None:
    broker = Broker(SPOOLED, [_done("rejected", ["this seat does not accept examples yet"])])
    code = S.main(["submit", "--dir", str(_pair(tmp_path)), "--sha256", SHA], euid=lambda: 0, request=broker)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["status"] == "rejected" and out["reasons"] == ["this seat does not accept examples yet"]


def test_a_broker_refusal_spools_nothing_and_says_its_code(tmp_path) -> None:
    broker = Broker({"ok": True, "spooled": False, "code": "already_held", "reason": "held"}, [])
    out, _ = _run(tmp_path, broker)
    assert out == {"status": "refused", "reasons": ["already_held", "held"], "run_id": None}
    assert [c["action"] for c in broker.calls] == ["library_stock_submit"]


def test_no_answer_in_time_is_a_timeout_after_a_bounded_wait(tmp_path) -> None:
    broker = Broker(SPOOLED, [])
    out, clock = _run(tmp_path, broker, wait=30.0)
    assert out["status"] == "timeout" and out["run_id"] == "run-1"
    assert 30.0 <= clock.now <= 30.0 + S.POLL_SECONDS
    polls = [c for c in broker.calls if c["action"] == "library_stock_status"]
    assert len(polls) == int(30.0 / S.POLL_SECONDS) + 1


def test_a_status_read_that_fails_is_polled_again(tmp_path) -> None:
    answers = iter([BrokerError("broker socket: gone"), _done("installed")])

    def broker(payload: dict) -> dict:
        if payload["action"] == "library_stock_submit":
            return SPOOLED
        got = next(answers)
        if isinstance(got, Exception):
            raise got
        return got

    out, _ = _run(tmp_path, broker)
    assert out["status"] == "installed"


def test_only_an_example_pair_is_sent_and_only_by_root(tmp_path, capsys) -> None:
    broker = Broker(SPOOLED, [])
    out, _ = _run(tmp_path, broker, contract="styles")
    assert out["status"] == "unreadable" and broker.calls == []
    code = S.main(["submit", "--dir", str(_pair(tmp_path)), "--sha256", SHA], euid=lambda: 1000, request=broker)
    assert code == 1 and json.loads(capsys.readouterr().out)["reasons"] == ["not_root"]
    assert broker.calls == []


def _installed(spec: Path, doc: dict, copies: dict[str, bytes]) -> None:
    raw = json.dumps(doc).encode()
    (spec / "library" / "files").mkdir(parents=True)
    (spec / "library" / "accepted.json").write_bytes(raw)
    for sha, data in copies.items():
        (spec / "library" / "files" / f"{sha}.docx").write_bytes(data)
    manifest = {"library_ledger": {"library/accepted.json": {"sha256": hashlib.sha256(raw).hexdigest()}}}
    (spec / "manifest.json").write_text(json.dumps(manifest))


def _entry(file_id: str, sha: str, contract: str = "example", **over) -> dict:
    e = {"kind": "memo", "attorney": None, "file_id": file_id, "version": "filed", "sha256": sha,
         "contract": contract, "accepted_by": f"smd:from-firm-filing:{file_id}",
         "accepted_at": "2026-12-20T10:00:00Z", "replaces": None}  # fmt: skip
    return {**e, **over}


def test_the_ledger_lists_examples_without_bytes_and_the_retired(tmp_path) -> None:
    a, b, c = "a" * 64, "b" * 64, "c" * 64
    doc = {
        "schema_version": 1,
        "entries": [_entry("f-base", c, "styles"), _entry("f-1", a, source_matter_id="matter-1"), _entry("f-2", b)],
        "superseded": [_entry("f-0", "d" * 64, retired={"by": "smd", "at": "2026-12-21T10:00:00Z", "why": "x"})],
    }
    _installed(tmp_path, doc, {a: b"12345"})
    out = S.ledger(tmp_path)
    assert out["state"] == "ok"
    assert [(e["file_id"], e["source_matter_id"], e["size"]) for e in out["examples"]] == [
        ("f-1", "matter-1", 5), ("f-2", None, None)]  # fmt: skip
    assert out["superseded"] == [{"file_id": "f-0", "sha256": "d" * 64, "retired": True}]
    assert "data" not in json.dumps(out)


def test_an_empty_or_unusable_ledger_says_so(tmp_path) -> None:
    assert S.ledger(tmp_path / "none")["state"] == "empty"
    (tmp_path / "library").mkdir()
    (tmp_path / "library" / "accepted.json").write_text("{}")
    got = S.ledger(tmp_path)
    assert got["state"] == "unusable" and got["why"] and got["examples"] == []


def test_an_unknown_run_stops_the_wait_at_once(tmp_path) -> None:
    broker = Broker(SPOOLED, [{"ok": True, "run_id": "run-1", "state": "unknown_run"}])
    out, clock = _run(tmp_path, broker)
    assert out["status"] == "unknown_run" and clock.now == 0.0


def _refused_by_folder(tmp_path, d: Path, sha: str = SHA) -> dict:
    broker = Broker(SPOOLED, [])
    clock = Clock()
    out = S.submit(broker, d, sha, None, 240.0, clock, clock.sleep)
    assert broker.calls == [], "nothing is sent for a folder that is refused"
    return out


def test_a_made_file_that_is_a_link_is_refused(tmp_path) -> None:
    d = _pair(tmp_path)
    target = tmp_path / "elsewhere.docx"
    target.write_bytes(DATA)
    (d / MADE).unlink()
    (d / MADE).symlink_to(target)
    assert _refused_by_folder(tmp_path, d)["status"] == "unreadable"


def test_a_folder_that_is_a_link_is_refused(tmp_path) -> None:
    link = tmp_path / "linked"
    link.symlink_to(_pair(tmp_path), target_is_directory=True)
    assert _refused_by_folder(tmp_path, link)["status"] == "unreadable"


def test_bytes_swapped_after_the_caller_made_them_are_refused(tmp_path) -> None:
    d = _pair(tmp_path)
    (d / MADE).write_bytes(b"PK\x03\x04 other bytes put there later")
    assert _refused_by_folder(tmp_path, d)["status"] == "sha_mismatch"


def test_a_file_over_the_copy_ceiling_is_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(S, "MAX_COPY_BYTES", len(DATA) - 1)
    assert _refused_by_folder(tmp_path, _pair(tmp_path))["status"] == "too_large"


def test_the_ceiling_is_the_appliers_own() -> None:
    """The tasks venv cannot import the overlay; the applier's constant is read from its source."""
    import ast

    tree = ast.parse(APPLIER.read_text("utf-8"))
    (node,) = [
        n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "MAX_COPY_BYTES"
    ]
    assert all(isinstance(x, (ast.BinOp, ast.Constant, ast.Mult)) for x in ast.walk(node.value))
    assert eval(compile(ast.Expression(node.value), "applier", "eval")) == S.MAX_COPY_BYTES
