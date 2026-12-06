"""visit_check's saved copy of the assembly it checks (split from visit_check.py).

The copy is saved once so a resume of visit_check asks the same repair requests
of the same text; it holds only while the file on disk is that copy or
visit_check's own last write. Anything else means assemble or merge ran again.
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
    """The sha256 of what this stage last wrote over ``name`` (``run``)."""
    return d / ORIG / f"{name}.wrote"


def originals(d: Path, keep: bool) -> dict[str, str]:
    """entries.md and merged.md as merge left them: saved the first time, so a
    resume of this stage asks the same requests of the same text it already
    repaired. The copy holds only while the file on disk is that copy or this
    stage's own rewrite of it (``_wrote``). Anything else means assemble or
    merge ran again (a redo from map down, 2026-12-06): the saved copy is the
    earlier assembly, and reading it threw away every changed visit and carried
    the earlier exhibit citations into the document, so it is saved again from
    the file as it stands."""
    out = {}
    for name in FILES:
        saved, cur = d / ORIG / f"{name}.orig", d / name
        now = cur.read_text(encoding="utf-8") if cur.is_file() else ""
        if saved.is_file():
            ours = {_sha(saved.read_text(encoding="utf-8"))}
            if _wrote(d, name).is_file():
                ours.add(_wrote(d, name).read_text(encoding="utf-8").strip())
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
    """Write ``name`` as visit_check's result. The stamp goes first: a kill
    between the two leaves the original on disk, which still matches the copy."""
    _atomic(_wrote(d, name), _sha(body) + "\n")
    _atomic(d / name, body)
