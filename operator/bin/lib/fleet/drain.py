"""Pausing a running task for a release, the fleet side (operator/fleet/drain-work-kinds.yaml).

The busy gate (busy.py) used to have one answer to a running task: wait, and
skip the seat when the wait ran out. A seat with a drafting task always running
never took a fix. A release may now ask the seat to PAUSE that task at its next
safe point, deploy, and let it resume on the new boot, but only when nothing is
lost by it:

* PROBE FIRST. The seat is asked to pause only when EVERY reason it is busy is
  a running task of a kind of work listed in drain-work-kinds.yaml whose fingerprint the
  release's target bundle names (:func:`drain_for`). Any other reason (a turn
  answering an email, a pending notice, a cron window, a task of an unlisted
  kind of work, a store that could not be read) and the release waits as before, with
  nothing paused: a drafting task is never paused under a chronology that will
  hold the release anyway.
* THE FINGERPRINT RULE. A task pauses for a release only when the release does
  not change that kind of task's own code. The marker's ``drain`` value is
  ``{"<kind>": "<target fingerprint>"}`` from the target bundle's manifest
  (``work_kind_fingerprints``, written by scripts/ci-publish-bundle.sh); the seat
  compares it with its own and pauses only on equality. A seat on an image
  older than this ignores the key and the release waits as before.
* A PAUSED TASK IS IDLE ONLY FOR A MATCHING TARGET (:func:`paused_reasons`).
  The seat reports each paused task (``paused_for_release``: task id, kind of work, the
  fingerprint it paused under). A later release whose target fingerprint for
  that kind of work differs would resume it on changed code, so it reads BUSY. That
  closes the hole where one tick pauses a task and dies, and the next tick,
  with other kind code, replaces the marker, sees no child and deploys.

No clock of its own and no kill: the gate's usual wait is the bound, and at the
bound the seat is skipped as waiting_idle and the marker cleared, which tells
the task to carry on.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from bin.lib.work_kinds import KIND_CHILD_PID, QUEUED_KINDS

from .runner import ToolingError

REPO = Path(__file__).resolve().parents[4]
DRAIN_WORK_KINDS = REPO / "operator" / "fleet" / "drain-work-kinds.yaml"
FINGERPRINT_RE = re.compile(r"^[0-9a-f]{8,128}$")
PIDFILE_WORK_KIND = {pidfile: work_kind for work_kind, pidfile in KIND_CHILD_PID.items()}
# The chronology's heartbeat predates the kind prefix, as its child pid file does.
HEARTBEAT_WORK_KIND = {"heartbeat.json": "medchron"}
HEARTBEAT_SUFFIX = "-heartbeat.json"


def load_work_kinds(path: Path = DRAIN_WORK_KINDS) -> frozenset[str]:
    """The kinds a release may pause. A missing file pauses nothing; a bad one is a tooling error."""
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return frozenset()
    except (OSError, yaml.YAMLError) as exc:
        raise ToolingError(f"cannot read {path}: {exc}") from exc
    work_kinds = (doc or {}).get("lanes") if isinstance(doc, dict) else None
    if work_kinds is None:
        return frozenset()
    if not isinstance(work_kinds, list) or not all(isinstance(x, str) for x in work_kinds):
        raise ToolingError(f"{path}: `lanes` must be a list of kind names")
    unknown = sorted(set(work_kinds) - set(QUEUED_KINDS))
    if unknown:
        raise ToolingError(f"{path}: {unknown} are not queued kinds of work of operator/contracts/work-kinds.yaml")
    return frozenset(work_kinds)


def work_kind_fingerprints(manifest: Mapping[str, Any] | None) -> dict[str, str]:
    """The ``work_kind_fingerprints`` a bundle manifest carries (``lane_fingerprints`` in one published before
    2026-12-30); {} for an older bundle (no drain)."""
    raw = (manifest or {}).get("work_kind_fingerprints", (manifest or {}).get("lane_fingerprints"))
    if not isinstance(raw, dict):
        return {}
    return {
        str(work_kind): fp for work_kind, fp in raw.items() if isinstance(fp, str) and FINGERPRINT_RE.match(fp)
    }  # fmt: skip


#: Prefixes a rollout detail is documented to BEGIN with (rollout.OFF_MARK, the bundle
#: step's "SEAT DOWN: "); the pause line goes after them, never in front.
LEADING_PREFIXES = ("SEAT DOWN: ", "bundle alignment: OFF")


def lead_with(detail: str, note: str) -> str:
    """``detail`` with the pause ``note`` near its front: after a leading status prefix, else first."""
    if not note:
        return detail
    if detail.startswith("SEAT DOWN: "):
        return f"SEAT DOWN: {note}; {detail[len('SEAT DOWN: ') :]}"
    if detail.startswith(LEADING_PREFIXES[1]) and "; " in detail:
        head, rest = detail.split("; ", 1)
        return f"{head}; {note}; {rest}"
    return f"{note}; {detail}"


def work_kind_of_child(name: str) -> str | None:
    return PIDFILE_WORK_KIND.get(str(name))


def work_kind_of_heartbeat(name: str) -> str | None:
    name = str(name)
    if name in HEARTBEAT_WORK_KIND:
        return HEARTBEAT_WORK_KIND[name]
    return name[: -len(HEARTBEAT_SUFFIX)] if name.endswith(HEARTBEAT_SUFFIX) else None


def _paused_entry(entry: Any) -> dict[str, str] | None:
    """One ``{"task_id", "work_kind", "fingerprint"}`` entry with every field a non-empty string, else None.

    A seat with the names before says ``job_id`` and ``lane`` for the first two."""
    if not isinstance(entry, dict):
        return None
    out: dict[str, str] = {}
    for key, before in (("task_id", "job_id"), ("work_kind", "lane"), ("fingerprint", "fingerprint")):
        value = entry.get(key, entry.get(before))
        if not isinstance(value, str) or not value:
            return None
        out[key] = value
    return out


def paused_tasks(facts: Mapping[str, Any]) -> tuple[list[dict[str, str]], list[str]]:
    """Every paused task the probe saw (deduplicated by task id), and entries it could not read.

    Read from each kind heartbeat's ``paused_for_release`` (the seat's only
    record; the probe copies it per kind of work); an entry missing its task id, kind of work or
    fingerprint cannot be judged, which is never idle.
    """
    raw: list[Any] = []
    bad: list[str] = []
    for found in [work_kind.get("paused_for_release") for work_kind in facts.get("lanes") or []]:
        if isinstance(found, list):
            raw.extend(found)
        elif found:
            bad.append(f"cannot evaluate a paused-task record: {found!r}"[:200])
    seen: dict[str, dict[str, str]] = {}
    for entry in raw:
        task = _paused_entry(entry)
        if task is None:
            bad.append(f"cannot evaluate a paused task entry: {entry!r}"[:200])
            continue
        seen.setdefault(task["task_id"], task)
    return list(seen.values()), bad


def paused_reasons(facts: Mapping[str, Any], target: Mapping[str, str] | None) -> list[str]:
    """Busy reasons for paused tasks: one whose kind code the target would change, or one unreadable."""
    tasks, out = paused_tasks(facts)
    for task in tasks:
        want = (target or {}).get(task["work_kind"])
        if want != task["fingerprint"]:
            why = "the release names no fingerprint for it" if not want else "its kind code changes"
            out.append(f"{task['work_kind']}: paused task {task['task_id']} would resume on changed kind code ({why})")
    return out


def _without_tasks(facts: Mapping[str, Any], work_kinds: set[str]) -> dict[str, Any]:
    """``facts`` with the running tasks of ``lanes`` taken out (children and heartbeat ``running``)."""
    rest = copy.deepcopy(dict(facts))
    rest["children"] = [
        c
        for c in rest.get("children") or []
        if not (c.get("alive") and work_kind_of_child(c.get("file", "")) in work_kinds)
    ]
    for work_kind in rest.get("lanes") or []:
        if work_kind_of_heartbeat(work_kind.get("file", "")) in work_kinds:
            work_kind["running"] = None
    return rest


def running_kinds(facts: Mapping[str, Any]) -> set[str | None]:
    """The kinds with a running task: a live child, or a heartbeat naming one (None: a file no kind owns)."""
    out: set[str | None] = {
        work_kind_of_child(c.get("file", "")) for c in facts.get("children") or [] if c.get("alive")
    }
    out |= {work_kind_of_heartbeat(h.get("file", "")) for h in facts.get("lanes") or [] if h.get("running")}
    return out


def drain_for(
    facts: Mapping[str, Any],
    allowed: frozenset[str],
    target: Mapping[str, str] | None,
    judge: Callable[[dict[str, Any]], Any],
) -> dict[str, str]:
    """The marker's ``drain`` value for this probe, or {} when the release must wait as before.

    Non-empty only when there is a running task, every running task is of an
    ``allowed`` kind of work the ``target`` names a fingerprint for, and ``judge``
    (the gate's own judgement) finds the seat idle once those tasks are taken out.
    """
    work_kinds = running_kinds(facts)
    if not work_kinds or not all(work_kind in allowed and (target or {}).get(work_kind) for work_kind in work_kinds):
        return {}
    named = {work_kind for work_kind in work_kinds if work_kind is not None}
    if judge(_without_tasks(facts, named)).busy:
        return {}
    return {work_kind: str((target or {})[work_kind]) for work_kind in sorted(named)}
