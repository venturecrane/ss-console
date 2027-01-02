"""firm_inputs_applier: a firm's kind configuration adopted live, never unvalidated.

Driven against a fake vault (HEAD/LIST/GET), a temp config dir and a stub
validator, so every branch of a commit is exercised without R2 or the bundle.
Each test names the falsifier that would turn it red.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from core.caretaker import firm_inputs_loop as main_mod
from core.caretaker import fleet_facts
from core.caretaker.firm_inputs import (
    KEEP_VERSIONS,
    KINDS_BY_NAME,
    FirmInputsApplier,
    Outcome,
    ValidatorResult,
    authored_work_kinds,
    current_label,
    etag8,
)
from core.caretaker.heartbeat import build_payload

SLUG = "pilot"
BEAT = {
    "heartbeat_ts": "2026-11-04T12:00:01Z",
    "last_audit_ts": None,
    "last_skill_ts": None,
    "uptime_seconds": None,
    "version": None,
}


class NotFound(Exception):
    def __init__(self) -> None:
        super().__init__("404")
        self.response = {"Error": {"Code": "404"}}


class Body:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


class FakeVault:
    """An S3-shaped vault: objects with ETags, and a hook that fires mid-GET."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.on_get = None
        self.heads = 0

    def put(self, key: str, data: bytes, etag: str) -> None:
        self.objects[key] = (data, f'"{etag}"')

    def head_object(self, *, Bucket: str, Key: str):  # noqa: N803
        self.heads += 1
        if Key not in self.objects:
            raise NotFound()
        return {"ETag": self.objects[Key][1]}

    def list_objects_v2(self, *, Bucket: str, Prefix: str, ContinuationToken=None):  # noqa: N803
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        return {"Contents": [{"Key": k} for k in keys], "IsTruncated": False}

    def get_object(self, *, Bucket: str, Key: str):  # noqa: N803
        if self.on_get is not None:
            hook, self.on_get = self.on_get, None
            hook()
        return {"Body": Body(self.objects[Key][0])}


def publish_litigation(vault: FakeVault, etag: str, budget: str = "100") -> None:
    vault.put(
        f"vaults/{SLUG}/litigation/litigation-firm.yaml", f"budget: {budget}\n".encode(), etag
    )
    vault.put(f"vaults/{SLUG}/litigation/prompts/a.txt", b"prompt\n", "ffffffff00")


