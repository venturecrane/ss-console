"""Each replayed job's seat inputs laid out ONCE into a kept snapshot on the workspace (readiness_sweep.py).

Before this, every replay laid a delivered matter's inputs out again through the seat (the matter's pull, the
library, the voice, the matter's attorney, ...) inside the replay, and one slow seat read could run the replay
past its limit (readiness_bound ``Timed``, seat-ops.log, 2026-12-13). Now:

* THE KEY (``key_of``): a hash of what decides a job's inputs: the job, its kind, source and lane, its runner
  job, its saved home and runner state as they stand (names, sizes and times, never their words), and the seat's
  own marker for the job as the sweep already read it (its ledger row: ``Saved.seat_marker``), and the version
  of the code that answers its reads and lays out its pulls (``code_version``). A snapshot is rebuilt when that
  key changes, when it is older than ``--snapshot-max-age-h`` (default 24, its manifest's ``built_at``), or with
  ``--refresh-snapshots``. A library a replay was served from a snapshot is labelled ``snapshot``, never ``today``.
* THE BUILD (``build``): the job's replay run once, in a bounded child of its own (``--snapshot-timeout-s``),
  through a recording doorway (``Door`` in ``record`` mode) under the dry seat: every read the job's own code
  makes goes to the seat (timed), and its answer and every file it laid out under the replay's scratch are kept.
  It is written to a temporary folder and moved into place whole on success; a build that fails (a seat read
  that could not reach the seat, a pull whose files did not come down, a read that raised, the build's limit)
  leaves no snapshot and the replay ends ``snapshot_<code>``, never a partial snapshot served as whole.
* THE REPLAY (``replayed``): through the same doorway in ``serve`` mode, under the same dry seat and the same
  doorway reads the job makes (no special path in the job's code): every read answered from the snapshot and its
  files laid out where the job asked for them, so a replay makes no seat read at all (its seat-ops.log stays
  empty). A read the snapshot does not hold (today's code asks something new) is answered ``snapshot_miss``:
  the snapshot is rebuilt once and the replay run again; a second miss ends ``snapshot_miss:<op>``.

Only reads ever reach the doorway (the dry seat logs every write and never sends it, dry_sitting ``DrySeat``),
and the doorway refuses any op that is not a dry sitting's read (``snapshot_write_refused``). Snapshots stay on
the workspace (``--snapshots-dir``, default ``~/readiness/snapshots``), never under the repo. Codes, counts and
op names only in what this writes to logs and the report.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner_adapters.readiness_bound import SEAT_OPS, bounded, in_flight
from workrunner_adapters.readiness_disk import touch, tree_bytes

#: The snapshot's own layout; a snapshot of another format is rebuilt (2: laid-out text names the placeholder).
FORMAT = 2
DEFAULT_DIR = Path.home() / "readiness" / "snapshots"
#: How long one snapshot build may run when ``--snapshot-timeout-s`` is not given: the slow seat reads go here.
DEFAULT_BUILD_TIMEOUT_S = 3600.0
#: The replay's scratch, as a snapshot keeps it: the same reads made from another scratch match.
ROOT = "<replay-root>"
CALLS, MANIFEST, FAILED = "calls.jsonl", "manifest.json", "build-failed.txt"
SERVED, MISSED = "snapshot-served.log", "snapshot-miss.log"
#: Files of the replay's own bookkeeping, never a seat read's lay-out.
OWN = frozenset({SEAT_OPS, SERVED, MISSED, "replay-result.json", ".replay-result.json.tmp"})
#: A read's error that says the seat was not reached (seat_errors ``error_code``): the build failed, not the job.
TRANSPORT = ("seat_unreachable", "seat_error", "timeout_expired", "connection_error", "timeout_error", "no_space")
#: A pulled file that did not come down this time (seat_errors ``why_not_read``): a partial pull, never kept.
PULL_TRANSIENT = ("not_downloaded", "changed_while_read", "no_space")
#: The seat writer's own dry runs, passed through by the dry seat as reads (dry_sitting ``DrySeat``).
DRY_RUNS = frozenset({"negotiation_enter", "records_send"})


#: How old a snapshot may be before it is rebuilt when ``--snapshot-max-age-h`` is not given: a seat's library,
#: its matter files and its records change, and a snapshot older than a day is not "the seat as it is".
DEFAULT_MAX_AGE_S = 24 * 3600.0
#: The snapshots cache's total size when ``--snapshots-cap-gib`` is not given (readiness_disk ``evict``).
DEFAULT_CAP_GIB = 15.0
#: The code that answers a snapshot's reads and lays out its pulls: the seat's read scripts and every module that
#: lays a job's inputs out. A change to any is a new key, so a snapshot is never served to code it was not made by.
CODE = ("seat_*.py", "*_layout.py", "*_sitting.py", "seat_job.py", "library_choice.py", "case_folder.py",
        "chron_records.py", "readiness_entries.py", "readiness_rebuild.py", "readiness_revise_set.py")  # fmt: skip


@dataclass(frozen=True)
class SnapConfig:
    """Where snapshots are kept, a build's limit, whether every one is rebuilt now, and the oldest one served."""

    root: Path = DEFAULT_DIR
    build_timeout_s: float = DEFAULT_BUILD_TIMEOUT_S
    refresh: bool = False
    max_age_s: float = DEFAULT_MAX_AGE_S
    #: The whole cache's size limit: past it the least recently used are evicted at run start (readiness_disk).
    cap_bytes: int = int(DEFAULT_CAP_GIB * (1 << 30))


