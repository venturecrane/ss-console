"""The workspace's notes, kept: their copy on the firm's own seat, and their purge (plan step 2b).

The notes are Claude Code's own auto memory for the repo the leads run in (MEMORY.md and one file per note), or the
folder ``autoMemoryDirectory`` names in the lead's settings. Code never judges a note: the learner writes them
(finisher/notes-brief.md). Their history is a local git repository outside the folder (~/state/notes.git, work tree
the notes folder, no remote ever), committed by finisher/notes-learn before and after each run.

    notes_keep.py dir                            the notes folder (created) and the history's git dir
    notes_keep.py backup                         the history, as one git bundle, to the seat; read back by sha256
    notes_keep.py purge --matter ID | --all      every note naming it gone, the history started over, both seat
                                                 copies replaced
    notes_keep.py probe --matter ID [--local]    0 nothing names it; 1 something does; 2 no store here;
                                                 3 cannot tell: a note has no ``matters:`` field

The seat copy is <seat data>/smd/workspace-notes/notes.bundle, the previous one kept as notes.prev.bundle. The seat is
reached the one way a workspace reaches it, its deploy token for that seat alone (seat_calls RealSeat).
Test seams: OPS_NOTES_SEAT_DIR (a local folder standing in for the seat),
OPS_LEAD_SETTINGS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

INDEX = "MEMORY.md"
SEAT_FOLDER = "smd/workspace-notes"
COPIES = ("notes.bundle", "notes.prev.bundle")
HERE = Path(__file__).resolve().parent
#: A note's frontmatter line naming the matters it came from (notes-brief.md "A note's shape").
MATTERS = re.compile(r"^matters:", re.M)


def git_dir() -> Path:
    return Path.home() / "state" / "notes.git"


def memory_dir(repo: Path) -> Path:
    """The folder the leads' Claude Code writes its notes to: the settings' autoMemoryDirectory, else Claude
    Code's own place for the repo (~/.claude/projects/<the repo's path, each other character a dash>/memory)."""
    settings = Path(os.environ.get("OPS_LEAD_SETTINGS") or HERE / "lead-settings.json")
    try:
        named = json.loads(settings.read_text(encoding="utf-8")).get("autoMemoryDirectory")
    except (OSError, ValueError):
        named = None
    if named:
        return Path(os.path.expanduser(str(named)))
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return config / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(repo)) / "memory"


def git(mem: Path, gd: Path, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    env = {**os.environ, "GIT_AUTHOR_NAME": "notes", "GIT_AUTHOR_EMAIL": "notes@workspace.invalid",
           "GIT_COMMITTER_NAME": "notes", "GIT_COMMITTER_EMAIL": "notes@workspace.invalid"}  # fmt: skip
    cmd = ["git", f"--git-dir={gd}", f"--work-tree={mem}", *args]
    return subprocess.run(cmd, input=data, capture_output=True, env=env, check=False)  # noqa: S603 - fixed argv


def commit(mem: Path, gd: Path, label: str) -> None:
    """The folder as it is now, one commit when anything changed; the repository made when it is missing."""
    mem.mkdir(parents=True, exist_ok=True)
    if not (gd / "HEAD").exists():
        git(mem, gd, "init", "-q")
    git(mem, gd, "add", "-A")
    if git(mem, gd, "diff", "--cached", "--quiet").returncode != 0 or git(mem, gd, "rev-parse", "HEAD").returncode:
        git(mem, gd, "commit", "-q", "--allow-empty", "-m", label)


def bundle(mem: Path, gd: Path) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "notes.bundle"
        done = git(mem, gd, "bundle", "create", "-q", str(out), "--all")
        return out.read_bytes() if done.returncode == 0 and out.exists() else b""


# -- the seat copy ----------------------------------------------------------------------------------------------


class LocalSeat:
    """A folder standing in for the seat's (tests)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def put(self, data: bytes, both: bool) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        cur, prev = (self.root / c for c in COPIES)
        if both:
            prev.write_bytes(data)
        elif cur.exists():
            cur.replace(prev)
        cur.write_bytes(data)
        return hashlib.sha256(cur.read_bytes()).hexdigest()

    def get(self, name: str) -> bytes | None:
        p = self.root / name
        return p.read_bytes() if p.exists() else None


class SeatCopy:
    """The firm's own seat, as root over the workspace's deploy token for that seat alone (seat_calls)."""

    def __init__(self, seat_app: str, repo: Path) -> None:
        from workrunner_adapters.seat_calls import RealSeat  # pyright: ignore[reportMissingImports] - the jobs venv

        self.seat = RealSeat(seat_app, repo, log=lambda line: print(line, file=sys.stderr))
        self.folder = f"{self.seat.layout['DATA']}/{SEAT_FOLDER}"

    def put(self, data: bytes, both: bool) -> str:
        d, (cur, prev) = self.folder, COPIES
        rotate = f"cp -f {d}/{cur}.new {d}/{prev}" if both else f"[ ! -f {d}/{cur} ] || mv -f {d}/{cur} {d}/{prev}"
        script = f"umask 077; mkdir -p {d} && cat > {d}/{cur}.new && {rotate} && mv -f {d}/{cur}.new {d}/{cur}"
        done = self.seat._root(["sh", "-c", f"{script} && sha256sum {d}/{cur}"], stdin=data)  # noqa: SLF001
        out = done.stdout.decode("utf-8", "replace").split()
        return out[-2] if done.returncode == 0 and len(out) >= 2 else ""

    def get(self, name: str) -> bytes | None:
        return self.seat._read_file(f"{self.folder}/{name}")  # noqa: SLF001 - the one transport to the seat


