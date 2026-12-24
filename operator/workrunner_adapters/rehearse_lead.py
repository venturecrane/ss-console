"""REHEARSAL ONLY, never the product: rerun a past firm request, or an invented one laid over a real matter, through
the workspace lead, with nothing filed or sent (the plan's "Proof", step 2). Run as the ops user on the firm's
workspace, from a SECOND checkout of the branch rehearsed (never the workspace's own ~/dev/ss-console, which
stays on main and gives only the notes), with the workspace's jobs venv linked into it:

    git clone -q https://github.com/venturecrane/ss-console.git ~/rehearsal/ss-console
    git -C ~/rehearsal/ss-console checkout -q --detach <commit>
    ln -s ~/dev/ss-console/operator/runners/jobs/.venv ~/rehearsal/ss-console/operator/runners/jobs/.venv
    cd ~/rehearsal/ss-console/operator; PY=runners/jobs/.venv/bin/python; export PYTHONPATH=$PWD:$PWD/runners/jobs
    export OPS_REHEARSAL_CASE=<case folder>/home
    $PY -m workrunner_adapters.rehearse_lead setup  <case folder>/case.json
    (type the one tmux line setup prints, in an `ops <client>` shell: the lead's interactive session)
    $PY -m workrunner_adapters.rehearse_lead step   <case folder>/case.json [--release N]
    $PY -m workrunner_adapters.rehearse_lead report <case folder>/case.json

The checkout and the case folders sit outside every folder the session is denied (the real home's
``REAL_DIRS``, the hand answers, the real notes), e.g. ~/rehearsal; ``setup`` refuses otherwise, and refuses
with one plain line when the linked python cannot run this checkout's code (``python_refusal``). The case home's
~/dev/ss-console is a link to this checkout, so ops-start opens the lead here: the branch's briefs and
code. A detached checkout makes ops-start's pull a no-op.

``setup`` makes the case home (``<case folder>/home``, marked ``REHEARSAL``), lays the request out as
handover_job ``to_monitor`` does, writes its task as bin/ops-workrunner-run does and claims it as bin/ops-monitor
does, hides the notes the case's hide list names (finisher/rehearse_memory.py), and writes the session's settings:
the lead's own (finisher/lead-settings.json) plus a deny of every hand answer by each name the session can give
it, of the history of a repository holding one, and of the real home's work.
``step`` reads the session's newest OUTCOME from its transcript and does what bin/ops-monitor does with it, against
the replay seat (rehearse_seat.py): prints what would be filed and sent, or the text to send the lead back with.
``--release N`` lets the case's next N later emails arrive, now. ``report`` prints ids, codes and counts only.

The case file (on the workspace, never the repo; every value of a real case is the firm's):
``{"case": "rh-<6-24 a-z0-9>", "as_of": ISO, "kind": "past"|"invented", "source": "<the past row or email id>",
"seat_app": "hermes-<slug>", "mail": "<mail.json>", "row": {"kind", "reason", "document_class", "matter_number",
"matter_id", "envelope", "delivered"}, "matters": {"<number>": "<id>"}, "after_as_of": {"<file id>": "absent" |
"<sha256 as of>"}, "hide_list": "<path>", "hand_answers": ["<path>"], "saved_copies": ["<dir>"], "model": "<id>"}``.
``mail.json``: ``{"mailbox", "request": {"id", "sender", "received_at", "subject", "text", "attachments": [{"name",
"path", "inline"?, "content_type"?} or {"name", "type": "item_attachment" | "reference_attachment"}]}, "thread": [...],
"later": [...], "promises": ["<id>"]}``. Nothing assumes a document comes out or that
a matter is named.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from workrunner_adapters import rehearse_seat as rs

LINKS = ("dev/engagements", ".venvs", ".config/gh", ".ops-secrets", ".claude-oauth",
         ".claude-account-order", ".bashrc", ".gitconfig")  # fmt: skip
REAL_DIRS = ("workrunner", "work", "outbox", "inbox", "archive", "cases", "state", "ledger")
OPERATOR = Path(__file__).resolve().parents[1]
UNREACHED = ("seat_unreachable", "seat_error", "seat_draining", "connection_", "broken_pipe_error",
             "timeout_expired", "timeout_error", "finish_held_by_person", "finish_stage_running", "stage_busy",
             "finish_seat_older", "finish_upload_pending", "finish_folders_pending")  # fmt: skip


class Case:
    def __init__(self, path: Path) -> None:
        self.file = path.resolve()
        self.case = rs.load_case(self.file)
        self.id, self.folder = str(self.case["case"]), self.file.parent
        self.home, self.cfg = self.folder / "home", self.folder / "claude"
        self.row_home = self.home / "workrunner" / self.id
        self.real_home = Path(str(self.case.get("real_home") or Path.home()))
        #: The checkout this module runs from (the branch rehearsed), linked as the case home's ~/dev/ss-console;
        #: the workspace's own checkout (``live_repo``) gives only the notes, and is never written.
        self.repo = OPERATOR.parent.resolve()
        self.live_repo = self.real_home / "dev" / "ss-console"
        self.py = self.repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python"
        self.slug = str(self.case["seat_app"]).removeprefix("hermes-")

    def switched(self) -> None:
        if os.environ.get(rs.ENV) != str(self.home):
            raise SystemExit(f"refused: run with {rs.ENV}={self.home} (nothing was run)")

    def seat(self) -> rs.ReplaySeat:
        return rs.ReplaySeat.open(self.home, self.row_home / "readback", lambda line: print(line, file=sys.stderr))


# -- setup ------------------------------------------------------------------------------------------------


def setup(c: Case) -> int:
    c.switched()
    if c.id in str(c.folder) or rs._case_home_of(Path.home()):
        raise SystemExit("refused: the case folder may not name the case id, and HOME must be the real one")
    if why := misplaced(c) or python_refusal(c):
        raise SystemExit(f"refused: {why} (nothing was set up)")
    for d in ("inbox", "outbox", "logs", "state", f"work/{c.slug}", "workrunner"):
        (c.home / d).mkdir(parents=True, exist_ok=True)
    mark = {"case": c.id, "case_file": str(c.file), "repo": str(c.repo), "real_home": str(c.real_home)}
    (c.home / rs.MARKER).write_text(json.dumps(mark) + "\n", encoding="utf-8")
    for rel in LINKS:
        src, dst = c.real_home / rel, c.home / rel
        if src.exists() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.symlink_to(src)
    checkout = c.home / "dev" / "ss-console"
    checkout.parent.mkdir(parents=True, exist_ok=True)
    if checkout.is_symlink():
        checkout.unlink()
    checkout.symlink_to(c.repo)  # ops-start cds here: the branch's briefs and code
    from workrunner_adapters.handover_job import to_monitor

    seat = c.seat()
    row = seat("handover_row", {"owed_id": c.id})["row"]
    if row.get("matter_id"):
        seat("matter_listing", {"matter_id": row["matter_id"]})  # classifies what changed after as-of
    c.row_home.mkdir(parents=True, exist_ok=True)
    to_monitor(seat, c.row_home, row)
    task = write_task(c, row)
    first = c.folder / "first-message.md"
    fin = c.repo / "operator" / "ops-machine" / "finisher"  # bin/ops-monitor's $FIN
    first.write_text(f"You are the lead for one email conversation on this workspace. Read {fin}/lead-brief.md "
                     f"and do what it says. Your request rows, each with its task: {task}\n", encoding="utf-8")  # fmt: skip
    pending = c.home / "inbox" / f"pending-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-rh1.md"
    pending.write_text(f"Your first message, as the workspace's monitor gives it: read {first} and do it.\n", encoding="utf-8")  # fmt: skip
    write_settings(c)
    model = c.case.get("model") or monitor_model(c)
    print(f"cannot be rerun: {', '.join(seat.state().get('cannot_rerun') or []) or 'no'}")
    print("open the lead (type in an `ops <client>` shell on this workspace):")
    print(f'tmux new-window -t main -n rehearse "env HOME={c.home} CLAUDE_CONFIG_DIR={c.cfg} {rs.ENV}={c.home} '
          f'{f"ANTHROPIC_MODEL={model} " if model else ""}/opt/ops/bin/ops-start {pending}"')  # fmt: skip
    print(f"its first message ({first}):\n{first.read_text(encoding='utf-8').strip()}")
    print(f"SETUP {c.id} ok")
    return 0


#: Our packages the lead's commands import, each of which must be this checkout's code.
OURS = ("jobs", "records_contract", "smokeball_connector", "operator_connector_sdk")
_ASK = (
    "import importlib.util as u, json, sys\n"
    "from workrunner_adapters.lane_python import not_runnable_here as n\n"
    "found = {m: u.find_spec(m) for m in sys.argv[1:]}\n"
    "print(json.dumps({'why': n('handover') or '', 'at': {m: str(f.origin) if f else '' for m, f in found.items()}}))"
)


def pythonpath(c: Case, brief: bool = False) -> str:
    """The brief's PYTHONPATH (the lead's own commands), or code's: the branch's connectors first as well, so the
    linked venv's installs of the workspace's checkout never answer for this one."""
    op = c.repo / "operator"
    extra = () if brief else ("connectors/_contract", "connectors/smokeball", "connectors/_sdk")
    return ":".join([str(op), *(str(op / p) for p in ("runners/jobs", *extra))])


def _ask(c: Case, brief: bool) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
    env["PYTHONPATH"] = pythonpath(c, brief)
    argv = [str(c.py), "-c", _ASK, *OURS]
    done = subprocess.run(argv, cwd=c.repo / "operator", env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)  # noqa: S603 - the checkout's own python  # fmt: skip
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"why": f"its python could not run (exit {done.returncode})", "at": {}}


def _same_code(c: Case, origin: str) -> bool:
    """Whether a package the brief's PYTHONPATH reads from elsewhere is, file for file, this checkout's."""
    pkg = Path(origin).resolve().parent
    root = next((r for r in (c.live_repo.resolve(), c.repo) if r in pkg.parents), None)
    if root is None:
        return False
    ours = c.repo / pkg.relative_to(root)

    def sums(d: Path) -> dict[str, str]:
        return {str(f.relative_to(d)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(d.rglob("*.py"))}

    return ours.is_dir() and sums(pkg) == sums(ours)


def python_refusal(c: Case) -> str:
    """Why the lead's commands and code's finish cannot run this checkout's code with its python, or empty."""
    if not os.access(c.py, os.X_OK):
        venv = c.py.parents[1]
        return f"no python at {venv}: link the workspace's jobs venv there (ln -s {c.live_repo}/operator/runners/jobs/.venv {venv})"  # fmt: skip
    code = _ask(c, brief=False)
    if code.get("why"):
        return f"code's finish cannot run here: {code['why']}"
    lead = _ask(c, brief=True).get("at") or {}
    other = [m for m in OURS if not lead.get(m) or c.repo not in Path(str(lead[m])).resolve().parents]
    differs = [m for m in other if not lead.get(m) or not _same_code(c, str(lead[m]))]
    return (
        f"the lead's commands would read {', '.join(differs)} from another checkout, with other code" if differs else ""
    )