def code_version(folder: Path = Path(__file__).resolve().parent) -> str:
    """A hash of the code that answers a snapshot's reads and lays out its pulls (``CODE``), by content."""
    digest = hashlib.sha256()
    for path in sorted({p for pattern in CODE for p in folder.glob(pattern) if p.is_file()}):
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:16]


# -- the key ------------------------------------------------------------------------------------------


def _marks(path: Path | None) -> list[list[Any]]:
    """Each file under ``path`` (or the file itself) by its name, size and time: what changed, never its words."""
    if path is None or not path.exists():
        return []
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
    out = []
    for p in files:
        st = p.stat()
        out.append([str(p.relative_to(path)) if p != path else p.name, st.st_size, st.st_mtime_ns])
    return out


def key_of(s: Any) -> str:
    """The snapshot key of one request (readiness_finder ``Saved``)."""
    facts = {
        "format": FORMAT,
        "job": s.job_id,
        "kind": s.kind,
        "source": s.source,
        "lane": s.lane,
        "runner_job": s.runner_job,
        "home": _marks(s.home),
        "db": _marks(s.db),
        "seat": getattr(s, "seat_marker", ""),
        "code": code_version(),
    }
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:32]


# -- the doorway --------------------------------------------------------------------------------------


def _swap(value: Any, pairs: list[tuple[str, str]]) -> Any:
    """``value`` with every path prefix in ``pairs`` replaced, at any depth."""
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str):
        for old, new in pairs:
            value = value.replace(old, new)
        return value
    if isinstance(value, dict):
        return {k: _swap(v, pairs) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_swap(v, pairs) for v in value]
    return value


def _kept_text(path: Path, pairs: list[tuple[str, str]]) -> None:
    """A laid-out text file with every path prefix in ``pairs`` replaced in place, as a read's answer is.

    WHY (2026-12-13, the quick run): a demand's lay-out writes the absolute path of each pulled file into its own
    index (jobs/demand preflight ``source_path``, ``text_path`` in extracted.jsonl), and the snapshot kept that
    file as the build wrote it: served into another replay's folder it named the build's folder, gone by then, and
    the demand's lay-out crashed copying it (FileNotFoundError at shutil copyfile). A file that is not UTF-8
    text (a PDF, a Word file) is kept byte for byte."""
    try:
        data = path.read_bytes()
        text = data.decode("utf-8")
    except (UnicodeDecodeError, OSError):
        return
    swapped = _swap(text, pairs)
    if swapped != text:
        path.write_bytes(swapped.encode("utf-8"))  # bytes: its line endings and everything else exactly as they were


def _listing(root: Path) -> dict[str, tuple[str, int, int]]:
    """Every file and folder under the replay's scratch: (kind, size, time) by its path there."""
    out: dict[str, tuple[str, int, int]] = {}
    for p in root.rglob("*") if root.is_dir() else []:
        rel = str(p.relative_to(root))
        if p.name in OWN:
            continue
        if p.is_dir() and not p.is_symlink():
            out[rel] = ("d", 0, 0)
        elif p.is_file():
            st = p.stat()
            out[rel] = ("f", st.st_size, st.st_mtime_ns)
    return out


