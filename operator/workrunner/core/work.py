"""Ctx.work on the runner's side: one whole agent run, paid through the same choke point as a model call.

The runner lays out the inputs (kept files, and folders a named source in the
Doorway gives as a path) in a fresh folder under the state directory, gives the
worker an empty out folder and the job's whole remaining room under its cap,
then keeps every file the run left in the out folder, and removes the folder.
A source's files are laid out as hard links, a copy only across devices: a
matter can be gigabytes, and a copy per run filled a small disk twice
(2026-12-06). The worker never writes its inputs: it reads them, and a walled
agent reads its own copy. The reply, with those
files as kept references, is settled in the calls table like a model reply:
a run that settled is replayed from there after a kill, never run again. The
job's help round is part of the request, so a step run again after a helper
cleared it is a new run.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import Any

from workrunner.core import kept, spend, store
from workrunner.core.runtime import CtxRefused, Runtime, StepRun
from workrunner.ports.errors import CostLimitReached
from workrunner.ports.model import ModelReply
from workrunner.ports.worker import WorkTask


def ctx_work(rt: Runtime, run: StepRun, call_key: str, brief: str, reads: list[Any], timeout_s: int) -> dict[str, Any]:
    # The job's help round rides in the request: a step a helper cleared asks a NEW run, never the settled
    # one whose ending sent it to help (a check that could not read its inputs replayed that failure after
    # each clearance, 2026-12-06), while a kill, which moves no round, still replays a run that settled.
    help_round = int(store.job(rt.store.conn, run.job_id)["help_round"])
    request = {"brief": brief, "reads": reads, "timeout_s": int(timeout_s), "round": help_round}

    def price() -> int:
        left = spend.room(rt, run)
        if left <= 0:
            run.limit_hit = run.limit_hit or "cap"
            raise CostLimitReached("cap")
        return left

    def call(idem_key: str, reserved: int) -> ModelReply:
        return _run(rt, run, idem_key, request, reserved)

    return spend.paid_call(rt, run, call_key, request, price=price, call=call)


def _folder(rt: Runtime, run: StepRun, idem_key: str) -> Path:
    tag = hashlib.sha256(idem_key.encode()).hexdigest()[:16]
    folder = rt.state_dir / "work" / str(run.job_id) / tag
    if folder.exists():
        shutil.rmtree(folder)  # a run cut short by a kill starts again from nothing
    (folder / "inputs").mkdir(parents=True)
    (folder / "out").mkdir()
    return folder


def _lay_out(rt: Runtime, run: StepRun, reads: list[Any], inputs: Path) -> None:
    for item in reads:
        if not isinstance(item, dict):
            raise CtxRefused("a work read is a kept-file reference or {source, query, as}")
        if "sha256" in item:
            target = _inside(inputs, str(item.get("name") or item["sha256"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(kept.read_kept(rt.state_dir, run.job_id, item))
            continue
        found = rt.ports.doorway.read(str(item["source"]), dict(item.get("query") or {}))
        source = Path(str(found["path"]))
        target = _inside(inputs, str(item.get("as") or item["source"]))
        if source.is_dir():
            shutil.copytree(source, target, copy_function=_link_or_copy)
        else:
            _link_or_copy(str(source), str(target))


def _link_or_copy(source: str, target: str) -> str:
    """The file at ``target`` as a hard link to ``source``, or a copy where a link cannot be made."""
    try:
        os.link(source, target, follow_symlinks=False)
    except OSError:
        shutil.copy2(source, target, follow_symlinks=False)  # another device, or links not allowed there
    return target


def _inside(folder: Path, name: str) -> Path:
    """A step-chosen name as a path under the inputs folder; one that could leave it is refused."""
    parts = Path(name).parts
    if not parts or Path(name).is_absolute() or ".." in parts:
        raise CtxRefused(f"a work input's name must stay inside its folder: {name!r}")
    return folder.joinpath(*parts)


def _run(rt: Runtime, run: StepRun, idem_key: str, request: dict[str, Any], reserved: int) -> ModelReply:
    folder = _folder(rt, run, idem_key)
    try:
        return _run_in(rt, run, idem_key, request, reserved, folder)
    finally:
        # Its files are kept, its reply is settled: the folder is a duplicate of the inputs from here on.
        shutil.rmtree(folder, ignore_errors=True)


def _run_in(
    rt: Runtime, run: StepRun, idem_key: str, request: dict[str, Any], reserved: int, folder: Path
) -> ModelReply:
    _lay_out(rt, run, list(request["reads"]), folder / "inputs")
    task: WorkTask = {
        "brief": str(request["brief"]),
        "inputs_dir": str(folder / "inputs"),
        "out_dir": str(folder / "out"),
        "limits": {"max_cost_micros": reserved, "timeout_s": int(request["timeout_s"])},
    }
    reply = rt.ports.worker.run(idem_key, task)
    # A run that came back is paid for and is settled whatever its files are: one that cannot be kept
    # is named in the reply for the kind to act on. Raising here lost three finished runs' replies and
    # left their reservations to read as a cost limit (2026-12-06).
    files, refused = [], []
    for path in sorted(p for p in (folder / "out").rglob("*") if p.is_file() and not p.is_symlink()):
        name = str(path.relative_to(folder / "out"))
        try:
            files.append(kept.keep_path(rt, run, name, path))
        except CtxRefused as exc:
            refused.append({"name": name, "size": path.stat().st_size, "why": str(exc)})
    wire = {**reply.to_wire(), "files": files, "files_refused": refused}
    return ModelReply(
        content=wire, cost_micros=int(reply.usage_micros), usage={"usage_micros": int(reply.usage_micros)}
    )
