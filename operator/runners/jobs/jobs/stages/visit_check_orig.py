"""visit_check's saved copy of the assembly it checks (split from visit_check.py).

The copy is saved once so a resume of visit_check asks the same repair requests
of the same text; it holds only while the file on disk is that copy or
one of visit_check's own writes. Anything else means assemble or merge ran again.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

ORIG = "visit_check"
FILES = ("entries.md", "merged.md")


def _atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _wrote(d: Path, name: str) -> Path:
    """The sha256 of everything this stage wrote over ``name`` (``write``),
    one per line: a later run killed between its stamp and its file leaves the
    earlier write on disk, which must still count as ours."""
    return d / ORIG / f"{name}.wrote"


def _stamps(d: Path, name: str) -> set[str]:
    p = _wrote(d, name)
    return {ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()} if p.is_file() else set()


def originals(d: Path, keep: bool) -> dict[str, str]:
    """entries.md and merged.md as merge left them: saved the first time, so a
    resume of this stage asks the same requests of the same text it already
    repaired. The copy holds only while the file on disk is that copy or this
    stage's own rewrite of it (any write recorded in ``_wrote``). Anything else means assemble or
    merge ran again (a redo from map down, 2026-12-06): the saved copy is the
    earlier assembly, and reading it threw away every changed visit and carried
    the earlier exhibit citations into the document, so it is saved again from
    the file as it stands."""
    out = {}
    for name in FILES:
        saved, cur = d / ORIG / f"{name}.orig", d / name
        now = cur.read_text(encoding="utf-8") if cur.is_file() else ""
        if saved.is_file():
            ours = {_sha(saved.read_text(encoding="utf-8"))} | _stamps(d, name)
            if _sha(now) not in ours:
                if not keep:
                    out[name] = now
                    continue
                saved.unlink()
                _wrote(d, name).unlink(missing_ok=True)
        if not saved.is_file() and keep:
            saved.parent.mkdir(parents=True, exist_ok=True)
            _atomic(saved, now)
        out[name] = saved.read_text(encoding="utf-8") if saved.is_file() else now
    return out


def write(d: Path, name: str, body: str) -> None:
    """Write ``name`` as visit_check's result. The stamp is appended first: a
    kill between the two leaves on disk the copy or an earlier write of this
    stage, both still recorded as ours."""
    stamp = _wrote(d, name)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    have = stamp.read_text(encoding="utf-8") if stamp.is_file() else ""
    _atomic(stamp, have + _sha(body) + "\n")
    _atomic(d / name, body)
