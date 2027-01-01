"""The in-image self-test (selftest.sh) runs the seat check list and writes results.

``selftest.sh`` is EXECUTED here, against a fake seat root (SMD_SELFTEST_ROOT)
with planted violations, running the REAL shared list in
``operator/templates/seat-checks.sh``. Two shims stand in for what a macOS
laptop or an unprivileged CI runner lacks: ``setpriv`` (drops its flags and
runs the command as the current user) and ``stat`` (GNU ``-c`` formats,
answered from Python). Most of the 70-odd checks fail in a fake root (nothing
is owned by root here); each test asserts on the checks it plants, plus a
control that the same check passes when the violation is absent.

The runner mechanics that do not depend on the list (failed_streak, the
trigger, the crash counter) run against a one-check list in a tmp dir, so a
clean run is possible.

Falsifiers carried, one per behaviour the plan requires:
  empty retired list fails              retired-skills-absent
  unauthored kind of work passes with a note    demand-firm-inputs-absent
  cleanly empty vault is not authored   demand-firm-inputs-absent (state absent)
  unreachable vault still fails         demand-firm-inputs-present (state unreachable)
  busy kind of work warns hourly, fails at boot tasks-daemon-idle
  a file at the old tasks tree name      tasks-volume-old-tree-holds-no-files
  a run dir bound to another directory  tasks-volume-run-dirs-bound
  move counts that differ, or no record tasks-volume-move-counts-equal
  the tree a symlink                    tasks-volume-tree-present
  vendor probe failure warns hourly     agentmail-webhook-secret-matches-vendor
  schema, atomic 0644 write             results.json
  crash counter                         selftest-crashlooping
  a trigger root did not place is ignored
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = REPO_ROOT / "operator" / "templates"
PM_STATE = REPO_ROOT / "operator" / "hermes-smd-overlay" / "bootstrap" / "pm_state.py"
OVERLAY = REPO_ROOT / "operator" / "hermes-smd-overlay"
SELFTEST = TEMPLATES / "selftest.sh"
HERMES = "3" * 40

STAT_SHIM = f"""#!{sys.executable}
import grp, os, pwd, stat, sys
args = sys.argv[1:]
if len(args) != 3 or args[0] != "-c":
    os.execv("/usr/bin/stat", ["stat", *args])
fmt, path = args[1], args[2]
try:
    st = os.stat(path)
except OSError as exc:
    sys.stderr.write(f"stat: {{exc}}\\n")
    sys.exit(1)
def user(u):
    try:
        return pwd.getpwuid(u).pw_name
    except KeyError:
        return str(u)
def group(g):
    try:
        return grp.getgrgid(g).gr_name
    except KeyError:
        return str(g)
out = (fmt.replace("%U", user(st.st_uid)).replace("%G", group(st.st_gid))
       .replace("%a", format(stat.S_IMODE(st.st_mode), "o")).replace("%Y", str(int(st.st_mtime)))
       .replace("%d", str(st.st_dev)).replace("%i", str(st.st_ino)))
