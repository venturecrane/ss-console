"""SMD's own working notes for one firm, read beside its rules on every request, corrected with no merge and no restart.

    python -m workrunner_adapters.working_notes --seat-app hermes-<slug> (--kind K | --all)
        (--text-file F | --remove) (--dry-run | --confirm DIGEST)

Root's files on the seat's volume (:data:`ROOT`): ``all.txt``, ``<kind>.txt``, ``<kind>.<variant>.txt``. :func:`lay`
writes the ones a document takes into its Library folder. A note may hold client text: nothing here prints one. Exit
codes: 0 done or a dry run; 1 no answer from the seat (run it again); 2 refused.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters import firm_rules
from workrunner_adapters.seat_errors import CAUGHT, SENTINEL, SeatUnreachable, error_code

ROOT, NAME, MAX_BYTES = "/opt/data/.smd-root/working-notes", "smd-notes.txt", 4000
#: The laid file's first line, and what the library prints beside its path.
SMD_NOTES = "SMD's working notes, not the firm's words: the rules file and the firm's examples win over them."
#: Each named note's [state, bytes]: its sha256, ``none``, or why it is not taken. /opt/data is the agent's, so no link
#: is followed and only what root alone can write is read (as runners/supervisor/root_ledger.py).
READ = """
import base64, hashlib, json, os, stat, sys
root, cap, names, at = sys.argv[1], int(sys.argv[2]), sys.argv[3:], None
def look(path, flags, kind):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | flags, dir_fd=at)
    st = os.fstat(fd)
    if not kind(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise PermissionError
    return fd
def note(name):
    try:
        data = os.read(look(name + ".txt", 0, stat.S_ISREG), cap + 1)
    except FileNotFoundError:
        return ["none", ""]
    if len(data) > cap:
        return ["over %d bytes" % cap, ""]
    return [hashlib.sha256(data).hexdigest(), base64.b64encode(data).decode()]
out = {}
for name in names:
    try:
        at = None
        for part in os.path.split(root):
            at = look(part, os.O_DIRECTORY, stat.S_ISDIR)
        out[name] = note(name)
    except FileNotFoundError:
        out[name] = ["none", ""]
    except OSError:
        out[name] = ["not root's own", ""]
print("@@SEAT@@" + json.dumps({"working_notes": out}))
"""


def names(kind: str) -> list[str]:
    """The notes a document of ``kind`` takes, widest first, by the class its rules are recorded under (firm_rules
    ``kind_of``), so any name for it finds the same note. A name that is no kind's takes ``all`` alone."""
    from operator_connector_sdk.library import ledger  # pyright: ignore[reportMissingImports] - the jobs venv's

    klass, variant = firm_rules.kind_of(kind)
    try:
        return list(dict.fromkeys(["all", ledger.slot_name(klass), ledger.slot_name(klass, variant)]))
    except ValueError:
        return ["all"]


def read(root: Callable[..., Any], wanted: list[str]) -> dict[str, tuple[str, bytes]]:
    """Each note's state and bytes. No answer from the seat raises: it is never read as no notes."""
    said = root(["python3", "-I", "-c", READ, ROOT, str(MAX_BYTES), *wanted]).stdout.decode("utf-8", "replace")
    if SENTINEL not in said:
        raise SeatUnreachable("no answer from the seat")
    got = json.loads(said.split(SENTINEL, 1)[1].splitlines()[0])["working_notes"]
    return {n: (state, base64.b64decode(data)) for n, (state, data) in got.items()}


def lay(root: Callable[..., Any], kind: str, folder: Path) -> str:
    """``folder``/smd-notes.txt from the seat's notes for ``kind``, no file when there are none; why any was left out."""
    (folder / NAME).unlink(missing_ok=True)
    got = read(root, names(kind))
    if texts := [data.decode("utf-8", "replace").strip() for _state, data in got.values() if data]:
        (folder / NAME).write_text("\n\n".join([SMD_NOTES, *texts]) + "\n", encoding="utf-8")
    return "; ".join(f"{n}.txt is {state}" for n, (state, data) in got.items() if not data and state != "none")


def change(a: argparse.Namespace, root: Callable[..., Any]) -> tuple[int, str]:
    """(the exit code, what SMD is told): the dry run, or the change made and read back."""
    name = names("" if a.all else a.kind)[-1]
    if name == "all" and not a.all:
        return 2, "REFUSED: --kind is not a kind's name"
    data = Path(a.text_file).read_bytes() if a.text_file else b""
    if a.text_file and not 0 < len(data) <= MAX_BYTES:
        return 2, f"REFUSED: a note is 1 to {MAX_BYTES} bytes; this is {len(data)}"
    was, new = read(root, [name])[name][0], hashlib.sha256(data).hexdigest() if data else "none"
    digest = hashlib.sha256(f"{name}\n{was}\n{new}".encode()).hexdigest()
    told = f"{name}.txt was {was}; now {new}, {len(data)} bytes, {len(data.splitlines())} lines"
    if a.dry_run:
        return 0, f"DRY RUN, nothing written: {told}\ndigest: {digest}"
    if was != new:  # the same already: an earlier run's answer was lost
        if a.confirm != digest:
            return 2, "REFUSED: the note or the text changed since the dry run"
        path = f"{ROOT}/{name}.txt"
        put = f"umask 077; mkdir -p {ROOT} && cat > {ROOT}/.new && mv {ROOT}/.new {path}"
        root(["sh", "-c", put], stdin=data) if data else root(["rm", "-f", path])
        if read(root, [name])[name][0] != new:
            return 2, "REFUSED: the note read back is not the one written; start again from the dry run"
    if a.text_file:
        Path(a.text_file).unlink()
    return 0, f"DONE, read from the next request on: {told}"


def main(argv: list[str] | None = None, root: Callable[..., Any] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="workrunner_adapters.working_notes")
    ap.add_argument("--seat-app", required=True, help="the seat, hermes-<slug>")
    which, what, how = (ap.add_mutually_exclusive_group(required=True) for _ in range(3))
    which.add_argument("--kind", help="the kind of document, as row_tools library names it")
    which.add_argument("--all", action="store_true", help="every kind of document")
    what.add_argument("--text-file", help="the note's whole new text; deleted once it is on the seat")
    what.add_argument("--remove", action="store_true")
    how.add_argument("--dry-run", action="store_true")
    how.add_argument("--confirm", help="the digest the dry run printed")
    a = ap.parse_args(argv)
    if root is None:
        from workrunner_adapters.seat_calls import RealSeat

        root = RealSeat(a.seat_app, Path(__file__).resolve().parents[2], log=lambda s: print(s, file=sys.stderr))._root
    try:
        code, said = change(a, root)
    except CAUGHT as exc:
        code, said = 1, f"NOT DONE ({error_code(exc)}): run it again"
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main())