def failure_of(op: str, got: dict[str, Any]) -> str:
    """Why a recorded read cannot stand in a snapshot: the seat not reached, or a pull that came down partly."""
    error = str(got.get("error") or "")
    if not got.get("ok") and error.split(":", 1)[0] in TRANSPORT:
        return error.split(":", 1)[0]
    for row in got.get("not_read") or [] if op in ("pull_matter", "pull_files") else []:
        if isinstance(row, dict) and row.get("why") in PULL_TRANSIENT:
            return f"pull_{row['why']}"
    return ""


def read_only(op: str, args: dict[str, Any]) -> bool:
    """A dry sitting's read: the only ops a snapshot records or serves."""
    from workrunner_adapters.dry_sitting import READ_OPS

    return op in READ_OPS or (op in DRY_RUNS and args.get("confirm") is None)


class Door:
    """The seat under a replay's dry seat: in ``record`` mode each read sent to the seat (``inner``, timed) and
    kept, answer and lay-out, in ``snap``; in ``serve`` mode each read answered from ``snap`` and its files laid
    out under ``root``, the seat never called. Every other attribute is the seat's own."""

    #: The doorway times its own seat reads (readiness_replay does not wrap it again).
    times_itself = True

    def __init__(self, inner: Any, root: Path, snap: Path, mode: str) -> None:
        if mode not in ("record", "serve"):
            raise ValueError("mode is record or serve")
        self.inner, self.root, self.snap, self.mode = inner, root, snap, mode
        self.pairs = sorted({(str(root.resolve()), ROOT), (str(root), ROOT)}, key=lambda p: -len(p[0]))
        self.count = 0
        self.used: Counter[str] = Counter()
        self.index: dict[str, list[dict[str, Any]]] = {}
        if mode == "serve":
            for line in (snap / CALLS).read_text(encoding="utf-8").splitlines() if (snap / CALLS).is_file() else []:
                entry = json.loads(line)
                self.index.setdefault(entry["key"], []).append(entry)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if not read_only(op, args):
            return {"ok": False, "error": "snapshot_write_refused"}
        norm = json.dumps(_swap(args, self.pairs), sort_keys=True, default=str)
        key = hashlib.sha256(f"{op}\n{norm}".encode()).hexdigest()[:32]
        return self._serve(op, key) if self.mode == "serve" else self._record(op, key, args)

    def _log(self, name: str, line: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / name).open("a", encoding="utf-8") as log:
            log.write(line + "\n")

    def _fail(self, code: str) -> None:
        if not (self.snap / FAILED).exists():
            (self.snap / FAILED).write_text(code + "\n", encoding="utf-8")

    def _record(self, op: str, key: str, args: dict[str, Any]) -> dict[str, Any]:
        before = _listing(self.root)
        if op == "pull_matter" and args.get("matter_id"):
            # Its resumable cache, kept per matter across builds (pull_cache.py): a build cut mid-pull leaves the
            # files it fetched, and the next build fetches only the rest. Its key is the read as the job asked it.
            from workrunner_adapters.pull_cache import cache_dir

            cache = cache_dir(self.snap.parent.parent, str(args["matter_id"]))
            with (self.snap / PULL_CACHES).open("a", encoding="utf-8") as noted:  # where a failed build reads its pull
                noted.write(f"{cache}\n")
            args = {**args, "cache": str(cache)}
        try:
            got = self.inner(op, args)
        except BaseException as exc:
            self._fail(f"raised_{type(exc).__name__}")
            raise
        why = failure_of(op, got)
        if why:
            self._fail(why)
        after = _listing(self.root)
        n, self.count = self.count, self.count + 1
        changed = sorted(rel for rel, mark in after.items() if before.get(rel) != mark)
        removed = sorted(rel for rel in before if rel not in after)
        for rel in changed:
            if after[rel][0] == "f":
                dest = self.snap / "files" / str(n) / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.root / rel, dest)
                _kept_text(dest, self.pairs)  # a laid-out file naming the build's own folder names the placeholder
        entry = {"n": n, "key": key, "op": op, "response": _swap(got, self.pairs),
                 "changed": [[rel, after[rel][0]] for rel in changed], "removed": removed}  # fmt: skip
        with (self.snap / CALLS).open("a", encoding="utf-8") as calls:
            calls.write(json.dumps(entry, default=str) + "\n")
        return got

    def _serve(self, op: str, key: str) -> dict[str, Any]:
        entries = self.index.get(key)
        if not entries:
            self._log(MISSED, op)
            return {"ok": False, "error": "snapshot_miss"}
        entry = entries[min(self.used[key], len(entries) - 1)]
        self.used[key] += 1
        for rel in entry["removed"]:
            gone = self.root / rel
            shutil.rmtree(gone, ignore_errors=True) if gone.is_dir() else gone.unlink(missing_ok=True)
        for rel, what in entry["changed"]:
            dest = self.root / rel
            if what == "d":
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.snap / "files" / str(entry["n"]) / rel, dest)
                _kept_text(dest, [(ROOT, str(self.root))])  # and, served, names this replay's folder
        self._log(SERVED, op)
        return dict(_swap(entry["response"], [(ROOT, str(self.root))]))