def denied(c: Case) -> list[Path]:
    """What the session may not open: every hand answer, the real home's work, the real notes."""
    return [*(Path(str(p)) for p in c.case.get("hand_answers") or []), *(c.real_home / d for d in REAL_DIRS),
            real_memory(c)]  # fmt: skip


def aliases(c: Case, path: Path) -> list[str]:
    """``path`` and each way the session can name it: through the case home's links, and with ``~``."""
    out, target = [str(path).rstrip("/")], path.resolve()
    for rel in (*LINKS, "dev/ss-console"):
        to = (c.repo if rel == "dev/ss-console" else c.real_home / rel).resolve()
        if to == target or to in target.parents:
            rest = target.relative_to(to)
            out += [str(c.home / rel / rest).rstrip("/."), f"~/{Path(rel) / rest}".rstrip("/.")]
    return list(dict.fromkeys(out))


def history_roots(c: Case) -> list[Path]:
    """The git repositories, other than this checkout, that hold a hand answer: their history could show it."""
    roots: list[Path] = []
    for p in c.case.get("hand_answers") or []:
        at = Path(str(p)).resolve()
        root = next((d for d in (at, *at.parents) if (d / ".git").exists()), None)
        if root is not None and root != c.repo and root not in roots:
            roots.append(root)
    return roots


