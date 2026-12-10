"""A $0 proof that page reading sends the model the same pages, in the same
order, rendered byte for byte the same, as main's code did, on a real job's
inputs, and how much memory each needed. READ ONLY on the job; no model call.

Two lanes:

* ``demand``: a demand job's transcribe step (``jobs/demand/transcribe.py``).
  The input is the job dir (``<run dir>/<job id>``, or its ``data`` dir): its
  ``data/extracted.jsonl`` names, per document, the pulled file
  (``source_path``), its page count and the pages preflight could not read
  (``transcribe``: ``"all"`` or page numbers).
* ``vision``: the chronology's page reading (``jobs/stages/vision.py``). The
  input is the matter's saved dir (the ``slug_dir``: ``scan_queue.json``,
  ``raw_manifest.jsonl`` and the pulled files it names).

Each side runs in its own process under an address-space cap (``--cap-mb``,
3072 = the firm's demand cgroup), on a throwaway copy of what the stage writes
(``extracted.jsonl`` and the text files, or the queue and manifest); the job's
own files are only read. ``JOBS_TEXTCACHE_DIR`` is removed from the child's
environment, so the store of paid page text is neither read nor written and
every page is rendered. The model is a stub: per call it keeps the call's page
id and the sha256 of each image it was given, and answers a fixed line.

Old code is main's, taken with ``git archive <--old-ref>`` from this clone into
a temporary dir (or ``--old-code <dir>``, a tree holding ``jobs/``); new code
is this clone's. ``--new-only`` runs the new code alone (main's may be killed
by the cap). Calls are made one at a time (``--workers 1``) so the order is
the stage's own; ``--workers 8`` measures memory at the seat's concurrency.

It prints one line of codes, never a file name, an id or a word of a record::

    lane=demand pages=1412 calls_old=1408 calls_new=1408 peak_old_mb=3011 \\
        peak_new_mb=241 same_pages=1 capped_old=1 capped_new=0 cap_enforced=1

``pages``: the images the new code sent (repeated images are sent once);
``same_pages``: 1 when the ordered (page id, image sha256) lists are identical;
``capped_*``: 1 when that side ran out of address space or was killed;
``cap_enforced``: 0 where the OS ignores the cap (macOS). Exit 0 when the new
side finished uncapped and, unless ``--new-only``, ``same_pages`` is 1.

USAGE, in the jobs runner's venv, from a throwaway clone of the branch::

    python operator/runners/jobs/tools/transcribe_proof.py demand <job dir>
    python operator/runners/jobs/tools/transcribe_proof.py vision <saved matter dir>
    python operator/runners/jobs/tools/transcribe_proof.py demand <job dir> --new-only
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

HERE = Path(__file__).resolve()
NEW_CODE = HERE.parents[1]  # operator/runners/jobs: holds jobs/
READING = "HANDWRITING: no\n[stub reading]"


# ---- the child: one side, one process ------------------------------------------------
class _Stub:
    """The model: keeps (page id, image sha256s) per call, in call order."""

    def __init__(self) -> None:
        self.calls: list[list[Any]] = []
        self.lock = threading.Lock()

    def _keep(self, custom_id: str, messages: Any) -> None:
        shas = [
            hashlib.sha256(str(b["source"]["data"]).encode("ascii")).hexdigest()
            for m in messages
            for b in (m.get("content") if isinstance(m.get("content"), list) else [])
            if isinstance(b, dict) and b.get("type") == "image"
        ]
        with self.lock:
            self.calls.append([custom_id, shas])

    def call(self, stage: str, *, messages: Any, custom_id: str = "", **_kw: Any) -> Any:
        self._keep(custom_id, messages)
        return NS(text=READING, stop_reason="end_turn")

    def batch_call(self, stage: str, items: list, on_result: Any, **_kw: Any) -> Any:
        for it in items:
            self._keep(it.custom_id, it.messages)
            on_result(it, NS(text=READING, stop_reason="end_turn", usage=None), None)
        return NS(timed_out=[], ok=[it.custom_id for it in items], failed={})


def _demand_child(inputs: Path, work: Path, stub: _Stub, workers: int) -> int:
    from jobs.demand import transcribe

    src = inputs / "data" if (inputs / "data" / "extracted.jsonl").is_file() else inputs
    rows = [json.loads(x) for x in (src / "extracted.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    data = work / "data"
    (data / "text").mkdir(parents=True)
    kept, missing = [], 0
    for r in rows:
        if not r.get("transcribe") or not r.get("source_path"):
            continue
        if not Path(r["source_path"]).is_file():
            missing += 1
            continue
        text = data / "text" / f"{len(kept)}.txt"
        orig = Path(str(r.get("text_path") or ""))
        text.write_text(orig.read_text(encoding="utf-8") if orig.is_file() else "", encoding="utf-8")
        kept.append({**r, "text_path": str(text)})
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")
    doorway = NS(batch_stages=frozenset(), call=stub.call)
    transcribe.run(data, doorway, "stub-model", lambda _m: None, workers)
    return missing


class _Cfg:
    def get(self, *keys: str) -> Any:
        return {"transcription": "stub-model"} if keys == ("models", "tiers") else None


def _vision_child(inputs: Path, work: Path, stub: _Stub, workers: int) -> int:
    from jobs.stages import vision

    slug = work / inputs.name
    slug.mkdir(parents=True)
    for name in ("scan_queue.json", "vision_skip.json"):
        if (inputs / name).is_file():
            shutil.copyfile(inputs / name, slug / name)
    rows, missing = [], 0
    for line in (inputs / "raw_manifest.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("ok") and r.get("path"):
            p = Path(r["path"]) if Path(r["path"]).is_absolute() else inputs / r["path"]
            missing += 0 if p.is_file() else 1
            r["path"] = str(p)
        rows.append(r)
    (slug / "raw_manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    vision.VISION_WORKERS = workers
    sr = NS(
        slug_dir=slug,
        log=lambda _m: None,
        cfg=_Cfg(),
        job=NS(update=None, path=None, matter_id=""),
        doorway=NS(batch_stages=frozenset(), batch_call=stub.batch_call),
    )
    vision.run(sr)  # type: ignore[arg-type]  # the attributes the stage reads, nothing more
    return missing


def _peak_mb() -> int:
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / (1e6 if sys.platform == "darwin" else 1024))


def child(lane: str, code: Path, inputs: Path, workers: int, cap_mb: int, out: Path) -> int:
    import resource

    enforced = 1
    try:
        cap = cap_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    except (ValueError, OSError):
        enforced = 0
    if sys.platform == "darwin":
        enforced = 0  # macOS accepts RLIMIT_AS and does not enforce it
    sys.path.insert(0, str(code))
    stub = _Stub()
    res: dict[str, Any] = {"cap_enforced": enforced}
    with tempfile.TemporaryDirectory(prefix="transcribe-proof-") as tmp:
        try:
            run = _demand_child if lane == "demand" else _vision_child
            res["missing"] = run(inputs, Path(tmp), stub, workers)
            res["capped"] = 0
        except MemoryError:
            res["capped"] = 1
        except BaseException as exc:  # noqa: BLE001 - reported as a code, never as text
            res["capped"] = 0
            res["error"] = type(exc).__name__
    res["calls"] = stub.calls
    res["peak_mb"] = _peak_mb()
    out.write_text(json.dumps(res), encoding="utf-8")
    return 0


# ---- the parent: both sides, one line ------------------------------------------------
def _old_tree(ref: str, dest: Path) -> Path:
    repo = subprocess.run(  # noqa: S603 - git with fixed arguments and this file's own dir
        ["git", "-C", str(HERE.parent), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
    ).stdout.strip()
    tar = subprocess.run(  # noqa: S603 - git archive of a ref the operator names, into a temp dir
        ["git", "-C", repo, "archive", ref, "operator/runners/jobs/jobs"], capture_output=True, check=True
    ).stdout
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar, check=True)  # noqa: S603 - tar into a temp dir
    return dest / "operator" / "runners" / "jobs"


def _side(lane: str, code: Path, inputs: Path, workers: int, cap_mb: int, tmp: Path, tag: str) -> dict[str, Any]:
    out = tmp / f"{tag}.json"
    env = {k: v for k, v in os.environ.items() if k != "JOBS_TEXTCACHE_DIR"}
    args = [sys.executable, str(HERE), "--child", lane, str(inputs), "--code", str(code)]
    args += ["--workers", str(workers), "--cap-mb", str(cap_mb), "--out", str(out)]
    p = subprocess.run(  # noqa: S603 - this interpreter and this script
        args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False
    )
    if not out.is_file():
        return {"capped": 1, "calls": [], "peak_mb": 0, "exit": p.returncode, "cap_enforced": 1}
    return json.loads(out.read_text(encoding="utf-8"))


def prove(
    lane: str,
    inputs: Path,
    *,
    old_code: Path | None = None,
    new_code: Path = NEW_CODE,
    old_ref: str = "origin/main",
    workers: int = 1,
    cap_mb: int = 3072,
    new_only: bool = False,
) -> dict[str, Any]:
    """Both sides (or the new alone) on ``inputs``; the codes ``line`` prints."""
    inputs = Path(inputs).resolve()
    with tempfile.TemporaryDirectory(prefix="transcribe-proof-") as t:
        tmp = Path(t)
        new = _side(lane, new_code, inputs, workers, cap_mb, tmp, "new")
        res: dict[str, Any] = {"pages": sum(len(c[1]) for c in new["calls"]), "calls_new": len(new["calls"])}
        res["missing_sources"] = int(new.get("missing") or 0)
        if not new_only:
            code = old_code if old_code is not None else _old_tree(old_ref, tmp / "old")
            old = _side(lane, code, inputs, workers, cap_mb, tmp, "old")
            res["calls_old"] = len(old["calls"])
            res["peak_old_mb"] = int(old["peak_mb"])
        res["peak_new_mb"] = int(new["peak_mb"])
        if not new_only:
            res["same_pages"] = int(old["capped"] == 0 and "error" not in old and old["calls"] == new["calls"])
            res["capped_old"] = int(old["capped"])
            res["error_old"] = old.get("error", "none")
        res["capped_new"] = int(new["capped"])
        res["error_new"] = new.get("error", "none")
        res["cap_enforced"] = int(new.get("cap_enforced", 1))
    return res


def line(lane: str, res: dict[str, Any]) -> str:
    return " ".join([f"lane={lane}", *(f"{k}={v}" for k, v in res.items())])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("lane", choices=("demand", "vision"))
    ap.add_argument("inputs", type=Path, help="the demand job dir, or the chronology's saved matter dir")
    ap.add_argument("--new-only", action="store_true", help="run this clone's code alone")
    ap.add_argument("--old-ref", default="origin/main", help="the git ref main's code is taken from")
    ap.add_argument("--old-code", type=Path, help="a tree holding main's jobs/ (in place of --old-ref)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--cap-mb", type=int, default=3072)
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--code", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--out", type=Path, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.child:
        return child(a.lane, a.code, a.inputs, a.workers, a.cap_mb, a.out)
    res = prove(
        a.lane,
        a.inputs,
        old_code=a.old_code,
        old_ref=a.old_ref,
        workers=a.workers,
        cap_mb=a.cap_mb,
        new_only=a.new_only,
    )
    print(line(a.lane, res))
    ok = res["capped_new"] == 0 and res["error_new"] == "none" and (a.new_only or res["same_pages"] == 1)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
