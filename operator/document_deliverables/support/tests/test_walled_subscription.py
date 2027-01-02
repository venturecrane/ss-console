"""The walled agent runs on SMD's Claude subscription, never the client's metered key (the Captain,
2026-12-07): each run names a lettered account the root wrapper holds a token for; an account at its usage
limit is marked and the next tried, and with every one used up the task is deferred as a usage limit; with no
account to run on, nothing is started and the sitting ends waiting on SMD; and nothing it hands the wrapper
carries an API key.

The wrapper is a stand-in program here (the real one runs as root: test_workrunner_agent_subscription.py);
the runner, its spend and its deferral are the real ones, in a child process as test_work_batches does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from document_deliverables.support import sitting_end
from document_deliverables.worker import worker_cli
from document_deliverables.support.accounts import METERED, SUBSCRIPTION, UNKNOWN, WallAccounts

#: The client's metered key's name, from its one home (worker_cli.METERED_KEYS).
KEY = worker_cli.METERED_KEYS[0]

OPERATOR = Path(__file__).resolve().parents[3]

#: The wrapper stand-in, as the installed wrapper of either image. WRAPPER=old: the pre-subscription one,
#: which refuses ``--accounts`` with its usage line and runs on a dollar budget; WRAPPER=broken: no answer;
#: otherwise the subscription one, listing LISTED. A run records its argv and environment, then answers as
#: Claude does for the account named in its third argument: at its limit when the account is in USED,
#: refused when it is in TOKENLESS, its token refused when in BROKEN; LEAK: the wrapper found a credential in
#: the run's output; LIMIT_TEXT: how the limit is worded; FLAKY: the first ``--accounts`` gets no answer.
AGENT = """\
import json, os, sys
from pathlib import Path
here = Path(__file__).parent
conf = json.loads((here / "wall.json").read_text())  # beside it: the wall passes on no test variable
old = conf.get("WRAPPER") == "old"
if sys.argv[1:] == ["--accounts"]:
    with open(here / "probes.log", "a") as fh:
        fh.write("probe\\n")
    if conf.get("FLAKY") and len((here / "probes.log").read_text().split()) == 1:
        sys.exit(1)
    if old:
        print("REFUSED_HERE usage: walled-agent <inputs_dir> <out_dir> <budget_usd> <timeout_s>")
        sys.exit(2)
    if conf.get("WRAPPER") == "broken":
        sys.exit(1)
    print(conf.get("LISTED", ""))
    sys.exit(0)
inputs, out, account, timeout = sys.argv[1:]
with open(here / "calls.jsonl", "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "env": sorted(os.environ)}) + "\\n")
sys.stdin.read()
if old:
    float(account)  # the old wrapper's third argument is its dollar budget
    (Path(out) / "made on the key.docx").write_bytes(b"PK")
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.4}))
    sys.exit(0)
if account in conf.get("TOKENLESS", "").split():
    print(f"NO_SUBSCRIPTION account {account} has no token here")
    sys.exit(2)
if account in conf.get("USED", "").split():
    said = conf.get("LIMIT_TEXT", "You've hit your weekly limit, resets Dec 10, 10am")
    print(json.dumps({"is_error": True, "result": said, "total_cost_usd": 0.1}))
    sys.exit(1)
if account in conf.get("BROKEN", "").split():
    print(json.dumps({"is_error": True, "result": "OAuth token has expired. Please run /login", "total_cost_usd": 0}))
    sys.exit(1)
if conf.get("LEAK"):
    print("CREDENTIAL_IN_OUTPUT the run's output held a credential; nothing was copied back")
    sys.exit(4)
(Path(out) / f"made on {account}.docx").write_bytes(b"PK")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 5.0}))
"""

KIND = """\
kind = "drafted"
version = 1
plugin = "plugin.py"
max_attempts = 1
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[[step]]
id = "work"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 1500
[stops.work_failed]
text = "The run did not finish."
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done, NeedHelp

def run_step(step_id, ctx):
    reply = ctx.work("draft", "write the draft", reads=[], timeout_s=1500)
    if not reply["ok"]:
        return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))  # as the pack's kinds do
    return Done({"made": [f["name"] for f in reply["files"]]})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