print(out)
"""

# ``mountpoint -q <dir>`` for the tasks-volume checks: in this fixture a bind mount
# is planted as a symlink to its source, which the stat shim follows, so a bound
# run dir has the tree's own device and inode exactly as a real bind does.
MOUNTPOINT_SHIM = """#!/bin/sh
[ "$1" = -q ] && shift
[ -L "$1" ]
"""

SETPRIV_SHIM = """#!/bin/sh
while [ $# -gt 0 ]; do case "$1" in --*) shift ;; *) break ;; esac; done
exec "$@"
"""


# What Hermes v0.22.5 records in the launching profile's gateway_state.json when
# gateway.standalone: true keeps it single-profile (STANDALONE_PROFILE_REASON,
# hermes_cli/gateway_multiplex_mode.py).
STANDALONE_REASON = "this profile is standalone (gateway.standalone: true); it serves only itself"
STANDALONE_STATE = {"gateway_state": "running", "multiplex_standalone_reason": STANDALONE_REASON}
# What bootstrap/plugin_selection.py writes into the root and every profile config (#3564).
SELECTED_CONFIG = (
    "plugins:\n  enabled: [hermes-smd-overlay]\n  entries:\n    hermes-smd-overlay: {allow_tool_override: false}\n"
    "security:\n  allow_lazy_installs: false\n"
)


def _write(path: Path, text: str, mode: int = 0o644) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


ALL_WORK_KIND_SKILLS = [
    "medical-chronology-maintainer",
    "demand-letter-drafter",
    "document-drafter",
    "litigation-status",
    "negotiation-watch",
]


def _customer_yaml(skills: list[str]) -> str:
    rows = "".join(f"      - name: {s}\n" for s in skills)
    return f"machine:\n  memory_mb: 2048\npersonas:\n  - slug: operator\n    skills:\n{rows}"


@pytest.fixture
def seat(tmp_path: Path) -> dict[str, Path]:
    root = tmp_path / "root"
    shims = tmp_path / "shims"
    _write(shims / "stat", STAT_SHIM, 0o755)
    _write(shims / "setpriv", SETPRIV_SHIM, 0o755)
    venv_bin = root / "opt/hermes/.venv/bin"
    venv_bin.mkdir(parents=True)
    # A wrapper, not a symlink: a venv python reached through a symlink in
    # another directory loses its venv (pyvenv.cfg is found beside argv[0]).
    # ``-I -m shared.capabilities`` is the ADR 0100 kind predicate, importable from
    # the image's Hermes venv; here it is the repo's own module, reached on PYTHONPATH.
    _write(
        venv_bin / "python3",
        "#!/bin/sh\n"
        f'if [ "$1" = -I ] && [ "$2" = -m ] && [ "$3" = shared.capabilities ]; then shift; '
        f'exec env PYTHONPATH="{OVERLAY}" "{sys.executable}" "$@"; fi\n'
        # seat-layout-probe.py imports the overlay's generated shared.seat_layout the same way.
        f'if [ "$1" = -I ] && [ "$2" = -c ]; then shift; '
        f'exec env PYTHONPATH="{OVERLAY}" "{sys.executable}" "$@"; fi\n'
        f'exec "{sys.executable}" "$@"\n',
        0o755,
    )
    _write(root / "opt/hermes/HERMES_SHA", HERMES + "\n")
    _write(root / "var/lib/smd-config/customer.yaml", _customer_yaml(["inbox-triage"]))
    _write(root / "app/retired-skills.txt", "# retired\nold-tracker\n")
    (root / "opt/data/skills").mkdir(parents=True)
    _write(root / "opt/data/profiles/operator/state/gateway.heartbeat", "beat\n")
    _write(root / "opt/data/profiles/operator/gateway_state.json", json.dumps(STANDALONE_STATE))
    _write(root / "opt/data/config.yaml", SELECTED_CONFIG)
    _write(root / "opt/data/profiles/operator/config.yaml", SELECTED_CONFIG)
    # What a clean v0.22 boot leaves: boot-maintenance records, no venv selection.
    _write(root / "opt/data/installs/0123456789abcdef/bootstrap/operator.json", "{}")
    # The real predicate: seat-checks runs the image's bootstrap/pm_state.py as a script.
    _write(root / "app/overlay-pack/bootstrap/pm_state.py", PM_STATE.read_text())
    _write(root / "run/smd-gateway-liveness/state", "armed")
    _write(root / "app/agentmail-webhook-secret-probe.py", "raise SystemExit(0)\n")
    # The real probe; with no /app/seat-layout.generated.json it passes and says
    # so (an image from before the layout). The layout tests below plant the JSON.
    _write(root / "app/seat-layout-probe.py", (TEMPLATES / "seat-layout-probe.py").read_text())
    return {"root": root, "shims": shims}


def _env(seat: dict[str, Path], **over: str) -> dict[str, str]:
    env = {
        "PATH": f"{seat['shims']}:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(seat["root"]),
        "SMD_SELFTEST_ROOT": str(seat["root"]),
        "SMD_SELFTEST_CHECKS_DIR": str(TEMPLATES),
        "SMD_SELFTEST_PYTHON": sys.executable,
        "SMD_SELFTEST_CHECK_TIMEOUT_S": "60",
        "SMD_SELFTEST_POLL_S": "1",
        "SMD_HERMES_UPSTREAM_SHA": HERMES,
        "SMD_OVERLAY_REF": "1" * 40,
        "FLY_IMAGE_REF": "registry.fly.io/hermes-fleet:rel-11111111-202610230000",
        "FLY_APP_NAME": "hermes-fixture",
    }
    env.update(over)
    return env


def _once(seat: dict[str, Path], kind: str, **over: str) -> dict:
    done = subprocess.run(  # noqa: S603 - the repo's own self-test, run against a tmp tree
        ["bash", str(SELFTEST), "--once", kind], env=_env(seat, **over), capture_output=True, text=True, timeout=600
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads((seat["root"] / "run/smd-selftest/results.json").read_text())


def _check(doc: dict, cid: str) -> dict:
    found = [c for c in doc["checks"] if c["id"] == cid]
    assert len(found) == 1, f"{cid} ran {len(found)} times"
    return found[0]


def test_schema_and_atomic_0644_write(seat: dict[str, Path]) -> None:
    # Every kind of work authored, so the full check list runs (ADR 0100 gates the kind checks).
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(ALL_WORK_KIND_SKILLS))
    doc = _once(seat, "boot")
    assert doc["schema_version"] == 1 and doc["run_kind"] == "boot"
    assert doc["version"] == "1" * 40 and doc["image_ref"].startswith("registry.fly.io/hermes-fleet:")
    assert doc["hermes_sha"] == HERMES and doc["expected_hermes_sha"] == HERMES
    assert doc["total"] == len(doc["checks"]) >= 60
    assert doc["failed"] == sum(1 for c in doc["checks"] if not c["ok"] and not c["warn"])
    assert doc["warned"] == sum(1 for c in doc["checks"] if c["warn"])
    assert all(set(c) == {"id", "ok", "warn", "detail"} and len(c["detail"]) <= 300 for c in doc["checks"])
    assert _check(doc, "hermes-sha-matches-pin")["ok"] is True
    results = seat["root"] / "run/smd-selftest/results.json"
    assert stat.S_IMODE(results.stat().st_mode) == 0o644
    # Written beside and renamed over: no temp file is left behind.
    assert sorted(p.name for p in results.parent.iterdir() if p.name.startswith(".")) == []


def test_empty_retired_list_fails_and_a_retired_skill_on_the_volume_fails(seat: dict[str, Path]) -> None:
    assert _check(_once(seat, "hourly"), "retired-skills-absent")["ok"] is True
    (seat["root"] / "opt/data/skills/old-tracker").mkdir()
    planted = _check(_once(seat, "hourly"), "retired-skills-absent")
    assert planted["ok"] is False and "old-tracker" in planted["detail"]
    (seat["root"] / "opt/data/skills/old-tracker").rmdir()
    _write(seat["root"] / "app/retired-skills.txt", "# nothing but comments\n\n")
    empty = _check(_once(seat, "hourly"), "retired-skills-absent")
    assert empty["ok"] is False and "no retired skill name" in empty["detail"]


def test_unauthored_work_kind_passes_with_a_note_and_an_authored_one_is_checked(seat: dict[str, Path]) -> None:
    note = _check(_once(seat, "hourly"), "demand-firm-inputs-absent")
    assert note["ok"] is True and "not authored" in note["detail"]
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    doc = _once(seat, "hourly")
    assert not [c for c in doc["checks"] if c["id"] == "demand-firm-inputs-absent"]
    assert _check(doc, "demand-firm-inputs-present")["ok"] is False


WORK_KIND_RUNTIME_CHECKS = {
    "tasks-daemon-ticking",
    "demand-kind-ticking",
    "drafting-kind-ticking",
    "litigation-kind-ticking",
    "negotiation-kind-ticking",
}


def _ran(doc: dict) -> set[str]:
    return {c["id"] for c in doc["checks"]}


# ADR 0100 (2026-10-31): a seat that authors no kind of work boots no runner, so the
# runner's checks do not run there; before, captain-mark ran seven of them on
# work it never does, and the fix for the 1 GB stall needed them gone.
def test_a_seat_that_authors_no_work_kind_runs_no_work_kind_runtime_check(seat: dict[str, Path]) -> None:
    assert not WORK_KIND_RUNTIME_CHECKS & _ran(_once(seat, "hourly"))


def test_a_seat_runs_the_runtime_checks_of_exactly_the_work_kinds_it_authors(seat: dict[str, Path]) -> None:
    _write(
        seat["root"] / "var/lib/smd-config/customer.yaml",
        _customer_yaml(["demand-letter-drafter", "negotiation-watch"]),
    )
    ran = WORK_KIND_RUNTIME_CHECKS & _ran(_once(seat, "hourly"))
    assert ran == {"tasks-daemon-ticking", "demand-kind-ticking", "negotiation-kind-ticking"}


# The note kind is removed (2026-12-12): a note its daemon never sent would sit in note-jobs/ with a
# pending wake nothing reads any more. The self-test fails while one is left, so it is sent by hand.
def test_a_note_the_removed_work_kind_never_sent_fails_until_it_is_gone(seat: dict[str, Path]) -> None:
    assert _check(_once(seat, "hourly"), "no-unsent-note-left")["ok"] is True  # no note-jobs/ at all
    sent = {"state": "delivered", "wake": {"pending": False, "attempts": 1, "task": "x"}}
    _write(seat["root"] / "run/smd-tasks/note-jobs/01KTJ0BX0000000000000000N1/daemon.json", json.dumps(sent, indent=1))
    assert _check(_once(seat, "hourly"), "no-unsent-note-left")["ok"] is True  # a sent note passes
    unsent = {"state": "delivered", "wake": {"pending": True, "attempts": 0, "task": "x"}}
    _write(
        seat["root"] / "run/smd-tasks/note-jobs/01KTJ0BX0000000000000000N2/daemon.json", json.dumps(unsent, indent=1)
    )
    assert _check(_once(seat, "hourly"), "no-unsent-note-left")["ok"] is False


# ADR 0100 W5 (2026-11-03): the image carries no runner, so a seat with no kind of work has
# no tasks python. The memory-cap sum ran with it on every seat and failed the
# scott seat's boot smoke on rel-ab97b966; with no kind of work there is no cap to sum.
def test_a_seat_with_no_work_kind_and_no_runner_passes_the_memory_cap_check_with_a_note(seat: dict[str, Path]) -> None:
    assert not (seat["root"] / "opt/tasks").exists()
    found = _check(_once(seat, "hourly"), "kind-memory-caps-leave-gateway-reserve")
    assert found["ok"] is True, found


def test_a_seat_with_a_work_kind_and_no_runner_fails_the_memory_cap_check(seat: dict[str, Path]) -> None:
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    found = _check(_once(seat, "hourly"), "kind-memory-caps-leave-gateway-reserve")
    assert found["ok"] is False, found


def test_an_unreadable_config_runs_every_work_kind_runtime_check(seat: dict[str, Path]) -> None:
    """Cannot evaluate must never pass-skip a client's kind: every check runs and says why."""
    (seat["root"] / "var/lib/smd-config/customer.yaml").write_text(": not yaml : [")
    assert WORK_KIND_RUNTIME_CHECKS <= _ran(_once(seat, "hourly"))


def _work_kind_state(seat: dict[str, Path], work_kind: str, word: str) -> None:
    """What entrypoint-fetch-inputs.sh records for a kind of work at boot."""
    _write(seat["root"] / f"run/smd-kinds/{work_kind}.inputs", f"{word}\n")


# pilot-smokeball (2026-10-23): demand-letter-drafter enabled, the vault's
# demand/ prefix empty by design since 2026-07-28. The boot's fetch records a
# clean `absent`; the kind of work is not authored for the seat and passes with a note.
def test_enabled_work_kind_whose_vault_is_cleanly_empty_passes_with_a_note(seat: dict[str, Path]) -> None:
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    _work_kind_state(seat, "demand", "absent")
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID=str(os.getuid()))
    note = _check(doc, "demand-firm-inputs-absent")
    assert note["ok"] is True and note["warn"] is False and "not authored" in note["detail"]
    assert not [c for c in doc["checks"] if c["id"] == "demand-firm-inputs-present"]