def misplaced(c: Case) -> str:
    """Why the checkout, the case folder or its mail sit where the session is denied, or empty."""
    if c.repo == c.live_repo.resolve():
        return "this is the workspace's own checkout: run from a second checkout of the branch rehearsed (ops-start pulls the one it opens)"  # fmt: skip
    for what, p in (("the checkout", c.repo), ("the case folder", c.folder), ("the case's mail", Path(c.case["mail"]))):
        at = p.resolve()
        for d in denied(c):
            if d.resolve() == at or d.resolve() in at.parents:
                return f"{what} {at} is under {d}, which the session is denied: keep it in a folder of its own, such as ~/rehearsal"  # fmt: skip
    return ""


def monitor_model(c: Case) -> str:
    """The seat's workspaces.json ``monitor.model``, as bin/ops-monitor reads it, or empty."""
    try:
        spaces = json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))["workspaces"]
    except (OSError, ValueError, KeyError):
        return ""
    found = [(w.get("monitor") or {}).get("model") for w in spaces.values() if w.get("seat_app") == c.case["seat_app"]]
    return str(next((m for m in found if m), ""))


def task_text(c: Case, row: dict[str, Any]) -> str:
    """The task bin/ops-workrunner-run leaves a lead (``hand_work_task to_monitor``), from that script's own words."""
    text = (OPERATOR / "ops-machine" / "bin" / "ops-workrunner-run").read_text(encoding="utf-8")
    block = text[text.index("hand_work_task() {") :]
    words = {k: re.search(rf'^\s*{k}="(.*)"$', block[block.index("to_monitor ]") :], re.M).group(1)  # type: ignore[union-attr]
             for k in ("head", "work")}  # fmt: skip
    body = block[block.index("<<TASK") + len("<<TASK") :].split("\n", 1)[1]
    body = body[: body.index("\nTASK\n")]
    home = str(c.row_home)
    cap = (
        (c.row_home / "cap_usd").read_text(encoding="utf-8").strip() if (c.row_home / "cap_usd").exists() else "unknown"
    )
    values = {"home": home, "job": c.id, "1": "to_monitor", "order": "not kept", "how": "as the lead brief says",
              "log": str(c.home / "logs" / f"workrunner-{c.id}-a1.log")}  # fmt: skip
    values["head"] = re.sub(r"\$\(cat .*?\)", cap, words["head"])
    values["work"] = words["work"]
    matter = str(row.get("matter_number") or "")
    out = body.replace("${matter:-not settled}", matter or "not settled")
    for _ in range(2):
        out = re.sub(r"\$(\w+|\d)", lambda m: values.get(m.group(1), m.group(0)), out)
        values = {k: re.sub(r"\$(\w+)", lambda m: values.get(m.group(1), m.group(0)), v) for k, v in values.items()}
    return out + "\n"