RUN = """\
import json, os, sys, time
from pathlib import Path
from document_deliverables.runs.core import intake, spend, store, work
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.support import sitting_end
from document_deliverables.support.accounts import WallAccounts
from document_deliverables.worker import worker_cli

tmp = Path(sys.argv[1])
order = json.loads(sys.argv[2])
worker_cli.WALLED_AGENT = (sys.executable, str(tmp / "agent.py"))
marks = []

class Accounts(WallAccounts):
    def next(self, tried):
        return next((a for a in self.order if a not in tried and a not in marks), None)

    def mark(self, account, text):
        marks.append(account)

# Given accounts, the worker runs on them; given none, it asks the installed (stand-in) wrapper itself.
worker = worker_cli.walled(accounts=Accounts(order, None) if order else None)
st = store.Store(tmp / "state.db")
ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.worker = worker
registry = Registry([tmp / "kinds"])
intake.submit(st, registry, kind="drafted", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
runner = Runner(Runtime(st, registry, ports, tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.task(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if work.deferral(st.conn, 1) is not None:
        break
    if runner.idle() and not runner.sessions and not runner.to_advance:
        break
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
print(json.dumps({
    "state": str(store.task(st.conn, 1)["state"]),
    "deferral": work.deferral(st.conn, 1),
    "ending": sitting_end.deferred_ending(st.conn, 1, "m", "m"),
    "seat_ending": sitting_end.ending(st.conn, 1, "m"),
    "spent": spend.spend_of(st.conn, 1),
    "notional": [json.loads(r[0])["usage"].get("subscription_notional_micros") for r in st.conn.execute(
        "SELECT reply_json FROM calls WHERE job_id = 1 AND settled IS NOT NULL")],
    "marked": marks,
    "metered": worker.metered,
}))
"""


def _run(tmp: Path, order: list[str], **wall: str) -> dict[str, Any]:
    """The runner on one task, the worker given ``order`` as its accounts (or, given none, asking the
    stand-in wrapper), the stand-in told how to answer by ``wall``."""
    (tmp / "agent.py").write_text(AGENT)
    (tmp / "wall.json").write_text(json.dumps(wall))
    (tmp / "kinds" / "drafted").mkdir(parents=True)
    (tmp / "kinds" / "drafted" / "kind.toml").write_text(KIND)
    (tmp / "kinds" / "drafted" / "plugin.py").write_text(PLUGIN)
    full = {
        "PYTHONPATH": str(OPERATOR),
        KEY: "the-clients-metered-key",  # ops's environment holds it on a workspace
        "PATH": os.environ.get("PATH", ""),
    }
    done = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp), json.dumps(order)],
        cwd=OPERATOR,
        env=full,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return {**json.loads(done.stdout.strip().splitlines()[-1]), "log": done.stderr}


def _calls(tmp: Path) -> list[dict[str, Any]]:
    path = tmp / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_a_walled_run_names_its_account_carries_no_key_and_costs_nothing_metered(tmp_path: Path) -> None:
    out = _run(tmp_path, ["C", "B"])
    assert out["state"] == "finished", out
    assert out["spent"] == 0  # a $5 run under a $1 cap: on the subscription, nothing metered
    assert out["notional"] == [5_000_000]  # what it would have cost, kept on the run as information only
    (call,) = _calls(tmp_path)
    assert call["argv"][2:] == ["C", "1500"]  # the account, then the timeout: no dollar budget
    assert KEY not in call["env"]  # handed nothing of the client's key, though ops held it


def test_a_usage_limit_on_every_subscription_account_defers_the_task_as_a_usage_limit(tmp_path: Path) -> None:
    out = _run(tmp_path, ["C", "B"], USED="C B")
    assert [c["argv"][2] for c in _calls(tmp_path)] == ["C", "B"]
    assert out["marked"] == ["C", "B"]  # each account marked used up, as the shim's own watcher marks it
    assert out["state"] == "queued" and out["deferral"]["code"] == "usage_limit", out
    assert out["ending"] == "waiting_usage:m" and out["spent"] == 0