# 2026-10-31: smd-staging enabled the chronology skill with no firm config in its
# vault and failed five chronology input checks, halting ring 0. A cleanly empty
# vault is not authored, as for demand. FALSIFIER: drop medchron from selftest.sh
# kind_authored's narrowing list and the first test fails.
def test_chronology_enabled_with_a_cleanly_empty_vault_passes_with_a_note(seat: dict[str, Path]) -> None:
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["medical-chronology-maintainer"]))
    _work_kind_state(seat, "medchron", "absent")
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID=str(os.getuid()))
    note = _check(doc, "medchron-firm-config-absent")
    assert note["ok"] is True and "not authored" in note["detail"]
    assert not [c for c in doc["checks"] if c["id"] == "medchron-firm-config-present"]


def test_chronology_enabled_with_an_unreachable_vault_still_fails_the_presence_check(seat: dict[str, Path]) -> None:
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["medical-chronology-maintainer"]))
    _work_kind_state(seat, "medchron", "unreachable")
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID=str(os.getuid()))
    assert _check(doc, "medchron-firm-config-present")["ok"] is False


# The 2026-10-14 A&P v141 falsifier: the inputs are in the vault and the
# boot's fetch failed. `unreachable` keeps the kind of work authored, so the check fails.
def test_enabled_work_kind_whose_fetch_was_unreachable_still_fails(seat: dict[str, Path]) -> None:
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    _work_kind_state(seat, "demand", "unreachable")
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID=str(os.getuid()))
    assert not [c for c in doc["checks"] if c["id"] == "demand-firm-inputs-absent"]
    present = _check(doc, "demand-firm-inputs-present")
    assert present["ok"] is False and present["warn"] is False


