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
SMD_NOTES = (
    "SMD's working notes, not the firm's words: the request, the rules file and the firm's examples win over them, "
    "and they are never quoted or mentioned to the firm."
)
NOT_OWN = "not root's own"
#: ``read <name>...``, or ``put|remove <name> <its state> <the new state>`` (the text on stdin): each note's [state,
#: bytes] as it then stands, the state its sha256, ``none``, or why it is not taken. /opt/data is the agent's, so every
#: verb takes one walk (``folder``): each part opened from the one above it, no link followed, nothing taken that
#: another than root can write (as runners/supervisor/root_ledger.py); a note changed since is left as it is.
SEAT = f"""
import base64, hashlib, json, os, stat, sys
verb, root, cap, names = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4:]
def look(path, flags, kind, at=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | flags, dir_fd=at)
    st = os.fstat(fd)
    if not kind(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise PermissionError
    return fd
def folder(make):
    at = None
    for part in os.path.split(root):
        try:
            at = look(part, os.O_DIRECTORY, stat.S_ISDIR, at)
        except FileNotFoundError:
            if not make:
                raise
            os.mkdir(part, 0o700, dir_fd=at)
            at = look(part, os.O_DIRECTORY, stat.S_ISDIR, at)
    return at
def note(name, make=False):
    try:
        data = os.read(look(name + ".txt", 0, stat.S_ISREG, folder(make)), cap + 1)
    except FileNotFoundError:
        return ["none", ""]
    except OSError:
        return [{NOT_OWN!r}, ""]
    if len(data) > cap:
        return ["over %d bytes" % cap, ""]
    return [hashlib.sha256(data).hexdigest(), base64.b64encode(data).decode()]
def gone(name, at):
    try:
        os.unlink(name, dir_fd=at)
    except FileNotFoundError:
        pass
if verb != "read":
    (name, was, new), data = names, sys.stdin.buffer.read() if verb == "put" else b""
    names = [name]
    whole = verb == "remove" or hashlib.sha256(data).hexdigest() == new
    if whole and was != {NOT_OWN!r} and note(name, verb == "put")[0] == was:
        at = folder(False)
        if verb == "remove":
            gone(name + ".txt", at)
        else:
            gone(".new", at)
            fd = os.open(".new", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=at)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(".new", name + ".txt", src_dir_fd=at, dst_dir_fd=at)
print("@@SEAT@@" + json.dumps({{"working_notes": {{n: note(n) for n in names}}}}))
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


def is_kind(name: str) -> bool:
    """Whether ``name`` is a kind's, and its variant, when it names one, a slot code knows (handover_job)."""
    from operator_connector_sdk.library import ledger  # pyright: ignore[reportMissingImports] - the jobs venv's

    from workrunner_adapters.handover_job import named_slots

    try:
        variant = ledger.parse_slot(name)[1]
    except ValueError:
        return False
    return variant is None or named_slots(name)[1]


def ask(root: Callable[..., Any], verb: str, *args: str, **stdin: bytes) -> dict[str, tuple[str, bytes]]:
    """Each note's state and bytes, after ``verb``. No whole answer from the seat raises: it is never read as no notes."""
    argv = ["python3", "-I", "-c", SEAT, verb, ROOT, str(MAX_BYTES), *args]
    said = root(argv, **stdin).stdout.decode("utf-8", "replace")
    try:
        got = json.loads(said.split(SENTINEL, 1)[1].splitlines()[0])["working_notes"]
    except (IndexError, ValueError) as exc:
        raise SeatUnreachable("no answer from the seat") from exc
    return {n: (state, base64.b64decode(data)) for n, (state, data) in got.items()}


def lay(root: Callable[..., Any], kind: str, folder: Path) -> str:
    """``folder``/smd-notes.txt from the seat's notes for ``kind``, no file when there are none; why any was left out."""
    (folder / NAME).unlink(missing_ok=True)
    got = ask(root, "read", *names(kind))
    if texts := [data.decode("utf-8", "replace").strip() for _state, data in got.values() if data]:
        (folder / NAME).write_text("\n\n".join([SMD_NOTES, *texts]) + "\n", encoding="utf-8")
    return "; ".join(f"{n}.txt is {state}" for n, (state, data) in got.items() if not data and state != "none")


def change(a: argparse.Namespace, root: Callable[..., Any]) -> tuple[int, str]:
    """(the exit code, what SMD is told): the dry run, or the change made and read back."""
    if not a.all and not is_kind(a.kind):
        return 2, "REFUSED: --kind is not a kind's name, or names a variant its kind has not"
    name = names("" if a.all else a.kind)[-1]
    data = Path(a.text_file).read_bytes() if a.text_file else b""
    if a.text_file and not 0 < len(data) <= MAX_BYTES:
        return 2, f"REFUSED: a note is 1 to {MAX_BYTES} bytes; this is {len(data)}"
    was, new = ask(root, "read", name)[name][0], hashlib.sha256(data).hexdigest() if data else "none"
    if was == NOT_OWN:
        return 2, f"REFUSED: {name}.txt, or a folder it is in, is {NOT_OWN}; nothing was written"
    digest = hashlib.sha256(f"{a.seat_app}\n{name}\n{was}\n{new}".encode()).hexdigest()
    told = f"{name}.txt was {was}; now {new}, {len(data)} bytes, {len(data.splitlines())} lines"
    if a.dry_run:
        return 0, f"DRY RUN, nothing written: {told}\ndigest: {digest}"
    if was != new:  # the same already: an earlier run's answer was lost
        if a.confirm != digest:
            return 2, "REFUSED: the seat, the note or the text is not the dry run's"
        now = ask(root, "put", name, was, new, stdin=data) if data else ask(root, "remove", name, was, new)
        if now[name][0] != new:
            return 2, f"REFUSED: {name}.txt is {now[name][0]}, not the change asked for; start again from the dry run"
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