def test_a_usage_limit_on_one_account_goes_on_the_next(tmp_path: Path) -> None:
    out = _run(tmp_path, ["C", "B"], USED="C")
    assert out["state"] == "finished" and out["marked"] == ["C"], out
    assert [c["argv"][2] for c in _calls(tmp_path)] == ["C", "B"]


def test_with_no_subscription_account_nothing_runs_and_the_task_waits_on_smd(tmp_path: Path) -> None:
    out = _run(tmp_path, [], LISTED="")  # the subscription wrapper, holding no token
    assert _calls(tmp_path) == []  # never run, so never on the client's key either
    assert out["state"] == "queued" and out["deferral"]["code"] == "no_subscription", out
    assert out["ending"] == sitting_end.NO_SUBSCRIPTION == "needs_smd:no_subscription"
    assert out["spent"] == 0


def test_an_account_whose_token_is_gone_is_passed_over_unmarked(tmp_path: Path) -> None:
    out = _run(tmp_path, ["C", "B"], TOKENLESS="C B")
    assert [c["argv"][2] for c in _calls(tmp_path)] == ["C", "B"] and out["marked"] == []
    assert out["deferral"]["code"] == "no_subscription" and out["ending"] == sitting_end.NO_SUBSCRIPTION


def test_the_wall_lists_lettered_accounts_only_and_hands_on_no_key(tmp_path: Path, monkeypatch: Any) -> None:
    lister = tmp_path / "list.py"
    lister.write_text("import sys\nprint('C login B ab Z')\n")
    kind, found = WallAccounts.probe_wall((sys.executable, str(lister)))
    assert kind == SUBSCRIPTION and found is not None and found.order == ["C", "B", "Z"]
    lister.write_text("import sys\nprint('')\n")
    assert WallAccounts.probe_wall((sys.executable, str(lister))) == (SUBSCRIPTION, None)
    lister.write_text(
        "import sys\nprint('REFUSED_HERE usage: walled-agent <i> <o> <budget_usd> <timeout_s>')\nsys.exit(2)\n"
    )
    assert WallAccounts.probe_wall((sys.executable, str(lister))) == (METERED, None)
    lister.write_text("import sys\nprint('REFUSED_HERE runs as root through sudo only')\nsys.exit(2)\n")
    assert WallAccounts.probe_wall((sys.executable, str(lister))) == (UNKNOWN, None)
    assert WallAccounts.probe_wall((str(tmp_path / "absent"),)) == (UNKNOWN, None)
    monkeypatch.setenv(KEY, "k")
    monkeypatch.setenv("CLAUDE_OAUTH_TOKEN_C", "t")
    monkeypatch.setenv("PATH", "/usr/bin")
    env = found.env("C")
    assert KEY not in env and "CLAUDE_OAUTH_TOKEN_C" not in env and env["PATH"] == "/usr/bin"


def test_the_walled_worker_is_unmetered_and_never_built_without_an_account() -> None:
    worker = worker_cli.walled(accounts=WallAccounts(["B"], None))
    assert worker.metered is False
    task = {"brief": "b", "inputs_dir": "/i", "out_dir": "/o", "limits": {"max_cost_micros": 0, "timeout_s": 9}}
    assert list(worker.argv(task, "B")) == [*worker_cli.WALLED_AGENT, "/i", "/o", "B", "9"]  # type: ignore[arg-type]
    try:
        worker.argv(task, None)  # type: ignore[arg-type]
    except ValueError:
        return
    raise AssertionError("a walled command line was built with no account")


def test_an_installed_subscription_wrapper_is_asked_for_its_accounts_and_runs_on_them(tmp_path: Path) -> None:
    out = _run(tmp_path, [], LISTED="B A")
    assert out["state"] == "finished" and out["metered"] is False and out["spent"] == 0, out
    (call,) = _calls(tmp_path)
    assert call["argv"][2:] == ["B", "1500"] and KEY not in call["env"]