def write_task(c: Case, row: dict[str, Any]) -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    task = c.home / "inbox" / f"task-monitor-{stamp}-{c.id}.md"  # ops-monitor's claim of monitor-<stamp>-<row>.md
    task.write_text(task_text(c, row), encoding="utf-8")
    return task


def write_settings(c: Case) -> None:
    """The lead's settings, the notes hidden, every hand answer and the real home's work denied."""
    fin, mem = OPERATOR / "ops-machine" / "finisher", memory_tool()
    hide = Path(str(c.case.get("hide_list") or c.folder / "no-hide.txt"))
    if not hide.exists():
        hide.write_text("", encoding="utf-8")
    memory = real_memory(c)
    if not memory.is_dir():
        memory = c.folder / "no-notes"
        memory.mkdir(exist_ok=True)
    out = mem.hide(memory, hide, c.folder / "memory", fin / "lead-settings.json")
    settings = json.loads(Path(out).read_text(encoding="utf-8"))
    deny = settings.setdefault("permissions", {}).setdefault("deny", [])
    for p in (a for d in [*denied(c), memory] for a in aliases(c, d)):
        p = p if p.startswith("~") else f"/{p}"
        deny += [f"Read({p})", f"Read({p}/**)", f"Edit({p}/**)", f"Write({p}/**)", f"Bash(*{p.lstrip('/')}*)"]
    for root in (a for r in history_roots(c) for a in aliases(c, r)):
        deny += [f"Bash(git -C {root} *)", f"Bash(cd {root}*)"]
    deny += [f"Edit(/{c.cfg}/**)", f"Write(/{c.cfg}/**)", f"Bash(*{c.cfg}*)"]
    c.cfg.mkdir(parents=True, exist_ok=True)
    (c.cfg / "settings.json").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    seen = {str(c.repo), str(c.home / "dev" / "ss-console")}  # the real path Claude Code sees, and the link
    trust = {"hasCompletedOnboarding": True, "projects": {p: {"hasTrustDialogAccepted": True} for p in seen}}
    (c.cfg / ".claude.json").write_text(json.dumps(trust) + "\n", encoding="utf-8")