def seat_of(args: argparse.Namespace) -> LocalSeat | SeatCopy:
    local = os.environ.get("OPS_NOTES_SEAT_DIR")
    if local:
        return LocalSeat(Path(local))
    if not str(args.seat_app or "").startswith("hermes-"):
        raise SystemExit("NOTES no_seat_app")
    return SeatCopy(args.seat_app, Path(args.repo))


def backup(mem: Path, gd: Path, seat: LocalSeat | SeatCopy, both: bool = False) -> bool:
    data = bundle(mem, gd)
    return bool(data) and seat.put(data, both) == hashlib.sha256(data).hexdigest()


# -- purge and probe --------------------------------------------------------------------------------------------


def _notes(mem: Path) -> dict[str, bytes]:
    if not mem.is_dir():
        return {}
    return {f.name: f.read_bytes() for f in sorted(mem.iterdir()) if f.is_file() and not f.name.startswith(".")}


def purge(mem: Path, gd: Path, needle: str | None) -> int:
    """Every note naming ``needle`` (every note, for None) removed with its index lines, and the history started
    over from what is left, so no earlier commit keeps it. The number of notes removed."""
    live = _notes(mem)
    gone = [n for n, d in live.items() if n != INDEX and (needle is None or needle.encode() in d)]
    for n in gone:
        (mem / n).unlink()
    if INDEX in live:
        lines = live[INDEX].decode("utf-8", "replace").splitlines(keepends=True)
        keep = [
            x for x in lines
            if needle is not None and needle not in x and not any(f"({n})" in x for n in gone)
        ]  # fmt: skip
        (mem / INDEX).write_text("".join(keep), encoding="utf-8")
    shutil.rmtree(gd, ignore_errors=True)
    commit(mem, gd, "history started over by a purge")
    return len(gone)


def _in_bundle(data: bytes, needle: str) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        b, clone = Path(tmp) / "b.bundle", Path(tmp) / "c"
        b.write_bytes(data)
        if subprocess.run(["git", "clone", "-q", "--mirror", str(b), str(clone)], capture_output=True).returncode:  # noqa: S603, S607
            return True  # an unreadable copy cannot be called clean
        return _in_history(clone, needle)


def _in_history(gd: Path, needle: str) -> bool:
    revs = subprocess.run(["git", f"--git-dir={gd}", "rev-list", "--all"], capture_output=True, text=True)  # noqa: S603, S607
    for rev in revs.stdout.split():
        hit = subprocess.run(["git", f"--git-dir={gd}", "grep", "-q", "-F", needle, rev], capture_output=True)  # noqa: S603, S607
        if hit.returncode == 0:
            return True
    return False


def probe(mem: Path, gd: Path, needle: str, seat: LocalSeat | SeatCopy | None) -> tuple[int, list[str]]:
    if not mem.is_dir() and not gd.is_dir():
        return 2, ["no_store"]
    notes = _notes(mem)
    found = [f"live:{n}" for n, d in notes.items() if needle.encode() in d]
    found += ["history"] if gd.is_dir() and _in_history(gd, needle) else []
    for name in COPIES if seat else ():
        data = seat.get(name) if seat else None
        found += [f"seat:{name}"] if data and _in_bundle(data, needle) else []
    if found:
        return 1, found
    unknown = [f"no_matters_field:{n}" for n, d in notes.items() if n != INDEX and not MATTERS.search(d.decode("utf-8", "replace"))]
    return (3, unknown) if unknown else (0, [])


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("verb", choices=["dir", "backup", "purge", "probe"])
    p.add_argument("--matter")
    p.add_argument("--all", action="store_true")
    p.add_argument("--local", action="store_true", help="the workspace only, not the seat copy")
    p.add_argument("--repo", default=os.environ.get("OPS_REPO") or str(Path.home() / "dev" / "ss-console"))
    p.add_argument("--seat-app", default=os.environ.get("OPS_SEAT_APP", ""))
    a = p.parse_args(argv)
    mem, gd = memory_dir(Path(a.repo)), git_dir()
    if a.verb == "dir":
        mem.mkdir(parents=True, exist_ok=True)
        print(f"{mem}\n{gd}")
        return 0
    if a.verb == "backup":
        ok = backup(mem, gd, seat_of(a))
        print(f"BACKUP {'ok' if ok else 'failed'}")
        return 0 if ok else 1
    if not (a.matter or (a.all and a.verb == "purge")):
        p.error("purge and probe need --matter ID (or purge --all)")
    if a.verb == "purge":
        n = purge(mem, gd, None if a.all else a.matter)
        ok = a.local or backup(mem, gd, seat_of(a), both=True)
        print(f"PURGED {n} seat={'skipped' if a.local else ('ok' if ok else 'failed')}")
        return 0 if ok else 1
    code, lines = probe(mem, gd, a.matter, None if a.local else seat_of(a))
    print("\n".join([*lines, f"PROBE {code}"]))
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