def test_enabled_work_kind_with_no_state_file_still_fails(seat: dict[str, Path]) -> None:
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID=str(os.getuid()))
    assert not [c for c in doc["checks"] if c["id"] == "demand-firm-inputs-absent"]
    assert _check(doc, "demand-firm-inputs-present")["ok"] is False


def test_an_absent_verdict_root_did_not_write_is_not_trusted(seat: dict[str, Path]) -> None:
    # ROOT_UID 0 while the test user wrote the file: a non-root writer cannot
    # turn a kind's presence check off.
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    _work_kind_state(seat, "demand", "absent")
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID="0")
    assert not [c for c in doc["checks"] if c["id"] == "demand-firm-inputs-absent"]
    assert _check(doc, "demand-firm-inputs-present")["ok"] is False


def test_enabled_work_kind_with_inputs_fetched_runs_the_presence_check(seat: dict[str, Path]) -> None:
    # The stat shim answers the real owner; the fixture's files belong to the
    # test user, so a shim that names that owner root:tasks stands in for a
    # seat where the entrypoint chowned the inputs.
    shim = seat["shims"] / "stat"
    shim.write_text(
        shim.read_text().replace(
            "print(out)", "print(out.replace(user(os.getuid()), 'root', 1).replace(group(os.getgid()), 'tasks', 1))"
        )
    )
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    _work_kind_state(seat, "demand", "fetched")
    _write(seat["root"] / "var/lib/smd-config/demand/demand-firm.yaml", "firm: x\n", 0o640)
    doc = _once(seat, "boot", SMD_SELFTEST_ROOT_UID=str(os.getuid()))
    assert _check(doc, "demand-firm-inputs-present")["ok"] is True
    assert not [c for c in doc["checks"] if c["id"] == "demand-firm-inputs-absent"]


def test_unreadable_customer_yaml_reads_as_authored_never_as_absent(seat: dict[str, Path]) -> None:
    (seat["root"] / "var/lib/smd-config/customer.yaml").write_text(": not yaml : [")
    doc = _once(seat, "hourly")
    assert _check(doc, "medchron-firm-config-present")["ok"] is False
    assert not [c for c in doc["checks"] if c["id"].endswith("-absent") and "not authored" in c["detail"]]


def _release_marker(seat: dict[str, Path], by: str = "fleet:ops@laptop", ttl: float = 1800.0) -> None:
    body = {"until": time.time() + ttl, "by": by, "reason": "fleet release", "set_at": time.time()}
    _write(seat["root"] / "run/smd-tasks/quiesce", json.dumps(body))


def test_a_task_claimed_under_a_release_marker_fails_at_boot_and_warns_hourly(seat: dict[str, Path]) -> None:
    # The falsifier the check exists for: the release holds its marker from
    # before its restart to its end, so a child at boot under it is a kind of work that
    # claimed when it must not have.
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["medical-chronology-maintainer"]))
    assert _check(_once(seat, "boot"), "tasks-daemon-idle")["ok"] is True
    _write(seat["root"] / "run/smd-tasks/child.pid", f"{os.getpid()}\n")  # a live pid
    _release_marker(seat)
    boot = _check(_once(seat, "boot"), "tasks-daemon-idle")
    assert boot["ok"] is False and boot["warn"] is False
    assert "live fleet release marker" in boot["detail"]
    hourly = _check(_once(seat, "hourly"), "tasks-daemon-idle")
    assert hourly["ok"] is False and hourly["warn"] is True


def test_a_task_resumed_at_boot_with_no_release_marker_passes_with_a_note(seat: dict[str, Path]) -> None:
    # 2026-11-19 and 11-22: a correctly resumed task failed this check at boot,
    # read as a broken image, and the rollback killed it. FALSIFIER: go back to
    # "! test -f child.pid" and both boots below fail.
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["medical-chronology-maintainer"]))
    _write(seat["root"] / "run/smd-tasks/child.pid", f"{os.getpid()}\n")  # a live pid
    for marker in (None, "expired", "machine-stop"):
        if marker == "expired":
            _release_marker(seat, ttl=-60.0)
        elif marker == "machine-stop":
            _release_marker(seat, by="machine-stop")
        boot = _check(_once(seat, "boot"), "tasks-daemon-idle")
        assert boot["ok"] is True and boot["warn"] is False, (marker, boot)
        assert "a task resumed after a restart" in boot["detail"], (marker, boot)


def _dead_pid() -> int:
    proc = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    return int(proc.stdout)  # reaped: nothing runs at this pid now


def test_a_stale_pidfile_warns_at_boot_and_hourly_under_a_marker_or_not(seat: dict[str, Path]) -> None:
    # Bug review 2026-11-22: a SIGKILLed daemon leaves its child.pid. Under a
    # release marker it read as "claimed during the release" (a good release
    # rolled back); with none it passed silently (a dead task child unseen).
    # FALSIFIER (fails on ff4e5898c): the check tested only that the file exists.
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["medical-chronology-maintainer"]))
    _write(seat["root"] / "run/smd-tasks/child.pid", f"{_dead_pid()}\n")
    for marked in (False, True):
        if marked:
            _release_marker(seat)
        for kind in ("boot", "hourly"):
            got = _check(_once(seat, kind), "tasks-daemon-idle")
            assert got["ok"] is False and got["warn"] is True, (marked, kind, got)
            assert "stale pidfile" in got["detail"], (marked, kind, got)