# -- build and serve ----------------------------------------------------------------------------------


def ready(snap: Path, max_age_s: float = DEFAULT_MAX_AGE_S) -> bool:
    """A whole snapshot of this format, built no longer ago than ``max_age_s`` (its manifest's ``built_at``)."""
    try:
        manifest = json.loads((snap / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    age = time.time() - float(manifest.get("built_at") or 0)
    return manifest.get("format") == FORMAT and 0 <= age <= max_age_s


def _build_code(got: dict[str, Any], snap: Path, work: Path) -> str:
    """Why the build failed, as a code; "" when it holds every read the job made."""
    if (snap / FAILED).is_file():
        return (snap / FAILED).read_text(encoding="utf-8").strip() or "failed"
    if str(got.get("code") or "").startswith("replay_timeout:"):
        return f"timeout:{in_flight(work) or 'runner'}"
    if got.get("exception") == "ReplayChildExited":
        return "child_exited"
    return ""


Replay = Callable[..., dict[str, Any]]


#: The matter pull caches a build handed out (pull_cache.py), one path a line, in the build's snapshot folder: the
#: pull's own log is there, never under the build's scratch.
PULL_CACHES = "pull-caches.txt"


def pull_facts(*dirs: Path) -> dict[str, int]:
    """How far a matter pull got, from its own resumable log (jobs/matter/pull.py ``fetch_all``: ``pulled.jsonl`` and
    ``raw/``) under any of ``dirs`` (a build's scratch, the matter's cache): files tried, fetched and failed, how many
    of those failed because their download links were never minted, and bytes fetched. Counts only; {} when none."""
    rows = ok = mint = size = 0
    for d in dirs:
        for log in d.rglob("pulled.jsonl") if d.is_dir() else []:
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                rows += 1
                ok += '"ok": true' in line
                mint += '"ok": false' in line and "mint" in line
            raw = log.parent / "raw"
            size += sum(f.stat().st_size for f in raw.rglob("*") if f.is_file()) if raw.is_dir() else 0
    if not (rows or size):
        return {}
    return {"files_tried": rows, "files_ok": ok, "files_failed": rows - ok, "mint_failed": mint, "bytes": size}


def seat_call_facts(work: Path) -> dict[str, Any]:
    """A failed build's pull's seat calls (seat_calls ``SEAT_CALLS``): how many by op and ending, the HTTP statuses
    and error classes Smokeball gave across them, the slowest HTTP call and the slowest seat call. Codes and counts."""
    rows = []
    for log in work.rglob("seat-calls.jsonl") if work.is_dir() else []:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    if not rows:
        return {}
    ends: Counter[str] = Counter(f"{r.get('op')}:{r.get('end')}" for r in rows)
    codes: Counter[str] = Counter()
    for r in rows:
        codes.update({str(k): int(v) for k, v in (r.get("http_codes") or {}).items()})
    slowest_http = max((float(h.get("s") or 0) for r in rows for h in r.get("http") or []), default=0.0)
    return {"calls": dict(ends), "http_codes": dict(codes), "slowest_http_s": slowest_http,
            "slowest_call_s": max(float(r.get("s") or 0) for r in rows)}  # fmt: skip


def build_facts(got: dict[str, Any], work: Path, snap: Path | None = None) -> dict[str, Any]:
    """What a failed build measured, before its scratch goes: each seat op's calls and seconds (an open one with how
    long it had run, ``open_s``), and how far a matter pull got, read where it wrote: its scratch, and the matter's
    cache the build handed it (``PULL_CACHES``). Codes and counts only (2026-12-14: builds cut at
    ``snapshot_timeout:pull_matter`` left nothing to tell a slow pull from a hung one, and then read no cache)."""
    from workrunner_adapters.readiness_bound import seat_ops

    caches = []
    if snap is not None and (snap / PULL_CACHES).is_file():
        caches = [Path(line) for line in (snap / PULL_CACHES).read_text(encoding="utf-8").split("\n") if line]
    facts: dict[str, Any] = {"seat_ops": got.get("seat_ops") or seat_ops(work)}
    calls = seat_call_facts(work)
    if calls:
        facts["seat_calls"] = calls
    pulled = pull_facts(work, *caches)
    return {**facts, "pull": pulled} if pulled else facts


def build(replay_one: Replay, s: Any, seat: Any, lane_data: Path, cfg: SnapConfig, final: Path,
          spent: list[int] | None = None, facts: dict[str, Any] | None = None) -> str:  # fmt: skip
    """The job's replay run once in record mode into a temporary folder, moved to ``final`` whole on success.
    Returns "" or the code it failed with (nothing is left behind but ``facts``, what it measured); what the build
    wrote is added to ``spent``."""
    cfg.root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".build-{final.name[:12]}-", dir=cfg.root))
    snap, work = tmp / "snap", tmp / "work"
    snap.mkdir()
    try:
        got = bounded(replay_one, (s, work, seat, cfg.build_timeout_s, lane_data, ("record", str(snap))), work,
                      cfg.build_timeout_s)  # fmt: skip
        code = _build_code(got, snap, work)
        if code:
            if facts is not None:
                facts.update(build_facts(got, work, snap))
            return code
        calls = len((snap / CALLS).read_text(encoding="utf-8").splitlines()) if (snap / CALLS).is_file() else 0
        manifest = {"format": FORMAT, "key": final.name, "calls": calls, "built_at": int(time.time())}
        (snap / MANIFEST).write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        shutil.rmtree(final, ignore_errors=True)
        try:
            os.rename(snap, final)
        except OSError:  # another build of the same key finished first: its snapshot stands
            pass
        return ""
    finally:
        if spent is not None:  # the build's own scratch, and the snapshot it made when it was moved into place
            spent.append(tree_bytes(tmp) + (0 if (tmp / "snap").exists() else tree_bytes(final)))
        shutil.rmtree(tmp, ignore_errors=True)