class StubValidator:
    """Exit 0 unless the staged litigation-firm.yaml says ``budget: bad``."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.code_override: int | None = None

    def __call__(self, argv: list[str]) -> ValidatorResult:
        self.calls.append(argv)
        if self.code_override is not None:
            return ValidatorResult(self.code_override, "validator missing")
        path = Path(argv[-1])
        text = (path / "litigation-firm.yaml" if path.is_dir() else path).read_text()
        if "bad" in text:
            return ValidatorResult(1, "litigation-firm.yaml: budget.monthly_usd must be a number")
        return ValidatorResult(0, "OK")


@pytest.fixture
def world(tmp_path: Path):
    vault = FakeVault()
    validator = StubValidator()
    owned: list[tuple[str, int]] = []
    applier = FirmInputsApplier(
        s3_client=vault,
        bucket="cfg",
        slug=SLUG,
        kinds=authored_work_kinds("litigation,medchron,note"),
        config_dir=tmp_path / "smd-config",
        state_dir=tmp_path / "run/smd-firm-inputs",
        kind_state_dir=tmp_path / "run/smd-kinds",
        validator=validator,
        chown=lambda p, uid, gid: owned.append((p, gid)),
        group_id=lambda g: {"tasks": 1001, "workspace-broker": 1002}[g],
        now=lambda: "2026-11-04T12:00:00Z",
        validator_ready=lambda path: True,
    )
    applier.config_dir.mkdir(parents=True)
    return applier, vault, validator, owned


def state(applier: FirmInputsApplier) -> dict:
    return json.loads((applier.state_dir / "state.json").read_text())


def test_etag8_and_the_authored_set() -> None:
    assert etag8('"1A2B3C4D5E6F"') == "1a2b3c4d"
    assert etag8('"abcdef12-3"') == "abcdef12"
    assert etag8(None) is None and etag8('"xyz"') is None
    # FALSIFIER: include a kind of work with no firm inputs (note, negotiation) and this fails.
    # The attorney roster is not a kind of work: it is watched on any seat that authors one.
    assert [
        work_kind.name for work_kind in authored_work_kinds("litigation, note,medchron,negotiation")
    ] == [
        "litigation",
        "medchron",
        "attorneys",
    ]
    assert authored_work_kinds("") == ()


def test_the_attorney_roster_is_validated_by_its_module_and_readable_by_every_uid(world) -> None:
    """The case-system connector reads the roster in the gateway, so its copy
    is root-owned and world-READABLE; every kind's stays root:tasks 0750/0640.
    FALSIFIER: own the roster like a kind of work (0640) and the gateway cannot read it."""
    applier, vault, validator, _ = world
    validator.code_override = 0
    vault.put(f"vaults/{SLUG}/attorneys/attorneys.json", b'{"schema_version": 1}\n', "abcdef120000")
    assert applier.tick()["attorneys"] is Outcome.APPLIED
    live = applier.config_dir / "attorneys"
    assert os.readlink(live) == "attorneys.vabcdef12"
    assert validator.calls[-1][1:3] == ["-m", "tasks.attorneys.firm"]
    assert oct(os.stat(live / "attorneys.json").st_mode & 0o777) == "0o644"
    assert oct(os.stat(live.resolve()).st_mode & 0o777) == "0o755"
    assert not (applier.config_dir / "attorneys-broker-firm.yaml").exists()
    assert state(applier)["attorneys"]["etag8"] == "abcdef12"
    assert set(fleet_facts.read_firm_inputs(applier.state_dir / "state.json")) == {"attorneys"}


def test_a_seat_with_no_roster_in_its_vault_gets_nothing_and_no_state(world) -> None:
    applier, _vault, _, _ = world
    assert applier.tick()["attorneys"] is Outcome.ABSENT
    assert not os.path.lexists(applier.config_dir / "attorneys")
    assert "attorneys" not in state(applier)


def test_a_published_change_is_staged_validated_and_swapped_atomically(world) -> None:
    """FALSIFIER: swap before validating, or skip the broker copy, and the asserts fail."""
    applier, vault, validator, owned = world
    publish_litigation(vault, "1a2b3c4d0000")
    assert applier.tick()["litigation"] is Outcome.APPLIED
    live = applier.config_dir / "litigation"
    assert os.path.islink(live) and os.readlink(live) == "litigation.v1a2b3c4d"
    assert (live / "litigation-firm.yaml").read_text() == "budget: 100\n"
    assert (live / "prompts/a.txt").is_file()
    assert validator.calls and validator.calls[0][1:3] == ["-m", "tasks.litigation.firm"]
    # Validated as the staging path, never the live one.
    assert ".litigation.stage-" in validator.calls[0][-1]
    broker = applier.config_dir / "litigation-broker-firm.yaml"
    assert broker.read_text() == "budget: 100\n"
    assert any(
        p == str(live.resolve() / "litigation-firm.yaml") or p.endswith("litigation-firm.yaml")
        for p, _ in owned
    )
    assert {gid for _, gid in owned} == {1001, 1002}
    assert oct(os.stat(live / "litigation-firm.yaml").st_mode & 0o777) == "0o640"
    assert (applier.kind_state_dir / "litigation.inputs").read_text() == "fetched\n"
    assert state(applier)["litigation"] == {
        "etag8": "1a2b3c4d",
        "verdict": "fetched",
        "applied_at": "2026-11-04T12:00:00Z",
    }
    # An unchanged ETag is a HEAD and nothing else.
    validator.calls.clear()
    assert applier.tick()["litigation"] is Outcome.UNCHANGED
    assert validator.calls == []


def test_a_refused_version_keeps_the_live_one_and_is_not_retried(world) -> None:
    """FALSIFIER: swap on exit 1, or forget the refused ETag, and this fails."""
    applier, vault, validator, _ = world
    publish_litigation(vault, "1a2b3c4d0000")
    applier.tick()
    publish_litigation(vault, "badbadba0000", budget="bad")
    assert applier.tick()["litigation"] is Outcome.REJECTED
    live = applier.config_dir / "litigation"
    assert os.readlink(live) == "litigation.v1a2b3c4d"
    assert (live / "litigation-firm.yaml").read_text() == "budget: 100\n"
    assert not (applier.config_dir / "litigation.vbadbadba").exists()
    assert (applier.config_dir / "litigation-broker-firm.yaml").read_text() == "budget: 100\n"
    st = state(applier)["litigation"]
    assert st["verdict"] == "rejected" and st["etag8"] == "1a2b3c4d"
    assert st["rejected_etag8"] == "badbadba"
    # The validator's words stay root-only beside the state, never in the world-readable state file.
    assert "detail" not in st
    detail = applier.state_dir / "litigation.rejected"
    assert detail.read_text().startswith("litigation-firm.yaml: budget")
    assert oct(os.stat(detail).st_mode & 0o777) == "0o640"
    assert (applier.kind_state_dir / "litigation.inputs").read_text() == "rejected\n"
    # The same refused ETag is not re-staged, even by a new process (state survives).
    calls = len(validator.calls)
    fresh = FirmInputsApplier(**{**applier.__dict__, "_logged_head": {}})
    assert fresh.tick()["litigation"] is Outcome.UNCHANGED
    assert len(validator.calls) == calls
    # A corrected publish is adopted.
    publish_litigation(vault, "c0ffee000000", budget="200")
    assert applier.tick()["litigation"] is Outcome.APPLIED
    assert os.readlink(live) == "litigation.vc0ffee00"
    assert state(applier)["litigation"]["verdict"] == "fetched"
    assert not detail.exists()


def test_a_validator_that_cannot_run_never_replaces_a_live_copy(world) -> None:
    """FALSIFIER: treat 'could not run' as ok and the live copy is replaced unchecked."""
    applier, vault, validator, _ = world
    validator.code_override = 127
    publish_litigation(vault, "1a2b3c4d0000")
    # No live copy: adopted unchecked (the runner's gate re-validates every task).
    assert applier.tick()["litigation"] is Outcome.APPLIED
    publish_litigation(vault, "22222222aaaa")
    assert applier.tick()["litigation"] is Outcome.RETRY
    assert os.readlink(applier.config_dir / "litigation") == "litigation.v1a2b3c4d"
    validator.code_override = None
    assert applier.tick()["litigation"] is Outcome.APPLIED


def test_a_publish_landing_mid_copy_is_thrown_away(world) -> None:
    """FALSIFIER: drop the second HEAD and a half-old, half-new copy is adopted."""
    applier, vault, validator, _ = world
    publish_litigation(vault, "1a2b3c4d0000")
    vault.on_get = lambda: publish_litigation(vault, "33333333bbbb", budget="300")
    assert applier.tick()["litigation"] is Outcome.RETRY
    assert not os.path.lexists(applier.config_dir / "litigation")
    assert not [p for p in applier.config_dir.iterdir() if p.name.startswith(".litigation.stage-")]
    assert applier.tick()["litigation"] is Outcome.APPLIED
    assert os.readlink(applier.config_dir / "litigation") == "litigation.v33333333"


def test_prune_keeps_three_versions_and_always_the_live_one(world) -> None:
    """FALSIFIER: prune by name, or past three, and the counts fail."""
    applier, vault, _, _ = world
    for i, etag in enumerate(("aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd", "eeeeeeee")):
        publish_litigation(vault, etag + "00", budget=str(i))
        assert applier.tick()["litigation"] is Outcome.APPLIED
        stamp = 1_700_000_000 + i
        os.utime(applier.config_dir / f"litigation.v{etag}", (stamp, stamp))
    applier.prune(KINDS_BY_NAME["litigation"])
    versions = sorted(
        p.name for p in applier.config_dir.iterdir() if p.name.startswith("litigation.v")
    )
    assert len(versions) == KEEP_VERSIONS
    assert versions == ["litigation.vcccccccc", "litigation.vdddddddd", "litigation.veeeeeeee"]
    assert os.readlink(applier.config_dir / "litigation") == "litigation.veeeeeeee"


def test_a_pre_versioning_directory_is_converted_not_lost(world) -> None:
    """FALSIFIER: os.replace onto a real directory fails; the legacy move makes room."""
    applier, vault, _, _ = world
    legacy = applier.config_dir / "litigation"
    legacy.mkdir()
    (legacy / "litigation-firm.yaml").write_text("budget: 1\n")
    publish_litigation(vault, "1a2b3c4d0000")
    assert applier.tick()["litigation"] is Outcome.APPLIED
    assert os.readlink(legacy) == "litigation.v1a2b3c4d"
    assert (
        applier.config_dir / "litigation.v00000000/litigation-firm.yaml"
    ).read_text() == "budget: 1\n"


def test_the_chronology_file_is_versioned_and_validated_by_its_loader(world) -> None:
    applier, vault, validator, _ = world
    vault.put(f"vaults/{SLUG}/medchron-firm.yaml", b"firm: one\n", "abcdef01")
    assert applier.tick()["medchron"] is Outcome.APPLIED
    live = applier.config_dir / "medchron-firm.yaml"
    assert os.readlink(live) == "medchron-firm.vabcdef01.yaml"
    assert live.read_text() == "firm: one\n"
    argv = validator.calls[-1]
    assert argv[1] == "-c" and "tasks.medchron.config import load" in argv[2]
    assert state(applier)["medchron"]["etag8"] == "abcdef01"


def test_an_unauthored_or_absent_work_kind_is_never_touched(world) -> None:
    """FALSIFIER: poll every kind of work in the table and demand gets a version dir."""
    applier, vault, _, _ = world
    vault.put(f"vaults/{SLUG}/demand/demand-firm.yaml", b"x\n", "12345678")
    outcomes = applier.tick()
    assert "demand" not in outcomes
    assert not os.path.lexists(applier.config_dir / "demand")
    assert outcomes["litigation"] is Outcome.ABSENT


def test_a_boot_adopted_version_is_recorded_without_refetching(world) -> None:
    """The entrypoint fragments adopt at boot; the first tick only records it."""
    applier, vault, validator, _ = world
    version = applier.config_dir / "litigation.v1a2b3c4d"
    version.mkdir()
    (version / "litigation-firm.yaml").write_text("budget: 100\n")
    os.symlink("litigation.v1a2b3c4d", applier.config_dir / "litigation")
    publish_litigation(vault, "1a2b3c4d0000")
    assert applier.tick()["litigation"] is Outcome.UNCHANGED
    assert validator.calls == []
    assert state(applier)["litigation"]["etag8"] == "1a2b3c4d"
    assert current_label(KINDS_BY_NAME["litigation"], applier.config_dir) == "1a2b3c4d"


def test_the_heartbeat_carries_the_state_without_the_detail(world) -> None:
    """FALSIFIER: forward the state file whole and the validator's detail leaves the seat."""
    applier, vault, _, _ = world
    publish_litigation(vault, "1a2b3c4d0000")
    applier.tick()
    publish_litigation(vault, "badbadba0000", budget="bad")
    applier.tick()
    facts = fleet_facts.read_firm_inputs(applier.state_dir / "state.json")
    assert facts == {
        "litigation": {
            "etag8": "1a2b3c4d",
            "verdict": "rejected",
            "applied_at": "2026-11-04T12:00:00Z",
            "rejected_etag8": "badbadba",
        }
    }
    payload = build_payload(**BEAT, firm_inputs=facts)
    assert payload["firm_inputs"] == facts
    assert "firm_inputs" not in build_payload(**BEAT)
    assert fleet_facts.read_firm_inputs(applier.state_dir / "missing.json") is None