def test_a_pidfile_older_than_this_boot_is_stale(seat: dict[str, Path]) -> None:
    # A live pid in a file written before the boot is a reused pid, not our task child.
    _write(seat["root"] / "var/lib/smd-config/customer.yaml", _customer_yaml(["medical-chronology-maintainer"]))
    pidfile = _write(seat["root"] / "run/smd-tasks/child.pid", f"{os.getpid()}\n")
    os.utime(pidfile, (1_000_000_000, 1_000_000_000))
    _write(seat["root"] / "proc/stat", f"cpu 1 2 3\nbtime {int(time.time()) - 60}\n")
    got = _check(_once(seat, "boot"), "tasks-daemon-idle")
    assert got["ok"] is False and got["warn"] is True and "stale pidfile" in got["detail"], got
    os.utime(pidfile, None)  # written now, after the boot: believed
    assert _check(_once(seat, "boot"), "tasks-daemon-idle")["ok"] is True


TASKS_VOLUME_CHECKS = (
    "tasks-volume-old-tree-holds-no-files",
    "tasks-volume-tree-present",
    "tasks-volume-run-dirs-bound",
    "tasks-volume-move-counts-equal",
)


def _volume_state(tree: Path, before: int, after: int) -> None:
    """What entrypoint-work-kinds.sh records once, at the boot that moved the tree."""
    _write(
        tree / "volume-epoch.state",
        f"epoch=2\noutcome=moved\nfiles_before={before}\nfiles_after={after}\nrecorded_at=2026-11-06T00:00:00Z\n",
    )


