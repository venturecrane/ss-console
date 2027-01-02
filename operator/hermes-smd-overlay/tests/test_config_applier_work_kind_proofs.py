"""The seat side of a merged kind-proofs.yaml (config_applier.work_kind_proofs, 2026-12-09).

A seat's authored lane proofs used to reach it only through the provisioner plus
a boot, so PR #4475's six merged revocations sat in git while the seat kept
running those kinds on its own route. These tests drive the root config
applier's poll loop with a fake vault and a real temp TASKS_DATA_DIR, and read
the result back the way the gate reads it (``shared.work_kind_proofs.load``):

* a merged revocation published to the vault is ADOPTED by the next tick;
* the poll loop the entrypoint launches carries the adopter (``build_loop``);
* fail-static: a missing object, an R2 fault and a garbled body each keep the
  installed copy, and nothing ever touches ``kind-proofs.runtime.json``.
"""

from __future__ import annotations

import io
import json
import stat
from pathlib import Path

import pytest
from core.caretaker import kind_proofs as lp
from core.caretaker import settings_loop as applier_main
from core.caretaker.settings_loop import PollLoop

from shared import work_kind_proofs as gate

SLUG = "ashton-price"
KEY = f"vaults/{SLUG}/kind-proofs.yaml"
OLD = b"schema: 1\nlanes:\n  document-drafter.memo:\n    evidence: vfy_x\nrevoked: []\n"
REVOKED = (
    b"schema: 1\nlanes:\n  document-drafter.memo:\n    evidence: vfy_x\nrevoked:\n"
    b"  - key: document-drafter.memo\n    why: the firm's workspace takes it\n"
    b"    taken_by: workrunner\n"
)
RUNTIME = {
    "events": [{"key": "negotiation-watch", "event": "proven", "at": "2026-12-01T00:00:00Z"}]
}


class Missing(Exception):
    response = {"Error": {"Code": "404"}}