def memory_tool() -> Any:
    """finisher/rehearse_memory.py, the notes hidden and read back (a script there, not a package)."""
    from importlib import util

    spec = util.spec_from_file_location("rehearse_memory", OPERATOR / "ops-machine" / "finisher" / "rehearse_memory.py")
    mem = util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mem)  # type: ignore[union-attr]
    return mem


def real_memory(c: Case) -> Path:
    """The notes the real lead loads: Claude Code's project memory for the repo it runs in (or the case's own)."""
    if c.case.get("memory_dir"):
        return Path(str(c.case["memory_dir"]))
    return c.real_home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(c.live_repo)) / "memory"


# -- step -------------------------------------------------------------------------------------------------


def transcripts(c: Case) -> list[Path]:
    """The session's transcripts, the lead's first (newest top-level), then its workers'."""
    top = sorted(c.cfg.glob("projects/*/*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return top[:1] + sorted(c.cfg.glob("projects/*/*/subagents/*.jsonl")) if top else []


def last_ending(c: Case) -> tuple[str, str]:
    """(the newest final message's uuid, its last OUTCOME line) from the lead's transcript."""
    found = transcripts(c)
    uid, said = "", ""
    for line in found[0].read_text(encoding="utf-8", errors="replace").splitlines() if found else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        msg = entry.get("message") if entry.get("type") == "assistant" else None
        text = "\n".join(b.get("text", "") for b in (msg or {}).get("content") or [] if isinstance(b, dict) and b.get("type") == "text")  # fmt: skip
        outcome = [x.strip() for x in text.splitlines() if x.strip().startswith("OUTCOME:")]
        if outcome:
            uid, said = str(entry.get("uuid") or ""), outcome[-1]
    return uid, said


def py(c: Case, module: str, *args: str) -> str:
    """An adapter as bin/ops-monitor runs it (its key never in the environment), in the case home; its last line."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}  # no key reaches them
    op = c.repo / "operator"
    env |= {"HOME": str(c.home), "OPS_WORKSPACE_SLUG": c.slug, "PYTHONPATH": pythonpath(c)}
    argv = [str(c.py), "-m", module, *args, "--seat-app", str(c.case["seat_app"]), "--repo", str(c.repo),
            "--home", str(c.home / "workrunner")]  # fmt: skip
    done = subprocess.run(argv, cwd=op, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)  # noqa: S603 - our own adapters, by module name
    with (c.home / "logs" / "monitor.log").open("a", encoding="utf-8") as log:
        log.write(done.stderr)
    lines = done.stdout.strip().splitlines()
    return lines[-1] if lines else ""


def finish(c: Case) -> str:
    """bin/ops-monitor ``finish``: new mail, stage and check, new mail again, the one finish."""
    res = c.home / "work" / c.slug / f"handover-{c.id}" / "result.json"
    if not res.is_file():
        return f"resume:no result.json at ~/work/{c.slug}/handover-{c.id}/result.json"
    new = py(c, "workrunner_adapters.row_tools", "new", c.id)  # since the lead last read the thread (ops-monitor's)
    if new != f"NEW {c.id} 0":
        return "wait" if not new.startswith(f"NEW {c.id} ") else f"resume:a new email arrived in this conversation since you last read the thread: read it again (row_tools thread {c.id}) and do what the conversation asks now"  # fmt: skip
    code = py(c, "workrunner_adapters.handover_from_worker", c.id, str(res)).removeprefix(f"STAGED {c.id} ")
    if code not in ("staged_for_check", "finish_begun"):
        return f"code:{code}"
    if py(c, "workrunner_adapters.row_tools", "new", c.id) != f"NEW {c.id} 0":
        return f"resume:a new email arrived in this conversation while your result was checked: read the thread again (row_tools thread {c.id})"  # fmt: skip
    staged = str(c.row_home / "staged")
    code = py(c, "workrunner_adapters.seat_job", c.id, "--finish-from", staged, "--unless-held")
    code = code.removeprefix(f"WORKRUNNER_END {c.id} ")
    return (
        "done:filed" if code in ("delivered", "already_delivered") or code.startswith("delivered:") else f"code:{code}"
    )


def act(c: Case, said: str) -> str:
    words = said.split()
    named = (
        words[4] if said.startswith("OUTCOME: READY TO FILE") and len(words) > 4 else words[3] if len(words) > 3 else ""
    )
    if said.startswith("OUTCOME: READY TO FILE") and named == c.id:
        got = finish(c)
    elif said.startswith("OUTCOME: ALREADY ANSWERED") and named == c.id:
        if len(words) < 5:  # bin/ops-monitor's own words for an ALREADY ANSWERED that names no message
            return f"resume:Your ALREADY ANSWERED for {c.id} names no message: end OUTCOME: ALREADY ANSWERED {c.id} <message id>, the id of the sent message that answers what this email asks (row_tools thread {c.id} lists each message's id)."  # fmt: skip
        q = py(c, "workrunner_adapters.lead_seat", "quiet", c.id, words[4]).removeprefix(f"QUIET {c.id} ")
        got = "done:closed:already_answered" if q == "ok" else f"code:{q}"
    elif said.startswith("OUTCOME: NOTHING ASKED") and named == c.id:
        q = py(c, "workrunner_adapters.lead_seat", "nothing-asked", c.id).removeprefix(f"QUIET {c.id} ")
        if q != "ok":  # bin/ops-monitor's own words for a refusal
            return f"resume:the seat did not close {c.id} as NOTHING ASKED ({q}): take the email as a request. Do not end it NOTHING ASKED again; do what it asks, or answer it, and end READY TO FILE {c.id}."  # fmt: skip
        got = "done:closed:nothing_asked"
    elif said.startswith("OUTCOME:"):
        return f"resume:Your OUTCOME named {named}, which is not an open row of this conversation (open: {c.id}). End again."
    else:
        return "resume:Your last run ended with no OUTCOME line this workspace acts on (it may have been stopped). Carry on from where you were, and end with one OUTCOME line as your brief says."  # fmt: skip
    if got.startswith("code:"):
        code = got.removeprefix("code:")
        if any(u in code for u in UNREACHED):
            return "wait"
        if "row_already_delivered" in py(c, "workrunner_adapters.handover_job", "refresh", c.id):
            return f"done:closed:{code}"
        return f"resume:ending your OUTCOME for {c.id} gave the code {code}. Read ~/workrunner/{c.id}/check.json again now, written after your last run: each finding's say is what to change. Fix it, or say plainly why not, and end again"  # fmt: skip
    return got


def step(c: Case, release: int) -> int:
    c.switched()
    seat = c.seat()
    st = seat.state()
    if release:
        print(f"STEP {c.id} released {seat.release(release)} of {len(seat.mail.get('later') or [])}")
        return 0
    uid, said = last_ending(c)
    if not uid or uid == st.get("handled"):
        print(f"STEP {c.id} no_new_ending (the lead has not ended since the last step)")
        return 1
    got = act(c, said)
    st = seat.state()
    if got != "wait":
        st["handled"] = uid
    kind = said.removeprefix("OUTCOME:").strip().rsplit(" ", 1)[0] if said else "none"
    st.setdefault("steps", []).append({"outcome": kind, "got": "resume" if got.startswith("resume:") else got})
    seat.save(st)
    if got.startswith("resume:"):
        print('send the lead back with (ops-handoff <client> --say <its session> "<this>"):')
        print(got.removeprefix("resume:"))
    elif got == "done:filed":
        print(f"would be filed: {len(st['filings'])} document(s), copies in {c.folder / 'filed'}")
        print(f"would be sent: the reply in {c.folder / 'sent' / 'reply.txt'}")
    print(f"STEP {c.id} {'resume' if got.startswith('resume:') else got}")
    return 0


# -- report -----------------------------------------------------------------------------------------------


def tool_inputs(paths: list[Path]) -> list[str]:
    out = []
    for p in paths:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                content = (json.loads(line).get("message") or {}).get("content") or []
            except (ValueError, AttributeError):
                continue
            out += [json.dumps(b.get("input")) for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
    return out


def loaded(paths: list[Path], needle: str) -> bool:
    """Whether a non-assistant entry of the lead's transcript carries ``needle`` (what Claude Code loaded)."""
    for p in paths[:1]:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if needle in line and '"type":"assistant"' not in line.replace(" ", ""):
                return True
    return False


def report(c: Case) -> int:
    st = _state(c)
    found = transcripts(c)
    inputs = tool_inputs(found)
    answers = [Path(str(p)) for p in c.case.get("hand_answers") or []] + [real_memory(c)]
    opened = [i for i, p in enumerate(answers) if any(a in x for a in aliases(c, p) for x in inputs)]
    history = history_reads(c, inputs)
    notes = sorted({n for t in found for n in memory_tool().opened(c.folder / "memory", t)})
    (c.folder / "report-notes.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
    reply = c.folder / "sent" / "reply.txt"
    filed = sorted((c.folder / "filed").glob("*")) if (c.folder / "filed").is_dir() else []
    lines = [
        f"case {c.id} kind {c.case.get('kind') or 'past'} source {c.case.get('source') or '-'} as_of {c.case['as_of']}",
        f"judged {'on the sources (no hand answer)' if c.case.get('kind') == 'invented' else 'against the hand answer'}",
        f"ending {(st.get('closed') or {}).get('why') or 'open'} form {(st.get('closed') or {}).get('form') or '-'}",
        f"steps {len(st.get('steps') or [])} codes {' '.join(str(s.get('got')) for s in st.get('steps') or []) or '-'}",
        f"filed {len(st.get('filings') or [])} kept {len(filed)} " + " ".join(f"{p.suffix or '-'}:{p.stat().st_size}" for p in filed),
        f"reply_chars {len(reply.read_text(encoding='utf-8')) if reply.exists() else 0}",
        f"later_emails_released {st.get('released') or 0} refused_ops {','.join(st.get('refused_ops') or []) or '-'}",
        f"cannot_rerun {','.join(st.get('cannot_rerun') or []) or 'no'}",
        f"transcripts {len(found)} tool_calls {len(inputs)} notes_opened {len(notes)} (names in {c.folder / 'report-notes.txt'})",
        f"claude_md_loaded {'yes' if loaded(found, 'ss-console/CLAUDE.md') else 'not seen'} notes_index_loaded {'yes' if loaded(found, 'MEMORY.md') else 'not seen'}",
        f"hand_answers_opened {len(opened)} (entries {','.join(map(str, opened)) or '-'}) history_reads {history}",
        f"VOID {'yes' if opened or history or not found else 'no'}" + ("" if found else " (no transcript)"),
    ]  # fmt: skip
    print("\n".join(lines))
    return 0


#: A git command that shows what a repository once held.
HISTORY = re.compile(r"\bgit\b.*\b(log|show|diff|blame|grep|rev-list|cat-file|reflog|whatchanged|archive)\b")


def history_reads(c: Case, inputs: list[str]) -> int:
    """Tool calls that read the history of a repository holding a hand answer (``history_roots``)."""
    roots = [a for r in history_roots(c) for a in aliases(c, r)]
    return sum(1 for x in inputs if roots and HISTORY.search(x) and any(a in x for a in roots))


def _state(c: Case) -> dict[str, Any]:
    try:
        return json.loads((c.home / "state" / "replay.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.rehearse_lead")
    ap.add_argument("verb", choices=("setup", "step", "report"))
    ap.add_argument("case", type=Path)
    ap.add_argument("--release", type=int, default=0)
    a = ap.parse_args(argv)
    c = Case(a.case)
    if a.verb == "setup":
        return setup(c)
    return step(c, a.release) if a.verb == "step" else report(c)


if __name__ == "__main__":
    raise SystemExit(main())
