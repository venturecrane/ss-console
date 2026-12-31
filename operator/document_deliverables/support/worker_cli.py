"""The Worker port over an agent program run once per task in print mode: a whole job, tools on, fenced.

Default command (each flag read from ``claude --help``; no prompt is run on a
machine that holds no client papers):

- ``-p`` with the task on stdin, ``--output-format json`` for the result and
  its reported cost, ``--max-budget-usd`` from the run's own spending bound (``budget_usd``).
- ``--tools Read,Glob,Grep,Write,Edit,Bash``: the only built-in tools that exist
  for the run; no web tools, no agents.
- ``--allowedTools``: what runs without asking. Read, Glob and Grep; Write and
  Edit only under the out folder; Bash for the readers in ``BASH_PLAIN`` and,
  through the no-network runner ``offline`` beside this file, ``BASH_OFFLINE``.
- ``--permission-mode dontAsk`` and ``--permission-prompts none``: anything not
  allowed above is refused at once, never waits for a person.
- ``--restricted``: no user, project or local settings (so no hooks and no
  wider allow-list from them), file tools confined to the working folders.
- ``--add-dir <inputs> <out>``, the working folder a fresh scratch folder.
- ``--strict-mcp-config`` with no config: no MCP server. ``--no-session-persistence``.

``WalledWorker``: on a client workspace the agent runs the way the finisher
does, through ``sudo -n /opt/ops/bin/workrunner-agent`` (ops-machine/bin): as
the unix user ``finisher``, with the finisher's proven flags (print mode,
``--permission-mode default`` with path-scoped allow-lists, the finisher's
settings), under the wrapper's own wall clock and turn cap. Which credential it
runs on is the installed wrapper's, read from ``--accounts``
(``WallAccounts.probe_wall``):

- a client workspace (the Captain, 2026-12-11: "yes, move the workspace to API
  billing"): the wrapper answers with its metered usage line, so the run is
  ``metered``: the runner reserves from the job's cap, passes the run's own
  spending bound as a dollar budget (``metered_walled_command``, at most
  ``WALLED_MAX_USD``), the wrapper runs the agent on the client's own key under
  ``--max-budget-usd`` and the run's reported cost is counted;
- a Machine with no client key: SMD's Claude subscription (one of the
  Machine's lettered accounts, named on the command line; the wrapper hands the
  agent that account's token and never an API key), bounded by the clock, the
  turns and the account's usage limit, never by dollars: its runs are
  ``metered = False`` and the runner settles them at 0 (document_deliverables/runs/ports/
  worker.py). With no account the wrapper holds a token for, nothing is started
  and the reply is ``no_subscription``. That wrapper runs as root, which this process cannot
kill, so its own wall clock is the one that ends a run; this side waits
``WALLED_GRACE_S`` longer.

The command comes from one injectable builder (``default_command`` or a fixed
command line), or ``WalledWorker``'s ``walled_command``. A run past its time
limit is killed with its whole process group. Error codes: ``timeout``,
``budget``, ``no_output``, ``bad_exit``, ``usage_limit``, ``no_subscription``.
Files are what the run left in the out folder; the runner keeps them.

Given the Machine's accounts (accounts.py), a run that ends ``usage_limit`` marks its account used up
and goes on on the next one from what it had written (its out folder kept, its brief told so: RESUME_NOTE,
2026-12-11; it was emptied before), inside this one ``run``: the frame sees one
reply, so its never-run-twice rule is untouched. The reply's usage is every try's. When every
account is used up the reply is ``usage_limit``. An account the walled wrapper holds no token for (taken
away since the list was read) is passed over unmarked; when that is every account tried, the reply is
``no_subscription``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

from workspace_broker.model_call import KEY_ENV
from document_deliverables.runs.ports.worker import RESUME_NOTE, WorkerReply, WorkTask
from document_deliverables.support.accounts import METERED, SUBSCRIPTION, UNKNOWN, Accounts, WallAccounts

#: The paid route (the worker port the paid route builds its agent from):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

Builder = Callable[[WorkTask], list[str]]
PROGRAM = ("claude", "-p")
WALLED_AGENT = ("sudo", "-n", "/opt/ops/bin/workrunner-agent")
WALLED_GRACE_S = 180
#: The pre-subscription wrapper's own ceiling on the budget it is given (``metered_walled_command``).
WALLED_MAX_USD = 50.0
#: The least time left in which an agent run is started: 20 minutes, the shortest real run measured on
#: real matters on 2026-12-06 (a check took 1,092 s, a draft 1,505 s or longer), rounded up. Less than
#: that, the run would be cut before it could finish and its spend would buy nothing.
MIN_RUN_S = 1200
TOOLS = "Read,Glob,Grep,Write,Edit,Bash"
#: What the agent program answers when its account has no usage left.
USAGE_LIMIT = re.compile(r"hit your [a-z0-9 -]*limit|usage limit|limit reached", re.IGNORECASE)
#: What the agent program answers when the account's own credential does not work (a token revoked, expired
#: or mistyped): that account is passed over, never marked used up, and never the job's answer.
ACCOUNT_REFUSED = re.compile(
    r"authentication_error|invalid (api |x-api-)?key|invalid bearer|oauth|/login|token (has )?expired"
    r"|unauthori[sz]ed|\b401\b",
    re.IGNORECASE,
)
#: The walled wrapper's own first word when the run's output held a credential: nothing was copied back.
CREDENTIAL_IN_OUTPUT = "CREDENTIAL_IN_OUTPUT"
#: What a wrapper that takes a run's model answers to ``--takes-model`` (bin/workrunner-agent).
TAKES_MODEL = "TAKES_MODEL"
#: The walled wrapper's own first word when it refused for want of the account's token (exit 2, nothing run).
NO_SUBSCRIPTION = "NO_SUBSCRIPTION"
#: The no-network runner: a fixed script that runs one of ``BASH_OFFLINE`` in a new user and network
#: namespace with loopback only. Not ``unshare -rn`` itself: the agent program refuses every command that
#: starts with ``unshare``, whatever the allow-list says (measured on a real matter, 2026-12-06).
OFFLINE = str(Path(__file__).resolve().parent / "offline")
#: The same script as the walled agent sees it: the image's root-owned copy (ops-machine/Dockerfile), which
#: the ``finisher`` user may run and not change.
WALLED_OFFLINE = "/opt/ops/finisher/offline"
#: Programs that read and cannot start another program: allowed as they are.
BASH_PLAIN = ("cd", "ls", "cat", "head", "tail", "wc", "grep", "file", "diff", "pdftotext", "pdfinfo")
#: Programs that can start another (python3, find -exec, sed's e command, sort --compress-program) or
#: unpack archives: allowed ONLY through the no-network runner, so nothing they start reaches a network.
#: The runner's own case list is the same five (the fence test compares all three lists).
BASH_OFFLINE = ("python3", "find", "sed", "sort", "unzip")


def how_to(offline: str = OFFLINE) -> str:
    """What the agent is told about the fence, once, whichever command runs it (the run's first lines
    matter: the first real runs refused every compound command and the agents could not open a Word file)."""
    return (
        "\nHOW TO WORK HERE. Bash runs only these programs: " + ", ".join(BASH_PLAIN)
        + "; and " + ", ".join(BASH_OFFLINE) + f" ONLY as `{offline} <program> ...` (no network). "
        f"Read a Word file with `{offline} python3` and python-docx (`import docx; docx.Document(path)`), or "
        f"`{offline} unzip -p <file.docx> word/document.xml`. Read a PDF with `pdftotext -layout <file.pdf> -` "
        f"(to the screen). Write only into your out folder: with the Write tool, or with a `{offline} python3` "
        "script that writes there (that is how a Word file is built). Run no for or while loop in Bash (loops "
        "are refused): put the loop in a python3 script. No other program runs.\n"
    )  # fmt: skip


def bash_rules(offline: str = OFFLINE) -> list[str]:
    """The Bash allow-list every command runs under: the walled wrapper holds the same list (its test checks)."""
    plain = [f"Bash({program} *)" for program in BASH_PLAIN]
    return plain + [f"Bash({offline} {program} *)" for program in BASH_OFFLINE]


#: The credentials that bill a metered key: never in an unmetered run's environment. The API key's name has its
#: one home in the broker's model call (stdlib only, in this tree on every workspace).
METERED_KEYS = (KEY_ENV, "ANTHROPIC_AUTH_TOKEN")


def unmetered_env(env: dict[str, str] | None) -> dict[str, str]:
    """``env`` (the caller's own when None) without a metered key: the agent can only run on the subscription."""
    return {k: v for k, v in (os.environ if env is None else env).items() if k not in METERED_KEYS}


def budget_usd(task: WorkTask, most: float | None = None) -> float:
    """The dollar budget every command that takes one is given: the run's own spending bound
    (``limits.budget_micros``, the step's ceiling), never the runner's reservation, which is 0 for an unmetered
    worker. A task from before the bound existed carries only the reservation. ``most``: a wrapper's ceiling."""
    limits = task["limits"]
    budget = max(int(limits.get("budget_micros", limits["max_cost_micros"])), 0) / 1_000_000
    return min(budget, most) if most is not None else budget


def default_command(task: WorkTask) -> list[str]:
    """The agent as the caller's own user. Write and Edit are fenced to the out folder; what an allowed
    program writes is fenced only by the unix user, so a client run uses ``WalledWorker``."""
    out = task["out_dir"]
    allowed = ["Read", "Glob", "Grep", f"Write(/{out}/**)", f"Edit(/{out}/**)", *bash_rules()]
    budget = budget_usd(task)
    return [
        *PROGRAM,
        "--output-format",
        "json",
        "--max-budget-usd",
        f"{budget:.2f}",
        "--tools",
        TOOLS,
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--restricted",
        "--strict-mcp-config",
        "--no-session-persistence",
        *named_model(task),
        "--allowedTools",
        *allowed,
        "--add-dir",
        task["inputs_dir"],
        out,
    ]


def named_model(task: WorkTask) -> list[str]:
    """``--model <name>`` when the task names the model its run is on (documents/models.py), else nothing: the
    program's own choice, as every run before 2026-12-11."""
    model = task.get("model")
    return ["--model", str(model)] if model else []


def _walled_model(task: WorkTask) -> list[str]:
    """The wrapper's optional fifth argument: the model, when the task names one (bin/workrunner-agent)."""
    model = task.get("model")
    return [str(model)] if model else []


def metered_walled_command(task: WorkTask) -> list[str]:
    """The command line of the metered wrapper: the agent on the client's own key, under the run's dollar
    budget. A client workspace's wrapper answers this way (2026-12-11: it reads the key itself, as root); so
    did every wrapper before 2026-12-07 (the key handed through sudo)."""
    budget = budget_usd(task, WALLED_MAX_USD)
    timeout = str(task["limits"]["timeout_s"])
    return [*WALLED_AGENT, task["inputs_dir"], task["out_dir"], f"{budget:.2f}", timeout, *_walled_model(task)]


def walled_command(task: WorkTask, account: str) -> list[str]:
    """The agent as the finisher user on subscription ``account``, through the root wrapper that copies
    its folders in and out. No dollar budget: the run is bounded by its wall clock, its turn cap and the
    account's usage limit."""
    timeout = str(task["limits"]["timeout_s"])
    return [*WALLED_AGENT, task["inputs_dir"], task["out_dir"], account, timeout, *_walled_model(task)]


#: Written in a brief where a result file's path goes: the prompt puts the run's own out folder there, so the
#: brief names the exact path the fence allows a write to (``Write(<out>/**)``). The walled wrapper then
#: rewrites that folder to its copy, as it does every mention of it.
OUT_DIR = "{out_dir}"


def prompt(task: WorkTask, offline: str = OFFLINE) -> str:
    brief = task["brief"].replace(OUT_DIR, task["out_dir"].rstrip("/"))
    return (
        f"{brief}\n\nYour inputs folder: {task['inputs_dir']}\n"
        f"Your out folder (write only here): {task['out_dir']}\n{how_to(offline)}"
    )


def _files(out_dir: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(p for p in out_dir.rglob("*") if p.is_file()):
        data = path.read_bytes()
        out.append(
            {"name": str(path.relative_to(out_dir)), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        )
    return out


def _usage(report: dict[str, Any]) -> int | None:
    """What the run said it cost, in micros; None when it said nothing usable. Every way a run loses its cost
    report (killed at its time, crashed before printing, its output withheld, a report with no cost in it)
    comes here, so a lost report is never read as $0 (core/work.py settles it at the run's budget)."""
    value = report.get("total_cost_usd")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        dollars = float(value)
    except ValueError:
        return None
    return int(round(dollars * 1_000_000)) if math.isfinite(dollars) and dollars >= 0 else None


def _report(stdout: str) -> dict[str, Any]:
    """The program's JSON result: its last JSON object line, or {} when it printed none."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return {}


class CliWorker:
    def __init__(
        self,
        command: str | None = None,
        *,
        builder: Builder = default_command,
        grace_s: int = 0,
        accounts: Accounts | None = None,
        offline: str = OFFLINE,
        deadline: float | None = None,
    ) -> None:
        # With a command given, it is run as written; the task's folders reach it in the prompt.
        self.command: list[str] | None = shlex.split(command) if command else None
        self.builder = builder
        self.grace_s = grace_s
        self.accounts = accounts
        self.offline = offline  # the no-network runner's path as the agent sees it
        #: A monotonic time no run may outlive (the claim's wall, less the time to deliver), or None.
        self.deadline = deadline

    @property
    def metered(self) -> bool:
        """Whether its runs bill a metered key. Off a client workspace the default agent runs on the Claude
        subscription it is logged in to, with no API key in its environment (``unmetered_env``), so its runs
        are settled at 0 metered and the ledger never records their notional dollars as spent (2026-12-10). On
        a client workspace the claude shim puts every run code starts on the firm's own key whatever this
        environment holds, so every replay and rehearsal tool refuses to build one there (paid_guard.py). A
        command given as written may bill anything: counted metered."""
        return self.command is not None

    def argv(self, task: WorkTask, account: str | None = None) -> Sequence[str]:
        """The command line: given an account, the shim pins it through the environment (``Accounts.env``)."""
        return self.command if self.command is not None else self.builder(task)

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        held = self._held_to_deadline(task)
        if held is None:
            # Too little time left for a run that could finish: nothing is started and nothing spent.
            return WorkerReply(ok=False, files=[], result={}, usage_micros=0, error_code="no_time_left")
        task = held
        if self.accounts is None:
            return self._once(task, None)[0]
        tried: list[str] = []
        tokenless = 0
        spent: int | None = 0
        while (account := self.accounts.next(tried)) is not None:
            reply, said = self._once(task, account)
            # One run of the loop with no cost report leaves the whole run's cost unknown.
            spent = None if spent is None or reply.usage_micros is None else spent + reply.usage_micros
            tried.append(account)
            if reply.error_code == "no_subscription" or (
                reply.error_code == "bad_exit" and ACCOUNT_REFUSED.search(said)
            ):
                # No token for it now, or one that does not work: passed over, not marked used up.
                tokenless += 1
                _empty(Path(task["out_dir"]))
                continue
            if reply.error_code != "usage_limit":
                return WorkerReply(reply.ok, reply.files, reply.result, spent, reply.error_code)
            self.accounts.mark(account, said)
            task = _resumed(task)  # the next account goes on from what this one wrote (core/resume.py)
        # Every account is used up (or none was free to start on), or none had a token: nothing was made.
        code = "no_subscription" if tried and tokenless == len(tried) else "usage_limit"
        return WorkerReply(ok=False, files=[], result={}, usage_micros=spent, error_code=code)

    def _held_to_deadline(self, task: WorkTask) -> WorkTask | None:
        """The task with its timeout cut to the time left, or None when less than MIN_RUN_S is left.

        Here and not in the kind: the runner keeps each run under the timeout the kind asked for, so a
        settled run replays the same. The agent enforces the cut timeout itself (it runs as root, out of
        reach of the driver's process-group kill), so no run outlives the wall.
        """
        if self.deadline is None:
            return task
        left = int(self.deadline - time.monotonic())
        if left < MIN_RUN_S:
            return None
        if left >= task["limits"]["timeout_s"]:
            return task
        return cast(WorkTask, {**task, "limits": {**task["limits"], "timeout_s": left}})

    def _once(self, task: WorkTask, account: str | None) -> tuple[WorkerReply, str]:
        """One run of the program: its reply, and what it said (the limit message, when it hit one)."""
        wait = task["limits"]["timeout_s"] + self.grace_s
        env = self.accounts.env(account) if self.accounts is not None and account is not None else None
        if not self.metered:
            env = unmetered_env(env)
        with tempfile.TemporaryDirectory(prefix="work-scratch-") as scratch:
            code, stdout = _execute(self.argv(task, account), prompt(task, self.offline), scratch, wait, env)
        report = _report(stdout)
        usage = _usage(report)
        files = _files(Path(task["out_dir"]))
        if code == 2 and stdout.strip().startswith(NO_SUBSCRIPTION):
            error: str | None = "no_subscription"
            usage = 0  # the wrapper found no login and started nothing: nothing was spent
        elif code == 4 and stdout.strip().startswith(CREDENTIAL_IN_OUTPUT):
            error = "credential_in_output"  # nothing came back; the job is held for SMD
        else:
            error = _error(code, report, files)
        result = {k: report[k] for k in ("subtype", "num_turns", "duration_ms") if k in report}
        result["refused"] = refusals(report, task["out_dir"])
        reply = WorkerReply(ok=error is None, files=files, result=result, usage_micros=usage, error_code=error)
        return reply, str(report.get("result") or "")


#: What a refused command was made of, beside its program: what the fence most often trips on.
SHAPES = (("pipe", "|"), ("and", "&&"), ("then", ";"), ("redirect", ">"), ("heredoc", "<<"), ("subshell", "$("))


def refusals(report: dict[str, Any], out_dir: str) -> list[str]:
    """Each tool call the fence refused, as a code: the tool, a command's program and what it was made of,
    and for a Write or Edit whether its path was inside the out folder (``Write:in_out``, ``Write:outside``).

    Never a path or an argument: a job that ended with nothing made must say what it was refused (three
    real matters ended in under a minute and nothing recorded why, 2026-12-06), in codes a report may carry.
    A ``;`` or ``>`` inside quotes counts as a shape too: an over-count, kept for its simplicity.
    """
    out = []
    for denied in report.get("permission_denials") or []:
        if not isinstance(denied, dict):
            continue
        tool = str(denied.get("tool_name") or "tool")
        raw = denied.get("tool_input")
        given: dict[str, Any] = raw if isinstance(raw, dict) else {}
        if tool in ("Write", "Edit"):
            out.append(f"{tool}:{'in_out' if _inside(str(given.get('file_path') or ''), out_dir) else 'outside'}")
            continue
        command = str(given.get("command") or "") if tool == "Bash" else ""
        words = command.split()
        # The runner script, or a bare unshare, is named with the program it was asked to run.
        first = words[0] if words else ""
        if first == "unshare":
            program = " ".join(words[:3])
        elif first.endswith("/offline"):
            program = " ".join(words[:2])
        else:
            program = first
        made_of = [name for name, mark in SHAPES if mark in command]
        named = " ".join(w.rsplit("/", 1)[-1] for w in program.split())
        out.append(":".join([tool, named, *made_of]).rstrip(":")[:80])
    return out


def _inside(path: str, folder: str) -> bool:
    if not path or not folder:
        return False
    return Path(os.path.normpath(path)).is_relative_to(Path(os.path.normpath(folder)))


class WalledWorker(CliWorker):
    """The walled agent, run the way the installed wrapper runs it.

    The installed wrapper is asked once, at the first question about a run and never when the worker is
    made (``WallAccounts.probe_wall``):

    - the metered wrapper: a client workspace's (since 2026-12-11), or an image's from before 2026-12-07.
      The agent runs on the client's own key, metered: the runner reserves from the job's cap and the run
      is given a dollar budget and its cost counted, with one line in the run's log saying so;
    - the subscription wrapper (a Machine with no client key): the agent runs on the Machine's
      subscription accounts and on nothing else. Its runs bill no metered key (``metered`` is False: the
      runner reserves nothing and settles each at 0). With no account it holds a token for, nothing is
      started and the reply is ``no_subscription``: the job waits on SMD, never a fall-back to a key;
    - neither answered, twice: nothing is started (``worker_unavailable``); the sitting ends to be taken
      again, and the next run asks again.

    An account whose token does not work is passed over unmarked, as one with no token is; a run whose
    output held a credential comes back ``credential_in_output`` with nothing copied back.
    """

    def __init__(self, *, accounts: Accounts | None = None, deadline: float | None = None) -> None:
        super().__init__(grace_s=WALLED_GRACE_S, accounts=accounts, offline=WALLED_OFFLINE, deadline=deadline)
        self._wall: str | None = SUBSCRIPTION if accounts is not None else None
        self._takes_model: bool | None = None

    def proven(self) -> bool:
        """Whether this image's wall passed its canary (the wrapper's ``--canary-passed``); no answer is no."""
        try:
            said = subprocess.run([*WALLED_AGENT, "--canary-passed"], capture_output=True, timeout=60, check=False)  # noqa: S603 - the root wrapper through its one sudo rule; no shell
        except (OSError, subprocess.TimeoutExpired):
            return False
        return said.returncode == 0

    def takes_model(self) -> bool:
        """Whether the installed wrapper takes a run's model (its fifth argument): asked once. The runner's code
        comes from main's checkout and the wrapper from the image, so a wrapper older than the model setting
        is given no model rather than refused (its run is on the program's own choice, as before)."""
        if self._takes_model is None:
            try:
                said = subprocess.run(  # noqa: S603 - the root wrapper through its one sudo rule; no shell
                    [*WALLED_AGENT, "--takes-model"], capture_output=True, text=True, timeout=60, check=False
                )
                self._takes_model = said.returncode == 0 and TAKES_MODEL in said.stdout
            except (OSError, subprocess.TimeoutExpired):
                return False  # not kept: the next run asks again
        return self._takes_model

    def wall(self) -> str:
        """What the installed wrapper is: asked once, and once more when it gives no answer. A wrapper that
        answers neither way is not kept as a verdict: the next question asks again."""
        if self._wall is not None:
            return self._wall
        for _ in range(2):
            wall, accounts = WallAccounts.probe_wall(WALLED_AGENT)
            if wall != UNKNOWN:
                break
        if wall == UNKNOWN:
            return UNKNOWN
        self._wall, self.accounts = wall, accounts
        if wall == METERED:
            print(
                "workrunner-agent: the metered wrapper: the agent runs on the firm's own key, under a dollar budget from "
                "the job's cap",
                file=sys.stderr,
            )
        return wall

    @property
    def metered(self) -> bool:  # type: ignore[override]
        """Whether its runs bill a metered key: on the metered wrapper (a client workspace's)."""
        return self.wall() == METERED

    def argv(self, task: WorkTask, account: str | None = None) -> Sequence[str]:
        if task.get("model") and not self.takes_model():
            task = cast(WorkTask, {k: v for k, v in task.items() if k != "model"})
        if account is not None:
            return walled_command(task, account)
        if self.wall() == METERED:
            return metered_walled_command(task)
        raise ValueError("a walled run on the subscription is always on a named account")

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        wall = self.wall()
        if wall == METERED:
            return super().run(idem_key, task)  # no accounts: one run, as the wrapper always ran it
        if wall == UNKNOWN:
            # The wrapper gave no answer twice (sudo, a timeout): nothing is started, and the sitting ends to
            # be taken again, not held for SMD (``worker_unavailable``).
            return WorkerReply(ok=False, files=[], result={}, usage_micros=0, error_code="worker_unavailable")
        if self.accounts is None:
            # No account the wrapper holds a token for: nothing is started, nothing is spent, and the job
            # waits on SMD. Never a fall-back to the client's metered key.
            return WorkerReply(ok=False, files=[], result={}, usage_micros=0, error_code="no_subscription")
        return super().run(idem_key, task)


def walled(deadline: float | None = None, accounts: Accounts | None = None) -> WalledWorker:
    """The worker a client workspace runs: the walled agent on the credential its installed wrapper names
    (the client's own key on a client workspace), waited on past its own wall clock, each run held to the
    time left before ``deadline``."""
    return WalledWorker(accounts=accounts, deadline=deadline)


def _error(code: int | None, report: dict[str, Any], files: list[dict[str, Any]]) -> str | None:
    if code is None or code in (124, 137):
        return "timeout"
    if "budget" in str(report.get("subtype", "")):
        return "budget"
    if code != 0 or report.get("is_error"):
        # The account the agent runs on is out of usage: not a fault of the job (all three real matters
        # ended this way at once, 2026-12-06), so it has its own code.
        return "usage_limit" if USAGE_LIMIT.search(str(report.get("result") or "")) else "bad_exit"
    return None if files else "no_output"


def _resumed(task: WorkTask) -> WorkTask:
    """The task for the next account after a usage limit: as it was, with RESUME_NOTE after its brief when the
    run left work in its out folder (said once, however many accounts it goes through)."""
    out = Path(task["out_dir"])
    if RESUME_NOTE in task["brief"] or not any(p.is_file() for p in out.rglob("*")):
        return task
    return cast(WorkTask, {**task, "brief": f"{task['brief'].rstrip()}\n\n{RESUME_NOTE}\n"})


def _empty(folder: Path) -> None:
    for path in folder.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def _execute(
    argv: Sequence[str], stdin: str, cwd: str, timeout_s: int, env: dict[str, str] | None = None
) -> tuple[int | None, str]:
    """(exit code, stdout); exit code None when the time limit killed the whole process group."""
    proc = subprocess.Popen(  # noqa: S603 - argv is the operator's --worker-cmd or default_command; no shell
        list(argv),
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        start_new_session=True,  # its own process group, so a kill reaches every child it started
    )
    try:
        stdout, _ = proc.communicate(stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except PermissionError:
            pass  # a root wrapper is not ours to kill: its own wall clock ends it, and we wait for that
        proc.communicate()
        return None, ""
    return proc.returncode, stdout