class FakeVault:
    """One object per key, each with an ETag; ``fail`` makes every call raise."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail = False
        self.gets = 0

    def put(self, key: str, body: bytes, etag: str) -> None:
        self.objects[key] = (body, etag)

    def head_object(self, *, Bucket, Key):  # noqa: N803 - boto3 names these keyword arguments
        if self.fail:
            raise RuntimeError("R2 unreachable")
        if Key not in self.objects:
            raise Missing()
        return {"ETag": self.objects[Key][1]}

    def get_object(self, *, Bucket, Key):  # noqa: N803 - boto3 names these keyword arguments
        self.gets += 1
        if self.fail:
            raise RuntimeError("R2 unreachable")
        if Key not in self.objects:
            raise Missing()
        return {"Body": io.BytesIO(self.objects[Key][0])}


@pytest.fixture
def seat(tmp_path: Path):
    tasks = tmp_path / "jobs"
    tasks.mkdir()
    (tasks / "kind-proofs.yaml").write_bytes(OLD)
    (tasks / "kind-proofs.runtime.json").write_text(json.dumps(RUNTIME))
    vault = FakeVault()
    adopter = lp.WorkKindProofsAdopter(
        s3_client=vault,
        bucket="smd-customer-config",
        slug=SLUG,
        target=tasks / "kind-proofs.yaml",
        chown=lambda _p: None,
    )
    loop = PollLoop(
        s3_client=vault,
        bucket="smd-customer-config",
        slug=SLUG,
        volume_path=tmp_path / "customer.yaml",
        epoch_file=tmp_path / ".config-epoch",
        audit_client=None,
        work_kind_proofs=adopter,
    )
    return tasks, vault, adopter, loop


def _runtime_untouched(tasks: Path) -> None:
    assert json.loads((tasks / "kind-proofs.runtime.json").read_text()) == RUNTIME


def test_a_merged_revocation_is_adopted_by_the_next_tick_and_the_gate_reads_it(seat):
    tasks, vault, _adopter, loop = seat
    assert gate.load(tasks).is_proven("document-drafter.memo")
    vault.put(KEY, REVOKED, '"e1"')

    loop.run_once()

    assert (tasks / "kind-proofs.yaml").read_bytes() == REVOKED
    assert stat.S_IMODE((tasks / "kind-proofs.yaml").stat().st_mode) == 0o644
    proofs = gate.load(tasks)
    assert not proofs.is_proven("document-drafter.memo")
    assert proofs.card_why("document-drafter.memo")["revoked_taken_by"] == "workrunner"
    _runtime_untouched(tasks)


def test_an_unchanged_etag_is_not_fetched_again(seat):
    _tasks, vault, adopter, _loop = seat
    vault.put(KEY, REVOKED, '"e1"')
    assert adopter.step() is lp.Outcome.APPLIED
    assert adopter.step() is lp.Outcome.UNCHANGED
    assert vault.gets == 1


def test_the_loop_the_entrypoint_launches_carries_the_adopter(monkeypatch, tmp_path):
    for name, value in {
        "CUSTOMER_SLUG": SLUG,
        "R2_BUCKET_CONFIG": "smd-customer-config",
        gate.DIR_ENV: str(tmp_path),
        "SMD_APPLIER_VOLUME_PATH": str(tmp_path / "customer.yaml"),
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(applier_main.root, "vault_client", lambda _who: FakeVault())
    monkeypatch.setattr(applier_main.root, "recorder_client", lambda _slug: None)
    monkeypatch.setattr(applier_main, "_build_spec_verifier", lambda *a: None)

    loop = applier_main.build_loop()

    assert isinstance(loop.work_kind_proofs, lp.WorkKindProofsAdopter)
    assert loop.work_kind_proofs.target == tmp_path / "kind-proofs.yaml"
    assert loop.work_kind_proofs.slug == SLUG


def test_fail_static_when_the_vault_has_no_object(seat):
    tasks, _vault, adopter, _loop = seat
    assert adopter.step() is lp.Outcome.ABSENT
    assert (tasks / "kind-proofs.yaml").read_bytes() == OLD
    _runtime_untouched(tasks)


def test_fail_static_on_an_r2_fault_and_retried_next_tick(seat):
    tasks, vault, adopter, _loop = seat
    vault.put(KEY, REVOKED, '"e1"')
    vault.fail = True
    assert adopter.step() is lp.Outcome.RETRY
    assert (tasks / "kind-proofs.yaml").read_bytes() == OLD
    vault.fail = False
    assert adopter.step() is lp.Outcome.APPLIED
    assert (tasks / "kind-proofs.yaml").read_bytes() == REVOKED


@pytest.mark.parametrize(
    "body",
    [b"", b"lanes: [x]\n", b"schema: 1\nrevoked: []\n", b"lanes: {}\nrevoked: []\n", b"\xff\xfe"],
    ids=["empty", "lanes-not-mapping", "no-lanes", "no-schema", "not-utf8"],
)
def test_fail_static_on_bytes_the_gate_could_not_read(seat, body):
    tasks, vault, adopter, _loop = seat
    vault.put(KEY, body, '"bad"')
    assert adopter.step() is lp.Outcome.REJECTED
    assert (tasks / "kind-proofs.yaml").read_bytes() == OLD
    # A refused object is not fetched again until its ETag moves.
    assert adopter.step() is lp.Outcome.UNCHANGED
    assert vault.gets == 1
    vault.put(KEY, REVOKED, '"good"')
    assert adopter.step() is lp.Outcome.APPLIED
    _runtime_untouched(tasks)


def test_a_work_kind_proofs_fault_never_costs_the_config_apply(seat):
    _tasks, _vault, _adopter, loop = seat

    class Boom:
        def step(self):
            raise RuntimeError("boom")

    loop.work_kind_proofs = Boom()
    assert loop.run_once() is None  # no customer.yaml object: nothing applied, no raise


def test_an_object_over_the_cap_is_refused_once_not_fetched_every_tick(seat):
    tasks, vault, adopter, _loop = seat
    big = REVOKED + b"#" * (lp.MAX_BYTES + 10) + b"\n"
    vault.put(KEY, big, '"big"')
    assert adopter.step() is lp.Outcome.REJECTED
    assert (tasks / "kind-proofs.yaml").read_bytes() == OLD
    # Refused like any unreadable body: not fetched again until its ETag moves.
    assert adopter.step() is lp.Outcome.UNCHANGED
    assert vault.gets == 1
    vault.put(KEY, REVOKED, '"small"')
    assert adopter.step() is lp.Outcome.APPLIED
    _runtime_untouched(tasks)
