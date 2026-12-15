"""The READY gates of each switched-on kind, as the firm's workspace can read them (readiness_sweep.py).

Codes, counts and presence only: never a secret's value, a firm file's name or its text.

* ``load``: the kind as the runner loads it today: refused at load (``refused_at_load`` and the
  declaration's code, e.g. ``paid_step_without_model``, #4600), not built in the pack (seat_job ``unbuilt``),
  or loaded. A litigation job has no pack kind: it runs the jobs runner's own job (litigation_sitting.py).
* ``checkout``: this workspace's checkout commit against origin/main (``git ls-remote``, else the local
  origin/main ref, named as not fetched).
* ``lane_proof``: the kind's lane key in the firm's lane-proofs.yaml in this checkout (merged, it reaches
  the seat live): ``proven``, ``revoked`` (and by whom it is taken), or ``absent``. A kind the work runner
  takes is one whose seat lane is not proven (revoked ``taken_by: workrunner``), so it waits for the
  workspace.
* ``firm_files``: the firm's Document Library entries for a document class, counted by the seat's own
  ``library`` read (base and examples): the library itself, not a setting that names it.
* ``model_key``: whether a model key is present for the walled agent (``~/.ops-secrets`` or the
  environment): presence only.
* ``lane``: switched on (workspaces.json), the lane it runs in, and whether this python can run it
  (lane_python ``missing``: module names, never paths).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from workrunner.core.registry import Registry
from workrunner_adapters import seat_job
from workspace_broker.model_call import KEY_ENV

#: The lane keys of the lanes with their own queue, by switched-on kind (lane-proofs.yaml, candidates.py).
LANE_KEYS = {
    seat_job.CHRONOLOGY: "medical-chronology-maintainer",
    f"revise_{seat_job.CHRONOLOGY}": "medical-chronology-maintainer.update_delivered",
    seat_job.DEMAND: "demand-letter-drafter",
    seat_job.RECORDS: "matter-records",
    seat_job.NEGOTIATION: "negotiation-watch",
    seat_job.LITIGATION: "litigation-status",
}
KEY_NAMES = (KEY_ENV,)


def lane_key(kind: str) -> str:
    """The seat's lane key of a switched-on kind: a document class's is ``document-drafter.<kind>``."""
    return LANE_KEYS.get(kind, f"document-drafter.{kind}")


def pack_kind(kind: str) -> str | None:
    """The pack's kind that runs a switched-on kind (seat_job ``unbuilt``'s mapping), or None for litigation."""
    if kind == seat_job.LITIGATION:
        return None
    bare = kind.removeprefix("revise_")
    if bare == seat_job.CHRONOLOGY:
        return seat_job.CHRONOLOGY
    if kind in (seat_job.DEMAND, seat_job.RECORDS, seat_job.NEGOTIATION):
        return kind
    return seat_job.KIND_OF.get(bare, bare)


def load_state(kind: str, registry: Registry) -> dict[str, Any]:
    """Refused at load (with its code), not built, or loaded."""
    name = pack_kind(kind)
    if name is not None:
        for r in registry.refused:
            if (r.kind or r.dir.name) == name:
                return {"state": "refused_at_load", "code": r.code, "pack_kind": name}
    if seat_job.unbuilt([kind]):
        return {"state": "kind_not_built", "pack_kind": name}
    return {"state": "loaded", "pack_kind": name}


def _git(repo: Path, *args: str) -> str | None:
    try:
        argv = ["git", "-C", str(repo), *args]  # fixed git verbs; the repo is this checkout
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)  # noqa: S603 - fixed git verbs on this checkout; no shell
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = done.stdout.split()
    return out[0] if done.returncode == 0 and out and re.fullmatch(r"[0-9a-f]{40}", out[0]) else None


def checkout(repo: Path) -> dict[str, Any]:
    """This checkout's commit, origin/main's, and whether they are the same."""
    head = _git(repo, "rev-parse", "HEAD")
    main, source = _git(repo, "ls-remote", "origin", "refs/heads/main"), "ls-remote"
    if main is None:
        main, source = _git(repo, "rev-parse", "refs/remotes/origin/main"), "local ref, not fetched"
    at_main = None if head is None or main is None else head == main
    return {"head": head, "origin_main": main, "origin_main_source": source, "at_main": at_main}


def lane_proofs(repo: Path, firm: str) -> dict[str, Any] | None:
    path = repo / "operator" / "customers" / firm / "lane-proofs.yaml"
    try:
        import yaml  # pyright: ignore[reportMissingModuleSource] - in the jobs venv and in CI

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (ImportError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def lane_proof(proofs: dict[str, Any] | None, kind: str) -> dict[str, Any]:
    key = lane_key(kind)
    if proofs is None:
        return {"key": key, "state": "unreadable"}
    for row in proofs.get("revoked") or []:
        if isinstance(row, dict) and row.get("key") == key:
            return {"key": key, "state": "revoked", "taken_by": str(row.get("taken_by") or "")}
    if key in (proofs.get("lanes") or {}):
        return {"key": key, "state": "proven"}
    return {"key": key, "state": "absent"}


def library_counts(seat: Any, kind: str, scratch_root: Path | None = None) -> dict[str, Any]:
    """The firm's library for a document class, counted by the seat's own read; the files go at once. Laid in
    ``scratch_root`` (the sweep's own out folder), never the system's temp: a kill mid-read leaves them there."""
    if pack_kind(kind) not in seat_job.KIND_OF.values():
        return {"state": "not_applicable"}
    scratch = Path(tempfile.mkdtemp(prefix="readiness-library-", dir=scratch_root))
    try:
        (scratch / "base").mkdir()
        (scratch / "examples").mkdir()
        klass = kind.removeprefix("revise_")
        got = seat(
            "library", {"kind": klass, "base_dir": str(scratch / "base"), "examples_dir": str(scratch / "examples")}
        )
    except Exception as exc:  # noqa: BLE001 - an unreadable library is a gate's answer, not the sweep's end
        return {"state": "unreadable", "exception": type(exc).__name__}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if not got.get("ok"):
        return {"state": "unreadable", "error": str(got.get("error") or "")[:40]}
    return {"state": "read", "base": int(got.get("base") or 0), "examples": int(got.get("examples") or 0)}


def model_key_present(secrets: Path) -> bool:
    """Whether a model key is set, in the environment or the workspace's secrets file. Presence only."""
    if any(os.environ.get(k) for k in KEY_NAMES):
        return True
    try:
        lines = secrets.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        m = re.match(r"\s*(?:export\s+)?([A-Z_]+)\s*=\s*(.*)$", line)
        if m and m.group(1) in KEY_NAMES and m.group(2).strip().strip("'\""):
            return True
    return False


def lane_state(kind: str, enabled: list[str]) -> dict[str, Any]:
    from workrunner_adapters import lane_python

    lane = lane_python.lane_of_kind(kind)
    try:
        found = lane_python.missing(lane) if lane in lane_python.NEEDED else ["(no such lane)"]
        missing = [m.split(" (")[0] if not m.startswith("(") else m for m in found]  # names, never paths
    except Exception as exc:  # noqa: BLE001 - a lane this python cannot even check is not ready
        missing = [f"(check failed: {type(exc).__name__})"]
    return {"enabled": kind in enabled, "lane": lane, "python_ready": not missing, "missing": missing}


__all__ = [
    "checkout",
    "lane_proof",
    "lane_proofs",
    "lane_state",
    "library_counts",
    "load_state",
    "model_key_present",
    "pack_kind",
]
