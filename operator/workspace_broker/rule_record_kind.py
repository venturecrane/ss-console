"""What SMD's recorder dry run says about a rule's kind (2026-12-03).

The seat's intake sorts the rule into its kind from its words, taking the kind
SMD names (``--kind``, optional) only where the words bear it (overlay
``shared/wording_rules.py`` ``kind_checked``). The broker runs in its
own venv and cannot import the overlay, so the dry run asks the seat's own
interpreter, with the overlay installed, to run that one function, and prints
the kind that will be stored and what it makes a job do. On a machine with no
seat interpreter it runs this repo's copy under the current interpreter (the
function is stdlib only).

What stops is the drafting lane's (``drafting/rules_uncoded.py``): only a
discovery-response job stops before spend, on a rule of kind ``none``, or of
kind ``exhibits`` on a set the exhibit build does not apply it to. Ids, kinds
and set types only; never a rule's words.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import seat_layout
from .rule_reach import SET_TYPES

#: The document kind whose jobs stop before spend on a rule no code applies.
STOPPING_KIND = "discovery_response"
#: The set type the exhibit build applies an ``exhibits`` rule to.
EXHIBIT_SETS = ("requests_for_production",)
_TIMEOUT = 30.0
_SCRIPT = (
    "import json, sys\n"
    "sys.path[0:0] = sys.argv[1:]\n"
    "from shared.wording_rules import kind_checked\n"
    "a = json.load(sys.stdin)\n"
    "print(json.dumps(kind_checked(a['kind'], a['text'], a['property'])))\n"
)


def _interpreters() -> list[tuple[str, list[str]]]:
    """The seat's overlay interpreter first, then this repo's overlay copy."""
    seat = Path(seat_layout.HERMES_VENV) / "bin" / "python"
    repo = Path(__file__).resolve().parents[1] / "hermes-smd-overlay"
    out = [(str(seat), [])] if seat.is_file() else []
    if (repo / "shared" / "wording_rules.py").is_file():
        out.append((sys.executable, [str(repo)]))
    return out


def stored_kind(kind: str | None, text: str, prop: str) -> tuple[str | None, str]:
    """``(the kind the intake will store, "")`` or ``(None, why it could not be computed)``."""
    payload = json.dumps({"kind": kind, "text": text, "property": prop})
    why = "no interpreter with the overlay was found"
    for exe, extra in _interpreters():
        try:
            done = subprocess.run(  # noqa: S603 - a fixed script, our own interpreter, no shell
                [exe, "-I", "-c", _SCRIPT, *extra],
                input=payload,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            why = f"the check could not run: {type(exc).__name__}"
            continue
        if done.returncode != 0:
            why = f"the check exited {done.returncode}"
            continue
        try:
            got = json.loads(done.stdout)
        except ValueError:
            why = "the check printed no kind"
            continue
        if isinstance(got, str):
            return got, ""
    return None, why


def consequence(kind: str | None, subject: dict[str, Any]) -> str:
    """One line: what a job does with a rule of ``kind`` at this reach."""
    if kind is None:
        return "consequence: not known (the kind check did not run)"
    doc_kinds = [str(k) for k in subject.get("doc_kinds") or ()]
    others = [k for k in doc_kinds if k != STOPPING_KIND]
    tail = f"; on {', '.join(others)} nothing stops" if others and STOPPING_KIND in doc_kinds else ""
    if STOPPING_KIND not in doc_kinds:
        return f"consequence: nothing stops (no {', '.join(doc_kinds) or 'such'} job stops for a rule's kind)"
    sets = [t for t in SET_TYPES if t in (subject.get("set_types") or SET_TYPES)]
    if kind == "none":
        stop, run = sets, []
    elif kind == "exhibits":
        stop = [t for t in sets if t not in EXHIBIT_SETS]
        run = [t for t in sets if t in EXHIBIT_SETS]
    else:
        return f"consequence: nothing stops (code applies a {kind} rule){tail}"
    parts = []
    if stop:
        parts.append(f"a discovery response job planning {', '.join(stop)} stops before any spend")
    if run:
        parts.append(f"{', '.join(run)} drafts only while the firm's exhibit build is on, else stops before spend")
    lifted = "unless the firm file's rules_without_code gives this rule another kind"
    return f"consequence: {'; '.join(parts)}, {lifted}{tail}"


__all__ = ["EXHIBIT_SETS", "STOPPING_KIND", "consequence", "stored_kind"]