def test_an_installed_pre_subscription_wrapper_runs_the_task_as_before_and_nothing_waits(tmp_path: Path) -> None:
    # The workspace's image is older than its checkout: the task runs on the old path, metered on the firm's
    # key through sudo as yesterday, rather than wait on SMD's image release.
    out = _run(tmp_path, [], WRAPPER="old")
    assert out["state"] == "finished" and out["deferral"] is None and out["metered"] is True, out
    assert out["spent"] == 400_000 and out["notional"] == [None]  # metered, as before
    (call,) = _calls(tmp_path)
    assert call["argv"][2] == "1.00" and call["argv"][3] == "1500"  # the old command line: the task's room
    assert KEY in call["env"]  # the old image's sudo rule hands the key on, as it did
    assert out["log"].count("the metered wrapper") == 1  # one line in the run's log says so


def test_an_account_whose_token_is_refused_is_passed_over_unmarked_and_none_working_waits_on_smd(
    tmp_path: Path,
) -> None:
    (tmp_path / "one").mkdir()
    (tmp_path / "all").mkdir()
    out = _run(tmp_path / "one", ["C", "B"], BROKEN="C")
    assert out["state"] == "finished" and out["marked"] == [], out  # never marked used up
    assert [c["argv"][2] for c in _calls(tmp_path / "one")] == ["C", "B"]
    out = _run(tmp_path / "all", ["C", "B"], BROKEN="C B")
    assert out["marked"] == [] and out["deferral"]["code"] == "no_subscription", out  # never the task's answer
    assert out["ending"] == sitting_end.NO_SUBSCRIPTION


def test_a_limit_worded_limit_reached_is_a_usage_limit(tmp_path: Path) -> None:
    out = _run(tmp_path, ["C", "B"], USED="C B", LIMIT_TEXT="Weekly limit reached \u2219 resets 9pm")
    assert out["marked"] == ["C", "B"] and out["deferral"]["code"] == "usage_limit", out


def test_a_wrapper_that_answers_on_the_second_ask_is_used(tmp_path: Path, monkeypatch: Any) -> None:
    (tmp_path / "run").mkdir()
    out = _run(tmp_path / "run", [], FLAKY="1", LISTED="B")
    assert out["state"] == "finished", out
    # One question about the wall asks twice when the first gets no answer.
    (tmp_path / "one").mkdir()
    (tmp_path / "one" / "agent.py").write_text(AGENT)
    (tmp_path / "one" / "wall.json").write_text(json.dumps({"FLAKY": "1", "LISTED": "B"}))
    monkeypatch.setattr(worker_cli, "WALLED_AGENT", (sys.executable, str(tmp_path / "one" / "agent.py")))
    assert worker_cli.walled().wall() == "subscription"
    assert (tmp_path / "one" / "probes.log").read_text().split() == ["probe", "probe"]


def test_a_wrapper_that_answers_neither_way_ends_the_sitting_to_be_taken_again_and_is_asked_again(
    tmp_path: Path, monkeypatch: Any
) -> None:
    out = _run(tmp_path, [], WRAPPER="broken")
    assert _calls(tmp_path) == [] and out["deferral"]["code"] == "worker_unavailable", out
    assert out["ending"] == "continue:m"  # taken again next tick, not held for SMD
    # Not kept as a verdict: the same worker asks again, and runs once the wrapper answers.
    (tmp_path / "probes.log").unlink()
    monkeypatch.setattr(worker_cli, "WALLED_AGENT", (sys.executable, str(tmp_path / "agent.py")))
    worker = worker_cli.walled()
    assert worker.wall() == "unknown" and worker.wall() == "unknown"
    (tmp_path / "wall.json").write_text(json.dumps({"LISTED": "B"}))
    assert worker.wall() == "subscription"
    assert len((tmp_path / "probes.log").read_text().split()) == 5  # twice, twice, then once


def test_a_credential_in_the_runs_output_is_held_for_smd_by_name(tmp_path: Path) -> None:
    out = _run(tmp_path, ["C", "B"], LEAK="1")
    assert out["seat_ending"] == "help_credential_in_output", out
    assert [c["argv"][2] for c in _calls(tmp_path)] == ["C"]  # one run; never retried on another account
