"""The task runner's source as a seat has it, for the tests that read all of it: the ``tasks`` package, and each folder of the
Document Deliverables System and the packs it is shipped with (``seat_shipped.py``). A scan of ``tasks/`` alone stops seeing a
module the day it moves to its home."""

from __future__ import annotations

import re
import sys
from pathlib import Path

OPERATOR = Path(__file__).resolve().parents[3]
RUNNER = OPERATOR / "runners" / "tasks"
_HOME = re.compile(r'^    sys\.modules\[__name__\] = importlib\.import_module\("([\w.]+)"\)$', re.M)


def shipped() -> dict[str, Path]:
    """Each module shipped beside the runner: its file, by its path from the operator folder."""
    sys.path.insert(0, str(RUNNER))
    try:
        import seat_shipped
    finally:
        sys.path.remove(str(RUNNER))
    found = {name: OPERATOR / name for name in seat_shipped.walk(OPERATOR).files if name.endswith(".py")}
    assert found, "nothing is shipped beside the runner: this file goes with the last folder that is"
    return found


def sources() -> dict[str, Path]:
    """Every module a seat runs of ours, by its path from where it is imported: ``tasks/llm.py``,
    ``document_deliverables/matter_file/papers/pdf.py``."""
    own = {p.relative_to(RUNNER).as_posix(): p for p in sorted((RUNNER / "tasks").rglob("*.py"))}
    return {**own, **shipped()}


def home_of(path: Path) -> Path:
    """Where the code of ``path`` is: the file itself, or the home of a module that moved and left a pointer there."""
    moved = _HOME.search(path.read_text(encoding="utf-8"))
    return OPERATOR / f"{moved[1].replace('.', '/')}.py" if moved else path
