"""No first draft is laid out on SMD's starter Word file (the Captain's rule,
2026-12-03): every document the Operator drafts is made in the firm's own file
and written in the firm's own voice, the first time. A kind of document the
firm has given no file for is a gap SMD builds, never a fallback.

``require`` runs right after the matter's facts and destination are read and
before the pull, the transcription and the digest (``run._walk``), so a class
with no file of the firm's stops before anything is paid: ``no_firm_exemplar``,
failed, SMD's, resumable once the file is pinned or accepted, the firm told
nothing (``endings.py``).

A class passes when the firm's file for it is pinned in its drafting file
(``format.firm_bases.<class>``, marked or styles) or accepted in its document
library (an entry in the seat's installed ledger for the class, the firm's or
the matter attorney's own). A class listed in ``EXEMPLARS_REQUIRED`` also needs
the firm's finished documents pinned (``classes.<class>.exemplars``); it stops
with the detail ``voice`` without them.

A revision is made in the filed document itself, so it never reaches this
gate: its runners have their own walks (``revise/``).
"""

from __future__ import annotations

from typing import Any

from operator_connector_sdk.library import Attorney, read_installed

from .firm_rules import _spec_dir
from .outcome import DraftingFailed

CODE = "no_firm_exemplar"
#: The detail after the code: which of the firm's own files is missing.
BASE, VOICE = "base", "voice"
#: The classes whose first draft also needs the firm's finished documents pinned
#: (``classes.<class>.exemplars``). Closed and in code; empty until the firm's
#: finals are pinned, because a listed class with none stops every request of it.
EXEMPLARS_REQUIRED: tuple[str, ...] = ()


def refused(cls: str, detail: str) -> DraftingFailed:
    """The failure for a class with no file of the firm's: never client text."""
    if detail == VOICE:
        why = f"the firm has no finished document of its own pinned for {cls} (classes.{cls}.exemplars is empty)"
    else:
        why = (
            f"the firm has no Word file of its own for {cls}: none pinned in format.firm_bases "
            "and none accepted in its library"
        )
    return DraftingFailed(f"{CODE}: {detail}: {why}; nothing was started")


def _accepted(cls: str, attorney: Attorney | None) -> bool:
    """An entry for the class in the seat's installed ledger: the matter
    attorney's own or the firm's (the slots ``resolve`` reads). A ledger that
    cannot be read accepts nothing."""
    ledger = read_installed(_spec_dir()).ledger
    if ledger is None:
        return False
    if attorney is not None and ledger.entry_for(cls, attorney.key) is not None:
        return True
    return ledger.entry_for(cls, None) is not None


def has_base(run: Any, attorney: Attorney | None) -> bool:
    """The class's Word file is the firm's: pinned (marked or styles) or accepted."""
    firm = run.firm
    if firm.firm_base(run.cls) is not None or firm.styles_base(run.cls) is not None:
        return True
    return _accepted(run.cls, attorney)


def require(run: Any, attorney: Attorney | None) -> None:
    """Raise ``no_firm_exemplar`` unless the class has the firm's own file (and,
    when ``EXEMPLARS_REQUIRED`` lists it, the firm's finished documents)."""
    if not has_base(run, attorney):
        raise refused(run.cls, BASE)
    if run.cls in EXEMPLARS_REQUIRED and not run.firm.exemplar_paths(run.cls):
        raise refused(run.cls, VOICE)


def report(data: dict[str, Any]) -> list[str]:
    """One line per class of a firm's drafting file (its parsed YAML): whether
    the class's file is pinned, how many finished documents it pins, and whether
    the gate passes on the pin alone (a class may also pass on a file accepted
    in the firm's library, which only the seat can read). Class names and
    counts only: never a path, a name or a source."""
    bases = (data.get("format") or {}).get("firm_bases") or {}
    out = []
    for cls in sorted(data.get("classes") or {}):
        pin = bases.get(cls)
        contract = (pin.get("contract") or "marked") if isinstance(pin, dict) else ""
        pinned = contract in ("marked", "styles")
        n = len((data["classes"][cls] or {}).get("exemplars") or [])
        passes = pinned and (cls not in EXEMPLARS_REQUIRED or n > 0)
        base = f"yes ({contract})" if pinned else "no"
        out.append(f"{cls}: base pinned {base}, exemplars {n}, passes {'yes' if passes else 'no'}")
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m jobs.drafting.exemplar_gate <drafting-firm.yaml>``: the
    ``report`` lines; exit 1 when a class does not pass on its pin."""
    import sys

    import yaml

    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m jobs.drafting.exemplar_gate <drafting-firm.yaml>", file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8") as fh:
        lines = report(yaml.safe_load(fh) or {})
    print("\n".join(lines))
    return 0 if lines and all(x.endswith("passes yes") for x in lines) else 1


__all__ = ["BASE", "CODE", "EXEMPLARS_REQUIRED", "VOICE", "has_base", "main", "refused", "report", "require"]

if __name__ == "__main__":
    raise SystemExit(main())