def _moved_seat(seat: dict[str, Path]) -> Path:
    """A seat after the ADR 0103 R2 boot: the tree at /opt/data/tasks, the run dir bound to it."""
    root = seat["root"]
    _write(seat["shims"] / "mountpoint", MOUNTPOINT_SHIM, 0o755)
    _write(root / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    tree = root / "opt/data/tasks"
    _volume_state(tree, 3, 3)
    (root / "run").mkdir(parents=True, exist_ok=True)
    (root / "run/smd-tasks").symlink_to(tree)
    return tree


# ADR 0103 R2 (2026-11-06): the four checks that hold the volume move, each made to fail.
def test_a_moved_tasks_tree_passes_the_volume_checks_and_each_one_can_fail(seat: dict[str, Path]) -> None:
    root, tree = seat["root"], _moved_seat(seat)
    # An old tree of directories only is not a second tree (the boot removes it).
    (root / "opt/data/medchron/queue").mkdir(parents=True)
    clean = _once(seat, "boot")
    assert {c: _check(clean, c)["ok"] for c in TASKS_VOLUME_CHECKS} == dict.fromkeys(TASKS_VOLUME_CHECKS, True)

    _write(root / "opt/data/medchron/queue/late.json", "{}")
    _volume_state(tree, 3, 2)
    (root / "run/smd-tasks").unlink()
    (root / "opt/data/elsewhere").mkdir()
    (root / "run/smd-tasks").symlink_to(root / "opt/data/elsewhere")
    planted = _once(seat, "hourly")
    assert _check(planted, "tasks-volume-old-tree-holds-no-files")["ok"] is False
    assert _check(planted, "tasks-volume-run-dirs-bound")["ok"] is False
    counts = _check(planted, "tasks-volume-move-counts-equal")
    assert counts["ok"] is False and counts["warn"] is False
    assert "files_before=3 files_after=2" in counts["detail"]
    assert _check(planted, "tasks-volume-tree-present")["ok"] is True


def test_a_work_kind_seat_with_no_move_record_or_a_linked_tree_fails_the_volume_checks(seat: dict[str, Path]) -> None:
    root, tree = seat["root"], _moved_seat(seat)
    (tree / "volume-epoch.state").unlink()
    tree.rename(root / "opt/data/real")
    tree.symlink_to(root / "opt/data/real")
    doc = _once(seat, "boot")
    assert _check(doc, "tasks-volume-move-counts-equal")["ok"] is False
    assert _check(doc, "tasks-volume-tree-present")["ok"] is False


def test_a_seat_with_no_work_kind_runs_only_the_volume_checks_that_need_no_tree(seat: dict[str, Path]) -> None:
    doc = _once(seat, "hourly")
    ran = _ran(doc) & set(TASKS_VOLUME_CHECKS)
    assert ran == {"tasks-volume-old-tree-holds-no-files", "tasks-volume-move-counts-equal"}
    assert all(_check(doc, c)["ok"] for c in ran)
    # A tree an earlier boot moved keeps its record, and the record is still judged.
    _volume_state(seat["root"] / "opt/data/tasks", 5, 4)
    assert _check(_once(seat, "hourly"), "tasks-volume-move-counts-equal")["ok"] is False


def test_vendor_probe_failure_fails_at_boot_and_warns_hourly(seat: dict[str, Path]) -> None:
    cid = "agentmail-webhook-secret-matches-vendor"
    assert _check(_once(seat, "hourly"), cid)["ok"] is True
    _write(seat["root"] / "app/agentmail-webhook-secret-probe.py", "raise SystemExit('vendor said 503')\n")
    hourly = _check(_once(seat, "hourly"), cid)
    assert hourly["warn"] is True and "503" in hourly["detail"]
    boot = _check(_once(seat, "boot"), cid)
    assert boot["ok"] is False and boot["warn"] is False


VENDOR_PROBES = {
    "agentmail-webhook-secret-matches-vendor": "agentmail-webhook-secret-probe.py",
    "msgraph-read-app-cannot-send-on-send-as-seat": "msgraph-read-app-cannot-send-probe.py",
    "msgraph-read-app-cannot-read-staff-mailbox": "msgraph-read-app-cannot-read-staff-probe.py",
}
STRICT_HOURLY = {"msgraph-read-app-cannot-read-staff-mailbox"}


def _plant_vendor_exits(seat: dict[str, Path], code: int) -> None:
    for probe in VENDOR_PROBES.values():
        _write(
            seat["root"] / "app" / probe,
            f"print('INCONCLUSIVE: HTTP 503' if {code} == 3 else 'FAIL')\nraise SystemExit({code})\n",
        )


def test_the_vendor_group_on_the_real_list_hourly(seat: dict[str, Path]) -> None:
    # 2026-11-12. Only the staff-mailbox check is strict hourly: its probe keeps
    # Microsoft's weather on exit 3, so its exit 1 is Microsoft's YES (a breach
    # between releases) and must page. The other two vendor checks keep their
    # soft hourly judging. FALSIFIER: bind the staff check with check_vendor and
    # its hourly exit 1 is a warning again.
    _plant_vendor_exits(seat, 1)
    doc = _once(seat, "hourly")
    for cid in VENDOR_PROBES:
        got = _check(doc, cid)
        assert got["ok"] is False and got["warn"] is (cid not in STRICT_HOURLY), cid
        assert "inconclusive_streak" not in got
    # Exit 3 (the vendor did not answer) is a warning for every vendor check,
    # hourly and at boot, carrying its streak.
    _plant_vendor_exits(seat, 3)
    for kind in ("boot", "hourly"):
        doc = _once(seat, kind)
        for cid in VENDOR_PROBES:
            got = _check(doc, cid)
            assert (got["ok"], got["warn"]) == (False, True), (kind, cid)
            assert "HTTP 503" in got["detail"] and got["inconclusive_streak"] >= 1


def test_the_vendor_group_on_the_real_list_at_boot(seat: dict[str, Path]) -> None:
    # Unchanged: every vendor check's exit 1 fails a boot run.
    _plant_vendor_exits(seat, 1)
    doc = _once(seat, "boot")
    for cid in VENDOR_PROBES:
        assert (_check(doc, cid)["ok"], _check(doc, cid)["warn"]) == (False, False), cid


# ---- runner mechanics, against a one-check list ----


def _mini_checks(tmp_path: Path, body: str) -> Path:
    d = tmp_path / "checks"
    _write(d / "seat-checks.sh", f"seat_checks() {{\n{body}\n}}\n")
    return d


def test_failed_streak_counts_consecutive_failed_runs(seat: dict[str, Path], tmp_path: Path) -> None:
    flag = tmp_path / "broken"
    checks = _mini_checks(tmp_path, f'check "probe" "! test -e {flag}"')
    over = {"SMD_SELFTEST_CHECKS_DIR": str(checks)}
    assert _once(seat, "hourly", **over)["failed_streak"] == 0
    flag.touch()
    assert _once(seat, "boot", **over)["failed_streak"] == 1
    assert _once(seat, "hourly", **over)["failed_streak"] == 2
    flag.unlink()
    assert _once(seat, "hourly", **over)["failed_streak"] == 0


def test_crash_record_is_a_failure_and_keeps_the_failed_streak(seat: dict[str, Path], tmp_path: Path) -> None:
    # FALSIFIER: record the crash as a warning (the code before 2026-10-27) and
    # a failing verdict is overwritten with failed=0 on every restart, which
    # resolves selftest_failing and passes a release (review SB-2).
    _write(seat["root"] / "run/smd-selftest/results.json", json.dumps({"failed": 3, "failed_streak": 2, "checks": []}))
    checks = tmp_path / "crash"
    _write(checks / "seat-checks.sh", "exit 3\n")
    env = _env(
        seat,
        SMD_SELFTEST_CHECKS_DIR=str(checks),
        SMD_SELFTEST_MAX_RESTARTS="2",
        SMD_SELFTEST_BACKOFF_BASE_S="0",
        SMD_SELFTEST_ARM_WAIT_S="0",
    )
    done = subprocess.run(  # noqa: S603 - the repo's own self-test, run against a tmp tree
        ["bash", str(SELFTEST), "--supervise"], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 1
    doc = json.loads((seat["root"] / "run/smd-selftest/results.json").read_text())
    crash = _check(doc, "selftest-crashlooping")
    assert crash["ok"] is False and crash["warn"] is False
    assert "exited 3" in crash["detail"] and "restart 2" in crash["detail"]
    # Two restarts, each a failed run on top of the two failed runs before.
    assert doc["failed"] == 1 and doc["warned"] == 0 and doc["failed_streak"] == 4


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ('seat_checks() {\n  check "a" "true"\n  if then\n}\n', "could not source"),
        (None, "could not source"),
        ('check_list() { check "a" "true"; }\n', "defines no seat_checks"),
        ("seat_checks() {\n  :\n}\n", "recorded no check"),
    ],
    ids=["syntax-error", "missing", "no-seat-checks-function", "empty"],
)
def test_a_check_list_that_does_not_load_is_a_failed_run(
    seat: dict[str, Path], tmp_path: Path, body: str | None, detail: str
) -> None:
    # FALSIFIER: call seat_checks unconditionally after `source` (the code before
    # 2026-10-27) and each of these writes total=0, failed=0, a pass (SB-3).
    checks = tmp_path / "broken"
    checks.mkdir()
    if body is not None:
        _write(checks / "seat-checks.sh", body)
    doc = _once(seat, "boot", SMD_SELFTEST_CHECKS_DIR=str(checks))
    assert doc["failed"] == 1 and doc["total"] == 1, doc
    (only,) = doc["checks"]
    assert only["id"].startswith("selftest-") and not only["ok"] and not only["warn"]
    assert detail in only["detail"]


def test_no_seat_check_uses_the_runners_reserved_prefix() -> None:
    # The consumers read a run whose only checks are `selftest-*` as one in which
    # no seat check ran; a seat check named that way would hide a real verdict.
    text = (TEMPLATES / "seat-checks.sh").read_text()
    assert '"selftest-' not in text and "'selftest-" not in text


def _run_kind(seat: dict[str, Path]) -> str | None:
    try:
        return json.loads((seat["root"] / "run/smd-selftest/results.json").read_text())["run_kind"]
    except (OSError, ValueError):
        return None


def _await(pred, budget: float = 30.0) -> bool:
    end = time.monotonic() + budget
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.2)
    return False