def _misses(where: Path) -> list[str]:
    log = where / MISSED
    return log.read_text(encoding="utf-8").split() if log.is_file() else []


def _served(where: Path) -> int:
    log = where / SERVED
    return len(log.read_text(encoding="utf-8").splitlines()) if log.is_file() else 0


def replayed(replay_one: Replay, s: Any, where: Path, seat: Any, timeout_s: float, lane_data: Path,
             cfg: SnapConfig) -> dict[str, Any]:  # fmt: skip
    """One request replayed from its snapshot, built first when there is none for its key (or rebuilt once
    when the replay asked a read it does not hold). A build that fails ends ``snapshot_<code>``."""
    key = key_of(s)
    final = cfg.root / key
    built = False
    spent: list[int] = []
    for attempt in (1, 2):
        if (cfg.refresh and attempt == 1) or not ready(final, cfg.max_age_s):
            facts: dict[str, Any] = {}
            code = build(replay_one, s, seat, lane_data, cfg, final, spent, facts)
            if code:
                return {"outcome": "not_replayable", "code": f"snapshot_{code}", "seat_ops": facts.get("seat_ops") or {},
                        "snapshot": {"key": key[:12], "state": "build_failed", "bytes_built": sum(spent),
                                     "build_timeout_s": cfg.build_timeout_s,
                                     **({"seat_calls": facts["seat_calls"]} if "seat_calls" in facts else {}),
                                     **({"pull": facts["pull"]} if "pull" in facts else {})}}  # fmt: skip
            built = True
        touch(final)  # the cache's recency: the least recently used is evicted first
        shutil.rmtree(where, ignore_errors=True)
        got = bounded(replay_one, (s, where, seat, timeout_s, lane_data, ("serve", str(final))), where, timeout_s)
        misses = _misses(where)
        if not misses or built:
            break
        shutil.rmtree(final, ignore_errors=True)  # today's code asked a read the snapshot lacks: rebuilt once
    note = {"key": key[:12], "state": "built" if built else "kept", "served": _served(where),
            **({"bytes_built": sum(spent)} if spent else {})}  # fmt: skip
    if misses:
        return {**got, "outcome": "not_replayable", "code": f"snapshot_miss:{misses[0]}", "snapshot": note}
    return {**got, "snapshot": note}


__all__ = ["DEFAULT_BUILD_TIMEOUT_S", "DEFAULT_CAP_GIB", "DEFAULT_DIR", "FORMAT", "Door", "SnapConfig", "build", "build_facts", "failure_of", "key_of",
           "pull_facts", "read_only", "ready", "replayed"]  # fmt: skip