def test_main_once_ticks_and_always_exits_zero(world) -> None:
    applier, vault, _, _ = world
    publish_litigation(vault, "1a2b3c4d0000")
    loop = main_mod.FirmInputsPollLoop(applier=applier)
    assert main_mod.main(["--once"], loop_factory=lambda with_audit: loop) == 0
    assert os.readlink(applier.config_dir / "litigation") == "litigation.v1a2b3c4d"

    def refused(with_audit):
        raise SystemExit("required env var unset")

    assert main_mod.main(["--once"], loop_factory=refused) == 0


def test_a_missing_validator_is_noticed_before_any_download(world) -> None:
    """FALSIFIER: stage first and a seat without its bundle re-downloads the kind of work every tick."""
    applier, vault, validator, _ = world
    publish_litigation(vault, "1a2b3c4d0000")
    applier.tick()
    applier.validator_ready = lambda path: False
    gets = []
    vault.on_get = lambda: gets.append(1)
    publish_litigation(vault, "22222222aaaa")
    assert applier.tick()["litigation"] is Outcome.RETRY
    assert gets == [] and len(validator.calls) == 1
    applier.validator_ready = lambda path: True
    assert applier.tick()["litigation"] is Outcome.APPLIED


def test_the_state_is_readable_by_the_heartbeat_user_under_the_root_umask(
    world, monkeypatch
) -> None:
    """2026-11-05, smd-staging: the root poller runs under the entrypoint's umask 027, mkdir(mode=0o755)
    gave /run/smd-firm-inputs 0750, the hermes-run heartbeat could not read state.json, and the fleet
    table showed no firm inputs for a seat that had adopted them. FALSIFIER: drop the explicit chmod
    in _public_dir and, under umask 027, the directory is 0750 again."""
    applier, vault, _, _ = world
    old = os.umask(0o027)
    try:
        publish_litigation(vault, "1a2b3c4d0000")
        applier.tick()
    finally:
        os.umask(old)
    for d in (applier.state_dir, applier.kind_state_dir):
        assert oct(os.stat(d).st_mode & 0o777) == "0o755", d
    assert oct(os.stat(applier.state_dir / "state.json").st_mode & 0o777) == "0o644"
    assert oct(os.stat(applier.kind_state_dir / "litigation.inputs").st_mode & 0o777) == "0o644"
    assert fleet_facts.read_firm_inputs(applier.state_dir / "state.json") == {
        "litigation": {
            "etag8": "1a2b3c4d",
            "verdict": "fetched",
            "applied_at": "2026-11-04T12:00:00Z",
        }
    }
