"""bin/ops-supervisor: a waiting firm request is claimed and the eight components' Supervisor run, on a checkout and a
tasks venv brought up to date only while nothing runs on them. The Supervisor is a stub. Every value is invented."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"

PY = """#!/bin/sh
echo "$2 $3 $4" >> {t}/py
echo "${{FLY_API_TOKEN:-none}} ${{ANTHROPIC_API_KEY:-none}}" > {t}/py-env
exit "$(cat {t}/fails)"
"""
#: The kernel's lock, on a machine with no flock.
FLOCK = f"""#!{sys.executable}
import fcntl, sys
try:
    fcntl.flock(int(sys.argv[2]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
"""


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _env(t: Path, monitor: dict | None = None) -> dict:
    home, repo, fake = t / "home", t / "repo", t / "bin"
    (home / "inbox").mkdir(parents=True)
    (home / ".ops-secrets").write_text("OPS_SEAT_APP=hermes-x\nOPS_HC_URL=https://hc.invalid/x\n")
    on = {"eight": "standalone", "model": "model-x"}
    ws = {"workspaces": {"x": {"seat_app": "hermes-x", "monitor": on if monitor is None else monitor}}}
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps(ws))
    _exe(fake / "flock", FLOCK)
    _exe(fake / "curl", f'#!/bin/sh\necho "$@" >> {t}/pages\n')
    _exe(fake / "ops-job", '#!/bin/sh\nexec "$@"\n')
    (fake / "checkout-lib.sh").write_text(
        f". {BIN}/ops-checkout-lib.sh\ncheckout_to_main() {{ echo refreshed >> {t}/refreshed; }}\n"
    )
    _exe(fake / "python", PY.format(t=t))
    (t / "fails").write_text("0")
    return {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_REPO": str(repo),
        "OPS_JOB": str(fake / "ops-job"),
        "OPS_PY": str(fake / "python"),
        "OPS_WORKSPACE_SLUG": "x",
        "OPS_CHECKOUT_LIB": str(fake / "checkout-lib.sh"),
        "FLY_API_TOKEN": "fly-invented",
        "ANTHROPIC_API_KEY": "key-invented",
    }


def _request(env: dict) -> None:
    (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")


def _tick(env: dict, code: int = 0) -> None:
    done = subprocess.run([str(BIN / "ops-supervisor")], env=env, timeout=30, check=False)  # noqa: S603 - the script under test
    assert done.returncode == code


def _lines(p: Path) -> list[str]:
    return p.read_text().splitlines() if p.exists() else []


def _looks(t: Path) -> int:
    """How many times the Supervisor was run."""
    return _lines(t / "py").count("document_deliverables.supervisor --model model-x")


def _paged(t: Path, code: str) -> int:
    return len([x for x in _lines(t / "pages") if f"monitor {code} " in x])


def test_a_new_request_is_claimed_and_the_supervisor_run_with_the_seat_token_and_no_key(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _tick(env)
    assert _looks(tmp_path) == 0  # nothing waits, nothing is run
    _request(env)
    _tick(env)
    _tick(env)
    assert [p.name for p in (Path(env["HOME"]) / "inbox").iterdir()] == [f"task-monitor-20261215T000000-{ROW}.md"]
    assert _looks(tmp_path) == 2 and _lines(tmp_path / "pages") == []
    assert (tmp_path / "py-env").read_text().split() == ["fly-invented", "none"]


def test_a_supervisor_that_fails_pages_once_until_one_works(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    for fails, pages in (("1", 1), ("1", 1), ("0", 1), ("1", 2)):
        (tmp_path / "fails").write_text(fails)
        _tick(env)
        assert _paged(tmp_path, "monitor_supervisor_failed") == pages


def test_a_request_with_no_model_named_waits_and_pages_once(tmp_path: Path) -> None:
    env = _env(tmp_path, monitor={"eight": "standalone"})
    _request(env)
    _tick(env)
    _tick(env)
    assert _looks(tmp_path) == 0 and _paged(tmp_path, "monitor_no_model") == 1


@pytest.mark.parametrize("value", [None, True, False, "true", "Standalone"])
def test_any_word_but_standalone_is_off_and_said(tmp_path: Path, value: object) -> None:
    """FALSIFIER: take ``true`` for on, read another firm's switch as this one's, or end quietly while a request waits
    (2026-12-16)."""
    env = _env(tmp_path)
    mine = {"model": "model-x"} | ({} if value is None else {"eight": value})
    ws = {
        "y": {"seat_app": "hermes-y", "monitor": {"eight": "standalone", "model": "model-x"}},
        "x": {"seat_app": "hermes-x", "monitor": mine},
    }
    (tmp_path / "repo" / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps({"workspaces": ws}))
    closed = Path(env["HOME"]) / "inbox" / f"closed-monitor-20261214T000000-{ROW}.md"
    closed.write_text("Done.\n")
    _tick(env, code=1)
    assert _lines(tmp_path / "pages") == []  # nothing waits
    _request(env)
    _tick(env, code=1)
    _tick(env, code=1)
    assert _looks(tmp_path) == 0 and _paged(tmp_path, "monitor_switched_off") == 1
    assert "does not say monitor.eight is standalone for hermes-x" in _log(env)
    assert len(_lines(tmp_path / "refreshed")) == 3  # so a checkout that lacks the word gets it from main


@pytest.mark.parametrize("lock", [f"state/monitor/eight/{ROW}/lock", f"workrunner/{ROW}/ready/lock"])
def test_nothing_is_refreshed_or_installed_while_a_request_or_its_ready_made_run_goes_on(
    tmp_path: Path, lock: str
) -> None:
    """FALSIFIER: look at the requests' own locks alone, and the checkout changes beneath the run."""
    made, _venv, _pins = _behind(tmp_path)
    _request(made)
    at = Path(made["HOME"]) / lock
    at.parent.mkdir(parents=True)
    with at.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        _tick(made)
        assert _lines(tmp_path / "refreshed") == [] and _installs(tmp_path) == 0 and _looks(tmp_path) == 1
    _tick(made)
    assert _lines(tmp_path / "refreshed") == ["refreshed"] and _installs(tmp_path) == 1


def test_the_agents_settings_turn_off_the_repos_hooks_and_leave_only_the_notes_folder_writable() -> None:
    """FALSIFIER: keep a deny on all of ~/.claude/projects and an agent can never save a note; drop the hooks
    switch and the repo's reply-format hook bounces an agent's final message and buries what it handed back."""
    import re

    def hits(path: str, glob: str) -> bool:  # gitignore-style, as Claude Code reads a path rule: * stops at /
        rx = re.escape(glob).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
        return re.fullmatch(rx, path) is not None

    got = json.loads((BIN.parents[1] / "document_deliverables" / "settings.json").read_text())
    assert got["disableAllHooks"] is True
    edits = [r[5:-1] for r in got["permissions"]["deny"] if r.startswith(("Edit(", "Write("))]
    note = "~/.claude/projects/-home-ops-dev-ss-console/memory/note_invented.md"
    talk = "~/.claude/projects/-home-ops-dev-ss-console/0000-invented.jsonl"
    assert not any(hits(note, g) for g in edits)
    assert any(hits(talk, g) for g in edits) and any(hits("~/.claude/settings.json", g) for g in edits)


def test_the_agents_settings_leave_out_every_page_written_for_smds_own_sessions() -> None:
    """The agents read the repo's CLAUDE.md pages and rules on every handed request, twice their own page and in
    places against it (2026-12-23). Every such page the repo tracks is left out by their settings, at the
    workspace's checkout and a rehearsal's. FALSIFIER: drop a claudeMdExcludes line, or track a CLAUDE.md, AGENTS.md
    or rules page no line covers."""
    import re

    def hits(path: str, glob: str) -> bool:  # ** crosses folders, * stops at /
        rx = re.escape(glob).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
        return re.fullmatch(rx, path) is not None

    repo = BIN.parents[2]
    globs = json.loads((BIN.parents[1] / "document_deliverables" / "settings.json").read_text())["claudeMdExcludes"]
    tracked = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True, check=True).stdout.split(
        "\n"
    )
    names = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")  # AGENTS.md is read in place of a left-out CLAUDE.md
    pages = [p for p in tracked if p.rsplit("/", 1)[-1] in names or p.startswith(".claude/rules/")]
    assert {"CLAUDE.md", "AGENTS.md"} <= set(pages) and any(p.startswith(".claude/rules/") for p in pages)  # not blind
    # The workspace's checkout, and a rehearsal's copy of it, which Claude Code sees by its real path.
    for checkout in ("/home/ops/dev/ss-console", "/home/ops/rehearsal/ss-console"):
        assert [p for p in pages if not any(hits(f"{checkout}/{p}", g) for g in globs)] == []
        assert not any(hits(f"{checkout}/operator/document_deliverables/pages/lead.md", g) for g in globs)
    assert not any(hits("/home/ops/.claude/projects/-home-ops-dev-ss-console/memory/MEMORY.md", g) for g in globs)


def test_an_agents_tool_environment_drops_the_seat_token_and_row_tools_reads_it_itself(tmp_path: Path) -> None:
    """FALSIFIER: drop the OPS_LEAD line from ops-tool-env and an agent's Bash command holds the seat token."""
    from tasks.seat_env import SEAT_TOKEN as name
    from tasks.seat_env import seat_token

    secrets = tmp_path / ".ops-secrets"
    secrets.write_text("export FLY_API_TOKEN=FlyV1\\ fm2_invented,more\nexport OPS_SEAT_APP=hermes-x\n")
    probe = f'. {BIN / "ops-tool-env"}; printf %s "${{FLY_API_TOKEN:-none}}"'
    for agent, want in (("1", "none"), ("", "FlyV1 fm2_invented,more")):
        got = subprocess.run(  # noqa: S603 - bash sources the env file under test
            ["/bin/bash", "-c", probe], env={"HOME": str(tmp_path), "OPS_LEAD": agent}, capture_output=True, text=True
        )
        assert got.stdout == want
    saved = os.environ.pop(name, None)
    try:
        seat_token(secrets)
        assert os.environ.get(name) == "FlyV1 fm2_invented,more"
    finally:
        os.environ.pop(name, None)
        if saved is not None:
            os.environ[name] = saved


def test_with_nothing_running_the_checkout_is_brought_to_main_first(tmp_path: Path) -> None:
    """FALSIFIER: never refresh in the Supervisor and a merged change waits for a task to run."""
    env = _env(tmp_path)
    _request(env)
    _tick(env)
    assert _lines(tmp_path / "refreshed") == ["refreshed"]


def test_a_failed_refresh_is_logged_and_the_tick_goes_on(tmp_path: Path) -> None:
    env = _env(tmp_path)
    Path(env["OPS_CHECKOUT_LIB"]).write_text(
        'checkout_to_main() { CHECKOUT_WHY="fetch failed, invented"; return 1; }\n'
    )
    _request(env)
    _tick(env)
    log = _lines(Path(env["HOME"]) / "logs" / "monitor.log")
    assert any("checkout not refreshed (fetch failed, invented)" in x for x in log)
    assert _looks(tmp_path) == 1  # the Supervisor still ran, on the tree as it is


INSTALLER = """#!/bin/sh
echo "$1 ${{FLY_API_TOKEN:-none}}" >> {t}/installs
[ {rc} -eq 0 ] || exit {rc}
{py} -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' \\
  "$1/operator/requirements/jobs.txt" > "$1/operator/runners/tasks/.venv/.jobs-pins.sha256"
"""
IDLE = "/usr/sbin/cron -f\n"


def _behind(t: Path, rc: int = 0) -> tuple[dict, Path, Path]:
    """(a workspace whose tasks venv was installed from older pins, the venv, the pins): a stand-in installer, no
    network, that stamps the checkout's pins when it works, and a process list with nothing of ours in it."""
    made = _env(t)
    op = Path(made["OPS_REPO"]) / "operator"
    pins, venv = op / "requirements" / "jobs.txt", op / "runners" / "tasks" / ".venv"
    pins.parent.mkdir()
    pins.write_text("invented==2\n")
    venv.mkdir(parents=True)
    (venv / ".jobs-pins.sha256").write_text("older\n")
    _exe(t / "bin" / "jobs-venv", INSTALLER.format(t=t, rc=rc, py=sys.executable))
    _exe(t / "bin" / "ps-all", f"#!/bin/sh\ncat {t}/ps-out\n")
    (t / "ps-out").write_text(IDLE)
    made.update(OPS_TASKS_VENV_TOOL=str(t / "bin" / "jobs-venv"), OPS_PS=str(t / "bin" / "ps-all"))
    return made, venv, pins


def _installs(t: Path) -> int:
    return len(_lines(t / "installs"))


def _log(made: dict) -> str:
    return (Path(made["HOME"]) / "logs" / "monitor.log").read_text()


def test_a_venv_behind_the_checkouts_pins_is_installed_once(tmp_path: Path) -> None:
    """FALSIFIER: without it a merged dependency (a HEIC reader) waits for someone to run ops-tasks-venv by hand."""
    made, _venv, _pins = _behind(tmp_path)
    _request(made)
    _tick(made)
    _tick(made)
    assert _lines(tmp_path / "installs") == [f"{made['OPS_REPO']} none"]  # once, and with no seat token
    assert _looks(tmp_path) == 2 and _lines(tmp_path / "pages") == []


def test_pins_that_this_ticks_own_refresh_brings_are_installed_in_it(tmp_path: Path) -> None:
    made, _venv, pins = _behind(tmp_path)
    _tick(made)
    Path(made["OPS_CHECKOUT_LIB"]).write_text(f"checkout_to_main() {{ echo 'invented==3' > {pins}; }}\n")
    _tick(made)
    assert _installs(tmp_path) == 2


def test_the_venv_is_left_alone_while_anything_runs_on_it_and_tried_on_the_next_tick(tmp_path: Path) -> None:
    """FALSIFIER: install then, and packages change under a task, or under a ready-made run that goes on by itself."""
    made, venv, _pins = _behind(tmp_path)
    running = (
        f"/bin/bash /opt/ops/bin/ops-coordinator-run {ROW} 1\n",
        f"{venv}/bin/python -m document_deliverables.support.row_tools recipe-run {ROW}\n",
        "runners/tasks/.venv/bin/python -m document_deliverables.support.seat_task new\n",  # a hand filing, by its short path
        "",  # a process list that could not be read
    )
    for said in running:
        (tmp_path / "ps-out").write_text(said)
        _tick(made)
        assert _installs(tmp_path) == 0
    (tmp_path / "ps-out").write_text(IDLE)
    _tick(made)
    assert _installs(tmp_path) == 1


def test_the_work_runners_lock_is_never_waited_for(tmp_path: Path) -> None:
    """The lock bin/ops-coordinator-run takes (fcntl.flock on .venv.lock), held here by this test."""
    made, venv, _pins = _behind(tmp_path)
    _request(made)
    with (venv.parent / ".venv.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        _tick(made)
        assert _installs(tmp_path) == 0 and _lines(tmp_path / "pages") == []
        assert _looks(tmp_path) == 1  # the request is looked at all the same
    _tick(made)
    assert _installs(tmp_path) == 1


def test_an_install_that_fails_is_logged_paged_once_and_the_supervisor_still_runs(tmp_path: Path) -> None:
    made, _venv, pins = _behind(tmp_path, rc=3)
    _request(made)
    _tick(made)
    assert _looks(tmp_path) == 1
    assert "tasks venv not brought up to date (exit 3)" in _log(made)
    _tick(made)
    assert _installs(tmp_path) == 1  # not again within the hour: a failing install never holds up every tick
    hour_ago = time.time() - 3700
    os.utime(Path(made["HOME"]) / "state" / "monitor" / "venv-failed", (hour_ago, hour_ago))
    _tick(made)
    assert _installs(tmp_path) == 2
    pins.write_text("invented==3\n")
    _tick(made)
    assert _installs(tmp_path) == 3  # at once for newer pins
    assert len([x for x in _lines(tmp_path / "pages") if "jobs_venv_install_failed" in x]) == 1


def test_an_install_that_hangs_is_stopped_and_the_tick_goes_on(tmp_path: Path) -> None:
    made, _venv, _pins = _behind(tmp_path)
    _exe(tmp_path / "bin" / "jobs-venv", "#!/bin/sh\nsleep 60\n")
    made["OPS_WORKRUNNER_REFRESH_SECONDS"] = "1"
    _request(made)
    _tick(made)  # itself bounded at 30 seconds
    assert _looks(tmp_path) == 1
    assert "(exit 124)" in _log(made)


# The pull that moves the programs' venv, 2026-12-30: the image's own script, the checkout's launcher, and the venv the
# checkout had before, which nothing but the launcher can turn to.
HALF_MADE = """#!/bin/sh
mkdir -p "$1/operator/runners/tasks/.venv/bin"
printf '#!/bin/sh\\necho half >> {t}/half\\nexit 1\\n' > "$1/operator/runners/tasks/.venv/bin/python"
chmod +x "$1/operator/runners/tasks/.venv/bin/python"
exit 1
"""
OLD_KEEPER = "/x/operator/runners/jobs/.venv/bin/python -m workrunner_adapters.stock_keeper run\n"


def _just_pulled(t: Path, old_at: str = "invented==2\n") -> tuple[dict, Path]:
    """(a workspace whose checkout moved and has no venv at the new place, the old venv). ``old_at``: the pins the old
    one was made from."""
    made, venv, _pins = _behind(t)
    shutil.rmtree(venv)
    old = venv.parents[1] / "jobs" / ".venv"
    _exe(old / "bin" / "python", PY.format(t=t))
    (old / ".jobs-pins.sha256").write_text(hashlib.sha256(old_at.encode()).hexdigest() + "\n")
    del made["OPS_PY"]
    return made, old


@pytest.mark.parametrize("why", ["failed", "half made", "put off", "hung"])
def test_a_waiting_request_is_started_whatever_became_of_the_new_venv(tmp_path: Path, why: str) -> None:
    """No package index, a full disk part way, the library keeper on the old venv, an install past its bound: each time the
    request is started, and the log says on what. FALSIFIER: run the programs with the new venv's python alone."""
    made, old = _just_pulled(tmp_path)
    tool = {"half made": HALF_MADE.format(t=tmp_path), "hung": "#!/bin/sh\nsleep 60\n"}.get(why, "#!/bin/sh\nexit 2\n")
    _exe(tmp_path / "bin" / "jobs-venv", tool)
    made["OPS_WORKRUNNER_REFRESH_SECONDS"] = "1"
    if why == "put off":
        (tmp_path / "ps-out").write_text(IDLE + OLD_KEEPER)
    _request(made)
    _tick(made)
    assert _looks(tmp_path) == 1 and _lines(tmp_path / "half") == []
    assert _paged(tmp_path, "monitor_supervisor_failed") == 0
    assert f"running on the one before it, {old}" in _log(made)
    _tick(made)
    assert _looks(tmp_path) == 2  # and at the next look, inside the hour a failed install is not tried again


@pytest.mark.parametrize("why", ["failed", "put off"])
def test_the_new_venv_is_made_at_the_next_chance_though_the_old_one_passes_the_check(tmp_path: Path, why: str) -> None:
    """The hour after a failed install, or the keeper's end, and requests go over to it. FALSIFIER: ask whether the python in
    use passes, not whether the new venv is there."""
    made, old = _just_pulled(tmp_path)
    new, tool = old.parents[1] / "tasks" / ".venv", tmp_path / "bin" / "jobs-venv"
    _exe(tool, "#!/bin/sh\nexit 2\n")
    if why == "put off":
        (tmp_path / "ps-out").write_text(IDLE + OLD_KEEPER)
    _request(made)
    _tick(made)
    launcher = Path(made["OPS_REPO"]) / "operator" / "ops-machine" / "run"
    assert subprocess.run([str(launcher), "lane-check", "memo"], env=made, check=False).returncode == 0  # noqa: S603 - this tree's launcher
    makes = INSTALLER.format(t=tmp_path, rc=0, py=sys.executable).split("\n", 1)
    _exe(tmp_path / "made" / "python", f"#!/bin/sh\necho $3 >> {tmp_path}/new\n")
    _exe(tool, f'{makes[0]}\nmkdir -p "{new}/bin"\ncp {tmp_path}/made/python "{new}/bin/python"\n{makes[1]}')
    if why == "put off":
        (tmp_path / "ps-out").write_text(IDLE)
    else:
        _tick(made)
        assert _installs(tmp_path) == 0  # inside the hour
        failed = Path(made["HOME"]) / "state" / "monitor" / "venv-failed"
        os.utime(failed, (time.time() - 3700,) * 2)
    _tick(made)
    assert _installs(tmp_path) == 1 and _lines(tmp_path / "new") == ["--model"]


def test_the_old_venv_is_left_as_soon_as_the_new_one_is_whole(tmp_path: Path) -> None:
    made, old = _just_pulled(tmp_path)
    new = old.parents[1] / "tasks" / ".venv"
    _exe(new / "bin" / "python", f"#!/bin/sh\necho $3 >> {tmp_path}/new\n")
    _request(made)
    _tick(made)
    assert _lines(tmp_path / "new") == ["--model"] and _looks(tmp_path) == 0 and "before it" not in _log(made)


def test_an_old_venv_made_from_other_pins_is_never_run(tmp_path: Path) -> None:
    """It may lack what the checkout now imports. FALSIFIER: take it because its python is there."""
    made, _old = _just_pulled(tmp_path, old_at="invented==1\n")
    _exe(tmp_path / "bin" / "jobs-venv", "#!/bin/sh\nexit 2\n")
    _request(made)
    _tick(made)
    assert _looks(tmp_path) == 0 and _paged(tmp_path, "monitor_supervisor_failed") == 1
    assert "running on what is there" in _log(made)


def test_a_runs_own_settings_are_written_by_no_agent_whichever_name_the_folder_has() -> None:
    """The runs' folder is ``jobs`` until the workspace is renamed, then ``tasks``. FALSIFIER: drop either."""
    deny = json.loads((BIN.parent / "finisher" / "settings.json").read_text())["permissions"]["deny"]
    for act in ("Write", "Edit"):
        for folder in ("jobs", "tasks"):
            assert f"{act}(//home/finisher/{folder}/.config-*/**)" in deny


def test_the_eight_components_agents_reach_the_seat_through_their_one_tool_only() -> None:
    """By operator/document_deliverables/settings.json. FALSIFIER: drop the deny of document_deliverables.save, or of the
    adapters, and an agent can save and reply by itself beside the one finish."""
    from fnmatch import fnmatchcase

    got = json.loads((BIN.parents[1] / "document_deliverables" / "settings.json").read_text())
    deny = [r[5:-1] for r in got["permissions"]["deny"] if r.startswith("Bash(")]
    allow = [r[5:-1] for r in got["permissions"]["allow"] if r.startswith("Bash(")]
    # The one tool, by the folder's old name and its new one, with the workspace's python in its old place and its new.
    pythons = ("python", "runners/jobs/.venv/bin/python", "runners/tasks/.venv/bin/python")
    tool = {f"{p} -m {name}.tool *" for p in pythons for name in ("eight", "document_deliverables")}
    assert set(allow) == tool and len(allow) == len(tool)
    py = "cd /home/ops/dev/ss-console/operator && runners/tasks/.venv/bin/python"
    for verb in ("thread", "library", "ready"):
        assert not any(fnmatchcase(f"{py} -m document_deliverables.tool {verb} {ROW}", d) for d in deny)
    for words in (
        *(
            f"-m {package}.{m} {ROW}"
            for package in ("eight", "document_deliverables")
            for m in ("coordinator", "supervisor", "finish", "save", "reply", "record", "plumbing.take")
        ),
        f"-m workrunner_adapters.row_tools thread {ROW}",
        f"-m document_deliverables.support.row_tools thread {ROW}",
        "-c 'from eight import finish'",
        "-c 'from eight.plumbing import seat'",
        "eight/save.py",
        "-c 'from document_deliverables import finish'",
        "-c 'from document_deliverables.plumbing import seat'",
        "document_deliverables/save.py",
        "-m jobs.seat",
        "-m tasks.seat",
    ):
        assert any(fnmatchcase(f"{py} {words}", d) for d in deny), words
    assert any(fnmatchcase("fly ssh console -a hermes-x", d) for d in deny)