@pytest.mark.parametrize("honoured", [True, False])
def test_trigger_runs_only_when_root_placed_it(seat: dict[str, Path], tmp_path: Path, honoured: bool) -> None:
    checks = _mini_checks(tmp_path, 'check "probe" "true"')
    # The trigger must be owned by ROOT_UID. As a non-root test user, naming our
    # own uid stands in for root; naming 0 is the case a non-root writer is in.
    root_uid = str(os.getuid()) if honoured else "0"
    env = _env(seat, SMD_SELFTEST_CHECKS_DIR=str(checks), SMD_SELFTEST_PERIOD_S="3600", SMD_SELFTEST_ROOT_UID=root_uid)
    proc = subprocess.Popen(["bash", str(SELFTEST), "--loop"], env=env)  # noqa: S603 - the repo's own self-test
    try:
        assert _await(lambda: _run_kind(seat) == "boot")
        trigger_dir = seat["root"] / "run/smd-selftest/trigger"
        assert stat.S_IMODE(trigger_dir.stat().st_mode) == 0o700
        (trigger_dir / "run-now").touch()
        if honoured:
            assert _await(lambda: _run_kind(seat) == "hourly")
        else:
            assert _await(lambda: not (trigger_dir / "run-now").exists())
            time.sleep(2)
            assert _run_kind(seat) == "boot"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_the_gateway_must_record_the_standalone_guard(seat: dict[str, Path]) -> None:
    # Hermes v0.22.5 promotion (#3564). FALSIFIER: a gateway that multiplexes
    # (no guard reason) or stayed standalone for another cause fails the check;
    # a missing record fails it too. Only the gateway.standalone reason passes.
    state = seat["root"] / "opt/data/profiles/operator/gateway_state.json"
    assert _check(_once(seat, "hourly"), "gateway-multiplex-standalone")["ok"] is True
    state.write_text(json.dumps({"gateway_state": "running", "multiplex_standalone_reason": None}))
    assert _check(_once(seat, "hourly"), "gateway-multiplex-standalone")["ok"] is False
    state.write_text(json.dumps({"gateway_state": "running", "multiplex_standalone_reason": "only one profile exists"}))
    assert _check(_once(seat, "hourly"), "gateway-multiplex-standalone")["ok"] is False
    state.unlink()
    assert _check(_once(seat, "hourly"), "gateway-multiplex-standalone")["ok"] is False


def test_a_stale_heartbeat_profile_is_not_judged_and_no_live_gateway_fails(seat: dict[str, Path]) -> None:
    beat = seat["root"] / "opt/data/profiles/operator/state/gateway.heartbeat"
    old = time.time() - 3600
    os.utime(beat, (old, old))
    found = _check(_once(seat, "hourly"), "gateway-multiplex-standalone")
    assert found["ok"] is False
    assert "no profile has a fresh gateway heartbeat" in found["detail"]


def test_a_recorded_dependency_environment_fails_the_self_test(seat: dict[str, Path]) -> None:
    # #3564 re-promotion. FALSIFIER: the state `hermes plugins enable` left on
    # smd-staging (a facts.json naming a venv generation, plus the PM store)
    # must fail; facts.json with no venv entry, or none at all, passes.
    installs = seat["root"] / "opt/data/installs/0123456789abcdef"
    assert _check(_once(seat, "hourly"), "hermes-pm-state-clean")["ok"] is True
    _write(installs / "facts.json", json.dumps({"packages": {"python": {"entry": "cpython"}}}))
    assert _check(_once(seat, "hourly"), "hermes-pm-state-clean")["ok"] is True
    _write(
        installs / "facts.json", json.dumps({"packages": {"venv": {"environment": str(installs / "environments/g1")}}})
    )
    found = _check(_once(seat, "hourly"), "hermes-pm-state-clean")
    assert found["ok"] is False and "selects" in found["detail"]
    # One predicate with the boot gate: a non-dict `packages` and an empty
    # `packages.venv` select nothing in pm_state, so the self-test agrees.
    _write(installs / "facts.json", json.dumps({"packages": ["venv"]}))
    assert _check(_once(seat, "hourly"), "hermes-pm-state-clean")["ok"] is True
    _write(installs / "facts.json", json.dumps({"packages": {"venv": {}}}))
    assert _check(_once(seat, "hourly"), "hermes-pm-state-clean")["ok"] is True
    (installs / "facts.json").unlink()
    (seat["root"] / "opt/data/tools").mkdir()
    found = _check(_once(seat, "hourly"), "hermes-pm-state-clean")
    assert found["ok"] is False and "tools exists" in found["detail"]


def test_the_overlay_must_be_selected_in_every_config(seat: dict[str, Path]) -> None:
    profile = seat["root"] / "opt/data/profiles/operator/config.yaml"
    assert _check(_once(seat, "hourly"), "hermes-overlay-selected-in-config")["ok"] is True
    profile.write_text(SELECTED_CONFIG.replace("allow_lazy_installs: false", "allow_lazy_installs: true"))
    assert _check(_once(seat, "hourly"), "hermes-overlay-selected-in-config")["ok"] is False
    profile.write_text(SELECTED_CONFIG.replace("[hermes-smd-overlay]", "[]"))
    assert _check(_once(seat, "hourly"), "hermes-overlay-selected-in-config")["ok"] is False
    (seat["root"] / "opt/data/config.yaml").unlink()
    profile.write_text(SELECTED_CONFIG)
    assert _check(_once(seat, "hourly"), "hermes-overlay-selected-in-config")["ok"] is False


