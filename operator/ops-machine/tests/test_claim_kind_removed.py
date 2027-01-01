"""A claim of a kind the workspace no longer runs is ended, whatever state it was left in, mailed once with the
true reason, and never holds a new request back (2026-12-27). The real tick and the real claim program run
here: the fake ``fly`` runs each claim command in a scratch workspace home."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
OLD = "01KCCCCCCCCCCCCCCCCCCCCCCC"
NEW = "01KDDDDDDDDDDDDDDDDDDDDDDD"
T0, DAY = 1_800_000_000, 86400
ENABLED = ["medical_chronology", "litigation_status"]
#: Every state a claim can be left in without having ended, with its run not alive.
LEFT = {
    "running, lost to a restart": {"state": "running", "boot": "boot-old"},
    "running, past its wall": {"state": "running", "boot": "boot-new"},
    "waiting on a usage limit": {
        "state": "waiting", "reason": "waiting_usage:draft", "wait_code": "waiting_usage:draft",
        "waiting_since": T0, "mailed": "waiting_usage:draft",
    },
    "waiting on SMD, mailed": {
        "state": "waiting", "reason": "needs_smd:example_needed", "wait_code": "needs_smd:example_needed",
        "waiting_since": T0, "mailed": "needs_smd:example_needed", "mailed_at": T0,
    },
    "asked of the firm": {"state": "asked", "reason": "asked_firm:example_needed"},
    "between runs": {"state": "continue", "reason": "continue:draft_2"},
    "about to retry": {"state": "retry", "reason": "crash_rc137"},
}  # fmt: skip


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class World:
    """smd-ops with one running workspace whose claim program is the real one."""

    def __init__(self, tmp: Path, enabled: list[str]) -> None:
        self.tmp, self.home, self.space = tmp, tmp / "home", tmp / "space"
        self.claims = self.space / "finisher" / "claims"
        self.claims.mkdir(parents=True)
        for name in ("ops-coordinator-tick", "ops-lock-run", "ops-bounded"):
            (tmp / "bin").mkdir(exist_ok=True)
            shutil.copy(BIN / name, tmp / "bin" / name)
        _exe(tmp / "bin" / "ops-triage", f'#!/bin/sh\necho "$2" >> {tmp}/subjects\ncat "$3" >> {tmp}/mails\n')
        _exe(
            tmp / "path" / "fly",
            "#!/bin/bash\n"
            'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
            'cmd="${@: -1}"\n'
            'case "$cmd" in *finisher-awake*) echo finisher-awake ;; /opt/ops/bin/ops-coordinator-take*)\n'
            f"  HOME={self.space} exec bash {BIN}/ops-coordinator-take ${{cmd#/opt/ops/bin/ops-coordinator-take}} ;; esac\n",
        )
        spaces = {"acme": {"app": "ops-acme", "seat_app": "hermes-acme",
                           "workrunner": {"enabled_kinds": enabled}, "handover": {"reasons": ["request"]}}}  # fmt: skip
        (tmp / "ws.json").write_text(json.dumps({"workspaces": spaces}))
        self.offer()

    def offer(self, *lines: str) -> None:
        """What the candidates read prints: tab-separated lines."""
        (self.tmp / "cands").write_text("".join(f"{line}\n" for line in lines))
        _exe(self.home / "bin" / "ss-env", f"#!/bin/sh\ncat {self.tmp}/cands\n")

    def leave(self, kind: str, **fields: object) -> None:
        rec = {"job": OLD, "kind": kind, "mode": "workrunner", "attempt": 1, "started_at": T0, "ended_at": T0}
        (self.claims / f"{OLD}.json").write_text(json.dumps({**rec, "boot": "boot-old", **fields}))

    def record(self, task: str) -> dict[str, object]:
        path = self.claims / f"{task}.json"
        return json.loads(path.read_text()) if path.is_file() else {}

    def tick(self, now: int) -> None:
        env = {
            "PATH": f"{self.tmp / 'path'}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "OPS_WORKSPACES_JSON": str(self.tmp / "ws.json"),
            "OPS_REPO": str(self.tmp / "repo"),
            "OPS_FINISHER_SLEEP": "0",
            "OPS_FINISHER_NOW": str(now),
            "OPS_FINISHER_FREE_MB": "99999",
            "OPS_FINISHER_BOOT_ID": "boot-new",
            "OPS_FINISHER_LAUNCH": "true",
        }
        subprocess.run([str(self.tmp / "bin" / "ops-coordinator-tick")], env=env, check=True, timeout=60)  # noqa: S603 - the script under test

    def text(self, name: str) -> str:
        path = self.tmp / name
        return path.read_text() if path.is_file() else ""


def _asked(task: str) -> str:
    return f"CAND\tacme\tops-acme\t{task}\tas_asked\thandover\tm0123456789abcdef"


# "a_kind_not_written_yet" is in no group and no list: the rule reads the workspace's kinds, never a name.
@pytest.mark.parametrize("kind", ["memo", "demand_letter", "a_kind_not_written_yet"])
@pytest.mark.parametrize("left", LEFT, ids=list(LEFT))
def test_a_claim_of_a_removed_kind_is_ended_mailed_once_and_a_new_request_starts(
    tmp_path: Path, left: str, kind: str
) -> None:
    """FALSIFIER: drop the tick's `kinds` call and a memo left running or waiting on a usage limit answers the
    new request WAIT, and one waiting on SMD is mailed again every three days as if it would go on."""
    w = World(tmp_path, ENABLED)
    w.leave(kind, **LEFT[left])
    w.offer(_asked(NEW))
    now = T0 + 30 * DAY
    w.tick(now)
    assert w.record(NEW)["state"] == "running"  # the firm's request started in the same tick
    old = w.record(OLD)
    assert (old["state"], old["reason"], old["reported"]) == ("held", "workrunner_kind_removed", True)
    assert w.text("subjects").splitlines() == [f"[SMD Ops] Coordinator held: acme drafting task {OLD[-8:]}"]
    assert f"This kind of task ({kind}) is no longer run here" in w.text("mails")
    assert "needs a hand finish" in w.text("mails")
    (w.claims / f"{NEW}.json").unlink()  # its own ending is not what is counted here
    w.offer()
    for later in (120, 4 * DAY, 8 * DAY):
        w.tick(now + later)
    assert len(w.text("subjects").splitlines()) == 1


@pytest.mark.parametrize("cands", [[], ["UNREAD\tacme\tRuntimeError"]], ids=["nothing waiting", "seat unread"])
def test_it_is_ended_with_no_request_waiting_and_with_the_seat_unread(tmp_path: Path, cands: list[str]) -> None:
    w = World(tmp_path, ENABLED)
    w.leave("discovery_response", **LEFT["waiting on SMD, mailed"])
    w.offer(*cands)
    w.tick(T0 + DAY)
    assert w.record(OLD)["state"] == "held" and len(w.text("subjects").splitlines()) == 1


def test_a_filing_begun_is_mailed_as_one_to_check_first(tmp_path: Path) -> None:
    w = World(tmp_path, ENABLED)
    w.leave("memo", **LEFT["running, lost to a restart"])
    (w.space / "workrunner" / OLD).mkdir(parents=True)
    (w.space / "workrunner" / OLD / "filed.json").write_text("{}")
    w.tick(T0 + 60)
    assert w.record(OLD)["reason"] == "workrunner_kind_removed_filed"
    assert "Do not finish by hand until you have checked the matter" in w.text("mails")


def test_a_run_that_may_be_alive_is_left_to_end(tmp_path: Path) -> None:
    w = World(tmp_path, ENABLED)
    w.leave("memo", state="running", boot="boot-new")
    w.tick(T0 + 60)
    assert w.record(OLD)["state"] == "running" and w.text("subjects") == ""


@pytest.mark.parametrize("left", LEFT, ids=list(LEFT))
def test_a_kind_still_run_and_a_hand_over_are_as_they_were(tmp_path: Path, left: str) -> None:
    """FALSIFIER: end claims by state alone and a chronology that should go on is held."""
    for kind in (ENABLED[0], "as_asked"):
        w = World(tmp_path / kind, ENABLED)
        w.leave(kind, **LEFT[left])
        w.offer(f"CAND\tacme\tops-acme\t{OLD}\t{kind}\tworkrunner_queued")
        w.tick(T0 + 60)
        rec = w.record(OLD)
        assert not str(rec.get("reason")).startswith("workrunner_kind_removed")
        assert rec["state"] != "held" and w.text("subjects") == ""


def test_the_registry_that_cannot_be_read_ends_nothing(tmp_path: Path) -> None:
    w = World(tmp_path, ENABLED)
    w.leave("memo", **LEFT["asked of the firm"])
    (w.tmp / "ws.json").write_text("not json")
    w.offer(_asked(NEW))
    w.tick(T0 + 60)
    assert w.record(OLD)["state"] == "asked"