# 2026-11-07: a client seat ran rel-b4d97f03 with the previous tasks bundle for ten
# minutes. The seat's own refusal: the planted mismatch fails, a bundle that lags
# only because no bundle path changed since its commit passes. FALSIFIER: drop the
# check_file line from seat-checks.sh and _check finds the check ran 0 times.
def _plant_bundle(seat: dict[str, Path], sha: str, seq: int) -> None:
    root, version = seat["root"], "202611070833-" + sha[:8]
    _write(root / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    _write(root / "run/smd-bundles/jobs", version + "\n")
    _write(root / "app/OVERLAY_REF", "c" * 40 + "\n")
    _write(root / "app/bundle-floor", f"{'b' * 40} 2680\n")
    _write(root / "app/tasks-bundle-commit-probe.py", (TEMPLATES / "tasks-bundle-commit-probe.py").read_text())
    manifest = {"ss_console_sha": sha, "ss_console_seq": seq}
    _write(root / f"opt/data/.smd-root/bundles/jobs/{version}/manifest.json", json.dumps(manifest))


def test_a_bundle_older_than_the_image_floor_fails_the_self_test(seat: dict[str, Path]) -> None:
    _plant_bundle(seat, "a" * 40, 2675)
    found = _check(_once(seat, "boot"), "tasks-bundle-built-for-image")
    assert found["ok"] is False and "aaaaaaaa" in found["detail"] and "bbbbbbbb" in found["detail"], found


def test_a_bundle_lagging_the_image_at_its_floor_passes_the_self_test(seat: dict[str, Path]) -> None:
    _plant_bundle(seat, "b" * 40, 2680)
    found = _check(_once(seat, "boot"), "tasks-bundle-built-for-image")
    assert found["ok"] is True, found


def test_a_seat_with_no_work_kind_runs_no_bundle_commit_check(seat: dict[str, Path]) -> None:
    assert "tasks-bundle-built-for-image" not in _ran(_once(seat, "hourly"))


# 2026-11-10, seat-layout-live: the live seat matches operator/contracts/seat-layout.yaml.
# Each falsifier below plants one way the seat and the declared layout can part,
# and a clean seat passes. FALSIFIER of the whole: drop the check_file line from
# seat-checks.sh and _check finds the check ran 0 times.
def _plant_layout(seat: dict[str, Path]) -> Path:
    root = seat["root"]
    _write(root / "app/seat-layout.generated.json", (TEMPLATES / "seat-layout.generated.json").read_text())
    return root


def _layout(seat: dict[str, Path]) -> dict:
    return _check(_once(seat, "hourly"), "seat-layout-live")


def test_an_image_without_the_layout_passes_and_says_so(seat: dict[str, Path]) -> None:
    found = _layout(seat)
    assert found["ok"] is True, found


def test_a_clean_seat_matches_its_layout(seat: dict[str, Path]) -> None:
    _plant_layout(seat)
    found = _layout(seat)
    assert found["ok"] is True, found


def test_the_volume_customer_yaml_fails_the_layout(seat: dict[str, Path]) -> None:
    root = _plant_layout(seat)
    _write(root / "opt/data/customer.yaml", "personas: []\n")
    found = _layout(seat)
    assert found["ok"] is False and "/opt/data/customer.yaml must be absent" in found["detail"], found


def test_a_work_kind_seat_missing_its_tasks_tree_fails_the_layout(seat: dict[str, Path]) -> None:
    root = _plant_layout(seat)
    _write(root / "var/lib/smd-config/customer.yaml", _customer_yaml(["demand-letter-drafter"]))
    found = _layout(seat)
    # The check's detail is the probe's last lines, in id order: the run dir,
    # and (2026-11-24) the rate card every kind of work prices spend with.
    assert found["ok"] is False and "/run/smd-tasks is missing" in found["detail"], found
    assert "tasks_pricing: /opt/tasks/anthropic_pricing.json is missing" in found["detail"], found


def test_a_tree_that_disagrees_with_the_image_fails_the_layout(seat: dict[str, Path]) -> None:
    root = _plant_layout(seat)
    _write(root / "opt/tasks/.venv/bin/python", '#!/bin/sh\necho \'{"tasks_run": "/run/elsewhere"}\'\n', 0o755)
    found = _layout(seat)
    assert found["ok"] is False and "jobs: tasks_run is /run/elsewhere" in found["detail"], found


def test_a_process_carrying_another_path_fails_the_layout(seat: dict[str, Path]) -> None:
    root = _plant_layout(seat)
    _write(root / "proc/4242/environ", "TASKS_DATA_DIR=/tmp/elsewhere\0HOME=/opt/data\0")
    found = _layout(seat)
    assert found["ok"] is False and "pid 4242: TASKS_DATA_DIR is /tmp/elsewhere" in found["detail"], found


def test_a_work_kind_var_set_empty_because_the_work_kind_is_off_passes_the_layout(seat: dict[str, Path]) -> None:
    # entrypoint-work-kinds.sh passes SMD_MEDCHRON_QUEUE_DIR="" to the broker on every
    # seat that authors no chronology kind of work, so its verbs fail closed. Empty is off.
    root = _plant_layout(seat)
    _write(root / "proc/4243/environ", "SMD_MEDCHRON_QUEUE_DIR=\0TASKS_DATA_DIR=/opt/data/tasks\0")
    found = _layout(seat)
    assert found["ok"] is True, found


def _probe(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the repo's own probe against a tmp tree
        [sys.executable, str(TEMPLATES / "seat-layout-probe.py"), *args],
        env={"SMD_SEAT_ROOT": str(root), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_a_clean_seat_compares_the_overlay_tree_not_skips_it(seat: dict[str, Path]) -> None:
    # The pass above could be vacuous if no tree were compared; the overlay's
    # interpreter is present in the fixture, so its generated module is imported.
    done = _probe(_plant_layout(seat))
    assert done.returncode == 0 and "trees overlay," in done.stdout, done.stdout + done.stderr


def test_capture_names_declared_variables_only(seat: dict[str, Path]) -> None:
    root = _plant_layout(seat)
    _write(root / "proc/4242/environ", "TASKS_DATA_DIR=/opt/data/tasks\0ANTHROPIC_API_KEY=sk-not-a-real-key\0")
    done = _probe(root, "--capture")
    assert done.returncode == 0, done.stderr
    doc = json.loads(done.stdout)
    assert doc["env"] == {"TASKS_DATA_DIR": {"/opt/data/tasks": 1}}
    assert "ANTHROPIC_API_KEY" not in done.stdout and "sk-not" not in done.stdout
